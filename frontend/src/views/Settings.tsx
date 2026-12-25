import { useEffect, useState } from 'react';
import { User as UserIcon, Shield, Mic, Sliders, BarChart3, Trash2, Download, Save, CheckCircle2, LogOut, AlertTriangle, RefreshCw, Eraser, Lock } from 'lucide-react';
import { get, post, put, patch, del, errMsg, fmtTime } from '../api';
import { toast, Tag, Loading, ErrorBox } from '../ui';

const RULES_FIELDS: [string, string, string, [string, string][]][] = [
  ['difficulty', '教练难度', '角色回应的挑战强度会随难度变化。', [['gentle', '温和：更愿意给台阶'], ['standard', '标准：贴近真实同事'], ['hard', '高压：直指问题不留情面']]],
  ['pressure', '压力水平', 'AI 角色的坚持程度与追问方式。', [['gentle', '温和：较少打断和逼问'], ['realistic', '真实：会质疑、会追问'], ['high', '高压：频繁打断，步步紧逼']]],
  ['understanding_frequency', '理解确认频率', 'AI 多久向你确认一次“我理解得对吗”。', [['low', '较少'], ['standard', '标准'], ['high', '较多']]],
  ['coaching_guidance', '场中引导方式', '会中教练是否主动给建议。', [['autonomous', '自主：散会后复盘再说'], ['guided', '引导：会中适时给提示'], ['silent', '静默：只记录，不打扰']]],
];

export default function Settings({ user, onLogout, onUpdate }: { user: any; onLogout: () => void; onUpdate: (u: any) => void }) {
  const [loading, setLoading] = useState(true); const [err, setErr] = useState(''); const [busy, setBusy] = useState(false);
  const [name, setName] = useState(user?.name || ''); const [headline, setHeadline] = useState(user?.headline || '');
  const [consent, setConsent] = useState<any>({ allow_recording: false, save_player_voice: false }); const [rules, setRules] = useState<any>(null); const [usage, setUsage] = useState<any>(null); const [showUsage, setShowUsage] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false); const [confirmText, setConfirmText] = useState(''); const [cleanupResult, setCleanupResult] = useState<any>(null);
  useEffect(() => { (async () => { try { const [c, r, u] = await Promise.all([get('/consent'), get('/rules'), get('/usage')]); setConsent(c); setRules({ retention_audio_days: 30, auto_questions: true, ...r }); setUsage(u); } catch (e) { setErr(errMsg(e)); } finally { setLoading(false); } })(); }, []);
  const saveProfile = async () => { if (!name.trim()) { toast('称呼不能为空'); return; } setBusy(true); try { const u = await patch('/auth/me', { name: name.trim(), headline: headline.trim() }); onUpdate(u); toast('个人资料已保存'); } catch (e) { toast(errMsg(e)); } finally { setBusy(false); } };
  const saveConsent = async (next: any) => { setBusy(true); try { const c = await put('/consent', { allow_recording: !!next.allow_recording, save_player_voice: !!next.save_player_voice }); setConsent(c); toast('隐私设置已保存'); } catch (e) { toast(errMsg(e)); setErr(errMsg(e)); } finally { setBusy(false); } };
  const saveRules = async () => { if (!rules) return; setBusy(true); try { const r = await put('/rules', { difficulty: rules.difficulty, pressure: rules.pressure, understanding_frequency: rules.understanding_frequency, coaching_guidance: rules.coaching_guidance, auto_questions: !!rules.auto_questions, retention_audio_days: Number(rules.retention_audio_days) || 30 }); setRules(r); toast('训练偏好已保存，长期生效'); } catch (e) { toast(errMsg(e)); } finally { setBusy(false); } };
  const cleanup = async () => { setBusy(true); try { const r = await post('/account/cleanup-audio'); setCleanupResult(r); toast(`已清理 ${r.removed} 条超期录音`); } catch (e) { toast(errMsg(e)); } finally { setBusy(false); } };
  const exportAccount = async () => { setBusy(true); try { const res = await fetch('/api/account/export', { headers: { Authorization: 'Bearer ' + (localStorage.getItem('sa_token') || '') } }); if (!res.ok) throw new Error('导出失败'); const blob = await res.blob(); const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = `superaspen-account-${Date.now()}.json`; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1500); toast('账号数据已导出'); } catch (e) { toast(errMsg(e)); } finally { setBusy(false); } };
  const deleteAccount = async () => { if (confirmText !== '删除我的账号') { toast('请输入确认文字：删除我的账号'); return; } setBusy(true); try { const r = await del('/account'); toast('账号与数据已删除'); setTimeout(onLogout, 500); } catch (e) { toast(errMsg(e)); } finally { setBusy(false); } };
  if (loading) return <Loading />;
  const modeLabel: Record<string, string> = { local: '本地模式', cloud: '云端模式', mock: '本地模拟' };
  return <div className="page">
    <div className="page-head"><div><div className="eyebrow">SETTINGS</div><h1 className="page-title">设置</h1><p className="page-sub">你的数据，你的规则。这里每一项都可以随时修改。</p></div></div>
    <ErrorBox msg={err} />
    <div className="grid g2">
      <div className="card pad"><div className="card-h"><h3 className="card-title serif"><UserIcon size={16} color="#dd8b2e" /> 个人资料</h3></div>
        <div className="field"><label>称呼</label><input className="input" value={name} maxLength={80} onChange={e => setName(e.target.value)} /></div>
        <div className="field"><label>一句话介绍（会出现在你的发言旁）</label><input className="input" value={headline} maxLength={160} placeholder="例如：产品经理，正在练习把话说清楚" onChange={e => setHeadline(e.target.value)} /></div>
        <div className="field"><label>邮箱</label><input className="input" value={user?.email || ''} disabled /><div className="tiny muted" style={{ marginTop: 4 }}>登录邮箱不可修改。</div></div>
        <button className="btn accent" disabled={busy} onClick={saveProfile}><Save size={14} /> 保存资料</button>
      </div>
      <div className="card pad"><div className="card-h"><h3 className="card-title serif"><Shield size={16} color="#dd8b2e" /> 隐私与录音授权</h3><span className="tiny muted">{consent.accepted_at ? '已授权于 ' + fmtTime(consent.accepted_at) : '尚未授权任何录音'}</span></div>
        <div className="small muted" style={{ lineHeight: 1.9, marginBottom: 10 }}>语音输入默认不保存原始音频：只在需要时临时转写。任何录音与声纹保存都需要你在这里明确同意，也可以随时关闭——关闭不影响你使用文字参会。</div>
        <label className="row between" style={{ padding: '10px 0', cursor: 'pointer', borderBottom: '1px solid #f0ece2' }}><div><div className="strong small"><Mic size={13} style={{ verticalAlign: -2, marginRight: 4 }} />允许保存语音转写的原始录音</div><div className="tiny muted" style={{ marginTop: 3 }}>用于在复盘时回放与核对。超过保留期限的录音可一键清理。</div></div><input type="checkbox" checked={!!consent.allow_recording} onChange={e => saveConsent({ ...consent, allow_recording: e.target.checked })} disabled={busy} /></label>
        <label className="row between" style={{ padding: '10px 0', cursor: 'pointer' }}><div><div className="strong small">允许保存我的声纹 / 合成语音</div><div className="tiny muted" style={{ marginTop: 3 }}>用于在重练时用你自己的声音回放。默认关闭。</div></div><input type="checkbox" checked={!!consent.save_player_voice} onChange={e => saveConsent({ ...consent, save_player_voice: e.target.checked })} disabled={busy} /></label>
        <div className="alert info" style={{ marginTop: 6 }}><Lock size={14} style={{ flexShrink: 0 }} /><span>当前状态：{consent.allow_recording ? '允许保存原始录音' : '不保存原始录音'} · {consent.save_player_voice ? '允许保存声纹' : '不保存声纹'}</span></div>
      </div>
    </div>
    <div className="card pad mt"><div className="card-h"><h3 className="card-title serif"><Sliders size={16} color="#dd8b2e" /> 训练偏好与规则</h3><span className="tiny muted">保存后对下一次会议生效</span></div>
      {rules && <div className="grid g2">{RULES_FIELDS.map(([key, label, desc, opts]) => <div key={key} className="field"><label>{label}</label><div className="small muted" style={{ marginBottom: 6 }}>{desc}</div><select className="input" value={rules[key]} onChange={e => setRules({ ...rules, [key]: e.target.value })}>{opts.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></div>)}</div>}
      {rules && <div className="grid g2 mt-sm"><label className="row between"><div><div className="strong small">自动生成理解确认问题</div><div className="tiny muted" style={{ marginTop: 3 }}>AI 在适当的时候向你确认它是否理解正确。</div></div><input type="checkbox" checked={!!rules.auto_questions} onChange={e => setRules({ ...rules, auto_questions: e.target.checked })} /></label><div className="field"><label>音频保留天数（1–365）</label><div className="row"><input className="input" type="number" min={1} max={365} value={rules.retention_audio_days} onChange={e => setRules({ ...rules, retention_audio_days: e.target.value })} style={{ maxWidth: 140 }} /><span className="small muted" style={{ marginLeft: 10 }}>超过期限的录音会被清理</span></div></div></div>}
      {rules && <div className="row mt"><button className="btn accent" disabled={busy} onClick={saveRules}><Save size={14} /> 保存训练规则</button><button className="btn ghost" disabled={busy} onClick={cleanup}><Eraser size={14} /> 立即清理超期录音</button>{cleanupResult && <span className="small muted">已清理 {cleanupResult.removed} 条（保留 {cleanupResult.retention_days} 天内的录音）</span>}</div>}
    </div>
    <div className="card pad mt"><div className="card-h"><h3 className="card-title serif"><BarChart3 size={16} color="#dd8b2e" /> 用量与透明度</h3><span className="tiny muted">当前运行模式：<Tag color={usage?.provider_mode === 'local' ? 'green' : 'amber'}>{modeLabel[usage?.provider_mode] || usage?.provider_mode || '—'}</Tag></span></div>
      <div className="small muted" style={{ lineHeight: 1.9 }}>{usage?.note} 你可以在下方逐条查看每一次调用消耗了什么，不存在隐藏扣费。</div>
      <button className="btn ghost sm mt-sm" onClick={() => setShowUsage(v => !v)}>{showUsage ? '收起明细' : '展开用量明细'}</button>
      {showUsage && usage && <div className="mt"><div className="grid g3 mb">{(usage.summary || []).length === 0 ? <div className="small muted">暂无用量记录。</div> : (usage.summary || []).map((s: any) => <div key={s.kind} className="card pad-sm" style={{ background: '#faf8f3' }}><div className="tiny muted">{s.kind}</div><div className="strong" style={{ marginTop: 4 }}>{s.calls} 次调用{s.billable_calls ? ` · ${s.billable_calls} 次计费` : ' · 不计费'}</div><div className="tiny muted" style={{ marginTop: 3 }}>合计 {s.quantity} {s.unit} · 预估 {s.estimated_cost || 0} 元</div></div>)}</div>
        {(usage.items || []).length > 0 && <div className="table-wrap"><table className="tbl"><thead><tr><th>时间</th><th>类型</th><th>提供方 / 模型</th><th>数量</th><th>是否计费</th></tr></thead><tbody>{usage.items.slice(0, 25).map((r: any) => <tr key={r.id}><td className="tiny muted">{fmtTime(r.created_at)}</td><td className="small">{r.kind}</td><td className="small">{r.provider} / {r.model}</td><td className="small">{r.quantity} {r.unit}</td><td>{r.billable ? <Tag color="amber">计费</Tag> : <Tag>免费</Tag>}</td></tr>)}</tbody></table></div>}</div>}
    </div>
    <div className="card pad mt" style={{ borderColor: '#e8c9a8' }}><div className="card-h"><h3 className="card-title serif"><Shield size={16} color="#b96617" /> 我的数据</h3></div>
      <div className="row between wrap" style={{ gap: 12 }}><div className="grow" style={{ minWidth: 260 }}><div className="strong small">导出全部个人数据</div><div className="tiny muted" style={{ marginTop: 4, lineHeight: 1.8 }}>包含账号资料、隐私授权、规则、个人模板副本、每一场会议（配置快照、发言、总结与复盘）、练习记录、能力证据、用量与删除历史。JSON 格式，可随时带走。</div></div><button className="btn" disabled={busy} onClick={exportAccount}><Download size={14} /> 导出账号数据</button></div>
      <hr style={{ border: 0, borderTop: '1px solid #f0ece2', margin: '16px 0' }} />
      <div className="row between wrap" style={{ gap: 12 }}><div className="grow" style={{ minWidth: 260 }}><div className="strong small">退出登录</div><div className="tiny muted" style={{ marginTop: 4 }}>仅退出当前浏览器，不会删除任何数据。</div></div><button className="btn ghost" onClick={onLogout}><LogOut size={14} /> 退出登录</button></div>
      <hr style={{ border: 0, borderTop: '1px solid #f0ece2', margin: '16px 0' }} />
      <div className="row between wrap" style={{ gap: 12 }}><div className="grow" style={{ minWidth: 260 }}><div className="strong small" style={{ color: '#a5532f' }}><AlertTriangle size={14} style={{ verticalAlign: -2 }} /> 删除账号与全部数据</div><div className="tiny muted" style={{ marginTop: 4, lineHeight: 1.8 }}>不可恢复。将删除账号、会议、录音文件、个人模板副本、练习、能力证据、用量与规则记录，并清除登录状态。</div></div>{!confirmDelete ? <button className="btn danger" onClick={() => setConfirmDelete(true)}><Trash2 size={14} /> 我想删除账号</button> : null}</div>
      {confirmDelete && <div className="card pad-sm mt" style={{ background: '#fdf3ee', borderColor: '#ecc4b0' }}><div className="small" style={{ lineHeight: 1.85 }}>这是一个不可撤销的操作。建议先导出账号数据。确认请准确输入下面的文字：</div><div className="strong" style={{ margin: '8px 0', letterSpacing: 1 }}>删除我的账号</div><input className="input" value={confirmText} onChange={e => setConfirmText(e.target.value)} placeholder="在此输入确认文字" /><div className="row mt-sm"><button className="btn danger" disabled={busy || confirmText !== '删除我的账号'} onClick={deleteAccount}><Trash2 size={14} /> 确认永久删除</button><button className="btn ghost" onClick={() => { setConfirmDelete(false); setConfirmText(''); }}>取消</button></div></div>}
      {cleanupResult && <div className="alert ok mt"><CheckCircle2 size={14} style={{ flexShrink: 0 }} /><span>已清理 {cleanupResult.removed} 条超期录音（保留期 {cleanupResult.retention_days} 天）。</span></div>}
    </div>
  </div>;
}
