export default function SignalQualityCard({
  quality,
  subtitle = 'Noise, clipping and artifact indicators to keep the EEG feed reliable.',
  badge = 'Quality check',
  badgeStyle,
}) {
  return (
    <div className="card">
      <div className="section-title">
        <div>
          <h2>Signal quality</h2>
          <p>{subtitle}</p>
        </div>
        <div className="status-badge" style={badgeStyle}>
          {badge}
        </div>
      </div>
      <div className="quality-list">
        <div className="quality-item">
          <span className="quality-label">Noise 50Hz</span>
          <span className="quality-value">
            {quality ? `${quality.noise_50hz ?? 0}%` : '--%'}
          </span>
        </div>
        <div className="quality-item">
          <span className="quality-label">Variance</span>
          <span className="quality-value">{quality ? `${quality.std ?? 0}` : '--'}</span>
        </div>
        <div className="quality-item">
          <span className="quality-label">Clipping</span>
          <span className="quality-value">{quality ? `${quality.clipping ?? 0}` : '--'}</span>
        </div>
      </div>
    </div>
  );
}
