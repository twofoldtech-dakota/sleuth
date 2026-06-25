"""
gitarch.py — read the commit strata to recover *why* primitives exist.

Most discovery tools ignore git. That throws away the highest-inference signal
available: a hook introduced in a commit literally messaged "fix prod
publishing" is not a neutral artifact — it is a fossil of an 11pm incident, and
its rationale belongs in the knowledge-to-preserve register.

Graceful degradation is a first-class feature here, not an afterthought: if the
target is not a git repo, or messages are garbage, we say so explicitly and let
the blind-spot appendix record that the rationale signal was unavailable. We
never fabricate a rationale; the inferred 'why' is always tagged as inference.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

# Commit-message language that marks an incident / defensive fossil.
INCIDENT_TERMS = re.compile(
    r"\b(fix|hotfix|bug|broke|broken|break|prod|production|emergency|urgent|"
    r"revert|workaround|work-around|hack|temp|temporary|patch|regress|"
    r"publish|publishing|deploy|outage|incident|rollback|guard|block|prevent)\b",
    re.IGNORECASE,
)


@dataclass
class GitFossil:
    path: str
    first_commit_sha: str
    first_commit_date: str
    first_commit_subject: str
    incident_terms: list[str] = field(default_factory=list)
    all_subjects: list[str] = field(default_factory=list)
    inferred_rationale: str = ""   # ALWAYS phrased as inference


@dataclass
class GitArchaeology:
    available: bool
    reason: str = ""
    fossils: list[GitFossil] = field(default_factory=list)


def _run(args: list[str], cwd: Path) -> tuple[int, str, str]:
    p = subprocess.run(args, cwd=str(cwd), capture_output=True, text=True)
    return p.returncode, p.stdout.strip(), p.stderr.strip()


def archaeology(root: Path, file_paths: list[str]) -> GitArchaeology:
    code, out, _ = _run(["git", "rev-parse", "--is-inside-work-tree"], root)
    if code != 0 or out.strip() != "true":
        return GitArchaeology(
            available=False,
            reason="target is not a git repository: commit-history rationale "
                   "inference is unavailable (static content only).",
        )

    fossils: list[GitFossil] = []
    for fp in file_paths:
        # Full history of this file, oldest first, subject lines only.
        code, out, _ = _run(
            ["git", "log", "--follow", "--reverse", "--format=%H%x1f%aI%x1f%s", "--", fp],
            root,
        )
        if code != 0 or not out:
            continue
        rows = [r for r in out.splitlines() if r.strip()]
        parsed = []
        for r in rows:
            parts = r.split("\x1f")
            if len(parts) == 3:
                parsed.append(parts)
        if not parsed:
            continue

        first_sha, first_date, first_subj = parsed[0]
        subjects = [p[2] for p in parsed]
        hits = sorted(set(t.lower() for t in INCIDENT_TERMS.findall(" ".join(subjects))))

        rationale = ""
        if hits:
            rationale = (
                f"INFERRED (from commit history, not author-confirmed): this "
                f"artifact most likely exists to address a "
                f"{', '.join(hits)} situation. Introducing/representative commit "
                f"subject: \"{first_subj}\". Treat as a load-bearing fossil until "
                f"confirmed otherwise."
            )

        fossils.append(GitFossil(
            path=fp,
            first_commit_sha=first_sha[:10],
            first_commit_date=first_date,
            first_commit_subject=first_subj,
            incident_terms=hits,
            all_subjects=subjects,
            inferred_rationale=rationale,
        ))

    return GitArchaeology(available=True, fossils=fossils)
