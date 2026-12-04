import crypto from 'crypto';
import { MAX_SESSIONS, SESSION_TTL_HOURS } from './config.js';

const sessions = new Map();
const rateLimitStore = new Map();

export function checkRateLimit(ip) {
  const now = Date.now();
  const cutoff = now - 60_000;
  const recent = (rateLimitStore.get(ip) || []).filter((t) => t > cutoff);
  if (recent.length >= 5) {
    rateLimitStore.set(ip, recent);
    return false;
  }
  recent.push(now);
  rateLimitStore.set(ip, recent);
  return true;
}

export function createSession({
  method = 'login',
  accountType = 'user',
  accountId = null,
  username = null,
  userId = null,
} = {}) {
  if (sessions.size >= MAX_SESSIONS) {
    let oldestToken = null;
    let oldestCreated = Infinity;
    for (const [t, s] of sessions.entries()) {
      if (s.createdAtMs < oldestCreated) {
        oldestCreated = s.createdAtMs;
        oldestToken = t;
      }
    }
    if (oldestToken) {
      sessions.delete(oldestToken);
      console.log('[Session] Evicted oldest session (max sessions reached)');
    }
  }

  const token = crypto.randomBytes(32).toString('base64url');
  const now = Date.now();
  sessions.set(token, {
    authenticated: true,
    method,
    account_type: accountType,
    account_id: accountId,
    username,
    user_id: userId,
    createdAtMs: now,
    expiresAtMs: now + SESSION_TTL_HOURS * 3600 * 1000,
    created_at: new Date(now).toISOString(),
    expires_at: new Date(now + SESSION_TTL_HOURS * 3600 * 1000).toISOString(),
  });
  return token;
}

export function isAuthenticated(token) {
  if (!token) return false;
  const session = sessions.get(token);
  if (!session || !session.authenticated) return false;
  if (session.expiresAtMs < Date.now()) {
    sessions.delete(token);
    return false;
  }
  return true;
}

export function getSessionData(token) {
  if (!token || !isAuthenticated(token)) return null;
  return sessions.get(token);
}

export function destroySession(token) {
  if (token && sessions.has(token)) {
    sessions.delete(token);
    return true;
  }
  return false;
}

export function cleanupExpiredSessions() {
  const now = Date.now();
  let removed = 0;
  for (const [t, s] of sessions.entries()) {
    if (s.expiresAtMs < now) {
      sessions.delete(t);
      removed++;
    }
  }
  return removed;
}

export function getSessionCount() {
  return sessions.size;
}

export function getActiveUserIds() {
  const ids = [];
  for (const s of sessions.values()) {
    if (s.account_type === 'user' && s.user_id && s.expiresAtMs >= Date.now()) {
      ids.push(s.user_id);
    }
  }
  return ids;
}
