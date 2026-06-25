---
description: Deploy a single McCormick brand site end to end — build, Helix check, publish, and verify.
argument-hint: <brand-site>
---
Deploy the brand site "$1" through the full release pipeline.

1. Build the solution, then run the **helix-layer-check** skill. Stop on any layer violation.
2. Use the **publish-site** skill to publish "$1" to the Internet publishing target.
3. Delegate verification to the **publish-verifier** subagent and wait for its report.
4. Record the outcome in the deploy log.
