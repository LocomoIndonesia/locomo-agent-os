"""domains/skills/brain.py — Proactive Smart Brain for Skills, WikiSkills, LLM Skills & Ontology Packs.

Fuses 4 signals into a single deterministic, token-budgeted recommendation:
  1. Intent -> WikiSkills (`pgvector` HNSW `embedding_v2` 1024-dim + Bayesian reliability + project scope)
  2. Dependency expansion (`wiki_skill_dependencies`)
  3. Ontology & Declarative Packs (`OntologyPack` invariants/actions, `WorkflowPack`, `VerifierGatePack`)
  4. Salience gating + concise Tier 1/Tier 2 digest ready for LLM system prompts & Context Bundle
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional

from domains.skills.service import fetch_embedding_from_ollama

logger = logging.getLogger(__name__)


def _extract_iron_law_excerpt(content: Optional[str], max_chars: int = 750) -> str:
    """Extract the highest-signal section (Iron Law / Steps / When to Use) within token budget."""
    if not content:
        return ""
    text = content.strip()
    # Strip YAML frontmatter if present
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            text = parts[2].strip()
    for heading in ("## The Iron Law", "## Iron Law", "## Operational Workflow", "## Steps"):
        idx = text.find(heading)
        if idx != -1:
            snippet = text[idx : idx + max_chars].strip()
            return snippet + ("..." if len(text) - idx > max_chars else "")
    return text[:max_chars] + ("..." if len(text) > max_chars else "")


def _search_skills_pgvector(
    conn,
    project_code: str,
    embedding: List[float],
    limit: int = 3,
    threshold: float = 0.35,
) -> List[Dict[str, Any]]:
    vec_str = "[" + ",".join(f"{float(v):.8f}" for v in embedding) + "]"
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                ws.id,
                ws.slug,
                ws.title,
                ws.description,
                ws.category,
                ws.skill_type,
                ws.runtime,
                ws.success_count,
                ws.failure_count,
                ws.content,
                1.0 - (wse.embedding_v2 <=> %s::vector) AS similarity
            FROM wiki_skills ws
            JOIN wiki_skill_embeddings wse ON ws.id = wse.skill_id
            WHERE wse.embedding_v2 IS NOT NULL
              AND (ws.is_global = TRUE OR ws.project_code = %s)
            ORDER BY wse.embedding_v2 <=> %s::vector
            LIMIT %s;
            """,
            (vec_str, project_code, vec_str, max(limit * 2, 6)),
        )
        rows = cur.fetchall()

    results: List[Dict[str, Any]] = []
    for r in rows:
        sim = float(r[10] or 0.0)
        if sim < threshold:
            continue
        s_cnt = int(r[7] or 0)
        f_cnt = int(r[8] or 0)
        reliability = (s_cnt + 1.0) / (s_cnt + f_cnt + 2.0)
        rank_score = sim * 0.80 + reliability * 0.20
        results.append({
            "id": str(r[0]),
            "slug": r[1],
            "title": r[2],
            "description": r[3] or "",
            "category": r[4] or "general",
            "skill_type": r[5] or "instructional",
            "runtime": r[6] or "any",
            "similarity": round(sim, 4),
            "reliability": round(reliability, 4),
            "rank_score": round(rank_score, 4),
            "match_mode": "pgvector_v2",
            "_raw_content": r[9] or "",
        })

    results.sort(key=lambda item: item["rank_score"], reverse=True)
    return results[:limit]


def _search_skills_lexical_fallback(
    conn,
    project_code: str,
    intent_text: str,
    limit: int = 3,
) -> List[Dict[str, Any]]:
    """Fallback when Ollama embedding is unavailable: FTS + tag/slug overlap."""
    tokens = [t for t in re.findall(r"[A-Za-z0-9_]{2,}", (intent_text or "").lower()) if len(t) >= 2]
    if not tokens:
        return []
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                ws.id, ws.slug, ws.title, ws.description, ws.category,
                ws.skill_type, ws.runtime, ws.success_count, ws.failure_count, ws.content,
                ts_rank(
                    to_tsvector('simple', coalesce(ws.slug, '') || ' ' || coalesce(ws.title, '') || ' ' || coalesce(ws.description, '')),
                    plainto_tsquery('simple', %s)
                ) AS fts_rank
            FROM wiki_skills ws
            WHERE (ws.is_global = TRUE OR ws.project_code = %s)
            ORDER BY fts_rank DESC, ws.success_count DESC
            LIMIT %s;
            """,
            (intent_text, project_code, max(limit * 3, 10)),
        )
        rows = cur.fetchall()

    results: List[Dict[str, Any]] = []
    for r in rows:
        hay = f"{r[1]} {r[2]} {r[3] or ''}".lower()
        tok_hits = sum(1 for t in tokens if t in hay)
        fts = float(r[10] or 0.0)
        if tok_hits == 0 and fts <= 0.0:
            continue
        s_cnt = int(r[7] or 0)
        f_cnt = int(r[8] or 0)
        reliability = (s_cnt + 1.0) / (s_cnt + f_cnt + 2.0)
        score = min(1.0, (tok_hits / max(len(tokens), 1)) * 0.65 + min(fts, 1.0) * 0.2 + reliability * 0.15)
        results.append({
            "id": str(r[0]),
            "slug": r[1],
            "title": r[2],
            "description": r[3] or "",
            "category": r[4] or "general",
            "skill_type": r[5] or "instructional",
            "runtime": r[6] or "any",
            "similarity": round(score, 4),
            "reliability": round(reliability, 4),
            "rank_score": round(score, 4),
            "match_mode": "lexical_fallback",
            "_raw_content": r[9] or "",
        })

    results.sort(key=lambda item: item["rank_score"], reverse=True)
    return results[:limit]


def _expand_skill_dependencies(conn, skill_ids: List[str]) -> List[Dict[str, str]]:
    if not skill_ids or conn is None:
        return []
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT DISTINCT dep.slug, dep.title, dep.description
                FROM wiki_skill_dependencies wsd
                JOIN wiki_skills dep ON dep.id = wsd.depends_on_id
                WHERE wsd.skill_id::text = ANY(%s);
                """,
                (skill_ids,),
            )
            return [{"slug": r[0], "title": r[1], "description": r[2] or ""} for r in cur.fetchall()]
    except Exception as exc:
        logger.debug("skill dependency lookup skipped: %s", exc)
        try:
            conn.rollback()
        except Exception:
            pass
        return []


def recommend_proactive_context(
    conn,
    project_code: str,
    intent_text: str,
    locomo_home: str,
    *,
    embedding_vector: Optional[List[float]] = None,
    top_skills: int = 3,
    threshold: float = 0.35,
    include_ontology: bool = True,
    include_excerpt: bool = True,
    workspace_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Build a proactive recommendation fusing WikiSkills + Dependencies + Ontology Packs."""
    matched_skills: List[Dict[str, Any]] = []
    if conn is not None and (intent_text or "").strip():
        emb = embedding_vector
        if emb is None:
            try:
                emb = fetch_embedding_from_ollama(intent_text)
            except Exception:
                emb = None
        try:
            if emb:
                matched_skills = _search_skills_pgvector(
                    conn, project_code, emb, limit=top_skills, threshold=threshold
                )
            if not matched_skills:
                matched_skills = _search_skills_lexical_fallback(
                    conn, project_code, intent_text, limit=top_skills
                )
        except Exception as exc:
            logger.debug("proactive skill search skipped: %s", exc)
            try:
                conn.rollback()
            except Exception:
                pass

    skill_ids = [s["id"] for s in matched_skills]
    dependencies = _expand_skill_dependencies(conn, skill_ids)

    # Clean internal raw content & attach bounded Tier 2 excerpt
    for s in matched_skills:
        raw = s.pop("_raw_content", "")
        if include_excerpt:
            s["excerpt"] = _extract_iron_law_excerpt(raw, max_chars=750)

    ontology_entities: List[Dict[str, Any]] = []
    hard_invariants: List[Dict[str, str]] = []
    active_workflow: Optional[str] = None
    required_gates: List[str] = []

    if include_ontology:
        try:
            from kernel.ontology import resolve_entities_in_text
            from kernel.packs import load_all_packs

            packs = load_all_packs(
                project_code=project_code,
                locomo_home=locomo_home,
                workspace_path=workspace_path,
            )
            ontology_entities = resolve_entities_in_text(packs["ontology"], intent_text)
            matched_names = {e["name"] for e in ontology_entities}
            for pack in packs["ontology"]:
                for ent in pack.entities:
                    if ent.name in matched_names:
                        for inv in ent.invariants:
                            if inv.severity == "HARD":
                                hard_invariants.append({"entity": ent.name, "id": inv.id, "rule": inv.rule})
            if packs["workflows"]:
                active_workflow = packs["workflows"][0].metadata.name
            required_gates = [g.id for vp in packs["verifiers"] for g in vp.gates]
        except Exception as exc:
            logger.debug("proactive ontology resolution skipped: %s", exc)

    # Render concise prompt digest
    lines: List[str] = []
    if matched_skills:
        lines.append("PROACTIVE WIKISKILLS (AUTO-SELECTED BY INTENT & RELIABILITY):")
        for idx, s in enumerate(matched_skills, 1):
            lines.append(
                f"{idx}. [{s['slug']}] ({s['skill_type']}, score={s['rank_score']}, rel={s['reliability']}): {s['title']} — {s['description']}"
            )
            if include_excerpt and s.get("excerpt"):
                lines.append(s["excerpt"])
    if dependencies:
        dep_str = ", ".join(f"{d['slug']} ({d['title']})" for d in dependencies[:5])
        lines.append(f"PREREQUISITE SKILLS: {dep_str}")
    if ontology_entities:
        ent_str = ", ".join(f"{e['name']} -> SSoT:{e['source_of_truth']}" for e in ontology_entities)
        lines.append(f"ONTOLOGY ENTITIES: {ent_str}")
    if hard_invariants:
        lines.append("HARD INVARIANTS:")
        for inv in hard_invariants[:6]:
            lines.append(f"- [{inv['id']} / {inv['entity']}] {inv['rule']}")
    if active_workflow or required_gates:
        lines.append(f"WORKFLOW={active_workflow or 'default'} | VERIFIER_GATES={','.join(required_gates) or 'none'}")

    return {
        "status": "success",
        "project_code": project_code,
        "recommended_skills": matched_skills,
        "skill_dependencies": dependencies,
        "ontology_entities": ontology_entities,
        "hard_invariants": hard_invariants,
        "active_workflow": active_workflow,
        "required_gates": required_gates,
        "proactive_prompt_block": "\n".join(lines),
    }
