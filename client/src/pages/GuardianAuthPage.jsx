import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { apiFetch } from '../api';
import '../styles/auth.css';

export default function GuardianAuthPage() {
  const navigate = useNavigate();
  const [tab, setTab] = useState('login');

  const [loginUser, setLoginUser] = useState('');
  const [loginPass, setLoginPass] = useState('');
  const [loginLoading, setLoginLoading] = useState(false);
  const [loginMsg, setLoginMsg] = useState({ type: '', text: '' });

  const [fullName, setFullName] = useState('');
  const [email, setEmail] = useState('');
  const [phone, setPhone] = useState('');
  const [signupUser, setSignupUser] = useState('');
  const [signupPass, setSignupPass] = useState('');
  const [signupLoading, setSignupLoading] = useState(false);
  const [signupMsg, setSignupMsg] = useState({ type: '', text: '' });

  useEffect(() => {
    document.title = 'NeuroSense - Guardian Portal';
    apiFetch('/auth/status?role=guardian')
      .then(({ res, data }) => {
        if (res.ok && data?.authenticated) {
          navigate('/guardian/dashboard', { replace: true });
        }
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
    setLoginLoading(true);
    try {
      const { res, data } = await apiFetch('/auth/guardian/login', {
        method: 'POST',
        body: JSON.stringify({ username: loginUser.trim(), password: loginPass }),
      });
      if (res.ok && data?.success) {
        setLoginMsg({
          type: 'success',
          text: 'Login successful! Redirecting to Guardian Dashboard...',
        });
        setTimeout(() => navigate('/guardian/dashboard'), 700);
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

    if (username.length < 3 || username.length > 50) {
      setSignupMsg({ type: 'error', text: 'Username must be 3-50 characters' });
      return;
    }
    if (signupPass.length < 6) {
      setSignupMsg({ type: 'error', text: 'Password must be at least 6 characters' });
      return;
    }

    setSignupLoading(true);
    try {
      const { res, data } = await apiFetch('/auth/guardian/signup', {
        method: 'POST',
        body: JSON.stringify({
          username,
          password: signupPass,
          full_name: fullName.trim(),
          email: email.trim(),
          phone: phone.trim(),
        }),
      });
      if (res.ok && data?.success) {
        setSignupMsg({ type: 'success', text: 'Guardian account created! Redirecting...' });
        setTimeout(() => navigate('/guardian/dashboard'), 700);
      } else {
        setSignupMsg({ type: 'error', text: data?.detail || 'Registration failed' });
        setSignupLoading(false);
      }
    } catch {
      setSignupMsg({ type: 'error', text: 'Cannot reach server. Is it running?' });
      setSignupLoading(false);
    }
  }

  return (
    <div className="auth-shell guardian-auth">
      <div className="auth-wrapper">
        <div className="auth-brand">
          <div className="auth-brand-icon">🛡️</div>
          <div className="auth-brand-title">
            <h1>NeuroSense Guardian</h1>
            <p>Elderly Care Monitoring Module</p>
          </div>
        </div>

        <div className="auth-card">
          <div className="auth-tabs">
            <button
              type="button"
              className={`auth-tab ${tab === 'login' ? 'active' : ''}`}
              onClick={() => switchTab('login')}
            >
              Guardian Login
            </button>
            <button
              type="button"
              className={`auth-tab ${tab === 'signup' ? 'active' : ''}`}
              onClick={() => switchTab('signup')}
            >
              Register Guardian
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
                    placeholder="Enter guardian username"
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
                    placeholder="Enter password"
                    autoComplete="current-password"
                    value={loginPass}
                    onChange={(e) => setLoginPass(e.target.value)}
                    required
                  />
                </div>
                <button type="submit" className="auth-btn-submit" disabled={loginLoading}>
                  {loginLoading ? 'Logging in...' : 'Log In'}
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
                  <label>Full Name</label>
                  <input
                    type="text"
                    placeholder="Enter your full name"
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                    required
                  />
                </div>
                <div className="auth-form-group">
                  <label>Email Address</label>
                  <input
                    type="email"
                    placeholder="name@example.com"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    required
                  />
                </div>
                <div className="auth-form-group">
                  <label>Phone Number</label>
                  <input
                    type="tel"
                    placeholder="Enter contact number"
                    value={phone}
                    onChange={(e) => setPhone(e.target.value)}
                    required
                  />
                </div>
                <div className="auth-form-group">
                  <label>Username</label>
                  <input
                    type="text"
                    placeholder="3-50 characters"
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
                    placeholder="Min 6 characters"
                    autoComplete="new-password"
                    value={signupPass}
                    onChange={(e) => setSignupPass(e.target.value)}
                    required
                  />
                </div>
                <button type="submit" className="auth-btn-submit" disabled={signupLoading}>
                  {signupLoading ? 'Registering...' : 'Create Guardian Account'}
                </button>
              </form>
            </div>
          )}
        </div>

        <div className="auth-footer-note">
          Are you an Elderly BCI User? <Link to="/login">Go to User Portal</Link>
        </div>
      </div>
    </div>
  );
}
