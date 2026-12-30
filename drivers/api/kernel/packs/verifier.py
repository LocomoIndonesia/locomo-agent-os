"""kernel/packs/verifier.py — Pure, safe evaluators for VerifierGatePack rules."""
from __future__ import annotations

import fnmatch
import re
from pathlib import Path
from typing import Any, Dict, List, Sequence

from kernel.packs.models import VerifierGate


def check_diff_scope(changed_files: Sequence[str], writable_paths: Sequence[str]) -> Dict[str, Any]:
    """Verify every changed file matches at least one allowed writable glob pattern."""
    violations: List[str] = []
    for fpath in changed_files:
        norm = fpath.replace("\\", "/").lstrip("./")
        if not any(fnmatch.fnmatch(norm, pat.replace("\\", "/").lstrip("./")) for pat in writable_paths):
            violations.append(norm)
    return {
        "passed": len(violations) == 0,
        "violations": violations,
    }


def check_static_rules(repo_root: Path, gates: Sequence[VerifierGate]) -> List[Dict[str, Any]]:
    """Run static regex-forbid rules declared in VerifierGatePack (no shell execution)."""
    findings: List[Dict[str, Any]] = []
    for gate in gates:
        if gate.type != "static_rule" or not gate.target_glob or not gate.forbid_pattern:
            continue
        pattern = re.compile(gate.forbid_pattern)
        matched_files: List[str] = []
        for path in repo_root.rglob("*"):
            if not path.is_file():
                continue
            rel = path.relative_to(repo_root).as_posix()
            if not fnmatch.fnmatch(rel, gate.target_glob):
                continue
            try:
                content = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            if pattern.search(content):
                matched_files.append(rel)
        findings.append({
            "gate_id": gate.id,
            "passed": len(matched_files) == 0,
            "blocking": gate.blocking,
            "message": gate.message,
            "matched_files": sorted(matched_files),
        })
    return findings
