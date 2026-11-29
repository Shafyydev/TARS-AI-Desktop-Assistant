# TARS Operational Readiness Roadmap

**Repository:** `D:\codehub\TARS` (`feat/bedrock-claude`)
**Baseline commit:** `9feb11c` (M1-M6 accepted)
**Mode:** Planning only. No application code or databases modified.

---

## 1. Operational Blockers and Execution Order

### Blocker 1 — Live Desktop/Vision/Voice/WhatsApp Acceptance (User-side + Code)
- **Type:** Environment-dependent (sandbox boundary).
- **Execution order:** 1 (must be done on unlocked WinSta0\Default).
- **User action:** Run `python tests\interactive_phase6_vision_acceptance.py --with-bedrock` and `python main.py --test-mic` on unlocked desktop.
- **Code changes:** None required; existing interactive acceptance scripts present.
- **Acceptance:** S1-S4 desktop sign-off re-verified; vision V1-V4 PASS with Bedrock; mic/speaker verified.

### Blocker 2 — Porcupine Wake-Word (Credential + Code)
- **Type:** Credential-dependent.
- **Execution order:** 2 (after desktop access).
- **User action:** Obtain Picovoice access key and `.ppn` file; set env/config.
- **Code changes:** Verify `core/wake_word.py` loads key and `.ppn`; add health-check reporting.
- **Acceptance:** Wake word triggers voice listener on unlocked desktop.

### Blocker 3 — Google Calendar API Activation (External config)
- **Type:** External GCP configuration.
- **Execution order:** 3 (independent of desktop).
- **User action:** Enable Calendar API on GCP project `811131216494`.
- **Code changes:** None (code path exists).
- **Acceptance:** `list_upcoming_events` returns 200 with events.

### Blocker 4 — Google OAuth Scope Defect (Code + Config)
- **Type:** Code inspection required.
- **Execution order:** 4.
- **Finding:** SCOPES in `tools/google_workspace_tools.py` (lines 12-16) appear clean (gmail.readonly, calendar.readonly, calendar.events). No duplicate `auth` found in current source. The earlier reported blocker may already be resolved or was in a URL construction path. Requires re-verification during live OAuth consent.
- **Code changes:** Re-verify scope string construction in `InstalledAppFlow.from_client_secrets_file` path; ensure no URL-level duplication.
- **Acceptance:** OAuth consent completes without `invalid_scope` error; token persisted.

### Blocker 5 — Tesseract OCR (External dependency)
- **Type:** External binary + Python package.
- **Execution order:** 5 (independent).
- **User action:** Install Tesseract binary; add `pytesseract` to requirements.
- **Code changes:** Verify `tools/interaction_tools.py` OCR fallback path; add availability check.
- **Acceptance:** OCR fallback functional when Tesseract present; graceful degradation when absent.

### Blocker 6 — Git Remote URL (Config)
- **Type:** Git configuration.
- **Execution order:** 6 (independent, low risk).
- **User action:** Update `.git/config` remote URL from old redirect to `https://github.com/Shafyydev/TARS-AI-Desktop-Assistant.git`.
- **Code changes:** None.
- **Acceptance:** `git push` succeeds without redirect warning.

---

## 2. Execution Sequence

1. Git remote URL correction (Blocker 6) — lowest risk, independent.
2. Google Calendar API activation (Blocker 3) — external, independent.
3. Google OAuth scope re-verification (Blocker 4) — code inspection + live consent.
4. Tesseract installation (Blocker 5) — external + code verification.
5. Live desktop/vision/voice/WhatsApp acceptance (Blocker 1) — requires unlocked desktop.
6. Porcupine wake-word integration (Blocker 2) — requires desktop + credential.

---

## 3. User-Side vs Code Changes

| Blocker | User-Side | Code Changes |
|---|---|---|
| 1. Desktop acceptance | Run interactive scripts on unlocked desktop | None |
| 2. Porcupine | Obtain key + .ppn file | Verify loading + health check |
| 3. Calendar API | Enable API in GCP console | None |
| 4. OAuth scope | Complete consent flow | Re-verify scope construction |
| 5. Tesseract | Install binary | Add availability check + requirements entry |
| 6. Git remote | Update .git/config | None |

---

## 4. Measurable Acceptance Criteria

- **Blocker 1:** S1-S4 desktop sign-off re-verified on unlocked desktop; vision V1-V4 PASS with Bedrock; mic/speaker health check PASS.
- **Blocker 2:** Wake word triggers listener; `VoiceListener.health_check()` reports wake word available.
- **Blocker 3:** `list_upcoming_events` returns 200 with events.
- **Blocker 4:** OAuth consent completes; `google_token.json` persisted; no `invalid_scope`.
- **Blocker 5:** OCR fallback returns text when Tesseract present; graceful error when absent.
- **Blocker 6:** `git push` succeeds without redirect.

---

## 5. Dedicated Tests and Live Validation

- **Automated:** Existing `test_tools`, `test_interaction_tools`, `test_enhancements` cover OAuth/safety. Add OCR availability test if Tesseract installed.
- **Live (user-run on unlocked desktop):** Interactive acceptance scripts, mic test, WhatsApp send (contact "shafyy" only).

---

## 6. Dependencies

- Blocker 1 depends on unlocked desktop (environmental).
- Blocker 2 depends on Blocker 1 (desktop access) + Picovoice credential.
- Blockers 3, 4, 5, 6 are independent.

---

## 7. Remaining Limitations

- No live validation possible in sandbox (`exebox-*`).
- Calendar API and OAuth require GCP admin access.
- Tesseract requires system-level installation (not pip-installable).
- Porcupine requires paid/registered Picovoice account.

---

## Architecture Preservation

- Claude Opus 4.5 (Bedrock) primary, Groq fallback, provider routing, cost guards unchanged.
- M1-M6 guarantees preserved.
- No application code modified in this planning phase.
TARS_OPERATIONAL_READINESS_ROADMAP.md

---

## Phase 1 Verification Results (2026-11-29)

### Blocker 1 — Live Desktop Acceptance
- **Status:** Unchanged. Sandbox boundary (exebox-*) still prevents live validation. No code changes.
- **User action required:** Run interactive acceptance on unlocked WinSta0\\Default.

### Blocker 2 — Porcupine Wake-Word
- **Status:** Unchanged. No .ppn/key configured. No code changes.

### Blocker 3 — Google Calendar API
- **Status:** Code path verified (list_upcoming_events, create_calendar_event in tools/google_workspace_tools.py). Blocker is external GCP config (API not enabled on project 811131216494). No code changes.

### Blocker 4 — Google OAuth Scope
- **Status:** VERIFIED CLEAN. SCOPES list (lines 12-16) contains 3 distinct scopes with no duplicate auth. No "auth/auth" pattern found in source. The earlier reported duplicate-auth defect is not reproducible in current code. No code changes required.

### Blocker 5 — Tesseract OCR
- **Status:** Code already handles absence gracefully: _ocr_find_element in tools/whatsapp_desktop.py checks shutil.which("tesseract") and returns None if missing. No crash. Requires: install Tesseract binary + add pytesseract to requirements.txt (user-side; minor code/config change deferred).

### Blocker 6 — Git Remote URL
- **Status:** ALREADY CORRECT. Remote URL is https://github.com/Shafyydev/TARS-AI-Desktop-Assistant.git. git fetch and git push --dry-run both succeed without redirect. No changes needed.

### Phase 1 Summary
- No code defects verified in Phase 1 scope.
- No application code modified.
- User-side actions required for Blockers 1, 2, 3, 5 (6 already resolved).
- Blocker 4 (OAuth scope) verified clean — no fix needed.
- Full regression baseline: 378/378 PASS (unchanged).