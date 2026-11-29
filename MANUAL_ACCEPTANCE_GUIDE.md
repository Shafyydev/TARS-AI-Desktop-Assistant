# TARS Manual Acceptance Testing Guide

## Launch

From `D:\codehub\TARS`:

```powershell
python main.py
```

Expected startup:
- TARS initializes without configuration errors.
- Active provider reports `bedrock`.
- Active model reports `global.anthropic.claude-opus-4-5-20251101-v1:0`.
- Groq remains configured as fallback.

## Required Environment

- Windows desktop session with interactive mouse/keyboard.
- Valid AWS credentials/profile `tars` with Bedrock access in `ap-south-1`.
- `GROQ_API_KEY` configured for fallback.
- `config/settings.yaml` unchanged from promoted production configuration.
- `.env` should use `AI_PROVIDER=bedrock`.

## Manual Test Checklist

1. Launch TARS.
   Expected: application starts, no crash, provider status reports Bedrock.

2. Ask: "What is the current time?"
   Expected: Claude Opus responds correctly and quickly.

3. Ask: "Get system telemetry."
   Expected: system telemetry tool executes and result is reported.

4. Ask: "List running applications."
   Expected: running applications are listed.

5. Ask: "Open Notepad."
   Expected: Notepad launches.

6. Ask: "Open Notepad and type hello."
   Expected: Notepad launches and `hello` is typed.

7. Ask: "What is 17 * 23?"
   Expected: answer is `391`.

8. Ask: "Open WhatsApp."
   Expected: WhatsApp Desktop opens, not Brave/Chrome.

9. Ask: "Search for Shafyy."
   Expected: WhatsApp search runs and results are reported.

10. Ask: "Open the first chat."
    Expected: first WhatsApp search result opens and title is verified.

11. Ask: "Send a message saying hi."
    Expected: message is typed and verified; no duplicate sends.

12. Ask: "What message did you send?"
    Expected: TARS recalls the sent message from memory.

13. Ask: "Close WhatsApp."
    Expected: WhatsApp closes.

## Logs and Observability

Check logs for:
- Provider selection (`bedrock`).
- Latency.
- Tool execution.
- Verification results.
- Errors without credentials or secrets.

## Known Limitations

- Genuine AWS service-failure behavior remains NOT TESTED/BLOCKED.
- Cost enforcement is routing-level and pre-dispatch; actual spend reconciliation uses estimated token counts.
- Vision routing is enabled but should be monitored during manual use.
- Groq fallback is available but not live-tested against genuine AWS throttling.
- Interactive acceptance requires a real Windows desktop; sandbox execution is not equivalent.