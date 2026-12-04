const BANDS = [
  { key: 'delta', name: 'Delta', desc: '0.5-4 Hz · Deep rest and sleep', color: 'var(--delta)' },
  { key: 'theta', name: 'Theta', desc: '4-8 Hz · Light relaxation and meditation', color: 'var(--theta)' },
  { key: 'alpha', name: 'Alpha', desc: '8-12 Hz · Relaxed awareness and creativity', color: 'var(--alpha)' },
  { key: 'beta', name: 'Beta', desc: '12-30 Hz · Active thinking and focus', color: 'var(--beta)' },
  { key: 'gamma', name: 'Gamma', desc: '30-100 Hz · High-level cognitive processing', color: 'var(--gamma)' },
];

export default function BandPowersCard({
  features,
  connected,
  subtitle = 'Alpha, beta, theta, delta and gamma energy contributions from the live EEG feed.',
  badge = 'Frequency overview',
  badgeStyle,
}) {
  return (
    <div className="card">
      <div className="section-title">
        <div>
          <h2>Frequency band powers</h2>
          <p>{subtitle}</p>
        </div>
        <div className="status-badge" style={badgeStyle}>
          {badge}
        </div>
      </div>
      <div className="band-grid">
        {BANDS.map((band) => {
          const val = connected ? features?.[band.key] || 0 : 0;
          return (
            <div className="band-line" key={band.key}>
              <div className="band-tooltip">
                <div className="tooltip-label">{band.name}</div>
                <div className="tooltip-value">{band.desc}</div>
              </div>
              <span className="band-badge" style={{ background: band.color }} />
              <span className="band-title">{band.name}</span>
              <div className="band-bar">
                <div
                  className="band-fill"
                  style={{ background: band.color, width: `${Math.min(100, val)}%` }}
                />
              </div>
              <span>{val}%</span>
            </div>
          );
        })}
      </div>
    </div>
  );
}
