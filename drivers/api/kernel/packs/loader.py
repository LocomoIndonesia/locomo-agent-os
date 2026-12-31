"""kernel/packs/loader.py — Unified declarative pack loader (core -> host -> project)."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from kernel.ontology.loader import _read_mapping, validate_no_alias_conflicts
from kernel.ontology.models import OntologyPack
from kernel.packs.models import VerifierGatePack, WorkflowPack


def default_pack_dirs(
    locomo_home: Optional[str] = None,
    workspace_path: Optional[str] = None,
) -> List[Path]:
    core_dir = Path(__file__).resolve().parents[2] / "packs" / "core"
    dirs: List[Path] = [core_dir]
    if locomo_home:
        dirs.append(Path(locomo_home) / "packs")
    else:
        env_home = os.getenv("LOCOMO_HOME")
        if env_home:
            dirs.append(Path(env_home) / "packs")
    if workspace_path:
        dirs.append(Path(workspace_path) / ".agents" / "locomo" / "packs")
    return dirs


def load_all_packs(
    search_dirs: Optional[Sequence[Path]] = None,
    project_code: Optional[str] = None,
    locomo_home: Optional[str] = None,
    workspace_path: Optional[str] = None,
) -> Dict[str, List[Any]]:
    dirs = list(search_dirs) if search_dirs is not None else default_pack_dirs(locomo_home, workspace_path)
    ontology: List[OntologyPack] = []
    workflows: List[WorkflowPack] = []
    verifiers: List[VerifierGatePack] = []

    for base in dirs:
        if not base or not base.is_dir():
            continue
        for path in sorted(base.iterdir()):
            if not path.is_file() or path.suffix.lower() not in (".yaml", ".yml", ".json"):
                continue
            data = _read_mapping(path)
            kind = data.get("kind")
            if kind == "OntologyPack":
                pack = OntologyPack.model_validate(data)
                if pack.metadata.project_code and pack.metadata.project_code != project_code:
                    continue
                ontology.append(pack)
            elif kind == "WorkflowPack":
                wf = WorkflowPack.model_validate(data)
                if wf.metadata.project_code and wf.metadata.project_code != project_code:
                    continue
                workflows.append(wf)
            elif kind == "VerifierGatePack":
                vg = VerifierGatePack.model_validate(data)
                if vg.metadata.project_code and vg.metadata.project_code != project_code:
                    continue
                verifiers.append(vg)

    validate_no_alias_conflicts(ontology)
    return {
        "ontology": ontology,
        "workflows": workflows,
        "verifiers": verifiers,
    }
