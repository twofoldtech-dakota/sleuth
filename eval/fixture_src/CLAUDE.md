# McCormick orchestration harness

This project automates fullstack Sitecore delivery for the McCormick managed-services
engagement (multiple brand sites on a shared XP instance).

## Conventions
- All Sitecore C# changes must pass the `helix-layer-check` skill before commit.
- Releases go out one brand site at a time via the deploy pipeline.
- Staged rollouts use the `publish-site-canary` skill to push to a canary target first,
  then go wide once the canary is verified.

## Build
- `dotnet build` from the solution root.
- Treat analyzer warnings as errors.
