import { useEffect, useRef, useState } from 'react';
import { Mic, Upload, RefreshCw, Trash2, CheckCircle2, Volume2, Link2, Unlink } from 'lucide-react';
import { get, post, del, getBlob, errMsg, fmtTime, fmtBytes, fmtDuration } from '../api';
import { toast, Tag, go } from '../ui';
import type { VoiceProfile, VoiceProfileSummary, VoiceBinding } from '../types';

const STATUS_LABEL: Record<string, string> = { ready: '已就绪', failed: '处理失败', revoked: '已撤回', deleted: '已删除', processing: '处理中' };
const STATUS_COLOR: Record<string, 'green' | 'red' | 'amber' | 'ink'> = { ready: 'green', failed: 'red', revoked: 'amber', deleted: 'ink', processing: 'amber' };
const stripApi = (url: string) => url.replace(/^\/api(?=\/)/, '');

/** 声纹档案管理：上传本人已获授权的语音样本，管理版本、试听、重试、撤回与删除。 */
export function VoiceprintPanel() {
  const [items, setItems] = useState<VoiceProfileSummary[]>([]);
  const [details, setDetails] = useState<Record<string, VoiceProfile>>({});
  const [openId, setOpenId] = useState('');
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState('');
  const [name, setName] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [consent, setConsent] = useState(false);
  const [err, setErr] = useState('');
  const formRef = useRef<HTMLFormElement>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const urlRef = useRef('');

  const load = async () => {
    try {
      const r = await get('/voice-profiles');
      setItems(r.items || []);
      setErr('');
    } catch (e) { setErr(errMsg(e)); } finally { setLoading(false); }
  };
  useEffect(() => { void load(); return () => { audioRef.current?.pause(); if (urlRef.current) URL.revokeObjectURL(urlRef.current); }; }, []);

  const detail = async (pid: string) => {
    if (openId === pid) { setOpenId(''); return; }
    setOpenId(pid);
    try {
      const r = await get(`/voice-profiles/${pid}`);
      setDetails(d => ({ ...d, [pid]: r }));
    } catch (e) { toast(errMsg(e), 'err'); }
  };
  const create = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) { toast('请给声纹起个名字'); return; }
    if (!file) { toast('请选择一段语音样本'); return; }
    if (!consent) { toast('请先确认已获得声纹授权'); return; }
    setBusy('create');
    try {
      const fd = new FormData();
      fd.append('name', name.trim()); fd.append('consent', 'true'); fd.append('file', file);
      await post('/voice-profiles', fd);
      toast('声纹样本已提交，正在处理');
      setName(''); setFile(null); setConsent(false); formRef.current?.reset();
      await load();
    } catch (e2) { toast(errMsg(e2), 'err'); } finally { setBusy(''); }
  };
  const retry = async (pid: string) => {
    setBusy('retry:' + pid);
    try { const r = await get(`/voice-profiles/${pid}`); void r; await post(`/voice-profiles/${pid}/retry`); toast('已重新提交声纹处理'); await load(); }
    catch (e) { toast(errMsg(e), 'err'); } finally { setBusy(''); }
  };
  const revoke = async (pid: string) => {
    if (!confirm('撤回后，引用该声纹的角色绑定将不再生效。确认撤回？')) return;
    setBusy('revoke:' + pid);
    try { await post(`/voice-profiles/${pid}/revoke`); toast('声纹已撤回'); setOpenId(''); await load(); }
    catch (e) { toast(errMsg(e), 'err'); } finally { setBusy(''); }
  };
  const remove = async (pid: string) => {
    if (!confirm('删除声纹档案及其样本、版本记录？此操作不可恢复。')) return;
    setBusy('del:' + pid);
    try { await del(`/voice-profiles/${pid}`); toast('声纹档案已删除'); setOpenId(''); await load(); }
    catch (e) { toast(errMsg(e), 'err'); } finally { setBusy(''); }
  };
  const playSample = async (pid: string, vid: string, url: string) => {
    setBusy('sample:' + vid);
    try {
      const blob = await getBlob(stripApi(url));
      audioRef.current?.pause();
      if (urlRef.current) URL.revokeObjectURL(urlRef.current);
      const u = URL.createObjectURL(blob); urlRef.current = u;
      const a = new Audio(u); audioRef.current = a;
      await a.play();
    } catch (e) { toast(errMsg(e), 'err'); } finally { setBusy(''); }
  };

  return <div className="card pad mt">
    <div className="card-h"><h3 className="card-title serif"><Mic size={16} color="#dd8b2e" /> 我的声纹</h3><button className="btn sm ghost" disabled={loading} onClick={() => void load()}><RefreshCw size={13} /> 刷新</button></div>
    <div className="small muted" style={{ lineHeight: 1.9, marginBottom: 10 }}>声纹只来自你本人上传并明确授权的语音样本，用来在角色上合成你授权的 AI 发言；没有样本、没有绑定就不会使用你的声音。样本与档案可随时撤回、删除，撤回后相关角色自动停止使用。</div>
    {err && <div className="alert err">{err}</div>}
    <form ref={formRef} onSubmit={create} className="grid g2" style={{ alignItems: 'end', gap: 12 }}>
      <div className="field"><label>声纹名称</label><input className="input" value={name} maxLength={60} placeholder="例如：我的会议声线" onChange={e => setName(e.target.value)} /></div>
      <div className="field"><label>语音样本（10–60 秒，WAV / MP3 / M4A / WebM）</label><input key={file ? 'selected' : 'empty'} className="input" type="file" accept="audio/*,.wav,.mp3,.m4a,.webm" onChange={e => setFile(e.target.files?.[0] || null)} /></div>
      <label className="row" style={{ gap: 8, alignItems: 'flex-start', gridColumn: '1 / -1' }}><input type="checkbox" checked={consent} onChange={e => setConsent(e.target.checked)} style={{ marginTop: 3 }} /><span className="small">我确认这段声音属于本人，或者我已明确获得声音所有者的授权，同意用它创建声纹并让我指定的角色合成语音。</span></label>
      <div className="row" style={{ gridColumn: '1 / -1' }}><button className="btn accent" type="submit" disabled={busy === 'create' || !name.trim() || !file || !consent}><Upload size={14} /> {busy === 'create' ? '上传处理中…' : '创建声纹'}</button>{file && <span className="tiny muted">{file.name} · {fmtBytes(file.size)}</span>}</div>
    </form>
    <hr style={{ border: 0, borderTop: '1px solid #f0ece2', margin: '16px 0' }} />
    {loading ? <div className="small muted">正在读取声纹档案…</div> : items.length === 0 ? <div className="small muted">还没有声纹档案。上传一段清晰、无他人说话的语音开始创建。</div> : <div>{items.map(p => {
      const d = details[p.id]; const open = openId === p.id;
      return <div key={p.id} className="card pad-sm mt-sm" style={{ background: '#faf8f2', borderColor: open ? '#d9b98c' : undefined }}>
        <div className="row between wrap" style={{ gap: 8 }}>
          <div className="row" style={{ gap: 8 }}><strong>{p.name}</strong><Tag color={STATUS_COLOR[p.status] || 'ink'}>{STATUS_LABEL[p.status] || p.status}</Tag>{p.status !== 'ready' && p.authorized && <span className="tiny muted">历史版本仍授权中</span>}</div>
          <div className="row wrap" style={{ gap: 6 }}>
            <button className="btn sm ghost" type="button" onClick={() => { void detail(p.id); }}>{open ? '收起版本' : `版本记录（${p.version_count || 0}）`}</button>
            {p.status !== 'revoked' && p.status !== 'deleted' && <button className="btn sm ghost" type="button" disabled={!!busy} onClick={() => { void revoke(p.id); }}>撤回</button>}
            <button className="btn sm ghost" type="button" disabled={!!busy} onClick={() => { void remove(p.id); }}><Trash2 size={13} /> 删除</button>
          </div>
        </div>
        <div className="tiny muted" style={{ marginTop: 4 }}>创建于 {fmtTime(p.created_at)}{p.revoked_at ? ` · 撤回于 ${fmtTime(p.revoked_at)}` : ''}</div>
        {open && <div className="mt-sm">{d ? d.versions.map(v => <div key={v.id} className="row between wrap" style={{ padding: '7px 0', borderTop: '1px solid #f0ece2', gap: 6 }}><div className="small">v{v.version} <Tag color={STATUS_COLOR[v.status] || 'ink'}>{STATUS_LABEL[v.status] || v.status}</Tag><div className="tiny muted" style={{ marginTop: 3 }}>{v.provider || '—'} / {v.model || '—'}{v.sample_duration_ms ? ` · 样本 ${fmtDuration(v.sample_duration_ms)}` : ''} · {fmtTime(v.created_at)}{v.failure_reason ? ` · 原因：${v.failure_reason}` : ''}</div></div><div className="row" style={{ gap: 6 }}>{v.sample_url && v.status !== 'deleted' && v.status !== 'revoked' && <button className="btn sm ghost" type="button" disabled={busy === 'sample:' + v.id} onClick={() => { void playSample(p.id, v.id, v.sample_url!); }}><Volume2 size={13} /> 试听样本</button>}{(v.retryable || v.status === 'failed') && p.status !== 'revoked' && <button className="btn sm ghost" type="button" disabled={!!busy} onClick={() => { void retry(p.id); }}><RefreshCw size={13} /> 重试</button>}</div></div>) : <div className="small muted">正在读取版本记录…</div>}</div>}
      </div>;
    })}</div>}
  </div>;
}

/** 为个人副本或模板中的角色绑定自己已就绪的声纹。 */
export function VoiceBindingPanel({ scope, targetId, roles }: { scope: 'copy' | 'template'; targetId?: string; roles: any[] }) {
  const [bindings, setBindings] = useState<VoiceBinding[]>([]);
  const [profiles, setProfiles] = useState<VoiceProfileSummary[]>([]);
  const [roleId, setRoleId] = useState('');
  const [profileId, setProfileId] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');
  const ready = profiles.filter(p => p.status === 'ready' && p.active_version_id && p.authorized !== false);
  const roleOptions = roles.filter(r => r.id);

  const load = async () => {
    if (!targetId) return;
    try {
      const [b, p] = await Promise.all([get(`/voice-bindings?scope=${scope}&target_id=${encodeURIComponent(targetId)}`), get('/voice-profiles')]);
      setBindings(b.items || []); setProfiles(p.items || []); setErr('');
    } catch (e) { setErr(errMsg(e)); }
  };
  useEffect(() => { setBindings([]); setRoleId(roles.find(r => r.seat === 'ai')?.id || roles[0]?.id || ''); void load(); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [targetId, scope]);
  useEffect(() => { if (!roleId && roleOptions[0]) setRoleId(roleOptions[0].id); }, [roles.length]);
  useEffect(() => { const ok = ready.find(p => p.id === profileId); if (!ok) setProfileId(ready[0]?.id || ''); });

  const roleName = (rid: string) => roles.find(r => r.id === rid)?.name || rid;
  const bind = async () => {
    if (!targetId) return;
    if (!roleId) { toast('请选择要绑定声纹的角色'); return; }
    if (!profileId) { toast('请先创建并启用一个声纹档案'); return; }
    setBusy(true);
    try {
      await post('/voice-bindings', { scope, target_id: targetId, role_id: roleId, profile_id: profileId });
      toast('声纹已绑定到角色'); await load();
    } catch (e) { toast(errMsg(e), 'err'); } finally { setBusy(false); }
  };
  const unbind = async (id: string) => {
    if (!confirm('解除这个角色的声纹绑定？')) return;
    setBusy(true);
    try { await del(`/voice-bindings/${id}`); toast('已解除绑定'); await load(); }
    catch (e) { toast(errMsg(e), 'err'); } finally { setBusy(false); }
  };

  if (!targetId) return <div className="card pad mt"><h3 className="card-title serif"><Link2 size={16} color="#dd8b2e" /> 角色声纹绑定</h3><div className="small muted" style={{ marginTop: 8 }}>请先保存{modeLabel(scope)}，再回来为角色绑定你的声纹。</div></div>;
  return <div className="card pad mt">
    <div className="card-h"><h3 className="card-title serif"><Link2 size={16} color="#dd8b2e" /> 角色声纹绑定</h3><span className="tiny muted">只使用你自己的声纹</span></div>
    <div className="small muted" style={{ lineHeight: 1.9, marginBottom: 10 }}>为 AI 角色绑定你在「设置 → 我的声纹」中创建且已就绪的声纹。绑定后，仅该角色在本{modeLabel(scope)}中的 AI 发言会按真实语音流程合成；未绑定、已撤回或合成失败时只显示文字，不会使用浏览器伪声纹冒充。</div>
    {err && <div className="alert err">{err}</div>}
    {bindings.length === 0 ? <div className="small muted">当前还没有绑定。</div> : <div>{bindings.map(b => <div key={b.id} className="row between wrap" style={{ padding: '8px 0', borderTop: '1px solid #f0ece2', gap: 8 }}><div className="row" style={{ gap: 8 }}><CheckCircle2 size={15} color={b.authorized ? '#2f6b55' : '#b96617'} /><div><div className="strong small">{roleName(b.role_id)} → {b.profile_name || '已删除的声纹'}{b.version ? `（v${b.version}）` : ''}</div><div className="tiny muted" style={{ marginTop: 2 }}>{b.authorized ? '已授权使用' : '声纹已失效或撤回，请重新绑定'} · {b.provider || '—'} / {b.model || '—'}</div></div></div><button className="btn sm ghost" type="button" disabled={busy} onClick={() => { void unbind(b.id); }}><Unlink size={13} /> 解绑</button></div>)}</div>}
    <hr style={{ border: 0, borderTop: '1px solid #f0ece2', margin: '14px 0' }} />
    {roleOptions.length === 0 ? <div className="small muted">请先在「情境与人设」中配置角色并保存。</div> : ready.length === 0 ? <div className="alert info"><Mic size={14} style={{ flexShrink: 0 }} /><span className="small">还没有已就绪的声纹档案。<button type="button" className="btn sm accent" style={{ marginLeft: 8 }} onClick={() => go('/settings')}>前往设置创建声纹</button></span></div> : <div className="grid g2" style={{ alignItems: 'end', gap: 12 }}>
      <div className="field"><label>角色</label><select className="input" value={roleId} onChange={e => setRoleId(e.target.value)}>{roleOptions.map(r => <option key={r.id} value={r.id}>{r.name || r.id}{r.seat === 'ai' ? '（AI）' : r.seat === 'host' ? '（主持）' : ''}</option>)}</select></div>
      <div className="field"><label>我的声纹</label><select className="input" value={profileId} onChange={e => setProfileId(e.target.value)}>{ready.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}</select></div>
      <div className="row" style={{ gridColumn: '1 / -1' }}><button className="btn accent" type="button" disabled={busy || !roleId || !profileId} onClick={() => { void bind(); }}><Link2 size={14} /> {busy ? '绑定中…' : '绑定声纹到角色'}</button></div>
    </div>}
  </div>;
}

function modeLabel(scope: 'copy' | 'template') { return scope === 'copy' ? '个人副本' : '模板'; }
