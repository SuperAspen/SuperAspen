import { useCallback, useEffect, useRef, useState } from 'react';
import { voiceError } from '../api';
import { wsMessage } from '../types';

export type MicState = 'idle' | 'requesting' | 'starting' | 'recording' | 'processing';

interface Options {
  send: (payload: string | Record<string, unknown> | ArrayBuffer | ArrayBufferView) => boolean;
  maxSeconds?: number;
  /** False while the realtime socket is not open: an in-flight capture is abandoned locally. */
  connected?: boolean;
  /** Owner dictation returns text to the composer; member utterances are committed to the meeting room. */
  mode?: 'dictation' | 'utterance';
}

const WORKLET = [
  'class PcmCaptureProcessor extends AudioWorkletProcessor {',
  '  constructor() { super(); this.ratio = sampleRate / 16000; this.pos = 0; this.acc = []; }',
  '  process(inputs) {',
  '    const ch = inputs[0] && inputs[0][0];',
  '    if (!ch) return true;',
  '    const step = sampleRate / 16000;',
  '    while (this.pos < ch.length) { this.acc.push(ch[Math.floor(this.pos)] || 0); this.pos += step; }',
  '    this.pos -= ch.length;',
  '    if (this.acc.length >= 1600) {',
  '      const part = this.acc.splice(0, 1600);',
  '      const pcm = new Int16Array(part.length);',
  '      for (let i = 0; i < part.length; i++) { const v = Math.max(-1, Math.min(1, part[i])); pcm[i] = v < 0 ? v * 32768 : v * 32767; }',
  '      this.port.postMessage(pcm.buffer, [pcm.buffer]);',
  '    }',
  '    return true;',
  '  }',
  '}',
  "registerProcessor('pcm-capture', PcmCaptureProcessor);",
].join('\n');

function uuid() {
  if (typeof crypto !== 'undefined' && 'randomUUID' in crypto) return crypto.randomUUID();
  return 'c-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 10);
}

/**
 * Push-to-talk microphone capture. PCM is resampled in an AudioWorklet to 16 kHz mono
 * pcm_s16le and streamed in 100 ms binary WebSocket frames. Nothing is sent before the
 * server acknowledges capture.start with capture.started; frames captured meanwhile are
 * queued. The WebSocket protocol supplies the final transcript; this hook never fakes one.
 */
export function useMicrophone({ send, maxSeconds = 120, connected, mode = 'utterance' }: Options) {
  const [state, setState] = useState<MicState>('idle');
  const [interimText, setInterimText] = useState('');
  const [elapsedMs, setElapsedMs] = useState(0);
  const [error, setError] = useState('');
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([]);
  const [deviceId, setDeviceId] = useState('');
  const stateRef = useRef<MicState>('idle');
  const deviceRef = useRef('');
  const captureIdRef = useRef<string | null>(null);
  const clientIdRef = useRef<string | null>(null);
  const pendingRef = useRef<ArrayBuffer[]>([]);
  const stopRequestedRef = useRef(false);
  const sendRef = useRef(send); sendRef.current = send;
  const maxRef = useRef(maxSeconds); maxRef.current = maxSeconds;
  const modeRef = useRef(mode); modeRef.current = mode;
  const ctxRef = useRef<AudioContext | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const nodeRef = useRef<AudioWorkletNode | null>(null);
  const sinkRef = useRef<GainNode | null>(null);
  const startedAtRef = useRef(0);
  const stoppingRef = useRef(false);

  const setMic = (s: MicState) => { stateRef.current = s; setState(s); };

  const releaseAudio = useCallback(() => {
    const node = nodeRef.current; nodeRef.current = null;
    if (node) { node.port.onmessage = null; try { node.disconnect(); } catch { /* ignore */ } }
    const sink = sinkRef.current; sinkRef.current = null;
    if (sink) { try { sink.disconnect(); } catch { /* ignore */ } }
    const ctx = ctxRef.current; ctxRef.current = null;
    if (ctx) { try { void ctx.close(); } catch { /* ignore */ } }
    const stream = streamRef.current; streamRef.current = null;
    if (stream) stream.getTracks().forEach((t) => t.stop());
  }, []);

  const reset = useCallback(() => {
    releaseAudio();
    pendingRef.current = []; stopRequestedRef.current = false; stoppingRef.current = false;
    captureIdRef.current = null; clientIdRef.current = null;
    setElapsedMs(0); setInterimText(''); setError('');
    setMic('idle');
  }, [releaseAudio]);

  const finishError = useCallback((msg: string) => {
    releaseAudio(); pendingRef.current = []; stopRequestedRef.current = false; stoppingRef.current = false;
    captureIdRef.current = null; clientIdRef.current = null; setInterimText('');
    setError(msg); setMic('idle');
  }, [releaseAudio]);

  const refreshDevices = useCallback(async () => {
    try {
      if (!navigator.mediaDevices?.enumerateDevices) return;
      const list = await navigator.mediaDevices.enumerateDevices();
      setDevices(list.filter((d) => d.kind === 'audioinput' && d.deviceId));
    } catch { /* device labels unavailable before permission; not fatal */ }
  }, []);

  useEffect(() => { void refreshDevices(); return () => { releaseAudio(); captureIdRef.current = null; }; }, [refreshDevices, releaseAudio]);

  useEffect(() => {
    if (state !== 'recording') return;
    const timer = window.setInterval(() => {
      const e = Date.now() - startedAtRef.current;
      setElapsedMs(e);
      if (e >= maxRef.current * 1000 && !stoppingRef.current) stopCapture();
    }, 100);
    return () => clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state]);

  const stopCapture = useCallback(() => {
    if (stateRef.current !== 'recording' && stateRef.current !== 'starting') return;
    stoppingRef.current = true;
    const id = captureIdRef.current;
    releaseAudio();
    if (id) {
      if (sendRef.current({ type: 'capture.stop', capture_id: id })) setMic('processing');
      else finishError('实时连接已中断，本次语音未完成，请重试');
    } else {
      // capture.started has not arrived yet; remember the user asked to stop so we
      // immediately send capture.stop once the acknowledgement is processed.
      stopRequestedRef.current = true;
    }
  }, [finishError, releaseAudio]);

  const cancelCapture = useCallback(() => {
    const s = stateRef.current;
    if (s === 'idle' || s === 'requesting') return;
    const id = captureIdRef.current;
    releaseAudio();
    const sent = id
      ? sendRef.current({ type: 'capture.cancel', capture_id: id, reason: 'user' })
      : (clientIdRef.current ? sendRef.current({ type: 'capture.cancel', client_capture_id: clientIdRef.current, reason: 'user' }) : false);
    if (!sent) { finishError('实时连接已中断，本次语音未完成'); return; }
    setInterimText(''); setMic('processing');
  }, [finishError, releaseAudio]);

  // A dropped socket silently loses server-side capture state. Abandon the local capture so the
  // microphone is released and the user can retry once the room has reconnected — never invent text.
  useEffect(() => {
    if (connected !== false) return;
    const s = stateRef.current;
    if (s === 'idle') return;
    pendingRef.current = []; stopRequestedRef.current = false; stoppingRef.current = false;
    captureIdRef.current = null; clientIdRef.current = null;
    releaseAudio();
    setInterimText(''); setElapsedMs(0);
    setError(s === 'processing' ? '实时连接已中断，本次语音未完成，请重试' : '实时连接已中断，麦克风已停止');
    setMic('idle');
  }, [connected, releaseAudio]);

  const startCapture = useCallback(async () => {
    if (stateRef.current !== 'idle') return;
    setError(''); setInterimText(''); setElapsedMs(0);
    if (!navigator.mediaDevices?.getUserMedia) { setError('当前浏览器不支持麦克风采集，请使用文字发言'); return; }
    setMic('requesting');
    try {
      const constraints: MediaTrackConstraints = { echoCancellation: true, noiseSuppression: true, autoGainControl: true };
      if (deviceRef.current) constraints.deviceId = { ideal: deviceRef.current };
      let stream: MediaStream;
      try { stream = await navigator.mediaDevices.getUserMedia({ audio: constraints }); }
      catch (e: any) {
        if (deviceRef.current && (e?.name === 'OverconstrainedError' || e?.name === 'NotFoundError')) {
          deviceRef.current = ''; setDeviceId('');
          stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        } else throw e;
      }
      streamRef.current = stream;
      void refreshDevices();
      const Ctor: typeof AudioContext = (window as any).AudioContext || (window as any).webkitAudioContext;
      const ctx: AudioContext = new Ctor();
      ctxRef.current = ctx;
      const url = URL.createObjectURL(new Blob([WORKLET], { type: 'application/javascript' }));
      try { await ctx.audioWorklet.addModule(url); } finally { URL.revokeObjectURL(url); }
      if (!ctxRef.current) { stream.getTracks().forEach((t) => t.stop()); return; }
      const source = ctx.createMediaStreamSource(stream);
      const node = new AudioWorkletNode(ctx, 'pcm-capture');
      nodeRef.current = node;
      const sink = ctx.createGain(); sink.gain.value = 0; sinkRef.current = sink;
      source.connect(node); node.connect(sink); sink.connect(ctx.destination);
      if (ctx.state === 'suspended') { try { await ctx.resume(); } catch { /* ignore */ } }
      node.port.onmessage = (ev: MessageEvent) => {
        const buf = ev.data as ArrayBuffer;
        if (!(buf instanceof ArrayBuffer) || !buf.byteLength) return;
        const id = captureIdRef.current;
        if (id) {
          if (stateRef.current === 'recording' && !stoppingRef.current) sendRef.current(buf);
        } else if (pendingRef.current.length < 200) pendingRef.current.push(buf);
      };
      const cid = uuid();
      clientIdRef.current = cid;
      const sent = sendRef.current({ type: 'capture.start', client_capture_id: cid, sample_rate: 16000, channels: 1, encoding: 'pcm_s16le', mode: modeRef.current });
      if (!sent) { finishError('实时连接尚未就绪，请稍后重试或使用文字'); return; }
      setMic('starting');
    } catch (e) {
      finishError(voiceError(e, '无法启动麦克风'));
    }
  }, [finishError, refreshDevices, releaseAudio]);

  /** Feed every room message here; returns true when the message belonged to our capture. */
  const handleMessage = useCallback((msg: any): boolean => {
    if (!msg || typeof msg.type !== 'string') return false;
    const mine = msg.capture_id && captureIdRef.current && msg.capture_id === captureIdRef.current;
    if (msg.type === 'capture.started') {
      if (stateRef.current !== 'starting' || captureIdRef.current) return !!msg.capture_id && !!mine;
      captureIdRef.current = msg.capture_id;
      setMic('recording');
      startedAtRef.current = Date.now();
      if (stopRequestedRef.current) {
        stopRequestedRef.current = false; releaseAudio(); sendRef.current({ type: 'capture.stop', capture_id: msg.capture_id }); setMic('processing'); return true;
      }
      const queued = pendingRef.current; pendingRef.current = [];
      for (const buf of queued) sendRef.current(buf);
      return true;
    }
    if (msg.type === 'transcript.partial') {
      if (!mine) return false;
      setInterimText(String(msg.text || '')); return true;
    }
    if (msg.type === 'transcript.final') {
      if (!mine) return false;
      const cid = captureIdRef.current;
      // Keep the final text visible briefly through the caller's own timeline; clear interim.
      setInterimText('');
      if (captureIdRef.current === cid) reset();
      return true;
    }
    if (msg.type === 'capture.cancelled' || msg.type === 'capture.committed') {
      if (msg.capture_id && captureIdRef.current && msg.capture_id === captureIdRef.current) { reset(); return true; }
      if (!msg.capture_id && stateRef.current === 'processing') { reset(); return true; }
      return false;
    }
    if (msg.type === 'error' || msg.type === 'capture.error' || msg.type === 'transcript.error') {
      if (!msg.capture_id || mine) {
        if (stateRef.current === 'idle') return false;
        finishError(wsMessage(msg.code, msg.message, '语音识别失败，请重试'));
        return true;
      }
    }
    return false;
  }, [finishError, releaseAudio, reset]);

  return { state, interimText, elapsedMs, error, devices, deviceId, setDeviceId: (id: string) => { deviceRef.current = id; setDeviceId(id); }, startCapture, stopCapture, cancelCapture, handleMessage, clearError: () => setError('') };
}
