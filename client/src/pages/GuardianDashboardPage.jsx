import { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { apiFetch } from '../api';
import WaveformCanvas from '../components/WaveformCanvas';
import BandPowersCard from '../components/BandPowersCard';
import EmotionCard from '../components/EmotionCard';
import SignalQualityCard from '../components/SignalQualityCard';
import RecentActivityCard from '../components/RecentActivityCard';
import '../styles/guardian.css';

export default function GuardianDashboardPage() {
  const navigate = useNavigate();
  const [authed, setAuthed] = useState(false);

  const [connectedUsers, setConnectedUsers] = useState([]);
  const [showSearch, setShowSearch] = useState(true);
  const [searchQuery, setSearchQuery] = useState('');
  const [searchResult, setSearchResult] = useState(null);

  const [monitoredUser, setMonitoredUser] = useState(null);
  const [eeg, setEeg] = useState(null);
  const [waveData, setWaveData] = useState(() => new Array(500).fill(2048));
  const [waveStats, setWaveStats] = useState({ min: null, max: null, std: null });

  const fetchConnectedUsers = useCallback(async () => {
    try {
      const { res, data } = await apiFetch('/api/guardian/connected_users');
      if (!res.ok || !Array.isArray(data)) return;
      setConnectedUsers(data);
      if (data.length > 0) {
        setShowSearch(false);
        setMonitoredUser((prev) => prev || data[0]);
      } else {
        setShowSearch(true);
        setMonitoredUser(null);
      }
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    document.title = 'NeuroSense Guardian Control Center';
    apiFetch('/auth/me?role=guardian')
      .then(({ res, data }) => {
        if (!res.ok || !data?.authenticated || data.account_type !== 'guardian') {
          navigate('/guardian/login', { replace: true });
        } else {
          setAuthed(true);
          fetchConnectedUsers();
        }
      })
      .catch(() => navigate('/guardian/login', { replace: true }));
  }, [navigate, fetchConnectedUsers]);

  useEffect(() => {
    if (!authed || !monitoredUser) return undefined;

    let cancelled = false;

    async function fetchUserData() {
      try {
        const { res, data } = await apiFetch(
          `/api/guardian/user_data?user_id=${encodeURIComponent(monitoredUser.user_id)}`
        );
        if (res.status === 403) {
          if (!cancelled) {
            setMonitoredUser(null);
            alert('Access denied. Connection may have been severed by the user.');
          }
          return;
        }
        if (!res.ok || !data?.eeg_data || cancelled) return;

        const d = data.eeg_data;
        setEeg(d);
        if (d.connected === false) {
          setWaveData(new Array(500).fill(2048));
          setWaveStats({ min: null, max: null, std: null });
        } else if (d.samples?.length) {
          setWaveData(d.samples);
          setWaveStats({
            min: Math.min(...d.samples),
            max: Math.max(...d.samples),
            std: d.quality ? d.quality.std : 0,
          });
        }
      } catch {
        // ignore
      }
    }

    fetchUserData();
    const id = setInterval(fetchUserData, 1500);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [authed, monitoredUser]);

  async function handleLogout() {
    try {
      await apiFetch('/auth/logout', { method: 'POST' });
    } catch {
      // ignore
    }
    navigate('/guardian/login');
  }

  async function searchUser() {
    const q = searchQuery.trim();
    if (!q) {
      alert('Please enter a User ID');
      return;
    }
    try {
      const { res, data } = await apiFetch(
        `/api/guardian/search_user?user_id=${encodeURIComponent(q)}`
      );
      if (res.status === 404) {
        setSearchResult(null);
        alert('User not found. Double check the ID format (e.g. USR-XXXXXX)');
        return;
      }
      if (!res.ok || !data) throw new Error('Search failed');
      setSearchResult(data);
      if (data.is_connected) {
        setMonitoredUser({ user_id: data.user_id, username: data.username });
      }
    } catch {
      alert('An error occurred during search.');
    }
  }

  async function sendRequest(targetUserId) {
    try {
      const { res, data } = await apiFetch('/api/guardian/send_request', {
        method: 'POST',
        body: JSON.stringify({ user_id: targetUserId }),
      });
      if (res.ok) {
        alert('Connection request sent successfully!');
        searchUser();
      } else {
        alert(data?.detail || 'Failed to send request');
      }
    } catch {
      alert('Error sending connection request');
    }
  }

  const deviceConnected = eeg && eeg.connected !== false;

  return (
    <div className="guardian-theme">
      <div className="page">
        <div className="page-header">
          <div className="brand">
            <div className="brand-icon">
              <span>🛡️</span>
            </div>
            <div className="brand-title">
              <h1>Guardian Control Center</h1>
              <p className="brand-subtitle">
                Monitor your connected elderly family member&apos;s real-time EEG brainwave state
                and health indices.
              </p>
            </div>
          </div>
          <div className="status-summary">
            <div className="pill">
              <span style={{ color: monitoredUser ? 'var(--good)' : undefined }}>
                {monitoredUser ? '●' : '○'}
              </span>{' '}
              <strong>{monitoredUser ? 'Connected to User' : 'No Connection'}</strong>
            </div>
            <button className="logout-btn" onClick={handleLogout}>
              Logout
            </button>
          </div>
        </div>

        {connectedUsers.length > 0 && (
          <div className="card" style={{ marginBottom: '24px' }}>
            <div className="section-title">
              <div>
                <h2>Connected Family Members</h2>
                <p>Monitor your connected family member&apos;s real-time EEG brainwave state.</p>
              </div>
              <div
                className="status-badge"
                style={{ background: 'rgba(72, 216, 164, 0.15)', color: 'var(--good)' }}
              >
                Approved Links
              </div>
            </div>
            <div
              style={{
                display: 'flex',
                flexWrap: 'wrap',
                gap: '12px',
                alignItems: 'center',
                marginTop: '14px',
              }}
            >
              <label style={{ fontSize: '13px', color: 'var(--muted)' }}>Choose person:</label>
              <select
                className="search-input"
                style={{ maxWidth: '320px', fontFamily: "'Inter', sans-serif" }}
                value={monitoredUser?.user_id || ''}
                onChange={(e) => {
                  const u = connectedUsers.find((item) => item.user_id === e.target.value);
                  if (u) setMonitoredUser(u);
                }}
              >
                {connectedUsers.map((u) => (
                  <option key={u.user_id} value={u.user_id}>
                    {u.username} ({u.user_id})
                  </option>
                ))}
              </select>
              <button
                className="btn-action"
                style={{ padding: '12px 20px' }}
                onClick={() => setShowSearch((s) => !s)}
              >
                + Add New Connection
              </button>
            </div>
          </div>
        )}

        {showSearch && (
          <div className="card" style={{ marginBottom: '24px' }}>
            <div className="section-title">
              <div>
                <h2>Connect with Elderly User</h2>
                <p>
                  Enter the unique User ID generated on your family member&apos;s dashboard to
                  establish a secure link.
                </p>
              </div>
              <div
                className="status-badge"
                style={{ background: 'rgba(255, 184, 108, 0.15)', color: 'var(--accent)' }}
              >
                Status check
              </div>
            </div>
            <div className="search-row">
              <input
                type="text"
                className="search-input"
                placeholder="USR-XXXXXX"
                maxLength={20}
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && searchUser()}
              />
              <button className="btn-action" onClick={searchUser}>
                Search User
              </button>
            </div>

            {searchResult && (
              <div className="search-result">
                <div className="result-info">
                  <h4>User: {searchResult.username}</h4>
                  <p>ID: {searchResult.user_id}</p>
                </div>
                <div>
                  {searchResult.is_connected ? (
                    <span className="status-text connected">Connected</span>
                  ) : searchResult.request_status === 'pending' ? (
                    <span className="status-text pending">Pending Approval</span>
                  ) : searchResult.request_status === 'rejected' ? (
                    <>
                      <span className="status-text rejected" style={{ marginRight: '10px' }}>
                        Rejected
                      </span>
                      <button
                        className="btn-action"
                        style={{ padding: '8px 16px', fontSize: '12px' }}
                        onClick={() => sendRequest(searchResult.user_id)}
                      >
                        Send Again
                      </button>
                    </>
                  ) : (
                    <button
                      className="btn-action"
                      style={{ padding: '8px 16px', fontSize: '12px' }}
                      onClick={() => sendRequest(searchResult.user_id)}
                    >
                      Connect Request
                    </button>
                  )}
                </div>
              </div>
            )}
          </div>
        )}

        {monitoredUser && (
          <div>
            <div
              style={{
                marginBottom: '20px',
                padding: '12px 20px',
                background: 'rgba(72, 216, 164, 0.05)',
                border: '1px solid rgba(72, 216, 164, 0.15)',
                borderRadius: '12px',
                fontSize: '14px',
                fontWeight: 500,
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
              }}
            >
              <span>
                Currently Monitoring:{' '}
                <strong style={{ color: 'var(--good)' }}>{monitoredUser.username}</strong>
              </span>
              <span style={{ fontSize: '11px', color: 'var(--muted)', textTransform: 'uppercase' }}>
                Real-Time Updates Active
              </span>
            </div>

            <div className="kpi-grid">
              <div className="kpi-card">
                <div className="kpi-label">Signal flow</div>
                <div className="kpi-value">{deviceConnected ? 'Streaming' : 'Offline'}</div>
                <div className="kpi-note">User BCI headset throughput status.</div>
              </div>
              <div className="kpi-card">
                <div className="kpi-label">Model state</div>
                <div className="kpi-value">{deviceConnected ? 'Predicting' : 'Idle'}</div>
                <div className="kpi-note">AI classification readiness flag.</div>
              </div>
              <div className="kpi-card">
                <div className="kpi-label">Confidence</div>
                <div className="kpi-value">
                  {deviceConnected && eeg?.quality?.quality !== 'bad'
                    ? `${eeg?.confidence || 0}%`
                    : '0%'}
                </div>
                <div className="kpi-note">Certainty of predicted mental state.</div>
              </div>
              <div className="kpi-card">
                <div className="kpi-label">Quality</div>
                <div className="kpi-value">
                  {deviceConnected && eeg?.quality ? `${eeg.quality.score}%` : 'Unknown'}
                </div>
                <div className="kpi-note">Electrode signal wellness rating.</div>
              </div>
            </div>

            <div className="main-grid">
              <div className="left-stack">
                <WaveformCanvas
                  waveData={waveData}
                  variant="guardian"
                  minVal={waveStats.min}
                  maxVal={waveStats.max}
                  stdVal={waveStats.std}
                  subtitle="Real-time brainwave trace. Hover to inspect amplitude."
                  badge="Live EEG"
                  metaLabels={{
                    min: 'Min amplitude in block.',
                    max: 'Max amplitude in block.',
                    std: 'Trace variation deviation.',
                  }}
                />

                <SignalQualityCard
                  quality={eeg?.quality}
                  subtitle="Hardware connectivity diagnostics."
                  badge="Diagnostics"
                  badgeStyle={{ background: 'var(--accent-soft)', color: 'var(--accent)' }}
                />

                <RecentActivityCard
                  history={eeg?.history || []}
                  subtitle="Log of user's past classified emotional states."
                  badge="State History"
                  badgeStyle={{ background: 'rgba(189, 147, 249, 0.15)', color: 'var(--gamma)' }}
                  emptyText="Waiting for readings"
                />
              </div>

              <div className="right-stack">
                <BandPowersCard
                  features={eeg?.features}
                  connected={Boolean(deviceConnected)}
                  subtitle="Spectral distribution of the live EEG signal."
                  badge="Spectral"
                  badgeStyle={{ background: 'rgba(139, 233, 253, 0.15)', color: 'var(--delta)' }}
                />

                <EmotionCard
                  connected={eeg?.connected}
                  quality={eeg?.quality}
                  emotion={eeg?.emotion}
                  confidence={eeg?.confidence}
                  title="Inferred mental state"
                  subtitle="AI emotion classification mapped from real-time features."
                  badge="Mental State"
                  badgeStyle={{ background: 'rgba(255, 121, 198, 0.15)', color: 'var(--beta)' }}
                  offlineLabel="Offline"
                  offlineDetail="User is not currently streaming brainwaves."
                  badQualityDetail="User headset has bad signal quality. Checking electrode placement."
                />
              </div>
            </div>
          </div>
        )}

        <footer>
          <span>NeuroSense Guardian · Secure Remote Health Monitoring</span>
          <span>V2.0.0</span>
        </footer>
      </div>
    </div>
  );
}
