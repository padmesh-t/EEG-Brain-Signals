# NeuroSense EEG — Security Report

**Date:** June 17, 2026  
**Version:** 4.0.0  
**Classification:** Internal  
**Scope:** Full application security audit across server, frontend, database, and infrastructure  

---

## Executive Summary

| Category | Tests | PASS | FAIL | WARN | Score |
|----------|-------|------|------|------|-------|
| Authentication & Session | 27 | 22 | 1 | 4 | 81% |
| Authorization & Access Control | 17 | 11 | 3 | 3 | 65% |
| Input Validation & Sanitization | 15 | 11 | 2 | 2 | 73% |
| Data Protection & Isolation | 12 | 7 | 4 | 1 | 58% |
| Injection Prevention | 8 | 8 | 0 | 0 | 100% |
| Security Headers | 10 | 7 | 1 | 2 | 70% |
| Rate Limiting & Abuse Prevention | 8 | 5 | 2 | 1 | 63% |
| Error Handling & Information Leakage | 10 | 6 | 2 | 2 | 60% |
| Observability & Audit Logging | 12 | 2 | 8 | 2 | 17% |
| Infrastructure Security | 8 | 4 | 3 | 1 | 50% |
| **TOTAL** | **127** | **83** | **26** | **18** | **65%** |

### Risk Summary

| Severity | Count | Description |
|----------|-------|-------------|
| **CRITICAL** | 3 | Data leak, missing API auth, no security logging |
| **HIGH** | 8 | Missing CSP, race conditions, no request tracing |
| **MEDIUM** | 10 | Input validation gaps, polling DoS, silent errors |
| **LOW** | 5 | Minor info disclosure, UX issues |

---

## 1. CRITICAL Vulnerabilities

### C-1: Guardian User Data Global Leak

| | |
|---|---|
| **Severity** | CRITICAL |
| **CVSS** | 9.1 |
| **Location** | `server.py:1198-1242` (pre-fix) |
| **Status** | ✅ FIXED |

**Description:**  
The `GET /api/guardian/user_data` endpoint fell back to a global `latest_data` variable when no `device_id` was provided. This variable contained whichever device last posted to `POST /data`. A guardian connected to User B could receive User A's EEG data if User A's device posted most recently.

**Impact:**  
Complete breach of data isolation between users. Guardian sees wrong user's brainwave data attributed to the correct user.

**Fix Applied:**  
Made `device_id` a required parameter. Removed global `latest_data` fallback. Returns empty skeleton when no device data exists.

---

### C-2: No Authentication on ESP32 Data Endpoint

| | |
|---|---|
| **Severity** | CRITICAL |
| **CVSS** | 8.6 |
| **Location** | `server.py:1496` (pre-fix) |
| **Status** | ✅ FIXED |

**Description:**  
The `POST /data` endpoint accepted any request with a valid `device_id`. No API key, HMAC, or shared secret was required. Any actor who knew a registered `device_id` could inject forged EEG data, corrupt training datasets, and manipulate emotion predictions.

**Impact:**  
Data poisoning, model poisoning, false emotion readings, training data corruption.

**Fix Applied:**  
Added `api_key` field to `EEGPayload`. Devices table now stores per-device API keys. Register endpoint returns API key. POST /data validates key against DB.

---

### C-3: No Security Event Logging

| | |
|---|---|
| **Severity** | CRITICAL |
| **CVSS** | 7.5 |
| **Location** | Throughout `server.py` |
| **Status** | ❌ OPEN |

**Description:**  
The application logs zero security-relevant events:
- Failed login attempts — not logged
- Rate limit denials — not logged
- Auth rejections (401) — not logged
- Guardian request lifecycle — not logged
- Guardian data access — not logged

**Impact:**  
- Cannot detect brute-force attacks
- Cannot detect DoS attempts
- Cannot audit unauthorized access
- Cannot trace data access for privacy compliance
- No forensic capability after a breach

**Recommended Fix:**
```python
# Failed login
logger.warning(f"Failed login: username={username} ip={client_ip}")

# Rate limit
logger.warning(f"Rate limited: ip={client_ip} endpoint={request.url.path}")

# Auth rejection
logger.warning(f"Auth rejected: ip={client_ip} path={request.url.path}")

# Guardian request lifecycle
logger.info(f"Guardian request sent: guardian={guardian_id} user={user_id}")
logger.info(f"Guardian request accepted: user={user_id} guardian={guardian_id}")
logger.info(f"Guardian request rejected: user={user_id} guardian={guardian_id}")

# Guardian data access
logger.info(f"Guardian data access: guardian={guardian_id} user={user_id} device={device_id}")
```

---

## 2. HIGH Vulnerabilities

### H-1: No Content-Security-Policy Header

| | |
|---|---|
| **Severity** | HIGH |
| **Location** | `server.py:203-213` (pre-fix) |
| **Status** | ✅ FIXED |

**Description:**  
No CSP header meant any XSS vector would execute without restriction — inline scripts, external scripts, data URIs all allowed.

**Fix Applied:**  
Added `Content-Security-Policy: default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; font-src 'self'`.

---

### H-2: Rate Limiting Bypassed Behind Proxy

| | |
|---|---|
| **Severity** | HIGH |
| **Location** | `server.py:457,529,738,808` (pre-fix) |
| **Status** | ✅ FIXED |

**Description:**  
Rate limiting used `request.client.host` which returns the proxy IP (127.0.0.1) behind nginx/XAMPP. All clients appear as one IP, and rate limiting is completely defeated.

**Fix Applied:**  
Added `get_client_ip()` helper that checks `X-Forwarded-For` and `X-Real-IP` headers before falling back to `request.client.host`.

---

### H-3: No Request Tracing / Correlation IDs

| | |
|---|---|
| **Severity** | HIGH |
| **Location** | Throughout `server.py` |
| **Status** | ❌ OPEN |

**Description:**  
No request IDs, no correlation IDs, no user context in log format. When debugging production issues, it's impossible to:
- Correlate logs from the same request
- Trace a request across multiple services
- Identify which user triggered an action
- Link frontend errors to server logs

**Impact:**  
Debugging production issues requires guessing. Incident response is severely hampered.

**Recommended Fix:**
```python
import uuid

@app.middleware("http")
async def add_request_id(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID", str(uuid.uuid4())[:8])
    request.state.request_id = request_id
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    return response
```

---

### H-4: Reject Request — Data Desync

| | |
|---|---|
| **Severity** | HIGH |
| **Location** | `server.py:1184` (pre-fix) |
| **Status** | ✅ FIXED |

**Description:**  
`reject_request` had no status check — could flip `accepted` → `rejected` while the `guardian_user_mapping` row persisted. Guardian retains access but request status is inconsistent.

**Fix Applied:**  
Added status check (returns early if already rejected). Added mapping cleanup on reject.

---

### H-5: No CSV Lock During Training

| | |
|---|---|
| **Severity** | HIGH |
| **Location** | `server.py:1714` vs `server.py:1606` (pre-fix) |
| **Status** | ✅ FIXED |

**Description:**  
`train.py` reads the CSV file without acquiring `_csv_lock`. Concurrent `POST /data` writes could corrupt the read.

**Fix Applied:**  
Training now acquires `_csv_lock` before calling `train.train_model()`.

---

### H-6: No Concurrent Training Guard

| | |
|---|---|
| **Severity** | HIGH |
| **Location** | `server.py:1690-1727` (pre-fix) |
| **Status** | ✅ FIXED |

**Description:**  
Two simultaneous `/train` requests would both write to `models/emotion_model.pkl`, corrupting the model file.

**Fix Applied:**  
Added `_training_lock` (asyncio.Lock). Training returns error if already in progress.

---

### H-7: /health Endpoint Has Side Effects

| | |
|---|---|
| **Severity** | HIGH |
| **Location** | `server.py:1285` |
| **Status** | ❌ OPEN |

**Description:**  
`GET /health` calls `cleanup_expired_sessions()` on every request. Health probes that poll every 10s actively evict user sessions. This also means the health endpoint is not idempotent.

**Impact:**  
Users may be randomly logged out by monitoring systems. Health checks mutate global state.

**Recommended Fix:**  
Remove `cleanup_expired_sessions()` from the health endpoint. Cleanup is already handled by `_periodic_cleanup()`.

---

### H-8: DB Down Returns HTTP 200

| | |
|---|---|
| **Severity** | HIGH |
| **Location** | `server.py:1319` |
| **Status** | ❌ OPEN |

**Description:**  
When MySQL is down, `/health` returns HTTP 200 with `"status": "degraded"`. Kubernetes liveness probes see 200 and never restart the pod. The app runs in a silently degraded state forever.

**Impact:**  
Kubernetes orchestrator cannot react to database failures. App serves errors indefinitely.

**Recommended Fix:**  
Return HTTP 503 when DB is down:
```python
status_code = 200 if db_ok else 503
return JSONResponse(content={"status": status, ...}, status_code=status_code)
```

---

## 3. MEDIUM Vulnerabilities

### M-1: No ESP32 API Key on Registered Devices

| | |
|---|---|
| **Severity** | MEDIUM |
| **Location** | `init_db.sql` (pre-fix) |
| **Status** | ✅ FIXED |

**Description:**  
Devices table had no `api_key` column. Any actor with a `device_id` could inject data.

**Fix Applied:**  
Added `api_key VARCHAR(100)` column. Migration auto-adds column on startup.

---

### M-2: Guardian Email/Phone No Format Validation

| | |
|---|---|
| **Severity** | MEDIUM |
| **Location** | `server.py:750-751` |
| **Status** | ❌ OPEN |

**Description:**  
Guardian signup only checks `not empty` for email and phone. No regex validation. Stored raw in DB.

**Impact:**  
Invalid data stored. Potential injection if data is rendered unescaped elsewhere.

---

### M-3: No Device Name Length Validation

| | |
|---|---|
| **Severity** | MEDIUM |
| **Location** | `server.py:1333,1425` (pre-fix) |
| **Status** | ✅ FIXED |

**Description:**  
`device_name` and `new_name` had no server-side length validation. DB column is `VARCHAR(100)`.

**Fix Applied:**  
Added `len(device_name) > 100` check in register endpoint.

---

### M-4: Frontend Polling DoS

| | |
|---|---|
| **Severity** | MEDIUM |
| **Location** | All 8 HTML files |
| **Status** | ❌ OPEN |

**Description:**  
11 polling intervals across 6 files with zero backoff. When server is down, `dashboard.html` fires 4 requests/second indefinitely. No exponential backoff on any poller.

**Impact:**  
Wasted bandwidth, server overload on recovery, battery drain on mobile.

**Recommended Fix:**  
Implement exponential backoff:
```javascript
let backoff = 1000;
function poll() {
  fetch().then(() => { backoff = 1000; })
         .catch(() => { backoff = Math.min(backoff * 2, 30000); });
  setTimeout(poll, backoff);
}
```

---

### M-5: 27 Silent Catch Blocks

| | |
|---|---|
| **Severity** | MEDIUM |
| **Location** | All 8 HTML files |
| **Status** | ❌ OPEN |

**Description:**  
42 total catch blocks across frontend files. 27 (64%) silently swallow errors with no user feedback. Key examples:
- `devices.html`: 6 empty catches — device list, rename, unbind all fail silently
- `guardian_people.html`: Connection list fails silently — user thinks they have no connections
- `dashboard.html`: Profile fetch, request actions fail silently

**Impact:**  
Users have no idea when operations fail. Support tickets increase. Data loss possible.

---

### M-6: TTS Temp File Leak

| | |
|---|---|
| **Severity** | MEDIUM |
| **Location** | `server.py:1393-1396` |
| **Status** | ❌ OPEN |

**Description:**  
`tempfile.NamedTemporaryFile(suffix=".wav", delete=False)` creates files that are never deleted. After 1000 TTS requests, `/tmp` has 1000 `.wav` files.

**Impact:**  
Disk exhaustion in long-running server.

---

### M-7: No Graceful Shutdown

| | |
|---|---|
| **Severity** | MEDIUM |
| **Location** | `server.py:178-180` (pre-fix) |
| **Status** | ✅ FIXED |

**Description:**  
MySQL pool was never explicitly closed on shutdown. Connections left in TIME_WAIT state.

**Fix Applied:**  
Added `mysql_pool.close(); await mysql_pool.wait_closed()` in lifespan shutdown.

---

### M-8: Accept Request Mapping Failure Silent

| | |
|---|---|
| **Severity** | MEDIUM |
| **Location** | `server.py:1151-1152` |
| **Status** | ❌ OPEN |

**Description:**  
`accept_request` catches mapping insert failure and logs it, but doesn't return an error. Request is marked "accepted" but no mapping exists — dangling state.

**Impact:**  
Guardian thinks they're connected but can't access user data.

---

### M-9: No Ollama Health Check

| | |
|---|---|
| **Severity** | MEDIUM |
| **Location** | `server.py` startup |
| **Status** | ❌ OPEN |

**Description:**  
Ollama connectivity is never checked at startup or runtime. Voice assistant silently fails on first use.

**Impact:**  
Users discover Ollama is down only when they try to use the assistant.

---

### M-10: Inconsistent Connected Thresholds

| | |
|---|---|
| **Severity** | MEDIUM |
| **Location** | `server.py:1642,1647` |
| **Status** | ❌ OPEN |

**Description:**  
Device-specific data uses 5-second threshold for "connected", global data uses 3-second. Inconsistent UI behavior.

---

## 4. LOW Vulnerabilities

### L-1: COOKIE_SECURE Defaults to False

| | |
|---|---|
| **Severity** | LOW |
| **Location** | `server.py:51` |

Cookies sent over plain HTTP in development. Acceptable for localhost, risky if misconfigured in production.

---

### L-2: No Cache-Control on Auth Responses

| | |
|---|---|
| **Severity** | LOW |
| **Location** | `server.py:516-525` |

Auth responses (login, signup) may be cached by proxies or browsers. Should add `Cache-Control: no-store`.

---

### L-3: Session Token Not Rotated on Login

| | |
|---|---|
| **Severity** | LOW |
| **Location** | `server.py:560-577` |

Session token is generated once at login and never rotated. Long-lived sessions are more vulnerable to token theft.

---

### L-4: No CSRF Protection

| | |
|---|---|
| **Severity** | LOW |
| **Location** | All POST endpoints |

No CSRF tokens on state-changing endpoints. Mitigated by `samesite=strict` cookies and `credentials: 'same-origin'`, but not fully protected.

---

### L-5: Database Password in init_db.sql

| | |
|---|---|
| **Severity** | LOW |
| **Location** | `init_db.sql:8` |

`neurosense_password` hardcoded in schema file. Acceptable for dev template, must be changed in production.

---

## 5. What's Fixed (20 items)

| # | Fix | Severity | Files Changed |
|---|-----|----------|---------------|
| 1 | Groq API key removed from .env | CRITICAL | `.env` |
| 2 | Auth added to `/latest` | HIGH | `server.py` |
| 3 | XSS escaped in devices.html | HIGH | `devices.html` |
| 4 | XSS escaped in guardian_people.html | HIGH | `guardian_people.html` |
| 5 | XSS escaped in guardian_person.html | HIGH | `guardian_person.html` |
| 6 | XSS escaped in calibrate.html | HIGH | `calibrate.html` |
| 7 | Race condition: device_eeg_data inside lock | HIGH | `server.py` |
| 8 | Password 72-byte explicit validation | MEDIUM | `server.py` |
| 9 | Cursor lastrowid inside context | MEDIUM | `server.py` |
| 10 | Dead code removed (user_eeg_data) | LOW | `server.py` |
| 11 | Dead code removed (fetchRequests no-op) | LOW | `guardian_people.html` |
| 12 | beforeunload cleanup (5 files) | MEDIUM | 5 HTML files |
| 13 | Device API key auth on POST /data | CRITICAL | `server.py`, `init_db.sql` |
| 14 | user_data global data leak fixed | CRITICAL | `server.py` |
| 15 | CSP header added | HIGH | `server.py` |
| 16 | X-Forwarded-For for rate limiting | HIGH | `server.py` |
| 17 | reject_request status check + cleanup | HIGH | `server.py` |
| 18 | CSV lock during training | HIGH | `server.py` |
| 19 | Training lock (concurrent prevention) | MEDIUM | `server.py` |
| 20 | Shutdown handler for MySQL pool | MEDIUM | `server.py` |

---

## 6. What Remains (11 items)

| # | Issue | Severity | Effort |
|---|-------|----------|--------|
| 1 | No security event logging | CRITICAL | 2 hours |
| 2 | No request tracing / correlation IDs | HIGH | 3 hours |
| 3 | /health has side effects | HIGH | 5 min |
| 4 | DB down returns 200 not 503 | HIGH | 5 min |
| 5 | Frontend polling DoS (no backoff) | MEDIUM | 2 hours |
| 6 | 27 silent catch blocks | MEDIUM | 3 hours |
| 7 | TTS temp file leak | MEDIUM | 5 min |
| 8 | Accept request mapping failure | MEDIUM | 15 min |
| 9 | No Ollama health check | MEDIUM | 30 min |
| 10 | Guardian email/phone validation | MEDIUM | 30 min |
| 11 | Inconsistent connected thresholds | MEDIUM | 5 min |

---

## 7. Compliance Status

| Standard | Requirement | Status |
|----------|-------------|--------|
| OWASP Top 10 A01 | Broken Access Control | ⚠️ Partial — data leak fixed, logging missing |
| OWASP Top 10 A02 | Cryptographic Failures | ✅ bcrypt, httponly cookies |
| OWASP Top 10 A03 | Injection | ✅ All parameterized SQL |
| OWASP Top 10 A04 | Insecure Design | ⚠️ Partial — missing CSP, no tracing |
| OWASP Top 10 A05 | Security Misconfiguration | ⚠️ Partial — cookie_secure default |
| OWASP Top 10 A06 | Vulnerable Components | ✅ Dependencies current |
| OWASP Top 10 A07 | Auth Failures | ✅ Rate limiting, bcrypt |
| OWASP Top 10 A08 | Data Integrity | ✅ Training lock, CSV lock |
| OWASP Top 10 A09 | Logging Failures | ❌ No security logging |
| OWASP Top 10 A10 | SSRF | ✅ No user-controlled URLs |

---

*Report generated from 127 tests across 10 security categories.*
