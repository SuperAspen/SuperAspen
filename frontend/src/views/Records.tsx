import { useEffect, useMemo, useState } from 'react';
import { History, Download, Trash2, ArrowRight, Search, GitBranch, FileText, Calendar, RotateCcw, Filter } from 'lucide-react';
import { get, del, errMsg, fmtTime } from '../api';
import { go, toast, Tag, Loading, ErrorBox, statusLabel } from '../ui';

export default function Records() {
  const [items, setItems] = useState<any[]>([]); const [err, setErr] = useState(''); const [loading, setLoading] = useState(true); const [q, setQ] = useState(''); const [tab, setTab] = useState<'all' | 'ended' | 'branch' | 'active'>('all'); const [busyId, setBusyId] = useState('');
  const load = async () => { setLoading(true); setErr(''); try { const r = await get('/meetings'); setItems(r.items || []); } catch (e) { setErr(errMsg(e)); } finally { setLoading(false); } };
  useEffect(() => { load(); }, []);
  const list = useMemo(() => items.filter(m => { if (tab === 'ended' && m.status !== 'ended') return false; if (tab === 'active' && m.status === 'ended') return false; if (tab === 'branch' && !m.source_type?.startsWith('branch')) return false; if (q.trim() && !(m.title + ' ' + (m.role_name || '')).toLowerCase().includes(q.trim().toLowerCase())) return false; return true; }), [items, tab, q]);
  const branchKindLabel: Record<string, string> = { replay: '时间轴重练', alternative_role: '换角色演练', alternative_variant: '换情境演练' };
  const doExport = async (id: string, fmt: string, title: string) => { setBusyId(id + fmt); try { const res = await fetch(`/api/meetings/${id}/export?format=${fmt}`, { headers: { Authorization: 'Bearer ' + (localStorage.getItem('sa_token') || '') } }); if (!res.ok) throw new Error('导出失败'); const blob = await res.blob(); const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = `${title || 'meeting'}.${fmt}`; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1500); toast('已开始下载'); } catch (e) { toast(errMsg(e)); } finally { setBusyId(''); } };
  const remove = async (m: any) => { if (!confirm(`确定删除「${m.title}」吗？\n\n将永久删除这场会议的发言、总结、复盘与录音，并撤回由它产生的成长证据；已派生的重练分支保留。此操作不可恢复。`)) return; setBusyId(m.id); try { await del('/meetings/' + m.id); toast('会议记录已删除'); setItems(x => x.filter(i => i.id !== m.id)); } catch (e) { toast(errMsg(e)); } finally { setBusyId(''); } };
  if (loading) return <Loading text="正在翻阅你的会议记录…" />;
  const counts = { all: items.length, ended: items.filter(m => m.status === 'ended').length, active: items.filter(m => m.status !== 'ended').length, branch: items.filter(m => m.source_type?.startsWith('branch')).length };
  return <div className="page">
    <div className="page-head"><div><div className="eyebrow">MEETING RECORDS</div><h1 className="page-title">会议记录</h1><p className="page-sub">每一场开口都值得留下证据。你可以随时回到复盘、重练，或者把记录带走、删除。</p></div><div className="head-actions"><button className="btn ghost" onClick={load}><RotateCcw size={14} /> 刷新</button><button className="btn accent" onClick={() => go('/')}>开一场新会议 <ArrowRight size={14} /></button></div></div>
    <ErrorBox msg={err} />
    <div className="card pad">
      <div className="row between wrap" style={{ gap: 10 }}>
        <div className="seg" style={{ margin: 0 }}>{([['all', '全部'], ['ended', '已完成'], ['active', '未结束'], ['branch', '重练分支']] as const).map(([k, l]) => <button key={k} className={tab === k ? 'on' : ''} onClick={() => setTab(k)}>{l}（{counts[k]}）</button>)}</div>
        <div className="row"><Search size={15} color="#9a8d7a" /><input className="input" style={{ width: 240, marginLeft: 4 }} placeholder="按标题或角色搜索…" value={q} onChange={e => setQ(e.target.value)} /></div>
      </div>
      {list.length === 0 ? <div className="empty"><History size={30} color="#c9bda8" /><div className="serif" style={{ marginTop: 8 }}>{items.length === 0 ? '还没有会议记录' : '没有符合条件的记录'}</div><div className="small muted" style={{ marginTop: 6 }}>{items.length === 0 ? '去大厅挑一个模板，和 AI 角色开一场会。结束后这里会自动留下记录。' : '试试切换筛选条件或清空搜索关键词。'}</div>{items.length === 0 && <button className="btn accent mt" onClick={() => go('/')}>去大厅看看 <ArrowRight size={14} /></button>}</div> : <div className="mt">
        {list.map(m => <div key={m.id} style={{ padding: '16px 0', borderBottom: '1px solid #f0ece2' }}>
          <div className="row between wrap" style={{ gap: 12, alignItems: 'flex-start' }}>
            <div className="grow" style={{ minWidth: 240, cursor: 'pointer' }} onClick={() => go(m.status === 'ended' && m.overall_score != null ? '/review/' + m.id : '/meeting/' + m.id)}>
              <div className="row wrap" style={{ gap: 6 }}><span className="serif strong" style={{ fontSize: 17 }}>{m.title}</span>{m.status === 'ended' ? <Tag color="green">已结束</Tag> : <Tag color="amber">{statusLabel(m.status)}</Tag>}{m.branch_kind && <Tag color="blue"><GitBranch size={11} style={{ verticalAlign: -1 }} /> {branchKindLabel[m.branch_kind] || m.branch_kind}</Tag>}{m.source_type === 'template' && <Tag>模板</Tag>}{m.variant_key && m.variant_key !== 'default' && <Tag>{m.variant_key}</Tag>}</div>
              <div className="row wrap tiny muted" style={{ gap: 12, marginTop: 7 }}><span><Calendar size={12} style={{ verticalAlign: -2 }} /> {fmtTime(m.created_at)}</span>{m.ended_at && <span>结束于 {fmtTime(m.ended_at)}</span>}{m.role_name && <span>我的角色：{m.role_name}</span>}{m.parent_meeting_id && <span>派生自另一场会议</span>}</div>
            </div>
            <div className="row wrap" style={{ gap: 8 }}>
              {m.overall_score != null && <div style={{ textAlign: 'right', marginRight: 6 }}><div className="tiny muted">复盘综合分</div><div className="serif strong" style={{ fontSize: 22, color: m.overall_score >= 70 ? '#2f6b55' : '#b96617' }}>{m.overall_score}</div></div>}
              {m.status === 'ended' ? <><button className="btn sm accent" onClick={() => go('/review/' + m.id)}><FileText size={13} /> 看复盘</button><button className="btn sm ghost" onClick={() => go('/meeting/' + m.id)}>会场</button></> : <button className="btn sm accent" onClick={() => go('/meeting/' + m.id)}>继续会议 <ArrowRight size={13} /></button>}
              <div className="row" style={{ gap: 2 }}><button className="btn sm ghost" title="导出 Markdown" disabled={busyId === m.id + 'md'} onClick={() => doExport(m.id, 'md', m.title)}><Download size={13} /> MD</button><button className="btn sm ghost" title="导出 JSON" disabled={busyId === m.id + 'json'} onClick={() => doExport(m.id, 'json', m.title)}>JSON</button><button className="btn sm ghost" title="导出纯文本" disabled={busyId === m.id + 'txt'} onClick={() => doExport(m.id, 'txt', m.title)}>TXT</button></div>
              <button className="btn sm ghost" title="删除会议及录音" disabled={busyId === m.id} onClick={() => remove(m)} style={{ color: '#a5532f' }}><Trash2 size={13} /></button>
            </div>
          </div>
        </div>)}
      </div>}
    </div>
    <div className="card pad mt" style={{ background: '#faf8f3' }}><div className="row" style={{ gap: 10 }}><Filter size={15} color="#b96617" style={{ flexShrink: 0, marginTop: 2 }} /><div className="small muted" style={{ lineHeight: 1.9 }}>删除会议会同时移除该会议的发言、总结、复盘、录音文件以及由复盘产生的成长证据记录，但不会影响你已经完成并计入的专项练习证据。重练分支拥有独立的快照与记录，需要单独删除。你也可以在 <button className="link" onClick={() => go('/settings')}>设置</button> 中导出或删除整个账号的数据。</div></div></div>
  </div>;
}
