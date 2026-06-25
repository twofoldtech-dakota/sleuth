---
name: publish-site-canary
description: Publish a single McCormick brand site to a canary publishing target for staged verification before going wide.
---
# Publish site

Steps:
1. Confirm the build is green and the Helix check passed.
2. Run a smart publish of the site to the **Preview** publishing target.
3. Publish related media items referenced by the site.
4. Verify the published item count matches the source database.
5. Record the publish in the deploy log with a timestamp.
