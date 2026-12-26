import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Mic, Square, Send, Timer, Users, Volume2, VolumeX, Lightbulb, LogOut, ArrowLeft, AlertCircle, Play,
  MessageSquare, ShieldCheck, UserPlus, Trash2, UserMinus, RefreshCw,
} from 'lucide-react';
import { get, post, patch, del, errMsg, fmtTime } from '../api';
import { go, toast, Tag, Loading, ErrorBox, STAGE_LABEL } from '../ui';
import { useMeetingRoom } from '../hooks/useMeetingRoom';
import { useMicrophone } from '../hooks/useMicrophone';
import { useSpeechPlayback } from '../hooks/useSpeechPlayback';
import { wsMessage } from '../types';
import type { MeetingMembers, SpeechAsset, VoiceCapabilities, VoicePlaybackResult } from '../types';

const uid = () => (crypto as any).randomUUID ? crypto.randomUUID() : 'id-' + Date.now() + '-' + Math.random().toString(36).slice(2);
const mmss = (s: number) => `${String(Math.floor(Math.max(0, s) / 60)).padStart(2, '0')}:${String(Math.max(0, s) % 60).padStart(2, '0')}`;

const VOICE_TEXT: Record<string, string> = {
  voiceprint_unavailable: '这个角色还没有可用的声纹绑定，已仅显示文字',
  voiceprint_not_ready: '声纹模型尚未就绪，可稍后重试',
  voice_disabled: '语音能力未启用，已仅显示文字',
  provider_unavailable: '语音服务暂时不可用，请稍后重试',
  tts_failed: '角色语音合成失败，可重试或继续看文字',
  synthesis_failed: '角色语音合成失败，可重试或继续看文字',
  tts_text_too_long: '这段回复较长，已仅显示文字',
  turn_not_ai: '只有 AI 角色的回复可以生成语音',
  meeting_ended: '会议已结束',
  meeting_not_running: '会议尚未开始或已结束',
  meeting_not_found: '会议不存在或你已被移出',
  invalid_credentials: '登录已过期，请重新登录',
  not_authenticated: '登录已过期，请重新登录',
  rate_limited: '操作太频繁，请稍后再试',
  audio_too_large: '这段语音太长了，请短一点再说',
  voiceprint_revoked: '该声纹已撤回，不能继续使用',
  voice_binding_not_found: '该角色声纹绑定已失效，请重新绑定',
  empty_text: '没有可朗读的文字',
  capture_in_progress: '上一段语音还在处理中，请稍候',
  no_active_capture: '当前没有正在进行的发音',
  capture_too_long: '单次语音发言过长，已自动停止',
};

function voiceFailureText(code?: string, message?: string, fallback = '语音暂不可用，请稍后重试') {
  const mapped = code ? VOICE_TEXT[code] : '';
  if (mapped) return mapped;
  if (message) return message;
  if (code) return wsMessage(code, undefined, fallback);
  return fallback;
}

const SYSTEM_KINDS = new Set(['system', 'system_note']);
const isMemberActor = (actor?: string) => typeof actor === 'string' && actor.startsWith('member:');

/** Private voice playback + ASR controls for one AI turn. All audio comes through the authenticated hook. */
function VoiceControls({ turn, asset, failed, synthBusy, playing, isOwner, onSynthesize, playingInfo, onPlay, onStop, onResume, voiceprint, bound, ttsUsable }: {
  turn: any; asset?: SpeechAsset; failed?: string; synthBusy: boolean; playing: boolean; isOwner: boolean;
  onSynthesize: () => void; playingInfo: any; onPlay: () => void; onStop: () => void; onResume: () => void; voiceprint?: boolean;
  /** null while the owner's bindings are loading; false when this role has no authorized voiceprint binding. */
  bound: boolean | null; ttsUsable: boolean;
}) {
  const status = playingInfo?.status as string | undefined;
  const showRow = isOwner || !!asset;
  if (!showRow) return null;
  const label = status === 'paused' ? '再次播放' : status === 'error' ? '重试播放' : turn.status === 'finished' ? '重播' : '播放';
  const busy = status === 'loading';
  return <div style={{ marginTop: 6 }}>
    <div className="row wrap" style={{ gap: 6, alignItems: 'center' }}>
      {asset && <>
        {busy && <span className="tiny muted"><span className="spin" style={{ display: 'inline-block', width: 11, height: 11, verticalAlign: -1, marginRight: 4 }} />语音加载中…</span>}
        {!busy && status !== 'playing' && status !== 'blocked' && <button className="btn sm ghost" title={label} onClick={onPlay}><Play size={13} /> {label}</button>}
        {status === 'playing' && <>
          <span className="tiny" style={{ color: '#2f6b55' }}><Volume2 size={13} style={{ verticalAlign: -2 }} /> 播放中 {Math.floor((playingInfo?.currentMs || 0) / 1000)}s / {Math.max(1, Math.round((asset.duration_ms || playingInfo?.durationMs || 0) / 1000))}s</span>
          <button className="btn sm ghost" title="停止播放，记为打断" onClick={onStop}><Square size={11} fill="currentColor" /> 停止</button>
        </>}
        {status === 'blocked' && <button className="btn sm accent" title="浏览器拦截了自动播放，点击后开始播放" onClick={onResume}><Play size={13} /> 点击播放（浏览器已拦截自动播放）</button>}
        {status === 'ended' && <span className="tiny muted"><Volume2 size={13} style={{ verticalAlign: -2 }} /> 已播完</span>}
        {status === 'paused' && <span className="tiny muted">已停止，可再次播放</span>}
        {status === 'error' && <span className="tiny" style={{ color: '#b23a2f' }}>{playingInfo?.error || '播放失败'}</span>}
        {!playingInfo && !playing && turn.status === 'finished' && <span className="pill" style={{ padding: '1px 7px', fontSize: 11 }}>已听完</span>}
        {!playingInfo && !playing && turn.status === 'interrupted' && <span className="pill" style={{ padding: '1px 7px', fontSize: 11 }}>曾被打断</span>}
        {voiceprint === false && <span className="tiny muted">普通音色</span>}
      </>}
      {!asset && isOwner && <>
        {!ttsUsable
          ? <span className="tiny muted"><VolumeX size={13} style={{ verticalAlign: -2 }} /> 语音合成服务当前不可用，仅显示文字</span>
          : bound === null
            ? <span className="tiny muted">正在检查声纹绑定…</span>
            : synthBusy
          ? <span className="tiny muted"><span className="spin" style={{ display: 'inline-block', width: 11, height: 11, verticalAlign: -1, marginRight: 5 }} />正在生成角色语音…</span>
          : <button className="btn sm ghost" title={bound === false ? '用通用音色播报这段发言' : '生成角色语音并播放'} onClick={onSynthesize}><RefreshCw size={13} /> {failed ? '重新生成语音' : bound === false ? '生成播报语音' : '生成角色语音'}</button>}
        {failed && !synthBusy && <span className="tiny" style={{ color: '#9a5b1c' }}>{failed}</span>}
      </>}
    </div>
    {asset && failed && !synthBusy && isOwner && ttsUsable && <div className="row wrap" style={{ gap: 6, marginTop: 4 }}>
      <span className="tiny" style={{ color: '#9a5b1c' }}>{failed}</span>
      <button className="btn sm ghost" title="重新生成角色语音" onClick={onSynthesize}><RefreshCw size={13} /> 重新生成语音</button>
    </div>}
  </div>;
}

interface MembersCardProps {
  members: MeetingMembers | null;
  membersLoading: boolean;
  isOwner: boolean;
  currentUserId?: string;
  inviteEmail: string;
  onInviteEmail: (v: string) => void;
  inviting: boolean;
  onInvite: () => void;
  onRemove: (uid: string) => void;
  removingUid: string | null;
  onLeave: () => void;
  leaving: boolean;
  onRefresh: () => void;
}

/** Owner can invite/remove registered members; a member sees who is present and can leave. */
function MembersCard(p: MembersCardProps) {
  const { members, isOwner, currentUserId } = p;
  const owner = members?.owner;
  const items = members?.items || [];
  const online = members?.online || [];
  const dot = (uid?: string) => !!uid && online.includes(uid);
  return <div className="card pad-sm">
    <div className="card-h" style={{ marginBottom: 8 }}>
      <h3 className="card-title" style={{ fontSize: 14 }}><Users size={15} color="#dd8b2e" /> 会议成员{members ? ` · ${1 + items.length} 人` : ''}</h3>
      <button className="btn sm ghost" title="刷新成员" aria-label="刷新成员" onClick={p.onRefresh} disabled={p.membersLoading}><RefreshCw size={13} /></button>
    </div>
    {!members && <div className="small muted">{p.membersLoading ? '正在加载成员…' : '暂时无法获取成员列表'}</div>}
    {members && <>
      {owner && <div className="row" style={{ gap: 8, padding: '6px 0', borderBottom: '1px solid #f0ece2', alignItems: 'center' }}>
        <div className="role-dot" style={{ background: '#2f6b55', width: 26, height: 26, fontSize: 11 }}>{(owner.name || '?')[0]}</div>
        <div className="grow" style={{ minWidth: 0 }}>
          <div className="row wrap" style={{ gap: 6 }}>
            <span className="strong small">{owner.name}</span><Tag color="green">主持人</Tag>
            <span className="tiny" style={{ color: dot(owner.user_id) ? '#2f6b55' : '#9a958a' }}>{dot(owner.user_id) ? '● 在线' : '○ 离线'}</span>
          </div>
          {owner.email && <div className="tiny muted" style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{owner.email}</div>}
        </div>
      </div>}
      {items.map((mem) => <div key={mem.user_id} className="row" style={{ gap: 8, padding: '6px 0', borderBottom: '1px solid #f0ece2', alignItems: 'center' }}>
        <div className="role-dot" style={{ background: '#5c7a8a', width: 26, height: 26, fontSize: 11 }}>{(mem.name || '?')[0]}</div>
        <div className="grow" style={{ minWidth: 0 }}>
          <div className="row wrap" style={{ gap: 6 }}>
            <span className="strong small">{mem.name}</span><Tag>成员</Tag>
            {mem.user_id === currentUserId && <span className="pill" style={{ padding: '1px 6px', fontSize: 10 }}>我</span>}
            <span className="tiny" style={{ color: dot(mem.user_id) ? '#2f6b55' : '#9a958a' }}>{dot(mem.user_id) ? '● 在线' : '○ 离线'}</span>
          </div>
          {mem.email && <div className="tiny muted" style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{mem.email}</div>}
        </div>
        {isOwner && mem.user_id !== currentUserId && <button className="btn sm ghost" title={`移除 ${mem.name}`} aria-label={`移除 ${mem.name}`} disabled={p.removingUid === mem.user_id} onClick={() => p.onRemove(mem.user_id)}><Trash2 size={13} /></button>}
      </div>)}
      {items.length === 0 && <div className="small muted" style={{ marginTop: 6 }}>还没有受邀成员</div>}
      {isOwner ? <form className="row" style={{ gap: 6, marginTop: 10 }} onSubmit={(e) => { e.preventDefault(); if (!p.inviting) p.onInvite(); }}>
        <input className="input" style={{ flex: 1, minWidth: 0 }} type="email" aria-label="邀请成员邮箱" placeholder="受邀成员的注册邮箱" value={p.inviteEmail} onChange={(e) => p.onInviteEmail(e.target.value)} disabled={p.inviting} />
        <button className="btn sm accent" type="submit" disabled={p.inviting || !p.inviteEmail.trim()}><UserPlus size={13} /> {p.inviting ? '邀请中…' : '邀请成员'}</button>
      </form> : <button className="btn sm danger block" style={{ marginTop: 10 }} disabled={p.leaving} onClick={p.onLeave}><UserMinus size={13} /> {p.leaving ? '正在离开…' : '离开会议'}</button>}
    </>}
  </div>;
}

interface StageLobbyProps {
  m: any; isOwner: boolean; onStarted: (r: any) => void; memberProps: MembersCardProps;
}

function StageLobby({ m, isOwner, onStarted, memberProps }: StageLobbyProps) {
  const [busy, setBusy] = useState(false); const [err, setErr] = useState(''); const cfg = m.public_config || {}; const role = m.role || {};
  const start = async () => { if (!isOwner) return; setBusy(true); setErr(''); try { const r = await post(`/meetings/${m.id}/start`, {}); onStarted(r); toast('会议开始，请先开口吧'); } catch (e) { setErr(errMsg(e)); } finally { setBusy(false); } };
  return <div className="page" style={{ maxWidth: 920 }}>
    <button className="btn sm ghost mb" onClick={() => go('/')}><ArrowLeft size={14} /> 返回大厅</button>
    <div className="detail-hero" style={{ background: 'linear-gradient(135deg,#16302a,#255142)', color: '#f6f1e4', padding: 32 }}>
      <div className="eyebrow" style={{ color: '#e4b06b' }}>{isOwner ? 'PREPARING · 会前准备' : 'PREPARING · 等待主持人开始'}</div><h1 style={{ fontSize: 32, color: '#fbf7ee' }}>{m.title}</h1><p style={{ color: '#dfe8df', maxWidth: 620 }}>{cfg.scenario || cfg.summary || '深呼吸。你不是来表演完美答案的，而是来把真实的问题弄清楚。'}</p>
      <div className="row wrap" style={{ gap: 8, marginTop: 14 }}>{isOwner && <Tag color="amber">你扮演：{role.name || m.role_name || '参会者'}{role.title ? ` · ${role.title}` : ''}</Tag>}{!isOwner && <Tag color="amber">你是受邀成员，将使用麦克风语音发言</Tag>}<Tag color="ink">情境变体 {m.variant_key || 'A'}</Tag><Tag color="ink">{Math.round((m.remaining_sec || 1500) / 60)} 分钟 · 最多 {m.max_turns} 轮</Tag></div>
    </div>
    <ErrorBox msg={err} />
    <div className="grid g-2-1 mt">
      <div>{isOwner ? <div className="card pad"><h3 className="card-title serif"><ShieldCheck size={16} /> 你已知的信息</h3><p style={{ marginTop: 8, lineHeight: 1.9 }}>{role.bio || cfg.bio || '请依据你的角色身份与目标开始对话。'}</p>{role.stance && <p style={{ marginTop: 6 }}><strong>你的立场：</strong>{role.stance}</p>}{role.constraints && <p style={{ marginTop: 4 }}><strong>需要注意：</strong>{role.constraints}</p>}
        {(cfg.goal || role.goal) && <div className="card pad-sm mt" style={{ background: '#fbf3e5' }}><div className="eyebrow" style={{ color: '#b96617' }}>本场目标</div><div style={{ marginTop: 5, lineHeight: 1.8 }}>{role.goal || cfg.goal}</div></div>}
        {(cfg.public_facts || []).length > 0 && <><div className="eyebrow" style={{ marginTop: 16, color: '#b96617' }}>公开资料</div>{cfg.public_facts.map((f: any, i: number) => <div key={i} className="card pad-sm mt-sm" style={{ background: '#faf8f2' }}><strong>{typeof f === 'string' ? '资料' : f.label}</strong><div className="small muted" style={{ marginTop: 3 }}>{typeof f === 'string' ? f : f.text}</div></div>)}</>}
        {(cfg.rules || []).length > 0 && <><div className="eyebrow" style={{ marginTop: 16, color: '#b96617' }}>会场规则</div>{cfg.rules.map((r: any, i: number) => <div key={i} className="small" style={{ marginTop: 5 }}>· <strong>{r.name}</strong>：{r.value}</div>)}</>}
        {(cfg.agenda || []).length > 0 && <><div className="eyebrow" style={{ marginTop: 16, color: '#b96617' }}>会议议程</div>{cfg.agenda.map((a: any, i: number) => <div key={i} className="small" style={{ marginTop: 5 }}>{i + 1}. {a.title}（{a.minutes} 分钟）<span className="muted"> — {a.description}</span></div>)}</>}
      </div> : <div className="card pad"><h3 className="card-title serif"><Mic size={16} /> 参会须知</h3><p style={{ marginTop: 8, lineHeight: 1.9 }}>你受邀参加「{m.title}」。会议开始后，你可以在会场中按下麦克风、对着设备说话，识别结果会作为你的发言进入会议记录并让其他参会者看到。</p><div className="card pad-sm mt" style={{ background: '#fbf3e5' }}><div className="eyebrow" style={{ color: '#b96617' }}>请留意</div><div className="small" style={{ marginTop: 5, lineHeight: 1.8 }}>· 开始前可以先允许浏览器使用麦克风、检查输入设备。<br />· 会议进行中保持页面打开；断线后会自动重连。<br />· 如被主持人移除，将无法继续进入这场会议。</div></div></div>}</div>
      <div><div className="card pad"><h3 className="card-title serif"><Users size={15} /> 与会者</h3>{(m.participants || []).map((p: any) => <div key={p.id} className="row" style={{ gap: 8, marginTop: 10 }}><div className="role-dot" style={{ background: p.color || '#2f6b55' }}>{(p.name || '?')[0]}</div><div><div className="strong small">{p.name} {p.seat === 'player' && isOwner && <Tag color="green">你</Tag>}{p.seat === 'host' && <Tag>主持</Tag>}</div><div className="tiny muted">{p.title || '参会者'}</div></div></div>)}</div>
        <div className="mt"><MembersCard {...memberProps} /></div>
        {isOwner && <div className="card pad-sm mt"><div className="small muted" style={{ lineHeight: 1.8 }}><MessageSquare size={13} style={{ verticalAlign: -2 }} /> 文字或语音均可参会；AI 同伴会按各自立场回应，卡住时可以点「提示」。可以先把已注册的成员邀请进来，再开始会议。</div><button className="btn accent block" style={{ marginTop: 12 }} disabled={busy} onClick={start}><Play size={15} /> {busy ? '正在开启会场…' : '我准备好了，开始会议'}</button></div>}
        {!isOwner && <div className="card pad-sm mt"><div className="small muted" style={{ lineHeight: 1.8 }}><MessageSquare size={13} style={{ verticalAlign: -2 }} /> 等待主持人开始会议，开始后会场会自动进入，无需刷新页面。</div></div>}
      </div>
    </div>
  </div>;
}

export default function Meeting({ id, user }: { id: string; user: any }) {
  const [m, setM] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState('');
  const [text, setText] = useState('');
  const [sending, setSending] = useState(false);
  const [thinking, setThinking] = useState(false);
  const [left, setLeft] = useState(0);
  const [tips, setTips] = useState<string[]>([]);
  const [showTips, setShowTips] = useState(false);
  const [sugLoading, setSugLoading] = useState(false);
  const [question, setQuestion] = useState<any>(null);
  const [answerText, setAnswerText] = useState('');
  const [answering, setAnswering] = useState(false);
  const [ending, setEnding] = useState(false);
  const [accessRole, setAccessRole] = useState<'owner' | 'member'>('owner');
  const [caps, setCaps] = useState<VoiceCapabilities | null>(null);
  const [capsChecked, setCapsChecked] = useState(false);
  const [boundRoles, setBoundRoles] = useState<Set<string> | null>(null);
  const [assets, setAssets] = useState<Record<string, SpeechAsset>>({});
  const [synthTurn, setSynthTurn] = useState<string | null>(null);
  const [voiceFailed, setVoiceFailed] = useState<Record<string, string>>({});
  const [notice, setNotice] = useState('');
  const [autoVoice, setAutoVoice] = useState(() => { try { return localStorage.getItem('sa_auto_voice') !== '0'; } catch { return true; } });
  const [autoReply, setAutoReply] = useState(() => { try { return localStorage.getItem('sa_auto_reply') !== '0'; } catch { return true; } });
  const [members, setMembers] = useState<MeetingMembers | null>(null);
  const [membersLoading, setMembersLoading] = useState(false);
  const [inviteEmail, setInviteEmail] = useState('');
  const [inviting, setInviting] = useState(false);
  const [removingUid, setRemovingUid] = useState<string | null>(null);
  const [leaving, setLeaving] = useState(false);
  const [removedNotice, setRemovedNotice] = useState('');
  const endRef = useRef<HTMLDivElement | null>(null);
  const inflightRef = useRef<Set<string>>(new Set());
  const attemptedRef = useRef<Set<string>>(new Set());
  const openedRef = useRef<string | null>(null);
  const timerFiredRef = useRef<string | null>(null);
  const refreshTimerRef = useRef<number | null>(null);
  const loadRef = useRef<(silent?: boolean) => Promise<any>>(() => Promise.resolve(null));
  const membersRef = useRef<() => Promise<void>>(() => Promise.resolve());
  const msgRef = useRef<(msg: any) => void>(() => {});
  const roomRef = useRef<any>(null);
  const accessRef = useRef<'owner' | 'member'>('owner');
  const autoVoiceRef = useRef(true);
  const autoReplyRef = useRef(true);
  const autoReplyBusyRef = useRef(false);
  const initialTurnsRef = useRef<Set<string> | null>(null);
  const autoQueueRef = useRef<string[]>([]);
  const queueRunningRef = useRef(false);
  const drainAutoRef = useRef<() => void>(() => {});
  const bindingsMeetingRef = useRef<string | null>(null);

  const load = useCallback(async (silent = false): Promise<any> => {
    try {
      if (!silent) setLoading(true);
      const r = await get('/meetings/' + id);
      setM(r);
      if (initialTurnsRef.current === null) initialTurnsRef.current = new Set((r.turns || []).map((t: any) => t.id));
      setAccessRole(r.access_role === 'member' ? 'member' : 'owner');
      setLeft(r.remaining_sec ?? 0);
      if ((r.remaining_sec ?? 0) > 0) timerFiredRef.current = null;
      const q = (r.questions || []).find((x: any) => x.status === 'pending' || x.status === 'open');
      setQuestion(q || null);
      setErr('');
      return r;
    } catch (e: any) {
      if (!silent) setErr(errMsg(e));
      return null;
    } finally {
      if (!silent) setLoading(false);
    }
  }, [id]);
  loadRef.current = load;

  const loadMembers = useCallback(async () => {
    setMembersLoading(true);
    try {
      const r = await get(`/meetings/${id}/members`);
      setMembers(r);
    } catch {
      /* A removed member may lose access before the socket close arrives; the room handles that notice. */
    } finally {
      setMembersLoading(false);
    }
  }, [id]);
  membersRef.current = loadMembers;

  const scheduleRefresh = useCallback(() => {
    if (refreshTimerRef.current !== null) return;
    refreshTimerRef.current = window.setTimeout(() => {
      refreshTimerRef.current = null;
      void loadRef.current(true);
    }, 140);
  }, []);

  useEffect(() => () => {
    if (refreshTimerRef.current !== null) { window.clearTimeout(refreshTimerRef.current); refreshTimerRef.current = null; }
  }, []);

  useEffect(() => {
    let alive = true;
    (async () => {
      const r = await load();
      if (!alive || !r) return;
      if (r.status === 'running' && r.access_role !== 'member' && (r.turns || []).length === 0 && openedRef.current !== id) {
        openedRef.current = id;
        try {
          const res = await post(`/meetings/${id}/ai/reply`, {});
          if (!alive) return;
          if (res?.meeting) { setM(res.meeting); setLeft(res.meeting.remaining_sec ?? 0); }
          if (res?.question) setQuestion(res.question);
        } catch (e: any) {
          if (alive) setErr(errMsg(e));
        }
      }
    })();
    return () => { alive = false; };
  }, [id, load]);

  useEffect(() => { void loadMembers(); }, [loadMembers]);

  // Guests waiting in the lobby are not on the room socket yet. Poll the meeting
  // while it is preparing so the host starting it moves everyone into the room.
  useEffect(() => {
    if (m?.status !== 'preparing') return;
    const timer = window.setInterval(() => { void loadRef.current(true); }, 1500);
    return () => window.clearInterval(timer);
  }, [m?.status]);

  useEffect(() => {
    let alive = true;
    get('/voice/capabilities')
      .then((r) => {
        if (!alive) return;
        setCaps(r);
        try {
          if (localStorage.getItem('sa_auto_voice') === null && (r as any).broadcast_default === false) setAutoVoice(false);
          if (localStorage.getItem('sa_auto_reply') === null && (r as any).auto_reply_default === false) setAutoReply(false);
        } catch { /* storage may be unavailable */ }
      })
      .catch(() => { /* fall back to letting the synthesis endpoint decide */ })
      .finally(() => { if (alive) setCapsChecked(true); });
    return () => { alive = false; };
  }, []);

  // Which non-player roles have an authorized voiceprint on this meeting's copy/template? The backend
  // freezes bindings on start; this read-only lookup lets the owner UI avoid futile generic-TTS calls.
  useEffect(() => {
    if (!m?.id || m.status !== 'running' || bindingsMeetingRef.current === m.id) return;
    bindingsMeetingRef.current = m.id;
    const mid = m.id; const copyId = m.personal_copy_id; const templateId = m.template_id;
    (async () => {
      const roles = new Set<string>();
      const collect = async (scope: 'copy' | 'template', targetId: string) => {
        try {
          const r = await get(`/voice-bindings?scope=${scope}&target_id=${encodeURIComponent(targetId)}`);
          for (const b of r?.items || []) if (b?.role_id && b.authorized === true) roles.add(String(b.role_id));
        } catch { /* treat as no known binding for this source */ }
      };
      if (copyId) await collect('copy', copyId);
      if (templateId) await collect('template', templateId);
      if (bindingsMeetingRef.current === mid) setBoundRoles(roles);
    })();
  }, [m?.id, m?.status, m?.personal_copy_id, m?.template_id]);

  const registerAsset = useCallback((turnId: string, asset: SpeechAsset) => {
    setAssets((prev) => ({ ...prev, [turnId]: { ...prev[turnId], ...asset, id: asset.id } }));
    setVoiceFailed((prev) => { if (!(turnId in prev)) return prev; const next = { ...prev }; delete next[turnId]; return next; });
  }, []);

  const room = useMeetingRoom({ meetingId: id, onMessage: (msg) => msgRef.current(msg) });
  roomRef.current = room;

  const maxSec = Math.max(5, Number(caps?.max_capture_seconds) > 0 ? Number(caps?.max_capture_seconds) : 120);
  const mic = useMicrophone({ send: room.send, maxSeconds: maxSec, connected: room.status === 'open', mode: accessRole === 'member' ? 'utterance' : 'dictation' });

  const playback = useSpeechPlayback({
    meetingId: id,
    onReported: (_result: VoicePlaybackResult) => { scheduleRefresh(); },
    onError: (message) => { toast(message, 'err'); },
  });

  const synth = useCallback(async (turnId: string, autoplay = true, forcePlay = false, wait = false) => {
    if (!turnId) return;
    if (inflightRef.current.has(turnId)) return;
    inflightRef.current.add(turnId);
    setSynthTurn((prev) => prev === turnId ? prev : turnId);
    setVoiceFailed((prev) => { if (!(turnId in prev)) return prev; const next = { ...prev }; delete next[turnId]; return next; });
    setNotice('');
    try {
      const asset: SpeechAsset = await post(`/meetings/${id}/turns/${turnId}/voice`, {});
      if (!asset?.id) throw new Error('voice asset missing');
      registerAsset(turnId, asset);
      if (autoplay && (forcePlay || autoVoiceRef.current)) await playback.play(turnId, asset, { wait });
    } catch (e: any) {
      const message = voiceFailureText(e?.code, e?.message, '角色语音合成失败，可重试或继续看文字');
      setVoiceFailed((prev) => ({ ...prev, [turnId]: message }));
      if (autoplay) setNotice(message);
    } finally {
      inflightRef.current.delete(turnId);
      setSynthTurn((prev) => prev === turnId ? null : prev);
    }
  }, [id, registerAsset, playback.play]);

  const synthRef = useRef(synth);
  synthRef.current = synth;

  // Play newly arrived turns one after another (speaker -> AI reply), rather than
  // interrupting the speaker's broadcast the moment the AI answer lands.
  const enqueueAuto = useCallback((turnId: string) => {
    if (!turnId || autoQueueRef.current.includes(turnId)) return;
    autoQueueRef.current.push(turnId);
    drainAutoRef.current();
  }, []);
  drainAutoRef.current = () => {
    if (queueRunningRef.current) return;
    queueRunningRef.current = true;
    void (async () => {
      try {
        while (autoQueueRef.current.length) {
          const id = autoQueueRef.current.shift()!;
          if (!autoVoiceRef.current) continue;
          await synthRef.current(id, true, false, true);
        }
      } finally {
        queueRunningRef.current = false;
        if (autoQueueRef.current.length && autoVoiceRef.current) drainAutoRef.current();
      }
    })();
  };

  // Reflect persisted turns.meta.voice and voice.* events (works for full snapshots and replayed frames).
  useEffect(() => {
    const turns: any[] = m?.turns || [];
    if (turns.length) {
      setAssets((prev) => {
        let next = prev; let changed = false;
        for (const t of turns) {
          const v = t?.meta?.voice;
          if (v?.asset_id && (!v.state || v.state === 'ready')) {
            if (!next[t.id] || next[t.id].id !== v.asset_id) {
              next = { ...next, [t.id]: { id: v.asset_id, turn_id: t.id, duration_ms: t.duration_ms, is_voiceprint: v.is_voiceprint, status: 'ready' } };
              changed = true;
            }
          }
        }
        return changed ? next : prev;
      });
    }
    const events: any[] = m?.events || [];
    const latest: Record<string, { type: string; payload: any }> = {};
    for (const e of events) {
      if (e.type !== 'voice.ready' && e.type !== 'voice.failed') continue;
      const payload = e.payload || {};
      const turnId = payload.turn_id || e.turn_id;
      if (turnId) latest[turnId] = { type: e.type, payload };
    }
    if (Object.keys(latest).length) {
      setVoiceFailed((prev) => {
        const next = { ...prev }; let changed = false;
        for (const [turnId, item] of Object.entries(latest)) {
          if (item.type === 'voice.failed') {
            const message = voiceFailureText(item.payload.error_code || item.payload.code, item.payload.message);
            if (next[turnId] !== message) { next[turnId] = message; changed = true; }
          } else if (next[turnId] !== undefined) {
            delete next[turnId]; changed = true;
          }
        }
        return changed ? next : prev;
      });
    }
  }, [m?.turns, m?.events]);

  useEffect(() => {
    accessRef.current = accessRole; autoVoiceRef.current = autoVoice; autoReplyRef.current = autoReply;
  }, [accessRole, autoVoice, autoReply]);

  const isOwner = accessRole !== 'member';

  const ttsUsable = !caps || (caps.enabled && caps.tts_available);

  // Broadcast newly arrived utterances (the speaker and AI replies) one by one while enabled.
  useEffect(() => {
    if (!m || m.status !== 'running' || room.status !== 'open') return;
    if (!capsChecked || !ttsUsable || initialTurnsRef.current === null) return;
    const turns: any[] = m.turns || [];
    if (!turns.length) return;
    // While broadcast is muted, consume new turns silently so re-enabling does not replay a backlog.
    if (!autoVoice) {
      for (const t of turns) if (t?.id && !initialTurnsRef.current.has(t.id)) attemptedRef.current.add(t.id);
      return;
    }
    const events: any[] = m.events || [];
    for (const t of turns) {
      if (!t?.id || initialTurnsRef.current.has(t.id) || t.actor === 'system') continue;
      if (!String(t.text || '').trim()) continue;
      if (assets[t.id] || inflightRef.current.has(t.id) || attemptedRef.current.has(t.id)) continue;
      const already = events.some((e) => (e.type === 'voice.failed' || e.type === 'voice.ready') && (e.turn_id === t.id || e.payload?.turn_id === t.id));
      if (already) continue;
      attemptedRef.current.add(t.id);
      enqueueAuto(t.id);
    }
  }, [m, autoVoice, room.status, assets, capsChecked, ttsUsable, enqueueAuto]);

  useEffect(() => {
    if (room.status === 'open') { void loadMembers(); }
    if (room.status === 'closed' && room.lastError) setRemovedNotice(room.lastError);
  }, [room.status, room.lastError, loadMembers]);

  useEffect(() => {
    if (m?.status === 'ended' || m?.status === 'completed') {
      roomRef.current?.close?.();
      playback.stop(true);
    }
  }, [m?.status, playback.stop]);

  useEffect(() => {
    if (!m || m.status !== 'running' || left <= 0) return;
    const t = window.setInterval(() => {
      setLeft((v) => {
        if (v <= 1) {
          window.clearInterval(t);
          if (accessRef.current !== 'member' && timerFiredRef.current !== m.id) {
            timerFiredRef.current = m.id;
            void patch(`/meetings/${m.id}/timer`, { remaining_sec: 0 }).catch(() => {});
          }
          return 0;
        }
        return v - 1;
      });
    }, 1000);
    return () => window.clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [m?.id, m?.status]);

  const turnCount = (m?.turns || []).length;
  useEffect(() => {
    endRef.current?.scrollIntoView({ block: 'nearest' });
  }, [turnCount, mic.interimText, thinking, synthTurn]);

  function handleFrame(raw: any) {
    const box = raw?.payload && typeof raw.payload === 'object' ? raw.payload : raw;
    const evt = box?.event;
    const typ = evt?.type || box?.type;
    if (!typ || typ === 'frame') { scheduleRefresh(); return; }
    const payload = evt?.payload || {};
    if (typ === 'voice.ready') {
      const turnId = payload.turn_id || box.turn_id || raw?.turn_id;
      const aid = payload.asset_id || payload.id;
      if (turnId && aid) registerAsset(turnId, { id: aid, turn_id: turnId, duration_ms: payload.duration_ms, is_voiceprint: payload.is_voiceprint ?? true, status: 'ready' });
      scheduleRefresh();
      return;
    }
    if (typ === 'voice.failed') {
      const turnId = payload.turn_id || box.turn_id || raw?.turn_id;
      if (turnId) {
        const message = voiceFailureText(payload.error_code || payload.code, payload.message);
        setVoiceFailed((prev) => prev[turnId] === message ? prev : { ...prev, [turnId]: message });
        if (accessRef.current !== 'member') setNotice(message);
      }
      scheduleRefresh();
      return;
    }
    if (typ === 'member.joined' || typ === 'member.left' || typ === 'member.removed' || typ === 'member.invited') {
      void loadMembers();
      scheduleRefresh();
      return;
    }
    if (typ === 'system' && payload?.kind === 'ended') {
      void loadRef.current(true);
      scheduleRefresh();
      roomRef.current?.close?.();
      return;
    }
    scheduleRefresh();
  }

  function handleMsg(msg: any) {
    const type = msg?.type;
    if (typeof type !== 'string') return;
    const handled = mic.handleMessage(msg);
    if (type === 'room.snapshot') {
      if (msg.resync_required) return;
      setM((prev: any) => {
        if (!prev) return prev;
        return {
          ...prev,
          title: msg.title ?? prev.title,
          status: msg.status ?? prev.status,
          stage: msg.stage ?? prev.stage,
          participants: Array.isArray(msg.participants) ? msg.participants : prev.participants,
          player_role: msg.player_role ?? prev.player_role,
          events: Array.isArray(msg.events) ? msg.events : prev.events,
          turns: Array.isArray(msg.turns) ? msg.turns : prev.turns,
        };
      });
      if (msg.meeting_id && msg.meeting_id !== id) return;
      if (msg.status === 'running' && msg.access_role) setAccessRole(msg.access_role === 'member' ? 'member' : 'owner');
      scheduleRefresh();
      void loadMembers();
      return;
    }
    if (type === 'frame') { handleFrame(msg); return; }
    // Replayed frames from `snapshot_messages()` are flattened: the persisted payload's `type`
    // (e.g. voice.ready) overwrites the envelope's "frame" type, while `kind` stays "event".
    // Route them through the same frame handler so reconnect replay updates the timeline.
    if (msg.kind === 'event' && msg.event) { handleFrame(msg); return; }
    if (type === 'capture.started' || type === 'capture.committed' || type === 'capture.cancelled' || type === 'transcript.partial') return;
    if (type === 'transcript.final') {
      if (handled || msg.text) {
        if (msg.empty) toast('没有听清，可以再说一次或改用文字');
        else if (isOwner) {
          setText((prev) => prev.trim() ? prev.replace(/\s+$/, '') + ' ' + msg.text : msg.text);
          toast('语音已转成文字，请检查后点击发言');
        } else {
          toast('已记录你的语音发言');
          scheduleRefresh();
          if (autoReplyRef.current && msg.turn_id && !autoReplyBusyRef.current) {
            autoReplyBusyRef.current = true;
            post(`/meetings/${id}/ai/reply`, {}).then((r) => {
              if (r?.meeting) { setM(r.meeting); setLeft(r.meeting.remaining_sec ?? 0); }
              if (r?.question) { setQuestion(r.question); setAnswerText(''); }
            }).catch((e: any) => { toast(errMsg(e), 'err'); }).finally(() => { autoReplyBusyRef.current = false; });
          }
        }
      }
      return;
    }
    if (type === 'capture.error' || type === 'transcript.error' || type === 'error') {
      if (handled) return;
      const message = voiceFailureText(msg.code, msg.message, '语音服务出现问题，请稍后重试');
      setNotice(message);
      toast(message, 'err');
      return;
    }
    if (type === 'closed') {
      const reason = String(msg.reason || '');
      if (reason === 'removed') { setRemovedNotice('你已被移出这场会议'); roomRef.current?.close?.(); }
      else void loadRef.current(true);
      return;
    }
  }
  msgRef.current = handleMsg;

  const ask = async () => {
    if (!isOwner) return;
    const t = text.trim();
    if (!t || sending || thinking) return;
    if (left <= 0) { toast('本场计时已到，请结束会议并生成复盘'); return; }
    setSending(true); setText('');
    let recorded = false;
    try {
      const res = await post(`/meetings/${id}/events`, { type: 'utterance', content: t, payload: { duration_ms: 0, named: false }, client_event_id: uid() });
      recorded = true;
      if (res?.meeting) { setM(res.meeting); setLeft(res.meeting.remaining_sec ?? 0); }
      if (autoReplyRef.current) {
        setThinking(true);
        const r = await post(`/meetings/${id}/ai/reply`, {});
        if (r?.meeting) { setM(r.meeting); setLeft(r.meeting.remaining_sec ?? 0); }
        if (r?.question) { setQuestion(r.question); setAnswerText(''); }
      }
      // The broadcast effect picks up newly written turns for everyone (generic or voiceprint TTS).
    } catch (e: any) {
      toast(errMsg(e), 'err');
      if (!recorded) setText(t);
    } finally {
      setSending(false); setThinking(false);
    }
  };

  const submitAnswer = async (status: 'answered' | 'skipped') => {
    if (!question || answering || !isOwner) return;
    if (status === 'answered' && !answerText.trim()) { toast('请先写下你的回答'); return; }
    setAnswering(true);
    try {
      await post(`/meetings/${id}/questions/${question.id}/answer`, { status, answer: status === 'answered' ? answerText.trim() : null });
      setQuestion(null); setAnswerText('');
      await load(true);
      toast(status === 'answered' ? '已记录你的回答' : '已跳过这个问题');
    } catch (e: any) {
      toast(errMsg(e), 'err');
    } finally { setAnswering(false); }
  };

  const getTips = async () => {
    if (!isOwner || sugLoading) return;
    setSugLoading(true);
    try {
      const r = await get(`/meetings/${id}/suggestions`);
      const arr = r?.tips || r?.suggestions || [];
      setTips(Array.isArray(arr) ? arr.map((x: any) => typeof x === 'string' ? x : (x?.text || x?.tip || x?.content || '')).filter(Boolean) : []);
      setShowTips(true);
    } catch (e: any) { toast(errMsg(e), 'err'); } finally { setSugLoading(false); }
  };

  const finish = async () => {
    if (ending || !isOwner) return;
    if (!confirm('确定结束本次会议吗？结束后将进入总结与复盘。')) return;
    setEnding(true);
    try {
      await post(`/meetings/${id}/end`, {});
      playback.stop(true);
      roomRef.current?.close?.();
      go('/review/' + id);
    } catch (e: any) { toast(errMsg(e), 'err'); setEnding(false); }
  };

  const invite = async () => {
    const email = inviteEmail.trim();
    if (!email || inviting) return;
    setInviting(true);
    try {
      const r = await post(`/meetings/${id}/invite`, { email });
      setInviteEmail('');
      toast(r?.already_member ? '该用户已在会议中' : `已邀请 ${r?.name || email}`);
      await loadMembers();
    } catch (e: any) { toast(errMsg(e), 'err'); } finally { setInviting(false); }
  };

  const removeMember = async (uidValue: string) => {
    if (removingUid) return;
    setRemovingUid(uidValue);
    try {
      await del(`/meetings/${id}/members/${encodeURIComponent(uidValue)}`);
      toast('已移除该成员');
      await loadMembers();
    } catch (e: any) { toast(errMsg(e), 'err'); } finally { setRemovingUid(null); }
  };

  const leave = async () => {
    if (leaving || isOwner) return;
    setLeaving(true);
    try {
      await post(`/meetings/${id}/leave`, {});
      roomRef.current?.close?.();
      toast('已离开会议');
      go('/');
    } catch (e: any) { toast(errMsg(e), 'err'); setLeaving(false); }
  };

  // The room stays open while audio playback is in progress, so the server can receive the interruption report.
  const toggleAutoVoice = () => {
    const next = !autoVoice;
    autoVoiceRef.current = next;
    setAutoVoice(next);
    try { localStorage.setItem('sa_auto_voice', next ? '1' : '0'); } catch { /* storage may be unavailable */ }
    if (!next) { setNotice(''); autoQueueRef.current = []; playback.stop(true); }
  };
  const toggleAutoReply = () => {
    const next = !autoReply;
    autoReplyRef.current = next;
    setAutoReply(next);
    try { localStorage.setItem('sa_auto_reply', next ? '1' : '0'); } catch { /* storage may be unavailable */ }
    toast(next ? '已开启自动接话：发言后由 AI 根据发言摘要回应' : '已关闭自动接话：发言后 AI 不再自动回应，可随时重新开启');
  };

  function toggleMic() {
    const s = mic.state;
    if (s === 'idle') { if (!micAvailable) { toast(micUnavailableText, 'err'); return; } if (room.status !== 'open') { toast('实时连接尚未就绪，请稍候或使用文字', 'err'); return; } void mic.startCapture(); return; }
    if (s === 'recording' || s === 'starting') mic.stopCapture();
  }

  const memberProps: MembersCardProps = {
    members, membersLoading, isOwner, currentUserId: user?.id, inviteEmail, onInviteEmail: setInviteEmail,
    inviting, onInvite: invite, onRemove: removeMember, removingUid, onLeave: leave, leaving, onRefresh: () => { void loadMembers(); },
  };

  const micUnavailable = !!caps && (!caps.enabled || caps.asr_available === false);
  const micUnavailableText = !caps ? '语音识别服务正在检查' : (!caps.enabled ? '语音能力暂未启用，可继续使用文字' : '语音识别服务暂时不可用，可稍后重试或使用文字');
  const micAvailable = !micUnavailable;
  const micBusy = mic.state === 'requesting' || mic.state === 'processing';
  const micCanToggle = micAvailable && !micBusy && (mic.state === 'recording' || mic.state === 'starting' || room.status === 'open');

  const rightVoiceStatus = useMemo(() => {
    if (mic.error) return '';
    if (mic.state === 'requesting') return '正在请求麦克风权限…';
    if (mic.state === 'starting') return '正在开启麦克风并连接识别服务…';
    if (mic.state === 'recording') return `正在聆听 · 已录 ${(mic.elapsedMs / 1000).toFixed(1)} 秒，说完后点击“结束开麦”`;
    if (mic.state === 'processing') return '已停止录音，正在把语音转成文字（首次加载本地模型可能需要几十秒）…';
    if (micUnavailable) return micUnavailableText;
    if (room.status !== 'open') return room.status === 'reconnecting' ? '实时连接中断，重连后可继续语音发言' : '正在连接实时会场…';
    return isOwner ? '点击“开麦说话”后直接讲话，再点一次结束；识别结果会填入下方输入框，检查后点击发言' : '点击“开麦说话”后直接讲话，再点一次结束并识别；识别结果会由服务端记录为你的发言';
  }, [mic.error, mic.state, mic.elapsedMs, micUnavailable, micUnavailableText, room.status, isOwner]);

  if (loading) return <Loading />;
  if (!m) return <div className="page"><ErrorBox msg={err || '无法加载会议'} /><button className="btn ghost" onClick={() => go('/')}><ArrowLeft size={14} /> 返回大厅</button></div>;
  const blocked = removedNotice || (room.status === 'error' ? (room.lastError || '无法进入实时会场') : '');
  if (blocked) return <div className="page" style={{ maxWidth: 620 }}><ErrorBox msg={blocked} /><div className="row" style={{ marginTop: 12 }}><button className="btn ghost" onClick={() => go('/')}><ArrowLeft size={14} /> 返回大厅</button></div></div>;
  if (m.status === 'preparing') return <StageLobby m={m} isOwner={isOwner} memberProps={memberProps} onStarted={(r) => { setM(r); if (r?.remaining_sec != null) setLeft(r.remaining_sec); if (r?.access_role) setAccessRole(r.access_role === 'member' ? 'member' : 'owner'); void load(true); }} />;

  const ended = m.status === 'ended' || m.status === 'completed';
  const participants = m.participants || [];
  const turns: any[] = m.turns || [];
  const events: any[] = m.events || [];
  const player = participants.find((p: any) => p.seat === 'player');
  const aiSeat = participants.find((p: any) => p.seat === 'ai');

  const byActor = (actor: string, turn: any) => {
    if (typeof actor === 'string' && actor.startsWith('member:')) {
      const mid = actor.slice('member:'.length);
      const mem = (members?.items || []).find((x) => x.user_id === mid);
      const isSelf = mid === user?.id;
      return { name: turn?.meta?.speaker_name || mem?.name || (isSelf ? (user?.name || '我') : '成员'), color: '#5c7a8a', title: isSelf ? '我 · 成员' : '成员', self: isSelf };
    }
    if (actor === m.role_id) return { ...(player || {}), name: player?.name || m.player_role?.name || user?.name || '我', color: player?.color || '#2f6b55', title: player?.title || '', self: true };
    const p = participants.find((x: any) => x.role_id === actor);
    if (p) return { ...p, self: false };
    return { name: actor === 'system' ? '系统' : (actor || '对方'), color: '#2f6b55', title: '', self: false };
  };
  const isOwnTurn = (t: any) => t.actor === m.role_id || (isMemberActor(t.actor) && String(t.actor).slice('member:'.length) === user?.id);
  const sorted = [
    ...events.filter((e) => SYSTEM_KINDS.has(e.type) && e.type === 'system' && e.content).map((e, i) => ({ kind: 'sys' as const, e, at: Date.parse(e.created_at || '') || 0, order: 0, i })),
    ...turns.map((t, i) => ({ kind: 'turn' as const, t, at: Date.parse(t.created_at || '') || 0, order: 1, i })),
  ].sort((a, b) => (a.at - b.at) || (a.order - b.order) || (a.i - b.i));

  const stage = m.stage || 1;
  const myTurns = turns.filter((t: any) => t.actor === m.role_id).length;
  const connLabel = room.status === 'open' ? '实时已连接' : room.status === 'reconnecting' ? '正在重连…' : room.status === 'connecting' ? '正在连接…' : room.status === 'closed' ? '实时已断开' : room.status === 'error' ? '实时连接失败' : '实时未连接';
  const connColor = room.status === 'open' ? '#2f6b55' : room.status === 'reconnecting' || room.status === 'connecting' ? '#9a5b1c' : '#b23a2f';

  return <div className="meet-layout">
    <div className="stage">
      <div className="stage-head">
        <div>
          <div className="eyebrow" style={{ color: '#dd8b2e' }}>STAGE · {STAGE_LABEL[stage] || `第 ${stage} 阶段`}</div>
          <h2 className="serif" style={{ fontSize: 21, margin: '3px 0', fontWeight: 700 }}>{m.title}</h2>
          <div className="small muted">{isOwner ? <>你扮演「{player?.name || m.role_name || '学员'}」{player?.title ? ` · ${player.title}` : ''} · 第 {myTurns} 轮发言</> : <>你以成员身份参会 · 可使用麦克风语音发言</>}</div>
        </div>
        <div className="row wrap" style={{ gap: 8 }}>
          <span className="tiny" style={{ color: connColor, display: 'inline-flex', alignItems: 'center', gap: 4 }} title={room.lastError || connLabel}><span style={{ width: 7, height: 7, borderRadius: '50%', background: connColor, display: 'inline-block' }} />{connLabel}</span>
          <div className={'chip ' + (left <= 60 ? 'on' : '')} style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}><Timer size={13} /> {mmss(left)}</div>
          {!ended && <button className="btn sm ghost" title={autoVoice ? '关闭语音播报' : '开启语音播报'} onClick={toggleAutoVoice}>{autoVoice ? <Volume2 size={14} /> : <VolumeX size={14} />} 自动朗读{autoVoice ? '开' : '关'}（语音播报）</button>}
          {!ended && <button className="btn sm ghost" title={autoReply ? '关闭发言后的 AI 自动接话' : '开启发言后的 AI 自动接话'} onClick={toggleAutoReply}><MessageSquare size={14} /> 自动接话{autoReply ? '开' : '关'}</button>}
          {isOwner && <button className="btn sm ghost" disabled={sugLoading} onClick={getTips}><Lightbulb size={14} /> {sugLoading ? '想提示…' : '提示'}</button>}
          {isOwner && !ended && <button className="btn sm danger" disabled={ending} onClick={finish}><LogOut size={14} /> {ending ? '结束中…' : '结束会议'}</button>}
        </div>
      </div>
      <div className="stage-body">
        <ErrorBox msg={err} />
        {(room.status === 'connecting' || room.status === 'reconnecting' || (room.status === 'closed' && !ended)) && <div className="alert info" style={{ alignSelf: 'center', maxWidth: 640 }}>
          <AlertCircle size={15} style={{ flexShrink: 0 }} />
          <span className="grow">{room.status === 'reconnecting' ? (room.lastError || '实时连接中断，正在重连…') : room.status === 'connecting' ? '正在连接实时会场…' : '实时连接已断开'}</span>
          {room.status === 'reconnecting' && <button className="btn sm ghost" onClick={() => room.reconnect()}>立即重连</button>}
        </div>}
        {notice && <div className="alert info" style={{ alignSelf: 'center', maxWidth: 640 }}>
          <VolumeX size={15} style={{ flexShrink: 0 }} /><span className="grow">{notice}</span><button className="btn sm ghost" onClick={() => setNotice('')}>知道了</button>
        </div>}
        {turns.length === 0 && events.length === 0 && <div className="msg sys"><div className="bubble">{isOwner ? '会议即将开始。请扮演好你的角色，从你想确认的第一件事说起。' : '会议已开始，等待主持人和 AI 同伴发言；你也可以点击下方麦克风说话。'}</div></div>}
        {sorted.map((item) => {
          if (item.kind === 'sys') return <div key={'s' + (item.e.id || item.i)} className="msg sys"><div className="bubble">{item.e.content}</div></div>;
          const t: any = item.t;
          if (!t.text) return null;
          const mine = isOwnTurn(t);
          const who = byActor(t.actor, t);
          const asset = assets[t.id];
          const failed = voiceFailed[t.id];
          const synthBusy = synthTurn === t.id || inflightRef.current.has(t.id);
          const pinfo = playback.info && playback.info.turnId === t.id ? playback.info : null;
          const playing = !!pinfo && ['loading', 'playing', 'paused', 'blocked'].includes(pinfo.status);
          return <div key={t.id || item.i} className={'msg ' + (mine ? 'me' : 'ai')}>
            <div className="who">
              <span className="role-dot" style={{ background: who.color || '#2f6b55', width: 26, height: 26, fontSize: 12, display: 'inline-grid', marginRight: 6, verticalAlign: 'middle' }}>{(who.name || '?')[0]}</span>
              {who.name || (mine ? '我' : t.actor)}{!mine && who.title ? <span className="muted" style={{ fontWeight: 400 }}> · {who.title}</span> : null}
              {t.kind === 'interruption' ? <span className="muted" style={{ fontWeight: 400 }}> · 打断了发言</span> : null}
              {isMemberActor(t.actor) && t.meta?.source === 'mic_asr' && <span className="muted" style={{ fontWeight: 400 }}> · 语音发言</span>}
            </div>
            <div className="bubble">{t.text}</div>
            {t.kind === 'interruption' && <div className="tiny muted" style={{ marginTop: 4 }}>你在对方说话时插话——留意这是有效打断还是情绪反应。</div>}
            {t.actor !== 'system' && <VoiceControls turn={t} asset={asset} failed={failed} synthBusy={synthBusy} playing={playing} isOwner={true} playingInfo={pinfo} voiceprint={asset?.is_voiceprint}
              bound={boundRoles === null ? null : boundRoles.has(String(t.actor))} ttsUsable={ttsUsable}
              onSynthesize={() => { attemptedRef.current.add(t.id); void synth(t.id, true, true); }}
              onPlay={() => { if (asset) void playback.play(t.id, asset); }}
              onStop={() => playback.stop(true)}
              onResume={() => { void playback.resume(); }}
            />}
          </div>;
        })}
        {mic.interimText && !ended && <div className="msg me">
          <div className="who"><Mic size={13} /> 正在识别你的语音…</div>
          <div className="bubble" style={{ opacity: 0.75 }}>{mic.interimText}</div>
        </div>}
        {thinking && <div className="msg ai">
          <div className="who"><span className="role-dot" style={{ background: '#2f6b55', width: 26, height: 26, fontSize: 12, display: 'inline-grid', marginRight: 6, verticalAlign: 'middle' }}>{(aiSeat?.name || participants.find((p: any) => p.role_id !== m.role_id && p.seat !== 'player')?.name || '对')[0]}</span>{aiSeat?.name || participants.find((p: any) => p.role_id !== m.role_id && p.seat !== 'player')?.name || '对方'}<span className="muted" style={{ fontWeight: 400 }}> 正在回应</span></div>
          <div className="bubble"><span className="spin" style={{ display: 'inline-block', width: 14, height: 14, verticalAlign: 'middle', marginRight: 8 }} /> 组织语言中…</div>
        </div>}
        {question && !ended && isOwner && <div className="question-card" style={{ margin: '10px 0' }}>
          <div className="row between"><div className="eyebrow" style={{ color: '#b96617' }}><AlertCircle size={12} style={{ verticalAlign: -2 }} /> 理解检查 · 确认没听偏</div><button className="btn sm ghost" disabled={answering} onClick={() => submitAnswer('skipped')}>之后再说</button></div>
          <div className="strong" style={{ margin: '6px 0', fontSize: 15 }}>{question.prompt}</div>
          {question.target_text && <div className="small muted" style={{ marginBottom: 8 }}>刚才听到的话：「{question.target_text}」</div>}
          <div className="row wrap" style={{ gap: 6, marginBottom: 8 }}>{(question.options || []).map((o: any, i: number) => <button key={i} className="chip" onClick={() => setAnswerText(typeof o === 'string' ? o : (o.text || o.label || ''))}>{typeof o === 'string' ? o : (o.text || o.label)}</button>)}</div>
          <textarea className="input" rows={2} placeholder="用你自己的话说说你的理解，或者补充你想确认的信息…" value={answerText} onChange={(e) => setAnswerText(e.target.value)} />
          <div className="row" style={{ justifyContent: 'flex-end', marginTop: 8 }}><button className="btn sm accent" disabled={answering} onClick={() => submitAnswer('answered')}>{answering ? '提交中…' : '记录我的理解'}</button></div>
        </div>}
        {turns.length >= m.max_turns && !ended && <div className="alert info" style={{ alignSelf: 'center', maxWidth: 640 }}><AlertCircle size={15} style={{ flexShrink: 0 }} /><span>已接近或达到本场建议轮次。你可以继续补充，或点击「结束会议」生成总结与复盘。</span></div>}
        <div ref={endRef} />
      </div>
      {ended ? <div className="stage-foot" style={{ justifyContent: 'space-between' }}>
        <span className="small muted">本场会议已结束。</span>
        <div className="row">{isOwner && <button className="btn ghost" onClick={() => go('/review/' + id)}>查看复盘</button>}<button className="btn accent" onClick={() => go('/')}>回到大厅</button></div>
      </div> : <div className="stage-foot" style={{ flexDirection: 'column', alignItems: 'stretch' }}>
        {isOwner && showTips && <div className="card pad-sm" style={{ marginBottom: 8, background: '#fbf3e3' }}>
          <div className="row between"><strong className="small" style={{ color: '#8a5210' }}><Lightbulb size={13} style={{ verticalAlign: -2 }} /> 即时提示（仅你可见）</strong><button className="btn sm ghost" onClick={() => setShowTips(false)}>收起</button></div>
          {tips.length === 0 ? <div className="small" style={{ marginTop: 5 }}>先开口说出你的第一个问题或判断，之后这里会给出贴合语境的提示。</div> : <ul className="small" style={{ margin: '6px 0 0 18px', lineHeight: 1.8 }}>{tips.map((t, i) => <li key={i}>{t}</li>)}</ul>}
        </div>}
        <div className="row wrap" style={{ gap: 8, alignItems: 'center' }}>
          <button className={'btn ' + ((mic.state === 'recording' || mic.state === 'starting') ? 'danger' : 'accent')} style={{ padding: '10px 18px', fontSize: 14, fontWeight: 700, borderRadius: 12 }} title="麦克风语音输入：点击开麦，再点一次结束并识别" aria-label={mic.state === 'recording' ? '结束开麦' : mic.state === 'starting' ? '取消开麦' : '开麦说话'} disabled={!micCanToggle} onClick={toggleMic}>
            {(mic.state === 'recording' || mic.state === 'starting') ? <><Square size={13} fill="currentColor" /> {mic.state === 'recording' ? `结束开麦 · ${(mic.elapsedMs / 1000).toFixed(1)}s` : '正在开麦，点击取消'}</> : (mic.state === 'requesting' ? '请求麦克风权限…' : mic.state === 'processing' ? <><span className="spin" style={{ display: 'inline-block', width: 12, height: 12 }} /> 正在识别，请稍候…</> : <><Mic size={17} /> 开麦说话</>)}
          </button>
          {micAvailable && mic.devices.length > 0 && <select className="input" style={{ width: 'auto', maxWidth: 180, padding: '6px 8px', fontSize: 12 }} aria-label="麦克风设备" value={mic.deviceId} disabled={mic.state !== 'idle'} onChange={(e) => mic.setDeviceId(e.target.value)}>
            <option value="">默认麦克风</option>
            {mic.devices.map((d: any, i: number) => <option key={d.deviceId || i} value={d.deviceId}>{d.label || `麦克风 ${i + 1}`}</option>)}
          </select>}
          <div className="small grow" style={{ minWidth: 180, fontWeight: mic.state === 'recording' ? 600 : 400, color: mic.error ? undefined : (mic.state === 'recording' ? '#ffd9cf' : '#c3d4c9') }}>{mic.state === 'recording' && <><span style={{ color: '#ff8a70', animation: 'pulse 1.4s infinite', display: 'inline-block', borderRadius: '50%' }}>●</span> </>}{rightVoiceStatus}</div>
        </div>
        {mic.error && <div className="small" style={{ color: '#b23a2f', marginTop: 6 }}><AlertCircle size={13} style={{ verticalAlign: -2 }} /> {mic.error}</div>}
        {isOwner ? <>
          <div className="row" style={{ gap: 8, alignItems: 'flex-end', marginTop: 8 }}>
            <textarea className="input" rows={2} style={{ flex: 1, resize: 'vertical', minHeight: 50 }} placeholder={thinking ? '对方正在回应…' : '写下你要说的话…  Enter 发送，Shift+Enter 换行'} value={text} disabled={thinking || sending} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void ask(); } }} />
            <button className="btn accent" disabled={!text.trim() || sending || thinking} onClick={() => void ask()}><Send size={15} /> {sending ? '发送中…' : '发言'}</button>
          </div>
          <div className="row between tiny muted" style={{ marginTop: 5 }}><span>语音识别结果会填入输入框；请检查文字，确认后点击“发言”才会记录并请对方回应。</span><span>{text.length} 字</span></div>
        </> : <div className="small muted" style={{ marginTop: 8, lineHeight: 1.8 }}>你以成员身份参会：请使用麦克风语音发言，识别成功后会出现在上方时间线并让其他参会者看到；主持人负责文字推进和会议流程。</div>}
      </div>}
    </div>
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
      <MembersCard {...memberProps} />
      <div className="card pad-sm">
        <div className="card-h" style={{ marginBottom: 8 }}><h3 className="card-title" style={{ fontSize: 14 }}><Users size={15} color="#dd8b2e" /> 与会者 · {participants.length} 人</h3><Tag>变体 {m.variant_key || 'A'}</Tag></div>
        {participants.map((p: any) => <div key={p.id} className={'roster' + (p.seat === 'player' ? ' on' : '')} style={{ padding: '8px 0', borderBottom: '1px solid #f0ece2' }}>
          <div className="row" style={{ gap: 8 }}>
            <div className="role-dot" style={{ background: p.color || '#2f6b55', width: 28, height: 28, fontSize: 12 }}>{(p.name || '?')[0]}</div>
            <div className="grow"><div className="strong small">{p.name}{p.seat === 'player' ? <span className="pill on" style={{ marginLeft: 6, padding: '1px 7px', fontSize: 11 }}>你</span> : p.seat === 'host' ? <span className="pill" style={{ marginLeft: 6, padding: '1px 7px', fontSize: 11 }}>主持</span> : null}</div><div className="tiny muted">{p.title || (p.seat === 'player' ? '学员' : '参会者')}{p.style ? ` · ${p.style}` : ''}</div></div>
          </div>
          {p.seat === 'player' && <div className="small muted" style={{ marginTop: 6, lineHeight: 1.7 }}>{p.bio}<div style={{ marginTop: 3 }}>{p.stance && <span>你的立场：{p.stance}</span>}{p.constraints && <span> · 约束：{p.constraints}</span>}</div></div>}
        </div>)}
      </div>
      {isOwner && player && (player.bio || player.stance) && <div className="card pad-sm">
        <div className="eyebrow" style={{ color: '#b96617' }}>我的角色任务</div>
        <div className="small" style={{ marginTop: 6, lineHeight: 1.8 }}><strong>{player.name}</strong>，{player.bio}{player.stance && <div style={{ marginTop: 4 }}>立场：{player.stance}</div>}{player.constraints && <div className="muted">约束：{player.constraints}</div>}</div>
      </div>}
      <div className="card pad-sm">
        <div className="eyebrow" style={{ color: '#b96617' }}>会场记录</div>
        <div className="small muted" style={{ marginTop: 5, lineHeight: 1.8 }}>{fmtTime(m.started_at || m.created_at)} 开启 · 最多 {m.max_turns} 轮<br />角色语音仅通过受保护的私有音频接口播放；播放进度会记录实际听到的区间。</div>
      </div>
    </div>
  </div>;
}
