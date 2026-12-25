import React, { useEffect, useState } from 'react';
export type Route = { name: string; id?: string; sub?: string; query?: string };
export function parseHash(): Route {
  const raw = location.hash.replace(/^#\/?/, '');
  const [path, query] = raw.split('?');
  const seg = path.split('/').filter(Boolean);
  if (!seg.length) return { name: 'hall' };
  if (seg[0] === 'meeting' && seg[1]) return { name: 'meeting', id: seg[1] };
  if (seg[0] === 'review' && seg[1]) return { name: 'review', id: seg[1] };
  if (seg[0] === 'templates') return { name: seg[1] ? 'template' : 'templates', id: seg[1], sub: seg[2], query };
  if (seg[0] === 'copies' && seg[1]) return { name: 'copy', id: seg[1], sub: seg[2] };
  if (seg[0] === 'copies') return { name: 'copies' };
  if (seg[0] === 'practice') return { name: 'practice', query };
  return { name: seg[0], id: seg[1], query };
}
export function useRoute() {
  const [route, setRoute] = useState<Route>(parseHash());
  useEffect(() => { const f = () => setRoute(parseHash()); window.addEventListener('hashchange', f); return () => window.removeEventListener('hashchange', f); }, []);
  return route;
}
export function go(to: string, _replace?: boolean) { if (location.hash === '#' + to) window.dispatchEvent(new HashChangeEvent('hashchange')); else location.hash = to; }
export function toast(msg: string, _kind?: string) { window.dispatchEvent(new CustomEvent('sa-toast', { detail: msg })); }
export function ToastHost() {
  const [m, setM] = useState('');
  useEffect(() => { let t: any; const f = (e: any) => { setM(e.detail); clearTimeout(t); t = setTimeout(() => setM(''), 2800); }; window.addEventListener('sa-toast', f); return () => { window.removeEventListener('sa-toast', f); clearTimeout(t); }; }, []);
  if (!m) return null; return <div className="toast">{m}</div>;
}
export function Modal({ title, children, onClose, wide }: { title: string; children: React.ReactNode; onClose: () => void; wide?: boolean }) {
  return <div className="modal-mask" onClick={e => { if (e.target === e.currentTarget) onClose(); }}><div className="modal" style={wide ? { maxWidth: 760 } : undefined}><div className="card-h"><h3>{title}</h3><button className="btn ghost sm" onClick={onClose}>关闭</button></div>{children}</div></div>;
}
export function Loading({ text = '正在整理…' }: { text?: string }) { return <div className="empty"><div className="serif">{text}</div></div>; }
export function ErrorBox({ msg }: { msg: string }) { return msg ? <div className="alert err">{msg}</div> : null; }
export function Empty({ icon, text }: { icon?: React.ReactNode; text: string }) { return <div className="empty">{icon}{<div>{text}</div>}</div>; }
export function Tag({ children, color = '' }: { children: React.ReactNode; color?: string }) { return <span className={'tag ' + color}>{children}</span>; }
export const COVERS: Record<string, { bg: string; ink: string; glyph: string }> = {
  forest: { bg: 'linear-gradient(135deg,#1d4637,#2f6b55)', ink: '#e9f2ea', glyph: '森' },
  ember: { bg: 'linear-gradient(135deg,#5b2a1c,#a8562a)', ink: '#fbead7', glyph: '焰' },
  sage: { bg: 'linear-gradient(135deg,#496455,#86a086)', ink: '#f3f6ec', glyph: '川' },
  ocean: { bg: 'linear-gradient(135deg,#1f3d57,#3d6a86)', ink: '#eaf2f7', glyph: '海' },
  plum: { bg: 'linear-gradient(135deg,#4a2a48,#7e4b6d)', ink: '#f7ebf2', glyph: '梅' },
  gold: { bg: 'linear-gradient(135deg,#6d4e1d,#b48a3c)', ink: '#fbf3df', glyph: '金' },
  ink: { bg: 'linear-gradient(135deg,#1c2a33,#364b59)', ink: '#eef2f4', glyph: '墨' },
};
export function coverOf(key?: string) { return COVERS[key || 'forest'] || COVERS.forest; }
export const STAGE_LABEL: Record<number, string> = { 1: '基础表达', 2: '高压沟通', 3: '复杂决策' };
export function statusLabel(s?: string) {
  return ({ draft: '草稿', active: '进行中', running: '进行中', ended: '已结束', completed: '已完成', paused: '已暂停', pending: '待处理', answered: '已回答', skipped: '已跳过', abandoned: '已放弃' } as Record<string, string>)[s || ''] || s || '—';
}
export function downloadText(filename: string, text: string, type = 'text/plain;charset=utf-8') {
  const blob = new Blob([text], { type }); const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = filename; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
