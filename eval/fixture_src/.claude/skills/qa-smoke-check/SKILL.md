---
name: qa-smoke-check
description: Run the post-deploy smoke suite against the McCormick QA environment and report failures grouped by brand site.
---
# QA smoke check

1. Resolve the QA base URL from the $MCCORMICK_QA_BASEURL environment variable.
2. Use the mcp__sitecore__publish_and_verify tool to confirm each brand site responds.
3. Summarize failures grouped by brand, with the failing route for each.
