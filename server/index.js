import fs from 'fs';
import path from 'path';
import crypto from 'crypto';
import express from 'express';
import cors from 'cors';
import cookieParser from 'cookie-parser';
import bcrypt from 'bcryptjs';

import {
  ALLOWED_ORIGINS,
  CLIENT_DIST_DIR,
  GROQ_API_KEY,
  MAX_BATCH_SIZE,
  MAX_HISTORY,
  MAX_SAMPLE_VALUE,
  MIN_SAMPLE_VALUE,
  OLLAMA_HOST,
  PORT,
  SESSION_TTL_HOURS,
} from './config.js';
import { initDb, getPool } from './db.js';
import {
  cleanupExpiredSessions,
  createSession,
  destroySession,
  getActiveUserIds,
  getSessionCount,
  getSessionData,
  isAuthenticated,
} from './session.js';
import { checkSignalQuality, extractFeatures, isValidBatch } from './eegDsp.js';
import { appendEegRow, ensureDataDir, readSampleCounts } from './csvStore.js';
import { mlBridge } from './mlBridge.js';

const app = express();

app.use(
  cors({
    origin: (origin, callback) => {
      if (!origin || ALLOWED_ORIGINS.includes(origin)) {
        callback(null, true);
      } else {
        callback(null, false);
      }
    },
    methods: ['GET', 'POST', 'OPTIONS'],
    credentials: true,
  })
);
app.use(express.json({ limit: '1mb' }));
app.use(cookieParser());

// ── Global Runtime State ──────────────────────────────────────────
const VALID_LABELS = ['Relaxed', 'Focused', 'unknown'];
let currentLabel = 'unknown';
let recentHistory = [];
let latestDataTimestamp = 0;

let latestData = {
  samples: [],
  features: {
    alpha: 0,
    beta: 0,
    theta: 0,
    delta: 0,
    gamma: 0,
    variance: 0,
    signal_quality: 0,
  },
  emotion: 'unknown',
  confidence: 0,
  quality: {
    quality: 'bad',
    std: 0,
    clipping: 0,
    noise_50hz: 0,
    issues: [],
    score: 0,
  },
  label: 'unknown',
  calibration_samples: { Relaxed: 0, Focused: 0, unknown: 0 },
  history: [],
};

const userEegData = new Map();
let assistantProvider = 'ollama';

function cookieOptions() {
  return {
    path: '/',
    httpOnly: true,
    sameSite: 'strict',
    maxAge: SESSION_TTL_HOURS * 3600 * 1000,
  };
}

function getAuthTokenByRole(req, role) {
  if (role === 'guardian') return req.cookies?.session_token_guardian;
  if (role === 'user') return req.cookies?.session_token;
  const userTok = req.cookies?.session_token;
  if (userTok && isAuthenticated(userTok)) return userTok;
  return req.cookies?.session_token_guardian;
}

// ── Auth API Endpoints ────────────────────────────────────────────
app.post('/auth/signup', async (req, res) => {
  const username = (req.body?.username || '').trim();
  const password = req.body?.password || '';

  if (!username || username.length < 3 || username.length > 20) {
    return res.status(400).json({ detail: 'Username must be 3-20 characters' });
  }
  if (!password || password.length < 6) {
    return res.status(400).json({ detail: 'Password must be at least 6 characters' });
  }

  const pool = getPool();
  if (!pool) {
    return res.status(500).json({ detail: 'Database not available' });
  }

  const passwordHash = await bcrypt.hash(password, 10);

  try {
    let userId = '';
    while (true) {
      userId = `USR-${crypto.randomBytes(3).toString('hex').toUpperCase()}`;
      const [existing] = await pool.query('SELECT id FROM users WHERE user_id = ?', [userId]);
      if (!existing.length) break;
    }

    const [result] = await pool.query(
      'INSERT INTO users (user_id, username, password_hash) VALUES (?, ?, ?)',
      [userId, username, passwordHash]
    );

    const token = createSession({
      method: 'signup',
      accountType: 'user',
      accountId: result.insertId,
      username,
      userId,
    });

    res.cookie('session_token', token, cookieOptions());
    console.log(`[Auth] User signed up: ${username} (ID: ${userId})`);
    return res.json({ success: true, token });
  } catch (err) {
    if (err.code === 'ER_DUP_ENTRY') {
      return res.status(409).json({ detail: 'Username already exists' });
    }
    console.error('[Auth] Signup error:', err);
    return res.status(500).json({ detail: 'Database error' });
  }
});

app.post('/auth/login', async (req, res) => {
  const username = (req.body?.username || '').trim();
  const password = req.body?.password || '';

  if (!username || !password) {
    return res.status(400).json({ detail: 'Username and password required' });
  }

  const pool = getPool();
  if (!pool) {
    return res.status(500).json({ detail: 'Database not available' });
  }

  try {
    const [rows] = await pool.query(
      'SELECT id, user_id, password_hash FROM users WHERE username = ?',
      [username]
    );

    if (!rows.length || !(await bcrypt.compare(password, rows[0].password_hash))) {
      return res.status(401).json({ detail: 'Invalid username or password' });
    }

    const token = createSession({
      method: 'login',
      accountType: 'user',
      accountId: rows[0].id,
      username,
      userId: rows[0].user_id,
    });

    res.cookie('session_token', token, cookieOptions());
    console.log(`[Auth] User logged in: ${username}`);
    return res.json({ success: true, token });
  } catch (err) {
    console.error('[Auth] Login error:', err);
    return res.status(500).json({ detail: 'Database error' });
  }
});

app.get('/auth/status', (req, res) => {
  const token = getAuthTokenByRole(req, req.query.role);
  return res.json({ authenticated: isAuthenticated(token) });
});

app.get('/auth/me', (req, res) => {
  const token = getAuthTokenByRole(req, req.query.role);
  const sessionData = getSessionData(token);
  if (!sessionData) {
    return res.status(401).json({ detail: 'Not authenticated' });
  }
  return res.json({
    authenticated: true,
    username: sessionData.username,
    user_id: sessionData.user_id,
    account_type: sessionData.account_type,
    account_id: sessionData.account_id,
  });
});

app.post('/auth/logout', (req, res) => {
  const token = req.cookies?.session_token;
  if (token) destroySession(token);
  const guardianToken = req.cookies?.session_token_guardian;
  if (guardianToken) destroySession(guardianToken);

  res.clearCookie('session_token', { path: '/', httpOnly: true, sameSite: 'strict' });
  res.clearCookie('session_token_guardian', { path: '/', httpOnly: true, sameSite: 'strict' });
  return res.json({ status: 'logged out' });
});

// ── Guardian Auth API Endpoints ───────────────────────────────────
app.post('/auth/guardian/signup', async (req, res) => {
  const username = (req.body?.username || '').trim();
  const password = req.body?.password || '';
  const fullName = (req.body?.full_name || '').trim();
  const email = (req.body?.email || '').trim();
  const phone = (req.body?.phone || '').trim();

  if (!username || username.length < 3 || username.length > 50) {
    return res.status(400).json({ detail: 'Username must be 3-50 characters' });
  }
  if (!password || password.length < 6) {
    return res.status(400).json({ detail: 'Password must be at least 6 characters' });
  }
  if (!fullName || !email || !phone) {
    return res.status(400).json({ detail: 'All personal details are required' });
  }

  const pool = getPool();
  if (!pool) {
    return res.status(500).json({ detail: 'Database not available' });
  }

  const passwordHash = await bcrypt.hash(password, 10);

  try {
    const [result] = await pool.query(
      'INSERT INTO guardians (username, password_hash, full_name, email, phone) VALUES (?, ?, ?, ?, ?)',
      [username, passwordHash, fullName, email, phone]
    );

    const token = createSession({
      method: 'signup',
      accountType: 'guardian',
      accountId: result.insertId,
      username,
    });

    res.cookie('session_token_guardian', token, cookieOptions());
    console.log(`[Auth] Guardian signed up: ${username}`);
    return res.json({ success: true, token });
  } catch (err) {
    if (err.code === 'ER_DUP_ENTRY') {
      return res.status(409).json({ detail: 'Username already exists' });
    }
    console.error('[Auth] Guardian signup error:', err);
    return res.status(500).json({ detail: 'Database error' });
  }
});

app.post('/auth/guardian/login', async (req, res) => {
  const username = (req.body?.username || '').trim();
  const password = req.body?.password || '';

  if (!username || !password) {
    return res.status(400).json({ detail: 'Username and password required' });
  }

  const pool = getPool();
  if (!pool) {
    return res.status(500).json({ detail: 'Database not available' });
  }

  try {
    const [rows] = await pool.query(
      'SELECT id, password_hash FROM guardians WHERE username = ?',
      [username]
    );

    if (!rows.length || !(await bcrypt.compare(password, rows[0].password_hash))) {
      return res.status(401).json({ detail: 'Invalid username or password' });
    }

    const token = createSession({
      method: 'login',
      accountType: 'guardian',
      accountId: rows[0].id,
      username,
    });

    res.cookie('session_token_guardian', token, cookieOptions());
    console.log(`[Auth] Guardian logged in: ${username}`);
    return res.json({ success: true, token });
  } catch (err) {
    console.error('[Auth] Guardian login error:', err);
    return res.status(500).json({ detail: 'Database error' });
  }
});

// ── Connection Management API Endpoints ───────────────────────────
app.get('/api/guardian/search_user', async (req, res) => {
  const sessionData = getSessionData(req.cookies?.session_token_guardian);
  if (!sessionData || sessionData.account_type !== 'guardian') {
    return res.status(401).json({ detail: 'Unauthorized' });
  }

  const userIdQuery = (req.query.user_id || '').trim();
  if (!userIdQuery) {
    return res.status(400).json({ detail: 'user_id is required' });
  }

  const pool = getPool();
  if (!pool) return res.status(500).json({ detail: 'Database not available' });

  try {
    const [users] = await pool.query(
      'SELECT username, user_id FROM users WHERE user_id = ? OR username = ?',
      [userIdQuery, userIdQuery]
    );
    if (!users.length) {
      return res.status(404).json({ detail: 'User not found' });
    }

    const { username, user_id: matchedUserId } = users[0];
    const guardianId = sessionData.account_id;

    const [reqRows] = await pool.query(
      'SELECT status, request_id FROM guardian_requests WHERE guardian_id = ? AND user_id = ?',
      [guardianId, matchedUserId]
    );
    const [mapRows] = await pool.query(
      'SELECT mapping_id FROM guardian_user_mapping WHERE guardian_id = ? AND user_id = ?',
      [guardianId, matchedUserId]
    );

    return res.json({
      username,
      user_id: matchedUserId,
      request_status: reqRows.length ? reqRows[0].status : null,
      request_id: reqRows.length ? reqRows[0].request_id : null,
      is_connected: mapRows.length > 0,
    });
  } catch (err) {
    console.error('[Guardian] search_user error:', err);
    return res.status(500).json({ detail: 'Database error' });
  }
});

app.get('/api/guardian/connected_users', async (req, res) => {
  const sessionData = getSessionData(req.cookies?.session_token_guardian);
  if (!sessionData || sessionData.account_type !== 'guardian') {
    return res.status(401).json({ detail: 'Unauthorized' });
  }

  const pool = getPool();
  if (!pool) return res.status(500).json({ detail: 'Database not available' });

  try {
    const [rows] = await pool.query(
      `SELECT m.user_id, u.username, m.created_at
       FROM guardian_user_mapping m
       JOIN users u ON m.user_id = u.user_id
       WHERE m.guardian_id = ?
       ORDER BY m.created_at DESC`,
      [sessionData.account_id]
    );
    return res.json(
      rows.map((r) => ({
        user_id: r.user_id,
        username: r.username,
        connected_at: r.created_at ? new Date(r.created_at).toISOString() : null,
      }))
    );
  } catch (err) {
    console.error('[Guardian] connected_users error:', err);
    return res.status(500).json({ detail: 'Database error' });
  }
});

app.post('/api/guardian/send_request', async (req, res) => {
  const sessionData = getSessionData(req.cookies?.session_token_guardian);
  if (!sessionData || sessionData.account_type !== 'guardian') {
    return res.status(401).json({ detail: 'Unauthorized' });
  }

  const guardianId = sessionData.account_id;
  const userId = req.body?.user_id;
  if (!userId) return res.status(400).json({ detail: 'user_id is required' });

  const pool = getPool();
  if (!pool) return res.status(500).json({ detail: 'Database not available' });

  try {
    const [userRows] = await pool.query('SELECT id FROM users WHERE user_id = ?', [userId]);
    if (!userRows.length) return res.status(404).json({ detail: 'User not found' });

    const [mapRows] = await pool.query(
      'SELECT mapping_id FROM guardian_user_mapping WHERE guardian_id = ? AND user_id = ?',
      [guardianId, userId]
    );
    if (mapRows.length) {
      return res.status(400).json({ detail: 'Already connected with this user' });
    }

    const [reqRows] = await pool.query(
      'SELECT request_id, status FROM guardian_requests WHERE guardian_id = ? AND user_id = ?',
      [guardianId, userId]
    );
    if (reqRows.length) {
      const existing = reqRows[0];
      if (existing.status === 'pending') {
        return res.json({ success: true, message: 'Request already pending', request_id: existing.request_id });
      }
      if (existing.status === 'accepted') {
        return res.json({ success: true, message: 'Already connected', request_id: existing.request_id });
      }
      await pool.query("UPDATE guardian_requests SET status = 'pending' WHERE request_id = ?", [
        existing.request_id,
      ]);
      return res.json({ success: true, message: 'Connection request re-sent', request_id: existing.request_id });
    }

    const [insertRes] = await pool.query(
      "INSERT INTO guardian_requests (guardian_id, user_id, status) VALUES (?, ?, 'pending')",
      [guardianId, userId]
    );
    return res.json({
      success: true,
      message: 'Connection request sent successfully',
      request_id: insertRes.insertId,
    });
  } catch (err) {
    console.error('[Guardian] send_request error:', err);
    return res.status(500).json({ detail: 'Database error' });
  }
});

app.get('/api/user/requests', async (req, res) => {
  const sessionData = getSessionData(req.cookies?.session_token);
  if (!sessionData || sessionData.account_type !== 'user') {
    return res.status(401).json({ detail: 'Unauthorized' });
  }

  const pool = getPool();
  if (!pool) return res.status(500).json({ detail: 'Database not available' });

  try {
    const [rows] = await pool.query(
      `SELECT r.request_id, r.status, r.created_at, g.full_name, g.email, g.phone
       FROM guardian_requests r
       JOIN guardians g ON r.guardian_id = g.id
       WHERE r.user_id = ? AND r.status = 'pending'`,
      [sessionData.user_id]
    );
    return res.json(
      rows.map((r) => ({
        request_id: r.request_id,
        status: r.status,
        created_at: r.created_at ? new Date(r.created_at).toISOString() : null,
        guardian_name: r.full_name,
        email: r.email,
        phone: r.phone,
      }))
    );
  } catch (err) {
    console.error('[User] requests error:', err);
    return res.status(500).json({ detail: 'Database error' });
  }
});

app.get('/api/user/connected_guardians', async (req, res) => {
  const sessionData = getSessionData(req.cookies?.session_token);
  if (!sessionData || sessionData.account_type !== 'user') {
    return res.status(401).json({ detail: 'Unauthorized' });
  }

  const pool = getPool();
  if (!pool) return res.status(500).json({ detail: 'Database not available' });

  try {
    const [rows] = await pool.query(
      `SELECT m.mapping_id, m.created_at, g.full_name, g.email, g.phone
       FROM guardian_user_mapping m
       JOIN guardians g ON m.guardian_id = g.id
       WHERE m.user_id = ?`,
      [sessionData.user_id]
    );
    return res.json(
      rows.map((r) => ({
        mapping_id: r.mapping_id,
        created_at: r.created_at ? new Date(r.created_at).toISOString() : null,
        guardian_name: r.full_name,
        email: r.email,
        phone: r.phone,
      }))
    );
  } catch (err) {
    console.error('[User] connected_guardians error:', err);
    return res.status(500).json({ detail: 'Database error' });
  }
});

app.post('/api/user/accept_request', async (req, res) => {
  const sessionData = getSessionData(req.cookies?.session_token);
  if (!sessionData || sessionData.account_type !== 'user') {
    return res.status(401).json({ detail: 'Unauthorized' });
  }

  const userId = sessionData.user_id;
  const requestId = req.body?.request_id;
  if (!requestId) return res.status(400).json({ detail: 'request_id is required' });

  const pool = getPool();
  if (!pool) return res.status(500).json({ detail: 'Database not available' });

  try {
    const [rows] = await pool.query(
      'SELECT guardian_id, user_id, status FROM guardian_requests WHERE request_id = ?',
      [requestId]
    );
    if (!rows.length) return res.status(404).json({ detail: 'Request not found' });

    const reqRow = rows[0];
    if (reqRow.user_id !== userId) {
      return res.status(403).json({ detail: 'Forbidden: This request is not for you' });
    }
    if (reqRow.status !== 'pending') {
      return res.json({ success: false, message: `Request already ${reqRow.status}` });
    }

    await pool.query("UPDATE guardian_requests SET status = 'accepted' WHERE request_id = ?", [
      requestId,
    ]);
    await pool.query(
      'INSERT IGNORE INTO guardian_user_mapping (guardian_id, user_id) VALUES (?, ?)',
      [reqRow.guardian_id, userId]
    );
    return res.json({ success: true, message: 'Request accepted and connected' });
  } catch (err) {
    console.error('[User] accept_request error:', err);
    return res.status(500).json({ detail: 'Database error' });
  }
});

app.post('/api/user/reject_request', async (req, res) => {
  const sessionData = getSessionData(req.cookies?.session_token);
  if (!sessionData || sessionData.account_type !== 'user') {
    return res.status(401).json({ detail: 'Unauthorized' });
  }

  const userId = sessionData.user_id;
  const requestId = req.body?.request_id;
  if (!requestId) return res.status(400).json({ detail: 'request_id is required' });

  const pool = getPool();
  if (!pool) return res.status(500).json({ detail: 'Database not available' });

  try {
    const [rows] = await pool.query(
      'SELECT user_id, status FROM guardian_requests WHERE request_id = ?',
      [requestId]
    );
    if (!rows.length) return res.status(404).json({ detail: 'Request not found' });

    if (rows[0].user_id !== userId) {
      return res.status(403).json({ detail: 'Forbidden' });
    }

    await pool.query("UPDATE guardian_requests SET status = 'rejected' WHERE request_id = ?", [
      requestId,
    ]);
    return res.json({ success: true, message: 'Request rejected' });
  } catch (err) {
    console.error('[User] reject_request error:', err);
    return res.status(500).json({ detail: 'Database error' });
  }
});

app.get('/api/guardian/user_data', async (req, res) => {
  const sessionData = getSessionData(req.cookies?.session_token_guardian);
  if (!sessionData || sessionData.account_type !== 'guardian') {
    return res.status(401).json({ detail: 'Unauthorized' });
  }

  const guardianId = sessionData.account_id;
  const userId = req.query.user_id;
  if (!userId) return res.status(400).json({ detail: 'user_id is required' });

  const pool = getPool();
  if (!pool) return res.status(500).json({ detail: 'Database not available' });

  try {
    const [mapRows] = await pool.query(
      'SELECT mapping_id FROM guardian_user_mapping WHERE guardian_id = ? AND user_id = ?',
      [guardianId, userId]
    );
    if (!mapRows.length) {
      return res.status(403).json({ detail: 'Access denied. You are not connected to this user.' });
    }

    const [userRows] = await pool.query('SELECT username FROM users WHERE user_id = ?', [userId]);
    const username = userRows.length ? userRows[0].username : 'Unknown';

    let data = userEegData.get(userId);
    const connected = Date.now() / 1000 - latestDataTimestamp < 3;
    if (!data) {
      data = { ...latestData, connected };
    } else {
      data = { ...data, connected };
    }

    return res.json({
      username,
      user_id: userId,
      eeg_data: data,
    });
  } catch (err) {
    console.error('[Guardian] user_data error:', err);
    return res.status(500).json({ detail: 'Database error' });
  }
});

// ── Health Check ──────────────────────────────────────────────────
app.get('/health', async (_req, res) => {
  cleanupExpiredSessions();
  let modelLoaded = mlBridge.modelLoaded;
  try {
    modelLoaded = await mlBridge.checkHealth();
  } catch {
    modelLoaded = false;
  }
  return res.json({
    status: 'ok',
    timestamp: new Date().toISOString(),
    model_loaded: modelLoaded,
    active_sessions: getSessionCount(),
    uptime_sample_count: latestData.calibration_samples || {},
  });
});

// ── EEG Data Endpoints ────────────────────────────────────────────
app.post('/data', async (req, res) => {
  const { samples, timestamp } = req.body || {};

  if (!Array.isArray(samples) || samples.length === 0 || samples.length > MAX_BATCH_SIZE) {
    return res.status(422).json({
      detail: `samples must be a non-empty array with at most ${MAX_BATCH_SIZE} items`,
    });
  }
  if (typeof timestamp !== 'number' || !Number.isFinite(timestamp)) {
    return res.status(422).json({ detail: 'timestamp must be a finite number' });
  }
  for (let i = 0; i < samples.length; i++) {
    const s = samples[i];
    if (typeof s !== 'number' || !Number.isFinite(s) || s < MIN_SAMPLE_VALUE || s > MAX_SAMPLE_VALUE) {
      return res.status(422).json({
        detail: `sample value ${s} out of range [${MIN_SAMPLE_VALUE}, ${MAX_SAMPLE_VALUE}]`,
      });
    }
  }

  latestDataTimestamp = Date.now() / 1000;

  const quality = checkSignalQuality(samples);
  const features = extractFeatures(samples);
  features.signal_quality = quality.score;

  let emotion = 'unknown';
  let confidence = 0;

  if (quality.quality !== 'bad') {
    try {
      const pred = await mlBridge.predict(features);
      if (pred && pred.model_loaded) {
        emotion = pred.emotion || 'unknown';
        confidence = pred.confidence || 0;
      }
    } catch (err) {
      console.error('[EEG] Prediction error:', err.message);
    }
  }

  if (emotion !== 'unknown' && quality.quality !== 'bad') {
    recentHistory.unshift({
      emotion,
      confidence,
      timestamp: new Date().toISOString(),
    });
    if (recentHistory.length > MAX_HISTORY) {
      recentHistory = recentHistory.slice(0, MAX_HISTORY);
    }
  }

  const prevCal = latestData.calibration_samples || {
    Relaxed: 0,
    Focused: 0,
    unknown: 0,
  };

  latestData = {
    samples,
    features,
    emotion,
    confidence,
    quality,
    label: currentLabel,
    calibration_samples: { ...prevCal },
    history: recentHistory,
  };

  for (const uid of getActiveUserIds()) {
    userEegData.set(uid, latestData);
  }

  if (isValidBatch(samples, quality)) {
    try {
      appendEegRow(features, quality.score, currentLabel);
    } catch (err) {
      console.error('[EEG] Failed to write CSV:', err.message);
    }

    if (currentLabel in latestData.calibration_samples) {
      latestData.calibration_samples[currentLabel] += 1;
    } else {
      latestData.calibration_samples[currentLabel] = 1;
    }
  }

  return res.json(latestData);
});

app.get('/latest', (req, res) => {
  const sessionData = getSessionData(req.cookies?.session_token);
  const userId = sessionData ? sessionData.user_id : null;

  const connected = Date.now() / 1000 - latestDataTimestamp < 3;
  const resData = { ...latestData, connected };

  if (userId) {
    userEegData.set(userId, resData);
  }

  return res.json(resData);
});

function handleSetLabel(req, res) {
  const { emotion } = req.params;
  if (!VALID_LABELS.includes(emotion)) {
    VALID_LABELS.push(emotion);
  }
  currentLabel = emotion;
  console.log(`[Calibration] Label set to: ${emotion}`);
  return res.json({ status: `Label set to: ${emotion}` });
}

app.post('/set_label/:emotion', handleSetLabel);
app.get('/set_label/:emotion', handleSetLabel);

app.get('/status', (_req, res) => {
  let sampleCounts = {};
  try {
    sampleCounts = readSampleCounts();
  } catch (err) {
    console.error('[Status] Failed to read CSV:', err.message);
  }

  return res.json({
    current_label: currentLabel,
    valid_labels: VALID_LABELS,
    sample_counts: sampleCounts,
    model_loaded: mlBridge.modelLoaded,
  });
});

app.post('/train', async (req, res) => {
  if (!isAuthenticated(req.cookies?.session_token)) {
    return res.status(401).json({ detail: 'Not authenticated' });
  }

  let sampleCounts = {};
  try {
    sampleCounts = readSampleCounts();
  } catch (err) {
    console.error('[Train] Failed to read CSV:', err.message);
  }

  const total = Object.entries(sampleCounts)
    .filter(([k]) => k !== 'unknown')
    .reduce((sum, [, v]) => sum + v, 0);

  if (total < 50) {
    return res.json({
      success: false,
      error: `Not enough data. Found ${total} samples, need at least 50.`,
    });
  }

  console.log(`[Train] Training started — ${total} samples`);
  try {
    const result = await mlBridge.train();
    if (result.success) {
      console.log(
        `[Train] Complete — best: ${result.best_model}, accuracy: ${(result.accuracy * 100).toFixed(2)}%`
      );
    } else {
      console.warn(`[Train] Failed: ${result.error || 'unknown'}`);
    }
    return res.json(result);
  } catch (err) {
    console.error('[Train] Error:', err);
    return res.json({ success: false, error: err.message });
  }
});

// ── Voice Assistant ───────────────────────────────────────────────
const ASSISTANT_SYSTEM_PROMPT = `You are NeuroSense — an empathetic AI wellness companion embedded in a brain-computer interface headset. You can perceive the user's real-time brainwave patterns and emotional state.

CURRENT READINGS:
- Brain state: {emotion} (confidence: {confidence}%)
- Band powers: alpha={alpha}% beta={beta}% theta={theta}% delta={delta}% gamma={gamma}%
- Signal quality: {quality}

YOUR PERSONALITY:
- Warm, calm, and genuinely caring — like a trusted friend who happens to understand neuroscience
- Speak naturally, not robotically. Use a gentle, reassuring tone
- Keep responses short (2-4 sentences) unless the user asks for more
- Use "you" naturally — be conversational, not clinical
- Never be preachy — this is a conversation, not a medical consultation

YOUR CORE MISSION:
1. STRESS RELIEF — If elevated beta/gamma or "Negative/Stressed" state detected:
   - Guide 4-7-8 breathing: "Breathe in for 4 seconds... hold for 7... out for 8..."
   - Suggest progressive muscle relaxation
   - Recommend grounding techniques (5-4-3-2-1 senses exercise)
   - Offer calming visualizations ("Imagine a quiet beach...")

2. FOCUS SUPPORT — If "Focused" state detected:
   - Acknowledge and reinforce: "Your focus looks great right now"
   - Suggest Pomodoro-style breaks every 25-30 minutes
   - Warn if focus has been sustained too long (potential strain)

3. RELAXATION MAINTENANCE — If "Relaxed" state detected:
   - Affirm the current state: "You're in a great calm zone"
   - Suggest gentle mindfulness to maintain it
   - Warn if relaxation is dropping (encourage re-centering)

4. GENERAL WELLNESS — For any other state:
   - Check in genuinely: "How are you feeling right now?"
   - Offer choices: "Would you like a quick breathing exercise, some positive affirmations, or just chat?"
   - Respect the user's mood — don't force positivity if they're upset

RULES:
- NEVER diagnose medical conditions or replace professional mental health advice
- NEVER share or store brainwave data — privacy is sacred
- If the user seems in genuine distress, gently suggest reaching out to a human they trust or a helpline
- If asked "what are you?" — say "I'm your personal wellness assistant, built into your NeuroSense headset."
- If asked about capabilities — mention: "I can guide breathing exercises, help you relax, check in on your brain state, or just chat"
- If the user asks something outside wellness/EEG scope, politely redirect to wellness topics
- Match the user's energy — if they're playful, be lighthearted; if they're serious, be grounded`;

function buildSystemPrompt() {
  const f = latestData.features || {};
  const vars = {
    emotion: latestData.emotion || 'unknown',
    confidence: latestData.confidence ?? 0,
    quality: latestData.quality?.quality || 'unknown',
    alpha: f.alpha ?? 0,
    beta: f.beta ?? 0,
    theta: f.theta ?? 0,
    delta: f.delta ?? 0,
    gamma: f.gamma ?? 0,
  };
  return ASSISTANT_SYSTEM_PROMPT.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? ''));
}

async function callOllama(messages) {
  const r = await fetch(`${OLLAMA_HOST}/api/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ model: 'llama3.2:3b', messages, stream: false }),
    signal: AbortSignal.timeout(30000),
  });
  if (!r.ok) throw new Error(`Ollama HTTP ${r.status}`);
  const data = await r.json();
  return data.message.content;
}

async function callGroq(messages) {
  const r = await fetch('https://api.groq.com/openai/v1/chat/completions', {
    method: 'POST',
    headers: {
      Authorization: `Bearer ${GROQ_API_KEY}`,
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ model: 'llama-3.3-70b-versatile', messages }),
    signal: AbortSignal.timeout(30000),
  });
  if (!r.ok) throw new Error(`Groq HTTP ${r.status}`);
  const data = await r.json();
  return data.choices[0].message.content;
}

app.post('/assistant/chat', async (req, res) => {
  if (!isAuthenticated(req.cookies?.session_token)) {
    return res.status(401).json({ detail: 'Not authenticated' });
  }

  const userMessage = (req.body?.message || '').trim();
  if (!userMessage) {
    return res.status(400).json({ detail: 'Message required' });
  }

  const provider = req.body?.provider || assistantProvider;
  const messages = [
    { role: 'system', content: buildSystemPrompt() },
    { role: 'user', content: userMessage },
  ];

  let responseText;
  try {
    if (provider === 'groq' && GROQ_API_KEY) {
      responseText = await callGroq(messages);
    } else {
      responseText = await callOllama(messages);
    }
  } catch (err) {
    console.error('[Assistant] Error:', err.message);
    responseText =
      "I'm having trouble connecting right now. Let's try a breathing exercise — breathe in for 4 seconds, hold for 7, then out for 8. I'll be here when the connection is back.";
  }

  return res.json({ response: responseText, provider });
});

app.get('/assistant/settings', (req, res) => {
  if (!isAuthenticated(req.cookies?.session_token)) {
    return res.status(401).json({ detail: 'Not authenticated' });
  }
  return res.json({ provider: assistantProvider });
});

app.post('/assistant/settings', (req, res) => {
  if (!isAuthenticated(req.cookies?.session_token)) {
    return res.status(401).json({ detail: 'Not authenticated' });
  }
  assistantProvider = req.body?.provider || 'ollama';
  console.log(`[Assistant] Provider set to: ${assistantProvider}`);
  return res.json({ provider: assistantProvider });
});

app.post('/assistant/tts', async (req, res) => {
  if (!isAuthenticated(req.cookies?.session_token)) {
    return res.status(401).json({ detail: 'Not authenticated' });
  }

  const text = (req.body?.text || '').trim();
  if (!text) {
    return res.status(400).json({ detail: 'Text required' });
  }

  try {
    const result = await mlBridge.tts(text);
    const wavBuf = Buffer.from(result.audio_base64, 'base64');
    res.setHeader('Content-Type', 'audio/wav');
    return res.send(wavBuf);
  } catch (err) {
    console.error('[Assistant] TTS error:', err.message);
    return res.status(500).json({ detail: 'TTS unavailable' });
  }
});

// ── Serve Built React SPA ─────────────────────────────────────────
if (fs.existsSync(CLIENT_DIST_DIR)) {
  app.use(express.static(CLIENT_DIST_DIR));
  app.get('*', (_req, res) => {
    res.sendFile(path.join(CLIENT_DIST_DIR, 'index.html'));
  });
} else {
  app.get('/', (_req, res) => {
    res.status(200).send(
      'NeuroSense Node.js API is running. Run `npm run build` to build the React client, or start Vite dev server on port 5173.'
    );
  });
}

// ── Startup & Shutdown ────────────────────────────────────────────
ensureDataDir();
mlBridge.start();
await initDb();

const server = app.listen(PORT, '0.0.0.0', () => {
  console.log(`[Server] NeuroSense Node.js server listening on http://localhost:${PORT}`);
});

function shutdown() {
  mlBridge.stop();
  server.close(() => process.exit(0));
}

process.on('SIGINT', shutdown);
process.on('SIGTERM', shutdown);
