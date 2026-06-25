"""
descriptions.py — score the triggering quality of skill/agent descriptions.

Rationale: in Claude Code the `description` field is not a label — it is the
routing mechanism. The orchestrator decides whether to surface a skill or
delegate to an agent by reading the description. A vague description is a
buried capability *by construction*: nothing can fire it.

IMPORTANT — this is a transparent heuristic *prefilter*, not ground truth. It
exists to hand the synthesis (frontier-model) layer a ranked shortlist of
suspect descriptions with reasons attached. The model adjudicates; the script
only flags. Every component of the score is reported so a human can audit it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# Phrases that signal explicit trigger conditions — the single strongest marker
# of a description written to route rather than to label.
TRIGGER_PATTERNS = [
    r"\buse (this|the|it)\b",
    r"\buse when\b",
    r"\buse after\b",
    r"\buse for\b",
    r"\buse proactively\b",
    r"\bwhenever\b",
    r"\btrigger(s|ed)?\b",
    r"\bmust be used\b",
    r"\binvoke(d)? when\b",
    r"\bwhen the user\b",
]

# Generic filler that, when it dominates, indicates a non-discriminating
# description. Presence isn't fatal; *domination* is.
GENERIC_TERMS = {
    "helps", "help", "stuff", "things", "various", "general", "handles",
    "handle", "manages", "manage", "deals", "deal", "works", "work",
    "does", "do", "task", "tasks", "code", "files", "file", "data",
    "checks", "check", "process", "processing", "thing", "misc",
    "utility", "helper", "tool", "tools",
}

STOPWORDS = {
    "a", "an", "the", "and", "or", "to", "of", "for", "with", "in", "on",
    "this", "that", "it", "is", "are", "be", "by", "as", "from", "at",
    "use", "when", "after", "if", "into", "your", "you", "user", "users",
    "should", "will", "can", "may", "such", "than", "then", "them", "they",
}

WORD = re.compile(r"[A-Za-z][A-Za-z0-9._/-]*")


@dataclass
class DescriptionScore:
    name: str
    kind: str
    score: int                       # 0..100, higher = better triggering
    weak: bool                       # below the actionable threshold
    components: dict[str, int] = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)
    salient_terms: list[str] = field(default_factory=list)


WEAK_THRESHOLD = 45


def salient_terms(description: str) -> list[str]:
    """Domain-bearing terms: lowercased non-stopword, non-generic tokens."""
    terms = []
    for w in WORD.findall(description):
        lw = w.lower()
        if lw in STOPWORDS or lw in GENERIC_TERMS:
            continue
        if len(lw) <= 2:
            continue
        terms.append(lw)
    # de-dup preserving order
    seen = set()
    out = []
    for t in terms:
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out


def score_description(name: str, kind: str, description: str) -> DescriptionScore:
    desc = (description or "").strip()
    components: dict[str, int] = {}
    reasons: list[str] = []

    # --- length band ---------------------------------------------------------
    n = len(desc)
    if n == 0:
        components["length"] = 0
        reasons.append("empty description: capability cannot be routed")
    elif n < 40:
        components["length"] = 5
        reasons.append(f"very short description ({n} chars): unlikely to disambiguate")
    elif n < 80:
        components["length"] = 14
        reasons.append(f"short description ({n} chars)")
    elif n <= 700:
        components["length"] = 25
    else:
        components["length"] = 16
        reasons.append(f"very long description ({n} chars): may dilute the trigger signal")

    # --- explicit trigger conditions ----------------------------------------
    trig = sum(1 for p in TRIGGER_PATTERNS if re.search(p, desc, re.IGNORECASE))
    if trig == 0:
        components["triggers"] = 0
        reasons.append("no explicit trigger condition (no 'use when' / 'trigger' phrasing)")
    elif trig == 1:
        components["triggers"] = 18
    else:
        components["triggers"] = 30

    # --- specificity (salient vs generic) -----------------------------------
    sterms = salient_terms(desc)
    all_tokens = [w.lower() for w in WORD.findall(desc) if w.lower() not in STOPWORDS]
    generic_hits = sum(1 for t in all_tokens if t in GENERIC_TERMS)
    specificity = len(set(sterms))
    if specificity == 0:
        components["specificity"] = 0
        reasons.append("no domain-specific terms: description is pure filler")
    elif specificity <= 2:
        components["specificity"] = 8
        reasons.append(f"only {specificity} domain term(s): weak specificity")
    elif specificity <= 5:
        components["specificity"] = 18
    else:
        components["specificity"] = 25

    if all_tokens and generic_hits / max(1, len(all_tokens)) > 0.5:
        components["specificity"] = min(components["specificity"], 6)
        reasons.append("description dominated by generic filler terms")

    # --- enumeration / multiple conditions ----------------------------------
    enum = desc.count(",") + len(re.findall(r"\bor\b", desc, re.IGNORECASE))
    if enum >= 2:
        components["enumeration"] = 20
    elif enum == 1:
        components["enumeration"] = 10
    else:
        components["enumeration"] = 0

    raw = sum(components.values())
    score = max(0, min(100, raw))
    weak = score < WEAK_THRESHOLD

    return DescriptionScore(
        name=name,
        kind=kind,
        score=score,
        weak=weak,
        components=components,
        reasons=reasons,
        salient_terms=sterms,
    )


def _stem(term: str) -> str:
    """Crude suffix stripping so review/reviews/reviewing collapse together.
    Not linguistically correct — just enough to stop the containment heuristic
    from missing obvious morphological variants."""
    for suf in ("ing", "ed", "es", "s"):
        if term.endswith(suf) and len(term) - len(suf) >= 3:
            return term[: -len(suf)]
    return term


def detect_trigger_collisions(scores: list[DescriptionScore]) -> list[dict]:
    """Flag a weak description whose domain terms are largely *contained*
    within a strong description's terms.

    This is the canonical 'wrong skill fires' hazard: a generic skill competes
    for requests a specific skill should own. Containment (|A∩B| / |A|), not
    Jaccard, because the generic set is small and we care whether it is a subset
    of the specific set.
    """
    collisions: list[dict] = []
    strong = [s for s in scores if not s.weak and len(s.salient_terms) >= 3]
    weak = [s for s in scores if s.weak and len(s.salient_terms) >= 1]

    for w in weak:
        wset = {_stem(t) for t in w.salient_terms}
        wdisplay = set(w.salient_terms)
        for s in strong:
            sset = {_stem(t) for t in s.salient_terms}
            if not wset:
                continue
            containment = len(wset & sset) / len(wset)
            if containment >= 0.6:
                shared_display = sorted(
                    t for t in (wdisplay | set(s.salient_terms))
                    if _stem(t) in (wset & sset)
                )
                collisions.append({
                    "weak": w.name,
                    "weak_kind": w.kind,
                    "strong": s.name,
                    "strong_kind": s.kind,
                    "containment": round(containment, 2),
                    "shared_terms": shared_display,
                    "note": (
                        f"'{w.name}' has a vague description whose terms are "
                        f"{int(containment * 100)}% contained in '{s.name}'. The "
                        f"orchestrator may route requests meant for '{s.name}' to "
                        f"'{w.name}', or fire neither confidently."
                    ),
                })
    return collisions
