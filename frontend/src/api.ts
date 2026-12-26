const API = '/api';
let token = localStorage.getItem('sa_token') || '';
export function setToken(t: string) { token = t; if (t) localStorage.setItem('sa_token', t); else localStorage.removeItem('sa_token'); }
export function hasToken() { return !!token; }
export function authHeader(): Record<string, string> { return token ? { Authorization: `Bearer ${token}` } : {}; }

/** Error returned by the FastAPI voice backend. `message` is safe to show to the user. */
export class ApiError extends Error {
  status: number; code: string; fields: Record<string, string[]>;
  constructor(status: number, message: string, code = '', fields: Record<string, string[]> = {}) {
    super(message); this.name = 'ApiError'; this.status = status; this.code = code; this.fields = fields;
  }
}

const VOICE_ERRORS: Record<string, string> = {
  invalid_credentials: '邮箱或密码不正确', not_authenticated: '登录已过期，请重新登录', forbidden: '你没有权限进行此操作',
  voice_disabled: '语音能力尚未启用', provider_unavailable: '语音服务暂时不可用，请稍后重试',
  realtime_unavailable: '实时语音服务暂时不可用，请稍后重试', not_implemented: '当前语音服务不支持这项能力',
  consent_required: '请先勾选授权声明', voiceprint_consent_required: '请先确认已获得声纹授权',
  voiceprint_quota_exceeded: '声纹样本数量已达上限', voiceprint_too_short: '样本太短，请录制至少 10 秒清晰语音',
  voiceprint_too_long: '样本过长，请缩短到 60 秒以内', voiceprint_unsupported_format: '样本格式不支持，请使用 WAV / MP3 / M4A / WebM',
  voiceprint_sample_too_large: '样本文件过大', voiceprint_not_ready: '声纹模型尚未就绪', voiceprint_failed: '声纹训练失败，可稍后重试',
  voiceprint_revoked: '该声纹已撤回，不能继续使用', voiceprint_not_found: '声纹档案不存在', version_not_found: '声纹版本不存在',
  voice_binding_not_found: '语音绑定不存在', voice_binding_exists: '该角色已绑定这个声纹', voice_profile_not_ready: '只能绑定处于就绪状态的声纹',
  scope_not_allowed: '无权给这个模板或副本绑定声纹', target_not_found: '未找到要绑定声纹的模板或副本', role_not_found: '所选角色不存在',
  capture_too_long: '单次语音发言过长，已自动停止', capture_in_progress: '已有语音采集正在进行', no_active_capture: '当前没有进行中的语音采集',
  invalid_audio: '没有采集到有效的音频', empty_audio: '没有识别到语音，请靠近麦克风再试一次', no_speech: '没有识别到语音，请靠近麦克风再试一次',
  audio_too_large: '这段语音太长了，请短一点再说', ticket_invalid: '实时语音连接凭据无效', ticket_expired: '实时语音连接已过期', ticket_used: '实时语音连接凭据已被使用',
  meeting_not_running: '会议尚未开始或已经结束', member_not_found: '成员不存在', owner_cannot_leave: '主持人不能退出会议，请结束或删除会议',
  owner_cannot_remove_self: '主持人不能移除自己', cannot_invite_self: '不能邀请自己', user_not_found: '没有找到这个邮箱对应的账号，请对方先注册',
  already_owner: '该用户已是会议主持人', meeting_full: '会议成员已满', rate_limited: '操作太频繁，请稍后再试',
  turn_not_found: '发言不存在', turn_not_ai: '只有 AI 角色的发言可以合成语音', asset_not_found: '语音文件不存在或已过期',
  tts_failed: '语音合成失败，可稍后重试', tts_text_too_long: '这段回复太长，无法合成语音', synthesis_failed: '语音合成失败，可稍后重试',
  voice_not_bound: '这个角色没有绑定声纹，将使用普通音色', playback_conflict: '语音播放状态冲突，请重试',
  capture_failed: '语音识别失败，请重试', internal_error: '服务器开小差了，请稍后重试',
};

function humanize(code: string, fallback: string) {
  return VOICE_ERRORS[code] || fallback || '请求失败，请稍后重试';
}

export async function api(path: string, method = 'GET', body?: any): Promise<any> {
  const isForm = body instanceof FormData;
  const res = await fetch(API + path, {
    method,
    headers: { ...(isForm ? {} : { 'Content-Type': 'application/json' }), ...authHeader() },
    body: body === undefined ? undefined : isForm ? body : JSON.stringify(body),
  });
  if (res.status === 401 && path !== '/auth/login') { setToken(''); window.dispatchEvent(new Event('sa-logout')); }
  const text = await res.text();
  let data: any = null; try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  if (!res.ok) {
    const detail = data?.detail;
    const fields: Record<string, string[]> = {};
    const rawErrors = data?.errors || (Array.isArray(detail) ? detail : detail?.errors) || [];
    if (Array.isArray(rawErrors)) for (const x of rawErrors) {
      const key = String(x?.field || x?.loc?.slice(-1)?.[0] || '_'); const msg = x?.message || x?.msg || '';
      if (msg) fields[key] = [...(fields[key] || []), msg];
    }
    const code = String(data?.code || detail?.code || '');
    const firstField = Object.values(fields).flat()[0];
    const serverMsg = typeof data?.message === 'string' ? data.message : typeof detail === 'string' ? detail : (firstField || detail?.message || (Array.isArray(detail) ? detail[0]?.msg : '') || '');
    const message = humanize(code, serverMsg) || `请求失败 ${res.status}`;
    throw new ApiError(res.status, message, code, fields);
  }
  return data;
}
export const get = (p: string) => api(p);
export const post = (p: string, b: any = {}) => api(p, 'POST', b);
export const put = (p: string, b: any) => api(p, 'PUT', b);
export const patch = (p: string, b: any) => api(p, 'PATCH', b);
export const del = (p: string) => api(p, 'DELETE');

/** Fetch a protected binary resource with Bearer auth. Never place the token in a URL. */
export async function getBlob(path: string): Promise<Blob> {
  const res = await fetch(API + path, { headers: authHeader() });
  if (!res.ok) {
    let data: any = null; try { data = await res.json(); } catch { /* not JSON */ }
    const code = String(data?.code || '');
    if (res.status === 401) { setToken(''); window.dispatchEvent(new Event('sa-logout')); }
    throw new ApiError(res.status, humanize(code, data?.message || `音频下载失败 ${res.status}`), code);
  }
  return res.blob();
}

export function errMsg(e: any) {
  if (e instanceof ApiError) return e.message;
  if (e instanceof Error) return e.message || '操作失败'; return String(e || '操作失败');
}

/** Convert a browser network error into a user-facing message without exposing internals. */
export function voiceError(e: any, fallback = '语音操作失败，请重试'): string {
  const t = errMsg(e); if (/Failed to fetch|NetworkError|Load failed/i.test(t)) return '网络连接不可用，请检查网络后重试';
  if (/NotAllowedError/i.test(t)) return '浏览器拒绝了麦克风权限，请在地址栏允许后重试';
  if (/NotFoundError/i.test(t)) return '没有找到可用的麦克风，请检查设备';
  if (/NotReadableError/i.test(t)) return '麦克风被其他程序占用，暂时无法读取';
  if (/SecurityError/i.test(t)) return '当前页面不是安全连接，无法使用麦克风';
  return t && t !== '[object Object]' ? t : fallback;
}

export function fmtTime(s?: string) { if (!s) return '—'; const d = new Date(s); return isNaN(d.getTime()) ? s : d.toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' }); }
export function fmtBytes(n?: number) { if (!n) return '—'; return n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`; }
export function fmtDuration(ms?: number) { const s = Math.max(0, Math.round((ms || 0) / 1000)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; }
