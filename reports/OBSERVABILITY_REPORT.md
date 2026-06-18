# NeuroSense EEG — Observability Test Report

**Date:** June 17, 2026  
**Version:** 4.0.0  
**Scope:** Logging, health checks, error tracking, metrics, frontend observability  

---

## Executive Summary

| Category | Score | Grade |
|----------|-------|-------|
| Server Logging | 40% | F |
| Health Endpoints | 60% | D |
| Error Handling & Context | 35% | F |
| Request Tracing | 0% | F |
| Security Event Logging | 20% | F |
| Operational Logging | 50% | F |
| Data Pipeline Logging | 55% | D |
| Frontend Observability | 30% | F |
| **Overall** | **36%** | **F** |

---

## 1. Server Logging

### 1.1 Configuration

| Aspect | Finding | Status |
|--------|---------|--------|
| Format | `%(asctime)s [%(levelname)s] %(message)s` — text, not structured JSON | ⚠️ WARN |
| Log level | `LOG_LEVEL` env var, default `INFO` | ✅ PASS |
| Named logger | `logging.getLogger("neurosense")` | ✅ PASS |
| Log rotation | None — unbounded stdout | ❌ FAIL |
| Request context | No request ID, user ID, or IP in log format | ❌ FAIL |

### 1.2 Log Coverage (30 total calls)

| Level | Count | Assessment |
|-------|-------|------------|
| INFO | 13 | Adequate |
| WARNING | 2 | Too few — should have more security warnings |
| ERROR | 13 | Good coverage |
| DEBUG | **0** | ❌ No debug logging anywhere |

### 1.3 Missing Security Logging (CRITICAL)

| Event | Logged? | Risk |
|-------|---------|------|
| Failed login attempts | ❌ NO | Cannot detect brute-force |
| Rate limit denials | ❌ NO | Cannot detect DoS |
| Auth rejections (401) | ❌ NO | Cannot audit unauthorized access |
| Guardian requests sent | ❌ NO | No audit trail |
| Guardian requests accepted | ❌ NO | No audit trail |
| Guardian requests rejected | ❌ NO | No audit trail |
| Guardian data access | ❌ NO | Privacy-sensitive, unlogged |

### 1.4 Missing Context in Logs

| Log Event | Missing Context |
|-----------|-----------------|
| Session created (line 178) | Username, user_id, client IP |
| User login (line 447) | IP address, user_id |
| User logout (line 489) | Username, user_id |
| Training started (line 1218) | Who triggered it (user_id) |
| Prediction error (line 1096) | Sample count, quality info |
| Model loaded (line 328) | Model path, load duration |

### 1.5 Error Logs Missing Stack Traces

| Line | Event | `exc_info=True`? |
|------|-------|-------------------|
| 139 | MySQL connection failed | ❌ |
| 331 | Model load failed | ❌ |
| 375 | User signup DB error | ❌ |
| 549 | Guardian signup DB error | ❌ |
| 938 | Guardian mapping DB error | ❌ |
| 1096 | Prediction error | ✅ |
| 1143 | CSV write failed | ❌ |
| 1187 | CSV read failed | ❌ |
| 1212 | CSV read failed | ❌ |
| 1233 | Training exception | ✅ |
| 1343 | LLM call failed | ❌ |
| 1398 | TTS synthesis failed | ❌ |

**10 out of 13 error logs are missing stack traces.**

---

## 2. Health Endpoints

### 2.1 GET /healthz (Kubernetes Liveness)

| Aspect | Finding | Status |
|--------|---------|--------|
| Fast response | No I/O, pure in-memory | ✅ PASS |
| No side effects | None | ✅ PASS |
| Liveness-appropriate | Minimal, correct | ✅ PASS |

### 2.2 GET /health (Detailed)

| Aspect | Finding | Status |
|--------|---------|--------|
| DB connectivity | `SELECT 1` via pool | ✅ PASS |
| Ollama connectivity | **Not checked** | ❌ FAIL |
| Model availability | Checks `_cached_model is not None` | ⚠️ PARTIAL |
| Side effects | **Calls `cleanup_expired_sessions()` on every request** | ❌ FAIL |
| HTTP 503 on degradation | Returns 200 "degraded" | ❌ FAIL |
| Auth-protected | No — fully unauthenticated | ⚠️ WARN |

### 2.3 GET /model/info

| Aspect | Finding | Status |
|--------|---------|--------|
| Returns model metadata | From `model_metadata.json` | ✅ PASS |
| Auth-protected | No | ⚠️ WARN |
| Staleness check | No | ❌ FAIL |

### 2.4 GET /admin/config

| Aspect | Finding | Status |
|--------|---------|--------|
| Auth-protected | Yes — requires session | ✅ PASS |
| Leaks secrets | `ollama_host` exposes internal URL | ⚠️ WARN |
| Exposes DB state | `mysql_connected` boolean | ⚠️ WARN |

---

## 3. Frontend Observability

### 3.1 Error Feedback Summary

| File | Total Catch Blocks | Show User Feedback | Silent/Empty | Percentage |
|------|-------------------|-------------------|--------------|------------|
| auth.html | 3 | 2 | 1 | 67% |
| dashboard.html | 12 | 4 | 8 | 33% |
| calibrate.html | 6 | 2 | 4 | 33% |
| devices.html | 7 | 1 | 6 | **14%** |
| guardian_auth.html | 3 | 2 | 1 | 67% |
| guardian_dashboard.html | 3 | 1 | 2 | 33% |
| guardian_people.html | 5 | 2 | 3 | 40% |
| guardian_person.html | 3 | 1 | 2 | 33% |
| **TOTAL** | **42** | **15** | **27** | **36%** |

### 3.2 Polling Health

| File | Pollers | With Backoff | With Timeout | Server-Down Behavior |
|------|---------|-------------|-------------|---------------------|
| dashboard.html | 4 (1s, 2s, 5s, 5s) | 0 | 1 | UI shows "Server Offline" |
| calibrate.html | 2 (2s, 1s recording) | 0 | 0 | Footer "Server unreachable" |
| devices.html | 2 (5s, 5s) | 0 | 0 | Silent — page stuck |
| guardian_people.html | 1 (5s) | 0 | 0 | Silent — page stuck |
| guardian_person.html | 1 (5s) | 0 | 0 | Silent — page stuck |
| guardian_dashboard.html | 1 (1.5s) | 0 | 0 | Silent — stale data |
| **TOTAL** | **11** | **0 (0%)** | **1 (9%)** | — |

**Critical:** 11 polling intervals with zero backoff. When server is down, dashboard.html fires 4 requests/second indefinitely.

### 3.3 Connection Status Indicators

| Indicator | Present? | Files |
|-----------|----------|-------|
| Server connection pill | ✅ | dashboard.html, guardian_dashboard.html |
| Device online/offline dot | ✅ | devices.html, guardian_person.html |
| EEG signal quality | ✅ | dashboard.html, guardian_dashboard.html |
| "Server Unreachable" banner | ❌ | None |
| Loading spinners | ❌ | Only dashboard.html (partial) |
| Toast/notification system | ❌ | None |
| Connection-lost overlay | ❌ | None |

### 3.4 Alert() Usage (Bad UX)

| File | Line | Context |
|------|------|---------|
| guardian_dashboard.html | 1112 | 403 access denied |
| guardian_people.html | 304 | Search user not found |
| guardian_people.html | 352 | Already connected |
| guardian_people.html | 356 | Request pending |
| guardian_people.html | 359 | Request rejected |

---

## 4. Request Tracing

| Aspect | Finding | Status |
|--------|---------|--------|
| Request ID header | Not implemented | ❌ FAIL |
| Correlation IDs | Not implemented | ❌ FAIL |
| User ID in logs | Not in log format | ❌ FAIL |
| Client IP in logs | Not in log format | ❌ FAIL |
| HTTP method/path in logs | Not in log format | ❌ FAIL |
| Log middleware | Not implemented | ❌ FAIL |

**Score: 0%** — No request tracing capability exists.

---

## 5. Metrics & Monitoring

| Metric | Available? | Endpoint |
|--------|-----------|----------|
| Request count | ❌ | — |
| Request latency | ❌ | — |
| Error rate | ❌ | — |
| Active sessions | ✅ | `/health` |
| DB pool stats | ❌ | — |
| Model accuracy | ✅ | `/model/info` (static) |
| CSV row count | ❌ | — |
| Rate limit hits | ❌ (logged only) | — |
| LLM call latency | ❌ | — |
| Memory usage | ❌ | — |
| Uptime | ✅ | `/health` |
| Data age | ✅ | `/health` |

**Score: 20%** — Only 3/15 metrics available. No Prometheus endpoint.

---

## 6. Summary Scorecard

| Category | Score | Key Issues |
|----------|-------|------------|
| Logging Format | 40% | Text format, no structured JSON, no request context |
| Log Coverage | 50% | 30 calls but missing security events |
| Error Stack Traces | 23% | 10/13 errors missing `exc_info=True` |
| Security Logging | 0% | No failed login, rate limit, or access denial logging |
| Health Endpoints | 60% | /healthz good, /health has side effects + no 503 |
| Request Tracing | 0% | No request IDs, no correlation |
| Metrics | 20% | No Prometheus, no latency, no error rate |
| Frontend Error Feedback | 36% | 27/42 catch blocks silent |
| Frontend Polling | 0% | 11 pollers, 0 backoff, 1 timeout |
| Connection Status | 40% | Partial server/device indicators, no toast system |
| **Overall** | **36%** | **F** |

---

## 7. Recommendations (Priority Order)

### P0 — Security Observability (Must Fix)

1. **Log failed logins** with username + IP at WARNING level
2. **Log rate-limit denials** with IP at WARNING level
3. **Log guardian request lifecycle** (sent/accepted/rejected) at INFO level
4. **Log guardian data access** at INFO level

### P1 — Debuggability (High Priority)

5. **Add `exc_info=True`** to all 10 error logs missing stack traces
6. **Remove `cleanup_expired_sessions()`** from `/health` endpoint
7. **Return HTTP 503** when DB is down in `/health`
8. **Add Ollama connectivity check** to `/health`

### P2 — Frontend Observability (High Priority)

9. **Add exponential backoff** to all 11 polling intervals
10. **Add global toast/notification system** for error feedback
11. **Fix 27 silent catch blocks** — at minimum show subtle error state
12. **Add "Server Unreachable" persistent banner** on connection failure

### P3 — Structured Observability (Medium Priority)

13. **Switch to structured JSON logging** for machine parsing
14. **Add request middleware** with `request_id`, `client_ip`, `method`, `path`
15. **Add log rotation** via `RotatingFileHandler`
16. **Add Prometheus `/metrics` endpoint**

### P4 — Nice to Have

17. Add loading spinners to devices/people/person pages
18. Replace `alert()` calls with styled modals
19. Add "last successful update" timestamps
20. Add connection-lost overlay after 3 consecutive failures

---

*Report generated by 360° observability analysis across 8 test categories.*
