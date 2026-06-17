# NeuroSense EEG — Code Review Report

> **Note:** This is the historical code review report. For the current comprehensive project report, see [PROJECT_REPORT.md](PROJECT_REPORT.md).

**Date:** 2026-06-17
**Project:** NeuroSense EEG — Brain-computer interface with MySQL auth, emotion recognition, and voice assistant
**Files Reviewed:** server.py (828L), dashboard.html (1586L), auth.html (436L), calibrate.html (1038L), train.py (232L), requirements.txt (16L), init_db.sql (12L), .env (20L), firmware/NeuroSense_EEG/NeuroSense_EEG.ino

---

## Table of Contents

1. [Executive Summary](#executive-summary)
2. [What Changed Since Last Review](#changelog)
3. [Critical Issues](#critical-issues)
4. [server.py — Detailed Findings](#serverpy)
5. [dashboard.html — Detailed Findings](#dashboardhtml)
6. [auth.html — Detailed Findings](#authhtml)
7. [calibrate.html — Detailed Findings](#calibratehtml)
8. [train.py — Detailed Findings](#trainpy)
9. [Configuration & Deployment](#configuration)
10. [ESP32 Firmware](#esp32-firmware)
11. [Recommendations Roadmap](#roadmap)

---

## Executive Summary

Major overhaul since last review (2026-06-12). Brain-auth removed, MySQL auth added, voice assistant integrated, security hardened with CORS/cookies/rate-limiting/logging. The project is significantly more production-ready but has several issues remaining.

**Overall Score: 7/10** — Solid prototype, near production-ready with targeted fixes.

| Category | Previous | Current | Notes |
|----------|----------|---------|-------|
| Security | 2/10 | **7/10** | MySQL auth, bcrypt, CORS, cookie flags, rate limiting. Label injection and missing `secure` flag remain. |
| Reliability | 4/10 | **6/10** | MySQL pool, model caching, error logging. Sync training blocks event loop. |
| Code Quality | 5/10 | **7/10** | Clean structure, Pydantic models, structured logging. Global state still mutable. |
| Performance | 6/10 | **6/10** | Model caching improved. Training blocks server. 60fps canvas wasteful. |
| Accessibility | 3/10 | **4/10** | Improved form UX. Still no ARIA on dashboard widgets. |
| UX | 6/10 | **8/10** | Auth pages polished, calibrate has quality feedback, voice assistant widget. |

---

## What Changed Since Last Review

### Fixed (from previous review)
- **Hardcoded master key removed** — Replaced with MySQL auth + bcrypt password hashing
- **Wildcard CORS fixed** — Configurable via `CORS_ORIGINS` env var, defaults to `localhost:8000`
- **Cookie flags added** — `httponly=True`, `samesite="strict"` on all cookie operations
- **Rate limiting added** — Per-IP sliding window on auth endpoints (5/min signup, 10/min login)
- **Model caching** — In-memory cache with invalidation on retrain (was reloading from disk every `/data` request)
- **XSS vectors reduced** — Dashboard history uses `textContent`/`createTextNode` (safe patterns)
- **Structured logging** — Replaces bare `print()` calls
- **`xgboost` added to requirements** — Was missing, would crash training
- **Missing imports fixed** — No more `synthetic_data` import crash
- **Baseline recording deleted** — `record_baseline.py` and `brain-auth/` removed
- **Session TTL** — Configurable via `SESSION_TTL_HOURS` env var
- **Health check** — `GET /health` for monitoring

### New Since Last Review
- MySQL-based user authentication (signup/login/logout/status)
- Voice assistant with Ollama (local) + Groq (cloud) LLM providers
- Piper TTS + Browser SpeechSynthesis fallback
- Browser Speech API for voice input
- Real-time signal quality feedback in calibrate.html
- `init_db.sql` for database schema
- `.env` / `.env.example` for configuration

---

## Critical Issues

| # | Severity | File | Line(s) | Issue | Status |
|---|----------|------|---------|-------|--------|
| 1 | **CRITICAL** | server.py | 589–596 | Unauthenticated label injection — arbitrary labels appended to global `VALID_LABELS` | **NEW** |
| 2 | **CRITICAL** | server.py | 620–657 | Synchronous `train.train_model()` blocks async event loop for 10-30s | **NEW** |
| 3 | **CRITICAL** | server.py | 353, 395 | Session cookie missing `secure` flag — sent over plaintext HTTP | **NEW** |
| 4 | **CRITICAL** | dashboard.html | 1114 | JS cannot delete `httponly` cookie — logout dead code | **NEW** |
| 5 | **HIGH** | server.py | 104 | Rate limit store (`rate_limit_store`) unbounded — memory leak over time | **NEW** |
| 6 | **HIGH** | server.py | 487–488 | `model_post_init` validator may not run in Pydantic v2 (deprecated pattern) | **NEW** |
| 7 | **HIGH** | calibrate.html | 892 | `innerHTML` with instruction string — dangerous pattern if instructions ever come from user data | **NEW** |
| 8 | **HIGH** | train.py | 107 | Only trains on 2 of 6 calibrated classes (Relaxed, Focused) — 4 classes wasted | **NEW** |
| 9 | **HIGH** | firmware | 21–23 | Hardcoded WiFi credentials and server IP in source code | **OPEN** |
| 10 | **HIGH** | server.py | 119–136 | MySQL connection failure doesn't prevent startup — auth endpoints fail silently | **NEW** |

---

## server.py

### Security

| # | Severity | Line(s) | Issue | Recommendation |
|---|----------|---------|-------|----------------|
| S1 | **CRITICAL** | 589–596 | `/set_label/{emotion}` is unauthenticated. Any caller can append arbitrary strings to `VALID_LABELS` by POSTing unknown labels. This is a global state pollution vector. | Add authentication check. Use a `set` instead of a list. Validate against a fixed enum. |
| S2 | **CRITICAL** | 353, 395 | Cookie sets `httponly=True`, `samesite="strict"` but NOT `secure=True`. On HTTPS, the cookie will also be sent over plaintext HTTP. | Add `secure=True` when running behind HTTPS (use env var `COOKIE_SECURE=true`). |
| S3 | HIGH | 104 | `rate_limit_store = defaultdict(list)` — keys (IPs) are never evicted. An attacker sending requests from many unique IPs (e.g., behind NAT or using proxies) will grow this dict indefinitely. | Add periodic cleanup (e.g., remove IPs with no timestamps in last `window` seconds). Or use `cachetools.TTLCache`. |
| S4 | HIGH | 46 | `allow_headers=["*"]` in CORS — overly permissive. | Restrict to `["Content-Type", "Authorization"]` or similar. |
| S5 | HIGH | 828 | `host="0.0.0.0"` binds to all network interfaces. Fine for dev, dangerous in production. | Add `DEBUG` env var guard, or document production deployment behind reverse proxy. |
| S6 | MODERATE | 591–593 | `global VALID_LABELS` — module-level list mutated at runtime via `.append()`. This is a side-effect that persists across requests. | Use a `set` or frozen collection. Validate against an enum defined once. |

### Reliability

| # | Severity | Line(s) | Issue | Recommendation |
|---|----------|---------|-------|----------------|
| R1 | **CRITICAL** | 620–657 | `train.train_model()` is a synchronous CPU-bound call inside an `async def` handler. This blocks the entire uvicorn event loop for 10-30 seconds, freezing ALL other requests (including live EEG data from ESP32). | Use `await asyncio.to_thread(train.train_model)` or run in a `ProcessPoolExecutor`. |
| R2 | HIGH | 119–136 | MySQL connection pool failure on startup logs a warning but doesn't prevent the server from starting. All auth endpoints (`/auth/signup`, `/auth/login`, etc.) will 500 with unhelpful "pool not initialized" errors. | Raise `RuntimeError` on startup if pool fails. Or add a `/health` check that reports DB status. |
| R3 | HIGH | 487–488 | `model_post_init` calling `self.validate_samples()` is the Pydantic v1 pattern. In Pydantic v2, `model_post_init` takes `__context` but validation should use `@model_validator(mode='after')`. As written, the validation may not run during deserialization. | Replace with `@model_validator(mode='after')` decorator. |
| R4 | MODERATE | 101–104 | In-memory sessions (`sessions = {}`) are lost on server restart. Acceptable for single-server dev but problematic if running multiple workers. | Document this limitation. Consider SQLite or Redis for persistence. |
| R5 | MODERATE | 168–181 | Session expiry cleanup only runs on `/health` endpoint calls. Sessions accumulate until then. | Add a background task (e.g., `asyncio.create_task` on startup) that runs `cleanup_expired_sessions` every 5 minutes. |
| R6 | MODERATE | 556–561 | TOCTOU race on CSV file size check: `os.path.exists` then `os.path.getsize` — file could change between calls. | Use a single `try/except` around the full write operation. |
| R7 | MODERATE | 493–534 | `import pandas as pd` inside the `/data` handler — lazy import on every request. | Move to top-level imports (pandas is already a dependency). |
| R8 | LOW | 119–120 | `@app.on_event("startup")` is deprecated in modern FastAPI (replaced by lifespan context manager). Shows deprecation warnings. | Migrate to `@asynccontextmanager async def lifespan(app)`. |

### Performance

| # | Severity | Line(s) | Issue | Recommendation |
|---|----------|---------|-------|----------------|
| P1 | MODERATE | 620–657 | Training blocks the event loop (see R1 above). | `await asyncio.to_thread()` |
| P2 | LOW | 296–297 | Model cache invalidation only checks file path, not `mtime`. If the `.pkl` is overwritten in-place, cache won't refresh. | Check `os.path.getmtime()` alongside path. |

---

## dashboard.html

### Security

| # | Severity | Line(s) | Issue | Recommendation |
|---|----------|---------|-------|----------------|
| D1 | **CRITICAL** | 1114 | `document.cookie = 'session_token=; path=/; expires=...'` — JS **cannot** access `httponly` cookies. This line does nothing. Logout relies entirely on the server-side `delete_cookie` in `/auth/logout`. | Remove the dead JS cookie deletion. Add an `<a>` link or form that POSTs to `/auth/logout` for a reliable logout flow. |
| D2 | MODERATE | 1099, 1403 | Two `setInterval` loops: EEG poll every 1s + status poll every 2s = 3 requests/second. The `/latest` endpoint returns the full samples array each time. | Combine into a single polling endpoint. Or use WebSocket/SSE for live data push. |

### Performance

| # | Severity | Line(s) | Issue | Recommendation |
|---|----------|---------|-------|----------------|
| DP1 | MODERATE | 1215 | `requestAnimationFrame(drawWaveform)` runs unconditionally at 60fps even when no new data has arrived. | Only call rAF when data changes. Use a `dirty` flag. |
| DP2 | LOW | 1274 | `waveData.push(...samples)` with spread operator — for large arrays (1024 samples), this can hit JS call stack limits. | Use `for (const s of samples) waveData.push(s)` or `waveData = waveData.concat(samples).slice(-800)`. |

### UX

| # | Severity | Line(s) | Issue | Recommendation |
|---|----------|---------|-------|----------------|
| DU1 | MODERATE | 1102–1111 | Auth check redirects to `/login` — page briefly renders before redirect. No loading state. | Show a loading spinner during auth check, hide page content until verified. |
| DU2 | LOW | 1041–1044 | Inline `onclick` handlers with inline styles. | Move to addEventListener. |
| DU3 | LOW | 1064 | Emoji `&#127908;` as mic button content — no `aria-label` for screen readers. | Add `aria-label="Voice assistant"` to the button. |

---

## auth.html

### Security

| # | Severity | Line(s) | Issue | Recommendation |
|---|----------|---------|-------|----------------|
| A1 | MODERATE | 392–395 | Client-side username validation (`/^[a-zA-Z0-9_]+$/`) is good, but server (line 325) only checks `len(username)`. Mismatch means server accepts usernames the client rejects. | Add matching regex validation on server side. |
| A2 | LOW | 295–300 | Empty `.catch(() => {})` on auth status check — server unreachable produces no user feedback. | Show a "server unreachable" message or retry indicator. |

### UX

| # | Severity | Line(s) | Issue | Recommendation |
|---|----------|---------|-------|----------------|
| AU1 | LOW | 332–370 | Login disables button during request (good). On success, `setTimeout` redirects after 1s — if user navigates away, timeout still fires. | Use `clearTimeout` on navigation. |
| AU2 | LOW | — | No password strength indicator on signup form. | Add visual strength meter. |

---

## calibrate.html

### Security

| # | Severity | Line(s) | Issue | Recommendation |
|---|----------|---------|-------|----------------|
| C1 | HIGH | 892 | `document.getElementById('rec-instruction').innerHTML = instruction` — the `instruction` comes from `mode.instruction` in the hardcoded `TIERS` array. Currently safe, but fragile: if instructions ever come from server/user data, this is XSS. | Use `textContent` or sanitize. Build `<br>` elements via DOM API instead of innerHTML. |
| C2 | MODERATE | 830, 883 | `summary-bar.innerHTML = ...` and `tiers-container.innerHTML = html` — built from computed integers. Safe now but fragile pattern. | Use DOM manipulation or a template library. |

### Reliability

| # | Severity | Line(s) | Issue | Recommendation |
|---|----------|---------|-------|----------------|
| CR1 | MODERATE | 907–934 | `setInterval` with async callback — if fetch takes >1s, requests pile up during recording. | Use `setTimeout` chaining: `setTimeout(poll, 1000)` inside the async function. |
| CR2 | MODERATE | 934 | `catch (e) {}` — silent error swallowing during recording quality poll. | Log error to console or show in UI. |
| CR3 | LOW | 959–960 | `fetchStatus` every 2s + recording poll every 1s — redundant when recording is active. | Pause `fetchStatus` during recording, or combine into single poll. |

### UX

| # | Severity | Line(s) | Issue | Recommendation |
|---|----------|---------|-------|----------------|
| CU1 | LOW | 700 | `<a href="/dashboard">` — no auth check on navigation. If session expires, user sees brief flash before server redirects. | Add client-side auth check before navigation. |

---

## train.py

### Bugs & Reliability

| # | Severity | Line(s) | Issue | Recommendation |
|---|----------|---------|-------|----------------|
| T1 | **HIGH** | 107 | Only trains on 2 of 6 calibrated classes: `df_combined = df_personal[df_personal["emotion"].isin(["Relaxed", "Focused"])]`. The calibrate page defines 6 modes (Relaxed, Focused, Positive, Negative, Calm, Stressed) but 4 are never used for training. | Extend to all 6 classes, or remove unused modes from calibrate.html. |
| T2 | MODERATE | 122–124 | `stratify=y_encoded` fails if any class has only 1 sample (sklearn requirement: min 2 samples per class for stratification). | Guard: only stratify if all classes have ≥2 samples. |
| T3 | MODERATE | 36–41 | `os.listdir(DATA_DIR)` crashes if `DATA_DIR` doesn't exist. The `if os.path.exists(DATA_DIR)` check has a TOCTOU race. | Use `try/except FileNotFoundError`. |
| T4 | LOW | 180 | `joblib.dump(le, le_path)` — `le` variable comes from inside the for-loop scope. Works correctly (all models share the same encoder) but intent is ambiguous. | Use the explicitly defined `le` from line 118. |

---

## Configuration & Deployment

### .env
- **GROQ_API_KEY hardcoded** in `.env` (line 20) — this file is in `.gitignore` but should never be committed. Verify `.env` is tracked by gitignore.
- **No `.env.example` validation** — server doesn't check required env vars are set.

### init_db.sql
- Schema is minimal but correct. `VARCHAR(50)` for username and `VARCHAR(255)` for bcrypt hash are appropriate.
- No indexes beyond the primary key and unique constraint — fine for expected scale.

### requirements.txt
- All packages installable on Python 3.14 (verified with numpy 2.x, scipy 1.14+).
- `piper-tts` may have installation issues on some platforms (onnxruntime dependency). Consider making it optional.
- Missing `aiomysql` pinning upper bound — `aiomysql>=0.2.0,<1.0` is correct.

---

## ESP32 Firmware

| # | Severity | Line(s) | Issue | Recommendation |
|---|----------|---------|-------|----------------|
| F1 | HIGH | 21–23 | Hardcoded WiFi SSID (`"padmesh12"`), password, and server IP in source code. | Use `#define` or config file. At minimum, move to a separate `config.h` not committed to git. |
| F2 | HIGH | 138 | `delay(5)` in main loop — blocks sampling, may drop EEG samples at 256Hz. | Use `vTaskDelay` or non-blocking timing. |
| F3 | HIGH | 72–79 | String concatenation JSON builds cause ESP32 heap fragmentation. | Use `ArduinoJson` library for structured JSON building. |
| F4 | MODERATE | 138 | No WiFi reconnection logic — if WiFi drops, device stops sending data silently. | Add reconnection loop with backoff. |

---

## Recommendations Roadmap

### Priority 1 — Fix Immediately
| # | Issue | File | Effort |
|---|-------|------|--------|
| 1 | Fix `/set_label` — add auth + use set instead of list | server.py:589 | 15 min |
| 2 | Add `secure` flag to cookie (env-gated) | server.py:353,395 | 10 min |
| 3 | Fix dashboard logout — remove dead JS cookie code, use form POST | dashboard.html:1114 | 10 min |
| 4 | Wrap `train.train_model()` in `asyncio.to_thread` | server.py:644 | 5 min |
| 5 | Fix Pydantic v2 validator pattern | server.py:487 | 15 min |
| 6 | Add rate limit store eviction | server.py:104 | 20 min |

### Priority 2 — Fix Before Deploy
| # | Issue | File | Effort |
|---|-------|------|--------|
| 7 | Add server-side username regex validation | server.py | 10 min |
| 8 | Extend training to all 6 emotion classes | train.py:107 | 30 min |
| 9 | Guard `stratify` against single-sample classes | train.py:122 | 10 min |
| 10 | Replace `innerHTML` with `textContent`/DOM API in calibrate | calibrate.html:892 | 30 min |
| 11 | Add background session cleanup task | server.py | 15 min |
| 12 | Add `aria-label` to assistant button | dashboard.html:1064 | 5 min |

### Priority 3 — Nice to Have
| # | Issue | File | Effort |
|---|-------|------|--------|
| 13 | Migrate to FastAPI lifespan (replace deprecated `on_event`) | server.py:119 | 30 min |
| 14 | Add WebSocket/SSE for live EEG data push | server.py + dashboard.html | 2 hrs |
| 15 | Add loading state during auth check on dashboard | dashboard.html | 20 min |
| 16 | Add password strength indicator on signup | auth.html | 30 min |
| 17 | Fix ESP32 heap fragmentation (ArduinoJson) | firmware | 1 hr |
| 18 | Add WiFi reconnection logic to firmware | firmware | 30 min |
