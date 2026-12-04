import fs from 'fs';
import { CSV_FILE, DATA_DIR } from './config.js';

const CSV_HEADER =
  'timestamp,alpha_power,beta_power,theta_power,delta_power,gamma_power,raw_variance,signal_quality,emotion_label\n';

export function ensureDataDir() {
  if (!fs.existsSync(DATA_DIR)) {
    fs.mkdirSync(DATA_DIR, { recursive: true });
  }
}

export function appendEegRow(features, qualityScore, label) {
  ensureDataDir();
  const needsHeader = !fs.existsSync(CSV_FILE) || fs.statSync(CSV_FILE).size === 0;
  const row = [
    new Date().toISOString(),
    features.alpha,
    features.beta,
    features.theta,
    features.delta,
    features.gamma,
    features.variance,
    qualityScore,
    label,
  ].join(',') + '\n';

  if (needsHeader) {
    fs.appendFileSync(CSV_FILE, CSV_HEADER + row, 'utf8');
  } else {
    fs.appendFileSync(CSV_FILE, row, 'utf8');
  }
}

export function readSampleCounts() {
  const counts = {};
  if (!fs.existsSync(CSV_FILE)) return counts;

  const content = fs.readFileSync(CSV_FILE, 'utf8');
  const lines = content.split(/\r?\n/);
  if (lines.length < 2) return counts;

  const headers = lines[0].split(',').map((h) => h.trim());
  const labelIdx = headers.indexOf('emotion_label');
  if (labelIdx === -1) return counts;

  for (let i = 1; i < lines.length; i++) {
    const line = lines[i].trim();
    if (!line) continue;
    const cols = line.split(',');
    const lbl = (cols[labelIdx] || 'unknown').trim() || 'unknown';
    counts[lbl] = (counts[lbl] || 0) + 1;
  }
  return counts;
}
