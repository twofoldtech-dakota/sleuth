"""
duplicates.py — find primitives that began as copies and have since DIVERGED.

Plain overlap is a minor smell. The landmine is two primitives ~identical in
most of their body but differing in a behavioral line — in a managed-services
context that is exactly how a teammate ships the wrong publish target or the
wrong environment. So we don't just report 'these look similar'; we surface the
similarity ratio AND the concrete diff so the drift is visible and citable.

stdlib difflib only; no embeddings, no external deps.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field

from frontmatter import Primitive

# Pairs above this ratio but below identity are 'suspected divergent duplicates'.
SIMILARITY_FLOOR = 0.70
NEAR_IDENTICAL_CEIL = 0.999


def _normalize(body: str) -> list[str]:
    lines = []
    for ln in body.splitlines():
        s = ln.strip()
        if not s:
            continue
        lines.append(s)
    return lines


@dataclass
class DuplicatePair:
    a_name: str
    b_name: str
    a_kind: str
    b_kind: str
    a_path: str
    b_path: str
    similarity: float
    diff: list[str] = field(default_factory=list)
    divergent_lines: int = 0


def find_divergent_duplicates(prims: list[Primitive]) -> list[DuplicatePair]:
    candidates = [p for p in prims if p.kind in ("skill", "agent", "command")]
    out: list[DuplicatePair] = []

    for i in range(len(candidates)):
        for j in range(i + 1, len(candidates)):
            a, b = candidates[i], candidates[j]
            a_lines, b_lines = _normalize(a.body), _normalize(b.body)
            if len(a_lines) < 3 or len(b_lines) < 3:
                continue

            ratio = difflib.SequenceMatcher(None, a_lines, b_lines).ratio()
            if ratio < SIMILARITY_FLOOR or ratio > NEAR_IDENTICAL_CEIL:
                continue

            diff = list(difflib.unified_diff(
                a_lines, b_lines,
                fromfile=a.name, tofile=b.name, lineterm="",
            ))
            divergent = sum(
                1 for d in diff
                if (d.startswith("+") or d.startswith("-"))
                and not d.startswith(("+++", "---"))
            )

            out.append(DuplicatePair(
                a_name=a.name, b_name=b.name,
                a_kind=a.kind, b_kind=b.kind,
                a_path=a.path, b_path=b.path,
                similarity=round(ratio, 3),
                diff=diff,
                divergent_lines=divergent,
            ))

    out.sort(key=lambda d: d.similarity, reverse=True)
    return out
