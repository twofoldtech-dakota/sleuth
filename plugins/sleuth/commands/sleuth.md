---
description: Run the sleuth discovery & archaeology pipeline on a Claude Code system and produce a ranked, evidence-linked System Dossier. Read-only on the target.
argument-hint: [target-dir]
allowed-tools: Bash, Read, Grep, Glob, Task
---

Run a full **sleuth** investigation of the Claude Code system at `$1`
(default: the current repository root). Follow the `sleuth` skill's methodology
and invariants exactly. **You are read-only on the target**: do not edit,
create, move, or delete anything inside it. The only file you write is the
dossier, and it lands outside the analyzed tree.

The deterministic harvester ships inside this plugin. Invoke it by its absolute
path so it resolves no matter which project the user is in:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/harvest/harvest.py" "${1:-.}" \
  --out ./sleuth-evidence.json --report ./sleuth-harvest.md
```

(If `python3` is not on PATH, fall back to `python` — the harvester is
stdlib-only and needs no install.)

Execute the four passes in order:

1. **Breadth — harvest.** Run the command above. Read `./sleuth-harvest.md` for
   the noise-free summary and keep `./sleuth-evidence.json` as the structured
   source of truth. Report the inventory counts and headline counts (dead /
   dupes / shadow / preserve / collisions) before going deeper.

2. **Depth.** From the evidence, assemble the high-signal worklist: every
   preserve-candidate, both sides of every divergent-duplicate pair, every
   shadow-dependency primitive, and every dead item with plausible consequence.
   Delegate that worklist to the **sleuth-depth** subagent (pass it the file
   paths and `./sleuth-evidence.json`). It reads those primitives in full and
   returns, per item, what each actually does and any behavior the static
   harvest could not see.

3. **Synthesis.** Delegate to the **sleuth-synthesis** subagent with
   `./sleuth-evidence.json` plus the depth findings. It produces the draft
   System Dossier in the six-section contract from the skill, ranked by blast
   radius, every finding carrying a `path:line` (or commit SHA) citation.

4. **Adversarial self-check.** Delegate the draft dossier plus
   `./sleuth-evidence.json` to the **sleuth-adversary** subagent. It attacks
   every finding — proving reachability against "dead" verdicts, confirming
   each duplicate diff is real and material, verifying every evidence link
   supports its claim. Apply its verdicts: drop or downgrade anything that does
   not survive.

Finally, write the surviving, corrected dossier to
`./sleuth-dossier-<YYYY-MM-DD>.md` (outside the analyzed tree). Then give the
user a five-line summary: the single highest-blast-radius finding, the count of
undocumented guardrails to preserve, the count of genuinely-dead capabilities,
the most material divergent duplicate, and the top blind spot. Do not pad it.

These three subagents ship with this plugin; Claude Code registers them on
install. If your environment namespaces plugin agents, they appear as
`sleuth:sleuth-depth`, `sleuth:sleuth-synthesis`, and `sleuth:sleuth-adversary`
— delegate by role and the orchestrator will route correctly either way.
