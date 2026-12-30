"""kernel/ontology — Thin Operational Ontology meta-model (5 primitives, Q9)."""
from kernel.ontology.models import (
    ActionSpec,
    EntityType,
    InvariantRule,
    OntologyPack,
    Relation,
)
from kernel.ontology.loader import load_ontology_packs, parse_ontology_file
from kernel.ontology.resolver import resolve_entities_in_text, resolve_entity

__all__ = [
    "ActionSpec",
    "EntityType",
    "InvariantRule",
    "OntologyPack",
    "Relation",
    "load_ontology_packs",
    "parse_ontology_file",
    "resolve_entity",
    "resolve_entities_in_text",
]
