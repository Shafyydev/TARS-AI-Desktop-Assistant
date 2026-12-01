# TARS repository workflow

- The maintainer authorizes routine Git fetch, pull, feature-branch push, and
  pull-request creation when needed. Do not wait for approval for those steps.
- Check branch and working-tree state first. Preserve all existing changes.
  When incoming updates overlap unfinished files, integrate and verify in an
  isolated worktree rather than stashing, discarding, or overwriting user work.
- Publish completed, verified changes on `codex/` feature branches and open a PR.
  Inspect relevant CI results and report failures honestly.
- Ask before merging into the default branch, force-pushing, rewriting shared
  history, discarding files, or taking other destructive actions.
- Do not commit credentials, databases, raw voice recordings, or private consent
  evidence. Keep the production evidence gate and manual fallback intact.
- Update TARS_MASTER_CONTEXT.md with verified outcomes. A passing software test
  is not real-device, dataset, or production-readiness evidence.
- Browser tasks must reuse the user's visible browser and current tab across
  follow-ups. Do not silently create another browser, profile, window, or tab.
  Use a new tab/window only when the user explicitly requests one.
