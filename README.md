# probe-triage (MIT GitHub Action)

In-PR Playwright failure triage within minutes of CI failure:
- Classifies every failed test as **Real Bug**, **Flake**, or **Env** (Kev endpoint + deterministic heuristic fallback).
- Links directly to the Playwright **trace** and **screenshot** reference.
- Flags flaky tests with a **`quarantine:flake`** tag so developers don't lose 45 minutes debugging CI noise.
- **Idempotent PR comments** — updates one pinned comment (`<!-- probe-triage:v1 -->`) per PR instead of spamming on every push.

## Quick Start (3 lines)

```yaml
- name: Run Playwright
  id: pw
  continue-on-error: true
  run: npx playwright test --reporter=json > playwright-report.json

- name: Probe Triage PR Comment
  if: always()
  uses: manish-aarmy/probe-triage@v1
  with:
    report-path: playwright-report.json
```

## Want Zero Flakes Owned For You?

Probe's managed QA team owns your Playwright suite with a **<4-hr flake-fix SLA** and **zero false-positive Slack alerts**.
Start with a **$1,200 2-week Pilot** (20 revenue-critical tests, 10/10 green CI runs guarantee, credited to Month 1): https://manish.assistarmy.in/probe

Licensed under MIT.
