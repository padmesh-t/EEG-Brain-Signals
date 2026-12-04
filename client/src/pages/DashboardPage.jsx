import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { apiFetch } from '../api';
import WaveformCanvas from '../components/WaveformCanvas';
import BandPowersCard from '../components/BandPowersCard';
import EmotionCard from '../components/EmotionCard';
import SignalQualityCard from '../components/SignalQualityCard';
import RecentActivityCard from '../components/RecentActivityCard';
import VoiceAssistant from '../components/VoiceAssistant';
import '../styles/dashboard.css';

export default function DashboardPage() {
  const navigate = useNavigate();

  const [authed, setAuthed] = useState(false);
  const [userId, setUserId] = useState('Loading...');
  const [eeg, setEeg] = useState(null);
  const [serverOffline, setServerOffline] = useState(false);
  const [waveData, setWaveData] = useState(() => new Array(500).fill(2048));
  const [waveStats, setWaveStats] = useState({ min: 0, max: 0, std: 0 });
  const [lastUpdate, setLastUpdate] = useState('--:--:--');

  const [currentLabel, setCurrentLabel] = useState('Unknown');
  const [sampleCounts, setSampleCounts] = useState({});
  const [requests, setRequests] = useState([]);
  const [guardians, setGuardians] = useState([]);

  useEffect(() => {
    document.title = 'NeuroSense Live EEG Dashboard';
    apiFetch('/auth/status?role=user')
      .then(({ res, data }) => {
        if (!res.ok || !data?.authenticated) {
          navigate('/login', { replace: true });
        } else {
          setAuthed(true);
        }
      })
      .catch(() => navigate('/login', { replace: true }));
  }, [navigate]);

  useEffect(() => {
    if (!authed) return;

    let cancelled = false;

    async function fetchLatest() {
      try {
        const res = await fetch('/latest', {
          signal: AbortSignal.timeout(2000),
          credentials: 'same-origin',
        });
        if (!res.ok) throw new Error('HTTP ' + res.status);
        const data = await res.json();
        if (cancelled) return;

        setServerOffline(false);
        setEeg(data);
        setLastUpdate(new Date().toLocaleTimeString('en-IN', { hour12: false }));

        if (data.connected === false) {
          setWaveData([]);
          setWaveStats({ min: null, max: null, std: null });
        } else if (data.samples?.length) {
          setWaveData((prev) => [...prev, ...data.samples].slice(-800));
          const min = Math.min(...data.samples);
          const max = Math.max(...data.samples);
          const avg = data.samples.reduce((s, x) => s + x, 0) / data.samples.length;
          const std = Math.sqrt(
            data.samples.reduce((s, x) => s + (x - avg) ** 2, 0) / data.samples.length
          );
          setWaveStats({ min, max, std: std.toFixed(1) });
        }
      } catch {
        if (cancelled) return;
        setServerOffline(true);
        setWaveData([]);
        setWaveStats({ min: null, max: null, std: null });
        setLastUpdate(new Date().toLocaleTimeString('en-IN', { hour12: false }));
      }
    }

    async function fetchStatus() {
      try {
        const { res, data } = await apiFetch('/status');
        if (res.ok && data && !cancelled) {
          setCurrentLabel(data.current_label || 'Unknown');
          setSampleCounts(data.sample_counts || {});
        }
      } catch {
        // ignore
      }
    }

    async function fetchProfile() {
      try {
        const { res, data } = await apiFetch('/auth/me?role=user');
        if (res.ok && data && !cancelled) {
          setUserId(data.user_id || 'N/A');
        }
      } catch {
        // ignore
      }
    }

    async function fetchRequests() {
      try {
        const { res, data } = await apiFetch('/api/user/requests');
        if (res.ok && Array.isArray(data) && !cancelled) {
          setRequests(data);
        }
      } catch {
        // ignore
      }
    }

    async function fetchGuardians() {
      try {
        const { res, data } = await apiFetch('/api/user/connected_guardians');
        if (res.ok && Array.isArray(data) && !cancelled) {
          setGuardians(data);
        }
      } catch {
        // ignore
      }
    }

    fetchLatest();
    fetchStatus();
    fetchProfile();
    fetchRequests();
    fetchGuardians();

    const latestTimer = setInterval(fetchLatest, 1000);
    const statusTimer = setInterval(fetchStatus, 2000);
    const reqTimer = setInterval(() => {
      fetchRequests();
      fetchGuardians();
    }, 5000);

    return () => {
      cancelled = true;
      clearInterval(latestTimer);
      clearInterval(statusTimer);
      clearInterval(reqTimer);
    };
  }, [authed]);

  async function handleLogout() {
    try {
      await apiFetch('/auth/logout', { method: 'POST' });
    } catch {
      // ignore
    }
    navigate('/login');
  }

  async function handleSetLabel(label) {
    try {
      const { res } = await apiFetch(`/set_label/${encodeURIComponent(label)}`, {
        method: 'POST',
      });
      if (res.ok) {
        setCurrentLabel(label);
      }
    } catch {
      // ignore
    }
  }

  function copyUserId() {
    if (!userId || userId === 'Loading...' || userId === 'N/A') return;
    navigator.clipboard
      .writeText(userId)
      .then(() => alert('User ID copied to clipboard!'))
      .catch(() => {});
  }

  async function respondRequest(requestId, action) {
    const endpoint = action === 'accept' ? 'accept_request' : 'reject_request';
    try {
      const { res, data } = await apiFetch(`/api/user/${endpoint}`, {
        method: 'POST',
        body: JSON.stringify({ request_id: requestId }),
      });
      if (res.ok) {
        const [reqRes, gRes] = await Promise.all([
          apiFetch('/api/user/requests'),
          apiFetch('/api/user/connected_guardians'),
        ]);
        if (reqRes.res.ok && Array.isArray(reqRes.data)) setRequests(reqRes.data);
        if (gRes.res.ok && Array.isArray(gRes.data)) setGuardians(gRes.data);
      } else {
        alert(data?.detail || `Failed to ${action} request`);
      }
    } catch {
      // ignore
    }
  }

  const deviceConnected = !serverOffline && eeg?.connected !== false;
  const statusIcon = deviceConnected ? '●' : '○';
  const statusLabel = serverOffline
    ? 'Server Offline'
    : eeg?.connected === false
      ? 'No Device'
      : eeg
        ? 'Connected'
        : 'Offline';

  const kpiSignal = serverOffline
    ? 'Offline'
    : eeg?.connected === false
      ? 'No Device'
      : eeg
        ? 'Live'
        : 'Disconnected';

  const kpiModel = deviceConnected && eeg ? 'Active' : 'Idle';
  const kpiConfidence =
    deviceConnected && eeg?.quality?.quality !== 'bad' ? `${eeg?.confidence || 0}%` : '0%';
  const kpiQuality =
    deviceConnected && eeg?.quality?.quality ? eeg.quality.quality.toUpperCase() : 'Unknown';

  const footerStatus = serverOffline
    ? 'Unable to reach server'
    : eeg?.connected === false
      ? 'ESP32 not connected — waiting for data'
      : eeg
        ? 'Receiving live EEG updates'
        : 'Ready to connect';

  return (
    <div className="user-theme">
      <div className="page">
        <div className="page-header">
          <div className="brand">
            <div className="brand-icon">
              <span style={{ fontSize: '32px' }}>🧠</span>
            </div>
            <div className="brand-title">
              <h1>NeuroSense EEG Control Center</h1>
              <p className="brand-subtitle">
                A clean, modern view for EEG waveform monitoring, band power analysis, and emotion
                inference.
              </p>
            </div>
          </div>
          <div className="status-summary">
            <div className="pill">
              <span>{statusIcon}</span> <strong>{statusLabel}</strong>
            </div>
            <div className="pill">
              Updated <span>{lastUpdate}</span>
            </div>
            <button className="logout-btn" onClick={handleLogout}>
              Logout
            </button>
          </div>
        </div>

        <div className="kpi-grid">
          <div className="kpi-card">
            <div className="kpi-label">Signal flow</div>
            <div className="kpi-value">{kpiSignal}</div>
            <div className="kpi-note">Live waveform activity and sample throughput.</div>
          </div>
          <div className="kpi-card">
            <div className="kpi-label">Model state</div>
            <div className="kpi-value">{kpiModel}</div>
            <div className="kpi-note">Prediction engine readiness and classification state.</div>
          </div>
          <div className="kpi-card">
            <div className="kpi-label">Confidence</div>
            <div className="kpi-value">{kpiConfidence}</div>
            <div className="kpi-note">Model certainty for the last predicted emotion.</div>
          </div>
          <div className="kpi-card">
            <div className="kpi-label">Quality</div>
            <div className="kpi-value">{kpiQuality}</div>
            <div className="kpi-note">Signal health score and noise classification.</div>
          </div>
        </div>

        <div className="main-grid">
          <div className="left-stack">
            <WaveformCanvas
              waveData={waveData}
              variant="user"
              minVal={waveStats.min}
              maxVal={waveStats.max}
              stdVal={waveStats.std}
            />

            <SignalQualityCard quality={eeg?.quality} />

            <RecentActivityCard history={eeg?.history || []} />
          </div>

          <div className="right-stack">
            <BandPowersCard features={eeg?.features} connected={deviceConnected} />

            <EmotionCard
              connected={eeg?.connected}
              serverOffline={serverOffline}
              quality={eeg?.quality}
              emotion={eeg?.emotion}
              confidence={eeg?.confidence}
            />

            {/* Guardian Connection Card */}
            <div className="card">
              <div className="section-title">
                <div>
                  <h2>Guardian Connection</h2>
                  <p>Connect with your guardian using your unique User ID.</p>
                </div>
                <div
                  className="status-badge"
                  style={{ background: 'rgba(86,216,255,0.15)', color: 'var(--accent)' }}
                >
                  Guardian Link
                </div>
              </div>
              <div style={{ display: 'grid', gap: '14px' }}>
                <div>
                  <label
                    style={{
                      display: 'block',
                      fontSize: '11px',
                      color: 'var(--muted)',
                      textTransform: 'uppercase',
                      marginBottom: '6px',
                      letterSpacing: '0.8px',
                    }}
                  >
                    Your Unique User ID
                  </label>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                    <div
                      style={{
                        fontFamily: "'JetBrains Mono', monospace",
                        fontSize: '18px',
                        fontWeight: 600,
                        color: 'var(--accent)',
                        background: 'rgba(255,255,255,0.04)',
                        padding: '8px 12px',
                        borderRadius: '8px',
                        border: '1px solid var(--border)',
                        letterSpacing: '1px',
                      }}
                    >
                      {userId}
                    </div>
                    <button
                      onClick={copyUserId}
                      style={{
                        padding: '8px 12px',
                        background: 'rgba(255,255,255,0.06)',
                        border: '1px solid var(--border)',
                        borderRadius: '8px',
                        color: 'var(--text)',
                        cursor: 'pointer',
                        fontSize: '13px',
                      }}
                    >
                      Copy
                    </button>
                  </div>
                </div>

                <div
                  style={{
                    borderTop: '1px solid rgba(255,255,255,0.08)',
                    paddingTop: '14px',
                  }}
                >
                  <div
                    style={{
                      fontSize: '11px',
                      color: 'var(--muted)',
                      textTransform: 'uppercase',
                      marginBottom: '8px',
                      letterSpacing: '0.8px',
                    }}
                  >
                    Connection Requests
                  </div>
                  <div style={{ display: 'grid', gap: '10px' }}>
                    {requests.length > 0 ? (
                      requests.map((req) => (
                        <div
                          key={req.request_id}
                          style={{
                            background: 'rgba(255, 255, 255, 0.03)',
                            border: '1px solid rgba(255, 255, 255, 0.08)',
                            padding: '10px',
                            borderRadius: '10px',
                            display: 'flex',
                            flexDirection: 'column',
                            gap: '6px',
                          }}
                        >
                          <div style={{ fontSize: '13px', fontWeight: 600 }}>
                            {req.guardian_name}
                          </div>
                          <div style={{ fontSize: '11px', color: 'var(--muted)' }}>
                            Email: {req.email} | Phone: {req.phone}
                          </div>
                          <div style={{ display: 'flex', gap: '8px', marginTop: '4px' }}>
                            <button
                              onClick={() => respondRequest(req.request_id, 'accept')}
                              style={{
                                flex: 1,
                                padding: '6px',
                                background: 'rgba(72,216,164,0.2)',
                                border: '1px solid rgba(72,216,164,0.4)',
                                borderRadius: '6px',
                                color: '#48d8a4',
                                cursor: 'pointer',
                                fontSize: '12px',
                                fontWeight: 600,
                              }}
                            >
                              Accept
                            </button>
                            <button
                              onClick={() => respondRequest(req.request_id, 'reject')}
                              style={{
                                flex: 1,
                                padding: '6px',
                                background: 'rgba(255,107,127,0.2)',
                                border: '1px solid rgba(255,107,127,0.4)',
                                borderRadius: '6px',
                                color: '#ff6b7f',
                                cursor: 'pointer',
                                fontSize: '12px',
                                fontWeight: 600,
                              }}
                            >
                              Reject
                            </button>
                          </div>
                        </div>
                      ))
                    ) : (
                      <div style={{ fontSize: '13px', color: 'var(--muted)', fontStyle: 'italic' }}>
                        No pending requests
                      </div>
                    )}
                  </div>
                </div>

                <div
                  style={{
                    borderTop: '1px solid rgba(255,255,255,0.08)',
                    paddingTop: '14px',
                  }}
                >
                  <div
                    style={{
                      fontSize: '11px',
                      color: 'var(--muted)',
                      textTransform: 'uppercase',
                      marginBottom: '8px',
                      letterSpacing: '0.8px',
                    }}
                  >
                    Connected Guardians
                  </div>
                  <div style={{ display: 'grid', gap: '10px' }}>
                    {guardians.length > 0 ? (
                      guardians.map((g) => (
                        <div
                          key={g.mapping_id}
                          style={{
                            background: 'rgba(72, 216, 164, 0.04)',
                            border: '1px solid rgba(72, 216, 164, 0.15)',
                            padding: '8px 12px',
                            borderRadius: '10px',
                            fontSize: '13px',
                          }}
                        >
                          <span style={{ fontWeight: 600, color: '#48d8a4' }}>●</span>{' '}
                          {g.guardian_name}
                          <div style={{ fontSize: '10px', color: 'var(--muted)', marginTop: '2px' }}>
                            {g.email} | {g.phone}
                          </div>
                        </div>
                      ))
                    ) : (
                      <div style={{ fontSize: '13px', color: 'var(--muted)', fontStyle: 'italic' }}>
                        No connected guardians
                      </div>
                    )}
                  </div>
                </div>
              </div>
            </div>

            {/* Calibration Card */}
            <div className="card">
              <div className="section-title">
                <div>
                  <h2>Calibration</h2>
                  <p>Collect and label EEG samples for model training.</p>
                </div>
                <div className="status-badge">Training data</div>
              </div>
              <div style={{ display: 'grid', gap: '14px' }}>
                <div>
                  <label
                    style={{
                      display: 'block',
                      fontSize: '12px',
                      color: 'var(--muted)',
                      textTransform: 'uppercase',
                      marginBottom: '8px',
                      letterSpacing: '0.8px',
                    }}
                  >
                    Current Label
                  </label>
                  <div style={{ fontSize: '18px', fontWeight: 600, color: 'var(--accent)' }}>
                    {currentLabel}
                  </div>
                </div>
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px' }}>
                  <button
                    onClick={() => handleSetLabel('Relaxed')}
                    style={{
                      padding: '10px',
                      background: 'rgba(72,216,164,0.15)',
                      border: '1px solid rgba(72,216,164,0.4)',
                      borderRadius: '12px',
                      color: '#48d8a4',
                      cursor: 'pointer',
                      fontWeight: 500,
                      fontSize: '13px',
                    }}
                  >
                    Relaxed
                  </button>
                  <button
                    onClick={() => handleSetLabel('Focused')}
                    style={{
                      padding: '10px',
                      background: 'rgba(86,216,255,0.15)',
                      border: '1px solid rgba(86,216,255,0.4)',
                      borderRadius: '12px',
                      color: '#56d8ff',
                      cursor: 'pointer',
                      fontWeight: 500,
                      fontSize: '13px',
                    }}
                  >
                    Focused
                  </button>
                </div>
                <button
                  onClick={() => navigate('/calibrate')}
                  style={{
                    padding: '12px 16px',
                    background: 'rgba(86,216,255,0.15)',
                    border: '1px solid rgba(86,216,255,0.4)',
                    borderRadius: '12px',
                    color: '#56d8ff',
                    cursor: 'pointer',
                    fontWeight: 600,
                    fontSize: '13px',
                    width: '100%',
                  }}
                >
                  Calibrate
                </button>
                <div
                  style={{
                    padding: '10px',
                    background: 'rgba(255,255,255,0.05)',
                    borderRadius: '12px',
                    border: '1px solid rgba(255,255,255,0.08)',
                  }}
                >
                  <div
                    style={{
                      fontSize: '11px',
                      color: 'var(--muted)',
                      textTransform: 'uppercase',
                      marginBottom: '6px',
                      letterSpacing: '0.8px',
                    }}
                  >
                    Sample Counts
                  </div>
                  <div style={{ display: 'grid', gap: '6px', fontSize: '13px' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                      <span>Relaxed:</span>
                      <span style={{ color: '#48d8a4' }}>{sampleCounts.Relaxed || 0}</span>
                    </div>
                    <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                      <span>Focused:</span>
                      <span style={{ color: '#56d8ff' }}>{sampleCounts.Focused || 0}</span>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>

        <footer>
          <span>NeuroSense · EEG emotion monitoring dashboard</span>
          <span>{footerStatus}</span>
        </footer>
      </div>

      <VoiceAssistant />
    </div>
  );
}
