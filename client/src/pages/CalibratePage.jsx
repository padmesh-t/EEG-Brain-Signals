import { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { apiFetch } from '../api';
import '../styles/calibrate.css';

const TIERS = [
  {
    name: 'Core States',
    min_samples: 0,
    modes: [
      {
        label: 'Relaxed',
        instruction: 'Close your eyes. Breathe slowly.\nClear your mind. Think of nothing.',
        color: '#56d8ff',
        emoji: '😌',
      },
      {
        label: 'Focused',
        instruction:
          'Solve mentally:\n  15 x 23 = ?\n  8 x 17 = ?\n  34 x 12 = ?\n  27 x 16 = ?\n\nKeep your mind sharp.',
        color: '#7d8bff',
        emoji: '🎯',
      },
    ],
  },
  {
    name: 'Emotional States',
    min_samples: 50,
    modes: [
      {
        label: 'Positive',
        instruction:
          'Think of something that makes you genuinely happy.\nA memory, a person, an achievement.\nLet the good feeling spread.',
        color: '#f7b64c',
        emoji: '😊',
      },
      {
        label: 'Negative',
        instruction:
          'Think of something mildly frustrating.\nAnnoying traffic, a rude comment, a small injustice.\nFeel the irritation.',
        color: '#ff6b7f',
        emoji: '😟',
      },
    ],
  },
  {
    name: 'Advanced States',
    min_samples: 50,
    modes: [
      {
        label: 'Calm',
        instruction:
          'Sit quietly. Focus on the present moment.\nNo thoughts, no expectations.\nJust being here, now.',
        color: '#48d8a4',
        emoji: '😺',
      },
      {
        label: 'Stressed',
        instruction:
          "Think of a deadline approaching.\nSomething urgent you're behind on.\nFeel the pressure building.",
        color: '#ff6b7f',
        emoji: '😴',
      },
    ],
  },
];

function getUnlockedModeLabels(counts) {
  const unlocked = [];
  for (const tier of TIERS) {
    if (tier.min_samples > 0) {
      const allMet = unlocked.every((m) => (counts[m.label] || 0) >= tier.min_samples);
      if (!allMet) break;
    }
    unlocked.push(...tier.modes);
  }
  return new Set(unlocked.map((m) => m.label));
}

export default function CalibratePage() {
  const navigate = useNavigate();
  const [authed, setAuthed] = useState(false);
  const [counts, setCounts] = useState({});
  const [footerStatus, setFooterStatus] = useState('Loading...');

  const [recordingMode, setRecordingMode] = useState(null);
  const [seconds, setSeconds] = useState(0);
  const [recCount, setRecCount] = useState(0);
  const [recQuality, setRecQuality] = useState(null);

  const [training, setTraining] = useState(false);
  const [trainResult, setTrainResult] = useState(null);

  const fetchStatus = useCallback(async () => {
    try {
      const { res, data } = await apiFetch('/status');
      if (res.ok && data) {
        setCounts(data.sample_counts || {});
        setFooterStatus(data.model_loaded ? 'Model loaded' : 'No model trained yet');
      } else {
        setFooterStatus('Server unreachable');
      }
    } catch {
      setFooterStatus('Server unreachable');
    }
  }, []);

  useEffect(() => {
    document.title = 'NeuroSense - Calibration';
    apiFetch('/auth/status?role=user')
      .then(({ res, data }) => {
        if (!res.ok || !data?.authenticated) navigate('/login', { replace: true });
        else setAuthed(true);
      })
      .catch(() => navigate('/login', { replace: true }));
  }, [navigate]);

  useEffect(() => {
    if (!authed) return;
    fetchStatus();
    const id = setInterval(fetchStatus, 2000);
    return () => clearInterval(id);
  }, [authed, fetchStatus]);

  const stopRecording = useCallback(async () => {
    try {
      await apiFetch('/set_label/unknown', { method: 'POST' });
    } catch {
      // ignore
    }
    setRecordingMode(null);
    setSeconds(0);
    setRecCount(0);
    setRecQuality(null);
    fetchStatus();
  }, [fetchStatus]);

  useEffect(() => {
    if (!recordingMode) return undefined;

    const timerId = setInterval(() => setSeconds((s) => s + 1), 1000);
    const pollId = setInterval(async () => {
      try {
        const { res, data } = await apiFetch('/latest');
        if (res.ok && data) {
          setRecCount(data.calibration_samples?.[recordingMode.label] || 0);
          if (data.quality) setRecQuality(data.quality);
        }
      } catch {
        // ignore
      }
    }, 1000);

    const onKeyDown = (e) => {
      if (e.key === 'Escape') stopRecording();
    };
    window.addEventListener('keydown', onKeyDown);

    return () => {
      clearInterval(timerId);
      clearInterval(pollId);
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [recordingMode, stopRecording]);

  async function startRecording(mode) {
    try {
      await apiFetch(`/set_label/${encodeURIComponent(mode.label)}`, { method: 'POST' });
      setSeconds(0);
      setRecCount(0);
      setRecQuality(null);
      setRecordingMode(mode);
      fetchStatus();
    } catch {
      // ignore
    }
  }

  async function trainModel() {
    setTraining(true);
    try {
      const { data } = await apiFetch('/train', { method: 'POST' });
      setTraining(false);
      setTrainResult(data || { success: false, error: 'Training failed' });
    } catch {
      setTraining(false);
      setTrainResult({ success: false, error: 'Cannot reach server. Is it running?' });
    }
  }

  const unlockedSet = getUnlockedModeLabels(counts);
  const total = Object.values(counts).reduce((s, v) => s + v, 0);
  const modesRecorded = Array.from(unlockedSet).filter((lbl) => (counts[lbl] || 0) > 0).length;
  const canTrain = total >= 50;

  const formattedTimer = `${String(Math.floor(seconds / 60)).padStart(2, '0')}:${String(
    seconds % 60
  ).padStart(2, '0')}`;

  return (
    <div className="calibrate-theme">
      <div className="page">
        <div className="page-header">
          <div className="brand">
            <div className="brand-icon">
              <span style={{ fontSize: '24px' }}>🎯</span>
            </div>
            <div className="brand-title">
              <h1>EEG Calibration</h1>
              <p>Record labeled data to train the emotion model</p>
            </div>
          </div>
          <Link to="/dashboard" className="back-btn">
            &larr; Back to Dashboard
          </Link>
        </div>

        <div className="summary-bar">
          <div className="summary-card">
            <div className="label">Total Samples</div>
            <div className="value">{total}</div>
            <div className="sub">collected</div>
          </div>
          <div className="summary-card">
            <div className="label">Modes Recorded</div>
            <div className="value">
              {modesRecorded}/{unlockedSet.size}
            </div>
            <div className="sub">of available</div>
          </div>
          <div className="summary-card">
            <div className="label">Status</div>
            <div
              className="value"
              style={{
                fontSize: '18px',
                color: total >= 200 ? 'var(--good)' : total >= 50 ? 'var(--warn)' : 'var(--bad)',
              }}
            >
              {total >= 200 ? 'Ready' : total >= 50 ? 'Partial' : 'Need Data'}
            </div>
            <div className="sub">{total >= 200 ? 'Can train model' : 'Collect more samples'}</div>
          </div>
          <div
            className={`summary-card clickable ${canTrain ? '' : 'locked'}`}
            onClick={canTrain ? trainModel : undefined}
          >
            <div className="label">Model</div>
            <div className="value" style={{ fontSize: '16px', color: 'var(--good)' }}>
              📊 Train
            </div>
            <div className="sub">{canTrain ? 'Train with your data' : 'Need 50+ samples'}</div>
          </div>
        </div>

        {TIERS.map((tier) => {
          const allUnlocked =
            tier.min_samples === 0 || tier.modes.every((m) => unlockedSet.has(m.label));
          const anyLocked = tier.modes.some((m) => !unlockedSet.has(m.label));

          return (
            <div className="tier" key={tier.name}>
              <div className="tier-header">
                <span className="tier-title">
                  {allUnlocked ? '🔓' : '🔒'} {tier.name}
                </span>
                <span className={`tier-badge ${allUnlocked ? 'unlocked' : 'locked'}`}>
                  {allUnlocked ? 'Unlocked' : 'Locked'}
                </span>
                {anyLocked && tier.min_samples > 0 && (
                  <span className="tier-unlock-info">
                    Collect {tier.min_samples}+ samples on each core mode to unlock
                  </span>
                )}
              </div>

              <div className="mode-grid">
                {tier.modes.map((mode) => {
                  const isUnlocked = unlockedSet.has(mode.label);
                  const count = counts[mode.label] || 0;
                  const pct = Math.min(100, (count / 200) * 100);
                  const isRec = recordingMode?.label === mode.label;

                  return (
                    <div
                      key={mode.label}
                      className={`mode-card ${isUnlocked ? '' : 'locked'} ${
                        isRec ? 'recording' : ''
                      }`}
                    >
                      <div className="mode-header">
                        <span className="mode-label" style={{ color: mode.color }}>
                          {mode.emoji} {mode.label}
                        </span>
                        <span className="mode-count">
                          <strong>{count}</strong> samples
                        </span>
                      </div>
                      <div className="mode-instruction" style={{ borderLeftColor: mode.color }}>
                        {mode.instruction}
                      </div>
                      <div className="progress-bar">
                        <div
                          className="progress-fill"
                          style={{ width: `${pct}%`, background: mode.color }}
                        />
                      </div>
                      <div className="mode-actions">
                        {isRec ? (
                          <button className="btn btn-stop" onClick={stopRecording}>
                            ■ Stop Recording
                          </button>
                        ) : isUnlocked ? (
                          <button
                            className="btn btn-start"
                            disabled={Boolean(recordingMode)}
                            onClick={() => startRecording(mode)}
                          >
                            ● Record
                          </button>
                        ) : (
                          <button className="btn btn-start" disabled>
                            🔒 Locked
                          </button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          );
        })}

        <footer>
          <span>NeuroSense Calibration</span>
          <span>{footerStatus}</span>
        </footer>
      </div>

      {recordingMode && (
        <div className="overlay-backdrop">
          <div className="recording-panel">
            <div className="recording-dot" />
            <div className="recording-label">{recordingMode.label}</div>
            <div className="recording-timer">{formattedTimer}</div>
            <div className="recording-instruction">{recordingMode.instruction}</div>
            <div className="recording-sample-count">
              Samples collected: <strong>{recCount}</strong>
            </div>
            {recQuality && (
              <div className={`recording-quality ${recQuality.quality}`}>
                <span>
                  {recQuality.quality === 'good'
                    ? `Good signal (Score: ${recQuality.score})`
                    : recQuality.quality === 'warn'
                      ? `Warning (Score: ${recQuality.score})`
                      : `Poor signal (Score: ${recQuality.score})`}
                </span>
                {recQuality.issues?.length > 0 && (
                  <div style={{ fontSize: '11px', fontWeight: 400 }}>
                    {recQuality.issues.join(' | ')}
                  </div>
                )}
              </div>
            )}
            <button className="btn-recording-stop" onClick={stopRecording}>
              Stop Recording
            </button>
          </div>
        </div>
      )}

      {training && (
        <div className="overlay-backdrop">
          <div className="training-panel">
            <div className="spinner-large" />
            <div
              style={{ fontSize: '24px', fontWeight: 700, color: 'var(--accent)', marginBottom: '8px' }}
            >
              Training Model...
            </div>
            <div style={{ fontSize: '14px', color: 'var(--muted)', lineHeight: 1.7 }}>
              This may take 10-30 seconds.
              <br />
              Training Random Forest, Gradient Boosting, and XGBoost.
            </div>
          </div>
        </div>
      )}

      {trainResult && (
        <div className="overlay-backdrop">
          <div className="result-panel">
            <div
              style={{
                fontSize: '48px',
                marginBottom: '16px',
                color: trainResult.success ? 'var(--good)' : 'var(--bad)',
              }}
            >
              {trainResult.success ? '✓' : '✗'}
            </div>
            <div
              style={{
                fontSize: '24px',
                fontWeight: 700,
                marginBottom: '24px',
                color: trainResult.success ? 'var(--good)' : 'var(--bad)',
              }}
            >
              {trainResult.success ? 'Training Complete' : 'Training Failed'}
            </div>

            {trainResult.success ? (
              <>
                <div className="result-grid">
                  <div className="result-item">
                    <span className="result-label">Best Model</span>
                    <span className="result-value">{trainResult.best_model}</span>
                  </div>
                  <div className="result-item">
                    <span className="result-label">Accuracy</span>
                    <span className="result-value">
                      {(trainResult.accuracy * 100).toFixed(1)}%
                    </span>
                  </div>
                  <div className="result-item">
                    <span className="result-label">Train Samples</span>
                    <span className="result-value">{trainResult.train_samples}</span>
                  </div>
                  <div className="result-item">
                    <span className="result-label">Test Samples</span>
                    <span className="result-value">{trainResult.test_samples}</span>
                  </div>
                  <div className="result-item" style={{ gridColumn: 'span 2' }}>
                    <span className="result-label">Classes</span>
                    <span className="result-value">{trainResult.classes?.join(', ')}</span>
                  </div>
                </div>

                <div className="result-comparison">
                  <table>
                    <thead>
                      <tr>
                        <th>Model</th>
                        <th>Accuracy</th>
                        <th>CV Std</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(trainResult.models_compared || []).map((m) => {
                        const isBest = m.name === trainResult.best_model;
                        return (
                          <tr key={m.name} className={isBest ? 'best' : ''}>
                            <td>
                              {isBest ? '★ ' : ''}
                              {m.name}
                            </td>
                            <td>{(m.accuracy * 100).toFixed(1)}%</td>
                            <td>±{(m.cv_std * 100).toFixed(1)}%</td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>

                <div style={{ fontSize: '12px', color: 'var(--muted)', marginBottom: '20px' }}>
                  Saved to: {trainResult.saved_to}
                </div>
              </>
            ) : (
              <div className="result-error">{trainResult.error || 'Training failed'}</div>
            )}

            <button
              className="btn-result"
              onClick={() => {
                setTrainResult(null);
                fetchStatus();
              }}
            >
              OK
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
