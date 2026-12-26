from core.config import settings
from fastapi import APIRouter, HTTPException
from typing import Optional, Dict, Any
from datetime import datetime
import os

from core.config import settings
from core.database import get_db_connection
from domains.models_engine.service import execute_prompt, get_available_providers, get_api_keys
from domains.models_engine.models import SemanticAskPayload, SemanticSearchPayload
from context_engine import gather_project_context
from domains.cortex.router import generate_embedding, append_changelog
from domains.cortex.models import LogPayload

router = APIRouter(tags=["AI Model Engine & Semantic Hub"])

@router.get("/models")
def api_list_models():
    providers = get_available_providers()
    keys = get_api_keys()
    return {
        "status": "success",
        "providers": providers,
        "keys_detected": {
            "gemini": bool(keys.get("gemini_api_key")),
            "openrouter": bool(keys.get("openrouter_api_key")),
            "nvidia": bool(keys.get("nvidia_api_key")),
            "ollama": True
        }
    }


@router.post("/models/test")
def api_test_models():
    """Menguji eksekusi inferensi live ke seluruh model online & lokal."""
    results = {}
    test_prompt = "Halo dari Locomo Agent OS v11! Berikan salam 1 kalimat perkenalan."
    
    # 1. OpenRouter
    res_or = execute_prompt(prompt=test_prompt, provider="openrouter", model="google/gemini-3.7-flash", max_tokens=150)
    results["openrouter"] = res_or

    # 2. Gemini
    res_gem = execute_prompt(prompt=test_prompt, provider="gemini", model="gemini-3.6-flash", max_tokens=150)
    results["gemini"] = res_gem

    # 3. NVIDIA
    res_nv = execute_prompt(prompt=test_prompt, provider="nvidia", model="deepseek-ai/deepseek-v4-flash-0731", max_tokens=150)
    results["nvidia"] = res_nv

    # 4. Ollama
    res_ol = execute_prompt(prompt=test_prompt, provider="ollama", model=settings.DEFAULT_OLLAMA_LLM_MODEL)
    results["ollama"] = res_ol

    return {
        "status": "completed",
        "timestamp": datetime.now().isoformat(),
        "benchmark_results": results
    }


@router.post("/semantic/ask")
async def api_semantic_ask(data: SemanticAskPayload):
    """
    Eksekusi inferensi model AI dengan Grounding Context otomatis dari pgvector + Cortex State.
    """
    try:
        emb = generate_embedding(data.prompt)
    except Exception:
        emb = None

    conn = get_db_connection()
    context_info = gather_project_context(
        conn=conn,
        project_code=data.project_code,
        query_text=data.prompt,
        embedding_vector=emb,
        locomo_home=settings.LOCOMO_HOME,
        top_k=data.top_k or 5
    )
    conn.close()

    system_instruction = context_info["grounding_prompt"]
    if data.system_prompt:
        system_instruction = f"{data.system_prompt}\n\n{system_instruction}"

    result = execute_prompt(
        prompt=data.prompt,
        system_prompt=system_instruction,
        model=data.model,
        provider=data.provider,
        temperature=data.temperature or 0.7,
        max_tokens=data.max_tokens or 1500,
        project_code=data.project_code,
        agent_harness="semantic_ask",
    )

    if data.save_interaction and result.get("status") == "success":
        append_changelog(LogPayload(
            project_code=data.project_code,
            message=f"[AI Query: {result.get('provider')}/{result.get('model')}] Prompt: '{data.prompt[:60]}...' -> Sukses."
        ))

    return {
        "status": result.get("status"),
        "project_code": data.project_code,
        "provider": result.get("provider"),
        "model": result.get("model"),
        "response": result.get("response"),
        "latency_seconds": result.get("latency_seconds"),
        "grounding": {
            "retrieved_memories_count": len(context_info.get("retrieved_memories", [])),
            "retrieved_memories": context_info.get("retrieved_memories", []),
            "cortex_phase": context_info.get("cortex_state", {}).get("current_phase"),
            "tech_stack": context_info.get("tech_stack")
        },
        "error_detail": result.get("error_detail"),
        "fallback_from": result.get("fallback_from")
    }


@router.post("/semantic/search")
async def api_semantic_search(data: SemanticSearchPayload):
    """
    Melakukan riset dan memberikan ringkasan menggunakan LLM Gateway.
    """
    res = execute_prompt(
        prompt=f"Lakukan riset dan berikan ringkasan padat mengenai topik: '{data.query}'.",
        provider="openrouter",
        model="google/gemini-3.7-flash",
        max_tokens=1500
    )
    return {
        "status": res.get("status"),
        "query": data.query,
        "provider": "gateway-fallback",
        "engine": "openrouter-gemini",
        "summary": res.get("response")
    }
