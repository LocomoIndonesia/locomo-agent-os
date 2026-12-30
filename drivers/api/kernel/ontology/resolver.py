"""kernel/ontology/resolver.py — Resolve aliases to canonical entities & source of truth."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence

from kernel.ontology.models import EntityType, OntologyPack


def _build_index(packs: Sequence[OntologyPack]) -> Dict[str, EntityType]:
    idx: Dict[str, EntityType] = {}
    for pack in packs:
        for ent in pack.entities:
            idx[ent.name.strip().lower()] = ent
            for alias in ent.aliases:
                norm = alias.strip().lower()
                if norm:
                    idx[norm] = ent
    return idx


def resolve_entity(packs: Sequence[OntologyPack], term: str) -> Optional[EntityType]:
    if not term or not term.strip():
        return None
    return _build_index(packs).get(term.strip().lower())


def _summarize_entity(ent: EntityType, matched_terms: List[str]) -> Dict[str, Any]:
    return {
        "name": ent.name,
        "matched_aliases": sorted(set(matched_terms)),
        "source_of_truth": ent.source_of_truth,
        "hard_invariants": [inv.id for inv in ent.invariants if inv.severity == "HARD"],
        "allowed_actions": [a.action for a in ent.allowed_actions],
    }


def resolve_entities_in_text(
    packs: Sequence[OntologyPack],
    text: Optional[str],
    limit: int = 8,
) -> List[Dict[str, Any]]:
    if not text or not text.strip():
        return []
    idx = _build_index(packs)
    text_lower = text.lower()
    matched: Dict[str, List[str]] = {}
    entities: Dict[str, EntityType] = {}

    for key, ent in idx.items():
        if re.search(rf"(?<![A-Za-z0-9_]){re.escape(key)}(?![A-Za-z0-9_])", text_lower):
            entities[ent.name] = ent
            matched.setdefault(ent.name, []).append(key)

    results = [_summarize_entity(ent, matched[name]) for name, ent in sorted(entities.items())]
    return results[: max(1, limit)]
