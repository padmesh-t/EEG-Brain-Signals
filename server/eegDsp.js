import {
  SAMPLING_RATE,
  FLAT_SIGNAL_STD_THRESHOLD,
  CLIPPING_RATIO_THRESHOLD,
  CLIPPING_LOW,
  CLIPPING_HIGH,
  NOISE_50HZ_THRESHOLD,
  HIGH_VARIANCE_THRESHOLD,
  MIN_QUALITY_SCORE,
} from './config.js';

// Exact 4th-order Butterworth bandpass [0.5 Hz, 45 Hz] @ 256 Hz SOS & sosfilt_zi constants
// Generated from scipy.signal.butter(4, [0.5/128, 45/128], btype='bandpass', output='sos')
const BANDPASS_SOS = [
  [0.029837972273901163, 0.059675944547802326, 0.029837972273901163, 1.0, -0.5100773432060729, 0.10115747217430372],
  [1.0, 2.0, 1.0, 1.0, -0.6766536273368736, 0.4974730049174285],
  [1.0, -2.0, 1.0, 1.0, -1.9771101546860328, 0.9772642462627724],
  [1.0, -2.0, 1.0, 1.0, -1.9906332195126653, 0.9907839716776363],
];

const BANDPASS_ZI = [
  [0.17208370170275783, 0.009412086157218454],
  [0.7820788479010911, -0.28759202248218324],
  [-0.9840005218777501, 0.9840005218777501],
  [0.0, 0.0],
];

const BANDS = {
  delta: [0.5, 4],
  theta: [4, 8],
  alpha: [8, 13],
  beta: [13, 30],
  gamma: [30, 45],
};

function roundTo(val, decimals) {
  const factor = 10 ** decimals;
  return Math.round(val * factor) / factor;
}

function mean(arr) {
  if (!arr.length) return 0;
  let sum = 0;
  for (let i = 0; i < arr.length; i++) sum += arr[i];
  return sum / arr.length;
}

function variance(arr) {
  if (!arr.length) return 0;
  const m = mean(arr);
  let sumSq = 0;
  for (let i = 0; i < arr.length; i++) {
    const d = arr[i] - m;
    sumSq += d * d;
  }
  return sumSq / arr.length;
}

function sosFilt(sos, input, x0) {
  let x = Float64Array.from(input);
  for (let s = 0; s < sos.length; s++) {
    const [b0, b1, b2, , a1, a2] = sos[s];
    const [zi0Base, zi1Base] = BANDPASS_ZI[s];
    let z0 = zi0Base * x0;
    let z1 = zi1Base * x0;
    const y = new Float64Array(x.length);
    for (let i = 0; i < x.length; i++) {
      const xi = x[i];
      const yi = b0 * xi + z0;
      z0 = b1 * xi - a1 * yi + z1;
      z1 = b2 * xi - a2 * yi;
      y[i] = yi;
    }
    x = y;
  }
  return x;
}

function sosFiltFilt(sos, data) {
  const n = data.length;
  const padlen = Math.min(24, n - 1);
  if (padlen <= 0) return Float64Array.from(data);

  const padded = new Float64Array(n + 2 * padlen);
  for (let i = 0; i < padlen; i++) {
    padded[i] = 2 * data[0] - data[padlen - i];
  }
  for (let i = 0; i < n; i++) {
    padded[padlen + i] = data[i];
  }
  for (let i = 0; i < padlen; i++) {
    padded[padlen + n + i] = 2 * data[n - 1] - data[n - 2 - i];
  }

  const forward = sosFilt(sos, padded, padded[0]);
  forward.reverse();
  const backward = sosFilt(sos, forward, forward[0]);
  backward.reverse();

  return backward.slice(padlen, padlen + n);
}

// Compute real-input FFT magnitudes squared (or magnitudes) for arbitrary N
// Uses Radix-2 Cooley-Tukey when N is a power of 2, otherwise direct DFT
function rfftPower(x) {
  const N = x.length;
  const half = Math.floor(N / 2) + 1;
  const power = new Float64Array(half);

  if ((N & (N - 1)) === 0 && N > 0) {
    // Radix-2 FFT
    const re = new Float64Array(N);
    const im = new Float64Array(N);
    for (let i = 0; i < N; i++) re[i] = x[i];

    // Bit-reversal permutation
    for (let i = 1, j = 0; i < N; i++) {
      let bit = N >> 1;
      for (; j & bit; bit >>= 1) j ^= bit;
      j ^= bit;
      if (i < j) {
        const tr = re[i];
        re[i] = re[j];
        re[j] = tr;
      }
    }

    for (let len = 2; len <= N; len <<= 1) {
      const ang = (-2 * Math.PI) / len;
      const wlenRe = Math.cos(ang);
      const wlenIm = Math.sin(ang);
      for (let i = 0; i < N; i += len) {
        let wRe = 1;
        let wIm = 0;
        const halfLen = len >> 1;
        for (let j = 0; j < halfLen; j++) {
          const uRe = re[i + j];
          const uIm = im[i + j];
          const vRe = re[i + j + halfLen] * wRe - im[i + j + halfLen] * wIm;
          const vIm = re[i + j + halfLen] * wIm + im[i + j + halfLen] * wRe;
          re[i + j] = uRe + vRe;
          im[i + j] = uIm + vIm;
          re[i + j + halfLen] = uRe - vRe;
          im[i + j + halfLen] = uIm - vIm;
          const nextWRe = wRe * wlenRe - wIm * wlenIm;
          wIm = wRe * wlenIm + wIm * wlenRe;
          wRe = nextWRe;
        }
      }
    }

    for (let k = 0; k < half; k++) {
      power[k] = re[k] * re[k] + im[k] * im[k];
    }
    return power;
  }

  for (let k = 0; k < half; k++) {
    let re = 0;
    let im = 0;
    const baseAng = (-2 * Math.PI * k) / N;
    for (let n = 0; n < N; n++) {
      const ang = baseAng * n;
      re += x[n] * Math.cos(ang);
      im += x[n] * Math.sin(ang);
    }
    power[k] = re * re + im * im;
  }
  return power;
}

function welchPsd(signalArr, fs = SAMPLING_RATE, nperseg = 256) {
  const N = signalArr.length;
  const segLen = Math.min(nperseg, N);
  if (segLen < 2) {
    return { freqs: [0], psd: [0] };
  }

  const noverlap = Math.floor(segLen / 2);
  const step = Math.max(1, segLen - noverlap);

  // Periodic Hann window matching scipy.signal.get_window('hann', segLen)
  const win = new Float64Array(segLen);
  let winSqSum = 0;
  for (let i = 0; i < segLen; i++) {
    const w = 0.5 * (1 - Math.cos((2 * Math.PI * i) / segLen));
    win[i] = w;
    winSqSum += w * w;
  }

  const scale = 1.0 / (fs * winSqSum);
  const numBins = Math.floor(segLen / 2) + 1;
  const psd = new Float64Array(numBins);
  let segCount = 0;

  for (let start = 0; start + segLen <= N; start += step) {
    let segMean = 0;
    for (let i = 0; i < segLen; i++) segMean += signalArr[start + i];
    segMean /= segLen;

    const windowed = new Float64Array(segLen);
    for (let i = 0; i < segLen; i++) {
      windowed[i] = (signalArr[start + i] - segMean) * win[i];
    }

    const pwr = rfftPower(windowed);
    const hasNyquist = segLen % 2 === 0;
    for (let k = 0; k < numBins; k++) {
      let val = pwr[k] * scale;
      if (k > 0 && (!hasNyquist || k < numBins - 1)) {
        val *= 2;
      }
      psd[k] += val;
    }
    segCount++;
  }

  if (segCount > 0) {
    for (let k = 0; k < numBins; k++) {
      psd[k] /= segCount;
    }
  }

  const freqs = new Float64Array(numBins);
  for (let k = 0; k < numBins; k++) {
    freqs[k] = (k * fs) / segLen;
  }

  return { freqs, psd };
}

export function extractFeatures(samples) {
  const n = samples.length;
  if (!n) {
    return { delta: 0, theta: 0, alpha: 0, beta: 0, gamma: 0, variance: 0 };
  }

  const dataMean = mean(samples);
  const centered = new Float64Array(n);
  for (let i = 0; i < n; i++) {
    centered[i] = samples[i] - dataMean;
  }

  const filtered = n > 27 ? sosFiltFilt(BANDPASS_SOS, centered) : centered;
  const { freqs, psd } = welchPsd(filtered, SAMPLING_RATE, Math.min(256, n));

  const powers = {};
  let total = 0;
  for (const [name, [lowF, highF]] of Object.entries(BANDS)) {
    let sum = 0;
    let count = 0;
    for (let k = 0; k < freqs.length; k++) {
      if (freqs[k] >= lowF && freqs[k] <= highF) {
        sum += psd[k];
        count++;
      }
    }
    const avg = count > 0 ? sum / count : 0;
    powers[name] = avg;
    total += avg;
  }

  const denom = total + 1e-9;
  const normalized = {};
  for (const name of Object.keys(BANDS)) {
    normalized[name] = roundTo((powers[name] / denom) * 100, 2);
  }

  return {
    ...normalized,
    variance: roundTo(variance(filtered), 4),
  };
}

export function checkSignalQuality(samples) {
  const n = samples.length;
  const std = Math.sqrt(variance(samples));
  const issues = [];
  let quality = 'good';
  let score = 100;

  if (std < FLAT_SIGNAL_STD_THRESHOLD) {
    issues.push('Flat signal — electrode may be detached');
    quality = 'bad';
    score -= 50;
  }

  let clipCount = 0;
  for (let i = 0; i < n; i++) {
    if (samples[i] < CLIPPING_LOW || samples[i] > CLIPPING_HIGH) {
      clipCount++;
    }
  }
  if (clipCount > n * CLIPPING_RATIO_THRESHOLD) {
    issues.push(`Clipping detected (${clipCount} samples)`);
    quality = 'bad';
    score -= 30;
  }

  const pwr = rfftPower(samples);
  let totalPower = 0;
  let idx50 = 0;
  let minDiff = Infinity;
  for (let k = 0; k < pwr.length; k++) {
    const mag = Math.sqrt(pwr[k]);
    totalPower += mag;
    const freq = (k * SAMPLING_RATE) / n;
    const diff = Math.abs(freq - 50);
    if (diff < minDiff) {
      minDiff = diff;
      idx50 = k;
    }
  }
  const noise50hz = Math.sqrt(pwr[idx50] || 0) / (totalPower + 1e-9);

  if (noise50hz > NOISE_50HZ_THRESHOLD) {
    issues.push('High 50Hz interference');
    if (quality !== 'bad') quality = 'warn';
    score -= 20;
  }

  if (std > HIGH_VARIANCE_THRESHOLD) {
    issues.push('High variance — possible movement artifact');
    if (quality !== 'bad') quality = 'warn';
    score -= 15;
  }

  score = Math.max(0, score);

  return {
    quality,
    std: roundTo(std, 2),
    clipping: clipCount,
    noise_50hz: roundTo(noise50hz * 100, 1),
    issues,
    score,
  };
}

export function isValidBatch(samples, quality) {
  if (quality.quality === 'bad') return false;
  if (quality.score < MIN_QUALITY_SCORE) return false;
  return true;
}
