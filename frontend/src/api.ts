const API = '/api';
let token = localStorage.getItem('sa_token') || '';
export function setToken(t: string) { token = t; if (t) localStorage.setItem('sa_token', t); else localStorage.removeItem('sa_token'); }
export function hasToken() { return !!token; }
export async function api(path: string, method = 'GET', body?: any): Promise<any> {
  const res = await fetch(API + path, { method, headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}) }, body: body === undefined ? undefined : JSON.stringify(body) });
  if (res.status === 401 && path !== '/auth/login') { setToken(''); window.dispatchEvent(new Event('sa-logout')); }
  const text = await res.text();
  let data: any = null; try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  if (!res.ok) { const d = data?.detail; throw new Error(typeof d === 'string' ? d : d?.[0]?.msg || d?.[0]?.message || JSON.stringify(d) || `请求失败 ${res.status}`); }
  return data;
}
export const get = (p: string) => api(p);
export const post = (p: string, b: any = {}) => api(p, 'POST', b);
export const put = (p: string, b: any) => api(p, 'PUT', b);
export const patch = (p: string, b: any) => api(p, 'PATCH', b);
export const del = (p: string) => api(p, 'DELETE');
export function errMsg(e: any) { return e instanceof Error ? e.message : String(e); }
export function fmtTime(s?: string) { if (!s) return '—'; const d = new Date(s); return isNaN(d.getTime()) ? s : d.toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' }); }
