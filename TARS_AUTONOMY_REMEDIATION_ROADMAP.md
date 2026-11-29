# TARS Autonomy Remediation Roadmap

**Repository:** `D:\codehub\TARS` (`feat/bedrock-claude`)
**Baseline commit (assessment):** `2d35a73` — `docs: add full autonomy capability assessment baseline`
**Assessment document:** `TARS_FULL_AUTONOMY_ASSESSMENT.md`
**Master context:** `TARS_MASTER_CONTEXT.md`
**Created:** 2026-11-29
**Mode:** Analysis and planning only. No application code modified.

---

## 1. Executive Assessment

TARS has a broad implemented capability surface across 8 domains (desktop automation, browser automation, memory, vision, multi-step reasoning, voice, recovery, security) with substantial test scaffolding (19 test modules; latest documented baseline 253/253 PASS in 98.473s). However, the autonomy assessment (commit `2d35a73`) correctly identifies that implementation and unit/integration tests do **not** constitute end-to-end verified autonomy. Key verified facts:

- **Primary brain:** Claude Opus 4.5 via AWS Bedrock (`global.anthropic.claude-opus-4-5-20251101-v1:0`), `ap-south-1`, profile `tars`. Groq (`openai/gpt-oss-20b`) is automatic fallback; NVIDIA (`nvidia/nemotron-3.5-lightning-30b-a3b`) secondary. `config/settings.yaml` defaults remain `provider: groq` with Bedrock opt-in only.
- **Provider routing + cost guard:** `core/provider_router.py`, `core/config_loader.py`, `config/settings.yaml` `llm.routing`; `max_cost_per_task_usd <= 0` blocks expensive Bedrock routing.
- **Persistent memory:** SQLite WAL, `SCHEMA_VERSION=3`, `active_task_checkpoints`, `RLock`.
- **Verification gap:** This audit executed no tests; pass/fail status not re-established here. Interactive desktop/vision/voice hardware paths are blocked by sandbox (`exebox-*`) boundaries.
- **Verified code claim corrections vs. assessment:**
  - `run_cmd`/`run_powershell` use `shell=False` (list args). `shell=True` appears only in `tools/os_tools.py` launch helpers (lines 396, 426) — assessment's "potential bypass via shell=True in run_cmd" is inaccurate; actual risk is launch-process path.
  - Confirmation gate is tool-name based (`CONFIRMATION_TOOLS` tuple in `core/brain.py:141`), not a single global boolean; assessment's "global flag" claim is partially inaccurate.
  - Test module count is 19 (assessment lists 17); assessment test inventory is slightly stale.

**Conclusion:** Treat as baseline requiring execution pass. No production-readiness claim from mocked tests.

---

## 2. Verified Current Architecture

| Layer | Component | Files | Status |
|---|---|---|---|
| I/O | CLI + FastAPI dashboard | `main.py`, `dashboard/server.py`, `run_dashboard.py` | Implemented; CORS mismatch (`:8000`/`:3000` vs `:8765`) known debt |
| Agent | TARSAgent, confirmation gate, audit log, fast paths | `core/brain.py`, `core/fast_paths.py` | Implemented |
| Orchestration | TaskOrchestrator, planner, task state, checkpoints, failover | `core/orchestrator.py`, `core/planner.py`, `core/task_state.py` | Implemented; integration-tested |
| LLM | Groq primary, NVIDIA fallback, Bedrock opt-in, routing, cost guard | `core/llm_provider.py`, `core/llm_backends.py`, `core/provider_router.py`, `core/config_loader.py` | Implemented; live-probed |
| Vision | Screenshot capture, preprocessing, Bedrock Converse image blocks, visual agent | `tools/gui_tools.py`, `core/vision.py`, `core/visual_agent.py` | Implemented; live Bedrock V1+V2 PASS ($0.03281); desktop V1-V4 blocked in sandbox |
| Memory | SQLite WAL v3, facts, checkpoints, scheduler | `core/memory.py`, `core/scheduler.py` | Implemented; soak-tested |
| Tools | 118 registered, 100 model-exposed, 39 curated (`MODEL_TOOL_NAMES`) | `tools/*.py` | Implemented |
| Voice | STT (Groq Whisper), TTS (edge-tts/SAPI), wake word (Porcupine unavailable) | `core/voice_listener.py`, `core/voice_speaker.py`, `core/wake_word.py` | Pipeline live-tested; hardware mic/speaker blocked |
| Safety | SafetyValidator, command blocking, confirmation tools, `shell=False` | `tools/safety.py`, `tools/terminal_tools.py` | Unit/integration tested |
| Browser | Playwright + Brave CDP, recovery wrapper | `tools/browser_automation.py`, `tools/browser_tools.py` | CDP signed off in S4; recovery unit-tested |
| External | Gmail (live PASS), Calendar (403 blocked), WhatsApp (UI blocked in sandbox) | `tools/google_workspace_tools.py`, `tools/interaction_tools.py` | Mixed |

---

## 3. Evidence-Backed Gap Inventory

### Desktop Automation
| ID | Subsystem | Severity | Evidence | Missing Capability | User Impact |
|---|---|---|---|---|---|
| DESK-01 | Desktop automation | High | `tools/os_tools.py`, `tools/gui_tools.py`, `tools/ui_automation.py`; interactive acceptance S1-S4 signed off previously, but re-runs blocked in `exebox-*` | Atomic rollback on partial failure; retry/backoff on input errors; active-window guarantees | Unreliable recovery from mid-action failures |
| DESK-02 | Desktop automation | Medium | `tools/gui_tools.py` screenshot fallback (pyautogui) | Fallback can mask capture failure; no explicit error propagation | Silent screenshot failures |
| DESK-03 | Desktop automation | Medium | `tools/ui_automation.py` click/type | No retry on transient UIA failures; positional thresholds (0.55/0.2/0.5) are last-resort fallbacks | Inconsistent element targeting |

### Browser Automation
| ID | Subsystem | Severity | Evidence | Missing Capability | User Impact |
|---|---|---|---|---|---|
| BROW-01 | Browser automation | High | `tools/browser_automation.py`: `_run_with_browser_recovery` wraps actions; no explicit session/tab lifecycle | Session/tab lifecycle management; robust wait/retry primitives | Tab leaks, stale sessions |
| BROW-02 | Browser automation | Medium | Assessment + code inspection | Explicit wait strategies for dynamic content | Flaky navigation on SPAs |

### Persistent Memory
| ID | Subsystem | Severity | Evidence | Missing Capability | User Impact |
|---|---|---|---|---|---|
| MEM-01 | Memory | High | `core/memory.py` v3; `active_task_checkpoints`; soak test 560 ops | Persistence across process restart not confirmed by live test; retrieval ranking not audited | Potential context loss on restart |
| MEM-02 | Memory | Medium | Assessment gap #3 | Retrieval ranking quality unverified | Irrelevant context injection |

### Vision
| ID | Subsystem | Severity | Evidence | Missing Capability | User Impact |
|---|---|---|---|---|---|
| VIS-01 | Vision | High | `tools/gui_tools.inspect_screen`; hardcoded Gemini model name; provider-specific branching in `core/vision.py`/`core/visual_agent.py` | Unified vision abstraction; remove hardcoded model identifier | Provider lock-in, brittle vision path |
| VIS-02 | Vision | High | `interactive_phase6_vision_acceptance.py --with-bedrock` halted `BLOCKED_BY_SANDBOX_DESKTOP` | Live desktop V1-V4 validation on unlocked `WinSta0\Default` | Unverified closed-loop vision |
| VIS-03 | Vision | Medium | `core/vision.py` | No screenshot caching; repeated capture cost | Latency/cost on repeated visual tasks |

### Multi-Step Reasoning
| ID | Subsystem | Severity | Evidence | Missing Capability | User Impact |
|---|---|---|---|---|---|
| PLAN-01 | Multi-step reasoning | High | `core/orchestrator.plan_and_execute_task`, `resume_interrupted_task`, adaptive replan | Depth of autonomous planning not manually verified; live cloud-planned GUI run pending unlocked desktop | Unverified long-horizon autonomy |
| PLAN-02 | Multi-step reasoning | Medium | `core/task_state.py` | Checkpoint/resume correctness under crash not live-verified | Potential duplicate/lost steps |

### Voice
| ID | Subsystem | Severity | Evidence | Missing Capability | User Impact |
|---|---|---|---|---|---|
| VOICE-01 | Voice | High | `core/wake_word.py`: Porcupine `unavailable` (no `.ppn`/key) | Wake-word activation | No hands-free trigger |
| VOICE-02 | Voice | High | `core/voice_listener.py`, `core/voice_speaker.py`; physical mic/speaker blocked in non-interactive harness | Physical mic capture, speaker barge-in live validation | Unverified voice UX |
| VOICE-03 | Voice | Medium | Assessment | Fallback chain runtime validation | Degraded STT/TTS under failure |

### Error Recovery
| ID | Subsystem | Severity | Evidence | Missing Capability | User Impact |
|---|---|---|---|---|---|
| REC-01 | Recovery | High | `tools/gui_tools.py` `IsHungAppWindow` (unit-tested); Playwright recovery (unit-tested) | Live desktop hung-window and Playwright crash recovery | Unverified failure paths |
| REC-02 | Recovery | Medium | `core/orchestrator.py` adaptive replan | Infinite-loop guard verification under adversarial inputs | Potential runaway loops |

### Security / Permissions
| ID | Subsystem | Severity | Evidence | Missing Capability | User Impact |
|---|---|---|---|---|---|
| SEC-01 | Security | Critical | `tools/os_tools.py:396,426` `shell=True` in launch helpers; `core/brain.py` `CONFIRMATION_TOOLS` | Audit launch helpers for injection; ensure no untrusted input reaches shell | Potential command injection via launch path |
| SEC-02 | Security | High | `core/brain.py` confirmation gate tool-name based; `dashboard/server.py` `/api/confirm` | Confirmation state is per-agent instance; global `ContextVar` `authorized_execution()` | Potential bypass if context not propagated |
| SEC-03 | Security | Medium | `tools/safety.py` `evaluate_command` | Full audit of safety evaluation logic; fail-closed verification | Unverified blocking coverage |
| SEC-04 | Security | Low | `dashboard/server.py` CORS `allow_origins` ports 8000/3000 vs 8765 | Align CORS with actual bind port | Dashboard cross-origin failures |

### External Integrations
| ID | Subsystem | Severity | Evidence | Missing Capability | User Impact |
|---|---|---|---|---|---|
| EXT-01 | External | High | `tools/google_workspace_tools.py`: Calendar `403 accessNotConfigured` | Enable Calendar API on GCP project `811131216494` | Calendar features blocked |
| EXT-02 | External | High | `tools/interaction_tools.py`: WhatsApp UI blocked across `exebox-*` | Live WhatsApp send verification on unlocked desktop | Unverified message delivery |
| EXT-03 | External | Medium | `tools/google_workspace_tools.py` (duplicate `auth` in scope URL bug noted in session state) | Fix OAuth scope string | OAuth consent blocked |

### Documentation / Config Debt
| ID | Subsystem | Severity | Evidence | Missing Capability | User Impact |
|---|---|---|---|---|---|
| DOC-01 | Docs | Low | `README.md` drift: 96/116 tool counts, obsolete gateways, `:8080`, `GuyNeural` | Sync README with current architecture | Misleading onboarding |
| DOC-02 | Docs | Low | `run_dashboard.py`, `dashboard/__init__.py` UTF-8 BOM | Remove BOMs | Potential import/encoding issues |

**Total verified gaps: 22** (1 Critical, 11 High, 8 Medium, 2 Low).

---

## 4. Severity & Priority Matrix

| Priority | IDs | Rationale |
|---|---|---|
| P1 (Critical) | SEC-01 | Command injection surface in launch helpers; safety gate must be airtight before autonomy |
| P2 (High, Security) | SEC-02, SEC-03 | Confirmation/authorization propagation and safety audit |
| P3 (High, Desktop/Browser) | DESK-01, BROW-01, PLAN-01 | Core autonomy reliability |
| P4 (High, Vision/Voice/External) | VIS-01, VIS-02, VOICE-01, VOICE-02, EXT-01, EXT-02, EXT-03 | Capability completeness |
| P5 (Medium) | DESK-02, DESK-03, BROW-02, MEM-01, MEM-02, VIS-03, PLAN-02, VOICE-03, REC-01, REC-02 | Robustness and recovery |
| P6 (Low) | SEC-04, DOC-01, DOC-02 | Polish and consistency |

---

## 5. Root-Cause Analysis (Established)

- **Sandbox boundary:** Interactive desktop/vision/voice/WhatsApp validations are blocked because tests run in `exebox-*` isolated desktops that cannot access host `WinSta0\Default`. Root cause is environmental, not code. Resolution requires user-run validation on unlocked desktop.
- **Hardcoded vision model:** `tools/gui_tools.inspect_screen` and `core/vision.py` branch on provider with hardcoded Gemini model name (`gemini-3.1-flash-lite` before `gemini-3-flash-preview`), creating provider lock-in.
- **Launch shell=True:** `tools/os_tools.py` launch helpers use `shell=True` for app launching; untrusted input must not reach these paths.
- **OAuth scope bug:** `tools/google_workspace_tools.py` has duplicate `auth` in scope URL, blocking Calendar consent.
- **BOM/encoding:** Two files carry UTF-8 BOM, potential source of import/encoding defects.
- **CORS mismatch:** Dashboard binds `:8765` but CORS allows `:8000`/`:3000`.

---

## 6. Staged Implementation Roadmap

### Stage 1 — Critical Security & Reliability (P1-P2)
**Deliverables:** Audit + harden `os_tools.py` launch helpers (SEC-01); verify confirmation gate propagation (SEC-02); audit `SafetyValidator` (SEC-03); align CORS (SEC-04).
**Dependencies:** None (code-only).
**Sequence:** 1. Audit launch helpers → 2. Add input sanitization/allowlist → 3. Add regression tests for injection attempts → 4. Verify confirmation ContextVar propagation in dashboard path → 5. Safety audit report.
**Tests:** Unit tests for launch injection; confirmation gate tests; safety blocklist tests.
**Acceptance:** No untrusted input reaches `shell=True`; all launch paths covered by tests; dashboard confirm endpoint verified.
**Completion evidence:** Test pass + code review.

### Stage 2 — Desktop & Browser Autonomy (P3)
**Deliverables:** Atomic rollback + retry/backoff in desktop automation (DESK-01/02/03); session/tab lifecycle + wait primitives in browser (BROW-01/02).
**Dependencies:** Stage 1.
**Sequence:** 1. Add retry wrapper to UIA click/type → 2. Add screenshot capture error propagation → 3. Add browser session manager → 4. Add explicit wait helpers → 5. Regression tests.
**Tests:** `test_interaction_tools`, `test_enhancements` (browser), new retry tests.
**Acceptance:** Desktop actions retry on transient failure; browser sessions cleaned up; waits configurable.
**Completion evidence:** Unit + integration tests pass; manual desktop sign-off.

### Stage 3 — Memory & Contextual Intelligence (P5 subset)
**Deliverables:** Verify persistence across restart (MEM-01); audit retrieval ranking (MEM-02).
**Dependencies:** None.
**Sequence:** 1. Add restart-persistence integration test → 2. Profile retrieval ranking → 3. Add relevance scoring if needed.
**Tests:** New persistence test; memory ranking tests.
**Acceptance:** Memory survives process restart; retrieval returns relevant facts.
**Completion evidence:** Integration test pass.

### Stage 4 — Vision & Multi-Step Reasoning (P4 subset)
**Deliverables:** Unified vision abstraction (VIS-01); remove hardcoded model (VIS-01); live desktop V1-V4 validation (VIS-02); screenshot cache (VIS-03); planning depth verification (PLAN-01/02).
**Dependencies:** Stage 2; unlocked desktop for VIS-02.
**Sequence:** 1. Refactor vision to provider-agnostic interface → 2. Externalize model config → 3. User runs interactive acceptance → 4. Add screenshot cache → 5. Add planning depth benchmark.
**Tests:** `test_phase6_vision`, `test_enhancements.TestVisionCascade`, new abstraction tests.
**Acceptance:** Vision works across providers without code changes; desktop V1-V4 PASS on unlocked desktop.
**Completion evidence:** Test pass + interactive acceptance report.

### Stage 5 — Voice & Recovery (P4/P5 subset)
**Deliverables:** Wake-word activation (VOICE-01); physical mic/speaker validation (VOICE-02); fallback chain tests (VOICE-03); live recovery validation (REC-01/02).
**Dependencies:** Unlocked desktop/mic; Porcupine key.
**Sequence:** 1. Obtain Porcupine key + `.ppn` → 2. User runs mic test → 3. Add fallback chain tests → 4. Live hung-app/Playwright crash test.
**Tests:** `test_enhancements.TestVoiceListenerSpeedAndFallback`, `TestFemaleSingleVoiceSpeaker`.
**Acceptance:** Wake word triggers; mic/speaker verified; recovery paths exercised live.
**Completion evidence:** Interactive test report.

### Stage 6 — External Integrations & Production Readiness
**Deliverables:** Fix OAuth scope (EXT-03); enable Calendar API (EXT-01); live WhatsApp verification (EXT-02); README sync (DOC-01); BOM removal (DOC-02); full regression suite.
**Dependencies:** Stage 1-5; GCP admin access; unlocked desktop.
**Sequence:** 1. Fix scope string → 2. Complete OAuth consent → 3. Verify Gmail+Calendar → 4. User verifies WhatsApp send → 5. Sync README → 6. Remove BOMs → 7. Run full suite.
**Tests:** `test_tools`, `test_interaction_tools`, `test_whatsapp_agent`, full `unittest discover`.
**Acceptance:** All integration tests pass; no BOM; README accurate; full suite green.
**Completion evidence:** Test report + commit.

---

## 7. File/Module Impact Analysis

| Stage | Files Likely to Change |
|---|---|
| 1 | `tools/os_tools.py`, `tools/safety.py`, `core/brain.py`, `dashboard/server.py`, `tests/test_tools.py` |
| 2 | `tools/gui_tools.py`, `tools/ui_automation.py`, `tools/browser_automation.py`, `tools/browser_tools.py`, tests |
| 3 | `core/memory.py`, `core/task_state.py`, tests |
| 4 | `tools/gui_tools.py`, `core/vision.py`, `core/visual_agent.py`, `config/settings.yaml` (vision model), tests |
| 5 | `core/wake_word.py`, `core/voice_listener.py`, `core/voice_speaker.py`, tests |
| 6 | `tools/google_workspace_tools.py`, `tools/interaction_tools.py`, `README.md`, `run_dashboard.py`, `dashboard/__init__.py`, tests |

---

## 8. Regression & Security Risks

- **Security:** Any change to launch helpers or safety gate risks weakening protections. Mitigation: add injection tests before/after; keep `shell=False` for commands; audit all `shell=True` sites.
- **Regression:** Desktop/browser changes may break signed-off S1-S4 acceptance. Mitigation: re-run interactive acceptance after changes; preserve checkpoint tags.
- **Provider routing:** Must not weaken cost guard or Bedrock opt-in invariant. Mitigation: preserve `config/settings.yaml` defaults; add routing tests.
- **Memory:** Schema changes require migration. Mitigation: bump `SCHEMA_VERSION`; add migration tests.
- **Voice:** STT/TTS fallback changes may break live pipeline. Mitigation: keep Groq Whisper default; test fallback chains.

---

## 9. Automated & Manual Validation Strategy

**Automated:** `python -m unittest discover tests` (full suite); module-specific tests per stage; new tests for injection, persistence, retry, abstraction. Target: maintain 253+ pass baseline; add tests for each gap.

**Manual/Live (user-run on unlocked `WinSta0\Default`):**
- `python tests\interactive_phase6_vision_acceptance.py --with-bedrock`
- `python tests\interactive_desktop_acceptance.py`
- `python main.py --test-mic`
- WhatsApp send verification (contact "shafyy" only)
- Gmail + Calendar live verification after OAuth fix

**Evidence standard:** No production-readiness claim from mocked tests alone. Live validation required for vision, voice hardware, WhatsApp, Calendar.

---

## 10. Measurable Completion Criteria

- All 22 gaps have either: (a) implementation + automated test + (where applicable) live validation, or (b) explicit documented blocker with owner and mitigation.
- Full test suite passes (≥253 tests, 0 failures).
- Interactive desktop acceptance S1-S4 re-signed on unlocked desktop.
- Vision V1-V4 PASS on unlocked desktop with Bedrock.
- Voice mic/speaker/wake-word verified (or Porcupine key obtained).
- Calendar OAuth consent completed; Gmail+Calendar live PASS.
- WhatsApp send verified on unlocked desktop.
- README synced; BOMs removed; CORS aligned.
- No secrets in source control.

---

## 11. Explicit Blockers & External Dependencies

| Blocker | Type | Impact | Owner/Resolution |
|---|---|---|---|
| Sandbox `exebox-*` cannot access `WinSta0\Default` | Environment | Blocks desktop/vision/voice/WhatsApp live validation | User must run on unlocked desktop |
| Porcupine wake word: no `.ppn`/API key | Credential | Blocks wake-word activation | User must obtain Picovoice key |
| Google Calendar API disabled on GCP project `811131216494` | External config | Blocks Calendar features | User enables API in GCP console |
| OAuth scope duplicate `auth` bug | Code | Blocks Calendar consent | Fix in `tools/google_workspace_tools.py` |
| Tesseract binary not installed | External dependency | OCR fallback non-functional | Install Tesseract + add pytesseract to requirements |
| Git remote URL stale (redirect works but `.git/config` points old) | Config | Push friction | Update remote URL (optional) |

---

## 12. Definition of Full Autonomy Readiness

TARS is "fully autonomous-ready" only when ALL of the following hold simultaneously:

1. **Security:** No command-injection surface; confirmation gates verified end-to-end including dashboard path; safety audit complete.
2. **Desktop:** S1-S4 re-signed on unlocked desktop; retry/backoff in place; atomic rollback or documented failure recovery.
3. **Browser:** Session lifecycle managed; recovery tested live; CDP verified.
4. **Memory:** Persistence across restart verified; retrieval ranking audited.
5. **Vision:** Unified abstraction; no hardcoded models; V1-V4 PASS live with Bedrock.
6. **Multi-step:** Planning depth verified on real long-horizon tasks; checkpoint/resume verified under crash.
7. **Voice:** Wake word active; mic/speaker verified; barge-in tuned.
8. **Recovery:** Hung-app and Playwright crash recovery exercised live.
9. **External:** Gmail + Calendar live PASS; WhatsApp send verified.
10. **Quality:** Full suite green (≥253 tests); no BOM; README accurate; CORS aligned; no secrets in source.
11. **Evidence:** Every claim backed by test pass or live validation report, not code existence alone.

Until all 11 criteria are met, TARS remains **partially autonomous** with documented blockers.
