import { useCallback, useEffect, useRef, useState } from 'react';
import { post } from '../api';
import type { RealtimeTicket } from '../types';

export type RoomStatus = 'idle' | 'connecting' | 'open' | 'reconnecting' | 'closed' | 'error';

interface Options {
  meetingId: string;
  onMessage: (msg: any) => void;
}

/**
 * One authenticated realtime room connection. The short-lived, single-use ticket is
 * fetched over REST; the DTO never embeds a token. On any unexpected close the hook
 * reconnects with a fresh ticket and `resume_after=<last cursor>` so the backend can
 * replay committed frames, or answers `resync_required` for a full snapshot.
 */
export function useMeetingRoom({ meetingId, onMessage }: Options) {
  const [status, setStatus] = useState<RoomStatus>('idle');
  const [lastError, setLastError] = useState('');
  const [cursor, setCursor] = useState(0);
  const wsRef = useRef<WebSocket | null>(null);
  const cursorRef = useRef(0);
  const cbRef = useRef(onMessage); cbRef.current = onMessage;
  const manualRef = useRef(false);
  const timerRef = useRef<number | null>(null);
  const generationRef = useRef(0);
  const attemptsRef = useRef(0);
  const effectIdRef = useRef(0);

  const clearTimer = () => { if (timerRef.current !== null) { clearTimeout(timerRef.current); timerRef.current = null; } };

  const connectRef = useRef<() => void>(() => {});

  const scheduleReconnect = useCallback((gen: number, detail: string) => {
    if (gen !== effectIdRef.current || manualRef.current) return;
    clearTimer();
    const attempt = attemptsRef.current++;
    const delay = Math.min(1000 * 2 ** Math.min(attempt, 4), 12000);
    setStatus('reconnecting'); setLastError(detail);
    timerRef.current = window.setTimeout(() => { if (gen === effectIdRef.current) connectRef.current(); }, delay);
  }, []);

  const connect = useCallback(async () => {
    const gen = effectIdRef.current;
    clearTimer();
    const old = wsRef.current; if (old) { old.onclose = null; old.onerror = null; old.onmessage = null; try { old.close(); } catch { /* ignore */ } }
    setStatus((s) => (s === 'reconnecting' ? s : 'connecting'));
    let ticket: RealtimeTicket;
    try {
      ticket = await post(`/meetings/${meetingId}/realtime-ticket`, {});
    } catch (e: any) {
      if (gen !== effectIdRef.current) return;
      const code = e?.code || '';
      if (['meeting_not_found', 'forbidden', 'not_running', 'meeting_not_running', 'not_authenticated'].includes(code)) {
        setStatus('error'); setLastError(e?.message || '无法进入实时会场'); return;
      }
      scheduleReconnect(gen, e?.message || '连接语音会场失败');
      return;
    }
    if (gen !== effectIdRef.current) return;
    const scheme = location.protocol === 'https:' ? 'wss' : 'ws';
    const q = new URLSearchParams({ ticket: ticket.ticket });
    if (cursorRef.current > 0) q.set('resume_after', String(cursorRef.current));
    let ws: WebSocket;
    try { ws = new WebSocket(`${scheme}://${location.host}/api/meetings/${encodeURIComponent(meetingId)}/realtime?${q.toString()}`); }
    catch { scheduleReconnect(gen, '无法建立实时连接'); return; }
    wsRef.current = ws;
    ws.onopen = () => { if (gen !== effectIdRef.current) return; attemptsRef.current = 0; setStatus('open'); setLastError(''); };
    ws.onmessage = (ev) => {
      if (gen !== effectIdRef.current) return;
      let msg: any;
      try { msg = JSON.parse(typeof ev.data === 'string' ? ev.data : ''); } catch { return; }
      if (!msg || typeof msg !== 'object') return;
      if (typeof msg.cursor === 'number' && msg.cursor > cursorRef.current) { cursorRef.current = msg.cursor; setCursor(msg.cursor); }
      if (msg.type === 'room.snapshot' && msg.resync_required) {
        // Server could not replay from our cursor: discard it and ask for a full snapshot.
        cursorRef.current = 0; setCursor(0);
        cbRef.current(msg); ws.close(); return;
      }
      cbRef.current(msg);
    };
    ws.onerror = () => { /* onclose follows and schedules the retry */ };
    ws.onclose = (ev) => {
      if (gen !== effectIdRef.current) return;
      wsRef.current = null;
      if (manualRef.current) { setStatus('closed'); return; }
      const reason = String(ev.reason || '');
      if (ev.code === 4403 || reason === 'removed') { setStatus('closed'); setLastError('你已被移出会议'); return; }
      if (ev.code === 4404 || reason === 'forbidden' || reason === 'meeting_not_found') { setStatus('error'); setLastError('无法进入这场会议'); return; }
      if (ev.code === 1000 && /ended|closed|finished/.test(reason)) { setStatus('closed'); return; }
      scheduleReconnect(gen, '实时连接中断，正在重连…');
    };
  }, [meetingId, scheduleReconnect]);
  connectRef.current = connect;

  useEffect(() => {
    manualRef.current = false; cursorRef.current = 0; setCursor(0); attemptsRef.current = 0; setLastError('');
    const gen = ++effectIdRef.current;
    connectRef.current();
    return () => {
      effectIdRef.current = gen + 1; clearTimer();
      const ws = wsRef.current; wsRef.current = null;
      if (ws) { ws.onclose = null; ws.onerror = null; ws.onmessage = null; try { ws.close(); } catch { /* ignore */ } }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [meetingId]);

  const send = useCallback((payload: string | Record<string, unknown> | ArrayBuffer | ArrayBufferView): boolean => {
    const ws = wsRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN) return false;
    try {
      // Control messages are passed as objects; the WebSocket API only serializes
      // strings, so an object must be JSON-encoded here (AudioWorklet sends PCM as binary).
      const wire = typeof payload === 'string' || payload instanceof ArrayBuffer || ArrayBuffer.isView(payload)
        ? payload
        : JSON.stringify(payload);
      ws.send(wire as any); return true;
    } catch { return false; }
  }, []);

  const reconnect = useCallback(() => {
    manualRef.current = false; attemptsRef.current = 0; clearTimer();
    const gen = ++effectIdRef.current; connectRef.current();
    return gen;
  }, []);

  const close = useCallback(() => {
    manualRef.current = true; clearTimer();
    setStatus('closed');
    const ws = wsRef.current; wsRef.current = null;
    if (ws) { ws.onclose = null; try { ws.close(); } catch { /* ignore */ } }
  }, []);

  return { status, cursor, lastError, send, reconnect, close };
}
