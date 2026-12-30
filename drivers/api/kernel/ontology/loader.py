"""kernel/ontology/loader.py — Fail-explicit YAML/JSON OntologyPack loader."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import yaml

from kernel.ontology.models import OntologyPack


def _read_mapping(path: Path) -> dict:
    raw = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        data = json.loads(raw)
    else:
        data = yaml.safe_load(raw)
    if not isinstance(data, dict):
        raise ValueError(f"Pack file '{path}' must decode to a mapping/object.")
    return data


def parse_ontology_file(path: Path) -> OntologyPack:
    data = _read_mapping(path)
    return OntologyPack.model_validate(data)


def validate_no_alias_conflicts(packs: Sequence[OntologyPack]) -> None:
    """Fail-explicit if two distinct canonical entities claim the same normalized alias/name."""
    seen: Dict[str, str] = {}
    for pack in packs:
        for ent in pack.entities:
            tokens = [ent.name, *ent.aliases]
            for tok in tokens:
                norm = tok.strip().lower()
                if not norm:
                    continue
                prev = seen.get(norm)
                if prev is not None and prev != ent.name:
                    raise ValueError(
                        f"Ontology alias conflict on '{tok}': claimed by both '{prev}' and '{ent.name}' "
                        f"(pack '{pack.metadata.name}')."
                    )
                seen[norm] = ent.name


def load_ontology_packs(
    search_dirs: Sequence[Path],
    project_code: Optional[str] = None,
) -> List[OntologyPack]:
    packs: List[OntologyPack] = []
    for base in search_dirs:
        if not base or not base.is_dir():
            continue
        for path in sorted(base.iterdir()):
            if not path.is_file() or path.suffix.lower() not in (".yaml", ".yml", ".json"):
                continue
            data = _read_mapping(path)
            if data.get("kind") != "OntologyPack":
                continue
            pack = OntologyPack.model_validate(data)
            if pack.metadata.project_code and project_code and pack.metadata.project_code != project_code:
                continue
            if pack.metadata.project_code and not project_code:
                continue
            packs.append(pack)
    validate_no_alias_conflicts(packs)
    return packs
