import { useState } from 'react';
import { Mountain, ArrowRight, Sparkles } from 'lucide-react';
import { post, setToken, errMsg } from '../api';
export default function Login({ onLogin }: { onLogin: (u: any) => void }) {
  const [mode, setMode] = useState<'login' | 'register'>('login');
  const [email, setEmail] = useState('demo@superaspen.app'); const [password, setPassword] = useState('SuperAspen2026!'); const [name, setName] = useState('');
  const [busy, setBusy] = useState(false); const [err, setErr] = useState('');
  async function submit(e: React.FormEvent) {
    e.preventDefault(); setErr(''); setBusy(true);
    try {
      if (mode === 'register') { const r = await post('/auth/register', { email, password, name }); setToken(r.token); onLogin(r.user); }
      else { const r = await post('/auth/login', { email, password }); setToken(r.token); onLogin(r.user); }
    } catch (e) { setErr(errMsg(e)); } finally { setBusy(false); }
  }
  async function demo() {
    setErr(''); setBusy(true);
    try { const r = await post('/auth/login', { email: 'demo@superaspen.app', password: 'SuperAspen2026!' }); setToken(r.token); onLogin(r.user); }
    catch (e) { setErr(errMsg(e)); } finally { setBusy(false); }
  }
  return <div className="login">
    <div className="login-art">
      <div className="glow" />
      <svg className="peaks" viewBox="0 0 800 420" preserveAspectRatio="none"><path d="M0 420 L140 250 L230 320 L380 110 L510 280 L620 190 L800 420 Z" fill="#0e1e18" opacity=".55"/><path d="M0 420 L120 330 L260 370 L430 230 L560 330 L690 270 L800 360 L800 420 Z" fill="#0a1712" opacity=".7"/><path d="M380 110 L350 158 L375 150 L395 172 L420 140 Z" fill="#f0b562" opacity=".35"/></svg>
      <div className="brand"><div className="brand-mark"><Mountain size={22} strokeWidth={2.4} /></div><div className="brand-text"><div className="brand-name">SuperAspen</div><div className="brand-sub">MEETING COACH</div></div></div>
      <div className="login-copy">
        <div className="k">把每一场会议，练成你的主场</div>
        <h1>在真实的交锋里，<br />长出<em>表达的力量</em>。</h1>
        <p>与立场各异的 AI 角色同席，在安全的环境里练习提问、核证、说服与收束。散会之后，你会拿到一份不被稀释的复盘。</p>
      </div>
      <div className="login-points"><div className="lp"><b>9</b> 类专项练习</div><div className="lp"><b>8</b> 项能力画像</div><div className="lp"><b>100%</b> 可回放复盘</div></div>
    </div>
    <div className="login-form-wrap"><form className="login-form" onSubmit={submit}>
      <div className="eyebrow">欢迎回来</div>
      <h2 style={{ marginTop: 8 }}>{mode === 'login' ? '从容入席' : '创建你的席位'}</h2>
      <div className="lead">{mode === 'login' ? '继续上一场没有说完的练习。' : '从今天开始，认真对待每一次开口。'}</div>
      <div className="seg"><button type="button" className={mode === 'login' ? 'on' : ''} onClick={() => setMode('login')}>登录</button><button type="button" className={mode === 'register' ? 'on' : ''} onClick={() => setMode('register')}>注册</button></div>
      {mode === 'register' && <div className="field"><label>怎么称呼你</label><input className="input" value={name} onChange={e => setName(e.target.value)} placeholder="例如：林夏" required /></div>}
      <div className="field"><label>邮箱</label><input className="input" type="email" value={email} onChange={e => setEmail(e.target.value)} placeholder="you@example.com" required /></div>
      <div className="field"><label>密码</label><input className="input" type="password" value={password} onChange={e => setPassword(e.target.value)} placeholder="至少 6 位" required minLength={6} /></div>
      {err && <div className="alert err">{err}</div>}
      <button className="btn primary block" type="submit" disabled={busy} style={{ padding: '11px' }}>{busy ? '正在入场…' : mode === 'login' ? '进入训练场' : '注册并开始'} <ArrowRight size={15} /></button>
      <div className="demo-box"><b>体验账号</b>　demo@superaspen.app<br /><b>体验密码</b>　SuperAspen2026!<br /><button type="button" className="btn sm accent mt-sm" onClick={demo} disabled={busy}><Sparkles size={13} /> 一键体验</button></div>
    </form></div>
  </div>;
}
