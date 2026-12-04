# TARS repository workflow

- The maintainer authorizes routine Git fetch, pull, feature-branch push, and
  pull-request creation when needed. Do not wait for approval for those steps.
- Check branch and working-tree state first. Preserve all existing changes.
  When incoming updates overlap unfinished files, integrate and verify in an
  isolated worktree rather than stashing, discarding, or overwriting user work.
- Until the Hey TARS feature is complete, publish completed, verified changes
  on `codex/` feature branches and open a PR. After Hey TARS is complete, work
  on `master` instead of feature branches, as the maintainer requested. Preserve
  unfinished work when switching. Inspect relevant CI results and report failures
  honestly. Working on `master` does not by itself authorize publishing to it.
- Ask before merging into the default branch, force-pushing, rewriting shared
  history, discarding files, or taking other destructive actions.
- Do not commit credentials, databases, raw voice recordings, or private consent
  evidence. Keep the production evidence gate and manual fallback intact.
- Update TARS_MASTER_CONTEXT.md with verified outcomes. A passing software test
  is not real-device, dataset, or production-readiness evidence.
- Keep the dashboard in its own protected tab. Website navigation must reuse
  the user's visible browser window, create one separate work tab per website,
  and reuse that site's tab for follow-ups (GitHub profile -> repo -> pulls).
  Do not silently create another browser, profile, or window. Never navigate
  over the dashboard or another website's tab.
