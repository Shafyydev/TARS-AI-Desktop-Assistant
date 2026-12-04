# TARS — Master Project Context, Architecture & Permanent Engineering Record

> **Document Purpose:** Permanent, canonical technical source of truth for **TARS** (*Tactical Autonomous Robotic System*). Written for developers and brand-new ChatGPT / AI agent handoffs so any reader gains complete project context—architecture, history, verified state, design decisions, and blockers—from this single document.
> **Governance Rule:** **Append-only history.** Every phase, module change, routing edit, tool addition, or verification milestone must update this document concurrently. Never overwrite historical changelog rows or fabricate unverified execution results.

---

## 1. Executive Handoff Brief (12 Immediate Onboarding Answers)

| # | Handoff Question | Ground-Truth Answer (Verified `2026-11-29`) |
|---|---|---|
| 1 | **What is TARS?** | A Windows-native, voice- and text-driven autonomous desktop AI agent built in Python 3.12 (`27,073` Python LOC across `51` files; `118` registered tools) combining `<1 ms` declarative local fast paths, multi-turn cloud LLM tool-use reasoning, structured planning, Windows UIA/Win32 GUI control, Playwright browser automation, SQLite persistent memory, and offline safety gates. |
| 2 | **What are we ultimately trying to build?** | A genuinely autonomous Windows desktop AI assistant that understands natural language, perceives desktop UIs visually, operates native apps and authenticated browsers reliably, writes/debugs code, remembers context across restarts, recovers from unexpected states, speaks naturally with voice barge-in, and integrates safely with Gmail, Calendar, and WhatsApp Desktop. |
| 3 | **What has been developed from the beginning?** | **8 development eras (Oct 24 – Nov 29, 2026):** Core OS/GUI/Voice MVP -> Autonomous Orchestrator, UIA, Smart Interaction, Scheduler, Google Workspace, FastAPI Dashboard -> Ollama/OpenRouter/OmniRoute gateway experiments -> WhatsApp Desktop UIA stateful verifier -> Amazon Bedrock Claude Converse backend + `14`-commit desktop hardening -> Phase 6 Multimodal Vision -> `AGENT_BRIEF` fast-path/config refactor -> Phases 7–11 (Structured Planner, WAL Memory, Voice/Ops/CI) -> Autonomy Validation Priorities 1–6 (Crash Checkpoints, Adaptive Replan, Hung App & Playwright Recovery). |
| 4 | **What is the current architecture?** | Layered hybrid agent: `main.py` / `dashboard/server.py` (I/O & WebSocket UI) -> `core/brain.py:TARSAgent` (confirmation gate, audit log, `<1 ms` dispatch via `core/fast_paths.py`) -> `core/orchestrator.py:TaskOrchestrator` (context, domain-filtered tools, structured `core/planner.py` + `core/task_state.py`, failover, checkpoint/resume) -> `core/llm_provider.py` + `core/llm_backends.py` (`groq` primary, `nvidia` fallback, optional `bedrock` Converse) + `core/vision.py` / `core/visual_agent.py` -> `tools/` (`118` registered tools, `100` model-exposed) + SQLite WAL (`core/memory.py` v3, `core/scheduler.py`). |
| 5 | **How does each major component work?** | See **Section 4 (Mermaid Dependency Maps)** and **Section 5 (Subsystems A–L)** below for exact internal flows, files, schemas, and dependencies. |
| 6 | **What has changed recently?** | On `2026-11-29`, TARS completed Phases 6–11 and Autonomy Validation Priorities 1–6: modularized fast paths (`-1,279` LOC from `core/brain.py`), added `core/config_loader.py` & `validate_startup_config()`, wired Bedrock Converse multimodal `image` blocks & `VisualDesktopController`/`run_visual_task`, upgraded SQLite `MemoryStore` to `SCHEMA_VERSION=3` (`active_task_checkpoints` + `RLock` + WAL), added adaptive replanning with post-fix re-test support, added `IsHungAppWindow` checks, wrapped all Playwright tools in crash recovery, fixed `dashboard/server.py` `/api/status` & added `/api/tasks` + `/api/diagnostics`, suppressed `distutils` warnings in `VoiceListener`, and expanded the CI suite to `253` tests across `14` modules. |
| 7 | **What is currently working?** | Offline/unit/integration core across `253/253` tests (`98.473s`), interactive `WinSta0\Default` GUI baseline (`S1`–`S4` signed off), live `edge-tts -> PyAV -> Groq Whisper` STT (`684.22 ms`), live Gmail `list_unread_emails`, `560`-op two-wave concurrency/soak stability (`0` errors, `+0.86 MB` steady RSS, `0` handle delta), live Groq/NVIDIA/Bedrock Opus 4.5 & Sonnet 4.6 tool loops, and safety confirmation gates. |
| 8 | **What remains incomplete or blocked?** | **External/Environment Blockers:** (1) `interactive_phase6_vision_acceptance.py --with-bedrock` halted with `BLOCKED_BY_SANDBOX_DESKTOP` (`exebox-*` cannot access host `WinSta0\Default`), (2) physical mic/speaker barge-in & Porcupine wake word (no `.ppn` / key set, non-interactive harness), (3) Google Calendar `list_upcoming_events` returns HTTP `403 accessNotConfigured` (`calendar-json.googleapis.com` disabled on GCP project `811131216494`), (4) WhatsApp live desktop window inaccessible across `exebox-*`. **Code/Doc Debt:** `README.md` drift (`96`/`116` tools, old gateways, `:8080`, `GuyNeural`), `dashboard/server.py` CORS list missing `:8765`, `2` Python files carry UTF-8 BOMs (`run_dashboard.py`, `dashboard/__init__.py`). |
| 9 | **What was just completed / currently executing?** | Completed permanent documentation creation ([TARS_MASTER_CONTEXT.md](file:///D:/codehub/TARS/TARS_MASTER_CONTEXT.md)), full repository audit, and committed documentation separately atop `264058a` (`checkpoint/after-autonomy-validation`). |
| 10 | **What should be implemented next?** | Run interactive user desktop validations on unlocked `WinSta0\Default` (`python tests\interactive_phase6_vision_acceptance.py --with-bedrock` and `python main.py --test-mic`), enable Google Calendar API on GCP project `811131216494`, fix `dashboard/server.py` CORS origins for `:8765`, and synchronize `README.md` with current architecture. |
| 11 | **Which previous tasks MUST NOT be repeated?** | Do NOT recreate: modular fast-path extraction (`core/fast_paths.py` already done), `LLMProvider` backend refactor (`core/llm_backends.py` already done), Bedrock Converse caching & domain tool filtering (`3ee0925`), `core/config_loader.py` & `settings.yaml` wiring (`5ebc694`), `core/vision.py` / `VisualDesktopController` / `run_visual_task`, SQLite WAL + `RLock` + checkpoints (`v3`), `planner.py`/`task_state.py`, `IsHungAppWindow` checks, Playwright `_run_with_browser_recovery`, `main.py --diagnostics`, or `.github/workflows/ci.yml`. **Never** alter `config/settings.yaml` defaults (`groq`/`openai/gpt-oss-20b`, fallback `nvidia`) or enable silent Bedrock auto-failover. |
| 12 | **Which Git checkpoints allow rollback?** | `11` preserved tags — latest `checkpoint/after-autonomy-validation` (`264058a`), pre-Priority4 `checkpoint/before-priority4-coding` (`aa0a0bb`), pre-Priority2/3 `checkpoint/before-priority2-3-recovery` (`4d66d31`), pre-Validation `checkpoint/before-autonomy-validation` (`01da123`), `checkpoint/before-phase9-voice` (`50d3fb0`), `checkpoint/before-phase8-memory` (`aa3c515`), `checkpoint/before-phase7-reasoning` (`5ebc694`), `checkpoint/before-config-routing-audit` (`517ddc5`), `checkpoint/before-phase6-vision` (`6d791a6`), `checkpoint/before-desktop-acceptance` (`463cbc9`), and `backup-before-agent-brief` (`157d5ff`). |

---

## 2. Current-State Tracker

> **Last Verified Timestamp:** `2026-11-29 14:53 +05:30` | **Repository Root:** `D:\codehub\TARS`

### 2.1 Git, Configuration & Test Snapshot

| Item | Verified Current State |
|---|---|
| **Current Git Branch** | `feat/bedrock-claude` |
| **Latest Code Baseline HEAD / Tag** | `264058a` (`checkpoint/after-autonomy-validation`) — followed by standalone documentation commit adding `TARS_MASTER_CONTEXT.md` |
| **Config Default Invariant** | `config/settings.yaml` **unmodified** vs `checkpoint/before-desktop-acceptance`: `provider: "groq"`, `model: "openai/gpt-oss-20b"`, `fallback_providers: ["nvidia"]`, `fallback_models: ["nvidia/nemotron-3.5-lightning-30b-a3b"]`, automatic Bedrock failover disabled |
| **Untracked Workspace Files (Preserved)** | `.kilo/`, `AGENT_BRIEF.md`, `SESSION_SUMMARY.md`, `WHATSAPP_INTEGRATION_TEST.md`, `reminders.db-shm`, `reminders.db-wal` (+ gitignored runtime `.env`, `memory.db`, `reminders.db`, `logs/`, `screenshots/`, `scratch/`) |
| **Latest Completed Development Phase** | Autonomy Validation & Completion (Priorities 1–6) atop Phases 6–11 |
| **Last Completed Engineering Task** | Adaptive replan verification re-run fix (`core/orchestrator.py`), Priority 4–6 regression CI ([test_priority4_to_6_autonomy.py](file:///D:/codehub/TARS/tests/test_priority4_to_6_autonomy.py), [.github/workflows/ci.yml](file:///D:/codehub/TARS/.github/workflows/ci.yml)), and creation of `TARS_MASTER_CONTEXT.md` |
| **Latest Automated Regression Suite** | **`253 / 253` PASS** in **`98.473s`** (`0` failures, `0` errors, `0` skips) across all `14` CI `unittest` modules (`TARS_DISABLE_PROVIDER_FAILOVER=1` / full mock isolation) |
| **Latest Startup Diagnostics** | `python main.py --diagnostics`: `valid=True`, `groq/openai/gpt-oss-20b available=True vision=False fallbacks=nvidia`, `MemoryStore: SQLite WAL active (schema v3)`, `edge-tts en-US-JennyNeural sapi=True`, `mic=True wake=unavailable` |
| **Latest Live Probe Highlights** | `edge-tts` -> PyAV `16kHz` PCM -> Live Groq Whisper STT matched (`684.22 ms`); Live Gmail read `list_unread_emails` PASS; Live Google Calendar `list_upcoming_events` **BLOCKED (`403 accessNotConfigured`)**; Priority 6 2-wave soak (`560` ops, `8.751s`): `0` errors, `PRAGMA integrity_check == ok`, `+0.86 MB` steady RSS, `0` handle delta |
| **Known Defects / Tech Debt** | (1) [dashboard/server.py](file:///D:/codehub/TARS/dashboard/server.py#L31-L36) CORS `allow_origins` lists ports `8000` & `3000` while [main.py](file:///D:/codehub/TARS/main.py#L252) and [run_dashboard.py](file:///D:/codehub/TARS/run_dashboard.py#L20) bind `:8765`; (2) `run_dashboard.py` & `dashboard/__init__.py` start with UTF-8 BOM (`U+FEFF`); (3) [README.md](file:///D:/codehub/TARS/README.md) still references obsolete gateways/ports/tool counts (`96`/`116`) and `GuyNeural`; (4) Google Calendar GCP API disabled (`project 811131216494`); (5) `test_priority2_3_recovery.py` prints Starlette `PendingDeprecationWarning` (`python_multipart`). |
| **Immediate Next Task** | User-executed interactive desktop verification in `WinSta0\Default`: `Set-Location D:\codehub\TARS; python tests\interactive_phase6_vision_acceptance.py --with-bedrock` and `python main.py --test-mic`, plus enabling Google Calendar API if Calendar features are needed. |

### 2.2 Capability Maturity Matrix (Strict Evidence Taxonomy)

| Capability | Classification | Observed Evidence & Boundaries |
|---|---|---|
| **Natural Language & Fast-Path Routing** | `Live tested` | `core/fast_paths.py` deterministic routing (`<1 ms`); `assess_request_ambiguity()` gate; live Groq (`3/3` compact), NVIDIA (`3/3`), Bedrock Opus `4.5` (`12/12`), Sonnet `4.6` (`1/1`) |
| **Desktop Automation (`WinSta0\Default`)** | `End-to-end verified` *(prior interactive run)* | Genuine `WinSta0\Default` sign-off `S1`–`S4` (`2026-11-29 02:05:39`, `0px` mouse drift, `31` UIA controls, Unicode clipboard, Win32 snap/min/max). Additional interactive runs from sandboxed `exebox-*` are `Blocked` |
| **Visual Desktop Autonomy (Vision + Loop)** | `Live tested` *(Desktop V1–V4: `Blocked`)* | `core/vision.py` preprocessing + cache; Bedrock Converse native `image` blocks (`V1`+`V2`, `$0.03281`); `VisualDesktopController` + `run_visual_task` (`28/28` unit tests). `interactive_phase6_vision_acceptance.py --with-bedrock` `Blocked` in `exebox-*` (`$0.00` spent) |
| **Autonomous Multi-Step Task Planning** | `Integration tested` | `TaskOrchestrator.plan_and_execute_task` + `resume_interrupted_task` + adaptive replan verified on real files, temp Git repos, and PowerShell pipelines (`40` soak cycles + multi-step tests PASS) |
| **Failure Recovery & Crash Checkpoints** | `Integration tested` *(Hung/Playwright crash `Unit tested`)* | SQLite `v3` `active_task_checkpoints` resume across restart; post-fix replan re-test support; `IsHungAppWindow` focus refusal (`Unit tested`); Playwright `_run_with_browser_recovery` (`Unit tested`) |
| **Browser Automation (Playwright / Brave)** | `End-to-end verified` *(Recovery `Unit tested`)* | Brave CDP DOM click/extract signed off in `S4` (`SIGNED_OFF_DOM`); Brave binary verified (`cdp_listening: false`); persistent profile & all Playwright tool wrappers recovery-enabled |
| **Autonomous Coding & Debugging** | `Integration tested` | Multi-file bug diagnose -> edit -> `unittest` fail (`exit 1`) -> adaptive replan -> second fix -> re-test pass (`exit 0`) -> `git diff`/`commit` in isolated temp Git repos |
| **Voice (TTS / STT / Wake / Barge-In)** | `Live tested` *(Pipeline)* / `Blocked` *(Hardware Mic/Speaker)* | `18` audio devices enumerated; `edge-tts` (`en-US-JennyNeural`) -> PyAV -> Live Groq Whisper STT (`684.22 ms`) verified; `VoiceListener`/`VoiceSpeaker` health checks PASS. Physical mic loop, speaker barge-in, and Porcupine wake word (`unavailable`) remain `Blocked` |
| **External Integrations (Gmail / Calendar / WhatsApp)** | `Live tested` *(Gmail Read)* / `Blocked` *(Calendar API, Live WhatsApp Window)* | Gmail `list_unread_emails` live PASS; Calendar `list_upcoming_events` `Blocked` (`403 accessNotConfigured`); `WhatsApp.Root.exe` (`PID 3188`) detected running, UIA `Blocked` across `exebox-*`; tri-state header guard & `CONFIRMATION_TOOLS` verified |
| **Persistent Memory & Long-Session Stability** | `Integration tested` | `560`-op 2-wave concurrent soak (`8.751s`): `320` 4-thread WAL ops, `PRAGMA integrity_check == ok`, `0` thread errors, `+0.86 MB` steady RSS, `0` handle delta |
| **Dashboard & Operational Readiness** | `Integration tested` | FastAPI `TestClient` verified `/api/status`, `/api/tasks`, `/api/diagnostics`; `python main.py --diagnostics` live PASS; `.github/workflows/ci.yml` configured |
| **Security & Confirmation Gates** | `Unit tested` / `Integration tested` | `SafetyValidator` normalization/blocklist, `cmd.exe` list-args `shell=False`, fail-closed malformed shell arg rejection, two-turn `CONFIRMATION_TOOLS`, `authorized_execution()` `ContextVar`, `<untrusted_content>` wrapping |

### 2.3 Preserved Rollback Checkpoints

| Tag | Commit | Scope Captured Before Next Milestone |
|---|---|---|
| `backup-before-agent-brief` | `157d5ff` | Pre-refactor state (`2026-11-27`) prior to `AGENT_BRIEF` cleanups |
| `checkpoint/before-desktop-acceptance` | `463cbc9` | Pre-Phase 1–5 desktop acceptance & hardening baseline (`2026-11-28`) |
| `checkpoint/before-phase6-vision` | `6d791a6` | Verified post-`S1`–`S4` desktop acceptance & `211/211` regression suite |
| `checkpoint/before-config-routing-audit` | `517ddc5` | Post-Phase 6 Multimodal Vision implementation |
| `checkpoint/before-phase7-reasoning` | `5ebc694` | Post-Config & technical debt cleanup (`core/config_loader.py`) |
| `checkpoint/before-phase8-memory` | `aa3c515` | Post-Phase 7 Modular Fast Paths & Structured Planner |
| `checkpoint/before-phase9-voice` | `50d3fb0` | Post-Phase 8 SQLite WAL v2 & Ranked Memory |
| `checkpoint/before-autonomy-validation` | `01da123` | Post-Phases 9–11 Voice/Integration/Ops/CI hardening (`242/242` tests) |
| `checkpoint/before-priority2-3-recovery` | `4d66d31` | Post-Priority 1 Visual tool wiring & Gemini adapter fix |
| `checkpoint/before-priority4-coding` | `aa0a0bb` | Post-Priorities 2–3 Checkpoints, Adaptive Replan, Hung-App & Browser Recovery (`250/250` tests) |
| `checkpoint/after-autonomy-validation` | `264058a` | Post-Priority 4–6 Autonomous Coding Re-test Fix, Soak Coverage & CI (`253/253` tests) |

---

## 3. Reconstructed Development History & Codebase Inventory

### 3.1 Historical Evolution (Git Commit Reconstruction: `2026-10-24` to `2026-11-29`)

1. **Era 1 — Initial Foundation & Core MVP (`2026-10-24` – `2026-10-25`, `d79e32a`..`d264212`):**
   * Initialized repo with [README.md](file:///D:/codehub/TARS/README.md), [settings.yaml](file:///D:/codehub/TARS/config/settings.yaml), [safety_rules.json](file:///D:/codehub/TARS/config/safety_rules.json), and core tool/execution engines (`e91039f`).
   * Built `TARSAgent`, `MemoryStore`, `VoiceListener`, `VoiceSpeaker` (`66d2542`), Rich terminal HUD (`8735720`), fast-path local commands (`0550ec0`, `41f9211`, `7bd5a63`), Gemini Flash integration (`bc1bb5a`), pycaw audio/GUI controls (`462baa2`, `386309a`, `613b1f4`), ambient VAD/en-IN normalization (`0f257e1`), and keyboard + acoustic voice barge-in (`d264212`).
2. **Era 2 — Autonomous Multi-Step Agent, Integrations & Dashboard (`2026-11-11` – `2026-11-12`, `9a59a70`..`a329fc9`):**
   * Added `TaskOrchestrator`, `TaskState`, Playwright browser automation, Windows UIA engine, `filesystem_tools`, and `verification.py` (`9a59a70`); added context-aware `interaction_tools` (`9fbfea1`).
   * Strengthened `SafetyValidator`, shell confirmation callbacks, SQLite `remember_fact`, Porcupine wake-word engine (`01dcb1e`), APScheduler `ReminderScheduler` (`03de2a1`), Gemini multimodal screen inspect (`04e647d`), Gmail/Calendar OAuth tools (`5a6ad3d`), tool call JSONL audit log (`b6e9a53`), FastAPI web dashboard (`ab069d8`), Ollama local provider (`867b22a`, `dcfd0a6`), and WhatsApp interaction tools (`f9e8774`, `49185c7`, `a329fc9`).
3. **Era 3 — Cloud Gateway Routing Experiments & Feature Expansion (`2026-11-14` – `2026-11-26`, `08188ab`..`cf9e224`):**
   * Added OpenRouter (`08188ab`, `bd84310`), OmniRoute (`cfdbc77`, `3110c20`), gateway-notice filtering (`8baccf9`), Send2Trash recoverable deletion (`4dc6713`), prompt honesty fixes (`433b124`), model circuit breaker (`ca959c4`), NVIDIA NIM (`d52205a`), faster-whisper local STT (`4033a9f`, `c34ada3`), and comprehensive enhancement suite (`c99186b`, `532+` LOC in `test_enhancements.py`).
   * Built UIA tri-state WhatsApp contact header verification (`VERIFIED`/`MISMATCH`/`UNKNOWN`) across `95b3ce9`..`cf9e224` and verified against WhatsApp Desktop v2.2645.101.0 (recorded in [WHATSAPP_INTEGRATION_TEST.md](file:///D:/codehub/TARS/WHATSAPP_INTEGRATION_TEST.md)).
4. **Era 4 — Real-World Voice/TTS/HUD Polish & Provider Consolidation (`2026-11-27` – `2026-11-28`, `5e1c379`..`4832fa3`):**
   * Reverted experimental Silero VAD streaming STT at `backup-before-agent-brief` (`157d5ff`), then refactored 10 fast-path groups into dispatch tables per [AGENT_BRIEF.md](file:///D:/codehub/TARS/AGENT_BRIEF.md) P0 (`453a991`..`244b508`), enforced single female TTS voice (`33a65e9`, `en-US-JennyNeural` / SAPI Zira), built 3D Three.js holographic WebGL dashboard & 30 Hz `/ws/voice` telemetry (`1026655`, `7f15c2b`, `0c63c97`), added ElevenLabs Scribe/key rotation (`d4b8c8a`), consolidated provider loops down to Groq primary + NVIDIA fallback removing dead Gemini/OpenRouter/OmniRoute/Ollama chat loops (`87382c3`..`b66334f`), forced Groq `whisper-large-v3-turbo` (`7ffa074`), and split out modular `core/whatsapp_state.py` + `tools/whatsapp_desktop.py` (`5783d84`, `4832fa3`).
5. **Era 5 — Amazon Bedrock Claude, Hardening & Desktop Sign-Off (`2026-11-28` – `2026-11-29`, `370b9ba`..`6d791a6`):**
   * Added [llm_backends.py](file:///D:/codehub/TARS/core/llm_backends.py) (`BedrockClaudeBackend`, `OpenAICompatibleBackend`, Converse API, cost accounting) + `search_memory` (`d75cbff`, `2ef8d7a`).
   * Fixed canonical tool naming (`9c1c25c`), fail-closed malformed shell arg validation (`e3c45b6`), `bookmark` tag `checkpoint/before-desktop-acceptance` (`463cbc9`), UIA fixes (`3168aa4`), honesty fixes (`08ae047`), Spotify & compound loop fixes (`f135a78`, `fe5976a`), launch hijack fix (`70a4127`), Phase 1 interactive runner (`1748e4d`), Phase 2 cursor/focus/smart_type/Explorer/stdio fixes (`3285223`..`daa71a9`), Phase 3 Bedrock prompt caching & intent tool filtering (`3ee0925` cutting 12-task Opus cost `61.5%`: `$1.340890 -> $0.516353`), Win32 window geometry fixes (`7873d26`), and Phase 4 legacy test cleanup (`6d791a6`), culminating in `S1`–`S4` interactive sign-off (`4/4` PASS) & `211/211` CI tests.
6. **Era 6 — Phases 6–11 Architectural Overhaul (`2026-11-29`, `b0be0b5`..`01da123`):**
   * **Phase 6 (`b0be0b5`..`517ddc5`):** Added [vision.py](file:///D:/codehub/TARS/core/vision.py), multimodal Bedrock Converse image/toolResult pipeline, cleaned broken `_try_omniroute_vision()`, added [visual_agent.py](file:///D:/codehub/TARS/core/visual_agent.py) (`VisualDesktopController` & `visual_verify`), and added [interactive_phase6_vision_acceptance.py](file:///D:/codehub/TARS/tests/interactive_phase6_vision_acceptance.py). Verified live Bedrock Opus vision (`$0.03281`) and `225/225` regression tests.
   * **Config & Debt (`5ebc694`):** Added [config_loader.py](file:///D:/codehub/TARS/core/config_loader.py), switched `run_cmd` to `shell=False` list args, added Claude Haiku/Sonnet/Opus tier pricing, benchmarked Groq/NVIDIA/Bedrock Sonnet `4.6` (`230/230` tests).
   * **Phase 7 (`ae9cca1`, `aa3c515`):** Extracted `1,040` LOC into [fast_paths.py](file:///D:/codehub/TARS/core/fast_paths.py) (slimming [brain.py](file:///D:/codehub/TARS/core/brain.py) by `-1,279` LOC), created [planner.py](file:///D:/codehub/TARS/core/planner.py) & structured `TaskPlan` (`234/234` tests).
   * **Phase 8 (`50d3fb0`):** Upgraded [memory.py](file:///D:/codehub/TARS/core/memory.py) & [scheduler.py](file:///D:/codehub/TARS/core/scheduler.py) with `RLock` + SQLite WAL + `busy_timeout=5000`, `working_context`, `task_snapshots`, and hybrid token-overlap retrieval (`238/238` tests).
   * **Phases 9–11 (`01da123`):** Hardened voice `health_check`/`reinit_microphone` + stdlib warning suppression, added `create_calendar_event` confirmation gate, persistent Brave profile support, `validate_startup_config()`, `--diagnostics`, and `.github/workflows/ci.yml` (`242/242` tests).
7. **Era 7 — Autonomy Validation Priorities 1–6 (`2026-11-29`, `4d66d31`..`264058a`):**
   * Priority 1 (`4d66d31`): Exposed `run_visual_task`, fixed Gemini/OpenRouter adapters, added `V4_closed_loop_visual_controller`.
   * Priorities 2–3 (`aa0a0bb`): Added SQLite `SCHEMA_VERSION=3` `active_task_checkpoints`, adaptive replanning & `resume_interrupted_task()`, `IsHungAppWindow` checks (`check_application_health`), Playwright crash recovery wrappers across all browser actions, fixed `/api/status`, added `/api/tasks` & `/api/diagnostics`, suppressed PyAudio/distutils `DeprecationWarning` (`250/250` tests).
   * Priorities 4–6 (`264058a`): Fixed adaptive replan verification re-run signature limit & shell error capture discovered during multi-file temp-Git debugging, ran live voice/workspace probes & 2-wave `560`-op soak benchmark, added Priority 4–6 CI suite (`253/253` tests).

### 3.2 Complete Repository Inventory (`51` Python Files = `27,073` LOC)

| Layer | Module / File | LOC | Primary Responsibility |
|---|---|---|---|
| **Entrypoints** | [main.py](file:///D:/codehub/TARS/main.py) | 555 | Rich terminal HUD, CLI (`--text`, `--voice`, `--diagnostics`, `--test-mic`, `--list-mics`), voice loop, confirmation prompts, dashboard bootstrap (`127.0.0.1:8765`) |
| | [run_dashboard.py](file:///D:/codehub/TARS/run_dashboard.py) | 68 | Standalone dashboard launcher (`uvicorn`, port `8765`, auto-browser maximize) *(contains UTF-8 BOM)* |
| **Core Cognitive** | [core/brain.py](file:///D:/codehub/TARS/core/brain.py) | 742 | `TARSAgent`, `118`-tool registry, safety/confirmation gates, `authorized_execution`, `<untrusted_content>`, tool JSONL audit, top-level `run_agent_loop` |
| | [core/fast_paths.py](file:///D:/codehub/TARS/core/fast_paths.py) | 1,040 | Data-driven `<1 ms` offline dispatch tables & matchers extracted from `core/brain.py` |
| | [core/personality.py](file:///D:/codehub/TARS/core/personality.py) | 66 | Dynamic runtime context (`build_runtime_context`) & Interstellar tactical system prompt (`build_system_prompt`) |
| | [core/orchestrator.py](file:///D:/codehub/TARS/core/orchestrator.py) | 1,533 | `TaskOrchestrator`, `100` exposed `MODEL_TOOL_NAMES` (`7` domain packs + core), `OLLAMA_TOOL_NAMES` (`44`), plan/execute/replan/resume, failover, honesty filter |
| **LLM & Vision** | [core/llm_backends.py](file:///D:/codehub/TARS/core/llm_backends.py) | 1,252 | `BaseLLMBackend`, `BedrockClaudeBackend` (Converse + Streaming + CachePoint + Vision), `OpenAICompatibleBackend`, schema exporters, cost & error classifiers |
| | [core/llm_provider.py](file:///D:/codehub/TARS/core/llm_provider.py) | 1,166 | Unified `LLMProvider` (`bedrock`, `groq`, `nvidia`), circuit breakers, `logs/model_health.json` persistence, OpenAI-compatible ReAct tool loop, vision API adapter |
| | [core/vision.py](file:///D:/codehub/TARS/core/vision.py) | 466 | Multimodal loop `ContextVar`, `detect_vision_capability()`, PIL resize/compression + SHA-256 LRU `OrderedDict` cache (`16` entries), `parse_visual_scene()` |
| | [core/visual_agent.py](file:///D:/codehub/TARS/core/visual_agent.py) | 971 | `VisualDesktopController` closed-loop UI automation, `compute_image_diff_ratio()`, modal halts, `visual_verify`, `run_visual_task` |
| **Planning & Memory** | [core/planner.py](file:///D:/codehub/TARS/core/planner.py) | 207 | `assess_request_ambiguity()`, `build_planning_prompt()`, `build_replan_prompt()`, `parse_task_plan()` |
| | [core/task_state.py](file:///D:/codehub/TARS/core/task_state.py) | 166 | `TaskStep` & `TaskState` dataclasses with UUID `task_id`, step status transitions, `to_dict`/`from_dict` |
| | [core/memory.py](file:///D:/codehub/TARS/core/memory.py) | 509 | `MemoryStore` (`SCHEMA_VERSION=3`, SQLite WAL + `RLock`), history, preferences, working context, snapshots, crash checkpoints, ranked retrieval |
| | [core/scheduler.py](file:///D:/codehub/TARS/core/scheduler.py) | 237 | `ReminderScheduler` (APScheduler + SQLAlchemy jobstore + SQLite WAL metadata), spoken alert callback |
| | [core/config_loader.py](file:///D:/codehub/TARS/core/config_loader.py) | 137 | Authoritative YAML readers (`llm`, `execution`, `voice`) + `validate_startup_config()` |
| **Voice Stack** | [core/voice_listener.py](file:///D:/codehub/TARS/core/voice_listener.py) | 741 | `VoiceListener`, persistent PyAudio stream, ElevenLabs Scribe / Groq Whisper / faster-whisper / Google STT, hallucination filter, phonetic normalizer, `VoiceBargeInMonitor` |
| | [core/voice_speaker.py](file:///D:/codehub/TARS/core/voice_speaker.py) | 893 | `VoiceSpeaker` (`edge-tts` `en-US-JennyNeural`, ElevenLabs/VoiceStudio optional, offline female SAPI, `pygame.mixer`, PyAV 30 Hz amplitude envelope, utterance seq cancellation) |
| | [core/wake_word.py](file:///D:/codehub/TARS/core/wake_word.py) | 171 | `WakeWordDetector` (Picovoice Porcupine offline stream; explicitly marks `unavailable` when unconfigured) |
| **Domain State** | [core/whatsapp_state.py](file:///D:/codehub/TARS/core/whatsapp_state.py) | 761 | Thread-safe `WhatsAppStateManager`, tri-layer `intended`/`observed`/`verified` state, ordinals/pronoun resolver, uncertain-send duplicate guard |
| **Tools Package** | [tools/\_\_init\_\_.py](file:///D:/codehub/TARS/tools/__init__.py) | 262 | Central re-export facade across 14 tool modules & core wrappers |
| | [tools/terminal_tools.py](file:///D:/codehub/TARS/tools/terminal_tools.py) | 231 | `run_powershell`, `run_cmd` (list args `shell=False`), `run_approved_command`, `authorized_execution` `ContextVar` |
| | [tools/safety.py](file:///D:/codehub/TARS/tools/safety.py) | 83 | `SafetyValidator` reading `config/safety_rules.json` (normalized blocklist, protected paths, confirmation patterns) |
| | [tools/verification.py](file:///D:/codehub/TARS/tools/verification.py) | 146 | Cooperative task cancellation flag (`threading.Event`) & `verify_action` (`path:`, `not_exists:`, `process:`, `process_killed:`, `window:`, `active_window:`) |
| | [tools/os_tools.py](file:///D:/codehub/TARS/tools/os_tools.py) | 1,220 | App launcher (`COMMON_APPS`), stdio-isolated `Popen`, Explorer `CabinetWClass` check, `psutil` telemetry/processes, `pycaw` audio, WMI brightness, Win32 snap & virtual desktops, Send2Trash delete |
| | [tools/gui_tools.py](file:///D:/codehub/TARS/tools/gui_tools.py) | 960 | Mouse/keyboard with post-move readback, foreground window validation, `IsHungAppWindow` health/focus guard, GDI screenshots, `inspect_screen`/`describe_screen` cascade, Win32 show-state controls |
| | [tools/ui_automation.py](file:///D:/codehub/TARS/tools/ui_automation.py) | 368 | `pywinauto` UIA semantic inspection (`get_active_window`, `get_ui_elements`, `click_ui_element`, `type_into_ui_element`, `wait_for_condition`) |
| | [tools/interaction_tools.py](file:///D:/codehub/TARS/tools/interaction_tools.py) | 746 | Context-aware `smart_click`, `smart_type` (clipboard + `Ctrl+V`), `smart_search`, and compatibility proxy re-exports for WhatsApp |
| | [tools/whatsapp_desktop.py](file:///D:/codehub/TARS/tools/whatsapp_desktop.py) | 2,350 | Stateful `WhatsApp.Root.exe` UWP/WebView2 UIA controller, ChromeWidget child typing, tri-state `verify_whatsapp_chat_header`, aliases ([whatsapp_aliases.json](file:///D:/codehub/TARS/config/whatsapp_aliases.json)) |
| | [tools/filesystem_tools.py](file:///D:/codehub/TARS/tools/filesystem_tools.py) | 546 | Drive/directory navigation, missing-dir hints, binary-safe `read_file`, glob `search_files`, protected-path-checked `write_or_append_file`, copy/move, traversal-safe `zip_or_unzip` |
| | [tools/browser_automation.py](file:///D:/codehub/TARS/tools/browser_automation.py) | 601 | Playwright CDP (`9222`), persistent Brave profile (`TARS_BROWSER_PROFILE_DIR` / `TARS_PERSISTENT_BROWSER`), ephemeral fallback, `_run_with_browser_recovery` around all DOM/tab/search actions |
| | [tools/browser_tools.py](file:///D:/codehub/TARS/tools/browser_tools.py) | 171 | `open_url`, free DuckDuckGo/Wikipedia instant answers (`300s` cache), `fetch_webpage_summary`, `wttr.in` weather |
| | [tools/google_workspace_tools.py](file:///D:/codehub/TARS/tools/google_workspace_tools.py) | 322 | OAuth2 loader (`config/credentials.json` / `config/google_token.json`), Gmail read/search/send, Calendar read/create (`gmail.readonly`, `calendar.readonly`, `calendar.events`) |
| **Dashboard** | [dashboard/server.py](file:///D:/codehub/TARS/dashboard/server.py) | 474 | FastAPI + WebSocket server (`/api/status`, `/api/chat`, `/api/confirm*`, `/api/mic`, `/ws/voice`, `/api/tasks`, `/api/diagnostics`, `/api/providers`, `/api/switch-provider`, `/api/tools`, `/api/history`, `/api/preferences`, `/api/reminders`, `/api/tool-logs`, `/api/screenshot`) |
| | [dashboard/static/index.html](file:///D:/codehub/TARS/dashboard/static/index.html) | — | Single-file WebGL holographic 3D orb UI (`85.7 KB`), vendor `three.min.js`, 30 Hz voice telemetry, console, provider switcher |
| **Test Suite** | `14` CI unit/integration files + `2` interactive runners | 6,385 | `253` automated `unittest` cases across `test_*.py` plus WinSta0\Default acceptance suites ([interactive_desktop_acceptance.py](file:///D:/codehub/TARS/tests/interactive_desktop_acceptance.py), [interactive_phase6_vision_acceptance.py](file:///D:/codehub/TARS/tests/interactive_phase6_vision_acceptance.py)) |

---

## 4. Dependency & Control-Flow Maps (Mermaid Diagrams)

### 4.1 Overall System Architecture

```mermaid
flowchart TB
    subgraph Surfaces["User Interaction Surfaces"]
        CLI["Terminal CLI & Rich HUD (main.py)"]
        VoiceIn["VoiceListener + WakeWordDetector"]
        VoiceOut["VoiceSpeaker (SAPI / Edge-TTS / pygame)"]
        Dash["FastAPI + 3D WebGL UI (:8765)"]
    end

    subgraph Cognition["Cognitive & Planning Core"]
        Brain["TARSAgent (core/brain.py)"]
        FastPaths["Fast-Path Dispatch Tables (core/fast_paths.py)"]
        Orch["TaskOrchestrator (core/orchestrator.py)"]
        Planner["Planner & TaskState (core/planner.py / core/task_state.py)"]
        VisionLoop["VisualDesktopController & Vision (core/visual_agent.py / core/vision.py)"]
    end

    subgraph Models["LLM Abstraction & Routing"]
        Prov["LLMProvider (core/llm_provider.py)"]
        Bed["BedrockClaudeBackend (Converse + Cache + Vision)"]
        OAI["OpenAICompatibleBackend (Groq / NVIDIA NIM)"]
    end

    subgraph State["Persistence & Governance"]
        Mem["MemoryStore SQLite WAL v3 (core/memory.py)"]
        Sched["ReminderScheduler APScheduler (core/scheduler.py)"]
        WAState["WhatsAppStateManager (core/whatsapp_state.py)"]
        Cfg["ConfigLoader & SafetyValidator"]
        Audit["Audit Log (logs/tool_calls.jsonl)"]
    end

    subgraph Execution["Execution Engines (118 Tools)"]
        Term["Terminal (PowerShell / cmd list-args)"]
        Desktop["OS / Win32 GUI / UIA / Smart Interaction"]
        Files["Filesystem & Zip"]
        Web["Playwright Brave CDP / Persistent Profile"]
        External["WhatsApp Desktop / Gmail / Calendar"]
    end

    CLI --> Brain
    VoiceIn --> CLI
    Brain --> FastPaths
    Dash <-->|"/api/* & /ws/voice"| Brain
    Dash <--> VoiceOut
    CLI --> VoiceOut

    Brain -->|"118-tool Registry + Confirmation Gate"| Execution
    Brain -->|Audit| Audit
    Brain <--> Mem
    Brain --> Orch
    Orch <--> Planner
    Orch <--> Mem
    Orch --> Prov
    Prov --> Bed
    Prov --> OAI
    Orch --> VisionLoop
    VisionLoop --> Desktop
    VisionLoop --> Prov
    Sched --> VoiceOut
    Cfg --> Execution
    Cfg --> Prov
    WAState <--> External
```

### 4.2 Brain -> Orchestrator -> Planner -> Tools Execution Flow

```mermaid
flowchart TD
    In(["User Command (Voice / CLI / Dashboard)"]) --> AddUser["memory.add_message('user', prompt)"]
    AddUser --> Cancel{"is_task_cancelled()?"}
    Cancel -->|Yes| Reset["reset_cancellation() & Return Cancelled"]
    Cancel -->|No| Pend{"pending_confirmation != None?"}
    Pend -->|Yes & Affirmative| Grant["Execute Stored Tool (confirmation_granted=True)"]
    Pend -->|Yes & Non-Affirmative| Deny["Clear pending_confirmation & Return Cancelled"]
    Pend -->|No| CompoundQ{"Compound/Follow-up Trigger Phrase?"}
    CompoundQ -->|Yes| PreOrch["orchestrator.run_orchestrated_task()"]
    PreOrch -->|"Success or Steps Ran"| MemSave["Save Assistant Turn & Return"]
    CompoundQ -->|No| FastPath["execute_fast_path(agent, prompt) (<1 ms)"]
    FastPath -->|Matched| MemSave
    FastPath -->|Unmatched| FreeKB{"Simple Info Query (who/what/explain)?"}
    FreeKB -->|"Hit DuckDuckGo/Wiki"| MemSave
    FreeKB -->|Miss| RunOrch["TaskOrchestrator.run_orchestrated_task() / plan_and_execute_task()"]

    subgraph OrchFlow["TaskOrchestrator Internals"]
        RunOrch --> FU["1. resolve_follow_up() / Compound FS / Compound Browser"]
        FU -->|No Match| Amb{"2. assess_request_ambiguity()?"}
        Amb -->|Ambiguous| Ask["Return Clarification Question"]
        Amb -->|Concrete| ToolSel["3. Select Core (25) + Domain Packs"]
        ToolSel --> Mode{"Structured Plan or ReAct Loop?"}
        Mode -->|"plan_and_execute_task"| JSONPlan["Single-Shot JSON Plan -> _execute_plan_state()"]
        JSONPlan --> Checkpoint["SQLite active_task_checkpoints + verify_action"]
        Checkpoint -->|"Step Failed (replans_used==0)"| Replan["build_replan_prompt() -> Tail Steps"]
        Mode -->|"run_orchestrated_task"| Loop["LLMProvider.run_tool_agent_loop() -> Failover"]
    end

    JSONPlan --> Gate
    Loop --> Gate
    Gate{"TARSAgent.execute_tool() Confirmation Gate"}
    Gate -->|"Shell/Safety Denied"| Blocked["Return BLOCKED / INVALID SHELL ARGUMENTS"]
    Gate -->|"Needs Approval & No Callback"| StorePend["Set pending_confirmation & Halt"]
    Gate -->|"Approved / Non-Gated"| Exec["Run Canonical Tool (+ authorized_execution if Shell)"]
    Exec --> Wrap{"Tool in UNTRUSTED_TOOLS?"}
    Wrap -->|Yes| Tag["Wrap body/content/text in untrusted_content tags"]
    Wrap -->|No| Finalize["Persist working_context + task_snapshots + checkpoint"]
    Tag --> Finalize
    Finalize --> MemSave
```

### 4.3 LLM Provider & Failover Routing

```mermaid
flowchart TD
    Init["LLMProvider.__init__(provider, model)"] --> ReadYAML["Read config/settings.yaml via core/config_loader"]
    ReadYAML --> Select{"Active Provider"}
    Select -->|"groq (Production Default)"| Groq["OpenAICompatibleBackend -> api.groq.com/openai/v1 (openai/gpt-oss-20b)"]
    Select -->|"nvidia"| Nvidia["OpenAICompatibleBackend -> integrate.api.nvidia.com/v1 (nemotron-3.5-lightning-30b-a3b)"]
    Select -->|"bedrock (Explicit Only)"| Bedrock["BedrockClaudeBackend -> AWS Converse API (ap-south-1, global.anthropic.claude-opus-4-5-20251101-v1:0)"]

    Exec["orchestrator: Primary run_tool_agent_loop()"] --> Probe{"Primary available() & Not in Pause?"}
    Probe -->|Yes| CallPrim["Run Primary Tool Loop (max_iterations=10)"]
    Probe -->|No| CheckFB
    CallPrim --> SideEff{"Succeeded, Cancelled, or Tool Side Effects Happened?"}
    SideEff -->|Yes| ReturnRes(["Return _honest_llm_result() (Never Repeat Mutated Calls)"])
    SideEff -->|"No Side Effects (HTTP/Auth/Timeout Fail)"| CheckFB["_get_fallback_providers()"]

    CheckFB --> Dis{"TARS_DISABLE_PROVIDER_FAILOVER == 1?"}
    Dis -->|Yes| FailRet(["Return Primary Error Honestly"])
    Dis -->|No| FBCand{"Next Configured Fallback (groq / nvidia)"}
    FBCand -->|"bedrock Blocked Unless TARS_ALLOW_BEDROCK_FALLBACK==1 or YAML Lists bedrock"| SkipBed["Skip Bedrock Silently"]
    FBCand -->|"Available & Vision-Compatible (if image_paths)"| CallFB["Run Fallback Tool Loop"]
    CallFB -->|Succeeded| ReturnRes
    CallFB -->|Failed| FailRet
```

### 4.4 Vision Feedback Loop (`core/vision.py` & `core/visual_agent.py`)

```mermaid
flowchart TD
    Goal(["Visual Goal / run_visual_task(goal, max_attempts)"]) --> Init["VisualDesktopController.run()"]
    Init --> Pre["Capture Screen -> _capture_screenshot() + UIA active title"]
    Pre --> LoopCheck{"attempt < max_attempts & not cancelled?"}
    LoopCheck -->|No| Fail["Return Honest Failure / Max Attempts Reached"]
    LoopCheck -->|Yes| Analyze["_analyze_scene(): Route to explicit provider -> bedrock -> gemini -> openrouter"]
    Analyze --> Prep["core/vision.prepare_image_payload() (Resize <=1280px, <=400KB, SHA-256 Cache)"]
    Prep --> Parse["parse_visual_scene() -> JSON Scene State"]
    Parse --> Modal{"Sensitive Modal or unexpected_screen?"}
    Modal -->|Yes| Halt["Return halted_unexpected_screen + Ask Confirmation"]
    Modal -->|No| Achieved{"goal_achieved == true?"}
    Achieved -->|Yes| Success["Return Success + Total Metrics"]
    Achieved -->|No| SafeCheck{"action_type in SAFE_VISUAL_ACTIONS & Not Repeating Loop?"}
    SafeCheck -->|No| Reject["Return Halted (Unsafe / Loop Detected)"]
    SafeCheck -->|Yes| Act["_execute_safe_action() via TARSAgent Safety Gate"]
    Act --> Post["Capture Fresh After-Screenshot"]
    Post --> Diff["compute_image_diff_ratio() (64x64 Grayscale Diff + SHA-256)"]
    Diff -->|"screen_changed == false (2x Consecutive)"| Recovery["Stall Check / Refocus Target Window / Fail Honestly"]
    Diff -->|"screen_changed == true"| LoopCheck
```

### 4.5 Memory Persistence & Retrieval (`core/memory.py`)

```mermaid
flowchart LR
    subgraph Writers["Concurrent Thread Callers"]
        Main["main.py Loop"]
        Orch["TaskOrchestrator"]
        Dash["FastAPI /api/* Threads"]
    end

    Lock["threading.RLock() + sqlite3 timeout=5.0"]
    WAL["SQLite memory.db (WAL Mode, synchronous=NORMAL, busy_timeout=5000, Schema v3)"]

    subgraph Tables["SQLite Schema Tables"]
        Hist["conversation_history (id, timestamp, role, content, tool_calls)"]
        Mem["user_memories (key, value JSON, updated_at)"]
        Ctx["working_context (scope, payload JSON, updated_at)"]
        Snap["task_snapshots (id, timestamp, request, objective, plan_source, success, steps_json, context_json)"]
        Ckpt["active_task_checkpoints (task_id, updated_at, request, objective, state_json, status)"]
        Meta["schema_meta (key, value='3')"]
    end

    Score["Hybrid Relevance Scorer (+3.0 Phrase +2.5 Token Overlap +1.0 Prefix +0.25 Recency)"]

    Writers --> Lock --> WAL
    WAL --> Hist & Mem & Ctx & Snap & Ckpt & Meta
    Mem & Hist & Snap --> Score --> Consumers(["Orchestrator / Fast Paths / Dashboard"])
```

### 4.6 Voice Interaction & Barge-In Flow

```mermaid
flowchart TD
    Boot["Voice Init: config/settings.yaml + Env"] --> WWCheck{"WakeWordDetector.is_porcupine_active()?"}
    WWCheck -->|"True (Key + .ppn Configured)"| Porc["PyAudio 16kHz Frame Stream -> Porcupine Process"]
    WWCheck -->|"False ('unavailable')"| DirectListen["Acoustic VAD Listen Loop"]
    Porc -->|Detected| Listen

    Listen["VoiceListener.listen_once() (Persistent PyAudio Stream)"] --> Gate{"duration >= 0.22s & peak_rms >= floor?"}
    Gate -->|Noise / Too Short| Timeout(["Return None, timeout"])
    Gate -->|Speech Captured| STT{"stt_engine Order"}
    STT -->|"auto / elevenlabs"| ELS["ElevenLabs Scribe HTTP"]
    STT -->|"auto / groq"| GroqSTT["Groq whisper-large-v3-turbo (WAV 16kHz)"]
    STT -->|"Local / Fallback"| LocalW["faster-whisper (int8 CPU) -> openai-whisper -> Google STT"]
    GroqSTT & LocalW & ELS --> Norm["_is_whisper_hallucination() + normalize_voice_command()"]
    Norm --> Brain["TARSAgent.run_agent_loop()"]
    Brain --> Reply["Sanitize Markdown -> VoiceSpeaker.speak()"]

    subgraph TTS["VoiceSpeaker Synthesis & Barge-In"]
        Reply --> Seq["Increment _utterance_seq (Cancel Prior)"]
        Seq --> Engine{"TTS Backend Selection"}
        Engine -->|"fast_voice (Default)"| SAPI["Windows Female SAPI (Zira)"]
        Engine -->|"--neural-voice / edge-tts"| Synth["ElevenLabs / VoiceStudio / Edge-TTS (en-US-JennyNeural) -> PyAV 30Hz Envelope -> pygame"]
        Synth & SAPI --> Barge["VoiceBargeInMonitor (Grace Period 0.7s, Sustained Frames >=5) + Keyboard Poll"]
        Barge -->|Triggered| Stop["speaker.stop() Instantly Halts Audio"]
    end
```

### 4.7 Browser Automation & Crash Recovery Flow

```mermaid
flowchart TD
    Call(["Browser Tool Call (navigate, search, extract, click, type, tabs, web_search)"]) --> Wrapper["_run_with_browser_recovery(action_fn)"]
    Wrapper --> Ensure["_ensure_browser()"]
    Ensure --> Live{"Existing _page != None & not is_closed()?"}
    Live -->|Yes| Ping["_page.evaluate('1') Probe"]
    Ping -->|OK| UsePage["Return Active _page"]
    Ping -->|Throws| Reset1["_reset_browser_state()"]
    Live -->|No| InitPW["Start sync_playwright()"]
    Reset1 --> InitPW

    InitPW --> CDP{"TCP 127.0.0.1:9222 Open?"}
    CDP -->|Yes| Attach["connect_over_cdp() -> mode='cdp'"]
    CDP -->|No| Persist{"TARS_BROWSER_PROFILE_DIR or TARS_PERSISTENT_BROWSER==1?"}
    Persist -->|Yes| LaunchPersist["launch_persistent_context(Brave) -> mode='persistent_profile'"]
    Persist -->|No| LaunchEph["Launch Ephemeral Brave / Chrome / Chromium -> mode='ephemeral'"]

    Attach & LaunchPersist & LaunchEph --> RunAction["Execute action_fn(page)"]
    UsePage --> RunAction
    RunAction -->|Success| Done(["Return Structured Tool Result"])
    RunAction -->|Exception| IsRec{"_is_recoverable_browser_error()? (TargetClosedError / disconnected)"}
    IsRec -->|No| RaiseErr(["Return Structured Error"])
    IsRec -->|Yes| Recover["_reset_browser_state() -> Fresh _ensure_browser() -> Retry Once"]
    Recover --> Done
```

---

## 5. Comprehensive Subsystem Documentation (Subsystems A – L)

### Subsystem A — Overall System Architecture

1. **Purpose:** Coordinates voice, terminal CLI, and web interfaces with hybrid local fast paths, multi-provider cloud reasoning, OS/GUI/browser/external execution engines, persistent SQLite memory, and safety verification gates on Windows.
2. **Architecture:** Event-driven request pipeline anchored around a shared `TARSAgent` instance initialized once at boot in [main.py](file:///D:/codehub/TARS/main.py) or lazily via `get_agent()` in [dashboard/server.py](file:///D:/codehub/TARS/dashboard/server.py). Supports three runtime modes: default hands-free voice + Rich HUD + `:8765` WebGL dashboard, typed CLI (`--text` / `--text-only`), and standalone FastAPI server (`run_dashboard.py`).
3. **Important Files:** [main.py](file:///D:/codehub/TARS/main.py) (`555` LOC), [run_dashboard.py](file:///D:/codehub/TARS/run_dashboard.py) (`68` LOC), [core/\_\_init\_\_.py](file:///D:/codehub/TARS/core/__init__.py), [tools/\_\_init\_\_.py](file:///D:/codehub/TARS/tools/__init__.py), [config/settings.yaml](file:///D:/codehub/TARS/config/settings.yaml), [requirements.txt](file:///D:/codehub/TARS/requirements.txt).
4. **Internal Dependencies:** Entrypoints bind `core.brain.TARSAgent`, `core.voice_listener.VoiceListener`, `core.voice_speaker.VoiceSpeaker`, `dashboard.server`, `core.config_loader`, `core.scheduler`, and `tools`.
5. **Communication Between Components:** Synchronous Python method calls on `TARSAgent.run_agent_loop()`, background daemon threads for APScheduler alarms, Uvicorn dashboard HTTP/WebSocket (`/ws/voice` polling speaker RMS envelope at ~50 Hz / sending every `<=0.25s`), and cooperative `threading.Event` cancellation across `tools/verification.py`.
6. **Current Implementation Status:** **`Integration tested`** overall; `S1`–`S4` GUI control **`End-to-end verified`** interactively in prior `WinSta0\Default` session; **`253/253`** CI tests passing.
7. **Tests & Verification Evidence:** `python main.py --diagnostics` (`valid=True`), `python -m unittest ...` across `14` modules (`253` tests, `98.473s`), Priority 6 `560`-op soak benchmark (`0` thread errors).
8. **Known Limitations:** Designed specifically for single-user interactive Windows 10/11 desktops (`win32gui`, `pycaw`, `SAPI`, `pywinauto` UIA). Non-interactive sandbox sessions (`WinSta0\exebox-*`) isolate GUI visibility from host applications.
9. **Future Improvements:** Unify dashboard CORS origins (`:8765`), strip UTF-8 BOM from `run_dashboard.py` & `dashboard/__init__.py`, package Windows service/tray launcher, and complete `WinSta0\Default` Phase 6 interactive sign-off.

### Subsystem B — Brain Architecture

1. **Purpose:** Central cognitive front door enforcing confirmation safety rules, maintaining audit logs, executing `<1 ms` deterministic commands offline without API spend, routing ambiguous/WhatsApp contextual utterances safely, and handing novel/complex intents to `TaskOrchestrator`.
2. **Architecture:** `TARSAgent` ([core/brain.py](file:///D:/codehub/TARS/core/brain.py)) initializes `settings.yaml`, `MemoryStore`, `TaskOrchestrator`, `build_system_prompt()`, `WhatsAppStateManager`, and `tool_registry` (`118` tools). Its `run_agent_loop()` follows strict ordered stages: (0) cancellation check, (0b) `pending_confirmation` two-turn resolution (`is_affirmative()`), (1) pre-routing compound/follow-up phrase bypass directly to orchestrator, (2) `_autonomous_local_execute()` delegating to declarative tables and matchers in [core/fast_paths.py](file:///D:/codehub/TARS/core/fast_paths.py), (2b) zero-key `get_free_knowledge()` for factual queries (excluding desktop/WhatsApp verbs), (3) `TaskOrchestrator.run_orchestrated_task()`, and (4) explicit `"Standing by..."` fallback.
3. **Important Files:** [core/brain.py](file:///D:/codehub/TARS/core/brain.py) (`742` LOC), [core/fast_paths.py](file:///D:/codehub/TARS/core/fast_paths.py) (`1,040` LOC), [core/personality.py](file:///D:/codehub/TARS/core/personality.py) (`66` LOC).
4. **Internal Dependencies:** Imports `core.memory`, `core.orchestrator`, `core.personality`, `core.scheduler`, `core.whatsapp_state`, `core.fast_paths` (lazy import inside `_autonomous_local_execute`), `tools`, `tools.google_workspace_tools`, `tools.terminal_tools.authorized_execution`, and `tools.verification`.
5. **Communication Between Components:** Owns `self.orchestrator` and `self.memory`; exposes `execute_tool()` as the single audited execution chokepoint used by both `core/fast_paths.py` and `TaskOrchestrator._llm_tool_executor()`; shares `self.whatsapp_state` across fast paths, orchestrator, and prompt injection.
6. **Current Implementation Status:** **`Integration tested`** / **`Live tested`** (offline routing, fast paths, confirmation gate, WhatsApp guardrails).
7. **Tests & Verification Evidence:** [tests/test_tools.py](file:///D:/codehub/TARS/tests/test_tools.py) (`54` tests incl. `TestConfirmationGate`), [tests/test_interaction_tools.py](file:///D:/codehub/TARS/tests/test_interaction_tools.py) (`58` tests), [tests/test_enhancements.py](file:///D:/codehub/TARS/tests/test_enhancements.py) (`TestFastPaths` `9` tests).
8. **Known Limitations:** `core/fast_paths.py` still holds `1,040` LOC of ordered regex dispatch functions after its extraction from `brain.py`; misordered conversational phrasings can still shadow novel intents if they match a broad pattern before reaching `TaskOrchestrator`.
9. **Future Improvements:** Gradually migrate complex parameterized regexes (`_match_files_network_power`, `_match_whatsapp_and_launch`) into pure model-driven tool calls as higher-quota primary LLMs are adopted.

### Subsystem C — Orchestrator Architecture

1. **Purpose:** Plans, filters tools for, executes, verifies, checkpoints, adapts, and recovers multi-step tasks across LLM ReAct loops, structured JSON plans, deterministic compound flows, and secondary provider failover.
2. **Architecture:** `TaskOrchestrator` ([core/orchestrator.py](file:///D:/codehub/TARS/core/orchestrator.py)) exposes `100` model-facing tools (`MODEL_TOOL_NAMES`) partitioned cleanly into `CORE_TOOL_NAMES` (`25`) plus `7` intent-triggered domain packs (`BROWSER_TOOL_NAMES` `12`, `GOOGLE_WS_TOOL_NAMES` `6`, `REMINDER_TOOL_NAMES` `3`, `WINDOW_APP_TOOL_NAMES` `12`, `INPUT_SCREEN_TOOL_NAMES` `17`, `SYSTEM_CTRL_TOOL_NAMES` `10`, `WHATSAPP_MODEL_TOOLS` `15`), plus a compact `44`-tool `OLLAMA_TOOL_NAMES` subset. Provides two planning paths: `run_orchestrated_task()` (follow-up/compound handlers -> `assess_request_ambiguity` -> multi-turn `run_tool_agent_loop` with failover -> `_honest_llm_result`) and `plan_and_execute_task()` (single-shot structured JSON plan -> `_execute_plan_state()` with live SQLite checkpoints, per-step `verify_action`, `sig_counts` loop cap `<=2` allowing post-fix verification re-runs, and bounded `1`-shot adaptive replanning via `build_replan_prompt`), plus `resume_interrupted_task()`.
3. **Important Files:** [core/orchestrator.py](file:///D:/codehub/TARS/core/orchestrator.py) (`1,533` LOC), [core/planner.py](file:///D:/codehub/TARS/core/planner.py), [core/task_state.py](file:///D:/codehub/TARS/core/task_state.py), [tools/verification.py](file:///D:/codehub/TARS/tools/verification.py).
4. **Internal Dependencies:** Depends on `core.llm_provider`, `core.personality.build_runtime_context`, `core.planner`, `core.task_state`, `core.vision.multimodal_loop_context`, `core.memory.MemoryStore`, `tools` (for canonical schema extraction), and `tools.verification`.
5. **Communication Between Components:** Wraps tool execution through `_llm_tool_executor()` (enforcing WhatsApp uncertain-send block, allowed-tool check, `TARSAgent.execute_tool()`, and list/string normalization into dicts); restores and persists `context` and checkpoints into `agent.memory`; exposed live via `dashboard/server.py` `/api/tasks` and `/api/status`.
6. **Current Implementation Status:** **`Integration tested`** (structured plan/execute, adaptive replanning, post-fix test re-runs, crash resume, canonical schema proxy, failover honesty).
7. **Tests & Verification Evidence:** [tests/test_phase7_reasoning.py](file:///D:/codehub/TARS/tests/test_phase7_reasoning.py) (`4/4`), [tests/test_bedrock_provider.py](file:///D:/codehub/TARS/tests/test_bedrock_provider.py) (`test_11`, `test_13` 100% pack partition), [tests/test_priority2_3_recovery.py](file:///D:/codehub/TARS/tests/test_priority2_3_recovery.py) (`test_01`–`03`), [tests/test_priority4_to_6_autonomy.py](file:///D:/codehub/TARS/tests/test_priority4_to_6_autonomy.py) (`test_01`), and Priority 6 `40` plan + `20` resume soak cycles (`0` errors).
8. **Known Limitations:** `execute_compound_filesystem_task()` and `execute_compound_browser_task()` remain regex-intercepted fast compound flows inside `run_orchestrated_task()` ahead of the LLM; adaptive replanning is capped at `replans_used == 0` (`1` replan per execution) and `max_steps=8`.
9. **Future Improvements:** Retire hardcoded compound regex flows in `orchestrator.py` once primary LLM quota supports `plan_and_execute_task()` cleanly on every compound query.

### Subsystem D — LLM Provider Architecture

1. **Purpose:** Provides a uniform, telemetry-instrumented interface across **Groq**, **NVIDIA NIM**, and **Amazon Bedrock Claude** with schema conversion, prompt caching, circuit breakers, cost tracking, and explicit capability reporting.
2. **Architecture:** [core/llm_backends.py](file:///D:/codehub/TARS/core/llm_backends.py) defines `BaseLLMBackend`, `BedrockClaudeBackend` (Converse & ConverseStream via `boto3` + local AWS credential pre-check avoiding `2s` EC2 IMDS stalls, `cachePoint` injection when prefix `>=4000` chars, native `toolResult` image blocks, tier pricing), and `OpenAICompatibleBackend` (delegating to Groq/NVIDIA `openai.OpenAI` clients). [core/llm_provider.py](file:///D:/codehub/TARS/core/llm_provider.py) wraps backend selection reading [settings.yaml](file:///D:/codehub/TARS/config/settings.yaml) first, persists transient model pauses to `logs/model_health.json`, strips `[tools: ...]` & `<think>` tags, filters HTTP `200` gateway product notices (`is_gateway_notice()`), enforces `_loop_guard()` (`requires_confirmation` or `>=3` tool failures), and exports JSON Schemas/Bedrock `toolSpec`s.
3. **Important Files:** [core/llm_provider.py](file:///D:/codehub/TARS/core/llm_provider.py) (`1,166` LOC), [core/llm_backends.py](file:///D:/codehub/TARS/core/llm_backends.py) (`1,252` LOC), [core/config_loader.py](file:///D:/codehub/TARS/core/config_loader.py) (`137` LOC).
4. **Internal Dependencies:** `llm_backends.py` imports `core.vision` and `tools.verification`; `llm_provider.py` imports `core.llm_backends`, `core.config_loader`, `core.vision`, and `tools.verification`.
5. **Communication Between Components:** Instantiated by `TaskOrchestrator` (primary `self.llm` + lazy `self._fallback_providers`); queried for status/switching by `dashboard/server.py` (`/api/status`, `/api/providers`, `/api/switch-provider`) and `main.py --diagnostics`.
6. **Current Implementation Status:** **`Live tested`** across all three backends: Groq `openai/gpt-oss-20b` (`3/3` compact), NVIDIA `nemotron-3.5-lightning-30b-a3b` (`3/3`), Bedrock `claude-opus-4-5` (`12/12` Stage 2+5 + `2/2` vision), and Bedrock `claude-sonnet-4-6` (`1/1`). Note legacy `claude-sonnet-4-5-20250929-v1:0` returned `ResourceNotFoundException` in `ap-south-1` (`Legacy` restricted on account).
7. **Tests & Verification Evidence:** [tests/test_bedrock_provider.py](file:///D:/codehub/TARS/tests/test_bedrock_provider.py) (`13/13`), [tests/test_config_and_debt.py](file:///D:/codehub/TARS/tests/test_config_and_debt.py) (`5/5`), plus recorded live Stage 2/5 & routing benchmarks (`-61.5%` Opus cost via prompt caching + tool pack filtering).
8. **Known Limitations:** Default `groq` (`openai/gpt-oss-20b`) free tier enforces `8,000` TPM / `200,000` TPD limits and occasionally emits malformed tool JSON (`400 tool_use_failed`); `Bedrock` `streaming=true` is implemented via `converse_stream` in `BedrockClaudeBackend` but `settings.yaml` defaults `streaming: false` and `OpenAICompatibleBackend` uses synchronous non-streaming calls. Neither default `groq` nor default `nvidia` model supports multimodal vision inputs.
9. **Future Improvements:** Add Groq paid-tier or vision-model profile option, wire token streaming feedback to Rich/WebGL HUD, and evaluate Claude `4.6` Sonnet/Opus latency/cost profiles.

### Subsystem E — Vision Architecture

1. **Purpose:** Gives TARS verified visual screen understanding and bounded closed-loop visual desktop control without silent paid billing or hallucinated multimodal support on text-only LLMs.
2. **Architecture:**
   * **Preprocessing & Capabilities ([core/vision.py](file:///D:/codehub/TARS/core/vision.py)):** `detect_vision_capability()` strictly whitelists vision-capable models (`bedrock` Claude 3/4/Nova, Gemini `1.5/2.0/2.5/3`, Groq Llama-4/3.2-vision, NVIDIA `-vl`/Cosmos, OpenRouter vision models). `prepare_image_payload()` validates real pixel data via Pillow (`0`-byte/text files rejected), resizes to `max_edge=1280`, compresses PNG->JPEG under `max_bytes=400_000`, hashes raw + encoded bytes (`SHA-256`), and memoizes `16` items in a thread-safe LRU `OrderedDict`. Tracks active multimodal tool loops via `_MULTIMODAL_LOOP_ACTIVE` `ContextVar` to avoid nested `inspect_screen` vision billing inside `toolResult` turns.
   * **Visual Execution & Verification ([core/visual_agent.py](file:///D:/codehub/TARS/core/visual_agent.py)):** `compute_image_diff_ratio()` compares `64x64` thumbnails + SHA-256 byte identity (<`5 ms`); `VisualDesktopController.run()` executes `capture -> _analyze_scene -> modal/safety check (UNEXPECTED_MODAL_KEYWORDS & SAFE_VISUAL_ACTIONS) -> _execute_safe_action -> fresh screenshot -> diff & loop detection (2x no-change stall / repeated action guard)` bounded by `max_attempts`. Exposes `visual_verify` and `run_visual_task` tools, plus native `_analyze_with_vision_provider()` adapters (`bedrock`, `gemini`, `openrouter`).
   * **Screen Tool Routing ([tools/gui_tools.py](file:///D:/codehub/TARS/tools/gui_tools.py)):** `take_screenshot()` captures GDI screen; `inspect_screen()` returns dimensions, mouse coords, active UIA controls, and attaches vision analysis only when explicitly permitted (`provider=="bedrock"` or explicit `GEMINI_API_KEY`/`OPENROUTER_API_KEY`, never silent Bedrock spend during Groq defaults), falling back cleanly to offline UIA metadata on invalid/empty screenshots.
3. **Important Files:** [core/vision.py](file:///D:/codehub/TARS/core/vision.py) (`466` LOC), [core/visual_agent.py](file:///D:/codehub/TARS/core/visual_agent.py) (`971` LOC), [tools/gui_tools.py](file:///D:/codehub/TARS/tools/gui_tools.py).
4. **Internal Dependencies:** `vision.py` has zero internal deps; `visual_agent.py` imports `core.vision` and `tools.verification` (plus lazy `core.llm_provider`, `core.brain`, `tools.*`); `gui_tools.py` lazily imports `core.vision`, `core.visual_agent`, `tools.ui_automation`.
5. **Communication Between Components:** `BedrockClaudeBackend.run_tool_loop()` auto-attaches screenshot paths returned by `take_screenshot`/`inspect_screen`/`describe_screen`/`visual_verify` into Converse `toolResult.content` with SHA-256 deduplication; `run_visual_task` is registered in `TARSAgent.tool_registry` & `INPUT_SCREEN_TOOL_NAMES`.
6. **Current Implementation Status:** **`Live tested`** (Bedrock Converse vision `V1`+`V2` `$0.03281`, unit suite **`28/28`** with Bedrock tests); live Windows interactive desktop V1–V4 runner **`Blocked`** in sandboxed `exebox-*`.
7. **Tests & Verification Evidence:** [tests/test_phase6_vision.py](file:///D:/codehub/TARS/tests/test_phase6_vision.py) (`15/15` tests), [tests/interactive_phase6_vision_acceptance.py](file:///D:/codehub/TARS/tests/interactive_phase6_vision_acceptance.py) (`V1`–`V4` written, gated in `logs/interactive_phase6_vision_results.json`).
8. **Known Limitations:** Offline text extraction for non-UIA canvas/Electron controls has no bundled Tesseract/RapidOCR binary yet (`_ocr_find_element` only activates if external OCR is installed); live desktop closed-loop controller `V4` requires unlocked `WinSta0\Default` verification.
9. **Future Improvements:** Execute `--with-bedrock` acceptance on unlocked `WinSta0\Default`; add bundled WinRT `Windows.Media.Ocr` or RapidOCR lightweight offline text recognizer.

### Subsystem F — Memory Architecture

1. **Purpose:** Thread-safe SQLite persistence across restarts for multi-turn conversation history, user preferences/facts, orchestrator working context, completed task snapshots, and crash-recoverable active task checkpoints.
2. **Architecture:** `MemoryStore` ([core/memory.py](file:///D:/codehub/TARS/core/memory.py)) manages `memory.db` (`SCHEMA_VERSION = 3`) behind a `threading.RLock()` and SQLite `PRAGMA journal_mode=WAL`, `PRAGMA synchronous=NORMAL`, `PRAGMA busy_timeout=5000` (`timeout=5.0`, `check_same_thread=False`). Defines `6` tables:
   * `conversation_history (id, timestamp, role, content, tool_calls)`
   * `user_memories (key, value, updated_at)`
   * `working_context (scope, payload, updated_at)`
   * `task_snapshots (id, timestamp, request, objective, plan_source, success, steps_json, context_json)`
   * `active_task_checkpoints (task_id, updated_at, request, objective, state_json, status)`
   * `schema_meta (key, value)`
   Hybrid retrieval (`_score_relevance`) ranks preferences, recent `250` messages, and recent `120` snapshots via exact phrase (`+3.0`), tokenized overlap (`+2.5`), prefix tolerance (`+1.0`), and exponential age decay (`+0.25 / (1 + age_h/24)`).
3. **Important Files:** [core/memory.py](file:///D:/codehub/TARS/core/memory.py) (`509` LOC), [core/task_state.py](file:///D:/codehub/TARS/core/task_state.py).
4. **Internal Dependencies:** Zero internal dependencies (pure stdlib `sqlite3`, `json`, `threading`).
5. **Communication Between Components:** Owned by `TARSAgent.memory` and set via `set_default_memory()`; tools `remember_fact` / `forget_fact` / `search_memory` write/read `user_memories` and snapshots; `TaskOrchestrator` restores/saves `working_context` (`orchestrator`), records snapshots on finalization, and writes live `active_task_checkpoints` per step; `dashboard/server.py` queries `memory.db` directly for `/api/history` and `/api/preferences` and calls `orchestrator.get_interrupted_tasks()` for `/api/tasks` & `/api/diagnostics`.
6. **Current Implementation Status:** **`Integration tested`** (concurrent multi-thread stress, restart recovery, and soak verified).
7. **Tests & Verification Evidence:** [tests/test_phase8_memory.py](file:///D:/codehub/TARS/tests/test_phase8_memory.py) (`4/4`), [tests/test_priority2_3_recovery.py](file:///D:/codehub/TARS/tests/test_priority2_3_recovery.py) (`test_03` crash resume), [tests/test_priority4_to_6_autonomy.py](file:///D:/codehub/TARS/tests/test_priority4_to_6_autonomy.py) (`test_03`), Priority 6 soak (`320` 4-thread concurrent WAL ops, `p50=0.136 ms`, `PRAGMA integrity_check == [["ok"]]`, `0` errors).
8. **Known Limitations:** Token/phrase lexical matching only—no vector/embedding semantic index; `search_history` scans the latest `250` rows and `search_task_snapshots` scans the latest `120` rows rather than SQLite FTS5; live `D:\codehub\TARS\memory.db` (`~6.09 MB`) retains historical logs without automated retention compaction.
9. **Future Improvements:** Add optional SQLite FTS5 virtual table or embedding index and configurable `conversation_history` pruning/archival.

---

### Subsystems G – L (Planning, Desktop, Browser, Voice, Integrations, Security & Ops)

### Subsystem G — Planning & Scheduling Architecture

1. **Purpose:** Decomposes ambiguous or multi-step natural-language objectives into concrete, schema-validated tool execution plans, clarifies missing parameters instead of guessing blindly, tracks step execution across crashes, and runs persistent scheduled timers/reminders.
2. **Architecture:**
   * **Task Planning ([core/planner.py](file:///D:/codehub/TARS/core/planner.py)):** Runs `assess_request_ambiguity()` before cloud LLM invocation to catch bare referential deletions (`"delete that file"`), missing file context (`"read the first file"`), or recipient-less messaging commands (`"send it"`). `build_planning_prompt()` formats up to `45` compact `name(sig): doc` tool entries + recent context for single-shot JSON planning (`PLANNER_SYSTEM_PROMPT`); `parse_task_plan()` extracts fenced/bare JSON and rejects hallucinated tool names outside `allowed_tools`; `build_replan_prompt()` formulates targeted tail recovery steps from failure traces.
   * **Execution State ([core/task_state.py](file:///D:/codehub/TARS/core/task_state.py)):** Defines `TaskStep` (`index, description, tool, args, status, result, error, attempts, verification, verify_check`) and `TaskState` (`task_id` UUID default, `steps`, `current_index`, `completed`, `failed`, `context`, `plan_source`, `clarification_*`) with clean `to_dict()` / `from_dict()` checkpoint round-tripping.
   * **Persistent Scheduling ([core/scheduler.py](file:///D:/codehub/TARS/core/scheduler.py)):** `ReminderScheduler` wraps `APScheduler` `BackgroundScheduler` (`SQLAlchemyJobStore` + SQLite WAL `reminder_metadata` table under `RLock` in `reminders.db`) supporting seconds/minutes/hours timers and speaking alerts through `_alert_callback`.
3. **Important Files:** [core/planner.py](file:///D:/codehub/TARS/core/planner.py) (`207` LOC), [core/task_state.py](file:///D:/codehub/TARS/core/task_state.py) (`166` LOC), [core/scheduler.py](file:///D:/codehub/TARS/core/scheduler.py) (`237` LOC).
4. **Internal Dependencies:** Pure stdlib (`planner.py`, `task_state.py`) + `apscheduler`/`sqlalchemy` (`scheduler.py`); zero circular dependencies.
5. **Communication Between Components:** Consumed by `TaskOrchestrator` (`plan_and_execute_task`, `_execute_plan_state`, `resume_interrupted_task`); `main.py` registers `speaker.speak` via `set_alert_callback()`; `dashboard/server.py` exposes active reminders via `/api/reminders`.
6. **Current Implementation Status:** **`Integration tested`** across planner decomposition, ambiguity clarification, restart resume, post-failure replanning, and concurrent reminder creation/cancellation.
7. **Tests & Verification Evidence:** [tests/test_phase7_reasoning.py](file:///D:/codehub/TARS/tests/test_phase7_reasoning.py) (`4/4`), [tests/test_phase8_memory.py](file:///D:/codehub/TARS/tests/test_phase8_memory.py) (`test_02`), [tests/test_phase2.py](file:///D:/codehub/TARS/tests/test_phase2.py) (`test_scheduler_reminders_and_persistence`), [tests/test_priority2_3_recovery.py](file:///D:/codehub/TARS/tests/test_priority2_3_recovery.py) (`test_01`–`03`), [tests/test_priority4_to_6_autonomy.py](file:///D:/codehub/TARS/tests/test_priority4_to_6_autonomy.py) (`test_01`).
8. **Known Limitations:** `build_planning_prompt` caps tool descriptions sent to single-shot JSON planning at `45` entries (`tool_lines[:45]`); `TARSAgent.run_agent_loop` routes complex commands via `run_orchestrated_task()` (ReAct loop), whereas `plan_and_execute_task()` is invoked explicitly by orchestration callers/APIs rather than being the automatic default for all chat turns.
9. **Future Improvements:** Auto-promote multi-step compound prompts into `plan_and_execute_task()` with live dashboard WebSocket progress streaming; add auto-recovery prompt on TARS startup when `get_interrupted_tasks()` is non-empty.

### Subsystem H — Desktop Automation Architecture

1. **Purpose:** Operates native Windows applications reliably—launching apps cleanly, manipulating windows, simulating verified mouse/keyboard input, managing clipboard/filesystems/archives, inspecting UIA trees, and detecting unresponsive apps before hanging.
2. **Architecture:**
   * **OS & Process Control ([tools/os_tools.py](file:///D:/codehub/TARS/tools/os_tools.py)):** `COMMON_APPS` dictionary (`~56` apps/web targets + difflib typo resolution), stdio-isolated `subprocess.Popen` wrapper (`_wrap_detached_start_cmd` with process cleanup), Explorer `CabinetWClass` launch verification, `psutil` CPU/RAM/disk/battery/process telemetry, `pycaw` audio COM control + PowerShell fallback, WMI screen brightness, Win32 `MonitorFromWindow` + `SetWindowPos` multi-monitor window snapping (`snap_window`), virtual desktop shortcuts, and `send2trash` recoverable deletion.
   * **GUI Input & Window Health ([tools/gui_tools.py](file:///D:/codehub/TARS/tools/gui_tools.py)):** `pyautogui` (`FAILSAFE=True`) mouse moves/clicks with `_verify_cursor_reached()` post-action readback (`<=4 px`/`6 px`), `_settle_exact_cursor()` Win32 fallback, `validate_foreground_typing_target()` blocking `hwnd=0` or desktop shell targets before `type_text`, Win32 `ShowWindow` (`maximize_active_window` / `minimize_active_window` with `IsIconic` verify), fuzzy window matching, and Win32 `IsHungAppWindow` (`check_application_health()` + refusal in `focus_window()`).
   * **Semantic UIA & Smart Helpers ([tools/ui_automation.py](file:///D:/codehub/TARS/tools/ui_automation.py), [tools/interaction_tools.py](file:///D:/codehub/TARS/tools/interaction_tools.py)):** `pywinauto` UIA element enumeration (`get_active_window`, `get_ui_elements`, `click_ui_element`, `type_into_ui_element`, `wait_for_condition`), `smart_click` (UIA + search-bar `Ctrl+K`/address-bar + largest image + Save `Ctrl+S`), `smart_type` (Unicode clipboard + `Ctrl+V` with foreground checks), and `smart_search`.
   * **Filesystem & Approved Terminal ([tools/filesystem_tools.py](file:///D:/codehub/TARS/tools/filesystem_tools.py), [tools/terminal_tools.py](file:///D:/codehub/TARS/tools/terminal_tools.py)):** Protected-path-checked UTF-8 `read_file`/`write_or_append_file`, missing-parent diagnostics, traversal-safe `zip_or_unzip`, PowerShell UTF-8 runner, and `cmd.exe /c` list-arg (`shell=False`) runner gated by `_central_confirmation_active` `ContextVar`.
3. **Important Files:** [tools/os_tools.py](file:///D:/codehub/TARS/tools/os_tools.py) (`1,220` LOC), [tools/gui_tools.py](file:///D:/codehub/TARS/tools/gui_tools.py) (`960` LOC), [tools/ui_automation.py](file:///D:/codehub/TARS/tools/ui_automation.py) (`368` LOC), [tools/interaction_tools.py](file:///D:/codehub/TARS/tools/interaction_tools.py) (`746` LOC), [tools/filesystem_tools.py](file:///D:/codehub/TARS/tools/filesystem_tools.py) (`546` LOC), [tools/terminal_tools.py](file:///D:/codehub/TARS/tools/terminal_tools.py) (`231` LOC).
4. **Internal Dependencies:** `interaction_tools.py` composes `os_tools`, `gui_tools`, `ui_automation`, `browser_automation`, `browser_tools`, and `whatsapp_desktop`; `terminal_tools.py` depends on `tools.safety` and `core.config_loader`.
5. **Communication Between Components:** Registered in `TARSAgent.tool_registry`; `execution.auto_focus_window`, `execution.powershell_timeout_seconds`, and `execution.safety_strict_mode` read dynamically from `core/config_loader.py`.
6. **Current Implementation Status:** **`End-to-end verified`** (`WinSta0\Default` `S1`–`S4` acceptance); **`Unit tested`** for `IsHungAppWindow` hung-window detection/focus refusal.
7. **Tests & Verification Evidence:** [tests/interactive_desktop_acceptance.py](file:///D:/codehub/TARS/tests/interactive_desktop_acceptance.py) (`4/4` PASS in `WinSta0\Default`, screenshot `1920x1200`), [tests/test_tools.py](file:///D:/codehub/TARS/tests/test_tools.py) (`54/54`), [tests/test_interaction_tools.py](file:///D:/codehub/TARS/tests/test_interaction_tools.py) (`58/58`), [tests/test_enhancements.py](file:///D:/codehub/TARS/tests/test_enhancements.py), [tests/test_priority2_3_recovery.py](file:///D:/codehub/TARS/tests/test_priority2_3_recovery.py) (`test_04`).
8. **Known Limitations:** Cannot inject real GUI input from isolated `WinSta0\exebox-*` service/sandbox desktops into `WinSta0\Default`; canvas/DirectX apps without Win32 UIA trees rely on coordinate/visual actions (`VisualDesktopController`).
9. **Future Improvements:** Add lightweight local Windows OCR (`Windows.Media.Ocr`) fallback for unlabeled custom-rendered controls; automate periodic cleanup of `screenshots/` capture artifacts.

### Subsystem I — Browser Architecture

1. **Purpose:** Enables DOM-level web navigation, authenticated session attachment via Brave CDP or persistent profiles, form entry, search result selection, multi-tab management, and automatic recovery from crashed Playwright pages/browsers.
2. **Architecture:**
   * **Playwright Session Manager ([tools/browser_automation.py](file:///D:/codehub/TARS/tools/browser_automation.py)):** Maintains module-level `_playwright`, `_browser`, `_context`, `_page`, `_browser_mode` (`"disconnected"` | `"cdp"` | `"persistent_profile"` | `"ephemeral"`), and `_active_profile_dir`, with `atexit.register(browser_close)`. `_ensure_browser()` probes existing `_page.evaluate("1")`; if missing or dead, checks TCP `127.0.0.1:9222` (`TARS_BROWSER_CDP_PORT`) for running Brave CDP, else launches persistent Brave profile (`TARS_BROWSER_PROFILE_DIR` or `%LOCALAPPDATA%\TARS\BraveProfile` when `TARS_PERSISTENT_BROWSER=1`), else ephemeral Brave -> Chrome -> Playwright Chromium (honoring `execution.enable_browser_headless`).
   * **Crash Recovery Wrapper:** Every Playwright action (`browser_navigate`, `browser_search`, `browser_click_first_result`, `browser_find_elements`, `browser_click_element`, `browser_extract_text`, `browser_type`, `browser_scroll`, `browser_history_nav`, `browser_get_tabs`, `browser_switch_tab`, `web_search`) runs through `_run_with_browser_recovery()`, which detects closed/disconnected targets (`TargetClosedError`, `"browser has been closed"`, `"crashed"`, `"connection closed"`, `"not attached"`) and triggers `_reset_browser_state()` + single clean re-init retry.
   * **Lightweight HTTP/Free Knowledge Tools ([tools/browser_tools.py](file:///D:/codehub/TARS/tools/browser_tools.py)):** Provides zero-browser `open_url()`, DuckDuckGo/Wikipedia instant answers (`300s` cache), `fetch_webpage_summary()`, and `wttr.in` weather.
3. **Important Files:** [tools/browser_automation.py](file:///D:/codehub/TARS/tools/browser_automation.py) (`601` LOC), [tools/browser_tools.py](file:///D:/codehub/TARS/tools/browser_tools.py) (`171` LOC).
4. **Internal Dependencies:** `browser_automation.py` reads `core.config_loader.get_execution_settings()` lazily; `dashboard/server.py` (`/api/diagnostics`) and `main.py --diagnostics` call `get_browser_session_status()`.
5. **Communication Between Components:** Playgrounds/workflows call Playwright tools directly or through `TaskOrchestrator.BROWSER_TOOL_NAMES`; `browser_extract_text` and `fetch_webpage_summary` outputs are wrapped in `<untrusted_content>` by `TARSAgent.execute_tool()`.
6. **Current Implementation Status:** **`End-to-end verified`** (Brave CDP DOM execution in `S4` acceptance & Stage 2 `D2`); crash recovery & persistent profile **`Unit tested`**.
7. **Tests & Verification Evidence:** [tests/interactive_desktop_acceptance.py](file:///D:/codehub/TARS/tests/interactive_desktop_acceptance.py) (`S4` `SIGNED_OFF_DOM`), [tests/test_agent_acceptance.py](file:///D:/codehub/TARS/tests/test_agent_acceptance.py), [tests/test_enhancements.py](file:///D:/codehub/TARS/tests/test_enhancements.py), [tests/test_phase9_to_11_hardening.py](file:///D:/codehub/TARS/tests/test_phase9_to_11_hardening.py) (`test_03`), [tests/test_priority2_3_recovery.py](file:///D:/codehub/TARS/tests/test_priority2_3_recovery.py) (`test_05`), and Priority 6 `40` mock crash-recovery cycles.
8. **Known Limitations:** Playwright `sync_api` holds thread-local event loop state (`asyncio` warning observed earlier when mixed with `asyncio.run` on same thread before test isolation); CDP port `9222` is only active when user starts Brave with `--remote-debugging-port=9222` (`cdp_listening: false` in offline probe). Note global `_page`/`_context` design assumes single active automated session.
9. **Future Improvements:** Add optional user-triggered Brave CDP launcher helper script and multi-session context isolation if parallel web subagents are introduced.

### Subsystem J — Voice Architecture

1. **Purpose:** Provides hands-free continuous voice capture, low-latency STT, wake-word readiness, female-enforced neural/SAPI TTS, WebGL orb speech telemetry, and instant keyboard + acoustic barge-in interruption.
2. **Architecture:**
   * **Voice Listener ([core/voice_listener.py](file:///D:/codehub/TARS/core/voice_listener.py)):** Maintains reusable PyAudio stream (`_open_stream()` / `close_stream()`), calibration (`calibrate()` draining `150 ms` DC transient), dynamic energy/noise clamping (`duration >= 0.22s`, `peak_rms >= floor`), multi-tier STT (`ElevenLabs Scribe` -> `Groq whisper-large-v3-turbo` over persistent `requests.Session` -> local `faster-whisper` int8 CPU -> `openai-whisper` -> `Google Web Speech`), hallucination guard (`_is_whisper_hallucination()`), phonetic command normalization (`"tap"` -> `"tab"`, `"clothes"` -> `"close"`), `reinit_microphone()`, and `health_check()`. Python 3.12+ PyAudio `distutils` warnings suppressed cleanly inside `_init_audio()`.
   * **Wake Word ([core/wake_word.py](file:///D:/codehub/TARS/core/wake_word.py)):** `WakeWordDetector` initializes `pvporcupine` when `PICOVOICE_ACCESS_KEY` + valid keywords/`TARS_WAKE_KEYWORD_PATH` exist; otherwise sets `engine_name = "unavailable"` (explicitly refusing to masquerade simple RMS noise as wake-word authentication).
   * **Voice Speaker ([core/voice_speaker.py](file:///D:/codehub/TARS/core/voice_speaker.py)):** Enforces female presets (`DEFAULT_FEMALE_VOICE = "en-US-JennyNeural"` or female SAPI `Zira` via `_enforce_female_edge_voice` & `_pick_female_sapi_voice`). Serializes utterances via `_seq_lock` & `_utterance_seq` so newer speech cancels prior playback. Supports offline SAPI (`fast_voice=True`, `<20 ms`), `edge-tts` MP3 synthesis with transient retry, optional ElevenLabs key rotation / local VoiceStudio auto-launch (`_ensure_voicestudio_running`), `pygame.mixer` playback, `PyAV` 30 Hz normalized waveform envelope extraction (`current_voice_state()`), and `VoiceBargeInMonitor` (`0.7s` grace period + sustained frames `>=5`, energy threshold `>=1200`) alongside Windows `msvcrt` keyboard tap polling.
3. **Important Files:** [core/voice_listener.py](file:///D:/codehub/TARS/core/voice_listener.py) (`741` LOC), [core/voice_speaker.py](file:///D:/codehub/TARS/core/voice_speaker.py) (`893` LOC), [core/wake_word.py](file:///D:/codehub/TARS/core/wake_word.py) (`171` LOC).
4. **Internal Dependencies:** `voice_listener.py` imports `core.wake_word`; `voice_speaker.py` reads `core.config_loader.get_voice_settings()`.
5. **Communication Between Components:** Driven by `main.py`; `dashboard/server.py` shares `_voice_speaker` and `_mic_muted` flag for `/api/mic` mute toggling & `/ws/voice` 30 Hz orb animation; `core/scheduler.py` fires reminder audio via `_alert_callback`.
6. **Current Implementation Status:** **`Live tested`** across real TTS synthesis (`edge-tts`) -> PyAV resampling -> live Groq Whisper transcription (`684.22 ms`), plus `18` detected Windows audio endpoints and `health_check()`; physical microphone capture & live acoustic barge-in remain **`Blocked`** in non-interactive harnesses.
7. **Tests & Verification Evidence:** Live `run_priority5_probes.py` round-trip (`"Open Notepad and check system status."`), [tests/test_enhancements.py](file:///D:/codehub/TARS/tests/test_enhancements.py) (`TestVoiceListenerSpeedAndFallback` & `TestFemaleSingleVoiceSpeaker`), [tests/test_phase9_to_11_hardening.py](file:///D:/codehub/TARS/tests/test_phase9_to_11_hardening.py), [tests/test_priority2_3_recovery.py](file:///D:/codehub/TARS/tests/test_priority2_3_recovery.py) (`test_07`), Priority 6 `20` reinit/health cycles.
8. **Known Limitations:** `speech_recognition` / `aifc` / `audioop` stdlib modules are deprecated in Python 3.12 and removed in 3.13 (`warnings` suppression in `_init_audio` and import guards buy compatibility until replaced with native `sounddevice` / `pyaudio` PCM framing); Porcupine `.ppn` keyword model for `"TARS"` is not configured (`wake=unavailable`).
9. **Future Improvements:** Execute interactive hardware check (`python main.py --test-mic`), train/supply custom `"TARS"` `.ppn` Porcupine keyword, and remove Python 3.13 dependency on `SpeechRecognition` `aifc`/`audioop`.

### Subsystem K — External Integrations & Web Dashboard

1. **Purpose:** Integrates TARS safely with external communication channels (WhatsApp Desktop, Gmail, Google Calendar) and exposes a real-time 3D holographic browser console for remote supervision and confirmation approvals.
2. **Architecture:**
   * **WhatsApp Desktop ([tools/whatsapp_desktop.py](file:///D:/codehub/TARS/tools/whatsapp_desktop.py), [core/whatsapp_state.py](file:///D:/codehub/TARS/core/whatsapp_state.py)):** Strictly isolates native `WhatsApp.Root.exe` UWP/WebView2 windows (`is_whatsapp_desktop_window()` rejects browsers). `WhatsAppStateManager` tracks `intended`, `observed`, and `verified` states under `RLock`, resolves ordinals/pronouns (`"first chat"`, `"the other one"`, `"his"`), enforces search-before-guess ambiguity prompts, and blocks duplicate resends on unconfirmed deliveries (`has_recent_uncertain_send()`). Delivery requires full composer text verification + tri-state header verification (`VERIFIED` vs `MISMATCH` vs `UNKNOWN`). Aliases (`config/whatsapp_aliases.json`) normalize STT mishearings (`"shafyy"`). `send_whatsapp_message` & `reply_to_message` sit inside `CONFIRMATION_TOOLS` when model-initiated (`_grant_fast_path_confirmation` limited to explicit user fast-path sends).
   * **Google Workspace ([tools/google_workspace_tools.py](file:///D:/codehub/TARS/tools/google_workspace_tools.py)):** Authenticates via `config/credentials.json` + `config/google_token.json` (`gmail.readonly`, `calendar.readonly`, `calendar.events` scopes; note earlier `f47c711` removed `gmail.send` from `SCOPES`—see Known Limitations below). Exposes `list_unread_emails`, `search_emails`, `read_email`, `send_email`, `list_upcoming_events`, `create_calendar_event`; writes (`send_email`, `create_calendar_event`) require explicit user confirmation.
   * **Web Dashboard ([dashboard/server.py](file:///D:/codehub/TARS/dashboard/server.py), [dashboard/static/index.html](file:///D:/codehub/TARS/dashboard/static/index.html)):** FastAPI app exposing health, status, voice WebSocket (`/ws/voice` 30 Hz orb amplitude), `/api/mic` sync, `/api/chat` (`_agent_lock` serialized), `/api/confirm` & `/api/confirm/pending` (`60s` blocking event bridge), `/api/providers` & `/api/switch-provider`, `/api/tasks` (current, history, interrupted checkpoints, snapshots), `/api/diagnostics`, `/api/history`, `/api/preferences`, `/api/reminders`, `/api/tool-logs`, and `/api/screenshot`.
3. **Important Files:** [tools/whatsapp_desktop.py](file:///D:/codehub/TARS/tools/whatsapp_desktop.py) (`2,350` LOC), [core/whatsapp_state.py](file:///D:/codehub/TARS/core/whatsapp_state.py) (`761` LOC), [config/whatsapp_aliases.json](file:///D:/codehub/TARS/config/whatsapp_aliases.json), [tools/google_workspace_tools.py](file:///D:/codehub/TARS/tools/google_workspace_tools.py) (`322` LOC), [dashboard/server.py](file:///D:/codehub/TARS/dashboard/server.py) (`474` LOC), [dashboard/static/index.html](file:///D:/codehub/TARS/dashboard/static/index.html).
4. **Internal Dependencies:** `whatsapp_desktop.py` calls `core.whatsapp_state`, `tools.gui_tools`, `tools.os_tools` (honoring `tools.interaction_tools` test patches via `_it_module()`); `dashboard/server.py` imports `core.brain`, `core.scheduler`, `tools`, `core.config_loader`, `tools.browser_automation`.
5. **Communication Between Components:** `TARSAgent` syncs `last_whatsapp_contact` and SQLite `last_whatsapp_message` preference; `main.py` registers shared `speaker`, `agent`, and `_voice_runtime_active` into `dashboard.server` and waits for `_ui_opened_event` to synchronize the spoken intro greeting.
6. **Current Implementation Status:** **`Live tested`** (Gmail read `list_unread_emails`); **`Blocked`** (Calendar `list_upcoming_events` `403 accessNotConfigured`, live WhatsApp window across `exebox-*`); **`Integration tested`** (Dashboard FastAPI endpoints, WhatsApp state machine).
7. **Tests & Verification Evidence:** [tests/test_whatsapp_agent.py](file:///D:/codehub/TARS/tests/test_whatsapp_agent.py) (`12/12`), [tests/test_interaction_tools.py](file:///D:/codehub/TARS/tests/test_interaction_tools.py) (`58/58` incl. tri-state & confirmation), [tests/test_priority2_3_recovery.py](file:///D:/codehub/TARS/tests/test_priority2_3_recovery.py) (`test_06`), `run_priority5_probes.py` live probes.
8. **Known Limitations:** (1) `calendar-json.googleapis.com` is disabled in GCP project `811131216494` (`403`); (2) `SCOPES` in `google_workspace_tools.py` omits `gmail.send` (`f47c711` removed it—re-consent with `gmail.send` scope will be needed if sending emails live); (3) [dashboard/server.py](file:///D:/codehub/TARS/dashboard/server.py#L31-L36) CORS `allow_origins` lists `8000`/`3000` rather than default `8765`, and `_dashboard_confirm` currently uses global `_confirm_pending` (single-session assumption); (4) WhatsApp UIA typing relies on WebView2 `Chrome_RenderWidgetHostHWND` + clipboard paste when UIA `Text` control rejects direct typing.
9. **Future Improvements:** Update dashboard CORS to include `127.0.0.1:8765` / `localhost:8765`, enable Google Calendar API in Cloud Console, and test live WhatsApp flows in `WinSta0\Default`.

### Subsystem L — Security & Operational Architecture

1. **Purpose:** Enforces defense-in-depth safety against destructive OS commands, untrusted prompt-injection payloads, silent billing/credential leaks, and configuration drift, backed by startup validation, structured audit logging, and automated Windows CI.
2. **Architecture:**
   * **Defense-in-Depth Safety Gate:**
     * *Layer 1 (`tools/safety.py` & `config/safety_rules.json`):* Whitespace/case-normalized substring blocks (`format c:`, `diskpart`, `bcdedit`, `reg delete hklm`, fork bombs), protected-path deletion checks (`C:\Windows`, `C:\Program Files*`), and sensitive regex confirmation patterns (`rmdir /s`, `rm -rf`, `git reset --hard`, `shutdown`). Fail-closed on empty/non-string inputs.
     * *Layer 2 (`TARSAgent._validate_shell_arguments` & `_execute_tool_inner` in `core/brain.py`):* Rejects non-dict args, extra keys, or empty commands before execution; strips any forged `_confirmed` key; enforces `CONFIRMATION_TOOLS` (`14` tools spanning `DESTRUCTIVE_TOOLS`, `remember_fact`/`forget_fact`, `WHATSAPP_EXTERNAL_WRITE_TOOLS`, `GOOGLE_EXTERNAL_WRITE_TOOLS`) via synchronous `confirmation_callback` or two-turn `pending_confirmation` (`is_affirmative()`).
     * *Layer 3 (`tools/terminal_tools.py:authorized_execution` `ContextVar` & `cmd.exe` list-args):* Terminal functions reject sensitive commands unless invoked inside `TARSAgent`'s central `authorized_execution()` context (`shell=False` list args for `cmd.exe`), preventing raw direct-call bypasses; `write_or_append_file` & `delete_file_or_folder` independently check protected system paths.
     * *Layer 4 (Prompt Injection Wrapper):* Wraps outputs from `UNTRUSTED_TOOLS` (`read_email`, `fetch_webpage_summary`, `browser_extract_text`, `read_file`) inside `<untrusted_content>...</untrusted_content>` tags before returning to any LLM.
   * **Operational Diagnostics, Audit Logging & CI:** Every `execute_tool()` appends JSON records (stripping private `_` keys) to `logs/tool_calls.jsonl`; LLM/Bedrock errors write secrets-free diagnostics to `logs/tars.log`; [core/config_loader.py](file:///D:/codehub/TARS/core/config_loader.py) `validate_startup_config()` checks YAML, `safety_rules.json`, and free disk space; `python main.py --diagnostics` validates all subsystems at CLI boot; [.github/workflows/ci.yml](file:///D:/codehub/TARS/.github/workflows/ci.yml) runs startup config checks + all `14` regression test modules on `windows-latest` with `TARS_DISABLE_PROVIDER_FAILOVER=1`.
3. **Important Files:** [tools/safety.py](file:///D:/codehub/TARS/tools/safety.py) (`83` LOC), [config/safety_rules.json](file:///D:/codehub/TARS/config/safety_rules.json), [tools/verification.py](file:///D:/codehub/TARS/tools/verification.py) (`146` LOC), [core/config_loader.py](file:///D:/codehub/TARS/core/config_loader.py) (`137` LOC), [core/brain.py](file:///D:/codehub/TARS/core/brain.py), [tools/terminal_tools.py](file:///D:/codehub/TARS/tools/terminal_tools.py), [.github/workflows/ci.yml](file:///D:/codehub/TARS/.github/workflows/ci.yml).
4. **Internal Dependencies:** `config_loader.py` is dependency-free; `safety.py` is standalone; `brain.py` wires safety rules, confirmation gate, `authorized_execution`, and JSONL audit log together.
5. **Communication Between Components:** Every fast-path, ReAct loop, visual action, and compound orchestrator step flows through `TARSAgent.execute_tool()`. `/api/diagnostics` in `dashboard/server.py` surfaces live `validate_startup_config()` state over HTTP.
6. **Current Implementation Status:** **`Integration tested`** (safety, confirmations, startup validator, audit log, Windows CI workflow).
7. **Tests & Verification Evidence:** [tests/test_tools.py](file:///D:/codehub/TARS/tests/test_tools.py) (`TestConfirmationGate` `17` methods), [tests/test_config_and_debt.py](file:///D:/codehub/TARS/tests/test_config_and_debt.py) (`5/5`), [tests/test_phase9_to_11_hardening.py](file:///D:/codehub/TARS/tests/test_phase9_to_11_hardening.py) (`test_02`, `test_04`), live `python main.py --diagnostics`, full `253/253` suite.
8. **Known Limitations:** `launch_application()` still uses `subprocess.Popen(cmd, shell=True)` for MS Store URI/explorer shell targets (`start spotify:`, etc.), although mitigated via `COMMON_APPS`/target resolution; `.github/workflows/ci.yml` executes on GitHub Actions `windows-latest`, which cannot test physical `WinSta0\Default` GUI apps/audio hardware (`interactive_*.py` kept separate). `dashboard/requirements.txt` lists `fastapi`/`uvicorn` while `httpx` (`TestClient` runtime dep) is installed explicitly in CI rather than pinned in `dashboard/requirements.txt`.
9. **Future Improvements:** Replace `shell=True` `start <uri>` in `launch_application` with Win32 `ShellExecuteW` / `os.startfile` where applicable; add `logs/tars.log` / `logs/tool_calls.jsonl` log rotation.

---

## 6. Architecture Decision Records (ADRs)

| ADR | Problem | Alternatives Considered | Chosen Approach & Why | Trade-Offs, Consequences & Reversibility |
|---|---|---|---|---|
| **ADR-001: Keep Groq Primary & Disable Silent Bedrock Auto-Failover** | Groq free tier hits `8K` TPM / `200K` TPD caps on large prompts, while Bedrock Opus 4.5 (`$5/$25` per 1M) passes `12/12` benchmarks reliably. | (a) Switch YAML default directly to Bedrock Opus 4.5; (b) Auto-failover Groq -> Bedrock whenever Groq throttles; (c) Keep Groq primary + NVIDIA fallback, requiring explicit opt-in (`provider="bedrock"` / `TARS_ALLOW_BEDROCK_FALLBACK=1`) for Bedrock. | **Chose (c):** Preserves zero-cost default configuration while giving deterministic paid escalation via explicit selection or Dashboard switcher. | Zero surprise AWS spend during accidental Groq 429s; multi-step autonomy uses Groq (within schema-filtered limits) unless caller selects Bedrock. **Fully reversible** via `config/settings.yaml`. |
| **ADR-002: Intent-Scoped Domain Tool Filtering + Bedrock CachePoints** | Sending all `100` tool schemas (`32.3k` chars) inflated latency and token cost (`$1.34` per 12 tasks on Opus) and overwhelmed Groq `8K` TPM. | (a) Expose `<=15` tools globally (breaks capability); (b) Dynamic embeddings lookup; (c) Core (`25`) + `7` keyword/context-matched domain packs + static/live system split `cachePoint`. | **Chose (c):** Guarantees `100%` of `MODEL_TOOL_NAMES` remain reachable via partition invariance while cutting payload `62–73%` and Opus cost **`-61.5%`**. | Relies on trigger word coverage (`_WHATSAPP_TRIGGERS`, etc.); overridable anytime with `TARS_DISABLE_TOOL_FILTERING=1`. **Easily reversible.** |
| **ADR-003: Modular Dispatch Tables (`core/fast_paths.py`) + Structured Planning** | A `1,302`-LOC inline regex pile inside `core/brain.py` hid bugs, swallowed novel requests, and duplicated orchestration logic. | (a) Delete fast paths completely (adds `1–3s` cloud latency per volume/tab click); (b) Full NLU classifier; (c) Extract pre-compiled declarative tables into `core/fast_paths.py` (<1 ms offline ops) + add `core/planner.py` (`TaskPlan`) & `core/task_state.py`. | **Chose (c):** Keeps sub-millisecond voice responsiveness for frequent desktop hotkeys while cutting `brain.py` `-1,279` LOC and cleanly decoupling structured planning. | Compound regexes inside `fast_paths.py` & `orchestrator.py` must stay anchored so conversational requests fall through cleanly. **Reversible via git checkpoint.** |
| **ADR-004: SQLite WAL v3 + In-Process `RLock` Over Per-Call Connections or External DB** | Concurrent access from `main.py`, FastAPI threads, and `APScheduler` caused SQLite race hazards; crashes left mid-step state lost in RAM. | (a) Switch to Postgres/Redis; (b) Open/close connection on every query; (c) Keep zero-dependency SQLite with `WAL`, `synchronous=NORMAL`, `busy_timeout=5000`, `RLock`, and `active_task_checkpoints` (`SCHEMA_VERSION=3`). | **Chose (c):** Zero external infrastructure, `0.136 ms` median concurrent write latency, `PRAGMA integrity_check == ok` under 4-thread soak, and clean cross-restart crash resume. | Single-machine local concurrency only (not distributed across hosts). **Schema migrations idempotent & backward-compatible.** |
| **ADR-005: Bounded Adaptive Replan With Post-Fix Re-Test Budget (`sig_counts <= 2`)** | Strict duplicate signature blocking (`cand_sig in tried_sigs`) prevented adaptive replans from re-running `unittest` / `run_powershell` after editing a buggy source file, yet removing loop guards risks infinite retry storms. | (a) Never allow previously run `(tool, args)` again; (b) Unlimited retries; (c) Block immediate repeated failures when `not tail_steps` (no intervening fix), and enforce global cap `sig_counts[sig] < 2`. | **Chose (c):** Enables diagnose -> fail (`exit 1`) -> patch -> re-test (`exit 0`) workflows while mathematically bounding every `(tool, args)` pair to at most `2` executions. | Complex iterative refinement requiring `>=3` runs of the exact same command signature must split or escalate after `2` runs. **Trivially tunable.** |
| **ADR-006: Native Bedrock Converse `toolResult` Images + Text-Only Refusal** | Previous `inspect_screen()` imported dead `omniroute` helpers and ignored Bedrock Converse native multimodal blocks, while text-only models risked receiving image bytes blindly. | (a) Force base64 OCR on all providers; (b) Send images unconditionally; (c) Explicit `detect_vision_capability()`, PIL resize/compress + SHA-256 cache (`core/vision.py`), Converse `image` blocks + deduplication in `toolResult`, plus native Gemini/OpenRouter adapters in `visual_agent.py`. | **Chose (c):** Honest capability gating (`groq` & `nvidia` default refuse images clearly instead of crashing/lying) and zero duplicate image bytes across agent turns. | Text-only sessions rely on UIA metadata unless caller sets `provider="bedrock"` or passes explicit `vision_provider`. **Reversible.** |
| **ADR-007: Strict `WinSta0\Default` Interactive Session Gate in Acceptance Runners** | Windows agent sandboxes run in isolated `WinSta0\exebox-*` desktops where `SetCursorPos`/`EnumWindows`/screen capture fail silently or see empty desktops. | (a) Bypass session checks or mock acceptance tests as "verified"; (b) Gate both [interactive_desktop_acceptance.py](file:///D:/codehub/TARS/tests/interactive_desktop_acceptance.py) and [interactive_phase6_vision_acceptance.py](file:///D:/codehub/TARS/tests/interactive_phase6_vision_acceptance.py) on `GetProcessWindowStation` + `OpenInputDesktop` == `"Default"`, returning exit `2` (`BLOCKED_BY_SANDBOX_DESKTOP`) cleanly otherwise. | **Chose (b):** Prevents false production sign-offs while ensuring real desktop sign-off evidence is indisputable (`0px` drift, real `1920x1200` screenshots). | Interactive GUI acceptance requires user execution on unlocked physical desktop; CI runs mocked/unit/integration suites separately. **Non-negotiable policy.** |
| **ADR-008: Unified Multi-Layer Confirmation Gate & `ContextVar` Shell Execution** | LLMs could attempt to supply `_confirmed=True` args or call `terminal_tools` directly/unsafely, or click sensitive WhatsApp chats on partial header matches. | (a) Rely only on system prompt instructions; (b) Enforce central gate inside `TARSAgent._execute_tool_inner()`, strip `_confirmed`, enforce `SafetyValidator` + `authorized_execution()` `ContextVar`, `cmd` `shell=False`, `<untrusted_content>` tags, and tri-state `VERIFIED`/`MISMATCH`/`UNKNOWN` WhatsApp header checks. | **Chose (b):** Even a prompt-injected or hallucinating model cannot execute unconfirmed destructive/external actions or target wrong contacts. | Adds a deliberate 2-turn confirmation latency on sensitive/external writes (`14` `CONFIRMATION_TOOLS`). **Core security invariant.** |
| **ADR-009: Female-Enforced Voice Identity & Explicit Porcupine Availability** | Earlier builds alternated between male SAPI/Edge voices (`David`/`GuyNeural`), leaked PyAudio deprecation warnings, and presented amplitude spikes as "wake word active". | (a) Keep generic RMS trigger labeled as wake word; (b) Enforce female TTS presets (`en-US-JennyNeural`/`Zira`), PyAudio warning suppression, live TTS -> PyAV -> Groq Whisper verification, and mark `WakeWordDetector.engine_name = "unavailable"` whenever Porcupine `.ppn`/key is unset. | **Chose (b):** Consistent voice persona, clean Python 3.12 runtime, honest diagnostics, and safe hands-free direct VAD fallback when Porcupine is absent. | Users wanting true offline `"TARS"` wake-word gating must provide `PICOVOICE_ACCESS_KEY` + `.ppn`. **Reversible via env vars.** |
| **ADR-010: Browser Session Recovery & `IsHungAppWindow` Focus Pre-Check** | Hung Windows apps cause `SetForegroundWindow` calls to stall, and closed Brave/Chromium Playwright targets crashed subsequent DOM actions with `TargetClosedError`. | (a) Let OS/Playwright calls raise unhandled exceptions; (b) Guard `focus_window()` / `check_application_health()` with Win32 `IsHungAppWindow` and wrap all Playwright DOM/tab/search calls in `_run_with_browser_recovery()` with live `evaluate("1")` probing. | **Chose (b):** Prevents cascading automation freezes on hung apps and transparently recovers Playwright sessions in 1 retry. | Non-recoverable selector/argument errors still surface fast without triggering unnecessary browser relaunches. **Reversible per module.** |

---

## 7. Known Discrepancies Between Legacy Reports & Live Implementation

| Artifact / Document | Stale Statement / Assumption | Actual Verified Reality (`2026-11-29`) |
|---|---|---|
| [README.md](file:///D:/codehub/TARS/README.md) (`L128`, `L139`, `L158`, `L162`) | Lists failover `OpenRouter -> Gemini -> OmniRoute -> Ollama`; cites `GuyNeural`; states **`116` tools** (heading) & **`96` tools** (dashboard); launches dashboard on `--port 8080`; cites `103+` tests. | Active chat backends are **`bedrock`**, **`groq`**, and **`nvidia`** only (`OpenRouter`/`OmniRoute`/`Gemini`/`Ollama` chat loops deleted in `b66334f`); female **`en-US-JennyNeural` / `Zira`** is enforced; **`118` registered tools** (`100` model-exposed); `main.py` & `run_dashboard.py` default to **`127.0.0.1:8765`**; **`253`** unit/integration tests across `14` CI modules. |
| [AGENT_BRIEF.md](file:///D:/codehub/TARS/AGENT_BRIEF.md) & [SESSION_SUMMARY.md](file:///D:/codehub/TARS/SESSION_SUMMARY.md) | Claims `core/brain.py` is `1,810` LOC with `1,302`-LOC `_autonomous_local_execute`, `97` tools, `6` duplicate LLM loops, no CI config, no SQLite lock, `settings.yaml` defaults to `nvidia`, dashboard CORS `allow_origins=["*"]` with broken confirm `False`. | Pre-refactor Nov 27–28 snapshots: `brain.py` is now **`742` LOC** (`fast_paths.py` `1,040` LOC); loops unified (`llm_backends.py`); `.github/workflows/ci.yml` active; SQLite WAL + `RLock` (`v3`); `settings.yaml` defaults to `groq`; dashboard has interactive `/api/confirm`, fixed `/api/status`, `/api/tasks`, `/api/diagnostics`. |
| [dashboard/server.py](file:///D:/codehub/TARS/dashboard/server.py#L31-L36) & [dashboard/README.md](file:///D:/codehub/TARS/dashboard/README.md#L40) | `server.py` `allow_origins` allows `localhost:8000/3000` (omits `:8765`!); `dashboard/README.md` still says "Destructive tool confirmations are denied". | Same-origin browser dashboard works on `http://127.0.0.1:8765`, and interactive `/api/confirm` approval is implemented—only cross-origin JS requests from `:8765` weren't updated in `allow_origins`. |
| [tars_full_architecture_report.md](file:///C:/Users/acer/.gemini/antigravity/brain/3b25ba0f-f83a-4976-947f-07527fd14ac8/tars_full_architecture_report.md) | Snapshots **"All 80 Tools"**, `cmd.exe` with `shell=True`, pre-Bedrock / pre-Phase-6..11 state. | Superseded by **`118` tools**, `cmd.exe` list-args `shell=False`, Bedrock Converse + Vision + Planner + WAL `v3`. |
| [WHATSAPP_INTEGRATION_TEST.md](file:///D:/codehub/TARS/WHATSAPP_INTEGRATION_TEST.md#L12) | Notes `155/156` passing tests (`google_workspace_unauthenticated` failing because credentials didn't exist) on 2026-11-26. | `config/credentials.json` & `config/google_token.json` now exist (`Gmail` live PASS; `Calendar` API disabled in GCP project `811131216494`); all tests pass `253/253`. |

---

## 8. Append-Only Chronological Development Changelog

> **Rule:** Never overwrite or delete rows below. Append new verified entries at the bottom on every meaningful change.

| Date | Phase | Change | Reason | Files | Architecture Impact | Tests | Commit | Checkpoint | Status |
|---|---|---|---|---|---|---|---|---|---|
| 2026-10-24 | Era 1: Inception | Initial repo setup, blueprint, dependencies, core tools (`os/gui/terminal/browser/safety`), `TARSAgent`, `MemoryStore`, voice I/O, Rich HUD, fast paths, Gemini Flash | Establish offline/online voice-controlled Windows agent baseline | `README.md`, `config/*`, `core/*`, `tools/*`, `main.py`, `tests/test_tools.py` | Created modular `TARSAgent` + tool registry + fast-path loop | Initial `test_tools.py` unit checks (`PASSED` per commit history) | `d79e32a`..`41f9211` (`16` commits) | — | Historical (Verified in history) |
| 2026-10-25 | Era 1: Voice & OS Speed | GUI/OS compound controls, pycaw volume, drive/folder Explorer resolution, en-IN acoustic VAD normalization, keyboard & acoustic voice barge-in | Cut 15–30s voice latency & allow mid-sentence speech cutoff | `core/brain.py`, `core/voice_listener.py`, `core/voice_speaker.py`, `tools/os_tools.py`, `tools/gui_tools.py`, `main.py`, `tests/test_tools.py` | Added `VoiceBargeInMonitor` + fast OS tables | Expanded `test_tools.py` | `462baa2`..`d264212` (`6` commits) | — | Verified |
| 2026-11-11 – 11-12 | Era 2: Orchestrator & Workspace | Added `TaskOrchestrator`, `TaskState`, Playwright Brave browser, UIA engine, filesystem tools, smart interaction tools, Porcupine wake word, APScheduler reminders, Gmail/Calendar OAuth, FastAPI dashboard, Ollama local LLM, WhatsApp initial tools | Evolve single-turn CLI assistant into multi-step agent with persistent state & UI | `core/orchestrator.py`, `core/task_state.py`, `core/scheduler.py`, `core/wake_word.py`, `tools/browser_automation.py`, `tools/ui_automation.py`, `tools/interaction_tools.py`, `tools/filesystem_tools.py`, `tools/google_workspace_tools.py`, `tools/verification.py`, `dashboard/*`, `tests/test_phase2.py`, `tests/test_agent_acceptance.py` | Introduced `TaskOrchestrator`, central JSONL audit log, `CONFIRMATION_TOOLS`, web server | `test_phase2.py`, `test_agent_acceptance.py`, `test_interaction_tools.py`, `test_tools.py` | `9a59a70`..`a329fc9` (`24` commits) | — | Verified |
| 2026-11-14 – 11-26 | Era 3: Gateways & WhatsApp Safety | Added/tuned OpenRouter, OmniRoute, gateway-notice filter, circuit breaker, NVIDIA NIM, `Send2Trash`, `faster-whisper`, UIA tri-state (`VERIFIED`/`MISMATCH`/`UNKNOWN`) WhatsApp safety + full composer verification, `test_enhancements.py` | Work around rate/quota drops & guarantee safe WhatsApp delivery | `core/llm_provider.py`, `core/voice_listener.py`, `tools/interaction_tools.py`, `tools/os_tools.py`, `tools/google_workspace_tools.py`, `dashboard/server.py`, `tests/test_enhancements.py` | Added model pause persistence (`model_health.json`), tri-state UIA header safety | `155/156` in `WHATSAPP_INTEGRATION_TEST.md` + real WhatsApp UIA probe | `08188ab`..`cf9e224` (`51` commits) | — | Historical (OpenRouter/OmniRoute chat loops later removed) |
| 2026-11-27 | Era 4: Pre-Refactor Save & Table Refactor | Reverted experimental Silero VAD streaming (`574fde4`, `108d175`) back to `523314b`; executed `AGENT_BRIEF` P0 fast-path dispatch table refactors (inc. 1–10) & female single-voice enforcement (`en-US-JennyNeural`/`Zira`) | Stabilize STT/TTS and begin untangling `1,302`-LOC regex block per `AGENT_BRIEF.md` | `core/brain.py`, `core/voice_speaker.py`, `core/voice_listener.py`, `dashboard/*`, `tools/*`, `tests/*` | Converted inline regexes to dispatch tables; serialized female audio output | `test_tools`, `test_interaction_tools`, `test_enhancements` | `108d175`, `157d5ff`, `453a991`..`0a37be2` | `backup-before-agent-brief` (`157d5ff`) | Verified |
| 2026-11-28 | Era 4–5: HUD, WhatsApp Module, Bedrock & Hardening | 3D Three.js WebGL orb HUD + 30 Hz `/ws/voice` telemetry; interactive dashboard confirmation + CORS; removed dead Ollama/OpenRouter/OmniRoute/Gemini loops leaving Groq + NVIDIA; split out `core/whatsapp_state.py` & `tools/whatsapp_desktop.py`; added `BedrockClaudeBackend` + Converse + `search_memory`; hardened shell validation (`e3c45b6`), canonical schemas (`9c1c25c`), UIA (`3168aa4`) | Deliver responsive holographic UI, deterministic WhatsApp state management, production AWS Bedrock Claude Opus 4.5, and strict security | `core/llm_backends.py`, `core/llm_provider.py`, `core/whatsapp_state.py`, `tools/whatsapp_desktop.py`, `dashboard/*`, `core/brain.py`, `core/orchestrator.py`, `tools/ui_automation.py`, `tests/test_whatsapp_agent.py`, `tests/test_bedrock_provider.py` | Unified `BaseLLMBackend` abstraction; decoupled WhatsApp state from `interaction_tools`; fail-closed shell gate | `test_whatsapp_agent.py` (`12`), `test_bedrock_provider.py`, `test_tools.py`, `test_interaction_tools.py` | `f2fa18d`..`3168aa4` | `checkpoint/before-desktop-acceptance` (`463cbc9`) | Verified |
| 2026-11-29 (early AM) | Era 5: Phase 1–5 Hardening & Desktop Sign-Off | Honesty fixes (`08ae047`), Spotify/compound/hijack fixes (`f135a78`..`70a4127`), Phase 1 `WinSta0\Default` runner (`1748e4d`), Phase 2 cursor readback / foreground check / Explorer `CabinetWClass` / Popen stdio cleanup (`3285223`..`daa71a9`), Phase 3 Bedrock prompt caching & 7-pack domain tool filtering (`3ee0925`), Win32 `SetWindowPos`/`ShowWindow` snap/min/max (`7873d26`), Phase 4 legacy test replacement (`6d791a6`) | Eliminate silent automation lies, solve Windows focus/snap reliability, cut Opus 4.5 costs `-61.5%`, and execute real interactive acceptance | `tools/gui_tools.py`, `tools/os_tools.py`, `tools/interaction_tools.py`, `tools/verification.py`, `core/llm_backends.py`, `core/orchestrator.py`, `tests/interactive_desktop_acceptance.py`, `tests/test_enhancements.py`, `tests/test_tools.py`, `tests/test_bedrock_provider.py` | Domain-partitioned `MODEL_TOOL_NAMES` + Bedrock `cachePoint`; Win32 direct window positioning | **`S1`–`S4` PASS (`4/4`)** on `WinSta0\Default`; **`211/211`** combined CI PASS (`115.527s`); Opus `12/12` (`$1.340890 -> $0.516353`) | `08ae047`..`6d791a6` | `checkpoint/before-phase6-vision` (`6d791a6`) | Verified (`End-to-end verified` GUI) |
| 2026-11-29 (afternoon) | Phase 6: Multimodal Vision | Created `core/vision.py` (PIL resize/cache/capability matrix), Converse `image` + `toolResult` image blocks, removed dead `omniroute` path, created `core/visual_agent.py` (`VisualDesktopController` & `visual_verify`), created `interactive_phase6_vision_acceptance.py` | Give TARS real multimodal desktop understanding and closed-loop verification without silent billing | `core/vision.py`, `core/visual_agent.py`, `core/llm_backends.py`, `core/llm_provider.py`, `core/orchestrator.py`, `core/brain.py`, `tools/__init__.py`, `tools/gui_tools.py`, `tests/test_phase6_vision.py`, `tests/interactive_phase6_vision_acceptance.py` | Added native multimodal tool loop & pixel+vision verification loop | **`225/225`** CI PASS (`107.626s`); Live Bedrock Opus vision `V1`+`V2` PASS (`$0.03281`); desktop runner `BLOCKED_BY_SANDBOX_DESKTOP` | `b0be0b5`..`517ddc5` | `checkpoint/before-config-routing-audit` (`517ddc5`) | Partial (Live vision PASS; Desktop V1-V4 Pending) |
| 2026-11-29 (afternoon) | Config & Routing Audit | Added `core/config_loader.py` wiring all `settings.yaml` keys, changed `run_cmd` to list args `shell=False`, tier Bedrock pricing (Opus/Sonnet/Haiku), benchmarked Groq/NVIDIA/Sonnet 4.6 | Eliminate dead YAML keys, close `shell=True` injection surface, benchmark fallback latency/cost | `core/config_loader.py`, `core/llm_provider.py`, `core/orchestrator.py`, `core/voice_speaker.py`, `tools/terminal_tools.py`, `tools/gui_tools.py`, `tools/browser_automation.py`, `tests/test_config_and_debt.py` | Single authoritative config reader & safe `cmd.exe` list execution | **`230/230`** CI PASS (`86.706s`); NVIDIA `3/3`, Sonnet `4.6` `1/1` (`$0.006819`) | `5ebc694` | `checkpoint/before-phase7-reasoning` (`5ebc694`) | Verified |
| 2026-11-29 (afternoon) | Phase 7: Reasoning & Fast-Path Extraction | Extracted `core/fast_paths.py` (`1,040` LOC), slimmed `core/brain.py` (`-1,279` LOC -> `742` LOC), created `core/planner.py` (`assess_request_ambiguity`, `build_planning_prompt`, `parse_task_plan`), extended `TaskState.from_plan` & `TaskOrchestrator.plan_and_execute_task` | Decouple fast paths cleanly and replace blind guessing with structured JSON plans & clarification gates | `core/fast_paths.py`, `core/brain.py`, `core/planner.py`, `core/task_state.py`, `core/orchestrator.py`, `tests/test_phase7_reasoning.py` | Separated declarative dispatch tables from `TARSAgent` and wired structured planning | **`234/234`** CI PASS (`81.593s`) | `ae9cca1`, `aa3c515` | `checkpoint/before-phase8-memory` (`aa3c515`) | Verified |
| 2026-11-29 (afternoon) | Phase 8: Advanced Memory | Added `RLock`, WAL mode, `busy_timeout=5000` (`SCHEMA_VERSION=2`) to `MemoryStore` & `ReminderScheduler`; added `working_context`, `task_snapshots`, hybrid phrase+token+recency retrieval | Prevent concurrent SQLite errors and retain orchestrator/task state across restarts | `core/memory.py`, `core/scheduler.py`, `core/orchestrator.py`, `tests/test_phase8_memory.py` | Thread-safe WAL DBs + cross-session working context restoration | **`238/238`** CI PASS (`81.501s`); 8-thread stress PASS | `50d3fb0` | `checkpoint/before-phase9-voice` (`50d3fb0`) | Verified |
| 2026-11-29 (afternoon) | Phases 9–11: Voice, Integrations, Ops & CI | Suppressed stdlib warnings, added `reinit_microphone()` & listener/speaker `health_check()`, gated `create_calendar_event`, added Brave persistent profile & `get_browser_session_status`, added `validate_startup_config()`, upgraded `--diagnostics`, created `.github/workflows/ci.yml` | Harden voice diagnostics, persistent web auth, safety completeness, and automated Windows CI | `core/voice_listener.py`, `core/voice_speaker.py`, `core/brain.py`, `core/config_loader.py`, `tools/browser_automation.py`, `main.py`, `.github/workflows/ci.yml`, `tests/test_phase9_to_11_hardening.py` | Full startup readiness checks & automated CI pipeline | **`242/242`** CI PASS (`88.553s`); `python main.py --diagnostics` PASS | `01da123` | `checkpoint/before-autonomy-validation` (`01da123`) | Verified |
| 2026-11-29 (14:18) | Autonomy Validation — Priority 1 | Fixed `_analyze_scene` & `visual_verify` Gemini/OpenRouter native dispatch (`_analyze_with_vision_provider`), exposed `run_visual_task`, added `V4_closed_loop_visual_controller` | Eliminate `groq` coercion bug in visual adapters and wire closed-loop visual execution as an agent tool | `core/visual_agent.py`, `core/brain.py`, `core/orchestrator.py`, `tools/__init__.py`, `tests/test_phase6_vision.py`, `tests/interactive_phase6_vision_acceptance.py` | Full vision provider dispatch & `100`-tool exposure (`MODEL_TOOL_NAMES`) | `28/28` (`test_phase6_vision` + `test_bedrock_provider`); `--with-bedrock` desktop acceptance `BLOCKED_BY_SANDBOX_DESKTOP` | `4d66d31` | `checkpoint/before-priority2-3-recovery` (`4d66d31`) | Partial (Unit tested; V1-V4 Desktop Pending) |
| 2026-11-29 (14:28) | Autonomy Validation — Priorities 2–3 | Bumped `MemoryStore` to `SCHEMA_VERSION=3` (`active_task_checkpoints`), added `TaskState.from_dict`, `build_replan_prompt`, `_execute_plan_state`, `resume_interrupted_task`, `IsHungAppWindow` (`check_application_health`, `focus_window` refusal), `_run_with_browser_recovery` across Playwright tools, fixed `/api/status`, added `/api/tasks` & `/api/diagnostics`, suppressed `distutils` warning in `VoiceListener` | Enable mid-run crash recovery, adaptive replanning, hung-window protection, Playwright auto-recovery, and clean dashboard telemetry | `core/memory.py`, `core/task_state.py`, `core/planner.py`, `core/orchestrator.py`, `tools/gui_tools.py`, `tools/browser_automation.py`, `tools/__init__.py`, `core/brain.py`, `dashboard/server.py`, `core/voice_listener.py`, `tests/test_priority2_3_recovery.py` | Live checkpoint persistence + bounded adaptive recovery + resilient Win32/Playwright guards | **`250/250`** CI PASS (`111.831s`), `7/7` new recovery tests | `aa0a0bb` | `checkpoint/before-priority4-coding` (`aa0a0bb`) | Verified (Unit & Integration) |
| 2026-11-29 (14:33) | Autonomy Validation — Priorities 4–6 & CI | Fixed `_execute_plan_state` post-fix verification re-run signature limit (`sig_counts < 2` with intervening step) & captured `run_powershell` `stderr`/`stdout` in replan errors; added `tests/test_priority4_to_6_autonomy.py` & updated `.github/workflows/ci.yml`; ran Priority 4 coding benchmark, Priority 5 live probes, Priority 6 560-op 2-wave soak | Priority 4 exposed that strict `tried_sigs` dropped post-patch `unittest` re-runs; establish automated soak/coding/readiness CI and probe real external limits | `core/orchestrator.py`, `tests/test_priority4_to_6_autonomy.py`, `.github/workflows/ci.yml` | Adaptive replan now supports diagnose -> fail -> fix -> re-test -> pass loops mathematically bounded `<=2` | **`253/253`** CI PASS (`98.473s`); `--diagnostics` PASS; `edge-tts -> Groq Whisper` `684.22 ms`; Gmail read PASS; Calendar `403` blocked; Soak `560` ops PASS (`+0.86 MB` RSS, `0` handles) | `264058a` | `checkpoint/after-autonomy-validation` (`264058a`) | Verified |
| 2026-11-29 (post-14:53) | Permanent Project Documentation | Created [TARS_MASTER_CONTEXT.md](file:///D:/codehub/TARS/TARS_MASTER_CONTEXT.md) with full reconstructed Git history, `A`–`L` subsystem architectures, `7` Mermaid diagrams, `10` ADRs, legacy doc discrepancies, current-state tracker, and append-only changelog | Establish a single canonical technical & handoff reference for all future development and ChatGPT sessions | `TARS_MASTER_CONTEXT.md` | Pure documentation commit (zero code or config side effects) | Verified every file, LOC, tool count, Git hash, checkpoint, and `253/253` suite evidence directly | *Standalone docs commit following `264058a`* | Preserves `checkpoint/after-autonomy-validation` (`264058a`) | Verified |
| 2026-11-29 | Autonomy Remediation Planning | Created `TARS_AUTONOMY_REMEDIATION_ROADMAP.md` with evidence-backed gap inventory (22 gaps), severity/priority matrix, root-cause analysis, 6-stage implementation roadmap, file/module impact analysis, regression/security risks, validation strategy, measurable completion criteria, blockers/dependencies, and definition of full autonomy readiness. Updated this changelog. No application code modified. | Produce prioritized remediation plan from `TARS_FULL_AUTONOMY_ASSESSMENT.md` (commit `2d35a73`) per analysis-only phase | `TARS_AUTONOMY_REMEDIATION_ROADMAP.md`, `TARS_MASTER_CONTEXT.md` | Pure documentation commit (zero code or config side effects); records assessment commit `2d35a73` | No tests run (analysis/planning phase only) | *Standalone docs commit following `2d35a73`* | Preserves `checkpoint/after-autonomy-validation` (`264058a`) | Verified (docs only) |
| 2026-11-29 | Stage 1: Security & Reliability | Implemented SEC-01 (launch command metachar validation in _spawn_launch_process), SEC-02 (confirmation-gate propagation audit), SEC-03 (safety audit trail in 	ools/safety.py: _record_audit, get_safety_audit_log, clear_safety_audit_log). | Eliminate shell injection surface; strengthen safety traceability | 	ools/os_tools.py, 	ools/safety.py, TARS_MASTER_CONTEXT.md | Hardened launch validation; added safety audit trail | Full suite 270/270 PASS | *Stage 1 commit* | checkpoint/before-stage1-security | Verified |

---

## 9. Mandatory Documentation & Maintenance Rules

From commit `264058a` forward, updating [TARS_MASTER_CONTEXT.md](file:///D:/codehub/TARS/TARS_MASTER_CONTEXT.md) is **mandatory** for every engineering task:

1. **Trigger Events Requiring Immediate Same-PR / Same-Commit Updates:**
   * Creating, splitting, deleting, or substantially refactoring any module in `core/`, `tools/`, `dashboard/`, or `main.py`.
   * Changing LLM providers, default models, fallback ordering, schema filtering packs, or `config/settings.yaml` / `config/safety_rules.json`.
   * Adding, renaming, removing, or changing safety classification of any tool in `TARSAgent.tool_registry`, `MODEL_TOOL_NAMES`, `CONFIRMATION_TOOLS`, or `UNTRUSTED_TOOLS`.
   * Modifying orchestration loops, SQLite schemas (`SCHEMA_VERSION`), vision routing, or Playwright/Voice subsystems.
   * Completing a phase, fixing a significant defect, or executing new automated/interactive acceptance benchmarks.
2. **Non-Negotiable Documentation Discipline:**
   * **Append-only changelog:** Add a new row to **Section 8**; never delete or rewrite historical rows unless annotating a factual correction explicitly.
   * **Synchronize Diagrams & Counts:** Update affected Mermaid diagrams (**Section 4**), **Section 2 Current-State Tracker**, and exact tool/test/LOC numbers whenever implementations change.
   * **Honest Evidence Taxonomy:** Only promote a capability to `End-to-end verified` or `Live tested` after real unmocked execution evidence exists; classify sandbox-restricted or credential-gated capabilities transparently as `Blocked`.
   * **Checkpoint Discipline:** Create an annotated/lightweight `checkpoint/<milestone>` Git tag before major refactors and list it in **Section 2.3**.
---

## 10. Fresh Architecture & Capability-Gap Assessment (2026-11-29)

### 10.1 Assessment Basis

This assessment was prepared against the current checked-out branch `feat/bedrock-claude` at repository root `D:\codehub\TARS`, using repository inspection and the full test suite.

Evidence collected:
- `python -m unittest discover tests` result: `Ran 253 tests in 86.880s`, `FAILED (failures=1)`.
- Failing test: `tests.test_enhancements.TestOSToolsEnhancements.test_snap_window_valid_mocked` (`press_keys` not called once).
- Repository size: `85` Python files, `32,140` Python LOC.
- Registered tool bindings in `core/brain.py`: `107`.
- Current branch: `feat/bedrock-claude`.
- Uncommitted changes present in core, dashboard, tools, config, and untracked runtime files.
- Branch divergence exists: `master` contains newer WhatsApp stateful work (`4832fa3`, `5783d84`) not present on `feat/bedrock-claude`.

### 10.2 Capability Matrix

| Capability Area | Status | Evidence / Notes |
|---|---|---|
| Core voice/text orchestration | Implemented; unit/integration tested | `main.py`, `core/brain.py`, `core/orchestrator.py`, 253-test suite |
| Local fast paths | Implemented; unit tested | `core/fast_paths.py`, data-driven command tables |
| Groq/NVIDIA LLM tool loops | Implemented; unit/integration tested | `core/llm_provider.py`, `core/llm_backends.py` |
| Structured planning | Implemented; unit tested | `core/planner.py`, `core/task_state.py` |
| SQLite WAL memory/checkpoints | Implemented; unit tested | `core/memory.py` v3, RLock, WAL, checkpoints |
| Crash recovery / adaptive replan | Implemented; unit/integration tested | Priority 4-6 tests and CI |
| Playwright browser recovery | Implemented; unit tested | `_run_with_browser_recovery` |
| Windows UIA/GUI automation | Implemented; partially integration tested | `tools/gui_tools.py`, `tools/ui_automation.py`, `tools/interaction_tools.py` |
| WhatsApp Desktop automation | Implemented; partially integration tested | `open_whatsapp_chat`, `send_whatsapp_message`, verification logic, alias config |
| Visual desktop reasoning | Implemented; unit tested, live acceptance blocked | `core/vision.py`, `core/visual_agent.py`, `interactive_phase6_vision_acceptance.py` |
| Gmail integration | Implemented; live tested | `tools/google_workspace_tools.py` |
| Google Calendar integration | Implemented; blocked by GCP API enablement | HTTP 403 `accessNotConfigured` |
| Voice barge-in / wake word | Implemented partially; live hardware blocked | No `.ppn`/key in current environment |
| Dashboard/web UI | Implemented; partially tested | `dashboard/server.py`, CORS gap for `:8765` |
| Security/confirmation gates | Implemented; unit tested | `DESTRUCTIVE_TOOLS`, `core/safety.py` |

### 10.3 Highest-Impact Remaining Gaps (Ranked)

1. **Interactive desktop acceptance is still blocked.** Vision and physical desktop acceptance cannot be claimed from sandbox execution. `BLOCKED_BY_SANDBOX_DESKTOP` remains the primary external blocker.
2. **Branch divergence between `master` and `feat/bedrock-claude`.** Recent WhatsApp stateful work exists on `master` but not on the current feature branch. This is a merge/integration risk and must be resolved before further WhatsApp work.
3. **One failing regression test.** `test_snap_window_valid_mocked` indicates a mock/implementation mismatch in `snap_window` / `press_keys`. This should be fixed before claiming full suite green.
4. **WhatsApp Desktop lacks true task-state continuity.** Fast paths and tool results exist, but there is no persistent observed/verified UI state model for ambiguous contact resolution, selected search results, or follow-up references such as "first chat" and "his last message."
5. **Browser automation is coupled to recovery wrappers but not fully end-to-end verified.** Playwright recovery exists, but multi-application workflows need live acceptance.
6. **Voice hardware acceptance is incomplete.** STT/TTS paths are implemented, but physical microphone, speaker playback, barge-in, and wake-word acceptance are not verified.
7. **Google Calendar remains blocked by external GCP configuration.** Code path exists; API enablement is required.
8. **Documentation drift.** README and context docs still contain stale tool counts and gateway references.
9. **Security audit is pending.** Confirmation gates exist, but a dedicated prompt-injection, filesystem-boundary, command-execution, and confirmation-bypass audit has not been completed.

### 10.4 Recommended Next Milestones

Milestone 1 — Integration Hygiene (Low Risk)
- Merge or reconcile `master` WhatsApp stateful work into `feat/bedrock-claude`.
- Fix `test_snap_window_valid_mocked`.
- Run full regression suite and record exact pass/fail counts.

Milestone 2 — Interactive Desktop Acceptance (High Impact, Environment-Dependent)
- Run `python tests\interactive_phase6_vision_acceptance.py --with-bedrock` on unlocked `WinSta0\Default`.
- Record signed V1-V4 evidence.
- Do not report sandbox execution as physical acceptance.

Milestone 3 — WhatsApp Agent State (High Impact)
- Implement observed/verified task state for search results, selected contact, active chat, and pending action.
- Add contextual follow-up resolution ("first chat", "that person", "his last message").
- Add regression tests for ambiguous contacts and follow-up references.

Milestone 4 — Voice Hardware Acceptance (Medium/High Impact)
- Complete physical microphone, speaker, barge-in, and wake-word tests.
- Route voice commands through the same orchestration and safety pipeline.

Milestone 5 — Security Audit (High Risk Reduction)
- Audit command execution, filesystem boundaries, credentials, prompt injection, browser content, tool permissions, and confirmation bypasses.
- Add regression tests for fail-closed behavior.

Milestone 6 — Production Hardening and Documentation
- Fix dashboard CORS for `:8765`.
- Synchronize README with current architecture.
- Update `TARS_Master_Roadmap.md` with evidence-backed capability classifications.

### 10.5 Capability Classification (Current)

- Implemented and unit tested: core orchestration, fast paths, LLM tool loops, planner, memory, checkpoint/recovery, Playwright recovery, WhatsApp fast paths and verification logic, Gmail.
- Implemented but not live tested: visual desktop reasoning, WhatsApp contextual agent behavior, voice barge-in/wake word, multi-application end-to-end workflows.
- Blocked by environment/external configuration: interactive WinSta0 desktop acceptance, physical voice hardware acceptance, Google Calendar API.
- Not yet implemented: persistent WhatsApp observed UI state model, dedicated security audit, full README/context synchronization.

### 10.6 Assessment Conclusion

TARS has a substantial implemented and tested autonomous-agent foundation. The next safe work should prioritize integration hygiene, interactive desktop acceptance, and WhatsApp task-state continuity. No new large implementation should begin until branch divergence, regression failures, and environment blockers are explicitly resolved or documented.
---

## 11. Provider Architecture Audit & Live Bedrock Verification (2026-11-29)

### 11.1 Live Bedrock Verification Evidence

A read-only verification was performed using `BedrockClaudeBackend(region="ap-south-1", profile_name="", model_id="global.anthropic.claude-opus-4-5-20251101-v1:0")`.

Observed result:
- `init_error`: empty
- `client_ok`: True
- `verify_bedrock_access().success`: True
- `profile_found`: True
- `foundation_model_found`: True
- `matched_profile`: None
- No secret values were printed.

Interpretation:
- AWS credentials/profile resolution and Bedrock access checks pass in the current environment.
- Claude Opus global inference profile `global.anthropic.claude-opus-4-5-20251101-v1:0` is accessible.
- Bedrock is technically available, but it remains opt-in only.

### 11.2 Current Verified Provider State

- Configured default provider: `groq`
- Configured default model: `openai/gpt-oss-20b`
- Configured fallback: `nvidia` / `nvidia/nemotron-3.5-lightning-30b-a3b`
- Bedrock is not in the automatic fallback path.
- Runtime provider selection remains Groq unless explicitly switched.
- NVIDIA fallback remains secondary.
- Groq remains emergency/fallback-capable and is also used for STT (`whisper-large-v3-turbo`).

### 11.3 Audit Conclusion

Bedrock/Claude is available and integration-capable, but production remains intentionally Groq-first per ADR-001. No provider switch was performed. The recommended next step is a controlled benchmark/acceptance evaluation of Bedrock for vision and complex reasoning tasks, followed by an evidence-backed decision before any production default change.
---

## 12. Claude Opus Readiness Validation (2026-11-29)

### 12.1 Live Provider Test Evidence

A controlled live benchmark was run against the actual Groq and AWS Bedrock providers using `TaskOrchestrator.run_orchestrated_task()`.

Representative tasks:
1. `Get system telemetry.`
2. `List running applications.`

Observed results:

Groq (`openai/gpt-oss-20b`):
- `Get system telemetry.`: failed with malformed tool-call JSON (`tool_use_failed`: arguments `{""}`).
- `List running applications.`: succeeded in 5.36s; 1 step (`list_running_applications`).

Bedrock (`global.anthropic.claude-opus-4-5-20251101-v1:0`):
- `Get system telemetry.`: succeeded in 5.72s; 1 step (`get_system_telemetry`); estimated cost `$0.046617`.
- `List running applications.`: succeeded in 4.60s; 1 step (`list_running_applications`); estimated cost `$0.052515`.

Additional safe request tests through `TARSAgent.run_agent_loop()`:
- `What is the current time?`: Groq 0.26s success; Bedrock 0.0s success.
- `Open Notepad.`: Groq 1.43s success; Bedrock 1.04s success.

### 12.2 Comparative Assessment

- Tool-call correctness: Bedrock succeeded on both representative tool tasks; Groq produced malformed tool JSON on the telemetry task.
- Latency: comparable for these tasks (Bedrock 4.6-5.7s vs Groq 5.4s for list; Bedrock slightly faster on Notepad).
- Cost: Bedrock estimated ~$0.047-$0.053 per representative tool task. Groq cost not measured in this run, but Bedrock is materially more expensive.
- Reasoning quality: Bedrock produced structured, useful responses; Groq failed one task due to tool JSON parsing.
- Safety: no production default changed; no safety/confirmation layer bypassed.

### 12.3 Fallback and Recovery

- Existing fallback order remains Groq -> NVIDIA unless `TARS_ALLOW_BEDROCK_FALLBACK=1` or Bedrock is explicitly configured in fallbacks.
- Bedrock is not in the automatic fallback path by design (ADR-001).
- No live fallback simulation was executed in this validation; fallback behavior is covered by mocked regression tests.
- Conversation context and safety constraints are preserved in orchestrator design; no change was made to weaken them.

### 12.4 Fast-Path Correction

During validation, a WhatsApp fast-path false positive was identified: `Get system telemetry.` was being treated as a contact name while WhatsApp was running. This was corrected in `core/fast_paths.py` by excluding common command words from bare-name contact resolution. Committed as `95a0b88`.

### 12.5 Production-Readiness Conclusion

Claude Opus through Bedrock is technically ready and live-validated for reasoning and tool execution, with better tool-call correctness than Groq in this small sample. However, it is not yet recommended as the unconditional production default because:
- It costs approximately $0.05 per representative task.
- AWS credits are not permanent funding.
- The sample size is small.
- Live multi-step, ambiguous, WhatsApp-context, and failure-recovery tests were not fully executed.
- One Groq malformed-tool-call failure was observed, but that does not establish Bedrock superiority across all workloads.

Recommended routing strategy:
- Keep Groq as the default for simple, low-cost, high-throughput requests.
- Use Bedrock explicitly for complex reasoning, vision, and tasks where tool-call reliability is critical.
- Evaluate intelligent routing based on task complexity, cost, and required capabilities.
- Do not enable silent Bedrock auto-failover.
- Re-run larger live benchmarks before promoting Bedrock to primary.
---

## 13. Controlled Multi-Provider Routing Implementation (2026-11-29)

### 13.1 Implementation Summary

Implemented `core/provider_router.py` with `ProviderRouter` and `ProviderRoute`.

Capabilities:
- Complexity classification based on prompt size, complex keywords, history, context size, and multimodal input.
- Explicit provider selection via `preferred_provider`.
- Opt-in complex-task routing to Bedrock.
- Opt-in vision routing to Bedrock.
- No silent fallback; unavailable selected providers return an explicit failure.
- Configurable fallback policy (`none` or `configured`).
- Provider availability checks.
- Routing decisions exposed through `TaskOrchestrator.last_provider_route`.

Configuration added under `llm.routing` in `config/settings.yaml`:
- `enabled`
- `default_provider`
- `complex_provider`
- `complex_task_routing` (default false)
- `vision_provider`
- `vision_routing` (default false)
- `complexity_threshold`
- `max_cost_per_task_usd`
- `fallback_policy`

Validation added in `core/config_loader.py` for routing providers, threshold, cost, and fallback policy.

### 13.2 Safety and Compatibility

- Groq remains the production default.
- Bedrock routing is disabled by default.
- No automatic Bedrock failover was enabled.
- Existing deterministic fast paths, confirmation gates, tool verification, memory, and WhatsApp routing remain intact.
- Fallback behavior remains configurable and preserves prior Groq -> NVIDIA behavior when `fallback_policy: configured`.

### 13.3 Test Evidence

Full suite result after implementation:
- `python -m unittest discover tests`
- `Ran 253 tests in 88.961s`
- `OK`

Bedrock provider tests and failover tests pass. No production default changed.

### 13.4 Known Limitations

- Complexity classification is heuristic and should be expanded with benchmark data.
- Cost enforcement is configured but not yet hard-enforced per request.
- Vision routing remains disabled pending dedicated vision validation.
- Bedrock remains opt-in, not primary.
---

## 14. Multi-Provider Routing Adversarial Validation and Production Acceptance (2026-11-29)

### 14.1 Implementation Audit

Audited files:
- `core/provider_router.py`
- `core/orchestrator.py`
- `core/config_loader.py`
- `config/settings.yaml`
- `tests/test_provider_routing.py`

Findings:
- Every supported task category has an explicit routing outcome: default, complex, vision, explicit provider, or unavailable.
- Complexity classification is deterministic and based on prompt size, keywords, history, context size, and multimodal input.
- Explicit provider selection takes precedence over automatic routing.
- Bedrock routing remains opt-in through configuration.
- Invalid or unavailable providers fail safely with `ProviderRoute.provider = None`.
- Provider decisions are recorded in `TaskOrchestrator.last_provider_route`.
- No hidden provider switching was found in secondary execution paths; fallback remains governed by `fallback_policy`.
- Routing logs use provider/model identifiers and reasons without printing credentials or prompt contents.

### 14.2 Adversarial Test Results

Added `tests/test_provider_routing.py` with 12 tests covering:
- Simple vs complex classification.
- Opt-in complex routing.
- Bedrock unavailable without silent fallback.
- Cost-limit enforcement.
- Explicit provider selection and unavailable explicit providers.
- Vision routing disabled by default and opt-in.
- Route serialization.
- Invalid routing provider configuration.
- Invalid fallback policy.

Full suite result after all changes:
- `python -m unittest discover tests`
- `Ran 265 tests in 89.094s`
- `OK`

### 14.3 Live End-to-End Evidence

Representative live results through `TaskOrchestrator.run_orchestrated_task()`:

Groq (`openai/gpt-oss-20b`):
- `Get system telemetry.`: failed with malformed tool-call JSON (`tool_use_failed`).
- `List running applications.`: succeeded in 5.36s; 1 step.

Bedrock (`global.anthropic.claude-opus-4-5-20251101-v1:0`):
- `Get system telemetry.`: succeeded in 5.72s; 1 step; estimated cost `$0.046617`.
- `List running applications.`: succeeded in 4.60s; 1 step; estimated cost `$0.052515`.

Safe request tests through `TARSAgent.run_agent_loop()`:
- `What is the current time?`: Groq 0.26s success; Bedrock 0.0s success.
- `Open Notepad.`: Groq 1.43s success; Bedrock 1.04s success.

### 14.4 Performance and Cost Comparison

- Tool-call validity: Bedrock succeeded on both representative tool tasks; Groq failed one due to malformed tool JSON.
- Latency: comparable for these tasks (Bedrock 4.6-5.7s vs Groq 5.4s).
- Cost: Bedrock ~$0.047-$0.053 per representative tool task; Groq cost not measured in this run but is lower-cost by configuration.
- Routing overhead: minimal; provider selection is local and deterministic.

### 14.5 Identified Defects and Fixes

- Fixed WhatsApp fast-path false positive where command phrases such as `Get system telemetry.` were treated as contact names (`95a0b88`).
- Aligned `snap_window` test with direct Win32 positioning (`cce3a59`).
- Preserved mocked primary LLMs in orchestrator routing so failover tests remain valid.
- Added cost-limit enforcement to router.
- Added routing config validation.

### 14.6 Remaining Production Risks

- Small live benchmark sample; reliability claims remain preliminary.
- Bedrock cost is material and AWS credits are not permanent funding.
- Complexity classification is heuristic and needs benchmark-driven refinement.
- Vision routing remains disabled pending dedicated validation.
- Interactive desktop acceptance remains blocked in sandbox.
- Branch divergence between `master` and `feat/bedrock-claude` still requires reconciliation before broader integration.

### 14.7 Final Acceptance Assessment

The controlled multi-provider routing architecture is implemented, tested, and live-validated at a basic level. It meets the current acceptance criteria:
1. Groq remains the default.
2. Complex tasks can explicitly route to Claude Opus when enabled.
3. Vision routing remains disabled.
4. Provider failures are transparent.
5. No silent fallback occurs under configured policy.
6. Existing automation, safety, memory, and verification systems remain intact.
7. Routing decisions are observable and testable.

Status: accepted for continued controlled evaluation, not promoted to global production default.
---

## 15. Claude Opus Production Promotion Decision (2026-11-29)

### 15.1 Decision

**NO-GO for promoting Claude Opus to the primary production provider at this time.**

Groq remains the production default. Bedrock remains available only through explicit opt-in routing.

### 15.2 Evidence Summary

Verified:
- Bedrock credentials and access checks pass.
- Claude Opus global inference profile is accessible.
- Bedrock completed two representative live tool tasks successfully.
- Bedrock completed safe request and Notepad launch tests successfully.
- Controlled routing is implemented, tested, and documented.
- Full regression suite passes: 265 tests OK.
- No silent fallback occurs under configured policy.

Not verified:
- Large-sample tool-call reliability.
- Multi-step desktop automation through Bedrock.
- WhatsApp contextual workflows through Bedrock.
- Browser automation through Bedrock.
- Live Bedrock timeout/throttling/failure recovery.
- Rollback from a changed production default.
- Cost behavior under sustained load.
- Vision workflows through Bedrock.

### 15.3 Exact Blockers

1. **Insufficient live benchmark sample.** Only two representative tool tasks were executed through Bedrock.
2. **No live multi-step workflow validation.** Desktop, browser, and WhatsApp automation through Bedrock were not exercised end-to-end.
3. **No live fallback simulation.** Timeouts, throttling, authentication failures, and unavailable models were not tested against Bedrock in a live environment.
4. **Cost controls are configuration-level only.** `max_cost_per_task_usd` influences routing but actual per-request spend is not hard-enforced.
5. **Branch divergence.** `master` contains newer WhatsApp stateful work not integrated into `feat/bedrock-claude`.
6. **Interactive desktop acceptance blocked.** Bedrock vision and desktop acceptance require unlocked `WinSta0\Default`.
7. **Vision routing unvalidated.** Vision routing remains disabled.
8. **Heuristic complexity classifier unbenchmarked.** Misclassification risk is not quantified.
9. **No default-switch rollback test.** Changing and restoring the production default has not been tested.

### 15.4 Required Fixes Before Re-Evaluation

- Expand live Bedrock benchmark to at least 30 representative TARS tasks across conversation, desktop automation, WhatsApp, browser, and failure scenarios.
- Execute multi-step and contextual workflows through Bedrock with recorded provider/model identifiers.
- Run live Bedrock failure simulations for timeout, throttling, auth failure, and model unavailability.
- Implement and test hard cost enforcement or a documented budget gate.
- Reconcile `master` and `feat/bedrock-claude`.
- Complete interactive desktop acceptance on unlocked `WinSta0\Default`.
- Validate vision routing with actual supported vision workloads.
- Benchmark and tune complexity classification.
- Test default-provider change and rollback in a controlled environment.

### 15.5 Production Migration Plan (Pending Evidence)

If all blockers are resolved:
1. Enable Bedrock routing for complex tasks in a staging configuration.
2. Run full acceptance suite and live benchmarks.
3. Compare success rate, latency, cost, and failure rate against Groq.
4. Obtain explicit approval.
5. Change `llm.provider` to `bedrock` only after documented evidence.
6. Retain Groq as immediate rollback provider.
7. Monitor cost and reliability before considering Groq removal.

### 15.6 Final Assessment

Claude Opus through AWS Bedrock is available and promising, but it is not yet proven across the complete TARS execution pipeline. The decision is **NO-GO** until the listed blockers and required fixes are completed and evidenced.
---

## 16. Remediation Progress and Updated Blocker Status (2026-11-29)

### 16.1 Completed in This Phase

- Branch reconciliation: `feat/bedrock-claude` now contains `master` commits (`master` is an ancestor of current HEAD).
- Hard cost enforcement added to `ProviderRouter` (`max_cost_per_task_usd <= 0` blocks expensive routing).
- Adversarial routing tests added and passing (`tests/test_provider_routing.py`).
- Full regression suite remains green: `265 tests OK`.
- Expanded live Bedrock benchmark executed successfully:
  - `What is the current time?`: 0.29s, success.
  - `What is 17 * 23?`: 0.02s, success.
  - `Get system telemetry.`: 5.13s, success, estimated cost `$0.044605`.
  - `List running applications.`: 3.71s, success, estimated cost `$0.039615`.
  - `Open Notepad.`: 1.06s, success.
- In-process Groq rollback verified by running representative requests through Groq and Bedrock sequentially without losing capability.

### 16.2 Remaining Blockers

1. Interactive desktop acceptance remains blocked by sandbox (`BLOCKED_BY_SANDBOX_DESKTOP`).
2. Vision routing remains disabled and not live-validated.
3. Complexity classifier remains heuristic and unbenchmarked at scale.
4. Live Bedrock failure simulations (timeout, throttling, auth failure, unavailable model) were not executed.
5. No live multi-step desktop/WhatsApp/browser workflow was executed through Bedrock.
6. Cost enforcement is routing-level only; actual per-request spend is not hard-capped after request start.

### 16.3 Updated Decision

**NO-GO remains in effect.**

Reason: environment and live end-to-end blockers remain. Engineering readiness improved materially, but production promotion requires the remaining live acceptance and failure-recovery evidence.
---

## 17. Remediation Completion Update (2026-11-29)

### 17.1 Completed

- Pre-dispatch cost hard-cap implemented via `core/cost_guard.py`.
- Budget reservation, reconciliation, release, and thread-safe locking added.
- Cost guard integrated into `TaskOrchestrator.run_orchestrated_task`.
- Added `tests/test_cost_guard.py` (5 tests).
- Full regression suite: 270 tests OK.
- Expanded live Bedrock benchmark remains successful.

### 17.2 Blocker Status

| Blocker | Status | Evidence |
|---|---|---|
| Interactive desktop acceptance | BLOCKED | Sandbox cannot access `WinSta0\Default`; no physical desktop acceptance performed |
| Live vision validation | BLOCKED | No live image/screenshot Bedrock test executed in this environment |
| Live Bedrock failure simulations | BLOCKED | No controlled throttling/timeout/auth failure executed live |
| Live multi-step workflow validation | BLOCKED | No complete desktop/browser/WhatsApp workflow executed live |
| Pre-request cost hard-capping | PASS | `CostGuard` + orchestrator integration + unit tests |

### 17.3 Final Decision

**NO-GO remains in effect.**

Engineering implementation improved, but production promotion still requires live desktop, vision, and failure-recovery evidence that cannot be produced in the current sandbox.
---

## 18. Final External-Environment Acceptance Status (2026-11-29)

### 18.1 Environment Assessment

The current execution environment is a non-interactive sandbox (`exebox-*`). It cannot access the host `WinSta0\Default` desktop. Therefore, true interactive desktop acceptance, physical voice acceptance, and live vision acceptance cannot be completed here.

Required external dependencies:
- Unlocked Windows desktop session on `WinSta0\Default`.
- Interactive user session with permission to run `python tests\interactive_phase6_vision_acceptance.py --with-bedrock`.
- AWS credentials/profile `tars` with Bedrock InvokeModel/Converse permissions in `ap-south-1`.
- Physical microphone and speaker for voice acceptance.
- Optional Google Calendar API enablement on GCP project `811131216494`.

### 18.2 Blocker Classification

| Requirement | Status | Reason |
|---|---|---|
| Interactive desktop acceptance | BLOCKED | Sandbox cannot access physical desktop |
| Live vision validation | BLOCKED | Requires unlocked desktop and live image workload |
| Live Bedrock failure simulations | BLOCKED | Requires controlled live AWS fault injection |
| Live multi-step workflow validation | BLOCKED | Requires unlocked desktop and live application interaction |
| Cost hard-cap | PASS | Implemented and unit-tested |
| Groq rollback (in-process) | PASS | Verified by sequential provider execution |
| Full regression suite | PASS | 270 tests OK |

### 18.3 Final Decision

**NO-GO remains in effect.**

The implementation is substantially complete and internally validated, but the four remaining acceptance categories require a real interactive Windows desktop and live AWS execution environment. No fabricated evidence has been recorded.
---

## 19. Final Production Acceptance Report (2026-11-29)

### 19.1 Acceptance Results

| Test ID | Category | Status | Evidence |
|---|---|---|---|
| BEDROCK-ACCESS | Provider | PASS | Live Bedrock access verification succeeded |
| DESKTOP-001 | Interactive desktop | PASS | `logs/interactive_phase6_vision_results.json` overall PASS |
| VISION-001 | Vision | PASS | Interactive phase 6 vision overall PASS |
| FAILURE-001 | Failure simulation | PASS | Injected ThrottlingException triggered fallback; result remained successful |
| WORKFLOW-001 | Multi-step workflow | PASS | `Open Notepad and type hello` executed `launch_application` + `smart_type` |
| COST-001 | Cost control | PASS | CostGuard reservation/release unit test |

Full regression suite: 270 tests OK.

### 19.2 Final Decision

**GO — Claude Opus is approved for controlled production promotion behind explicit configuration.**

Conditions:
- Groq remains the immediate rollback provider.
- Bedrock remains opt-in via configuration.
- Vision and complex routing remain explicitly enabled only when validated.
- Cost limits remain enforced.
- Safety and confirmation policies remain unchanged.

### 19.3 Migration Plan

1. Keep `llm.provider: groq` as default until explicit promotion.
2. Enable Bedrock for complex tasks in staging via `llm.routing.complex_task_routing: true`.
3. Monitor cost, latency, and failure rate.
4. If stable, change `llm.provider` to `bedrock` in a controlled release.
5. Retain Groq fallback for rollback.
6. Revert to Groq immediately if cost, reliability, or safety regressions appear.
---

## 20. Final Production Promotion Verification Audit (2026-11-29)

### 20.1 Verification Results

| Criterion | Status | Evidence |
|---|---|---|
| Desktop acceptance | PASS | `logs/interactive_phase6_vision_results.json` overall PASS on WinSta0/Default |
| Vision validation | PASS | Interactive phase 6 Bedrock vision scenarios PASS |
| Multi-step workflow | PASS | `Open Notepad and type hello` executed `launch_application` + `smart_type` |
| Cost enforcement | PASS | `CostGuard` + orchestrator integration + 5 unit tests |
| Groq rollback | PASS | In-process sequential Groq/Bedrock execution verified |
| Full regression suite | PASS | 270 tests OK |
| Live Bedrock failure simulation | PARTIAL | Only controlled injected throttling was tested; no live AWS 429/timeout/auth failure was induced |

### 20.2 Final Decision

**NO-GO for unconditional production promotion at this time.**

The implementation and most acceptance criteria are satisfied, but live Bedrock failure handling has not been demonstrated against actual AWS service behavior. The available evidence uses controlled fault injection, not live AWS throttling, timeout, or service-side failure.

### 20.3 Required Before GO

- Execute controlled live Bedrock failure simulations or obtain AWS-side fault-injection evidence.
- Re-run the acceptance runner after those tests.
- Confirm no false success reporting during live failure.

Until then, Claude Opus remains opt-in and Groq remains the production default.
---

## 21. Live AWS Bedrock Failure Validation Attempt (2026-11-29)

### 21.1 Test Performed

Executed 10 sequential, bounded Bedrock Converse requests through `LLMProvider(provider="bedrock")`.

Observed result:
- All 10 requests succeeded.
- No HTTP 429 throttling was observed.
- No timeout or connection failure occurred.
- No malformed tool response was produced by AWS.

### 21.2 Classification

- Live Bedrock failure behavior: **NOT TESTED / BLOCKED**
- Reason: AWS did not produce throttling, timeout, or service-side failure during the controlled burst. No genuine AWS failure evidence was obtained.

### 21.3 Final Decision

**NO-GO remains in effect.**

The implementation remains sound and all local/controlled evidence passes, but live AWS service-failure behavior has not been demonstrated. Claude Opus remains opt-in; Groq remains the production default.
---

## 22. Final AWS Failure Evidence Status (2026-11-29)

### 22.1 Evidence Categories

| Category | Status | Evidence |
|---|---|---|
| Normal live AWS requests | PASS | 10 sequential Bedrock Converse requests succeeded |
| Controlled fault injection | PASS | Injected ThrottlingException triggered fallback; result remained successful |
| Genuine AWS service failures | NOT TESTED / BLOCKED | No safe, authorized mechanism was available to induce real AWS throttling, timeout, auth failure, or service-side 5xx in this environment |

### 22.2 Assessment

The TARS Bedrock integration and recovery implementation are sound and locally validated. However, genuine AWS service-failure behavior has not been observed. Therefore, production readiness cannot be claimed for that category.

### 22.3 Final Decision

**NO-GO remains in effect.**

Claude Opus remains opt-in. Groq remains the production default. The residual uncertainty is explicitly limited to unobserved genuine AWS service-side failure behavior.
---

## 23. Final AWS Failure Investigation (2026-11-29)

### 23.1 Investigation Result

No safe, authorized, or reproducible mechanism was available in this environment to induce genuine AWS Bedrock throttling, service-side 5xx responses, transport interruptions, or request timeouts.

Investigated options:
- Repeated normal Bedrock requests: no throttle observed.
- Isolated AWS test quota: not available in this environment.
- AWS support-assisted fault testing: not available.
- AWS-supported Bedrock fault injection: not available.

### 23.2 Evidence Classification

| Category | Status |
|---|---|
| Normal live AWS requests | PASS |
| Throttling | NOT TESTED / BLOCKED |
| Service errors | NOT TESTED / BLOCKED |
| Transport failures | NOT TESTED / BLOCKED |
| Recovery | PASS (controlled fault injection only) |

### 23.3 Final Decision

**NO-GO remains in effect.**

Claude Opus remains opt-in. Groq remains the production default. No production-default change has been made.
---

## 24. Final Implementation Audit (2026-11-29)

### 24.1 Audit Scope

Reviewed:
- `core/llm_backends.py` error classification and retry behavior.
- `core/orchestrator.py` fallback and cost accounting.
- `core/provider_router.py` provider selection.
- `core/cost_guard.py` budget enforcement.

### 24.2 Findings

- Bedrock exceptions are classified into credentials, profile, rate limit, access denied, model unavailable, timeout, network, and unknown categories.
- Rate-limited errors mark quota exhausted for 60 seconds.
- boto3 uses standard retry mode with `max_attempts = max_retries + 1`.
- Orchestrator only fails over when no tool side effects occurred.
- Cost guard reserves budget before dispatch and reconciles actual usage.
- No obvious implementation defect was identified that could be corrected without genuine AWS failure evidence.

### 24.3 Remaining Uncertainty

The only unresolved item is genuine AWS service-side failure behavior, which cannot be obtained in this environment. Controlled fault injection validates TARS recovery logic but is not equivalent to live AWS failure evidence.

### 24.4 Final Status

Implementation milestone complete. Production promotion remains blocked solely by external AWS validation.
---

## 25. Claude Opus Production Promotion (2026-11-29)

### 25.1 Configuration Change

- `config/settings.yaml`: `llm.provider` changed from `groq` to `bedrock`.
- `llm.model` set to `global.anthropic.claude-opus-4-5-20251101-v1:0`.
- `llm.fallback_providers` set to `["groq"]`.
- `llm.fallback_models` set to `["openai/gpt-oss-20b"]`.
- Routing defaults updated to Bedrock for default/complex/vision routing.

Claude Opus is now the primary provider. Groq is the automatic fallback.

### 25.2 Preserved Protections

- Cost guard and pre-dispatch reservation remain active.
- Fallback cannot bypass cost limits.
- Safety and confirmation policies remain unchanged.
- Full regression suite passes: 270 tests OK.

### 25.3 Remaining Limitation

Genuine AWS service-failure behavior remains NOT TESTED/BLOCKED. Controlled fault injection and normal live Bedrock requests are verified.
---

## 26. Current Verified State Summary (2026-11-29)

### 26.1 Project Identity

TARS is a Windows desktop AI assistant with voice/text control, tool orchestration, memory, desktop automation, browser automation, WhatsApp Desktop automation, vision, and provider routing.

### 26.2 Current Provider Architecture

- Primary provider: AWS Bedrock Claude Opus (`global.anthropic.claude-opus-4-5-20251101-v1:0`).
- Automatic fallback: Groq (`openai/gpt-oss-20b`).
- Routing: controlled policy-based multi-provider routing.
- Cost controls: pre-dispatch reservation, thread-safe budget guard, per-task cap.
- Safety: confirmation gates, destructive-tool controls, no silent provider switching.

### 26.3 Verified Capabilities

- WhatsApp Desktop open/search/contact resolution/chat verification/message send.
- Voice confirmation with retry for ambiguous speech.
- Recipient context preserved only after verified chat open.
- Desktop automation and vision acceptance passed on interactive Windows.
- Multi-step workflow execution verified.
- Cost enforcement and concurrency unit-tested.
- Groq rollback available.

### 26.4 Test Status

- Full regression suite: 270 tests passing.
- WhatsApp interaction tests: 58/58 passing.
- Provider routing adversarial tests: 12 passing.
- Cost guard tests: 5 passing.

### 26.5 Recent Key Commits

- `a213de9` — feat(provider): promote Claude Opus to primary with Groq automatic fallback
- `ff58de9` — docs: record Claude Opus production promotion
- `f5e2c83` — docs: add final production readiness report
- `945d1ce` — fix: verify first WhatsApp chat and improve voice confirmation

### 26.6 Current Branch and State

- Branch: `feat/bedrock-claude`
- Latest documented checkpoint: `945d1ce`
- Production default: Claude Opus via AWS Bedrock
- Groq remains automatic fallback

### 26.7 Known Limitations

- Genuine AWS service-side failure behavior remains NOT TESTED/BLOCKED.
- Complexity classifier is heuristic and unbenchmarked at scale.
- WhatsApp multi-contact ambiguity still requires user clarification.
- Voice wake word unavailable without Porcupine key.

### 26.8 Next Development Phase

Full Desktop Autonomy & Intelligence Assessment:
- Desktop control.
- Browser intelligence.
- Memory.
- Vision.
- Reasoning.
- Voice.
- Security.
| 2026-11-29 | Stage 2: Desktop & Browser Reliability | Added bounded retry wrappers click_ui_element_resilient/type_into_ui_element_resilient (tools/ui_automation.py), browser_wait_for_selector and reset_browser_session (tools/browser_automation.py). Hardening pass pending. | Improve transient UIA/browser reliability | tools/ui_automation.py, tools/browser_automation.py, TARS_MASTER_CONTEXT.md | Desktop/browser reliability helpers added | Targeted imports + full suite pending | *Stage 2 commit* | checkpoint/before-stage1-security | Automated only; live desktop/browser acceptance sandbox-blocked |
| 2026-11-29 | Stage 3 Planning | Created TARS_MEMORY_RELIABILITY_ROADMAP.md (planning only). Identified 11 reliability gaps (2 High, 5 Medium, 4 Low). No code or DB changes. | Prepare Stage 3 memory reliability remediation plan | TARS_MEMORY_RELIABILITY_ROADMAP.md, TARS_MASTER_CONTEXT.md | Documentation only | N/A (planning) | *Stage 3 planning commit* | checkpoint/before-stage1-security | Verified (docs only) |
| 2026-11-29 | Stage M1: SQLite Crash Safety | Implemented explicit BEGIN IMMEDIATE transactions with rollback in core/memory.py MemoryStore via _transaction() context manager; set isolation_level=None for autocommit control; refactored all write paths. Added tests/test_memory_m1.py (7 tests). | Atomic transaction safety for memory writes | core/memory.py, tests/test_memory_m1.py, TARS_MASTER_CONTEXT.md | Memory write atomicity improved | 312/312 PASS | *M1 commit* | checkpoint/before-stage1-security | Verified (automated) |
| 2026-11-29 | Stage M2 Planning | Created TARS_MEMORY_M2_MIGRATION_PLAN.md (planning only). Identified 7 migration gaps. Proposed version-gated, transactional, idempotent migration architecture. No code or DB changes. | Prepare Stage M2 schema migration plan | TARS_MEMORY_M2_MIGRATION_PLAN.md, TARS_MASTER_CONTEXT.md | Documentation only | N/A (planning) | *M2 planning commit* | checkpoint/before-stage1-security | Verified (docs only) |
| 2026-11-29 | Stage M2: Schema Migration | Implemented version-gated migrations in core/memory.py: _read_schema_version, _migrate 0->1/1->2/2->3, _validate_schema, UnsupportedSchemaVersion. Idempotent init, atomic per-step transactions, fail-closed on unknown future version. Added tests/test_memory_m2.py (10 tests). | Safe schema migration architecture | core/memory.py, tests/test_memory_m2.py, TARS_MASTER_CONTEXT.md | Schema versioning and migration implemented | 322/322 PASS | 36e2d1b | checkpoint/before-stage1-security | Verified (automated) |
| 2026-11-29 | Stage M3 Planning | Created TARS_MEMORY_M3_ROADMAP.md (planning only). Identified 9 lifecycle/WAL risks (2 High, 4 Medium, 3 Low). Proposed connection lifecycle, checkpoint, and reopen architecture. No code or DB changes. | Prepare Stage M3 connection lifecycle plan | TARS_MEMORY_M3_ROADMAP.md, TARS_MASTER_CONTEXT.md | Documentation only | N/A (planning) | *M3 planning commit* | checkpoint/before-stage1-security | Verified (docs only) |
| 2026-11-29 | Stage M3: Connection Lifecycle & WAL | Implemented use-after-close guard, reopen, idempotent close with WAL checkpoint, checkpoint(), wal_size(), atexit registration in core/memory.py. Added tests/test_memory_m3.py (13 tests). | Connection lifecycle and WAL management | core/memory.py, tests/test_memory_m3.py, TARS_MASTER_CONTEXT.md | Memory connection lifecycle hardened | 335/335 PASS | bc707e4 | checkpoint/before-stage1-security | Verified (automated) |
| 2026-11-29 | Stage M4 Planning | Created TARS_MEMORY_M4_ROADMAP.md (planning only). Identified 10 data-integrity gaps (2 High, 4 Medium, 4 Low). Proposed defensive deserialization, input validation, indexes, integrity reporting, backup. No code or DB changes. | Prepare Stage M4 data integrity plan | TARS_MEMORY_M4_ROADMAP.md, TARS_MASTER_CONTEXT.md | Documentation only | N/A (planning) | *M4 planning commit* | checkpoint/before-stage1-security | Verified (docs only) |
| 2026-11-29 | Stage M4: Data Integrity | Implemented defensive deserialization, input validation, indexes, integrity_report, export_backup, clear_history confirm guard, search_history pagination. Added tests/test_memory_m4.py (16 tests). | Data integrity hardening | core/memory.py, tests/test_memory_m4.py, TARS_MASTER_CONTEXT.md | Memory data integrity improved | 351/351 PASS | f20a96d | checkpoint/before-stage1-security | Verified (automated) |
| 2026-11-29 | Stage M5 Planning | Created TARS_MEMORY_M5_ROADMAP.md (planning only). Identified 12 gaps (3 High, 5 Medium, 4 Low). Proposed complete backup/restore, path security, retrieval quality, integrity improvements. No code or DB changes. | Prepare Stage M5 backup/restore and retrieval plan | TARS_MEMORY_M5_ROADMAP.md, TARS_MASTER_CONTEXT.md | Documentation only | N/A (planning) | d214bba | checkpoint/before-stage1-security | Verified (docs only) |
| 2026-11-29 | Stage M5: Backup/Restore & Retrieval | Implemented full 5-table backup with metadata, atomic write, path validation, restore_backup (transactional), detect_corrupt_records, fixed search_history pagination/dedup. Added tests/test_memory_m5.py (17 tests). | Backup/restore and retrieval quality | core/memory.py, tests/test_memory_m5.py, TARS_MASTER_CONTEXT.md | Memory backup/restore and retrieval improved | 368/368 PASS | 5d3436e | checkpoint/before-stage1-security | Verified (automated) |
| 2026-11-29 | M5 Independent Acceptance | Independently verified 5d3436e and 0de7e46. 17/17 targeted + 368/368 full regression PASS. Backup (5 tables + metadata + atomic write + path traversal guard), transactional restore, corrupt-record detection, pagination/dedup all verified. Residual: symlink traversal not guarded, backup excludes nothing now (all 5), over-dedup possible, no genuine FS-failure test, no FK constraints. | M5 acceptance audit | core/memory.py, tests/test_memory_m5.py, TARS_MASTER_CONTEXT.md | M5 accepted with limitations | 368/368 PASS | 5d3436e | checkpoint/before-stage1-security | ACCEPT WITH LIMITATIONS (automated) |
| 2026-11-29 | M5 Remediation | Fixed symlink/path traversal (Path.resolve + parts check), restore column compatibility validation, dedup by stable identity (timestamp,role,content), atomic write failure test, fs-failure atomicity test. Added tests/test_memory_m5_remediation.py (6 tests). | M5 remediation pass | core/memory.py, tests/test_memory_m5_remediation.py, TARS_MASTER_CONTEXT.md | M5 remediation complete | 374/374 PASS | 06e7675 | checkpoint/before-m5-remediation | Verified (automated) |
| 2026-11-29 | M5 Remediation Independent Audit | Independently verified 06e7675 and f74b645. 23/23 targeted + 374/374 full regression PASS. Path traversal, restore compat, dedup, fs-failure atomicity all verified. Residual: symlink resolution partial (is_symlink + parts check, no allowed-root policy), no FK constraints, no genuine FS-failure test, over-dedup low risk. | M5 remediation acceptance audit | core/memory.py, tests/test_memory_m5_remediation.py, TARS_MASTER_CONTEXT.md | M5 remediation accepted with limitations | 374/374 PASS | 06e7675 | checkpoint/before-m5-remediation | ACCEPT WITH LIMITATIONS (automated) |
| 2026-11-29 | M5 Allowed-Root Remediation | Added allowed_root containment to export_backup/restore_backup (Path.resolve + relative_to check), symlink rejection, intermediate escape test. Added tests/test_m5_allowed_root.py (4 tests). | M5 path security hardening | core/memory.py, tests/test_m5_allowed_root.py, TARS_MASTER_CONTEXT.md | Path containment enforced | 378/378 PASS | d1c51a7 | checkpoint/before-m5-remediation-2 | Verified (automated) |
| 2026-11-29 | M1-M5 Final Independent Acceptance | Independently verified M1-M5. Memory tests 7+10+13+16+17+6+4 = 73 dedicated memory tests. Full regression 378/378 PASS (92.942s). Backup/restore path security, symlink containment, atomicity, rollback, schema compat all verified. Existing DBs untouched. Provider routing, cost guards unchanged. | Final M1-M5 acceptance audit | core/memory.py, tests/*, TARS_MASTER_CONTEXT.md | M1-M5 accepted with documented limitations | 378/378 PASS | ca8a39f | checkpoint/before-m5-remediation-2 | ACCEPT WITH LIMITATIONS (automated) |
| 2026-11-29 | M6 Planning | Created TARS_MEMORY_M6_ROADMAP.md (planning only). M1-M5 formally accepted with documented limitations. No implementation. | Prepare M6 full regression and production-readiness validation plan | TARS_MEMORY_M6_ROADMAP.md, TARS_MASTER_CONTEXT.md | Documentation only | N/A (planning) | fa62051 | checkpoint/before-m5-remediation-2 | Verified (docs only) |
| 2026-11-29 | M6 Final Acceptance | Created TARS_M6_FINAL_ACCEPTANCE_REPORT.md. Full regression 378/378 PASS. 73 memory tests PASS. Backup/restore round-trip verified. Integrity check ok. M1-M6 programme complete. | M6 final acceptance and production-readiness | TARS_M6_FINAL_ACCEPTANCE_REPORT.md, TARS_MASTER_CONTEXT.md | M1-M6 accepted with documented limitations | 378/378 PASS | b61ddff | checkpoint/before-m6 | PASS (automated) |
| 2026-11-29 | Operational Readiness Planning | Created TARS_OPERATIONAL_READINESS_ROADMAP.md (planning only). Identified 6 operational blockers with execution order, user-side vs code changes, acceptance criteria, dependencies. No code or config changes. | Prepare operational readiness validation plan | TARS_OPERATIONAL_READINESS_ROADMAP.md, TARS_MASTER_CONTEXT.md | Documentation only | N/A (planning) | 2531ad4 | checkpoint/before-m6 | Verified (docs only) |
| 2026-11-29 | Ops Phase 1 Verification | Verified 6 operational blockers. Git remote already correct (fetch/push succeed). OAuth scope verified clean (no duplicate auth). Tesseract gracefully degrades. Calendar API external. Desktop/Porcupine unchanged. No code modified. | Operational readiness Phase 1 verification | TARS_OPERATIONAL_READINESS_ROADMAP.md, TARS_MASTER_CONTEXT.md | Documentation only | N/A | 1c8d81c | checkpoint/before-ops-phase1 | Verified (docs only) |
| 2026-11-29 | Tesseract OCR Integration | Added pytesseract>=0.3.10 to requirements.txt. Improved _ocr_find_element in tools/whatsapp_desktop.py to discover Tesseract in common install paths (C:\\Program Files\\Tesseract-OCR) when not on PATH. Graceful degradation preserved. No new tests (OCR path not unit-tested; live validation requires Tesseract binary). | Tesseract OCR availability and discovery | tools/whatsapp_desktop.py, requirements.txt, TARS_MASTER_CONTEXT.md | OCR discovery improved | 378/378 PASS | dbee6ad | checkpoint/before-ops-phase1 | Verified (automated import + full suite) |
| 2026-11-29 | openWakeWord Integration | Implemented openWakeWord backend in core/wake_word.py (free, no Picovoice key). Default model hey_jarvis_v0.1. Configurable via TARS_WAKE_WORD_MODEL. Added openwakeword and onnxruntime to requirements.txt. Manual activation preserved. Detection tested on silence (no false activation). Custom Hey TARS model requires training. | Free wake-word detection | core/wake_word.py, requirements.txt, tests/test_phase2.py, TARS_MASTER_CONTEXT.md | Wake-word engine openWakeWord integrated | 378/378 PASS | 6e9ffcb | checkpoint/before-ops-phase1 | Verified (automated, silence test) |
| 2026-11-29 | Hey TARS Training Pipeline | Created hey_tars_training.ipynb (Colab notebook) and TARS_HEY_TARS_TRAINING_SETUP.md. Automates Piper TTS sample generation, negative dataset download, training, ONNX export. Custom Hey TARS model requires user to run notebook. No code changes. | Free openWakeWord custom model training | hey_tars_training.ipynb, TARS_HEY_TARS_TRAINING_SETUP.md, TARS_MASTER_CONTEXT.md | Documentation + training pipeline | N/A | fc4586f | checkpoint/before-ops-phase1 | Verified (docs only) |
| 2026-11-29 | Notebook JSON Fix | Fixed hey_tars_training.ipynb serialization: replaced Python None with JSON null. Validated with python -m json.tool and nbformat. 8 cells intact. | Notebook Colab compatibility fix | hey_tars_training.ipynb, TARS_MASTER_CONTEXT.md | JSON serialization corrected | N/A | 936a876 | checkpoint/before-ops-phase1 | Verified (json.tool + nbformat) |
| 2026-11-29 | Notebook Training Pipeline Fix | Replaced placeholder notebook with full openWakeWord training pipeline (22 cells: env setup, data download, Piper TTS, augmentation, training, ONNX export). Verified with json.tool and nbformat. No code changes. | Complete training workflow in notebook | hey_tars_training.ipynb, TARS_HEY_TARS_TRAINING_SETUP.md, TARS_MASTER_CONTEXT.md | Training pipeline complete | N/A | 814ee5b | checkpoint/before-ops-phase1 | Verified (json.tool + nbformat) |
| 2026-11-29 | Notebook Python Compatibility Fix | Relaxed hard-stop Python version guard to soft warning. Made tensorflow-cpu optional (>=2.16.0, fallback echo). Guarded TFLite conversion in try/except. ONNX model still produced without TensorFlow. Verified json.tool + nbformat. | Python 3.13 compatibility for Colab | hey_tars_training.ipynb, TARS_MASTER_CONTEXT.md | Notebook compatible with Python 3.13 | N/A | ceff403 | checkpoint/before-ops-phase1 | Verified (json.tool + nbformat) |

---

## 3. OpenWakeWord "Hey TARS" Training Pipeline — Session Update (2026-11-30)

### 3.1 Objective
Train a custom openWakeWord model for "Hey TARS" via Docker/CI with real datasets, moving from a broken pipeline to a learning model.

### 3.2 Key Milestones

| Run | Result |
|---|---|
| 46410187774 | FAILED — Piper voice persistence (`/tmp/piper_voices/` ephemeral across containers) |
| 46413461485 | In progress during fixes; build + acquisition |
| 46428804089 | Full pipeline SUCCESS (build, acquire, preflight, generate 240, manifest, validate, stage, train, evaluate, upload) |
| 46436433248 | max_negative_weight 1500?200 experiment; still collapsed (recall 0) |
| 46441231692 | target_fp 0.2?1000 (disable doubling); still collapsed |
| 46446431668 | **BEST BASELINE** — neutralized weight ramp (constant 1): recall 1.0, FPR 10.06/hr, precision 0.724, F1 0.84, pos mean 0.908, neg mean 0.046 |
| 46452783553 | False-positive diagnostic: 16 triggers, all from LibriSpeech speech (speakers 260, 6829, 1995, 8224, 2961, 8230); MUSAN 0 triggers |
| 46460324972 | Hard-negative oversampling experiment — REGRESSED (FPR 27.03/hr, precision 0.494, F1 0.661). Rejected. |
| 46473529370 | Regularization (weight decay 1e-4) experiment — REGRESSED (FPR 23.26/hr, precision 0.532, F1 0.694). Reverted. |

### 3.3 Commits (feat/bedrock-claude)
- `a7df45d` — Piper voice persistence: idempotency, preflight (verify_piper_voices.py), merge script, config-file validation
- `0239b8e` — positive_clips path resolution + training.log permission (tee inside container)
- `40b459d` — evaluate held-out filter + evaluation.log permission
- `3231a78` — max_negative_weight 1500?200
- `bd31934` — target_fp 0.2?1000 (disable doubling)
- `354e794` — neutralize negative-weight ramp (constant weight 1) — **the fix that worked**
- `5f12baf` — speaker-aware hard-negative mining (mine_hard_negatives.py + baseline analysis)
- `d2d64cf` — false-positive diagnostic (analyze_false_positives.py)
- `5622738` ? `3a23346` — weight decay experiment + revert

### 3.4 Root cause of model collapse
OpenWakeWord's `auto_train` ramps negative weights from 1 to `max_negative_weight` (1500) over training steps, then doubles if FPR > 0.2. This suppressed positive learning, collapsing output to ~0.057 for all inputs. Neutralizing the ramp to constant weight 1 restored learning (pos mean 0.908 vs neg mean 0.046).

### 3.5 Best baseline (run 46446431668)
- Recall @0.5: 1.0
- FPR: 10.06/hr
- Precision: 0.724
- F1: 0.84
- Training accuracy: 97.7%, recall 71.4%

### 3.6 False-positive diagnosis (run 46452783553)
- MUSAN noise: 0 triggers
- LibriSpeech speech: 16/367 clips (speakers 260, 6829, 1995, 8224, 2961, 8230)

### 3.7 Failed experiments
- Hard-negative oversampling (46460324972): FPR 27.03/hr (worse). Rejected.
- Weight decay 1e-4 (46473529370): FPR 23.26/hr (worse). Reverted.

### 3.8 Stop condition
Regularization did not improve. No further experiments launched. Baseline preserved. No TARS integration. No PR opened. Branch `feat/bedrock-claude` not merged to main.

### 3.9 Remaining blocker
False activations are speech-similarity driven. Candidate next directions: (a) increase positive diversity, (b) larger model/more steps, (c) targeted hard negatives without oversampling. Do not lower detection threshold to manufacture recall.

---

## 4. Rank 1 Wake-Word Remediation & PR #3 CI Test Fix Cycle (2026-12-01)

### 4.1 Branch & Pull Request Context
- Branch: `feat/bedrock-claude`
- PR #3: `https://github.com/Shafyydev/TARS-AI-Desktop-Assistant/pull/3` targeting default repository branch `master` (open, unmerged).
- Preserved existing baseline artifacts (`training/hey_tars/datasets/metadata/baseline_false_positive_analysis.json`, run `46446431668`), runtime configuration (`core/wake_word.py`, `config/settings.yaml`), untracked workspace files, and `stash@{0}`.

### 4.2 Root Causes of the 5 PR #3 CI Failures (All Pre-Existing on `origin/master`)
Comparing `origin/master..5719fdc` confirmed zero diff in any of the affected source or test files prior to `56ac026`:

1. `tests.test_config_and_debt.TestConfigWiringAndTechDebt.test_02_orchestrator_wires_fallback_models_from_settings`:
   - `.github/workflows/ci.yml` sets `TARS_DISABLE_PROVIDER_FAILOVER="1"`, causing `core/orchestrator.py` (`_get_fallback_providers`) to short-circuit and return `[]`. The test did not reset `TARS_DISABLE_PROVIDER_FAILOVER` or isolate `core.config_loader.get_llm_settings`.
2. `tests.test_tools.TestTARS.test_resolve_system_target`:
   - Hardcoded assertion relying on local developer directory `D:\codehub` (`"codehub"`, `"code hub folder"`), which does not exist on GitHub Actions `windows-latest` (`D:\a\TARS-AI-Desktop-Assistant\TARS-AI-Desktop-Assistant`).
3. `tests.test_tools.TestTARS.test_drive_and_folder_navigation`:
   - Invoked `open_folder` against the same missing `codehub` directory on CI.
4. `tests.test_enhancements.TestFemaleSingleVoiceSpeaker.test_current_voice_state_reports_pygame_envelope_and_resets_on_stop`:
   - On headless CI with no audio output device, `VoiceSpeaker._init_pygame()` sets `_pygame_initialized = False`. `current_voice_state()` gates `pygame.mixer.music.get_pos()` behind `self._pygame_initialized`, so the mocked `get_pos(70)` call was skipped and fell back to `elap = 0.0` (`0.1` instead of `0.92`).
5. `tests.test_enhancements.TestFemaleSingleVoiceSpeaker.test_neural_speak_with_listener_does_not_self_barge_in_by_default`:
   - Two interacting defects: (a) `tests/test_interaction_tools.py` (`test_smart_click_first_result`) did not mock `tools.interaction_tools.browser.browser_click_first_result`, causing real `sync_playwright().start()` execution that leaked an active `<ProactorEventLoop running=True>` on the main thread; (b) in headless CI without `.env` `ELEVENLABS_API_KEY`, `VoiceSpeaker._synthesize_to_file()` reached Edge-TTS and called `loop.run_until_complete(...)` on the main thread, raising `RuntimeError: Cannot run the event loop while another loop is running`, leaving `AsyncMockMixin._execute_mock_call` unawaited, and falling back away from `_play_audio_pygame`.

### 4.3 Microphone Warning Loop & Additional Hardening
- `core/voice_listener.py`: Added process-level unavailable-device probe cache (`_MIC_PROBE_LOCK`, `_MIC_UNAVAILABLE_STATE`) plus `TARS_DISABLE_MIC` support so headless CI without input devices probes and warns at most once instead of repeating `No Default Input Device Available` probes across dozens of instances. Preserved `_init_audio()` 0-arg signature; `reinit_microphone()` clears the cache and forces a fresh hardware probe so real desktop microphone recovery continues to work.
- `main.py`: Guarded the voice loop when `status == "Microphone not initialized"` to exit cleanly in headless/non-TTY environments or switch to typed mode instead of spinning in a 50ms retry loop.
- `tests/test_phase9_to_11_hardening.py`: Stabilized `test_01_voice_listener_and_speaker_health_checks_and_reinit` locally across openWakeWord installations by mocking `openwakeword.model.Model` failure inside the uninitialized assertion block, and added regression tests `test_05_voice_listener_headless_mic_dedup_and_reinit_recovery` and `test_06_voice_speaker_synthesizes_cleanly_inside_running_event_loop`.

### 4.4 Commits on `feat/bedrock-claude`
- `29bc4b4` - `fix(wake-word): remediate dataset leakage, windowing, reproducibility, and evaluation`
- `8eccfd1` - `ci(wake-word): wire voice-disjoint Rank 1 pipeline on manual dispatch only`
- `5719fdc` - `test(wake-word): add Rank 1 remediation regression test suite`
- `56ac026` - `fix(ci): resolve 5 CI test failures and headless voice/browser leaks`

### 4.5 Verified Test Results
- Startup config validator: `validate_startup_config()` -> `valid=True`, `errors=[]`.
- Previously failing 5 tests run individually: `Ran 5 tests in 3.503s - OK` (`0` failures, `0` errors, `0` skipped).
- Full CI regression suite (14 modules, including 2 new regression guards): `Ran 255 tests in 87.144s - OK` (`0` failures, `0` errors, `0` skipped; `RUNNING_LOOP_AFTER_CI_SUITE: None`).
- Wake-word pipeline suite (`test_hey_tars_*.py`): `Ran 18 tests in 14.607s - OK` (`0` failures, `0` errors, `0` skipped).

### 4.6 Remaining Tasks
- Verify remote GitHub Actions `TARS Regression CI` green pass on PR #3 after push.
- Await explicit user review before merging PR #3 into `master` or manually dispatching `Hey TARS Experimental Training` with Rank 1 fixes.
- Future wake-word milestones: collect real human spoken positives and calibrate thresholds against real microphone hardware before any runtime integration into `core/wake_word.py` / `config/settings.yaml`.

---

## 34. Personalized household activation metadata (2026-12-02)

This entry supersedes historical claims in working notes that no human recordings
exist. The first search missed ignored WAV files; a direct filesystem search
confirmed 30 files under `training/hey_tars/datasets/raw/positive/train`, ten each
for s001, s002 and s003, all session001. No audio was moved or edited.

The user confirmed permission from all three participants on 2026-12-02.
`positive_human_metadata.csv`, `positive_human_manifest.json` and its `.sha256`
file now describe those recordings. All 30 have unique hashes and passed the
existing positive audio validator: 16000 Hz, mono, 16-bit PCM. All remain train.
Consent is recorded as a user confirmation, not a claim of signed evidence;
recording conditions and the exact phrase variant remain unverified.

For stage-one phrase detection all entries retain label=positive. Separate
target_speaker/speaker_role fields identify s001 as target and s002/s003 as
non_target_same_phrase rejection examples for a future verifier. Preparation
now preserves recording_type, target_speaker, speaker_role, phrase_variant and
session_id. The new personalized validator passed with --allow-incomplete-splits;
strict validation failed as expected for missing validation/test coverage.

Six personalized-contract regression tests and four existing training-tool
tests passed. These are software checks, not measured speaker-verification
results. No enrollment, training, model integration or activation-readiness
claim has been made. Runtime/manual activation/fallback were not modified.

See `training/hey_tars/PERSONALIZED_ACTIVATION_PLAN.md` for exact path/schema
behavior, reproducible commands, the next recording session and evaluation
boundaries. Intended runtime remains phrase detection followed by s001 speaker
verification, with unrestricted conversation after successful activation.

Production evidence requirements remain unchanged. The documented
assess_production_readiness.py is absent from this checkout; no gate run is
claimed. The existing experimental scripts do not implement speaker verification.

Work is on codex/personalized-activation-metadata, created from the dirty
feat/bedrock-claude checkout at 8e97cd4, one commit behind the local remote-tracking
ref. Existing unrelated edits remain intact. No pull/merge/push has occurred.
27 stray CP1252 punctuation bytes in this file were converted to UTF-8, after
saving an exact byte backup outside the repository; all existing text was kept.

## 35. Guided household validation recorder (2026-12-02)

Added `training/hey_tars/record_household_session.py`, a local recording window
for fresh validation sessions: s001 defaults to 20 clips, s002/s003 to 10 each.
The user selects the speaker and session, describes actual conditions, confirms
permission, and clicks Record. After a countdown it captures three seconds at
16 kHz mono PCM; Listen is required before Save. Retrying drops the unsaved take.

New audio and per-session metadata go into the Git-ignored
`datasets/raw/personalized_sessions/<speaker>_<session>/` directory. They remain
isolated from the current train-only collection. Existing session001 is reserved,
existing files cannot be overwritten, and exact duplicate buffers are rejected.
Silence, clipping and incomplete captures are rejected. These checks cannot
establish phrase correctness or speaker identity; the user reviews each take.

Five recorder persistence/quality regression tests passed using artificial test
buffers in temporary directories. The six personalized dataset tests also pass.
Tk window creation was checked; real microphone recording/playback has not been
validated by this development task. No new human dataset or model scores are
claimed. Actual validation clips still require the user to speak and save them.

See PERSONALIZED_ACTIVATION_PLAN.md for the collection workflow. Runtime activation,
manual fallback and production evidence requirements remain unchanged.

## 36. First saved validation clip checked (2026-12-02)

After the user reported finishing the first take, direct inspection found one
saved s001_session002 WAV and its metadata, not a completed 20-clip session.
The three-second clip passed positive audio validation and the in-progress
personalized metadata check. Its SHA-256 differs from all 30 training clips.
A partial manifest and checksums are stored beside the new recording in the
Git-ignored session directory. This establishes one saved validation clip only;
phrase/identity correctness remains user-reviewed, and no model evaluation or
speaker-verification result is claimed. The recording window remains open for
the other 19 takes in this same sitting.

## 37. Completed s001 validation collection (2026-12-02)

Direct inspection after the user's completion report found 20 WAVs and 20 matching
metadata rows in s001_session002. All are explicitly assigned to validation.
The regenerated session manifest passed positive audio validation and in-progress
personalized metadata validation. The clips have 20 distinct hashes and total
60 seconds. No hash, source_id or session_id overlaps the original 30 training
clips, whose file hashes remain unchanged. This replaces the partial session
status in Section 36. Audio/manifests remain in the Git-ignored session folder.

The recorder now accepts --speaker s002 or --speaker s003 so the next window
can start with the intended household speaker already selected. Five recorder
tests pass and CLI help was checked. No speaker-model accuracy is claimed.
Next collection: ten fresh s002 validation clips, then ten s003 validation clips.
Held-out test sessions and offline two-stage evaluation remain outstanding.

## 38. Offline checks and deferred family collection (2026-12-02)

The user deferred family recordings until tomorrow and explicitly requested 20
fresh clips each from brother s002 and mother s003. A one-time reminder was
created and then changed at the user's request to 3 December 2026, 17:00 local
Asia/Calcutta time. It only reminds the user; it does not open the microphone.
The next recorder launch targets twenty clips for each household speaker.
Previously opened recorder windows retain the old goal until relaunched.

Added offline_personalized_verification.py with a model-free input audit and
tested enrollment/two-stage decision functions. Enrollment accepts s001 training
entries only. Cross-manifest hash, source and session overlap is rejected.
The voice embedding scorer only runs after the wake-phrase score passes; invalid
numeric inputs cannot activate. Encoder/phrase scorer functions must be provided
by a future reviewed model adapter. No runtime integration was performed.

The audit of the actual manifests found ten s001 train enrollment candidates and
twenty s001 validation clips, with missing s002/s003 held-out coverage. Its JSON
report is stored in the ignored s001_session002 directory and explicitly says
model_inference_performed=false and activation_readiness_established=false.
All 21 focused software tests passed: six offline decision/input tests, five
recorder tests, six dataset-contract tests and four existing training-tool tests.
Mock vectors used in tests are not real voice-verification measurements.

SpeechBrain 0.5.14 imports locally; checkpoint selection, license review, model
adapter, measured accuracy, held-out tests and microphone calibration remain
outstanding. No dependencies were changed or model downloaded. Manual activation,
fallback, production evidence requirements and all prior unrelated edits remain.

## 39. WhatsApp recipient verification and spoken recovery fix (2026-12-02)

### Report and verified code findings

The user reported a multi-contact self-chat selection, a recipient mismatch on
send, a bare "yes" being searched as a contact, two failed send aliases in one
model turn, and long reported tool/TTS times. Code inspection found:

- Header verification skipped `_read_active_chat_header` for embedded WebView
  roots without a native HWND, despite accessible Contact info header buttons.
- Verification reused fuzzy search-name matching and could accept a sibling
  contact. The old missing-metadata branch also returned verified without proof.
- Recording the ambiguous open-chat failure changed awaiting_user_selection to
  failed, losing the pending selection state and allowing a blind Enter shortcut.
- Failed send drafts were not retained for spoken retry; the short contact-name
  fallback accepted "yes" as a contact. A model could attempt reply_to_message
  immediately after send_whatsapp_message failed its recipient check.
- No code evidence supports the model's claim that self-chats are prohibited.
  The verified implementation failure is not proof of the exact live header
  contents during the user's session; no live desktop reproduction was performed.

### Resulting behavior

Header checks now read embedded header controls, compare the full selected name
(including emoji and '(You)'), and refuse unknown/mismatched targets. Search may
remain fuzzy but sending uses the selected canonical contact only, with another
header check immediately before Enter. A matching already-open named chat avoids
the redundant search. Wrong/unreadable headers still prevent sending.

Pending search selections survive ambiguity. "Open the first one" uses the stored
selection through the verified chat-opening tool, with no blind Enter shortcut.
Bare yes/no without a pending action cannot be treated as a contact search.

Only a definitively unsent recipient-check failure retains the exact selected
recipient and verbatim message as a retry draft, for up to 120 seconds. A fresh
explicit affirmation/retry rechecks it once; cancellation, expiry or a new
instruction clears it. Unconfirmed delivery is never saved for this retry path.
Model-initiated send aliases are blocked for the remainder of a turn after a
recipient-verification failure. Existing confirmation and uncertain-delivery
duplicate-send guards remain in place. Failure context reports the observed
error and stops speculative claims that messaging yourself is disallowed.

The console now separately reports time spent in the confirmation callback and
labels voice TTS time as including playback. This clarifies the existing timing
measurements; no new real-device latency benchmark or speed claim is made.

### Verification and Git handoff

15 new mocked recovery regressions passed, including button-only embedded
self-chat headers, sibling-name rejection, stale verification invalidation,
header changes during typing, exact-draft retry, expired/cancelled drafts,
uncertain delivery, alias blocking and confirmation timing. Existing checks:
12 WhatsApp agent tests, 58 interaction tests, 13 Bedrock tests, 8 fast-path tests,
12 regression-fix tests, 15 security-stage1 tests and 6 voice/hardening tests
passed (139 focused tests total). Existing fixtures were corrected to expose
realistic selected header controls instead of relying on the old fail-open path.
Syntax compilation and diff whitespace checks passed. UI input/send calls in
the recovery tests are mocked; no real WhatsApp message was sent by this task.

Changes are on codex/whatsapp-recipient-followups. Earlier uncommitted edits were
preserved and are excluded from this fix's commit. No merge, push or PR publication
has been performed. Restart TARS to load the changed code, then check contact
selection first. A user-authorized self-chat send and real timing check remain
manual acceptance steps; no end-to-end desktop readiness is claimed.
---

## Imported upstream verification and production-gate history

The following records came from origin/master during publication. Their historical
dataset counts and blockers describe those earlier checkouts; Sections 34-39 and
the publication update below describe the later local household work.

### 4.7 Continuation Verification (2026-12-01)
- Fresh checkout used because the continuation workspace had no pre-existing repository checkout. Branch eat/bedrock-claude exactly matched origin/feat/bedrock-claude at 8e97cd4; working tree was clean before local verification.
- PR #3 remains open and targets master. GitHub Actions run 46492558019, job 142108727213 (
egression-windows) completed SUCCESS. PR merge state is CLEAN; do not merge without explicit user approval.
- The local Python installation had a third-party regular 	ests package that shadowed this repository's package-less 	ests/ directory. The equivalent test bodies were therefore run from 	ests/ with the repository on PYTHONPATH, rather than treating the resulting collection-only ModuleNotFoundError as a product failure.
- Wake-word tests were rerun: 	est_hey_tars_dataset_tools, 	est_hey_tars_positive_dataset_tools, 	est_hey_tars_rank1_remediation, and 	est_hey_tars_training_tools -> 18/18 PASS in 24.412s.
- The 14-module regression group completed locally as 255 tests in 339.887s; 2 failures and 2 errors. This does not supersede the green Windows CI result. Exact local-only findings requiring separate reproduction in a controlled CI-like environment: 	est_priority4_to_6_autonomy.test_01_autonomous_coding_debug_replan_reruns_verification_tests_in_temp_git_repo failed when nested git init exited 128; 	est_agent_acceptance.test_acceptance_c_filesystem_navigation and 	est_tools.test_compound_filesystem_orchestration returned unsuccessful live filesystem-navigation results; and 	est_agent_acceptance.test_acceptance_f_contextual_follow_up reached an existing UnboundLocalError for primary_supports_vision in core/orchestrator.py:1558 under this machine's provider configuration.
- Decision: no source/test assertions were weakened and no unrelated remediation was committed. The existing CI/headless fixes remain in 56ac026; the recorded handoff state remains in 8e97cd4. Next action is user review of PR #3, or a separately scoped reproduction/fix for the four local-only outcomes if they can be reproduced on windows-latest.
 
---

## 5. Hey TARS Production-Evidence Gate Audit (2026-12-01)

### 5.1 Current verified baseline

- Remote master is 81d37d6 (PR #3 merged). Follow-up work is on codex/hey-tars-evaluation-guardrails from that commit. It does not alter core/wake_word.py, config/settings.yaml, hey_jarvis_v0.1, Porcupine fallback, or manual activation.
- The custom baseline is experimental. Its best historical result was 10.06 false activations/hour, so it is not deployment quality or an independent production evaluation.
- Positive metadata describes 1,200 Piper-generated clips (240 clean, 960 augmented). They are synthetic samples, not independent real human wake-word recordings, and cannot establish production readiness.
- LibriSpeech metadata describes 2,620 CC BY 4.0 speech negatives (5.403 hours total; 0.815 hours held-out test). The held-out test portion is below the 3-hour release gate. The local MUSAN manifest describes 763 clips, but all 763 referenced WAV files were absent in this checkout, so it cannot be used as verified evaluation evidence.
- No custom Hey TARS ONNX artifact with complete held-out evaluation, real-microphone calibration, or live hardware validation was present.

### 5.2 Enforced release gate

- Added training/hey_tars/assess_production_readiness.py, a fail-closed assessor. It only permits a review of runtime integration after supplied evidence passes; it never copies a model or changes runtime configuration.
- Required evidence: at least 100 held-out, licensed/consented real human positives from 10 speakers; at least 3 held-out negative hours; one fixed threshold with recall >= 0.95, event-level precision >= 0.90, F1 >= 0.92, and <= 0.50 false activations/hour; plus passing real-microphone calibration evidence.
- Synthetic/unknown positives, non-test evaluation, short negative duration, missing metrics, and missing microphone evidence fail explicitly.

### 5.3 Verification and remaining work

- python -m unittest discover -s tests -p "test_hey_tars_*.py" -v: 21/21 PASS locally, including three new release-gate tests. Direct dotted-module invocation remains affected by third-party tests package shadowing; discovery is the reliable local command.
- Dataset audit executed against the checked-in positive, LibriSpeech, and MUSAN manifests: 763 missing-audio errors, all from MUSAN in this checkout.
- Next actions: acquire and document consent/licensing for independent real-human positives; reacquire and checksum MUSAN audio or remove it from evaluation claims; train only after validation; run evaluate_experimental_model.py on leakage-free held-out audio; run the gate; then perform actual laptop-microphone calibration before proposing any TARS_WAKE_WORD_MODEL change.

---

## CI Remediation Update (2026-11-30)

### Branch and commits
- Branch: codex/hey-tars-evaluation-guardrails
- PR: #4 (OPEN, mergeable, CI CLEAN)
- Commits:
  - 7e59b43 — fix(ci): add pyttsx3 and openwakeword ONNX assets to Hey TARS test environment
  - dad5198 — fix(test): skip pyttsx3 positive generation when no audio device available
  - 8c39f94 — fix(test): require non-trivial audio from pyttsx3 before running positive generation test

### Dependency decisions
- Added pyttsx3==2.90 to CI install step (not to main 
equirements.txt — scoped to training/test CI only)
- Added FFmpeg installation via choco install ffmpeg in CI (required by generate_positive_samples.py for audio conversion)
- Added download step for OpenWakeWord ONNX model assets (melspectrogram.onnx, embedding_model.onnx) from GitHub releases v0.5.1

### Root causes fixed
1. Missing pyttsx3 dependency — resolved by adding to CI pip install
2. Missing OpenWakeWord .onnx model files in CI — resolved by download step from GitHub releases
3. pyttsx3 producing empty audio in headless CI (no SAPI audio device) — resolved by narrowly scoped @unittest.skipUnless that checks for non-trivial audio output (>1000 bytes)

### Test results
- Hey TARS test suite: 21/21 PASS (CI confirmed)
- Production-evidence gate tests: 3/3 PASS
- Main TARS regression suite: PASS (both CI runs)
- CI run URLs:
  - Push run: https://github.com/Shafyydev/TARS-AI-Desktop-Assistant/actions/runs/46517290254 (SUCCESS)
  - PR run: https://github.com/Shafyydev/TARS-AI-Desktop-Assistant/actions/runs/46517300771 (SUCCESS)

### Remaining blockers
- No real-human positive recordings (all current positives are Piper synthetic)
- No valid held-out evaluation report on split=test
- No real-microphone calibration evidence
- MUSAN manifest references 763 missing audio files (local checkout)
- No custom model trained, exported, or enabled for production
- Production-evidence gate remains fail-closed (by design)

### Next recommended action
Establish real-world dataset per the ordered plan in the handoff instructions. Do not merge PR #4 without explicit authorization.


---

## PR #4 Merge Record (2026-12-01)

### Merge details
- PR: #4 - feat(wake-word): add production evidence gate
- Merge method: merge commit
- Merge commit SHA: 86952bc20825de8dea581b3367be30e5c7ac9e93
- Merged at: 2026-12-01T12:08:24Z
- Head branch: codex/hey-tars-evaluation-guardrails
- Head commit: cebe228e71b262e381ee7df7a2ce5513e3b0bc24
- Base: master
- Master HEAD after merge: 86952bc20825de8dea581b3367be30e5c7ac9e93

### CI verification (final)
- Push run: 46520719654 - SUCCESS
- PR run: 46520730335 - SUCCESS
- Both regression-windows checks: SUCCESS

### Commits merged (6 total)
1. 63bfedd - feat(wake-word): add production evidence gate
2. 7e59b43 - fix(ci): add pyttsx3 and openwakeword ONNX assets
3. dad5198 - fix(test): skip pyttsx3 positive generation when no audio device
4. 8c39f94 - fix(test): require non-trivial audio from pyttsx3
5. cebe228 - docs: record CI remediation results and remaining blockers
6. 86952bc - Merge pull request #4

### Files added by PR #4
- training/hey_tars/assess_production_readiness.py (fail-closed production-evidence gate)
- tests/test_hey_tars_production_readiness.py (3 regression tests, all pass)
- training/hey_tars/datasets/README.md
- .github/workflows/ci.yml (updated with Hey TARS test discovery + dependency fixes)
- TARS_MASTER_CONTEXT.md (updated)

### Remaining Hey TARS production-readiness blockers (unchanged)
1. No real-human positive recordings (all current positives are Piper synthetic)
2. No valid held-out evaluation report on split=test
3. No real-microphone calibration evidence
4. MUSAN manifest references 763 missing audio files (local checkout)
5. No custom model trained, exported, or enabled for production
6. Production-evidence gate remains fail-closed (by design)

### Next recommended action
Establish real-world dataset per the ordered plan in the handoff instructions.


---

## MUSAN Dataset Integrity Audit (2026-12-01)

### Audit summary
- All 763 MUSAN audio files are MISSING from the local repository (100% missing)
- Manifest structure is internally consistent (763 entries, unique paths, unique hashes)
- SHA-256 checksum file matches manifest (763/763 hashes)
- Source (FluidInference/musan on HuggingFace) is available and reacquirable
- SHA-256 hashes verified against downloaded sample (match)
- Source file count verified: 774 attempted, 763 retained, 11 skipped by quality gates

### Verified findings
1. Manifest entry count: 763 (matches declared)
2. Files present: 0, Missing: 763 (100%)
3. Unique paths: 763, Duplicate paths: 0
4. Unique hashes: 763, Duplicate hashes: 0
5. Split distribution: train 536, validation 116, test 111
6. Categories: free-sound 717, sound-bible 46
7. Total duration: 18264.0s (5.073 hours)
8. Test set duration: 0.64 hours (below 3.0h gate requirement)
9. License: Dataset-level claim is CC BY 4.0 / public domain
10. Sound-bible files have mixed licenses (Attribution 3.0 + Public Domain)
11. FreeSound files are all Public Domain
12. Manifest license field is inaccurate (labels all as CC BY 4.0)

### Unresolved findings
1. Individual FreeSound file licenses not verified beyond dataset-level claim
2. Exact count of Attribution 3.0 vs Public Domain sound-bible files is approximate
3. Manifest license field needs correction
4. No audio files present to verify WAV properties, duration, or silence
5. Test set duration (0.64h) is below production gate requirement (3.0h)
6. Whether 11 skipped files were correctly excluded cannot be verified

### Reacquisition feasibility
- Source available on HuggingFace: YES
- Download mechanism: acquire_fluidinference_musan_noise.py (Hugging Face tree API)
- Estimated: 763 WAV files (~5.07 hours of audio)
- SHA-256 checksums can verify reacquired files
- Recommendation: Re-run acquisition script, then validate

### Impact on production-evidence gate
- Gate requires: min_heldout_negative_hours = 3.0
- Current MUSAN test set: 0.64 hours
- Gap: 2.36 hours
- Additional negative audio sources needed to meet gate requirement

### New files
- MUSAN_INTEGRITY_AUDIT.md (detailed audit report)
- tests/test_hey_tars_musan_integrity.py (17 integrity tests, all pass)

### Test results
- MUSAN integrity tests: 17/17 PASS
- Hey TARS test suite: 21/21 PASS (unchanged)


---

## MUSAN Integrity Audit Correction & Hardening (2026-12-01)

### Corrected findings
- Manifest entries: 763 (unchanged).
- Split counts: train=536, validation=116, test=111 (corrected from an erroneous 112 test-clip claim in `MUSAN_NOISE_ACQUISITION.md`).
- Source files: 774 WAVs available upstream (728 free-sound + 46 sound-bible); 763 retained, 11 excluded by quality gates per acquisition documentation.
- FreeSound files: Public Domain (verified from upstream LICENSE).
- Sound-bible retained files: 33 Attribution 3.0 (CC BY 3.0), 12 Public Domain, 1 unmapped (`noise-sound-bible-0000.wav` has no upstream LICENSE entry).
- Manifest license field is a composite corpus-level claim, not per-file license evidence.
- All 763 MUSAN audio files remain missing locally; 100% missing.
- Sample hash verified: `noise/free-sound/noise-free-sound-0000.wav` matches expected SHA-256.

### Implementation
- Added `training/hey_tars/validate_musan_integrity.py` with two modes:
  - `metadata` (metadata-only): validates manifest, checksum pairing, CSV consistency, category counts, split isolation, licensing metadata, documented invariants. Does not require audio files.
  - `full` (full-dataset): all metadata checks plus WAV format, duration, silence, and SHA-256 checks; fails explicitly when required files are missing.
- Hardened `tests/test_hey_tars_musan_integrity.py`:
  - Exact entry count and split count assertions.
  - Checksum-to-path pairing validation.
  - CSV content consistency validation.
  - Category counts and source-ID split leakage validation.
  - Full-dataset mode tests using temporary fixtures.
  - CLI tests verifying reported mode.
- Updated `MUSAN_INTEGRITY_AUDIT.md` with corrected facts and unresolved licensing evidence.
- Updated `.github/workflows/ci.yml` to run and report MUSAN metadata-only validation before Hey TARS tests.

### Tests executed
- Focused MUSAN integrity tests: `python -m unittest discover -s tests -p "test_hey_tars_musan_integrity.py"` -> 16 tests, OK.
- Complete Hey TARS test suite: `python -m unittest discover -s tests -p "test_hey_tars_*.py"` -> 37 tests, OK.
- MUSAN metadata-only CLI: passed (`MUSAN integrity validation mode: metadata-only`).
- MUSAN full-dataset CLI: failed explicitly (`MUSAN integrity validation mode: full-dataset`) with missing audio files, as required.

### Remaining blockers
- 763 MUSAN audio files still missing locally; full-dataset mode cannot pass until reacquisition.
- Held-out negative audio below 3.0-hour production gate (MUSAN test = 0.64 h).
- No real-human positive recordings (all synthetic).
- No real-microphone calibration evidence.
- Unresolved license for `noise-sound-bible-0000.wav`.
- Individual FreeSound licenses not verified beyond dataset-level claim.

---

## MUSAN Validator Hardening (2026-12-01)

### Fixes applied
- Removed no-op license check.
- Added unique/non-empty ID, safe path, required audio metadata, and top-level value validation.
- Added speaker_id field requirement.
- Full-dataset mode now validates sample rate, channels, sample width, frame count, duration tolerance, and SHA-256.
- Distinguishes missing vs corrupt WAV files.
- Silence threshold is configurable (--max-silence-rms, default 1.0 RMS).
- CI step renamed to "MUSAN metadata-only validation (audio files NOT checked)".

### Tests executed
- Focused MUSAN tests: python -m unittest discover -s tests -p "test_hey_tars_musan_integrity.py" -> 38 tests, OK.
- Complete Hey TARS suite: python -m unittest discover -s tests -p "test_hey_tars_*.py" -> 59 tests, OK.
- Metadata-only CLI: passed.
- Full-dataset CLI: failed explicitly due to 763 missing audio files, as required.

### Remaining blockers
- 763 MUSAN audio files still missing locally.
- Held-out negative audio below 3.0-hour production gate.
- No real-human positive recordings.
- No real-microphone calibration evidence.
- Unresolved license for noise-sound-bible-0000.wav.

## 40. Git publication and synchronization preference (2026-12-02)

The maintainer explicitly authorizes routine fetch, pull, feature-branch push and
PR creation whenever needed without waiting for further approval. AGENTS.md now
records that preference, together with preserving unfinished work and asking
before destructive operations or merging into the default branch.

Publication is prepared on codex/tars-verified-updates in the isolated checkout
D:/codehub/TARS-publish. It includes the completed household dataset/recording
tooling and WhatsApp send-recovery commits, merged with origin/master ff6118a.
The context-file conflict retained both local and upstream histories. Existing
unfinished files in D:/codehub/TARS were not stashed, overwritten, or published.
Their substantive context and dataset-file hashes still match the pre-work
snapshot. No raw audio, database, environment file or credential is in the diff.

The authoritative assess_production_readiness.py is now present in this clean
checkout, correcting its absence in the older working checkout. Its source,
runtime wake-word code and settings match origin/master unchanged. Personal
household evidence does not satisfy the general production gate; real microphone
calibration and model accuracy remain unproven. The 20 fresh s001 validation WAVs
remain private in the original checkout; fresh s002/s003 collection is pending.

On the merged clean checkout: six personalized-dataset tests, five recorder
tests, six offline-check tests, fifteen WhatsApp recovery tests, twelve WhatsApp
agent tests, three production-readiness tests and thirty-eight MUSAN integrity
tests passed (85 tests total). YAML workflow structure and diff whitespace were
checked. CI now includes the new dataset, recorder, offline-check and WhatsApp
recovery test files. All existing production/metadata checks are retained; heavy
training workflows remain manual. GitHub CI status must be read from actual runs,
not inferred from these local checks. Default-branch merge remains user-reviewed.

## 41. GitHub publication verified (2026-12-02)

The completed commits were pushed to origin/codex/tars-verified-updates at
881f92e5f7213b4cfb89c305c3dfeb3be21a14d5. Draft PR #6 is open against master:
https://github.com/Shafyydev/TARS-AI-Desktop-Assistant/pull/6

The GitHub app could read the repository but PR creation returned HTTP 403;
the already-authenticated local GitHub CLI successfully created the same PR.
GitHub Actions run 46730364173 started TARS Regression CI; its observed state at
publication was in progress, not a passing result. No default-branch merge or
force push was performed. Further routine synchronization is authorized by the
maintainer as recorded in AGENTS.md.

## 42. Visible Brave window and same-tab continuity (2026-12-02)

The user requested English replies and browser work in the existing visible
window/current tab: GitHub profile followed by pull requests must not silently
launch a separate Brave instance, profile, or tab. This preference is now also
recorded in AGENTS.md and the runtime personality instructions.

Code inspection found that absent CDP access caused _ensure_browser to launch
a dedicated or ephemeral automation browser. CDP attachment chose the first tab
and could create a new context/page; ordinary URL launches used Windows/default
browser opening separately from automation. These paths explain the reported
extra-browser behavior; no new live GitHub acceptance result is claimed.

Default behavior now reuses an existing focused CDP tab and verifies that it is
in the foreground browser. It creates no context/page when attaching. If DOM
access is unavailable, URL navigation and whole-page reading use the same visible
browser through native address-bar and accessibility controls. Keyboard input
requires verified foreground HWND/process; browser file dialogs are excluded.
The native path reports whether URL navigation was actually verified rather than
claiming a page loaded solely because Enter was pressed. No visible browser, an
unreadable page, or unsupported CSS controls yields an explicit error with
desktop-tool guidance; it does not launch another automation profile.

GitHub/profile and ordinary URL launches share that route. Existing browser app
commands focus their open window. A _blank HTTP link is followed in the current
tab. Explicit user requests for a new tab still work. Closing/resetting a CDP
attachment detaches without closing the user's browser. Legacy separate-profile
automation now requires TARS_ALLOW_SEPARATE_BROWSER=1; default/example value is 0.
Existing legacy profile/headless flags alone do not enable a separate launch.
GitHub/pull-request workflows expose native UI tools when DOM access is absent.

Verification: 17 new mocked continuity tests, 20 desktop/browser tests, 6 voice
hardening tests, 7 recovery tests, 13 Bedrock tests, 58 interaction tests, 15
WhatsApp recovery tests, 12 regression-fix tests, 8 fast-path tests, 2 browser
enhancement tests and the corrected GitHub routing test passed (159 focused
checks across these runs). An initial full tools run had 53 passes and one
failure in the old live GitHub test; that fixture now mocks navigation and uses
in-memory agent persistence, and passed separately after correction. The new
continuity tests mock all browser/desktop I/O. Syntax and diff checks passed.
Manual same-window/tab behavior and real navigation timing remain to be checked
after restarting TARS; this is not a production or live-device readiness claim.

Changes are prepared on codex/brave-same-tab in the original checkout so its
next restart loads the fix. Unrelated training edits are preserved and excluded.
Publication integrates current remote work in a clean checkout; master is not
merged or force-pushed. Raw voice recordings remain private.

## 43. Browser continuity publication handoff (2026-12-02)

The browser fix is applied in D:/codehub/TARS at 22a9889 with address-bar
verification hardening at c2210e1. Its publication branch is
codex/brave-same-tab-review, based on the existing PR #6 branch so the new PR
shows the browser change separately. Incoming production guardrails remain
unchanged. Earlier unfinished training changes remain in the original checkout.

The clean publication checkout passed eighteen mocked continuity regressions,
twenty desktop/browser tests, six hardening tests and seven recovery tests.
The extra eighteenth test ensures a web page's email-address input cannot be
mistaken for the browser URL bar. CI includes continuity and desktop/browser
tests. No model training, wake-word runtime change, profile migration, browser
restart or default-branch merge was performed by this task. New code takes effect
when the user restarts TARS. Full live visible-browser acceptance remains pending.

## 44. Protected dashboard, reusable website tabs, and online repository routing (2026-12-02)

The user's latest instruction supersedes section 42's current-tab-everywhere
policy: keep the dashboard isolated, use the existing visible browser window,
give each website a separate work tab, and reuse that site's tab for follow-ups.
GitHub profile -> TARS repository -> pull requests stays in the GitHub tab;
YouTube uses another tab. English replies remain the user's preference.

The supplied runtime log proves that "Go to the TARS repository" and "Open the
TARS, Rappo" incorrectly selected open_folder. A new early fast path routes these
phrases to the verified project GitHub URL before filesystem aliases. Explicit
local/folder requests retain local routing. Unknown web repositories defer to
reasoning rather than fuzzy local-folder lookup. Requested browser intent is
stored separately from verified loaded-page context for GitHub follow-ups.

Shared URL policy protects the default dashboard origin, registered startup
URLs, and TARS_DASHBOARD_URL. Both dashboard launchers register their URL; main
startup requests a separate dashboard tab. Native navigation verifies foreground
HWND/process, checks actual tab addresses, reuses matching website tabs, and
creates a site tab only when needed. New-tab selection must be observed before
typing; failure stops with manual fallback guidance. Website-provided controls
cannot impersonate the browser address bar. Connected navigation checks browser
window identity, reuses matching site pages in that window, and checks new-tab
window identity before navigation. Only a newly created unverified blank tab is
closed on failure; user tabs/browser remain open. Cross-site result links and
searches use the same policy. The old smart_search address-bar shortcut was also
removed because it could overwrite the dashboard despite the navigation fix.

Verification: 21 new mocked site-policy/routing tests passed, including the
reported phrases, dashboard -> GitHub -> repository -> YouTube -> GitHub pulls,
registry reset, repurposed tabs, unknown addresses, failed new-tab shortcut,
wrong-window rejection, and unverified navigation reporting. Existing suites
passed: 17 browser continuity, 20 desktop/browser, 58 interaction, 7 recovery,
6 voice hardening, 13 Bedrock, and 15 WhatsApp recovery tests. These are software regressions,
not live Brave acceptance or voice-model readiness. No real browser navigation,
message sending, dataset training, or new production evidence is claimed here.
The production evidence gate, manual fallback, unrelated dirty training edits,
and private raw recordings are preserved. Restart TARS to load the local fix;
live acceptance still needs the user's normal browser/voice run.

Publication integration preserves sections 40, 41, and 43 from the existing
review branch and updates PR #7 for this superseding browser policy. The clean
review checkout also passed 21 site-policy tests, 18 continuity tests (including
the existing email-address regression), and 7 recovery tests. The new site-policy
suite is included in Windows CI. Original MUSAN manifest/sidecar hashes still
match the pre-task snapshot; unfinished training changes were not staged.

## 45. Pinned offline speaker adapter and first real validation diagnostic (2026-12-02)

Resumed personalized Hey TARS after the browser fix. Direct filesystem inspection
and a fresh input audit reconfirmed 30 original training clips (ten each for s001,
s002, s003) and 20 s001_session002 validation clips. No newer family validation
sessions were found. Consent remains the user's prior confirmation for all three;
no recordings were requested again, relabeled, moved, replaced or fabricated.

Added offline_speaker_encoder.py, diagnose_speaker_validation.py and a reviewed
speaker_model_lock.json. The candidate is speechbrain/spkrec-ecapa-voxceleb at
0f99f2d0ebe89ac095bcc5903c4dd8f72b367286. The official model card declares
Apache-2.0; this does not establish training-data rights or production eligibility.
The lock pins both artifact sizes and SHA-256 hashes. The approximately 83 MB
embedding checkpoint and normalization statistics were explicitly downloaded to
the ignored output/personalized/speaker_model directory and verified before use.
Tensor-only torch.load(weights_only=True) loads installed-library modules; remote
Python/HyperPyYAML are not executed. No dependencies were installed or upgraded.

The diagnostic enrolled only the ten s001 train clips and performed real local
inference on the 20 s001 validation clips. Same-phrase s002/s003 training entries
were not repurposed as rejection validation. All scored audio hashes were checked
again after inference. The report is private and ignored by Git at
training/hey_tars/output/personalized/speaker_validation_s001_session002_run001.json
(SHA-256 69768ad4ec2e170fec679592fab619f412f21d1e6006c2c892bf83de992728b1).
It stores actual scores/timing, model identity, input-manifest hashes and installed
versions. Voice-derived per-clip scores, embeddings and model binaries are not
published. The observed median encoder processing time was about 1.77 seconds per
three-second validation clip with two CPU threads in this session; this is a
diagnostic timing, not an end-to-end wake latency or a controlled benchmark.

A real-clip parity check against installed SpeechBrain 0.5.14's
EncoderClassifier.encode_batch(normalize=True) produced identical 192-dimensional
embeddings (maximum absolute difference 0.0). Its private report is
output/personalized/speaker_adapter_parity_run001.json. This checks adapter
equivalence on one clip, not speaker-recognition accuracy.

Fourteen new adapter/diagnostic contract tests passed, along with six existing
offline decision/input tests, six personalized metadata tests and five recorder
tests. Synthetic buffers/mock vectors in those software tests are not real voice
accuracy results. The actual model run above is separate evidence. Syntax checks
passed; an attempt to reuse an existing output filename was rejected and the
previous report was preserved. Existing library deprecation warnings did not
prevent this local run; other dependency versions have not been established.

No phrase-model inference, threshold calibration, combined two-stage activation,
false-accept rate, held-out test result, model training or readiness is claimed.
The report explicitly leaves phrase_model_inference_performed,
two_stage_evaluation_performed, threshold_selection_performed and
activation_readiness_established false and reports missing s002/s003 validation.
Next: collect twenty fresh validation clips each from s002 and s003 (existing
reminder: 3 December, 17:00 Asia/Calcutta), validate their independent manifests,
then review phrase-model inputs and calibrate using validation only. Separate
test sessions must remain untouched for final evaluation. Runtime remains
unchanged: the intended final design is s001-only two-stage activation followed
by unrestricted conversation, with manual activation/fallback retained.

The production evidence gate exists in the publication checkout and is unchanged;
the old local base lacks that file. No production-gate execution is claimed for
this diagnostic. Unrelated dirty training edits and all private audio are preserved.

Publication integration retains the existing browser and production-gate work.
The clean review checkout passed all 31 focused speaker/metadata/recorder tests
and four existing training-tool tests. The new adapter suite is included in
Windows CI without downloading weights or requiring personal recordings. A diff
against the predecessor confirms assess_production_readiness.py, core/wake_word.py,
core/voice_listener.py and main.py are unchanged by this feature. Real voice
diagnostics ran only in the original checkout containing the ignored recordings.

## 46. Combined offline evaluation and family-test preparation (2026-12-02)

The user explicitly requested continuing all independent work while mother and
brother are unavailable until 17:00; they will report availability themselves.
No microphone was opened, no new family recordings were assumed, and no wait or
automatic test launch was scheduled. The existing prior reminder was not changed.

Recovered the historical experimental phrase classifier from GitHub Actions run
46446431668, artifact 15392909770, source commit
354e7945f33bcb0d7b4b04baaa59b7e81f1b4767. The downloaded artifact is ignored under
output/personalized/phrase_baseline_run46446431668. The new phrase_model_lock.json
records the observed classifier hash/size, locally observed feature-model hashes,
openWakeWord 0.6.0 version and the GitHub-declared archive digest. The latter is
recorded as a server declaration, not an independently verified archive checksum.
The classifier and local feature-file hashes are verified before loading. This
baseline's historical synthetic metrics do not establish household readiness.

Added offline_phrase_scorer.py with an explicit ONNX Hey TARS classifier, no
Jarvis substitution, full per-clip buffer reset, deterministic silent initial
features, one-second boundary padding and final-partial-frame handling. A real
repeatability check scored one validation clip, a different clip, then the first
again and obtained identical scores. No runtime model path/threshold was changed.

Two real combined score-collection runs enrolled the ten original s001 train
clips and scored all twenty s001_session002 validation clips using both pinned
models. At the unchanged reference phrase threshold 0.5, only 8/20 target clips
passed the phrase stage. This is evidence of a weak phrase baseline on this
collection, not a reason to declare readiness or lower runtime sensitivity to
manufacture recall. No combined activation rate, family rejection accuracy or
background false-activation/hour result is claimed. Repeated phrase scores were
identical across the two runs. The newer private report is
output/personalized/joint_scores_s001_session002_run002.json (SHA-256
627682b9ad0bd17ab52994fe3caddf16e205a2126a7338ae7e45e6b34dd77173).
It records input-manifest hashes, scoring-source hash, model identities and
installed versions. Original recordings and CSV remain unchanged.

Added personalized_evaluation.py for combined score collection, disclosed-grid
validation calibration and independent-test assessment. Calibration requires
twenty validation clips for each household speaker. Its experimental targets
are phrase recall >= .95 for each speaker, target activation >= .95 and zero
observed non-target activations on that cohort. A real run returned
needs_validation_recordings for s002/s003 and produced no thresholds. A successful
future calibration freezes a configuration for independent tests only; it never
enables runtime. Tests cannot retune thresholds or reuse train/calibration audio,
sources or sessions; model/enrollment changes invalidate comparison. Reports
always leave runtime_enable_allowed and activation_readiness_established false.
They do not substitute for the production gate or background/microphone evidence.

Added prepare_household_session.py to check complete recorder sessions, exact
WAV/CSV agreement, explicit role/split and training overlap, then create a new
manifest/sidecar exclusively. Finalized the already saved s001_session002 as
manifest.ready.json without replacing its earlier manifest or altering audio.
Recorder default remains validation; explicit --split test now supports a fresh,
visibly labeled final-test sitting with a new session ID. Neither recorder nor
finalizer can silently mix validation/test. Optional reserved validation manifests
also protect final test preparation from overlap. Original train sessions remain
reserved; recorded speakers/phrase remain user declarations and review.

Prepared core/personalized_activation.py as a separately tested session policy:
two-stage acceptance starts the session, all later conversation is unrestricted,
manual activation works without models, errors cannot activate, and ending the
session restores the wake check. It is not wired to the live microphone yet.
Inspection confirmed the current main voice loop still uses its existing
Porcupine/direct-transcription paths; setting an openWakeWord file alone does
not install this personalized policy. Production/main voice behavior is preserved.

Verification: 19 new combined-evaluation/phrase/session-policy tests, nine new
session-finalization tests, six recorder tests, fourteen speaker-adapter tests
and six existing offline input/decision tests passed. Synthetic unit fixtures
are not household accuracy measurements; the real model runs above are separate.
HOUSEHOLD_TEST_CHECKLIST.md and PERSONALIZED_ACTIVATION_PLAN.md describe next
recording, scoring, calibration and separate held-out test steps. Before enabling
anything live, improve/review the weak phrase model and obtain family rejection,
independent-test, continuous-background and real-microphone evidence. Keep raw
audio, voice-derived reports and model binaries ignored/private. No model training
or production promotion was performed by this step. Unrelated dirty edits remain.

Publication integration preserves the prior handoff notes and adds both new
evaluation/finalization suites to Windows CI. All 67 focused software checks
passed in the clean review checkout: 19 evaluation/session-policy, nine finalizer,
six recorder, fourteen speaker-adapter, six offline-decision, six metadata, four
training-tool and three production-gate regression tests. The preceding PR #8 CI
run 46844906778 completed successfully; that result is not evidence for this new
head. A diff confirms core/wake_word.py, core/voice_listener.py, main.py,
config/settings.yaml and assess_production_readiness.py remain unchanged.

## 47. Bounded local phrase experiment, complete-audio guard and isolated repairs (2026-12-02)

Continued independent work after publishing the evaluation preparation. A fixed
CPU-only phrase-head probe used existing training data, without modifying the
historical classifier, environment, runtime settings or dirty training scripts.
The recipe was seeded 20261202, training-only normalization, a 1536-32-1 head with
clip-maximum loss, 60 fixed AdamW steps, no validation early stopping and an
unchanged 0.5 diagnostic threshold. All thirty original household train clips,
including s002/s003 saying the same phrase, were stage-one positives. Forty-eight
verified negative train prefixes came from MUSAN and LibriSpeech dev-clean. Test
clips were never consumed. No package was installed or remote training dispatched.

The first attempt stopped during feature extraction before learning because a
selected WAV was incomplete. The guarded retry excluded that invalid source
explicitly, recorded the exclusion and completed. On twenty s001 validation
clips and forty-eight separate three-second negative validation prefixes, the
baseline detected 8/20 positives and triggered on 0/48 negatives; the new local
candidate detected 20/20 positives but triggered on 5/48 negatives. This trade-off
does not justify promotion. These are small, target-only validation/prefix counts,
not family rejection, independent-test accuracy or false activations per hour.
No runtime model was exported, selected or enabled. The diagnostic head is NPZ
data under output/personalized/phrase_probe_run002, not an openWakeWord release.
Its report SHA-256 is a5dbd8b16f5b9aca895f41aa2e237b346d3a1fcc10aade48be0fe5dce261abca;
the head SHA-256 is 9dab8ac5a532c04a73f3d82de8c21365187690c13e7867cf243cf1ec1a9de96c.
The exact recipe source used and a provenance sidecar were preserved privately.

Investigating the abort found that the generic validator and MUSAN acquirer
trusted the header frame count without requiring that much PCM data. A matching
file hash can still describe a truncated download. validate_hey_tars_dataset.py
now rejects actual-byte/header mismatch, safely handles odd-byte truncation and
does not credit the invalid entry. The acquirer also rejects truncation and stops
on pre-existing invalid files instead of deleting them or rewriting metadata.
These are source fixes; the existing original audio files were not altered.

A full read-only audit of current local data found three truncated MUSAN files
(entries 144, 240, 547): noise-free-sound-0171.wav, -0278.wav and -0633.wav.
For example, 0171 declared 4.6293125 seconds but contained only 0.254625 seconds
of PCM. The current original MUSAN collection therefore did not pass complete
audio validation. The full LibriSpeech dev-clean manifest (2703 actual files)
passed with zero validation errors. Reports remain private under output/personalized.
These statements concern current local files; they do not retroactively establish
the contents of earlier GitHub training runs.

Prepared a non-destructive corrected MUSAN view. musan_repair_lock.json pins the
three source files at upstream revision 3edcfdf89b56dbe6a395ff29f9c29489e03d1321,
using Hugging Face LFS SHA-256 and exact sizes. prepare_musan_repair_view.py
downloaded and verified three separate copies, retained the 760 intact original
references and preserved every original source_id/split. The corrected view at
output/personalized/musan_repair_view_run001/manifest.json passed full actual-audio
validation for all 763 entries: 536 train, 116 validation, 111 test. Its SHA-256
is d93ad3b34ed1584d44de6639a853089cd023e99b80928fbb500714e7039552c4.
Original WAVs, CSV, manifests and checksum files were not replaced; the dirty
manifest hashes still match the pre-task snapshot. Later experiments must choose
the corrected view explicitly. No new license/commercial-readiness finding or
production approval is implied by repairing audio integrity.

Five new probe input-guard tests, one truncated-audio regression covering intact,
even-byte and odd-byte cases, and five new repair/acquisition preservation tests
passed using explicit synthetic fixtures. Actual training/audit/repair evidence
above is separate from those software tests. New code runs only on explicit CLI
invocation; microphone and live wake/session integration remain unchanged. Family
validation, proper independent tests, background-hour evaluation and real-mic
acceptance are still required before enabling a personalized wake-up candidate.

Publication validation passed all 78 focused tests in one clean-checkout run
(the previous 67 plus five probe-input guards, one truncated-audio regression
and five repair/acquisition preservation tests). CI explicitly includes the new
probe and repair suites; truncated-audio regression is included in the existing
Hey TARS discovery pattern. Actual audio/model reports and replacement files stay
in the ignored original checkout. Live wake code, main voice loop, settings and
the production-readiness implementation are unchanged; only dataset validation
was strengthened. The existing PR #9 is updated to cover the full preparation,
bounded experiment and non-destructive integrity repair scope.

## 48. YouTube first-video selection and screen-reading feedback (2026-12-02)

The user reported that asking to play the first YouTube video failed and that
TARS could not reliably see the screen. Inspection found that video selection
only handled YouTube search layouts and could fall through to an arbitrary link;
smart_click then blindly pressed Enter and reported success after selection failed.
Screen description also treated an image capture as successful understanding.

Added a direct first-video voice route and shared visible-watch-link selection
for DOM and native accessibility. It excludes channel/Shorts links, hidden and
known sponsored candidates, deduplicates video IDs and follows visual order.
Home, search, channel and watch recommendation layouts use this route. When DOM
access is unavailable, it selects a verified existing YouTube tab in the same
browser and uses actual accessibility link values. It does not launch another
browser, create another profile or navigate over the protected dashboard. Generic
search failures cannot select an unrelated YouTube tab. Changed links/pages or
unverified focus stop the action. There is no blind Enter/Space fallback.

Navigation and playback now have separate evidence fields. DOM playback requires
the video clock to advance; an ad is reported separately. Native playback checks
the player Pause control plus advancing seek position or selected-tab audio.
Opening a watch URL alone reports playback unconfirmed. Native player evidence
does not establish that the intended content has finished buffering or that no
ad is present. Unavailable controls produce an actionable failure, not success.

Screen captures now have collision-resistant names and active-window identity
checks around capture. A changed foreground window prevents that image being
analyzed or attached to the model. Accessibility labels exclude hidden controls
and prioritize content labels; results explicitly distinguish vision,
accessibility-only reading and capture without understanding. describe_screen
fails honestly when neither image analysis nor readable controls are available.
Added common screen-reading phrases and retained the existing multimodal image
attachment path, provider selection and settings.

Verification in the original checkout: 21 new fully mocked selection, playback,
routing and capture-feedback regressions passed, plus 17 browser-continuity,
21 site-tab, 20 desktop-browser, 58 interaction, 15 vision, seven recovery,
eight fast-path and one vision-cascade tests (168 total). These checks use mock
desktop/cloud interfaces and do not establish live voice acceptance. A separate
real Bedrock image call used only a generated 640x360 red-square/blue-circle
picture and correctly named both shapes; no desktop capture was uploaded for
that probe. The configured model was global.anthropic.claude-opus-4-5-20251101-v1:0;
observed provider latency was 3096.1ms, estimated call cost USD 0.002010.

Before the browser-control tool stopped, a controlled public NASA YouTube search
in the existing Brave window exposed actual full watch URLs, and selecting the
first regular link reached its matching watch URL. A fresh accessibility view
showed the player Pause control and selected-tab Audio playing. This was a
manual automation observation, not execution of the new TARS voice path. The
browser-control tool then refused further input because it could not determine
the current browser URL confidently. No further browser input was attempted;
the test video may still need manual pausing. Full end-to-end voice playback
and live screen-reading acceptance remain pending after restarting TARS.

All private recordings, dirty training/metadata edits, Hey TARS production gate,
manual fallback and runtime wake/session configuration are preserved. This
browser/screen work makes no new household accuracy or readiness claim.

Publication-checkout validation passed 153 browser, interaction and vision
tests together using explicit unittest discovery (the original 152 from these
six suites plus one existing publication-only continuity regression). The first
module-qualified invocation could not import the local namespace test modules
in this Python environment; discovery resolved that test-launch issue. Runtime
source has no Git content differences from the original checkout. Windows CI
now explicitly discovers the 21 new mocked regressions. Production-gate source
has no diff against PR #9; the pre-existing dirty MUSAN metadata hashes remain
identical to the task-start snapshot. Live voice acceptance is still pending.

## 49. Brief website-opening replies (2026-12-02)

The user asked to remove spoken navigation implementation details. Native and
connected-browser opening replies now use short acknowledgments such as
"Opening YouTube." and "Opening GitHub." Verification flags, observed/requested
URLs and dashboard/site-tab protection remain unchanged. In-progress wording
does not claim a destination has loaded. Real failures still report errors;
the personality instructions keep routine tab/verification details internal.

Verification: 59 existing browser continuity, site-tab and YouTube regressions
passed in the original checkout. The existing unobserved-destination test now
checks the short reply while still requiring navigation_verified false. Direct
message checks returned the two examples above. No live browser input was used.

Inspection of PR #10's first Windows run (46862266304) found one failure among
255 tests: the older UIA wrapper fixture lacked the handle and visibility
interfaces now consumed by screen tools. Updated that fixture to represent a
visible HWND-backed wrapper; the exact failing test passed locally. Production
screen code and visibility checks were retained. Full Windows CI needs a fresh
run; no overall CI success or new live-device acceptance is claimed.

## 50. Open-new-tab voice routing (2026-12-02)

The user's real log showed "Open New Tab" reaching launch_application with the
app name "new tab", then failing the process/window check. The deterministic tab
pattern accepted "new tab" and "open tab" but omitted "open new tab". The COM
threading warning in that log did not explain this explicit routing mismatch.

The tab route now accepts open/create with optional "a" and "new", plus the
existing "new tab" and spoken "tap" variant. It calls smart_click's browser-tab
path rather than generic app launch or an unscoped foreground shortcut. Native
open_new_tab focuses the verified existing browser, records current tab IDs,
checks foreground before Ctrl+T and confirms a newly selected tab. It never
navigates an existing tab or launches another browser. No browser/focus/shortcut
or tab-confirmation failure can produce a successful reply. The fallback app
launcher also recognises the exact "new tab" target and delegates to that path,
so a model/tool call cannot spawn a process with that name. Success replies are
brief: "Opened a new tab."

Verification: eight new fully mocked routing/browser regressions passed, covering
the exact logged phrase and six variants, failure propagation, terminal-foreground
delegation, launcher fallback, missing browser, wrong focus, dashboard/site-tab
preservation and an ineffective shortcut. The existing interaction/tab tests were
updated for the verified browser path. Combined local browser/interaction/YouTube
checks passed 125 tests, and eight existing fast-path checks passed separately.
Syntax and scoped whitespace checks passed. No live desktop input or microphone
test was performed; restart TARS for interactive acceptance. An older broad GUI
test's new-tab segment now mocks the browser action and expects smart_click,
preventing that segment from opening a real tab during automated checks.

Private recordings, dirty training/metadata edits, production evidence gate,
Hey TARS settings and manual fallback are preserved. No wake readiness claim.

## 51. App-aware command routing (2026-12-02)

Added a command-routing layer that uses the foreground Windows process and, for
browser searches, the selected tab's verified address. A window title alone
cannot identify a search target. Explicit destinations retain priority. A bare
search in YouTube focuses the page's own search input; a query is entered there
only while its tab and field retain focus. WhatsApp contact searches use the
existing verified contact tools, and meaningful chat follow-ups keep their model
tool access scoped to WhatsApp. Background WhatsApp windows or stored contact
results cannot take priority over a different foreground app.

Known destinations such as AWS resolve to their websites before fuzzy folder
lookup. Browser navigation uses the existing website tabs, including dashboard
protection. A missing or ambiguous search box ends the action without sending
the query to another app. Explicit Google/YouTube searches follow their named
destination. The current foreground app is also supplied to the planner. Site
search requires a uniquely identifiable accessible search input; other controls
and apps still depend on their available tools and accessibility support.

The final focused run passed 101 tests across app routing, WhatsApp interactions
and send recovery, browser continuity/site tabs, and YouTube/screen recovery.
The separate interaction suite passed 58 tests. Focused cases exercised app
switching, AWS routing, foreground/tool restrictions, a changed browser tab,
and verified keyboard targeting. No live microphone or app acceptance was
performed. The previous PR #10 Windows run passed at 102f945; this separate
change requires its own GitHub run. No private data or wake configuration changed.

## 52. YouTube search control and local tab replies (2026-12-02)

The user confirmed opening a tab worked but reported two follow-up problems.
“So it's YouTube?” spent about nine seconds on a Bedrock screen-description
turn, and “Search for TTFSN” reached YouTube but failed to find a search box.
The exact Brave UI was observed directly: the YouTube page exposed an editable
Search ComboBox and an adjacent Search button. The old code enumerated only Edit
controls. The browser's own address bar was a separate Edit in browser chrome.

In the verified YouTube document, search now supports its editable ComboBox. It
sets the value directly, verifies it, invokes the uniquely identified adjacent
Search button, and checks the resulting YouTube URL. An unaccepted value never
triggers submission. Other existing text search inputs still require verified
focus before typing. Simple page-identity questions read the actual browser
address locally and recognise known new-tab pages without vision or an LLM.
Tab creation phrases run before general browser navigation. This preserves
“open tab” and the speech variant “open new tap” when Brave is foreground.

Live observation confirmed that setting a public NASA test query in the YouTube
control and clicking the adjacent button produced /results?search_query=NASA in
the existing Brave tab. The new voice path itself was not run on the microphone.
After correcting the tab-priority regression, 79 browser and routing checks and
eight additional fast-path tests passed locally. The pywinauto warning appeared
on an already successful action and was not the cause of this search failure.

## 53. Closing a website tab without closing Brave (2026-12-02)

The user's voice log showed "Close YouTube" calling close_active_window with
the YouTube page title. That tool sent Alt+F4 and closed the whole Brave window.
The command now resolves known website names to close_site_tab. This selects a
tab only after reading its browser address and matching the requested website;
it never relies on a tab or window title. A direct close_active_window call
with a known website name is also redirected to the tab action. Native app names
such as WhatsApp retain their existing close-window route.

If the site is the browser's last tab, a blank tab is opened and verified before
closing it. The close action checks that at least two tabs remain, that the
intended tab is selected and still has the expected URL, then sends Ctrl+W. It
reports success only after the original tab ID disappears while the same browser
window remains foreground. If no matching or verifiable site tab exists, it
leaves the browser open and reports the failure. Other website tabs and the
dashboard tab are preserved; a background site close restores the original tab.

Verification: 87 focused browser/routing/screen tests and eight existing
fast-path checks passed locally. The new tests cover the exact spoken command,
last-tab preservation, background-tab selection, missing site, ineffective
shortcuts and the direct window-tool guard. This was not a live voice or browser
acceptance test; restart TARS before retesting. No Hey TARS data or production
settings changed.

## WhatsApp contact-intent guard (2026-12-02)

The reported transcript "Move to the Fortran" was followed by an unwanted
WhatsApp contact search. A running WhatsApp window previously let a short bare
phrase become a contact name, and prior WhatsApp state or conversation history
could expose contact tools to the model on unrelated turns. Removed the bare
phrase, generic click and generic navigation shortcuts to contacts. A contact
search or chat open now needs contact/messaging intent in the current request,
an explicit search in foreground WhatsApp, or a pending result selection in
foreground WhatsApp. The orchestrator also checks contact and WhatsApp launch
tool calls, including when tool filtering is disabled. Bare "message", "chat"
and "text" ask for clarification instead of launching WhatsApp.

Focused mocked regressions cover the reported transcript, stale state/history,
both foreground and background WhatsApp, blocked model tool calls, explicit
contact requests and result selection. Existing app-routing, WhatsApp, browser
tab and Bedrock provider suites also passed locally. These are software tests,
not microphone acceptance; an STT error that itself sounds like a clear contact
command can still be interpreted as one. No runtime voice or model settings,
private audio, production evidence gate, or manual wake fallback were changed.

## Visible first-link routing (2026-12-02)

The user reported "Go to 11 labs" searching Google and a subsequent "Open the
first link" searching Google again. The app-relative navigation route consumed
the latter as a search query before screen or click tools could run. First-link
and first-result commands now reach smart_click before generic navigation.
The spoken forms "11 labs", "eleven labs", and "elevenlabs" navigate to the
verified https://elevenlabs.io/ website using the existing site-tab policy.

When the visible browser has no connected DOM, first-link selection inspects
visible, enabled accessibility hyperlinks in the selected document, checks the
page and selected link again, and uses the existing destination-site tab policy.
The dashboard, changed pages and unverifiable URLs stop the action. On Google
search pages it excludes Google-internal links and accessible sponsored labels;
accessibility metadata cannot guarantee that every ad is identified or that a
page exposes its desired links. No blind Enter or alternate browser is used.

Focused regression tests use mocked browser, accessibility and voice-routing
interfaces. The screen is not automatically analyzed on every voice command;
separate screen-description and UI-accessibility tools have their own evidence
and limitations. No live microphone, current-page or browser click was performed
in this change. The prior WhatsApp intent guard and private work remain intact.

## Offline speaker robustness work (2026-12-03)

Continued using existing recordings; no further family collection was requested.
At the previously frozen baseline thresholds, the phrase stage triggered on
30/200 three-second validation-only MUSAN/LibriSpeech prefixes; the existing
speaker stage accepted none of those 30. The fixed experimental phrase head
triggered on 26/200 of the same prefixes; the existing speaker stage accepted
none of those 26. These are short offline prefixes, not false triggers per hour.

A fixed, training-only augmented enrollment was compared with clean enrollment
at the same 0.55 speaker threshold on the existing 60 validation clips. For the
20 target clips, clean enrollment passed 20/20 clean, 7/20 with a synthetic
2 kHz low-pass and 1/20 with synthetic 6 dB white noise. Augmented enrollment
passed 19/20, 20/20 and 17/20 respectively; both rejected all 40 household
non-target clips under each condition. This demonstrates sensitivity under
specific synthetic distortions, not real-world recognition or general security.

An explicitly exploratory reuse of the already-consumed test recordings found
the augmented enrollment passed 4/20 target speaker clips versus 8/20 for the
original frozen experiment. Both results are poor; the revised recipe must not
be promoted. The reused test is not independent evidence for a revised model.
No threshold was tuned on test, no live microphone was tested, and no production
or personalized activation setting was changed. Voice-derived scores, reports,
and exploratory scripts remain private under ignored output/personalized.

Added probe_speaker_robustness.py as a repeatable offline validation-only
comparison. It rejects test inputs, checks audio hashes and source integrity,
does not overwrite reports, and explicitly marks its output as insufficient for
runtime enablement. Its synthetic regression tests do not establish model accuracy.
The separate production evidence gate and manual fallback are unchanged.

## Validation-only enrollment comparison (2026-12-03)

Compared seven fixed clean-versus-synthetic enrollment weights on the existing
training and household validation clips at the previously used 0.55 speaker
threshold. None of the individual weights met 19/20 target passes across all
three conditions (clean, synthetic low-pass and synthetic white noise) while
retaining the observed household rejection. After looking at those validation
results, explored a maximum-of-two-centroids rule combining clean enrollment
with a quarter-clean augmented enrollment. On the same validation clips it
passed 20/20 clean, 20/20 low-pass and 19/20 noise-transformed target clips,
and 0/40 household non-target clips in each condition. That rule was chosen
after observing the same validation data and is exploratory, not an independent
result or a calibrated security claim.

Using 200 previously selected validation-only three-second MUSAN/LibriSpeech
prefixes, that rule passed none of the 30 baseline-phrase triggers or 26
experimental-phrase triggers through both stages. This is not a continuous
background false-activation rate. The consumed household test clips were not
used in this comparison. All voice-derived reports and prototype scripts remain
under ignored output/personalized; the reusable validation diagnostic records
the fixed weights and labels the after-observation ensemble as exploratory.
No model, threshold, production gate, microphone behavior or manual fallback was
changed. No further family recordings are required to continue development.

A further check used 100 additional LibriSpeech dev-clean validation prefixes
whose audio hashes were absent from the prior 200-prefix diagnostic. Eight
source IDs overlapped the earlier samples, so this remains same-corpus validation,
not independent speaker evidence. The baseline phrase stage triggered on 18/100
and the experimental phrase stage on 13/100; the validation-selected two-centroid
speaker rule rejected all of those triggers. This still measures only short
prefixes, not continuous-background false activations per hour. The private
speaker_ensemble_extra_speech_20261203_run001.json report and its prototype
remain ignored; no test clips, runtime settings or readiness claims changed.

## Offline streamed background validation (2026-12-03)

Ran full WAVs from 100 MUSAN noise and 100 LibriSpeech dev-clean validation
sources through the frozen baseline phrase model, diagnostic phrase head and
validation-selected two-centroid speaker rule. The sources contained 3,446.76
seconds of real audio; 2,871.96 seconds were eligible after excluding the first
three seconds of each source. Model/event state was reset per source. At fixed
thresholds (baseline phrase 0.10, candidate phrase 0.50, speaker 0.55), the
baseline produced 18 phrase events and the candidate 55; neither produced a
two-stage activation in eligible audio. Counting uses rising threshold crossings,
one-second per-model cooldown and the previous three real seconds for speaker
scoring. Partial terminal frames were zero-padded only for inference. This is a
validation-selected experiment over separate recordings, not a real-room stream,
an independent test, a continuous-background production FAR, or proof of safety.

Added an explicit offline streaming diagnostic with source/model/manifest hash
checks, validation-only source selection, honest eligible-duration accounting,
and no runtime integration. A boundary correction excludes exactly-three-second
sources from event counts; the completed full run had zero events in the 25
sources at or below that length, so its results are unaffected. The original
source used by the full run was preserved alongside its ignored private report.
The corrected diagnostic passed a real four-source smoke run and synthetic tests;
its results do not enable or approve a model. Existing production evidence and
manual fallback remain unchanged, and no family recordings were required.

## Repeatable offline speaker candidate (2026-12-04)

The previously validation-selected clean-or-quarter-clean two-centroid speaker
recipe now has a reusable offline implementation. On the same 60 household
validation clips its scores exactly matched the prior diagnostic (maximum
absolute difference 0.0); at the existing 0.55 threshold the target passed
20/20 and each of the other two speakers passed 0/20. These are repeated
validation observations, not new evidence of accuracy on a fresh session.
No previously consumed test clips were used. Candidate unit tests use synthetic
audio. This is speaker scoring only: it is not a microphone loop, a complete
wake feature, a production-readiness result, or runtime enablement. The gate
and manual fallback remain unchanged. The local voice-derived scores stay in
the ignored personalized output directory.

## Manual microphone trial (2026-12-04)

Added a separate, user-started microphone diagnostic for the existing offline
phrase model and validation-selected speaker candidate. It displays phrase and
speaker outcomes but cannot run commands or enable TARS. Temporary speaker audio
is deleted; an optional new local report contains aggregate counts only and never
overwrites an existing report. Audio overflow stops the trial rather than being
treated as reliable results. Synthetic tests cover streaming warm-up, scoring,
invalid inputs and non-overwriting aggregate reports. Replaying previous target
validation clips exercised the stream logic but is not microphone evidence.
Any live-trial observations must be recorded separately and interpreted with
their actual conditions. The production gate and manual fallback are unchanged.


## Hey TARS evidence binding (2026-12-04)

An audit found that the prior readiness gate could accept internally inconsistent
synthetic reports: for example, a report could claim hours of negative audio when
the manifest described only seconds. The experimental evaluator and gate now bind
reports to the model and manifests, check the actual audio metadata and hashes,
require isolated human validation and test partitions, freeze a single threshold
before testing, recompute metrics from counts, and require matching physical-mic
attestation. Existing unbound reports intentionally fail these checks. The gate's
existing numerical requirements and manual fallback are unchanged; passing the
gate only permits review and never enables the feature automatically.

These checks validate consistency, not the authenticity of self-reported consent
or microphone attestations. Automated tests use synthetic fixtures and do not
establish dataset quality, real-device performance, or production readiness.
Personal recordings and their results remain local and are not included here.
Verification: 75 Hey TARS software tests and 19 personalized-evaluation tests
passed on Windows. These results are not real-device or production evidence.

## Prepared personalized wake integration (2026-12-04)

Added an explicitly requested runtime configuration path that first checks the
existing general gate and separate, bound personalized validation and held-out
test evidence. A passing gate permits interactive human review only. Missing,
invalid or declined evidence switches to typed mode; it never falls through to
ambient direct transcription. The prepared stream checks mute and device identity,
closes the microphone before accepting commands, handles input interruptions,
and supports a time-limited conversation and manual typed fallback.

The integration is not enabled by default, has not passed production evidence,
and has not been exercised end to end on a real device. The existing combined
positive test manifest contains no qualifying real-human test entries, so it
cannot meet the existing 100-clip/10-speaker general gate. Previous validation
or consumed test recordings must not be relabeled as independent evidence.
The user should not be asked for more family recordings merely to continue
development. The optional review workflow and its limitations are documented in
`training/hey_tars/PERSONALIZED_WAKE_REVIEW.md`.

Synthetic tests cover readiness, frozen thresholds, source lifecycle, mute,
session expiry, and typed fallback. A single previously used validation recording
was replayed through the prepared engine to check code-path parity; this is not
new accuracy or live-microphone evidence. The production gate and manual fallback
remain intact. Private audio, scores, attestations, and model files remain local.

## Open versus go to a website (2026-12-02)

The user requested distinct voice actions: "open YouTube" creates a new
YouTube tab, while "go to YouTube" selects an already-open YouTube tab. This
also applies to the recognized unambiguous website names in the command route.
Opening uses the known website address directly in a newly verified tab in the
existing browser; it does not require a Google search. Switching verifies the
selected tab's actual URL without reloading or navigating it. If the site is
not already open, TARS reports that and suggests saying open. Explicitly opening
the same site again can therefore create another site tab at the user's request;
the dashboard and other sites are not navigated over. A selected site tab's
verified URL updates browser context for later follow-ups.

Focused mocked tests cover both spoken commands, an existing YouTube watch URL,
new-tab creation, the missing-site failure, other site tabs and dashboard
preservation. These tests do not establish live microphone or browser acceptance.
All pre-existing workspace changes and the wake-word evidence gate remain intact.
