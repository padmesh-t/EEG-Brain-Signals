import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { apiFetch } from '../api';
import '../styles/auth.css';

export default function UserAuthPage() {
  const navigate = useNavigate();
  const [tab, setTab] = useState('login');

  const [loginUser, setLoginUser] = useState('');
  const [loginPass, setLoginPass] = useState('');
  const [loginLoading, setLoginLoading] = useState(false);
  const [loginMsg, setLoginMsg] = useState({ type: '', text: '' });

  const [signupUser, setSignupUser] = useState('');
  const [signupPass, setSignupPass] = useState('');
  const [signupConfirm, setSignupConfirm] = useState('');
  const [signupLoading, setSignupLoading] = useState(false);
  const [signupMsg, setSignupMsg] = useState({ type: '', text: '' });

  useEffect(() => {
    document.title = 'NeuroSense - Login';
    apiFetch('/auth/status?role=user')
      .then(({ res, data }) => {
        if (res.ok && data?.authenticated) navigate('/dashboard', { replace: true });
      })
      .catch(() => {});
  }, [navigate]);

  function switchTab(next) {
    setTab(next);
    setLoginMsg({ type: '', text: '' });
    setSignupMsg({ type: '', text: '' });
  }

  async function handleLogin(e) {
    e.preventDefault();
    setLoginMsg({ type: '', text: '' });
    const username = loginUser.trim();
    if (!username || !loginPass) {
      setLoginMsg({ type: 'error', text: 'Please fill in all fields' });
      return;
    }

    setLoginLoading(true);
    try {
      const { res, data } = await apiFetch('/auth/login', {
        method: 'POST',
        body: JSON.stringify({ username, password: loginPass }),
      });
      if (res.ok && data?.success) {
        setLoginMsg({ type: 'success', text: 'Login successful! Redirecting...' });
        setTimeout(() => navigate('/dashboard'), 700);
      } else {
        setLoginMsg({ type: 'error', text: data?.detail || 'Invalid username or password' });
        setLoginLoading(false);
      }
    } catch {
      setLoginMsg({ type: 'error', text: 'Cannot reach server. Is it running?' });
      setLoginLoading(false);
    }
  }

  async function handleSignup(e) {
    e.preventDefault();
    setSignupMsg({ type: '', text: '' });
    const username = signupUser.trim();

    if (!username || !signupPass || !signupConfirm) {
      setSignupMsg({ type: 'error', text: 'Please fill in all fields' });
      return;
    }
    if (username.length < 3 || username.length > 20) {
      setSignupMsg({ type: 'error', text: 'Username must be 3-20 characters' });
      return;
    }
    if (!/^[a-zA-Z0-9_]+$/.test(username)) {
      setSignupMsg({
        type: 'error',
        text: 'Username can only contain letters, numbers, and underscores',
      });
      return;
    }
    if (signupPass.length < 6) {
      setSignupMsg({ type: 'error', text: 'Password must be at least 6 characters' });
      return;
    }
    if (signupPass !== signupConfirm) {
      setSignupMsg({ type: 'error', text: 'Passwords do not match' });
      return;
    }

    setSignupLoading(true);
    try {
      const { res, data } = await apiFetch('/auth/signup', {
        method: 'POST',
        body: JSON.stringify({ username, password: signupPass }),
      });
      if (res.ok && data?.success) {
        setSignupMsg({ type: 'success', text: 'Account created! Redirecting...' });
        setTimeout(() => navigate('/dashboard'), 700);
      } else {
        setSignupMsg({ type: 'error', text: data?.detail || 'Signup failed' });
        setSignupLoading(false);
      }
    } catch {
      setSignupMsg({ type: 'error', text: 'Cannot reach server. Is it running?' });
      setSignupLoading(false);
    }
  }

  return (
    <div className="auth-shell">
      <div className="auth-wrapper">
        <div className="auth-brand">
          <div className="auth-brand-icon">🧠</div>
          <div className="auth-brand-title">
            <h1>NeuroSense</h1>
            <p>EEG Brain-Computer Interface</p>
          </div>
        </div>

        <div className="auth-card">
          <div className="auth-tabs">
            <button
              type="button"
              className={`auth-tab ${tab === 'login' ? 'active' : ''}`}
              onClick={() => switchTab('login')}
            >
              Login
            </button>
            <button
              type="button"
              className={`auth-tab ${tab === 'signup' ? 'active' : ''}`}
              onClick={() => switchTab('signup')}
            >
              Sign Up
            </button>
          </div>

          {tab === 'login' ? (
            <div>
              {loginMsg.text && (
                <div className={loginMsg.type === 'error' ? 'auth-error-msg' : 'auth-success-msg'}>
                  {loginMsg.text}
                </div>
              )}
              <form onSubmit={handleLogin}>
                <div className="auth-form-group">
                  <label>Username</label>
                  <input
                    type="text"
                    placeholder="Enter your username"
                    autoComplete="username"
                    value={loginUser}
                    onChange={(e) => setLoginUser(e.target.value)}
                    required
                  />
                </div>
                <div className="auth-form-group">
                  <label>Password</label>
                  <input
                    type="password"
                    placeholder="Enter your password"
                    autoComplete="current-password"
                    value={loginPass}
                    onChange={(e) => setLoginPass(e.target.value)}
                    required
                  />
                </div>
                <button type="submit" className="auth-btn-submit" disabled={loginLoading}>
                  {loginLoading ? 'Logging in...' : 'Login'}
                </button>
              </form>
            </div>
          ) : (
            <div>
              {signupMsg.text && (
                <div className={signupMsg.type === 'error' ? 'auth-error-msg' : 'auth-success-msg'}>
                  {signupMsg.text}
                </div>
              )}
              <form onSubmit={handleSignup}>
                <div className="auth-form-group">
                  <label>Username</label>
                  <input
                    type="text"
                    placeholder="3-20 characters, letters and numbers"
                    autoComplete="username"
                    value={signupUser}
                    onChange={(e) => setSignupUser(e.target.value)}
                    required
                  />
                </div>
                <div className="auth-form-group">
                  <label>Password</label>
                  <input
                    type="password"
                    placeholder="At least 6 characters"
                    autoComplete="new-password"
                    value={signupPass}
                    onChange={(e) => setSignupPass(e.target.value)}
                    required
                  />
                </div>
                <div className="auth-form-group">
                  <label>Confirm Password</label>
                  <input
                    type="password"
                    placeholder="Repeat your password"
                    autoComplete="new-password"
                    value={signupConfirm}
                    onChange={(e) => setSignupConfirm(e.target.value)}
                    required
                  />
                </div>
                <button type="submit" className="auth-btn-submit" disabled={signupLoading}>
                  {signupLoading ? 'Creating account...' : 'Create Account'}
                </button>
              </form>
            </div>
          )}
        </div>

        <div className="auth-footer-note">
          NeuroSense v2.0 — Your brain, your data.
          <div style={{ marginTop: '14px' }}>
            Are you a Guardian? <Link to="/guardian/login">Go to Guardian Portal &rarr;</Link>
          </div>
        </div>
      </div>
    </div>
  );
}
