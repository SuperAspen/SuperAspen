import { useEffect, useState } from 'react';
import { Mountain, ArrowRight, Clock, Users, Sparkles, TrendingUp, Play, BookOpen, Flame, Compass } from 'lucide-react';
import { get, errMsg, fmtTime } from '../api';
import { go, coverOf, STAGE_LABEL, statusLabel, Tag, Loading, ErrorBox } from '../ui';
export default function Hall({ user }: { user: any }) {
  const [meetings, setMeetings] = useState<any[]>([]); const [templates, setTemplates] = useState<any[]>([]); const [growth, setGrowth] = useState<any>(null); const [err, setErr] = useState(''); const [loading, setLoading] = useState(true);
  useEffect(() => { (async () => { try { const [m, t, g] = await Promise.all([get('/meetings'), get('/templates'), get('/growth')]); setMeetings(m.items || []); setTemplates(t.items || []); setGrowth(g); } catch (e) { setErr(errMsg(e)); } finally { setLoading(false); } })(); }, []);
  if (loading) return <Loading />;
  const active = meetings.filter(m => m.status === 'active' || m.status === 'running');
  const finished = meetings.filter(m => m.status === 'ended' || m.status === 'completed');
  const hour = new Date().getHours(); const greet = hour < 6 ? '夜深了' : hour < 11 ? '早上好' : hour < 14 ? '中午好' : hour < 18 ? '下午好' : '晚上好';
  const overall = growth?.overall; const caps = growth?.capabilities || [];
  return <div className="page">
    <ErrorBox msg={err} />
    <div className="hero">
      <svg className="mtn" viewBox="0 0 300 200" preserveAspectRatio="xMidYMax meet"><path d="M0 200 L80 80 L125 130 L180 30 L240 120 L300 70 L300 200 Z" fill="#fff"/><path d="M180 30 L165 55 L178 50 L190 62 L195 47 Z" fill="#f0b562"/></svg>
      <div className="eyebrow">TRAINING GROUND · 训练大厅</div>
      <h1>{greet}，{user?.name || '同学'}。</h1>
      <p>真正让人成长的，不是想好了再开口，而是在被追问时依然能把话说清楚。今天就从一个真实的问题开始。</p>
      <div className="hero-actions"><button className="btn accent" onClick={() => go('/templates')}><Compass size={15} /> 挑选一个训练场景</button>{active.length > 0 && <button className="btn ghost" onClick={() => go('/meeting/' + active[0].id)}><Play size={14} /> 继续「{active[0].title}」</button>}</div>
    </div>
    <div className="grid g4 mb">
      <div className="card pad stat"><div className="stat-ic"><Mountain size={20} /></div><div><div className="stat-num">{meetings.length}</div><div className="stat-lb">已开启的训练</div></div></div>
      <div className="card pad stat"><div className="stat-ic" style={{ background: '#e6f0e9', color: '#2f6b55' }}><TrendingUp size={20} /></div><div><div className="stat-num">{overall != null ? overall : '—'}</div><div className="stat-lb">综合能力均分（满分 100）</div></div></div>
      <div className="card pad stat"><div className="stat-ic" style={{ background: '#fbeedb', color: '#9a5a12' }}><Flame size={20} /></div><div><div className="stat-num">{growth?.evidence_count ?? 0}</div><div className="stat-lb">条有效成长证据</div></div></div>
      <div className="card pad stat"><div className="stat-ic" style={{ background: '#eef1f6', color: '#3a5f86' }}><BookOpen size={20} /></div><div><div className="stat-num">{templates.length}</div><div className="stat-lb">个可练场景</div></div></div>
    </div>
    {active.length > 0 && <>
      <div className="card-h mt"><h3 className="card-title"><Play size={16} color="#dd8b2e" /> 正在进行</h3></div>
      <div className="grid g2 mb">{active.map(m => <div key={m.id} className="card pad" style={{ display: 'flex', alignItems: 'center', gap: 14, cursor: 'pointer', borderColor: '#e7c98f' }} onClick={() => go('/meeting/' + m.id)}>
        <div style={{ width: 42, height: 42, borderRadius: 12, background: '#fbf0dc', display: 'grid', placeItems: 'center', color: '#b96617' }}><Play size={18} /></div>
        <div className="grow"><div className="strong serif" style={{ fontSize: 15 }}>{m.title}</div><div className="small muted">你扮演「{m.role_name || '参会者'}」 · {fmtTime(m.created_at)} 开启</div></div>
        <button className="btn accent sm">回到会场 <ArrowRight size={13} /></button>
      </div>)}</div>
    </>}
    <div className="card-h mt"><div><h3 className="card-title"><Sparkles size={16} color="#dd8b2e" /> 为你推荐的情境</h3><div className="small muted" style={{ marginTop: 3 }}>每个情境都是一次无法重来、但可以重练的真实对话。</div></div><button className="btn sm ghost" onClick={() => go('/templates')}>全部模板 <ArrowRight size={13} /></button></div>
    <div className="grid g3 mb">{templates.slice(0, 3).map((t, i) => { const c = coverOf(t.cover); return <div key={t.id} className="tmpl-card" onClick={() => go('/templates/' + t.id)}>
      <div className="tmpl-cover" style={{ background: c.bg, color: c.ink }}><span className="glyph">{c.glyph}</span><Tag color="ink">第 {t.stage} 阶段 · {STAGE_LABEL[t.stage] || ''}</Tag></div>
      <div className="tmpl-body"><div className="tmpl-title">{t.title}</div><div className="tmpl-desc">{t.summary}</div><div className="tmpl-foot"><span className="row" style={{ gap: 4 }}><Clock size={12} /> {t.duration_min || 25} 分钟</span><span className="row" style={{ gap: 4 }}><Users size={12} /> {t.roles?.length || 4} 位参与者</span><span style={{ color: '#b96617', fontWeight: 600 }}>{i === 0 ? '推荐开始' : '进入场景'} →</span></div></div>
    </div>; })}</div>
    <div className="grid g-2-1">
      <div className="card pad">
        <div className="card-h"><h3 className="card-title"><Clock size={16} color="#dd8b2e" /> 最近训练</h3><button className="btn sm ghost" onClick={() => go('/records')}>全部记录 <ArrowRight size={13} /></button></div>
        {finished.length === 0 && meetings.length === 0 ? <div className="empty">还没有训练记录。选一个场景，开第一场会吧。</div> : <div className="timeline-events">{(finished.length ? finished : meetings).slice(0, 5).map(m => <div key={m.id} className="ev" style={{ cursor: 'pointer' }} onClick={() => go((m.status === 'ended' || m.status === 'completed') ? '/review/' + m.id : '/meeting/' + m.id)}>
          <div className="t">{fmtTime(m.created_at)}</div>
          <div><div className="strong">{m.title}</div><div className="small muted">扮演「{m.role_name || '参会者'}」</div></div>
          <div className="row">{m.overall_score != null ? <Tag color="amber">{m.overall_score} 分</Tag> : <Tag>{statusLabel(m.status)}</Tag>}</div>
        </div>)}</div>}
      </div>
      <div className="card pad">
        <div className="card-h"><h3 className="card-title"><TrendingUp size={16} color="#dd8b2e" /> 能力速览</h3><button className="btn sm ghost" onClick={() => go('/growth')}>成长档案 <ArrowRight size={13} /></button></div>
        {!growth?.has_data ? <div className="small muted" style={{ lineHeight: 1.9 }}>生成第一份会议复盘，或完成一次高质量专项练习后，你的八项能力画像会在这里浮现。</div> : caps.filter((c: any) => c.score != null).slice(0, 5).map((c: any) => <div key={c.key} className="cap-row"><span className="nm">{c.label}</span><div className="bar score-bar"><i style={{ width: `${Math.min(100, c.score)}%` }} /></div><span className="val">{c.score}</span></div>)}
        <button className="btn sm block mt" onClick={() => go('/practice')}><Sparkles size={13} /> 做一次 3 分钟专项练习</button>
      </div>
    </div>
  </div>;
}
