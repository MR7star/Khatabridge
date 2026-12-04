import { FormEvent, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ApiError, login } from '../api/client';
import { useAuth } from '../auth/AuthContext';
export function LoginPage() {
 const auth=useAuth(), navigate=useNavigate(); const [identifier,setIdentifier]=useState(''),[password,setPassword]=useState(''),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 async function submit(e:FormEvent){e.preventDefault();setError('');if(!identifier.trim()||!password){setError('Enter your login identifier and password.');return;}setBusy(true);try{auth.loginWith(await login({login_identifier:identifier.trim(),password}));navigate('/dashboard',{replace:true});}catch(err){const api=err instanceof ApiError?err:null;setError(api?.status===429?`${api.message}${api.retryAfter?` Try again in ${api.retryAfter} seconds.`:''}`:api?.status===401?'Login identifier or password is incorrect.':api?.message??'Unable to log in.');}finally{setBusy(false);}}
 return <main className="auth-shell"><section className="auth-card"><Brand/><p className="eyebrow">WELCOME BACK</p><h1>Sign in to your account</h1><p className="muted">Pick up where you left off with your business records.</p><form onSubmit={submit} noValidate><label>Login identifier<input autoComplete="username" value={identifier} onChange={e=>setIdentifier(e.target.value)} placeholder="you@example.com"/></label><label>Password<input type="password" autoComplete="current-password" value={password} onChange={e=>setPassword(e.target.value)}/></label>{error&&<p role="alert" className="error">{error}</p>}<button disabled={busy}>{busy?'Signing in…':'Sign in'}</button></form><p className="switch">New to KhataBridge? <Link to="/register">Create an account</Link></p></section></main>
}
function Brand(){return <div className="brand"><span className="brand-mark">K</span><span>KhataBridge</span></div>}
