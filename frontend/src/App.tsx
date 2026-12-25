import { useEffect, useState } from 'react';
import { Mountain, LayoutGrid, BookOpen, Copy, Sparkles, TrendingUp, History, Settings as SettingsIcon, LogOut, ChevronRight, Wifi, WifiOff } from 'lucide-react';
import { get, setToken, hasToken, errMsg } from './api';
import { useRoute, go, ToastHost } from './ui';
import Login from './views/Login';
import Hall from './views/Hall';
import { Library, TemplateDetail, TemplateEditor, Copies } from './views/Templates';
import Meeting from './views/Meeting';
import Review from './views/Review';
import Practice from './views/Practice';
import Growth from './views/Growth';
import Records from './views/Records';
import Settings from './views/Settings';

const NAV: [string, string, any, string[]][] = [
  ['学习与练习', '大厅', LayoutGrid, ['hall']],
  ['学习与练习', '模板库', BookOpen, ['templates', 'template']],
  ['学习与练习', '我的副本', Copy, ['copies', 'copy']],
  ['刻意练习', '专项练习', Sparkles, ['practice']],
  ['刻意练习', '成长档案', TrendingUp, ['growth']],
  ['回顾与数据', '会议记录', History, ['records', 'meeting']],
  ['回顾与数据', '设置', SettingsIcon, ['settings', 'review']],
];
const CRUMB: Record<string, string> = { hall: '大厅', templates: '模板库', template: '模板详情', copies: '我的副本', copy: '副本编辑', practice: '专项练习', growth: '成长档案', records: '会议记录', meeting: '会议现场', review: '会议复盘', settings: '设置' };

export default function App() {
  const route = useRoute(); const [user, setUser] = useState<any>(null); const [checking, setChecking] = useState(true); const [bootErr, setBootErr] = useState('');
  const boot = async () => { if (!hasToken()) { setChecking(false); return; } setChecking(true); setBootErr(''); try { const u = await get('/auth/me'); setUser(u); } catch (e) { setToken(''); setUser(null); setBootErr(errMsg(e)); } finally { setChecking(false); } };
  useEffect(() => { boot(); const f = () => { setUser(null); setToken(''); go('/'); }; window.addEventListener('sa-logout', f); return () => window.removeEventListener('sa-logout', f); }, []);
  if (checking) return <div style={{ height: '100vh', display: 'grid', placeItems: 'center', background: '#f4f0e7' }}><div className="center"><div className="brand-mark" style={{ margin: '0 auto 12px' }}><Mountain size={22} /></div><div className="serif strong">SuperAspen</div><div className="small muted" style={{ marginTop: 4 }}>正在回到你的训练场…</div></div></div>;
  if (!user) return <><Login onLogin={u => { setUser(u); if (!location.hash || location.hash === '#/' || location.hash === '#') go('/'); else window.dispatchEvent(new HashChangeEvent('hashchange')); }} /><ToastHost /></>;
  const logout = () => { setToken(''); setUser(null); go('/'); };
  const name = route.name; const nav = NAV.filter(n => n[3].includes(name)); const activeKey = (() => { for (const n of NAV) if (n[3].includes(name)) return n[1]; return '大厅'; })();
  let body: any = null;
  try {
    switch (name) {
      case 'hall': body = <Hall user={user} />; break;
      case 'templates': body = <Library />; break;
      case 'template': body = route.sub === 'edit' ? <TemplateEditor id={route.id} mode="template" /> : <TemplateDetail id={route.id!} />; break;
      case 'copies': body = <Copies />; break;
      case 'copy': body = <TemplateEditor id={route.id} mode="copy" />; break;
      case 'meeting': body = <Meeting id={route.id!} user={user} />; break;
      case 'review': body = <Review id={route.id!} onUserMaybe={boot} />; break;
      case 'practice': body = <Practice />; break;
      case 'growth': body = <Growth />; break;
      case 'records': body = <Records />; break;
      case 'settings': body = <Settings user={user} onLogout={logout} onUpdate={u => { setUser(u); }} />; break;
      default: body = <Hall user={user} />;
    }
  } catch (e) { body = <div className="page"><div className="alert err">页面加载出错：{errMsg(e)}</div></div>; }
  let lastGroup = '';
  return <div className="app">
    <aside className="side">
      <div className="brand" style={{ cursor: 'pointer' }} onClick={() => go('/')}><div className="brand-mark"><Mountain size={22} strokeWidth={2.4} /></div><div className="brand-text"><div className="brand-name">SuperAspen</div><div className="brand-sub">MEETING COACH</div></div></div>
      {NAV.map(([group, label, Icon, keys]) => { const head = group !== lastGroup; lastGroup = group; return <div key={label}>{head && <div className="nav-label">{group}</div>}<button className={'nav-item' + (activeKey === label ? ' on' : '')} onClick={() => go({ '大厅': '/', '模板库': '/templates', '我的副本': '/copies', '专项练习': '/practice', '成长档案': '/growth', '会议记录': '/records', '设置': '/settings' }[label] || '/')}><Icon size={16} />{label}</button></div>; })}
      <div className="side-foot"><div className="side-quote">「<b>先看见</b>自己怎么开口，<br />才谈得上把话说得更好。」</div><div className="side-user" onClick={() => go('/settings')}><div style={{ width: 32, height: 32, borderRadius: 10, background: user.avatar_color || '#dd8b2e', color: '#1d170d', display: 'grid', placeItems: 'center', fontWeight: 700 }}>{(user.name || '我').slice(0, 1)}</div><div className="grow"><div className="nm">{user.name || '我的账号'}</div><div className="rl">{user.headline || '正在练习把话说清楚'}</div></div><span className="out" title="退出登录" onClick={e => { e.stopPropagation(); if (confirm('退出登录？')) logout(); }}><LogOut size={15} /></span></div></div>
    </aside>
    <div className="main">
      <header className="topbar"><div className="crumb"><span>SuperAspen</span><ChevronRight size={12} /><b>{CRUMB[name] || '大厅'}</b>{route.id && name !== 'hall' && <span className="tiny muted mono" style={{ marginLeft: 4 }}>#{String(route.id).slice(0, 8)}</span>}</div><div className="spacer" /><span className="top-chip"><span className="status-dot" />本地训练模式 · 不对外发送你的数据</span></header>
      <div className="scroll" key={name + (route.id || '') + (route.sub || '')}>{bootErr && <div className="alert err">{bootErr}</div>}{body}</div>
    </div>
    <ToastHost />
  </div>;
}
