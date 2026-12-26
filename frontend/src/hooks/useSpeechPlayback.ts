import { useCallback, useEffect, useRef, useState } from 'react';
import { getBlob, post, voiceError } from '../api';
import type { SpeechAsset, VoicePlaybackResult } from '../types';

interface Options {
  meetingId: string;
  /** Called after the server accepted a playback report so the room can refresh the turn. */
  onReported?: (result: VoicePlaybackResult, turnId: string, assetId: string) => void;
  onError?: (message: string) => void;
}

export interface PlaybackInfo {
  turnId: string;
  assetId: string;
  durationMs?: number;
  status: 'loading' | 'playing' | 'paused' | 'blocked' | 'ended' | 'error';
  currentMs: number;
  error?: string;
}

function clampRange(a: number, b: number, durationMs: number): [number, number] | null {
  const start = Math.max(0, Math.min(durationMs, Math.round(a)));
  const end = Math.max(0, Math.min(durationMs, Math.round(b)));
  return end - start >= 20 ? [start, end] : null;
}

/**
 * Private AI speech playback. Audio is fetched with the bearer token into an object URL;
 * the raw protected URL is never put in an <audio> element. While playing we track real
 * playback intervals (ms) and report only what was actually heard. Pausing/stopping to
 * interrupt sends `interrupted: true`; reaching the real end sends `interrupted: false`.
 * Reports are best effort but are serialized per playback so the final (ended) report is
 * sent after any earlier partial report.
 */
export function useSpeechPlayback({ meetingId, onReported, onError }: Options) {
  const [info, setInfo] = useState<PlaybackInfo | null>(null);
  const [reported, setReported] = useState<Record<string, VoicePlaybackResult>>({});
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const objectUrlRef = useRef<string | null>(null);
  const turnIdRef = useRef<string | null>(null);
  const assetIdRef = useRef<string | null>(null);
  const durationMsRef = useRef(0);
  const segmentStartRef = useRef<number | null>(null);
  const rangesRef = useRef<[number, number][]>([]);
  const generationRef = useRef(0);
  const chainRef = useRef<Promise<void>>(Promise.resolve());
  const idleRef = useRef<Promise<void>>(Promise.resolve());
  const idleResolveRef = useRef<(() => void) | null>(null);
  const endedRef = useRef(false);
  const cbRef = useRef({ onReported, onError });
  cbRef.current = { onReported, onError };

  const report = useCallback((ranges: [number, number][], interrupted: boolean, turnId: string, assetId: string, durationMs: number) => {
    if (!ranges.length) return;
    const merged: [number, number][] = [];
    for (const r of [...ranges].sort((x, y) => x[0] - y[0])) {
      const last = merged[merged.length - 1];
      if (last && r[0] <= last[1]) last[1] = Math.max(last[1], r[1]); else merged.push([r[0], r[1]]);
    }
    chainRef.current = chainRef.current.then(async () => {
      try {
        const res: VoicePlaybackResult = await post(`/meetings/${meetingId}/turns/${turnId}/voice-playback`, {
          asset_id: assetId,
          played_ranges: merged.map(([start_ms, end_ms]) => ({ start_ms, end_ms })),
          interrupted,
          status: interrupted ? 'interrupted' : 'finished',
        });
        setReported((prev) => ({ ...prev, [assetId]: res }));
        cbRef.current.onReported?.(res, turnId, assetId);
      } catch (e: any) {
        const msg = voiceError(e, '播放进度保存失败');
        cbRef.current.onError?.(msg);
      }
    }).catch(() => { /* keep the chain usable */ });
  }, [meetingId]);

  const release = useCallback(() => {
    const audio = audioRef.current; audioRef.current = null;
    if (audio) {
      audio.onloadedmetadata = null; audio.ontimeupdate = null; audio.onended = null; audio.onplay = null; audio.onpause = null;
      try { audio.pause(); } catch { /* ignore */ }
      audio.removeAttribute('src'); try { audio.load(); } catch { /* ignore */ }
    }
    if (objectUrlRef.current) { URL.revokeObjectURL(objectUrlRef.current); objectUrlRef.current = null; }
  }, []);

  const finishIdle = useCallback(() => {
    const done = idleResolveRef.current;
    idleResolveRef.current = null;
    done?.();
  }, []);

  /** Stop current audio, collect the real heard segment, and report an interruption. */
  const stop = useCallback((interrupted = true) => {
    const audio = audioRef.current;
    const turnId = turnIdRef.current; const assetId = assetIdRef.current;
    if (!turnId || !assetId) return;
    if (!audio) {
      // A fetch is still in flight (the audio element does not exist yet). Invalidate it so a
      // meeting end / auto-read toggle cannot start playback after the user stopped or finished.
      if (!endedRef.current) {
        generationRef.current += 1;
        setInfo((p) => (p && p.assetId === assetId && p.status === 'loading' ? { ...p, status: 'paused' } : p));
      }
      return;
    }
    generationRef.current += 1;
    const wasEnded = endedRef.current;
    const cur = audio.currentTime * 1000;
    if (segmentStartRef.current !== null) {
      const r = clampRange(segmentStartRef.current, cur, durationMsRef.current);
      if (r) rangesRef.current.push(r);
      segmentStartRef.current = null;
    }
    const ranges = rangesRef.current.slice();
    rangesRef.current = [];
    endedRef.current = true;
    release();
    finishIdle();
    const ms = cur;
    setInfo((p) => (p && p.assetId === assetId ? { ...p, status: wasEnded ? 'ended' : interrupted ? 'paused' : 'ended', currentMs: ms } : p));
    if (interrupted && !wasEnded) report(ranges, true, turnId, assetId, durationMsRef.current);
    else report(ranges, false, turnId, assetId, durationMsRef.current);
  }, [finishIdle, release, report]);

  const play = useCallback(async (turnId: string, asset: Pick<SpeechAsset, 'id'> & { duration_ms?: number }, opts: { autoplay?: boolean; wait?: boolean } = {}) => {
    if (!asset?.id) return;
    const assetId = asset.id;
    // Interrupt anything currently playing before switching.
    const gen = ++generationRef.current;
    if (audioRef.current) {
      if (opts.wait) await idleRef.current;
      else stop(true);
    }
    if (gen !== generationRef.current) return;
    let resolveIdle: () => void = () => {};
    idleRef.current = new Promise<void>((resolve) => { resolveIdle = resolve; });
    idleResolveRef.current = resolveIdle;
    turnIdRef.current = turnId; assetIdRef.current = assetId; durationMsRef.current = asset.duration_ms || 0;
    rangesRef.current = []; segmentStartRef.current = null; endedRef.current = false;
    setInfo({ turnId, assetId, durationMs: asset.duration_ms, status: 'loading', currentMs: 0 });
    let blob: Blob;
    try {
      blob = await getBlob(`/meetings/${meetingId}/speech/${assetId}`);
    } catch (e: any) {
      if (gen !== generationRef.current) return;
      const msg = voiceError(e, '语音加载失败');
      setInfo({ turnId, assetId, durationMs: asset.duration_ms, status: 'error', currentMs: 0, error: msg });
      cbRef.current.onError?.(msg);
      finishIdle();
      return;
    }
    if (gen !== generationRef.current) { finishIdle(); return; }
    release();
    const url = URL.createObjectURL(blob); objectUrlRef.current = url;
    if (!durationMsRef.current) {
      // Fallback duration from metadata when the asset DTO omitted it.
      const probe = new Audio(); probe.preload = 'metadata'; probe.src = url;
      await new Promise<void>((resolve) => {
        const done = () => resolve();
        probe.onloadedmetadata = done; probe.onerror = done; setTimeout(done, 1500);
      });
      if (Number.isFinite(probe.duration)) durationMsRef.current = Math.round(probe.duration * 1000);
    }
    const audio = new Audio(url); audio.preload = 'auto'; audioRef.current = audio;
    const markStart = () => { if (segmentStartRef.current === null) segmentStartRef.current = audio.currentTime * 1000; };
    audio.onplay = () => {
      if (gen !== generationRef.current) return;
      markStart();
      setInfo((p) => (p && p.assetId === assetId ? { ...p, status: 'playing' } : p));
    };
    audio.ontimeupdate = () => {
      if (gen !== generationRef.current) return;
      setInfo((p) => (p && p.assetId === assetId ? { ...p, currentMs: audio.currentTime * 1000 } : p));
    };
    audio.onpause = () => {
      // Pause triggered by buffering is not an interruption; only update visual state while the element is still ours.
      if (gen !== generationRef.current || audio.ended) return;
      setInfo((p) => (p && p.assetId === assetId && p.status === 'playing' ? { ...p, status: 'paused' } : p));
    };
    audio.onended = () => {
      if (gen !== generationRef.current) return;
      const end = durationMsRef.current || audio.currentTime * 1000;
      const start = segmentStartRef.current ?? 0;
      const r = clampRange(start, end, end);
      if (r) rangesRef.current.push(r);
      segmentStartRef.current = null;
      endedRef.current = true;
      const ranges = rangesRef.current.slice(); rangesRef.current = [];
      setInfo((p) => (p && p.assetId === assetId ? { ...p, status: 'ended', currentMs: end } : p));
      report(ranges, false, turnId, assetId, end);
      finishIdle();
      release();
    };
    try {
      await audio.play();
    } catch (e: any) {
      if (gen !== generationRef.current) return;
      if (e?.name === 'NotAllowedError') {
        setInfo((p) => (p && p.assetId === assetId ? { ...p, status: 'blocked' } : p));
        finishIdle();
      } else {
        const msg = voiceError(e, '无法播放语音');
        setInfo((p) => (p && p.assetId === assetId ? { ...p, status: 'error', error: msg } : p));
        cbRef.current.onError?.(msg);
        finishIdle();
      }
    }
    if (opts.wait) await idleRef.current;
  }, [finishIdle, meetingId, release, report, stop]);

  /** Resume a playback that the browser blocked for autoplay policy (must be called from a click). */
  const resume = useCallback(async () => {
    const audio = audioRef.current;
    if (!audio) return;
    try { await audio.play(); } catch (e: any) { cbRef.current.onError?.(voiceError(e, '无法播放语音')); }
  }, []);

  useEffect(() => () => {
    generationRef.current += 1;
    const audio = audioRef.current;
    if (audio) {
      const ranges = rangesRef.current.slice();
      if (segmentStartRef.current !== null) {
        const r = clampRange(segmentStartRef.current, audio.currentTime * 1000, durationMsRef.current);
        if (r) ranges.push(r);
      }
      const tid = turnIdRef.current; const aid = assetIdRef.current;
      if (tid && aid && ranges.length && !endedRef.current) report(ranges, true, tid, aid, durationMsRef.current);
    }
    release();
  }, [report, release]);

  return { info, reported, play, stop, resume, isBusy: info?.status === 'loading' || info?.status === 'playing' };
}
