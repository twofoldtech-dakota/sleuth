"""
graph.py — build the invocation graph and classify reachability.

Edges: primitive A -> primitive B when A's body references B's *name* (with
token boundaries so `publish-site` does not spuriously match
`publish-site-canary`). Commands reference agents/skills they orchestrate;
agents reference skills; CLAUDE.md references whatever is always-loaded.

The hard part is not finding orphans (no inbound edge) — it is NOT crying wolf
on entry points. A node with no inbound edge is only *dead* if it cannot be
reached by any mechanism:

  - commands       : user-typed entry points. No inbound edge is EXPECTED.
                     Never 'dead' by reachability.
  - hooks          : event-fired by Claude Code. Never 'dead' by reachability.
  - skills/agents  : reachable in three ways — (1) referenced by another
                     primitive's body, (2) named in CLAUDE.md (always loaded),
                     or (3) auto-delegated by the orchestrator on a STRONG
                     description match. So a skill/agent is dead only if it has
                     no inbound edge, is absent from CLAUDE.md, AND its
                     description is too weak to be auto-surfaced.

That last clause is why description scoring feeds this module: the sharpest,
highest-confidence 'dead' verdict is a no-inbound, not-in-CLAUDE.md primitive
whose description also cannot fire it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from frontmatter import Primitive


def _ref_regex(name: str) -> re.Pattern:
    # Treat hyphen/underscore/dot/slash as part of the token so a shorter name
    # cannot match inside a longer hyphenated name.
    esc = re.escape(name)
    return re.compile(rf"(?<![\w./-]){esc}(?![\w./-])")


@dataclass
class GraphResult:
    edges: list[tuple[str, str, int]] = field(default_factory=list)   # (src_key, dst_key, src_line)
    inbound: dict[str, list[str]] = field(default_factory=dict)       # dst_key -> [src_key]
    dead: list[dict] = field(default_factory=list)
    entry_points: list[dict] = field(default_factory=list)
    referenced_in_claude_md: dict[str, list[int]] = field(default_factory=dict)


def _key(p: Primitive) -> str:
    return f"{p.kind}:{p.name}"


def build_graph(prims: list[Primitive], weak_names: set[str]) -> GraphResult:
    """weak_names: set of '<name>' whose descriptions scored weak (can't auto-fire)."""
    res = GraphResult()

    referenceable = [p for p in prims if p.kind in ("skill", "agent", "command")]
    claude_mds = [p for p in prims if p.kind == "claude_md"]

    # Precompile reference matchers for every referenceable target.
    matchers = {_key(p): (_ref_regex(p.name), p) for p in referenceable}

    # Sources that can reference others: commands, agents, skills, claude_md.
    sources = [p for p in prims if p.kind in ("command", "agent", "skill", "claude_md")]

    inbound: dict[str, set[str]] = {k: set() for k in matchers}

    for src in sources:
        src_key = _key(src)
        for dst_key, (rx, dst) in matchers.items():
            if dst.path == src.path:
                continue  # don't let a file reference itself
            m = rx.search(src.body)
            if m is None:
                continue
            line = src.body_start_line + src.body[: m.start()].count("\n")
            res.edges.append((src_key, dst_key, line))
            if src.kind == "claude_md":
                res.referenced_in_claude_md.setdefault(dst.name, []).append(line)
            inbound[dst_key].add(src_key)

    res.inbound = {k: sorted(v) for k, v in inbound.items()}

    # Classify reachability.
    for p in referenceable:
        k = _key(p)
        has_inbound = len(inbound.get(k, set())) > 0
        in_claude_md = p.name in res.referenced_in_claude_md

        if p.kind == "command":
            if not has_inbound:
                res.entry_points.append({
                    "name": p.name, "kind": p.kind, "path": p.path,
                    "why": "command with no inbound reference = user-typed entry point (expected, not dead)",
                })
            continue

        # skill or agent
        if has_inbound or in_claude_md:
            continue

        weak_desc = p.name in weak_names
        if weak_desc:
            res.dead.append({
                "name": p.name, "kind": p.kind, "path": p.path,
                "confidence": "high",
                "why": (
                    "no inbound reference, not named in CLAUDE.md, AND weak "
                    "description: cannot be invoked explicitly (nothing names it) "
                    "and cannot be auto-delegated (description won't fire it)."
                ),
            })
        else:
            res.dead.append({
                "name": p.name, "kind": p.kind, "path": p.path,
                "confidence": "moderate",
                "why": (
                    "no inbound reference and not named in CLAUDE.md. Description "
                    "is strong enough that the orchestrator *could* auto-delegate, "
                    "so this may be a live auto-surfaced capability rather than "
                    "dead — verify against actual usage."
                ),
            })

    return res
