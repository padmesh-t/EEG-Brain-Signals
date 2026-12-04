export async function apiFetch(path, options = {}) {
  const res = await fetch(path, {
    credentials: 'same-origin',
    ...options,
    headers: {
      ...(options.body ? { 'Content-Type': 'application/json' } : {}),
      ...(options.headers || {}),
    },
  });
  let data = null;
  const contentType = res.headers.get('content-type') || '';
  if (contentType.includes('application/json')) {
    data = await res.json();
  }
  return { res, data };
}

export const EMOTIONS = {
  Relaxed: { emoji: '😌', label: 'Relaxed', desc: 'Calm brain state with alpha dominance.' },
  Focused: { emoji: '🎯', label: 'Focused', desc: 'Beta activity indicates attention.' },
  Positive: { emoji: '😊', label: 'Positive', desc: 'Elevated engagement.' },
  Negative: { emoji: '😟', label: 'Negative', desc: 'Increased stress pattern.' },
  unknown: { emoji: '🧠', label: 'No reading', desc: 'Signal or model needs more data.' },
};
