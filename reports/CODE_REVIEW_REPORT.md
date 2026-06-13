# NeuroSense EEG — Code Review Report

**Date:** 2026-06-12  
**Project:** NeuroSense EEG — Brain-computer interface with emotion recognition and brain-auth  
**Files Reviewed:** server.py, dashboard.html, auth.html, calibrate.html, train.py, record_baseline.py, requirements.txt, firmware/NeuroSense_EEG/NeuroSense_EEG.ino

---

## Table of Contents

1. [Executive Summary](#executive-summary)
2. [Critical Issues](#critical-issues)
3. [server.py — Detailed Findings](#serverpy)
4. [dashboard.html — Detailed Findings](#dashboardhtml)
5. [auth.html — Detailed Findings](#authhtml)
6. [calibrate.html — Detailed Findings](#calibratehtml)
7. [train.py — Detailed Findings](#trainpy)
8. [record_baseline.py — Detailed Findings](#record_baselinepy)
9. [requirements.txt — Issues](#requirementstxt)
10. [ESP32 Firmware — Detailed Findings](#esp32-firmware)
11. [Architecture Issues](#architecture-issues)
12. [Recommendations Roadmap](#recommendations-roadmap)

---

## Executive Summary

The project is a working EEG brain-computer interface with emotion recognition and brain-based authentication. The core functionality works, but the codebase has significant security, reliability, and code quality issues that need addressing before any production or public deployment.

**Overall Score: 5/10** — Functional prototype, not production-ready.

| Category | Score | Notes |
|----------|-------|-------|
| Security | 2/10 | Hardcoded secrets, no auth on data endpoints, XSS vectors |
| Reliability | 4/10 | Race conditions, no error handling, no reconnection logic |
| Code Quality | 5/10 | Monolithic, global state, no tests |
| Performance | 6/10 | Model reload per request, blocking I/O, 60fps canvas waste |
| Accessibility | 3/10 | No ARIA, no keyboard navigation, no focus management |
| UX | 6/10 | Good visual design, poor error/loading states |

---

## Critical Issues

| # | Severity | File | Line(s) | Issue |
|---|----------|------|---------|-------|
| 1 | **CRITICAL** | server.py | 34 | Hardcoded master key `MASTER_KEY = "Infra2026"` in source code |
| 2 | **CRITICAL** | server.py | 177 | Pickle deserialization via `joblib.load` — RCE vector if `models/` is writable |
| 3 | **CRITICAL** | server.py | 378 | No authentication on `/data` endpoint — any device can inject EEG data |
| 4 | **CRITICAL** | train.py | 40 | Missing `synthetic_data.py` module — `from synthetic_data import generate_synthetic_data` will crash |
| 5 | **CRITICAL** | requirements.txt | — | Missing `xgboost` dependency — `train.py` will fail on fresh install |
| 6 | **CRITICAL** | firmware | 21-23 | Hardcoded WiFi credentials (`"padmesh12"`) and server IP in source |
| 7 | **HIGH** | server.py | 19-24 | Wildcard CORS (`allow_origins=["*"]`) — any website can make requests |
| 8 | **HIGH** | server.py | 40-67 | All mutable globals unprotected by locks — race conditions under concurrent access |
| 9 | **HIGH** | server.py | 394-395 | Model reloaded from disk on every `/data` POST request |
| 10 | **HIGH** | auth.html | 515, 576 | Session token set via JS-accessible cookie (no `HttpOnly` flag) |
| 11 | **HIGH** | auth.html | 596-613 | `innerHTML` XSS — server-controlled strings interpolated unsanitized |
| 12 | **HIGH** | dashboard.html | 1062-1076 | `innerHTML` XSS — `entry.emotion` from server injected into DOM |
| 13 | **HIGH** | firmware | 138 | `delay(5)` in main loop blocks sampling — drops EEG samples at 256Hz |
| 14 | **HIGH** | firmware | 72-79 | String concatenation JSON builds cause ESP32 heap fragmentation |

---

## server.py

### Security

| # | Severity | Line(s) | Issue | Fix |
|---|----------|---------|-------|-----|
| S1 | CRITICAL | 34 | `MASTER_KEY = "Infra2026"` hardcoded | Use `os.environ["MASTER_KEY"]` with startup validation |
| S2 | CRITICAL | 177 | `joblib.load(model_path)` uses pickle — RCE if attacker can write to `models/` | Validate model checksum before loading, or use ONNX format |
| S3 | CRITICAL | 378 | `/data` endpoint has no auth — any device on network can inject data | Add API key or JWT token validation |
| S4 | HIGH | 19-24 | Wildcard CORS: `allow_origins=["*"]` | Restrict to known origins (e.g., `http://localhost:8000`) |
| S5 | HIGH | 279-286 | No rate limiting on master key verification | Add rate limiting or lockout after N failures |
| S6 | MEDIUM | 301 | Cookie deleted without `HttpOnly`, `Secure`, `SameSite` flags | Set proper cookie flags on all cookie operations |
| S7 | MEDIUM | — | No CSRF protection on POST endpoints | Add CSRF tokens or use `SameSite=Strict` cookies |
| S8 | MEDIUM | — | No request size limit on `EEGPayload.samples` | Add `max_length` constraint to prevent OOM |

### Error Handling

| # | Severity | Line(s) | Issue | Fix |
|---|----------|---------|-------|-----|
| E1 | HIGH | 421-424 | Bare `except Exception` swallows all errors silently | Use `logging.exception()`, return error to client |
| E2 | HIGH | 449-463 | No try/except on CSV file write — disk full crashes server | Wrap in try/except, handle IOError |
| E3 | MEDIUM | 281 | No JSON decode error handling on `request.json()` | Use Pydantic model for request body |
| E4 | MEDIUM | 201-205 | `load_baseline()` no error handling for corrupted JSON | Wrap in try/except, return default on corruption |
| E5 | MEDIUM | 172-180 | `load_model()` no error handling for corrupted pickle | Wrap in try/except, log and return None |
| E6 | MEDIUM | 488-494 | `/status` reads entire CSV with no malformed row handling | Add row validation |

### Performance

| # | Severity | Line(s) | Issue | Fix |
|---|----------|---------|-------|-----|
| P1 | HIGH | 394-395 | Model reloaded from disk on every `/data` request | Load once at startup, cache in global |
| P2 | MEDIUM | 488-494 | Entire CSV read on every `/status` request | Maintain counts in memory, increment on write |
| P3 | MEDIUM | 449-463 | Blocking file I/O in async handler | Use `aiofiles` or `asyncio.to_thread()` |
| P4 | LOW | 397 | `import pandas` inside function — lazy import on every call | Move to top of file |

### Code Quality

| # | Severity | Line(s) | Issue | Fix |
|---|----------|---------|-------|-----|
| Q1 | MEDIUM | 83-87 | Dead code: `bandpower()` function defined but never called | Remove |
| Q2 | LOW | 3 | Unused import: `HTMLResponse` | Remove |
| Q3 | MEDIUM | — | Magic numbers: `5`, `0.10`, `0.5`, `2000`, `100`, `0.1`, `3` | Extract to named constants |
| Q4 | MEDIUM | — | Inconsistent error response formats across endpoints | Standardize error envelope |
| Q5 | LOW | — | Missing type hints on most functions | Add return type hints |
| Q6 | LOW | — | Inconsistent endpoint naming (`/auth/master-key` vs `/set_label/{emotion}`) | Standardize to `/api/v1/...` |

### Race Conditions

| # | Severity | Line(s) | Issue | Fix |
|---|----------|---------|-------|-----|
| R1 | HIGH | 255-257, 383-384 | `auth_samples_buffer` race between `/data` and `/auth/verify` | Use `asyncio.Lock` |
| R2 | HIGH | 428-434 | `recent_history` concurrent insert/slice | Use `asyncio.Lock` |
| R3 | MEDIUM | 449-451 | CSV header write race on new file | Use file lock or append-mode check |
| R4 | MEDIUM | 479-481 | `VALID_LABELS` check-then-append not atomic | Use `asyncio.Lock` |

### Missing Features

| # | Issue |
|---|-------|
| F1 | No session expiration — sessions live forever in memory |
| F2 | No data retention policy — CSV grows unbounded |
| F3 | No logging framework — uses `print()` only |
| F4 | No health check endpoint (`/health` or `/ready`) |
| F5 | No graceful shutdown handler |
| F6 | No HTTPS enforcement |
| F7 | Inconsistent sampling rates: `SAMPLING_RATE = 256` vs `AUTH_FS = 250.0` |
| F8 | No input validation on EEG sample values (negative, >4095) |

---

## dashboard.html

### Security

| # | Severity | Line(s) | Issue | Fix |
|---|----------|---------|-------|-----|
| D-S1 | HIGH | 1062-1076 | `innerHTML` XSS — `entry.emotion` from server injected without sanitization | Use `textContent` or sanitize |
| D-S2 | MEDIUM | 838 | Hardcoded `http://localhost:8000` fallback | Use relative URLs |
| D-S3 | MEDIUM | 857 | Cookie deletion missing `Secure`/`SameSite` flags | Match original cookie attributes |
| D-S4 | LOW | — | No CSRF protection on logout | Add CSRF token |

### Performance

| # | Severity | Line(s) | Issue | Fix |
|---|----------|---------|-------|-----|
| D-P1 | HIGH | 1017 | `waveData.push(...samples)` — stack overflow risk on large arrays | Use `for...of` push or `Array.prototype.push.apply` |
| D-P2 | HIGH | 1019-1020 | `Math.min(...samples)` / `Math.max(...samples)` — stack overflow risk | Use loop-based min/max |
| D-P3 | MEDIUM | 877 | `resizeCanvas` has no debounce — fires 60+ times/sec on resize | Debounce or use `ResizeObserver` |
| D-P4 | MEDIUM | 913-958 | `requestAnimationFrame` runs unconditionally even when tab hidden | Pause when `document.hidden` |
| D-P5 | MEDIUM | 1062-1076 | `innerHTML` cleared and rebuilt every 1s poll cycle — DOM thrashing | Use diff-based updates |
| D-P6 | LOW | 964-1134 | `getElementById` called in hot paths without caching | Cache all DOM references at init |

### JavaScript Quality

| # | Severity | Line(s) | Issue | Fix |
|---|----------|---------|-------|-----|
| D-J1 | MEDIUM | 838-1152 | All functions/variables in global scope | Wrap in IIFE or module |
| D-J2 | MEDIUM | 1112, 1147 | Two independent poll intervals (`fetchLatest` 1s, `fetchStatus` 2s) — wasteful | Merge into single loop |
| D-J3 | LOW | 1112, 1147 | `setInterval` without cleanup or backoff | Add exponential backoff on failure |
| D-J4 | LOW | 876 | `resizeCanvas` called before DOM fully laid out | Wrap in `DOMContentLoaded` |

### Error Handling

| # | Severity | Line(s) | Issue | Fix |
|---|----------|---------|-------|-----|
| D-E1 | MEDIUM | 852-854 | Auth check `.catch(() => {})` silently redirects — no user feedback | Show error message |
| D-E2 | MEDIUM | 1085-1108 | `fetchLatest` catch continues polling with no backoff | Implement exponential backoff |
| D-E3 | LOW | 1123-1125 | `setLabel` swallows errors silently | Show error toast |

### Accessibility

| # | Severity | Line(s) | Issue | Fix |
|---|----------|---------|-------|-----|
| D-A1 | HIGH | 678 | Canvas has no `role`, `aria-label`, or fallback content | Add `role="img" aria-label="..."` |
| D-A2 | HIGH | 744-773 | Band power bars have no `role="progressbar"` or ARIA attributes | Add `role="progressbar" aria-valuenow="..."` |
| D-A3 | MEDIUM | 724-726 | History list uses `<div>` instead of `<ul>`/`<li>` | Use semantic list elements |
| D-A4 | LOW | — | No `:focus-visible` styles for keyboard navigation | Add focus outlines |
| D-A5 | LOW | — | No skip navigation link | Add skip-to-content |

### UX

| # | Severity | Line(s) | Issue | Fix |
|---|----------|---------|-------|-----|
| D-U1 | MEDIUM | — | No loading state on initial load — shows "Offline" briefly | Show "Connecting..." during auth check |
| D-U2 | MEDIUM | 813-816 | Button clicks have no loading/disabled state | Disable button during fetch |
| D-U3 | LOW | 640 | Logout has no confirmation | Add `confirm()` dialog |
| D-U4 | LOW | 1151 | Calibrate opens in same tab — loses live EEG view | Open in new tab |
| D-U5 | LOW | — | Confidence shows "0%" when disconnected — misleading | Show "N/A" or "--" |

---

## auth.html

### Security

| # | Severity | Line(s) | Issue | Fix |
|---|----------|---------|-------|-----|
| A-S1 | HIGH | 515, 576 | Session token set via `document.cookie` — no `HttpOnly` flag | Server should set cookie via `Set-Cookie` header |
| A-S2 | HIGH | 596-613 | `innerHTML` XSS — server strings (`data.error`, `data.alpha_diff`) injected unsanitized | Use `textContent` |
| A-S3 | MEDIUM | — | No CSRF protection on POST endpoints | Add CSRF tokens |
| A-S4 | MEDIUM | 443 | `SERVER_URL` fallback to `http://localhost:8000` | Use relative URLs |

### Error Handling

| # | Severity | Line(s) | Issue | Fix |
|---|----------|---------|-------|-----|
| A-E1 | MEDIUM | 448, 460, 512, 573 | No HTTP status code checking before `.json()` | Check `r.ok` before parsing |
| A-E2 | MEDIUM | 452 | Auth status check `.catch(() => {})` — silent failure | Show "Cannot reach server" message |
| A-E3 | LOW | 470, 527, 585 | Catch blocks don't log errors | Add `console.error(err)` |
| A-E4 | LOW | — | No timeout on fetch requests — infinite spinners possible | Use `AbortController` with timeout |

### Accessibility

| # | Severity | Line(s) | Issue | Fix |
|---|----------|---------|-------|-----|
| A-A1 | HIGH | 596-625 | No `role="alert"` on dynamic status messages | Add `role="alert"` or `aria-live` |
| A-A2 | MEDIUM | 428 | Missing `<label>` for master key input | Add `<label for="master-key-input">` |
| A-A3 | MEDIUM | 396-410 | Countdown timer not announced to screen readers | Add `aria-live="polite"` to countdown |
| A-A4 | LOW | 331-338 | Spinner has no accessible indication | Add `role="status"` and hidden text |
| A-A5 | LOW | — | No `:focus-visible` styles | Add focus outlines |

### UX

| # | Severity | Line(s) | Issue | Fix |
|---|----------|---------|-------|-----|
| A-U1 | MEDIUM | — | No loading state during initial auth check | Show loading skeleton |
| A-U2 | MEDIUM | 457, 467, 565, 582 | Button text replaced with spinner — causes layout shift | Use CSS class toggle |
| A-U3 | LOW | 533-552 vs 580-582 | Error dismissal timing inconsistent (3s brain auth vs persistent master key) | Make consistent |
| A-U4 | LOW | 428 | No password visibility toggle for master key input | Add show/hide button |
| A-U5 | LOW | 517, 578 | Inconsistent redirect timing (1500ms vs 1200ms) | Use consistent delay |

---

## calibrate.html

### Security

| # | Severity | Line(s) | Issue | Fix |
|---|----------|---------|-------|-----|
| C-S1 | MEDIUM | — | No CSRF protection on POST endpoints | Add CSRF tokens |
| C-S2 | LOW | 564, 616 | `innerHTML` with hardcoded TIERS — safe now but fragile if TIERS becomes server-driven | Use `textContent` for dynamic content |

### Performance

| # | Severity | Line(s) | Issue | Fix |
|---|----------|---------|-------|-----|
| C-P1 | MEDIUM | 671 | Full DOM rebuild every 2s via `renderUI` — causes flicker and scroll reset | Use targeted DOM updates |
| C-P2 | LOW | 671 | `setInterval(fetchStatus, 2000)` never stops | Add visibility change listener |

### JavaScript Quality

| # | Severity | Line(s) | Issue | Fix |
|---|----------|---------|-------|-----|
| C-J1 | MEDIUM | 486-676 | All functions/variables in global scope | Wrap in IIFE |
| C-J2 | MEDIUM | 619 | No guard against double-recording — `startRecording` can be called while recording | Add `if (currentRecording) return;` |
| C-J3 | LOW | 525-530 | `logout` function defined but never called — dead code | Remove |
| C-J4 | LOW | 307-315 | Unused `.btn-stop` CSS class | Remove |

### Error Handling

| # | Severity | Line(s) | Issue | Fix |
|---|----------|---------|-------|-----|
| C-E1 | MEDIUM | 534, 621, 641, 656 | No HTTP status code checking on fetches | Check `r.ok` before parsing |
| C-E2 | LOW | 538, 645, 656 | Silent `catch` blocks — errors swallowed | Log errors, show user feedback |
| C-E3 | LOW | 656-657 | `stopRecording` catch is empty — server may retain old label | Show error to user |

### Accessibility

| # | Severity | Line(s) | Issue | Fix |
|---|----------|---------|-------|-----|
| C-A1 | HIGH | 471-480 | Recording overlay has no keyboard focus trap | Implement focus trap |
| C-A2 | HIGH | 599-601 | Progress bars have no `role="progressbar"` or ARIA attributes | Add `role="progressbar" aria-valuenow="..."` |
| C-A3 | MEDIUM | 477 | Sample count not in `aria-live` region | Add `aria-live="polite"` |
| C-A4 | LOW | — | No `:focus-visible` styles | Add focus outlines |
| C-A5 | LOW | — | No skip navigation link | Add skip-to-content |

### UX

| # | Severity | Line(s) | Issue | Fix |
|---|----------|---------|-------|-----|
| C-U1 | MEDIUM | — | No loading state on initial load | Add skeleton/spinner |
| C-U2 | LOW | — | No success feedback after stopping recording | Show "Recording saved" toast |
| C-U3 | LOW | — | No maximum recording duration | Add auto-stop after 5 minutes |
| C-U4 | LOW | — | Timer doesn't pause if server becomes unreachable | Check connection in timer |

---

## train.py

| # | Severity | Line(s) | Issue | Fix |
|---|----------|---------|-------|-----|
| T1 | CRITICAL | 40 | `from synthetic_data import generate_synthetic_data` — module doesn't exist | Create `synthetic_data.py` or remove import |
| T2 | HIGH | 46-50, 85-87, 104-106 | Silent zero-filling of missing feature columns masks data corruption | Log warnings, raise on critical missing columns |
| T3 | HIGH | 247 | Model overwritten without versioning — no rollback | Add timestamp/version to filename |
| T4 | MEDIUM | 30-31 | Division-by-zero risk in `alpha_beta_ratio` (beta + 0.1 epsilon) | Use `np.where` or `.replace([np.inf, -np.inf], 0)` |
| T5 | MEDIUM | 75-83 | No `signal_quality` in personal data rename mapping | Add mapping or handle explicitly |
| T6 | MEDIUM | 108-109, 168, 174 | Inconsistent emotion label filtering across data sources | Centralize valid labels in a constant |
| T7 | MEDIUM | 173-179 | No test for empty `df_combined` — crashes on empty data | Add `if df_combined.empty` check |
| T8 | LOW | 189, 202, 215, 228 | Hardcoded `random_state=42` — no CLI override | Accept as CLI argument |
| T9 | LOW | — | No feature scaling/normalization | Document assumption or add optional scaling |

---

## record_baseline.py

| # | Severity | Line(s) | Issue | Fix |
|---|----------|---------|-------|-----|
| B1 | MEDIUM | 62 | No error handling for JSON parsing of server response | Wrap in try/except |
| B2 | MEDIUM | 68-75 | No validation of response fields — `KeyError` on missing keys | Use `.get()` with defaults |
| B3 | MEDIUM | 46-50 | No cleanup on Ctrl+C — server left in "collecting" state | Add `try/except KeyboardInterrupt` |
| B4 | LOW | 71 | Hardcoded `tolerance: 0.30` — not configurable | Add `--tolerance` argument |
| B5 | LOW | 73 | Hardcoded `user: "default"` — no multi-user support | Add `--user` argument |
| B6 | LOW | 77-78 | Baseline file written without atomic write | Write to temp file then `os.replace()` |
| B7 | LOW | 16 | No `--server` argument — hardcoded URL | Accept via `argparse` |

---

## requirements.txt

| # | Severity | Issue | Fix |
|---|----------|-------|-----|
| R1 | CRITICAL | Missing `xgboost` — `train.py` will fail on fresh install | Add `xgboost>=1.7.0` |
| R2 | MEDIUM | No upper version bounds — breaking releases can silently break code | Use `>=X,<Y` specifiers |
| R3 | LOW | No pinned versions for reproducibility | Generate lock file or use `pip-compile` |
| R4 | LOW | No dev/test dependencies | Add `requirements-dev.txt` |

---

## ESP32 Firmware

### Security

| # | Severity | Line(s) | Issue | Fix |
|---|----------|---------|-------|-----|
| F-S1 | CRITICAL | 21-23 | Hardcoded WiFi credentials (`"padmesh12"`) and server IP in source | Use `#ifdef` build config or SPIFFS/NVS |
| F-S2 | HIGH | 67, server.py:378 | No authentication on `/data` endpoint | Add API key in HTTP header |
| F-S3 | HIGH | 23 | No HTTPS — plaintext HTTP for all EEG data | Use `WiFiClientSecure` with cert pinning |

### Reliability

| # | Severity | Line(s) | Issue | Fix |
|---|----------|---------|-------|-----|
| F-R1 | HIGH | 138 | `delay(5)` blocks main loop — drops samples at 256Hz | Use non-blocking `millis()` timing |
| F-R2 | HIGH | 72-79 | String concatenation JSON builds cause heap fragmentation | Use `snprintf` with pre-allocated `char` buffer |
| F-R3 | MEDIUM | 112-118 | No WiFi reconnection backoff — tight reconnect loop | Add exponential backoff (30s wait) |
| F-R4 | MEDIUM | 133-144 | No sample loss recovery — failed batches are discarded | Retry failed batches or use ring buffer |
| F-R5 | LOW | — | No watchdog timer — hangs forever if loop blocks | Enable ESP32 task watchdog |

### Code Quality

| # | Severity | Line(s) | Issue | Fix |
|---|----------|---------|-------|-----|
| F-Q1 | MEDIUM | 78 | `millis()` timestamps not synced to wall clock | Use NTP time sync |
| F-Q2 | LOW | 27 | `BATCH_SIZE = 256` — 1 full second of data lost per failed request | Reduce batch size or add retry |
| F-Q3 | LOW | 126 | No ADC input validation — no stuck/broken electrode detection | Add basic sanity checks |

---

## Architecture Issues

### 1. No Separation of Concerns
`server.py` is a monolithic 500-line file handling: signal processing, ML inference, auth, session management, file I/O, and route definitions. Should be split into modules.

### 2. File-Based Storage with No ACID Guarantees
CSV for data, JSON for baselines, pickle for models — all prone to corruption on concurrent access or crash. Consider SQLite for structured data.

### 3. No Real-Time Push
Dashboard polls `/latest` every 1 second. WebSocket or SSE would be more efficient and provide true real-time updates.

### 4. No API Versioning
All routes at root (`/data`, `/status`, `/latest`). No `/api/v1/` prefix. Breaking changes will affect all clients.

### 5. Inconsistent Sampling Rates
Main processing: `SAMPLING_RATE = 256`. Auth processing: `AUTH_FS = 250.0`. Different rates for the same physical system — likely a bug.

### 6. No Graceful Shutdown
No handler to persist state or clean up resources on shutdown.

### 7. No Structured Logging
Uses `print()` only. No log levels, no rotation, no structured output.

---

## Recommendations Roadmap

### Phase 1: Security (Immediate)
1. Move `MASTER_KEY` to environment variable
2. Move WiFi credentials to build config or NVS
3. Add authentication to `/data` endpoint
4. Set `HttpOnly` flag on session cookies (server-side `Set-Cookie`)
5. Sanitize all `innerHTML` usage — use `textContent`
6. Restrict CORS to known origins
7. Add `xgboost` to `requirements.txt`

### Phase 2: Reliability (Next Sprint)
1. Add `asyncio.Lock` to all mutable globals
2. Cache model in memory instead of reloading per request
3. Add error handling to all file I/O operations
4. Add WiFi reconnection backoff in firmware
5. Use `snprintf` instead of String concatenation in firmware
6. Add non-blocking timing in firmware main loop

### Phase 3: Code Quality (Short Term)
1. Split `server.py` into modules (routes, signal processing, auth, storage)
2. Add type hints to all functions
3. Extract magic numbers to named constants
4. Add `requirements-dev.txt` with test/lint dependencies
5. Add basic unit tests for signal processing and auth logic
6. Update README.md with current architecture

### Phase 4: UX & Accessibility (Medium Term)
1. Add ARIA labels to canvas, progress bars, and dynamic content
2. Add `:focus-visible` styles for keyboard navigation
3. Add loading states for all async operations
4. Add error toasts/notifications for user feedback
5. Add exponential backoff on failed polls
6. Merge duplicate poll intervals

### Phase 5: Architecture (Long Term)
1. Replace CSV with SQLite
2. Add WebSocket for real-time data push
3. Add API versioning (`/api/v1/`)
4. Add session expiration and cleanup
5. Add data retention policy
6. Add structured logging with log levels
7. Add HTTPS support
