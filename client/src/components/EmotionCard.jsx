import { EMOTIONS } from '../api';

export default function EmotionCard({
  connected,
  serverOffline = false,
  quality,
  emotion,
  confidence,
  title = 'Emotion prediction',
  subtitle = 'Current inferred state based on live band power features and model confidence.',
  badge = 'AI prediction',
  badgeStyle,
  offlineDetail = 'ESP32 is not sending data. Reconnect device or check WiFi.',
  offlineLabel = 'No Device',
  badQualityDetail = 'Signal quality is bad. Check electrode connection and placement.',
}) {
  let emoji = '🧠';
  let name = 'Waiting';
  let detail = 'No prediction has been made yet.';
  let conf = 0;

  if (serverOffline) {
    emoji = '🧠';
    name = 'Server Offline';
    detail = 'Cannot reach the server. Check if server is running.';
    conf = 0;
  } else if (connected === false) {
    emoji = '🧠';
    name = offlineLabel;
    detail = offlineDetail;
    conf = 0;
  } else if (quality && quality.quality !== 'bad') {
    const current = EMOTIONS[emotion || 'unknown'] || EMOTIONS.unknown;
    emoji = current.emoji;
    name = current.label;
    detail = current.desc;
    conf = confidence || 0;
  } else if (quality) {
    emoji = '⚠️';
    name = 'Signal Poor';
    detail = badQualityDetail;
    conf = 0;
  }

  return (
    <div className="card emotion-card">
      <div className="section-title">
        <div>
          <h2>{title}</h2>
          <p>{subtitle}</p>
        </div>
        <div className="status-badge" style={badgeStyle}>
          {badge}
        </div>
      </div>
      <div className="emotion-display">
        <div className="emotion-avatar">
          <span style={{ fontSize: '56px' }}>{emoji}</span>
        </div>
        <h3 className="emotion-name">{name}</h3>
        <p className="emotion-detail">{detail}</p>
        <div className="confidence-ring">
          <div className="confidence-title">Confidence</div>
          <div className="confidence-value">{conf}%</div>
        </div>
      </div>
    </div>
  );
}
