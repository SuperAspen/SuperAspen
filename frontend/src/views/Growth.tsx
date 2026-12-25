import { useEffect, useState } from 'react';
import { TrendingUp, TrendingDown, Minus, Sparkles, ArrowRight, Award, Target, BookOpen, RefreshCw, Compass } from 'lucide-react';
import { get, errMsg, fmtTime } from '../api';
import { go, Tag, Loading, ErrorBox } from '../ui';

const SHORT: Record<string, string> = { clarity: '清晰', structure: '结构', listening: '倾听', questioning: '提问', influence: '影响', adaptability: '应变', pacing: '节奏', consensus: '共识' };

function Radar({ items }: { items: any[] }) {
  const n = items.length || 8; const size = 320; const c = size / 2; const R = 112;
  const pt = (i: number, v: number) => { const a = -Math.PI / 2 + (i * 2 * Math.PI) / n; return [c + Math.cos(a) * R * v, c + Math.sin(a) * R * v]; };
  const rings = [0.25, 0.5, 0.75, 1];
  const polygon = (v: number) => items.length ? items.map((_, i) => pt(i, v).join(',')).join(' ') : '';
  const dataPts = items.length ? items.map((it, i) => pt(i, Math.max(0.04, (it.score || 0) / 100)).join(',')).join(' ') : '';
  return <svg viewBox={`0 0 ${size} ${size}`} style={{ width: '100%', maxWidth: 340, height: 'auto', display: 'block', margin: '0 auto' }}>
    {rings.map(r => <polygon key={r} points={polygon(r)} fill="none" stroke="#e7e1d3" strokeWidth="1" />)}
    {items.map((_, i) => { const [x, y] = pt(i, 1); return <line key={i} x1={c} y1={c} x2={x} y2={y} stroke="#e7e1d3" strokeWidth="1" />; })}
    {items.length > 0 && <polygon points={dataPts} fill="rgba(221,139,46,.22)" stroke="#dd8b2e" strokeWidth="2" strokeLinejoin="round" />}
    {items.map((it, i) => { if (it.score == null) return null; const [x, y] = pt(i, Math.max(0.04, it.score / 100)); return <circle key={it.key} cx={x} cy={y} r="4" fill="#dd8b2e" stroke="#fff" strokeWidth="1.5" />; })}
    {items.map((it, i) => { const [x, y] = pt(i, 1.19); return <g key={it.key}><text x={x} y={y} textAnchor="middle" dominantBaseline="middle" fontSize="12" fill="#4c4336" fontWeight="600">{SHORT[it.key] || it.label}</text><text x={x} y={y + 15} textAnchor="middle" dominantBaseline="middle" fontSize="11" fill={it.score == null ? '#b8ad9a' : '#b96617'} fontWeight="700">{it.score == null ? '—' : it.score}</text></g>; })}
  </svg>;
}

export default function Growth() {
  const [data, setData] = useState<any>(null); const [err, setErr] = useState(''); const [loading, setLoading] = useState(true); const [evFilter, setEvFilter] = useState(''); const [evs, setEvs] = useState<any[]>([]); const [evLoading, setEvLoading] = useState(false); const [cat, setCat] = useState<any[]>([]);
  const load = async () => { setLoading(true); setErr(''); try { const [g, c] = await Promise.all([get('/growth'), get('/exercises/catalog')]); setData(g); setCat(c.items || []); } catch (e) { setErr(errMsg(e)); } finally { setLoading(false); } };
  const loadEv = async (cap: string) => { setEvLoading(true); try { const r = await get('/growth/evidence' + (cap ? '?capability=' + cap : '')); setEvs(r.items || []); } catch (e) { setErr(errMsg(e)); } finally { setEvLoading(false); } };
  useEffect(() => { load(); }, []); useEffect(() => { loadEv(evFilter); }, [evFilter]);
  if (loading) return <Loading text="正在整理你的成长档案…" />;
  if (err && !data) return <div className="page"><ErrorBox msg={err} /></div>;
  const caps = data?.capabilities || []; const capLabel = (k: string) => caps.find((c: any) => c.key === k)?.label || k;
  const ranked = caps.filter((c: any) => c.score != null).sort((a: any, b: any) => (a.score || 0) - (b.score || 0));
  return <div className="page">
    <div className="page-head"><div><div className="eyebrow">GROWTH PORTRAIT</div><h1 className="page-title">成长档案</h1><p className="page-sub">这里不给你贴标签，只记录那些被确认有效的努力。分数仅用于观察自己的变化，不构成任何评价。</p></div><div className="head-actions"><button className="btn ghost" onClick={load}><RefreshCw size={14} /> 刷新</button><button className="btn accent" onClick={() => go('/practice')}><Sparkles size={14} /> 去做专项练习</button></div></div>
    <ErrorBox msg={err} />
    <div className="grid g-1-2">
      <div className="card pad" style={{ display: 'flex', flexDirection: 'column', alignItems: 'center' }}>
        <div className="row between" style={{ width: '100%' }}><h3 className="card-title serif"><Compass size={16} color="#dd8b2e" /> 八项能力画像</h3><span className="tiny muted">满分 100</span></div>
        <div style={{ width: '100%', marginTop: 6 }}><Radar items={caps} /></div>
        <div className="small muted" style={{ textAlign: 'center', lineHeight: 1.9, marginTop: 2 }}>{data?.notice}</div>
        <div className="grid g2" style={{ width: '100%', marginTop: 12, gap: 10 }}>
          <div className="card pad-sm" style={{ background: '#fbf3e5' }}><div className="row"><Award size={15} color="#b96617" /><span className="small muted" style={{ marginLeft: 6 }}>当前最稳</span></div><div className="serif strong" style={{ fontSize: 16, marginTop: 4 }}>{data?.strength ? capLabel(data.strength) : '待积累'}</div></div>
          <div className="card pad-sm" style={{ background: '#eaf1ec' }}><div className="row"><Target size={15} color="#2f6b55" /><span className="small muted" style={{ marginLeft: 6 }}>最值得投入</span></div><div className="serif strong" style={{ fontSize: 16, marginTop: 4 }}>{data?.weakest ? capLabel(data.weakest) : '待积累'}</div></div>
        </div>
      </div>
      <div>
        <div className="grid g3 mb"><div className="card pad"><div className="eyebrow">综合观察分</div><div className="big-num" style={{ marginTop: 6 }}>{data?.overall ?? '—'}<span className="small muted" style={{ fontWeight: 400 }}> / 100</span></div><div className="small muted" style={{ marginTop: 4 }}>取八项中有数据项的最近 6 次均值</div></div><div className="card pad"><div className="eyebrow">有效证据</div><div className="big-num" style={{ marginTop: 6 }}>{data?.evidence_count ?? 0}<span className="small muted" style={{ fontWeight: 400 }}> 条</span></div><div className="small muted" style={{ marginTop: 4 }}>来自高质量复盘与达标练习</div></div><div className="card pad"><div className="eyebrow">已覆盖能力</div><div className="big-num" style={{ marginTop: 6 }}>{ranked.length}<span className="small muted" style={{ fontWeight: 400 }}> / 8</span></div><div className="small muted" style={{ marginTop: 4 }}>{ranked.length < 8 ? `还有 ${8 - ranked.length} 项等待第一次有效证据` : '八项能力都有记录了'}</div></div></div>
        <div className="card pad"><h3 className="card-title serif"><TrendingUp size={16} color="#dd8b2e" /> 各项能力详情</h3>
          <div className="mt-sm">{caps.map((c: any) => <div key={c.key} style={{ padding: '11px 0', borderBottom: '1px solid #f0ece2' }}><div className="row between"><div className="row"><span className="strong" style={{ minWidth: 78 }}>{c.label}</span>{c.score != null ? (c.delta != null && c.delta !== 0 ? <span className="tiny" style={{ marginLeft: 6, color: c.delta > 0 ? '#2f6b55' : '#a5532f', display: 'inline-flex', alignItems: 'center', gap: 2 }}>{c.delta > 0 ? <TrendingUp size={12} /> : <TrendingDown size={12} />} 较上轮 {c.delta > 0 ? '+' : ''}{c.delta}</span> : <span className="tiny muted" style={{ marginLeft: 6 }}>数据积累中</span>) : <span className="tiny muted" style={{ marginLeft: 8 }}>尚无有效证据</span>}</div><div className="row"><span className="small muted" style={{ marginRight: 10 }}>{c.sample_count} 条证据</span><span className="strong" style={{ minWidth: 38, textAlign: 'right', color: c.score == null ? '#b8ad9a' : c.score >= 70 ? '#2f6b55' : '#b96617' }}>{c.score == null ? '—' : c.score}</span></div></div><div className="bar" style={{ marginTop: 6 }}><i style={{ width: (c.score || 0) + '%' }} /></div>
            {c.score == null && <div className="tiny muted" style={{ marginTop: 5 }}>去做一次「{c.label}」专项练习并拿到 70 分以上，这里就会亮起来。<button className="link tiny" style={{ marginLeft: 4 }} onClick={() => go('/practice')}>去练习 →</button></div>}
            {c.top_evidence?.length > 0 && <div className="tiny muted" style={{ marginTop: 5 }}>最近一次：{c.top_evidence[0].excerpt?.slice(0, 64)}{c.top_evidence[0].excerpt?.length > 64 ? '…' : ''}</div>}
          </div>)}</div>
        </div>
      </div>
    </div>
    {ranked.length > 0 && <div className="card pad mt"><div className="card-h"><h3 className="card-title serif"><Target size={16} color="#dd8b2e" /> 给你的下一步建议</h3><button className="btn sm accent" onClick={() => go('/practice')}><Sparkles size={13} /> 挑选专项</button></div>
      <div className="grid g3"><div className="card pad-sm" style={{ background: '#f7fbf8', borderColor: '#cfe3d5' }}><Tag color="green">保持长板</Tag><div className="strong serif mt-sm">{capLabel(ranked[ranked.length - 1].key)} · {ranked[ranked.length - 1].score}</div><div className="small muted" style={{ marginTop: 5, lineHeight: 1.85 }}>这是你目前最稳的能力。下一场会议里有意识地用它带动讨论，比如在关键节点用它帮团队收束。</div><button className="btn ghost sm mt-sm" onClick={() => go('/practice')}>用专项再巩固 <ArrowRight size={12} /></button></div>
      <div className="card pad-sm" style={{ background: '#fbf3e5', borderColor: '#ecd6ae' }}><Tag color="amber">优先补短</Tag><div className="strong serif mt-sm">{capLabel(ranked[0].key)} · {ranked[0].score}</div><div className="small muted" style={{ marginTop: 5, lineHeight: 1.85 }}>先别急着全面开花。只挑这一项，做 2–3 次专项练习，每次都把反馈里的「下一步怎么改」真正用进去。</div><button className="btn sm accent mt-sm" onClick={() => go('/practice')}>去练{SHORT[ranked[0].key] || ranked[0].label} <ArrowRight size={12} /></button></div>
      <div className="card pad-sm" style={{ background: '#faf8f3' }}><Tag>把练习带回会场</Tag><div className="strong serif mt-sm">下一场真实会议</div><div className="small muted" style={{ marginTop: 5, lineHeight: 1.85 }}>能力不是练出来的分数，是在真实交锋里的选择。下一场会议结束后，记得生成复盘——那是最有分量的证据。</div><button className="btn ghost sm mt-sm" onClick={() => go('/')}>回大厅开一场 <ArrowRight size={12} /></button></div></div></div>}
    <div className="card pad mt"><div className="card-h"><h3 className="card-title serif"><BookOpen size={16} color="#dd8b2e" /> 证据清单</h3><div className="row wrap" style={{ gap: 6 }}><button className={'btn sm ' + (evFilter === '' ? 'accent' : 'ghost')} onClick={() => setEvFilter('')}>全部</button>{caps.map((c: any) => <button key={c.key} className={'btn sm ' + (evFilter === c.key ? 'accent' : 'ghost')} onClick={() => setEvFilter(c.key)}>{c.label}</button>)}</div></div>
      {evLoading ? <Loading text="正在读取证据…" /> : evs.length === 0 ? <div className="empty small">{evFilter ? '这项能力还没有有效证据。' : '还没有证据。完成一次高质量专项练习或会议复盘后，记录会出现在这里。'}</div> : evs.map((e: any) => <div key={e.id} style={{ padding: '12px 0', borderBottom: '1px solid #f0ece2' }}><div className="row between wrap"><div className="row"><Tag color={e.source_type === 'exercise' ? 'green' : 'amber'}>{e.source_type === 'exercise' ? '专项练习' : '会议复盘'}</Tag><span className="strong small" style={{ marginLeft: 8 }}>{capLabel(e.capability)}</span><span className="tiny muted" style={{ marginLeft: 8 }}>{fmtTime(e.created_at)}</span></div><span className="strong" style={{ color: e.score >= 70 ? '#2f6b55' : '#b96617' }}>{e.score} 分</span></div>{e.detail?.title && <div className="small strong" style={{ marginTop: 5 }}>{e.detail.title}</div>}{e.excerpt && <div className="small muted" style={{ marginTop: 4, lineHeight: 1.85 }}>「{e.excerpt}」</div>}{(e.detail?.reading || []).length > 0 && <div className="tiny" style={{ marginTop: 4, color: '#2f6b55' }}>观察：{e.detail.reading.join('；')}</div>}{e.source_type === 'exercise' && e.source_meeting_id && <button className="btn ghost sm mt-sm" onClick={() => go('/practice?meeting=' + e.source_id)}>回到相关练习</button>}</div>)}</div>
  </div>;
}
