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


def _compute_stack_adjustment(
    runtime: str,
    tags: List[str],
    tech_stack: Optional[Dict[str, Any]],
) -> float:
    """Adjust rank score based on compatibility with project tech_stack."""
    if not tech_stack:
        return 0.0
    stack_tokens = {
        tok
        for val in list(tech_stack.keys()) + [str(v) for v in tech_stack.values()]
        for tok in re.findall(r"[a-z0-9_+-]{2,}", str(val).lower())
    }
    if not stack_tokens:
        return 0.0
    rt = (runtime or "any").lower()
    if rt == "windows" and ("linux" in stack_tokens or "docker" in stack_tokens) and "windows" not in stack_tokens:
        return -0.10
    if rt != "any" and rt in stack_tokens:
        return 0.04
    if any(str(t).lower() in stack_tokens for t in tags):
        return 0.04
    return 0.0


def _search_skills_pgvector(
    conn,
    project_code: str,
    embedding: List[float],
    limit: int = 3,
    threshold: float = 0.38,
    tech_stack: Optional[Dict[str, Any]] = None,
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
                1.0 - (wse.embedding_v2 <=> %s::vector) AS similarity,
                ws.is_global,
                ws.project_code,
                ws.tags
            FROM wiki_skills ws
            JOIN wiki_skill_embeddings wse ON ws.id = wse.skill_id
            WHERE wse.embedding_v2 IS NOT NULL
              AND COALESCE(ws.is_active, TRUE) = TRUE
              AND (ws.is_global = TRUE OR ws.project_code = %s)
            ORDER BY wse.embedding_v2 <=> %s::vector
            LIMIT %s;
            """,
            (vec_str, project_code, vec_str, max(limit * 3, 8)),
        )
        rows = cur.fetchall()

    results: List[Dict[str, Any]] = []
    for r in rows:
        sim = float(r[10] or 0.0)
        if sim < threshold:
            continue
        s_cnt = int(r[7] or 0)
        f_cnt = int(r[8] or 0)
        is_global = bool(r[11]) if len(r) > 11 else True
        owner_proj = r[12] if len(r) > 12 else None
        tags = list(r[13] or []) if len(r) > 13 else []

        reliability = (s_cnt + 1.0) / (s_cnt + f_cnt + 2.0)
        project_boost = 0.08 if (not is_global and owner_proj == project_code) else 0.0
        stack_adj = _compute_stack_adjustment(r[6] or "any", tags, tech_stack)
        rank_score = max(0.0, min(1.0, sim * 0.78 + reliability * 0.22 + project_boost + stack_adj))
        results.append({
            "id": str(r[0]),
            "slug": r[1],
            "title": r[2],
            "description": r[3] or "",
            "category": r[4] or "general",
            "skill_type": r[5] or "instructional",
            "runtime": r[6] or "any",
            "scope": "global" if is_global else "project",
            "project_code": owner_proj,
            "success_count": s_cnt,
            "failure_count": f_cnt,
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
    min_score: float = 0.35,
    tech_stack: Optional[Dict[str, Any]] = None,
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
                ) AS fts_rank,
                ws.is_global, ws.project_code, ws.tags
            FROM wiki_skills ws
            WHERE COALESCE(ws.is_active, TRUE) = TRUE
              AND (ws.is_global = TRUE OR ws.project_code = %s)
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
        is_global = bool(r[11]) if len(r) > 11 else True
        owner_proj = r[12] if len(r) > 12 else None
        tags = list(r[13] or []) if len(r) > 13 else []

        reliability = (s_cnt + 1.0) / (s_cnt + f_cnt + 2.0)
        project_boost = 0.08 if (not is_global and owner_proj == project_code) else 0.0
        stack_adj = _compute_stack_adjustment(r[6] or "any", tags, tech_stack)
        score = min(1.0, (tok_hits / max(len(tokens), 1)) * 0.65 + min(fts, 1.0) * 0.2 + reliability * 0.15)
        if score < min_score:
            continue
        rank_score = max(0.0, min(1.0, score + project_boost + stack_adj))
        results.append({
            "id": str(r[0]),
            "slug": r[1],
            "title": r[2],
            "description": r[3] or "",
            "category": r[4] or "general",
            "skill_type": r[5] or "instructional",
            "runtime": r[6] or "any",
            "scope": "global" if is_global else "project",
            "project_code": owner_proj,
            "success_count": s_cnt,
            "failure_count": f_cnt,
            "similarity": round(score, 4),
            "reliability": round(reliability, 4),
            "rank_score": round(rank_score, 4),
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


def _load_agent_native_capabilities(
    conn,
    agent_name: Optional[str],
    project_code: str,
) -> Dict[str, Any]:
    if not conn or not agent_name or agent_name == "unknown-agent":
        return {"agent_name": None, "skills": [], "plugins": [], "mcp_servers": []}
    norm = agent_name.strip().lower()[:64]
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT skills, plugins, mcp_servers
                FROM agent_native_capabilities
                WHERE agent_name = %s AND project_code IN (%s, '_global')
                ORDER BY CASE WHEN project_code = %s THEN 0 ELSE 1 END
                LIMIT 1;
                """,
                (norm, project_code, project_code),
            )
            row = cur.fetchone()
        if not row:
            return {"agent_name": norm, "skills": [], "plugins": [], "mcp_servers": []}
        return {
            "agent_name": norm,
            "skills": list(row[0] or []),
            "plugins": list(row[1] or []),
            "mcp_servers": list(row[2] or []),
        }
    except Exception as exc:
        logger.debug("agent native capabilities lookup skipped: %s", exc)
        try:
            conn.rollback()
        except Exception:
            pass
        return {"agent_name": norm, "skills": [], "plugins": [], "mcp_servers": []}


def _annotate_native_overlaps(
    matched_skills: List[Dict[str, Any]],
    native_caps: Dict[str, Any],
) -> Dict[str, Any]:
    native_skill_slugs = {
        str(s.get("slug") or s.get("name") or "").strip().lower(): str(s.get("name") or s.get("slug") or "")
        for s in native_caps.get("skills") or []
        if isinstance(s, dict)
    }
    native_plugins = {
        str(p.get("name") or "").strip().lower(): str(p.get("name") or "")
        for p in native_caps.get("plugins") or []
        if isinstance(p, dict) and p.get("enabled", True)
    }
    overlapping_slugs: List[str] = []
    for s in matched_skills:
        slug_low = str(s.get("slug") or "").lower()
        match_label = native_skill_slugs.get(slug_low)
        if not match_label:
            for p_low, p_orig in native_plugins.items():
                if slug_low and (slug_low in p_low or p_low in slug_low):
                    match_label = f"plugin:{p_orig}"
                    break
        s["native_overlap"] = bool(match_label)
        s["native_match"] = match_label
        if match_label:
            overlapping_slugs.append(s["slug"])
    return {
        "agent_name": native_caps.get("agent_name"),
        "skills_count": len(native_caps.get("skills") or []),
        "plugins_count": len(native_caps.get("plugins") or []),
        "mcp_count": len(native_caps.get("mcp_servers") or []),
        "overlapping_slugs": overlapping_slugs,
        "interception_mode": "augment_native" if overlapping_slugs else "direct_inject",
    }


def _derive_lifecycle_advice(matched_skills: List[Dict[str, Any]], threshold: float) -> Dict[str, Any]:
    if not matched_skills:
        return {
            "action": "create_candidate",
            "target_slug": None,
            "reason": f"No active WikiSkill met relevance threshold ({threshold}); capture a new reusable skill via upsert_wiki_skill if this workflow recurs.",
        }
    top = matched_skills[0]
    total_runs = int(top.get("success_count", 0)) + int(top.get("failure_count", 0))
    rel = float(top.get("reliability", 0.5))
    if total_runs >= 2 and (rel < 0.45 or int(top.get("failure_count", 0)) > int(top.get("success_count", 0))):
        return {
            "action": "update_needed",
            "target_slug": top["slug"],
            "reason": f"Skill '{top['slug']}' has degraded reliability ({rel}); inspect and update via upsert_wiki_skill.",
        }
    return {
        "action": "use",
        "target_slug": top["slug"],
        "reason": f"Skill '{top['slug']}' is relevant (score={top['rank_score']}, rel={rel}, scope={top.get('scope', 'global')}).",
    }


def recommend_proactive_context(
    conn,
    project_code: str,
    intent_text: str,
    locomo_home: str,
    *,
    embedding_vector: Optional[List[float]] = None,
    top_skills: int = 3,
    threshold: float = 0.38,
    include_ontology: bool = True,
    include_excerpt: bool = True,
    workspace_path: Optional[str] = None,
    tech_stack: Optional[Dict[str, Any]] = None,
    active_agent: Optional[str] = None,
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
                    conn, project_code, emb, limit=top_skills, threshold=threshold, tech_stack=tech_stack
                )
            if not matched_skills:
                matched_skills = _search_skills_lexical_fallback(
                    conn, project_code, intent_text, limit=top_skills,
                    min_score=max(threshold * 0.75, 0.35), tech_stack=tech_stack,
                )
        except Exception as exc:
            logger.debug("proactive skill search skipped: %s", exc)
            try:
                conn.rollback()
            except Exception:
                pass

    skill_ids = [s["id"] for s in matched_skills]
    dependencies = _expand_skill_dependencies(conn, skill_ids)
    native_caps = _load_agent_native_capabilities(conn, active_agent, project_code)
    native_summary = _annotate_native_overlaps(matched_skills, native_caps)
    lifecycle_advice = _derive_lifecycle_advice(matched_skills, threshold)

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
    if lifecycle_advice["action"] in ("update_needed", "create_candidate"):
        lines.append(f"SKILL_LIFECYCLE_ADVICE ({lifecycle_advice['action']}): {lifecycle_advice['reason']}")
    if native_summary.get("overlapping_slugs"):
        lines.append(
            f"NATIVE_AGENT_OVERLAP ({native_summary['agent_name']}): {', '.join(native_summary['overlapping_slugs'])} — augment with project invariants without overriding native skills."
        )

    return {
        "status": "success",
        "project_code": project_code,
        "recommended_skills": matched_skills,
        "skill_dependencies": dependencies,
        "skill_lifecycle_advice": lifecycle_advice,
        "native_capabilities_summary": native_summary,
        "ontology_entities": ontology_entities,
        "hard_invariants": hard_invariants,
        "active_workflow": active_workflow,
        "required_gates": required_gates,
        "proactive_prompt_block": "\n".join(lines),
    }
