import { useEffect, useMemo, useState } from 'react';
import { Search, SlidersHorizontal, ArrowLeft, ArrowRight, Clock, Users, Play, Plus, Pencil, Copy, Check, ShieldCheck, AlertTriangle, Trash2, Save, Eye, EyeOff, FileText, History, RotateCcw } from 'lucide-react';
import { get, post, put, patch, del, errMsg, fmtTime } from '../api';
import { go, toast, coverOf, STAGE_LABEL, Tag, Loading, ErrorBox, Modal } from '../ui';
import { VoiceBindingPanel } from './VoicePanel';

const revNo = (x: any) => typeof x?.revision === 'object' && x?.revision ? (x.revision.version ?? '—') : (x?.revision ?? x?.version ?? '—');
const CATS = ['全部', '求职面试', '职场沟通', '商务谈判', '销售客户', '管理教练', '校园社团', '公共服务', '创新创业'];
const STAGES = [{ k: 0, t: '全部阶段' }, { k: 1, t: '第一阶段 · 敢开口' }, { k: 2, t: '第二阶段 · 会倾听' }, { k: 3, t: '第三阶段 · 善表达' }, { k: 4, t: '第四阶段 · 能影响' }];

export function Library() {
  const [list, setList] = useState<any[]>([]); const [q, setQ] = useState(''); const [cat, setCat] = useState('全部'); const [stage, setStage] = useState(0); const [err, setErr] = useState(''); const [loading, setLoading] = useState(true);
  useEffect(() => { (async () => { try { const r = await get('/templates'); setList(r.items || []); } catch (e) { setErr(errMsg(e)); } finally { setLoading(false); } })(); }, []);
  const cats = useMemo(() => ['全部', ...Array.from(new Set(list.map(t => t.category).filter(Boolean)))], [list]);
  const filtered = list.filter(t => (cat === '全部' || t.category === cat) && (!stage || t.stage === stage) && (!q || (t.title + t.summary + (t.tags || []).join(' ')).toLowerCase().includes(q.toLowerCase())));
  return <div className="page">
    <div className="page-head"><div><div className="eyebrow">SCENARIO LIBRARY</div><h1 className="page-title">情境库</h1><p className="page-sub">每一种难开口的对话，都值得先在这里练一遍。选一个场景，带上你的角色，走进那间会议室。</p></div><div className="head-actions"><button className="btn primary" onClick={() => go('/templates/new/edit')}><Plus size={15} /> 新建模板</button><button className="btn ghost" onClick={() => go('/copies')}><FileText size={14} /> 我的副本</button></div></div>
    <ErrorBox msg={err} />
    <div className="row wrap" style={{ gap: 10, marginBottom: 16 }}>
      <div style={{ position: 'relative', flex: '1 1 260px', maxWidth: 380 }}><Search size={15} style={{ position: 'absolute', left: 12, top: 12, color: 'var(--muted)' }} /><input className="input" style={{ paddingLeft: 34 }} placeholder="搜索场景、技能或关键词…" value={q} onChange={e => setQ(e.target.value)} /></div>
      <div className="row wrap" style={{ gap: 6 }}>{cats.map(c => <button key={c} className={'chip' + (cat === c ? ' on' : '')} onClick={() => setCat(c)}>{c}</button>)}</div>
    </div>
    <div className="seg" style={{ marginBottom: 18, flexWrap: 'wrap', width: 'fit-content' }}>{STAGES.map(s => <button key={s.k} className={'seg-btn' + (stage === s.k ? ' on' : '')} onClick={() => setStage(s.k)}>{s.t}</button>)}</div>
    {loading ? <Loading /> : filtered.length === 0 ? <div className="card pad empty"><SlidersHorizontal size={26} /><div>没有符合条件的场景，换个关键词试试。</div></div> : <div className="grid g3">{filtered.map(t => { const c = coverOf(t.cover); return <div key={t.id} className="tmpl-card" onClick={() => go('/templates/' + t.id)}>
      <div className="tmpl-cover" style={{ background: c.bg, color: c.ink }}><span className="glyph">{c.glyph}</span>{t.stage > 0 && <Tag color="ink">{STAGE_LABEL[t.stage] || `第 ${t.stage} 阶段`}</Tag>}</div>
      <div className="tmpl-body"><div className="row between"><div className="tmpl-title">{t.title}</div>{t.owner_id && <span title="我创建的模板" className="tiny muted">自建</span>}</div><div className="tmpl-desc">{t.summary}</div><div className="row wrap" style={{ gap: 5, margin: '8px 0' }}>{(t.tags || []).slice(0, 3).map((x: string) => <span key={x} className="tag">#{x}</span>)}</div><div className="tmpl-foot"><span className="row" style={{ gap: 4 }}><Clock size={12} /> {t.duration_min || 25} 分钟</span><span className="row" style={{ gap: 4 }}><Users size={12} /> {t.roles?.length || 4} 人</span><span style={{ color: '#b96617', fontWeight: 600 }}>进入场景 →</span></div></div>
    </div>; })}</div>}
  </div>;
}

export function TemplateDetail({ id }: { id: string }) {
  const [t, setT] = useState<any>(null); const [role, setRole] = useState(''); const [variant, setVariant] = useState('A'); const [preview, setPreview] = useState<any>(null); const [err, setErr] = useState(''); const [loading, setLoading] = useState(true); const [busy, setBusy] = useState(false); const [rec, setRec] = useState(false); const [tab, setTab] = useState('overview');
  const load = async (r?: string, v?: string) => { try { setLoading(true); const rr = await get(`/templates/${id}`); setT(rr); const r0 = r ?? rr.roles?.find((x: any) => x.seat === 'ai')?.id ?? ''; setRole(r0); const v0 = v ?? rr.variants?.[0]?.key ?? 'A'; setVariant(v0); setErr(''); } catch (e) { setErr(errMsg(e)); } finally { setLoading(false); } };
  useEffect(() => { load(); }, [id]);
  useEffect(() => { if (!t) return; post(`/templates/${id}/preview`, { role_id: role || undefined, variant_key: variant }).then(setPreview).catch(e => setErr(errMsg(e))); }, [t?.id, role, variant]);
  if (loading) return <Loading />; if (!t) return <div className="page"><ErrorBox msg={err} /><button className="btn ghost" onClick={() => go('/templates')}><ArrowLeft size={14} /> 返回情境库</button></div>;
  const c = coverOf(t.cover); const mine = t.owner_id; const isOwner = !!t.owner_id && !!t.content; const roles = t.roles || []; const chosen = roles.find((r: any) => r.id === role) || roles.find((r: any) => r.seat === 'ai'); const pv = preview || {}; const facts = pv.public_facts ?? t.public_facts ?? []; const variants = t.variants || [];
  const start = async () => { if (!chosen) { toast('请选择你要扮演的角色'); return; } setBusy(true); try { const m = await post('/meetings', { template_id: id, role_id: chosen.id, variant_key: variant, allow_recording: rec, max_turns: 12 }); go('/meeting/' + m.id); } catch (e) { toast(errMsg(e), 'err'); } finally { setBusy(false); } };
  const dup = async () => { setBusy(true); try { const cp = await post(`/templates/${id}/copies`, {}); toast('已生成你的个人副本'); go('/copies/' + cp.id + '/edit'); } catch (e) { toast(errMsg(e), 'err'); } finally { setBusy(false); } };
  return <div className="page">
    <button className="btn sm ghost mb" onClick={() => go('/templates')}><ArrowLeft size={14} /> 返回情境库</button>
    <ErrorBox msg={err} />
    <div className="detail-hero" style={{ background: c.bg, color: c.ink }}>
      <span className="glyph">{c.glyph}</span>
      <div style={{ position: 'relative', zIndex: 1 }}>
        <div className="row wrap" style={{ gap: 6 }}>{t.category && <Tag color="ink">{t.category}</Tag>}{t.stage > 0 && <Tag color="ink">{STAGE_LABEL[t.stage]}</Tag>}<Tag color="ink">版本 r{revNo(t)} · {STAGE_LABEL[t.stage] ? '可练习' : '草稿'}</Tag></div>
        <h1>{t.title}</h1><p>{t.summary}</p>
        <div className="row wrap" style={{ gap: 18, marginTop: 14, fontSize: 13 }}><span className="row" style={{ gap: 5 }}><Clock size={14} /> 建议 {t.duration_min || 25} 分钟</span><span className="row" style={{ gap: 5 }}><Users size={14} /> {roles.length} 位与会者</span>{t.difficulty && <span>难度：{t.difficulty}</span>}</div>
        {(t.tags || []).length > 0 && <div className="row wrap" style={{ gap: 6, marginTop: 10 }}>{t.tags.map((x: string) => <span key={x} className="tag">#{x}</span>)}</div>}
      </div>
    </div>
    <div className="grid g-2-1 mt">
      <div>
        <div className="pill-tabs"><button className={'pill' + (tab === 'overview' ? ' on' : '')} onClick={() => setTab('overview')}>情境概览</button><button className={'pill' + (tab === 'facts' ? ' on' : '')} onClick={() => setTab('facts')}>公开信息与规则</button><button className={'pill' + (tab === 'agenda' ? ' on' : '')} onClick={() => setTab('agenda')}>议程与考察</button>{isOwner && <button className={'pill' + (tab === 'private' ? ' on' : '')} onClick={() => setTab('private')}>私密线索（仅自己）</button>}</div>
        {tab === 'overview' && <div className="card pad">
          <h3 className="card-title serif">这场对话关于什么</h3>
          <div style={{ margin: '12px 0' }}><div className="eyebrow" style={{ color: '#b96617' }}>情境背景</div><p style={{ lineHeight: 1.9, marginTop: 6 }}>{t.scenario || t.summary}</p></div>
          <div><div className="eyebrow" style={{ color: '#b96617' }}>你在会场里的目标</div><p style={{ lineHeight: 1.9, marginTop: 6 }}>{t.goal || '根据公开信息与角色立场，推进一场有实质进展的对话。'}</p></div>
          {(t.focus || []).length > 0 && <><div className="eyebrow" style={{ color: '#b96617', marginTop: 14 }}>本次训练重点</div><div className="row wrap" style={{ gap: 6, marginTop: 8 }}>{t.focus.map((f: string) => <Tag key={f} color="amber">{f}</Tag>)}</div></>}
          <div className="alert info mt"><ShieldCheck size={16} style={{ flexShrink: 0 }} /><div>公开预览只会展示你作为参会者应该知道的信息。其他角色的私密目标与隐藏线索不会泄露给你，会由对手或面试官在合适的时机表达出来。</div></div>
        </div>}
        {tab === 'facts' && <div className="card pad">
          <h3 className="card-title serif">公开信息</h3>
          {facts.length === 0 ? <div className="small muted mt">这个场景没有额外的公开资料，请依据角色卡与对话本身获取信息。</div> : facts.map((f: any) => <div key={f.id || f.label} className="card pad-sm" style={{ background: 'var(--paper-2, #f8f5ee)', marginTop: 10 }}><div className="row between"><strong>{f.label || '信息'}</strong>{f.source && <span className="tiny muted">来源：{f.source}</span>}</div><div style={{ marginTop: 6, lineHeight: 1.8 }}>{f.text}</div></div>)}
          {(pv.rules || t.rules || []).length > 0 && <><h3 className="card-title serif" style={{ marginTop: 22 }}>会场规则</h3>{(pv.rules || t.rules).map((r: any) => <div key={r.id || r.name} className="row" style={{ gap: 8, marginTop: 8, alignItems: 'flex-start' }}><Check size={15} color="#3d7360" style={{ marginTop: 3 }} /><div><strong>{r.name}</strong><span className="muted">：{r.value}</span></div></div>)}</>}
          {(pv.agenda || t.agenda || []).length > 0 && tab === 'facts' && <><h3 className="card-title serif" style={{ marginTop: 22 }}>会议议程</h3>{(pv.agenda || t.agenda).map((a: any, i: number) => <div key={a.id || i} className="row" style={{ gap: 12, marginTop: 10 }}><div className="role-dot" style={{ background: '#162b24' }}>{i + 1}</div><div><strong>{a.title}</strong>{a.minutes ? <span className="muted small"> · 约 {a.minutes} 分钟</span> : null}<div className="small muted">{a.description}</div></div></div>)}</>}
        </div>}
        {tab === 'agenda' && <div className="card pad">
          <h3 className="card-title serif">议程安排</h3>
          {(pv.agenda || t.agenda || []).length === 0 ? <div className="small muted mt">本场景为主题式自由对话，不设固定分段议程。</div> : (pv.agenda || t.agenda).map((a: any, i: number) => <div key={a.id || i} className="tl-item" style={{ paddingBottom: 14 }}><div className="row between"><strong>{i + 1}. {a.title}</strong><Tag>{a.minutes || 5} 分钟</Tag></div><div className="small muted" style={{ marginTop: 4 }}>{a.description}</div></div>)}
          <h3 className="card-title serif" style={{ marginTop: 20 }}>会考察什么</h3>
          <div className="small muted" style={{ marginTop: 8, lineHeight: 1.9 }}>复盘会围绕你的目标推进、信息获取、倾听回应、表达清晰与情绪稳定给出证据。{(pv.focus || t.focus || []).length > 0 && `本次特别关注：${(pv.focus || t.focus).join('、')}。`}</div>
        </div>}
        {tab === 'private' && isOwner && <div className="card pad"><h3 className="card-title serif">私密线索（不会对练习者展示）</h3><div className="alert mt"><EyeOff size={16} style={{ flexShrink: 0 }} /><span>以下内容只属于模板拥有者视角，用于核对角色隐藏信息是否完整。</span></div>{(t.content?.private_clues || pv.private_clues || []).length === 0 ? <div className="small muted mt">尚未配置私密线索。</div> : (t.content?.private_clues || pv.private_clues).map((cl: any) => <div key={cl.id} className="card pad-sm mt" style={{ background: '#fbf3e8' }}><div className="row between"><strong>{cl.label || '隐藏信息'}</strong><Tag color="red">{cl.owner_role || '未指定角色'}</Tag></div><div style={{ marginTop: 6 }}>{cl.text}</div>{cl.disclosure_condition && <div className="small muted" style={{ marginTop: 5 }}>释放条件：{cl.disclosure_condition}</div>}</div>)}
          {isOwner && <div className="row wrap mt"><button className="btn sm" onClick={() => go('/templates/' + t.id + '/edit')}><Pencil size={13} /> 编辑模板</button><button className="btn sm ghost" onClick={dup}><Copy size={13} /> 生成个人副本</button></div>}
        </div>}
      </div>
      <div>
        <div className="card pad" style={{ position: 'sticky', top: 12 }}>
          <h3 className="card-title serif">选择你的角色</h3>
          <div className="small muted" style={{ marginBottom: 10 }}>点击切换。私密设定只对相应角色可见，不会展示在预览中。</div>
          {roles.length === 0 && <div className="small muted">模板未配置角色。</div>}
          {roles.map((r: any) => <div key={r.id} className={'roster' + (role === r.id ? ' on' : '')} style={{ cursor: 'pointer' }} onClick={() => { if (r.seat === 'ai') { setRole(r.id); } else if (!isOwner) { setRole(r.id); } else { setRole(r.id); } }}>
            <div className="row between"><div className="row" style={{ gap: 8 }}><div className="role-dot" style={{ background: r.color || '#2f6b55' }}>{(r.name || '?').slice(0, 1)}</div><div><div className="strong">{r.name}</div><div className="tiny muted">{r.title || (r.seat === 'host' ? '会议主持' : '参会者')}</div></div></div>{role === r.id ? <Tag color="green">你将扮演</Tag> : <span className="tiny muted">选择</span>}</div>
            {role === r.id && <div className="small" style={{ marginTop: 8, lineHeight: 1.8 }}>{r.bio}{r.style && <div className="muted">风格：{r.style}</div>}{r.stance && <div className="muted">立场：{r.stance}</div>}</div>}
          </div>)}
          {variants.length > 0 && <><div className="eyebrow" style={{ marginTop: 14, color: '#b96617' }}>情境变体</div><div className="row wrap" style={{ gap: 6, marginTop: 6 }}>{variants.map((v: any) => <button key={v.key} className={'chip' + (variant === v.key ? ' on' : '')} onClick={() => setVariant(v.key)}>{v.label || v.key}</button>)}</div><div className="small muted" style={{ marginTop: 6 }}>{variants.find((v: any) => v.key === variant)?.summary || ''}</div></>}
          <label className="row mt" style={{ gap: 8, alignItems: 'flex-start', cursor: 'pointer' }}><input type="checkbox" checked={rec} onChange={e => setRec(e.target.checked)} style={{ marginTop: 3 }} /><span className="small">允许本次会话使用语音（麦克风）。不勾选也可以全程用文字参会，同样计入成长。</span></label>
          {!isOwner && <div className="alert info mt" style={{ padding: '9px 11px' }}><ShieldCheck size={15} style={{ flexShrink: 0 }} /><span className="small">公开场景 · r{revNo(t)}。你的私密练习内容只有你自己可见。</span></div>}
          <button className="btn accent block" style={{ marginTop: 14 }} disabled={busy || roles.length === 0} onClick={start}><Play size={15} /> {busy ? '正在进入会场…' : '开始这场训练'}</button>
          <div className="row" style={{ gap: 8, marginTop: 10 }}><button className="btn block sm" disabled={busy} onClick={dup}><Copy size={13} /> 复制为我的个人副本</button></div>
          <div className="tiny muted" style={{ marginTop: 8, textAlign: 'center' }}>副本不会影响公开模板；可离线修改、发布或反复练习。</div>
        </div>
      </div>
    </div>
  </div>;
}

function Field({ label, hint, children }: any) { return <label className="field"><div className="field-label">{label}</div>{children}{hint && <div className="hint">{hint}</div>}</label>; }

export function TemplateEditor({ id, mode }: { id?: string; mode: 'new' | 'template' | 'copy' }) {
  const [title, setTitle] = useState(''); const [category, setCategory] = useState('职场沟通'); const [summary, setSummary] = useState(''); const [cover, setCover] = useState('forest'); const [tab, setTab] = useState('basics'); const [loading, setLoading] = useState(mode !== 'new'); const [busy, setBusy] = useState(false); const [err, setErr] = useState(''); const [detail, setDetail] = useState<any>(null); const [vres, setVres] = useState<any>(null); const [copiesList, setCopiesList] = useState<any[]>([]); const [revs, setRevs] = useState<any[]>([]); const [changeNote, setChangeNote] = useState('');
  const [content, setContent] = useState<any>({ title: '', category: '职场沟通', summary: '', cover: 'forest', stage: 1, duration_min: 25, difficulty: '入门', tags: [], goal: '', scenario: '', agenda: [], roles: [], public_facts: [], private_clues: [], variants: [{ key: 'A', label: '标准情境', summary: '', public_facts: [], private_clues: [], events: [], ending: '' }], events: [], rules: [], focus: [], evaluation: { summary_checklist: [] } });
  useEffect(() => { (async () => {
    try {
      if (mode === 'new') { const cp = await post('/templates', { title: '未命名场景', category: '职场沟通', summary: '', cover: 'forest', stage: 1, content: { ...content, title: '未命名场景' } }); go('/templates/' + cp.id + '/edit', true); return; }
      if (mode === 'template') { const t = await get('/templates/' + id); setDetail(t); setTitle(t.title); setCategory(t.category || '职场沟通'); setSummary(t.summary || ''); setCover(t.cover || 'forest'); setContent({ ...content, ...(t.content || {}), ...t }); setContent({ ...(t.content || {}), title: t.title, category: t.category, summary: t.summary, cover: t.cover }); try { setCopiesList((await get(`/templates/${id}/revisions`)).items || []); setRevs((await get(`/templates/${id}/revisions`)).items || []); } catch { } }
      else { const cp = await get('/copies/' + id); setContent({ ...content, ...(cp.content || {}) }); setTitle(cp.title || cp.content?.title || ''); setSummary(cp.content?.summary || ''); try { setCopiesList((await get(`/copies/${id}/versions`)).items || []); } catch { } }
    } catch (e) { setErr(errMsg(e)); } finally { setLoading(false); }
  })(); }, [id, mode]);
  const up = (k: string, v: any) => setContent((c: any) => ({ ...c, [k]: v }));
  const upItem = (k: string, i: number, kk: string, v: any) => setContent((c: any) => { const arr = [...(c[k] || [])]; arr[i] = { ...arr[i], [kk]: v }; return { ...c, [k]: arr }; });
  const addItem = (k: string, item: any) => setContent((c: any) => ({ ...c, [k]: [...(c[k] || []), item] }));
  const rmItem = (k: string, i: number) => setContent((c: any) => ({ ...c, [k]: (c[k] || []).filter((_: any, j: number) => j !== i) }));
  if (loading) return <Loading />;
  const full = { ...content, title, category, summary, cover };
  const validate = async () => { try { const r = await post(mode === 'copy' ? `/copies/${id}/validate` : '/templates/validate', { content: full, title }); setVres(r); if (r.valid) toast('校验通过'); else toast(`发现 ${r.summary?.errors ?? r.errors?.length ?? 0} 个问题`, 'err'); } catch (e) { toast(errMsg(e), 'err'); } };
  const save = async (publish = false) => { setBusy(true); try {
    if (mode === 'template') { const r = await put('/templates/' + id, { title, category, summary, cover, change_note: changeNote || '编辑更新', content: full }); setDetail(r); setRevs((await get(`/templates/${id}/revisions`)).items || []); toast('已保存新修订'); if (publish) await doPublish(r); }
    else if (mode === 'copy') { const r = await patch('/copies/' + id, { title, content: full }); setContent({ ...content, ...(r.content || {}) }); toast('个人副本已保存'); setCopiesList((await get(`/copies/${id}/versions`)).items || []); }
  } catch (e) { toast(errMsg(e), 'err'); } finally { setBusy(false); } };
  const doPublish = async (d?: any) => { try { const r = await post(`/templates/${id}/publish`, { revision_id: (d || detail)?.current_revision_id }); toast('已发布为公开模板'); setDetail(r); } catch (e) { toast(errMsg(e), 'err'); } };
  const restore = async (v: number) => { try { await post(`/copies/${id}/restore/${v}`); toast('已恢复到该版本'); go('/copies/' + id + '/edit', true); } catch (e) { toast(errMsg(e), 'err'); } };
  const remove = async () => { if (!confirm('确定删除这个个人副本吗？此操作不可撤销。')) return; try { await del('/copies/' + id); toast('副本已删除'); go('/copies'); } catch (e) { toast(errMsg(e), 'err'); } };
  const roles = content.roles || []; const agenda = content.agenda || []; const facts = content.public_facts || []; const clues = content.private_clues || []; const variants = content.variants || [];
  const cov = coverOf(cover);
  return <div className="page">
    <div className="page-head"><div><div className="eyebrow">{mode === 'copy' ? 'PERSONAL COPY' : 'TEMPLATE STUDIO'}</div><h1 className="page-title">{mode === 'copy' ? '编辑个人副本' : '模板编辑器'}</h1><p className="page-sub">{mode === 'copy' ? '副本是你自己的练习版本。修改只影响你，不会改公开模板。' : '把真实发生过的难对话，写成别人也能反复练习的场景。'}</p></div><div className="head-actions"><button className="btn ghost" onClick={() => go(mode === 'copy' ? '/copies' : '/templates')}><ArrowLeft size={14} /> 返回</button><button className="btn ghost" onClick={validate}><ShieldCheck size={14} /> 校验</button>{mode === 'copy' && <button className="btn danger sm" onClick={remove}><Trash2 size={13} /> 删除副本</button>}<button className="btn primary" disabled={busy} onClick={() => save(false)}><Save size={14} /> {busy ? '保存中…' : mode === 'template' ? '保存新修订' : '保存副本'}</button>{mode === 'template' && <button className="btn accent" disabled={busy} onClick={() => save(true)}><Check size={14} /> 保存并发布</button>}</div></div>
    <ErrorBox msg={err} />
    {vres && <div className={'alert ' + (vres.valid ? 'ok' : 'err')} style={{ marginBottom: 12 }}><div><strong>{vres.valid ? '校验通过' : `发现 ${vres.summary?.errors ?? vres.errors?.length ?? 0} 个问题`}</strong>{vres.summary?.warnings > 0 && <span> · {vres.summary.warnings} 个提示</span>}<ul style={{ margin: '6px 0 0 18px' }}>{(vres.errors || []).map((x: any, i: number) => <li key={i}>{x.field ? `${x.field}：` : ''}{x.message}</li>)}{(vres.warnings || []).map((x: any, i: number) => <li key={'w' + i} style={{ opacity: .8 }}>提示：{x.message || x}</li>)}</ul>{vres.valid && <div>可以放心开始训练或发布。</div>}</div></div>}
    <div className="editor-layout">
      <div>
        <div className="pill-tabs" style={{ flexWrap: 'wrap' }}>{[['basics', '基本信息'], ['content', '情境与人设'], ['agenda', '议程与信息'], ['variants', '变体'], ['rules', '规则与考察'], ...(mode !== 'new' && id ? [['voice', '角色声纹']] : []), ['history', mode === 'copy' ? '版本历史' : '修订记录']].map(([k, l]) => <button key={k} className={'pill' + (tab === k ? ' on' : '')} onClick={() => setTab(k)}>{l}</button>)}</div>
        {tab === 'basics' && <div className="card pad"><h3 className="card-title serif">场景名片</h3>
          <Field label="场景标题"><input className="input" value={title} onChange={e => setTitle(e.target.value)} placeholder="例如：试用期结束前的绩效沟通" /></Field>
          <div className="grid g2"><Field label="分类"><select className="input" value={category} onChange={e => { setCategory(e.target.value); up('category', e.target.value); }}>{CATS.filter(c => c !== '全部').map(c => <option key={c}>{c}</option>)}</select></Field><Field label="封面"><div className="row wrap" style={{ gap: 6 }}>{Object.keys({ forest: 1, amber: 1, ink: 1, sage: 1, rust: 1, paper: 1 }).map(k => { const cc = coverOf(k); return <button key={k} title={k} onClick={() => setCover(k)} style={{ width: 34, height: 34, borderRadius: 9, background: cc.bg, color: cc.ink, border: cover === k ? '2px solid #dd8b2e' : '1px solid transparent', display: 'grid', placeItems: 'center', fontWeight: 700 }}>{cc.glyph}</button>; })}</div></Field></div>
          <Field label="一句话简介" hint="出现在情境库卡片上，说清楚这是怎样一场对话。"><textarea className="input" rows={2} value={summary} onChange={e => setSummary(e.target.value)} /></Field>
          <div className="grid g3"><Field label="建议时长（分钟）"><input className="input" type="number" min={5} max={120} value={content.duration_min || 25} onChange={e => up('duration_min', Number(e.target.value))} /></Field><Field label="难度"><select className="input" value={content.difficulty || '入门'} onChange={e => up('difficulty', e.target.value)}>{['入门', '进阶', '挑战'].map(x => <option key={x}>{x}</option>)}</select></Field><Field label="成长阶段"><select className="input" value={content.stage || 1} onChange={e => up('stage', Number(e.target.value))}>{[1, 2, 3, 4].map(x => <option key={x} value={x}>{STAGE_LABEL[x]}</option>)}</select></Field></div>
          <div className="grid g2"><Field label="训练重点（逗号分隔）"><input className="input" value={(content.focus || []).join('，')} onChange={e => up('focus', e.target.value.split(/[，,]/).map((x: string) => x.trim()).filter(Boolean))} placeholder="倾听，提问，情绪稳定" /></Field><Field label="标签（逗号分隔）"><input className="input" value={(content.tags || []).join('，')} onChange={e => up('tags', e.target.value.split(/[，,]/).map((x: string) => x.trim()).filter(Boolean))} /></Field></div>
          <div className="card pad-sm" style={{ background: cov.bg, color: cov.ink, borderRadius: 12 }}><div className="eyebrow" style={{ color: 'inherit', opacity: .7 }}>封面预览</div><div className="serif" style={{ fontSize: 22, fontWeight: 700 }}>{cov.glyph} {title || '未命名场景'}</div></div>
        </div>}
        {tab === 'content' && <div>
          <div className="card pad"><h3 className="card-title serif">情境与目标</h3><Field label="情境背景" hint="参会者开场能看到的公开背景。"><textarea className="input" rows={4} value={content.scenario || ''} onChange={e => up('scenario', e.target.value)} /></Field><Field label="练习目标" hint="玩家在这场对话里要达成什么。"><textarea className="input" rows={3} value={content.goal || ''} onChange={e => up('goal', e.target.value)} /></Field></div>
          <div className="card pad mt"><div className="card-h"><h3 className="card-title serif">参会角色（{roles.length}）</h3><button className="btn sm accent" onClick={() => addItem('roles', { id: 'r' + Date.now().toString(36), name: '新角色', seat: roles.length === 0 ? 'host' : 'ai', title: '', bio: '', style: '', stance: '', constraints: '', color: '#2f6b55', voice: '', actions: [] })}><Plus size={13} /> 添加角色</button></div>
            <div className="small muted" style={{ marginBottom: 8 }}>建议 3–4 位角色：1 位主持引导（host），其余为 AI 扮演（ai）；玩家会在开始前选择自己要扮演的角色。</div>
            {roles.map((r: any, i: number) => <div key={r.id || i} className="card pad-sm mt" style={{ background: '#faf7f0' }}>
              <div className="row between" style={{ marginBottom: 6 }}><div className="row" style={{ gap: 8 }}><div className="role-dot" style={{ background: r.color || '#2f6b55' }}>{(r.name || '?').slice(0, 1)}</div><strong>角色 {i + 1}</strong><select className="input" style={{ width: 'auto', padding: '3px 8px', fontSize: 12 }} value={r.seat || 'ai'} onChange={e => upItem('roles', i, 'seat', e.target.value)}><option value="host">主持（host）</option><option value="ai">AI 扮演（ai）</option></select></div><button className="btn sm ghost" onClick={() => rmItem('roles', i)}><Trash2 size={13} /></button></div>
              <div className="grid g2"><Field label="角色 ID"><input className="input" value={r.id || ''} onChange={e => upItem('roles', i, 'id', e.target.value)} /></Field><Field label="姓名 / 称呼"><input className="input" value={r.name || ''} onChange={e => upItem('roles', i, 'name', e.target.value)} /></Field></div>
              <div className="grid g2"><Field label="职务 / 身份"><input className="input" value={r.title || ''} onChange={e => upItem('roles', i, 'title', e.target.value)} /></Field><Field label="沟通风格"><input className="input" value={r.style || ''} onChange={e => upItem('roles', i, 'style', e.target.value)} placeholder="例如：直接、重事实、时间紧" /></Field></div>
              <Field label="角色简介"><textarea className="input" rows={2} value={r.bio || ''} onChange={e => upItem('roles', i, 'bio', e.target.value)} /></Field>
              <div className="grid g2"><Field label="立场与诉求"><input className="input" value={r.stance || ''} onChange={e => upItem('roles', i, 'stance', e.target.value)} /></Field><Field label="行为约束"><input className="input" value={r.constraints || ''} onChange={e => upItem('roles', i, 'constraints', e.target.value)} /></Field></div>
            </div>)}
          </div>
        </div>}
        {tab === 'agenda' && <div>
          <div className="card pad"><div className="card-h"><h3 className="card-title serif">会议议程</h3><button className="btn sm accent" onClick={() => addItem('agenda', { id: 'a' + Date.now().toString(36), title: '新环节', minutes: 5, description: '' })}><Plus size={13} /> 添加环节</button></div>
            {agenda.length === 0 && <div className="small muted">还没有议程环节。添加 3–4 个环节会让对话更有推进感。</div>}
            {agenda.map((a: any, i: number) => <div key={a.id || i} className="row mt" style={{ gap: 8, alignItems: 'flex-start' }}><div style={{ flex: 1 }}><div className="row"><input className="input" style={{ flex: 1 }} value={a.title || ''} onChange={e => upItem('agenda', i, 'title', e.target.value)} placeholder="环节标题" /><input className="input" style={{ width: 76 }} type="number" min={1} value={a.minutes || 5} onChange={e => upItem('agenda', i, 'minutes', Number(e.target.value))} /></div><input className="input mt-sm" value={a.description || ''} onChange={e => upItem('agenda', i, 'description', e.target.value)} placeholder="这一环节要发生什么" /></div><button className="btn sm ghost" onClick={() => rmItem('agenda', i)}><Trash2 size={13} /></button></div>)}
          </div>
          <div className="card pad mt"><div className="card-h"><h3 className="card-title serif">公开信息（所有玩家可见）</h3><button className="btn sm accent" onClick={() => addItem('public_facts', { id: 'f' + Date.now().toString(36), label: '信息', text: '', source: '' })}><Plus size={13} /> 添加信息</button></div>
            {facts.map((f: any, i: number) => <div key={f.id || i} className="card pad-sm mt" style={{ background: '#f7f9f5' }}><div className="row"><input className="input" value={f.label || ''} onChange={e => upItem('public_facts', i, 'label', e.target.value)} placeholder="信息标题" /><input className="input" value={f.source || ''} onChange={e => upItem('public_facts', i, 'source', e.target.value)} placeholder="来源（可选）" style={{ maxWidth: 150 }} /><button className="btn sm ghost" onClick={() => rmItem('public_facts', i)}><Trash2 size={13} /></button></div><textarea className="input mt-sm" rows={2} value={f.text || ''} onChange={e => upItem('public_facts', i, 'text', e.target.value)} placeholder="信息内容" /></div>)}
          </div>
          <div className="card pad mt"><div className="card-h"><h3 className="card-title serif">私密线索（仅指定角色及其扮演者可见）</h3><button className="btn sm accent" onClick={() => addItem('private_clues', { id: 'c' + Date.now().toString(36), owner_role: roles[1]?.id || '', label: '隐藏信息', text: '', disclosure_condition: '', sensitive: false })}><Plus size={13} /> 添加线索</button></div>
            {clues.map((cl: any, i: number) => <div key={cl.id || i} className="card pad-sm mt" style={{ background: '#fbf3e8' }}><div className="row"><input className="input" value={cl.label || ''} onChange={e => upItem('private_clues', i, 'label', e.target.value)} placeholder="线索标题" /><select className="input" style={{ maxWidth: 160 }} value={cl.owner_role || ''} onChange={e => upItem('private_clues', i, 'owner_role', e.target.value)}><option value="">选择所属角色</option>{roles.map((r: any) => <option key={r.id} value={r.id}>{r.name}</option>)}</select><button className="btn sm ghost" onClick={() => rmItem('private_clues', i)}><Trash2 size={13} /></button></div><textarea className="input mt-sm" rows={2} value={cl.text || ''} onChange={e => upItem('private_clues', i, 'text', e.target.value)} placeholder="只有该角色知道的隐藏信息（不会直接展示给玩家）" /><input className="input mt-sm" value={cl.disclosure_condition || ''} onChange={e => upItem('private_clues', i, 'disclosure_condition', e.target.value)} placeholder="释放条件：在什么情况下可以透露" /></div>)}
          </div>
        </div>}
        {tab === 'variants' && <div className="card pad"><div className="card-h"><h3 className="card-title serif">情境变体</h3><button className="btn sm accent" onClick={() => addItem('variants', { key: String.fromCharCode(65 + variants.length), label: '新变体', summary: '', public_facts: [], private_clues: [], events: [], ending: '' })}><Plus size={13} /> 添加变体</button></div>
          <div className="small muted" style={{ marginBottom: 8 }}>变体可以改变关键信息与角色隐藏立场（如预算档位、真实原因），让同一场景多练几次也不会背答案。玩家不选择时默认使用第一个变体。</div>
          {variants.map((v: any, i: number) => <div key={i} className="card pad-sm mt" style={{ background: '#f7f9f5' }}><div className="card-h"><div className="row"><input className="input" style={{ width: 60 }} value={v.key || ''} onChange={e => upItem('variants', i, 'key', e.target.value.toUpperCase())} placeholder="A" /><input className="input" value={v.label || ''} onChange={e => upItem('variants', i, 'label', e.target.value)} placeholder="变体名称" /></div><button className="btn sm ghost" onClick={() => rmItem('variants', i)}><Trash2 size={13} /></button></div><input className="input mt-sm" value={v.summary || ''} onChange={e => upItem('variants', i, 'summary', e.target.value)} placeholder="变体简述（仅拥有者可见）" /><div className="grid g2 mt-sm"><textarea className="input" rows={2} value={(v.hidden_facts || v.public_facts || []).map((x: any) => typeof x === 'string' ? x : x.text || '').join('\n')} onChange={e => upItem('variants', i, 'public_facts', e.target.value.split('\n').map((s: string) => s.trim()).filter(Boolean))} placeholder="变体覆盖的公开信息（每行一条）" /><textarea className="input" rows={2} value={(v.private_clues || []).map((x: any) => typeof x === 'string' ? x : (x.owner_role ? `[${x.owner_role}] ` : '') + (x.text || '')).join('\n')} onChange={e => upItem('variants', i, 'private_clues', e.target.value.split('\n').map((s: string) => s.trim()).filter(Boolean))} placeholder="变体覆盖的私密线索（每行一条）" /></div></div>)}
        </div>}
        {tab === 'rules' && <div className="card pad"><div className="card-h"><h3 className="card-title serif">会场规则</h3><button className="btn sm accent" onClick={() => addItem('rules', { id: 'r' + Date.now().toString(36), name: '规则', value: '' })}><Plus size={13} /> 添加规则</button></div>{content.rules?.map((r: any, i: number) => <div key={i} className="row mt" style={{ gap: 8 }}><input className="input" style={{ maxWidth: 170 }} value={r.name || ''} onChange={e => upItem('rules', i, 'name', e.target.value)} placeholder="规则名" /><input className="input" value={r.value || ''} onChange={e => upItem('rules', i, 'value', e.target.value)} placeholder="规则说明" /><button className="btn sm ghost" onClick={() => rmItem('rules', i)}><Trash2 size={13} /></button></div>)}
          <Field label="复盘考察项（每行一条）" hint="复盘时据此核对你是否提供了具体证据。"><textarea className="input mt" rows={5} value={(content.evaluation?.summary_checklist || content.summary_checklist || []).join('\n')} onChange={e => up('evaluation', { ...(content.evaluation || {}), summary_checklist: e.target.value.split('\n').map(s => s.trim()).filter(Boolean) })} placeholder="是否明确了沟通目标&#10;是否给出了可执行的时间与责任人" /></Field>
        </div>}
        {tab === 'voice' && mode !== 'new' && <div>
          <VoiceBindingPanel scope={mode === 'copy' ? 'copy' : 'template'} targetId={id} roles={roles} />
          <div className="small muted" style={{ margin: '8px 4px' }}>提示：新增或修改角色 ID 后，请先点击右上角「{mode === 'copy' ? '保存副本' : '保存新修订'}」再绑定，绑定以已保存的角色为准；个人副本绑定只对你自己的副本生效。</div>
        </div>}
        {tab === 'history' && <div className="card pad"><h3 className="card-title serif"><History size={16} /> {mode === 'copy' ? '个人副本版本历史' : '模板修订记录'}</h3>
          {copiesList.length === 0 && <div className="small muted mt">还没有历史版本。保存后会自动留下记录。</div>}
          {copiesList.slice().reverse().map((v: any) => <div key={v.id || v.version} className="row between mt" style={{ padding: '10px 0', borderBottom: '1px solid #eee9de' }}><div><strong>{mode === 'copy' ? `v${v.version}` : `修订 r${v.revision ?? v.version}`} · {v.title}</strong><div className="small muted">{v.change_note || (mode === 'copy' ? '副本保存' : '模板更新')} · {fmtTime(v.created_at)}</div></div>{mode === 'copy' && v.version && mode === 'copy' && <button className="btn sm ghost" onClick={() => restore(v.version)}><RotateCcw size={13} /> 恢复</button>}</div>)}
        </div>}
      </div>
      <div>
        <div className="card pad" style={{ position: 'sticky', top: 12 }}>
          <div className="eyebrow" style={{ color: '#b96617' }}>LIVE PREVIEW</div>
          <div className="card pad-sm mt" style={{ background: cov.bg, color: cov.ink, borderRadius: 12 }}><div className="serif" style={{ fontSize: 18, fontWeight: 700 }}>{cov.glyph} {title || '未命名场景'}</div><div className="small" style={{ opacity: .8, marginTop: 4 }}>{summary || '还没有简介'}</div></div>
          <div className="row wrap mt-sm" style={{ gap: 5 }}>{roles.map((r: any) => <span key={r.id} className="tag"><span className="role-dot" style={{ width: 14, height: 14, fontSize: 8, display: 'inline-grid', marginRight: 4, verticalAlign: 'middle', background: r.color || '#2f6b55' }}>{(r.name || '?')[0]}</span>{r.name}{r.seat === 'host' ? ' · 主持' : ''}</span>)}</div>
          <div className="small muted mt">角色 {roles.length} · 议程 {agenda.length} 节 · 公开信息 {facts.length} 条 · 隐藏线索 {clues.length} 条 · 变体 {variants.length} 个</div>
          {roles.filter((r: any) => r.seat !== 'host').length < 2 && <div className="alert mt"><AlertTriangle size={15} style={{ flexShrink: 0 }} /><span className="small">至少需要 2 位非主持角色，才能让玩家有真实的对话对手。</span></div>}
          {mode === 'template' && <><Field label="修订说明"><input className="input" value={changeNote} onChange={e => setChangeNote(e.target.value)} placeholder="例如：补充了变体 B 的预算信息" /></Field><div className="tiny muted">当前修订 r{revNo(detail)}。保存会生成新修订，不影响历史版本；发布后其他用户立即可见。</div></>}
          <div className="row wrap mt" style={{ gap: 8 }}><button className="btn sm" onClick={() => go('/templates/' + (mode === 'copy' ? (detail?.template_id || '') : id))} disabled={mode === 'copy' && !detail?.template_id}><Eye size={13} /> {mode === 'copy' ? '查看原模板' : '预览'} </button></div>
        </div>
      </div>
    </div>
  </div>;
}

export function Copies() {
  const [list, setList] = useState<any[]>([]); const [err, setErr] = useState(''); const [loading, setLoading] = useState(true);
  useEffect(() => { get('/copies').then(r => setList(r.items || [])).catch(e => setErr(errMsg(e))).finally(() => setLoading(false)); }, []);
  return <div className="page">
    <div className="page-head"><div><div className="eyebrow">MY COPIES</div><h1 className="page-title">我的个人副本</h1><p className="page-sub">从公开模板复制到你自己的账下，自由修改、反复练习，不影响别人。</p></div><div className="head-actions"><button className="btn ghost" onClick={() => go('/templates')}><ArrowLeft size={14} /> 去情境库挑选</button></div></div>
    <ErrorBox msg={err} />
    {loading ? <Loading /> : list.length === 0 ? <div className="card pad empty"><FileText size={26} /><div>还没有个人副本。到情境库打开一个场景，点击「复制为我的个人副本」。</div><button className="btn accent" style={{ marginTop: 12 }} onClick={() => go('/templates')}>浏览情境库 <ArrowRight size={14} /></button></div> : <div className="grid g2">{list.map(cp => { const cc = cp.content || {}; const cov = coverOf(cc.cover); return <div key={cp.id} className="card pad" style={{ display: 'flex', gap: 14 }}>
      <div style={{ width: 54, height: 54, borderRadius: 14, background: cov.bg, color: cov.ink, display: 'grid', placeItems: 'center', fontWeight: 700, fontSize: 20, flexShrink: 0 }}>{cov.glyph}</div>
      <div className="grow"><div className="strong serif" style={{ fontSize: 16 }}>{cp.title}</div><div className="small muted" style={{ marginTop: 3 }}>{cc.summary || '个人副本'}</div><div className="tiny muted" style={{ marginTop: 5 }}>来源：{cp.source_template_title || cp.template_title || '公开模板'} · v{cp.version ?? cp.current_version ?? 1} · 更新于 {fmtTime(cp.updated_at)}</div><div className="row wrap" style={{ gap: 6, marginTop: 10 }}><button className="btn sm primary" onClick={() => go('/copies/' + cp.id + '/edit')}><Pencil size={12} /> 编辑</button><button className="btn sm" onClick={() => go('/copies/' + cp.id)}><Eye size={12} /> 查看</button></div></div>
    </div>; })}</div>}
  </div>;
}
