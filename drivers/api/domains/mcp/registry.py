from core.config import settings
from domains.mcp.manifest import MCP_MANIFEST
from domains.mcp.models import ToolRegisterPayload, ToolResolvePayload, ToolLogPayload
from domains.mcp.router import api_register_tool, api_resolve_tool, list_tools

from domains.cortex.models import (
    ProjectInit, ProjectEnsurePayload, CortexTransition, CortexTaskResolvePayload, LogPayload,
    ErrorResolvePayload, MemoryStore, MemoryQuery,
    MemoryBackfillStartPayload, MemoryResolvePayload,
    RepoMapPayload, SymbolLookupPayload, ContextBundlePayload
)
from domains.cortex.router import (
    ensure_project_context, get_cortex_state, update_cortex_state, resolve_cortex_task,
    append_changelog, append_error, resolve_error_traces,
    store_memory, query_memory,
    api_memory_status, api_memory_backfill_start, api_memory_resolve,
    api_get_repo_map, api_lookup_symbols
)

from domains.agents.models import (
    AgentRegisterPayload, AgentDelegatePayload, TaskCreatePayload,
    TaskClaimPayload, TaskHeartbeatPayload, TaskCompletePayload,
    TaskHandoffPayload, LockAcquirePayload, LockReleasePayload
)
from domains.agents.router import (
    api_list_worker_agents, api_delegate_task, api_create_task,
    api_claim_task, api_report_heartbeat, api_complete_task,
    api_list_tasks, api_list_projects, api_check_agents_health,
    AgentCapabilitiesSyncPayload, api_sync_agent_capabilities, api_get_agent_capabilities,
)

from domains.models_engine.models import SemanticAskPayload, SemanticSearchPayload
from domains.models_engine.router import api_semantic_ask, api_list_models, api_test_models, api_semantic_search

from domains.registry.models import ToolDiscoverPayload, ToolInvokePayload
from domains.registry.router import api_list_services, api_discover_tools, api_invoke_tool
from domains.registry.service import list_eager_mcp_tools
from domains.registry.federation import invoke_federated_tool, is_federated_tool_name
from domains.graph.models import GraphQueryPayload, GraphSyncPayload
from domains.graph.router import (
    api_graph_impact,
    api_graph_query,
    api_graph_status,
    api_graph_sync,
)
from domains.skills.models import (
    ProactiveRecommendPayload,
    SkillCreatePayload,
    SkillExecutePayload,
    SkillRatePayload,
    SkillUpdatePayload,
)
from domains.skills.router import (
    api_create_skill,
    api_delete_skill,
    api_execute_llm_skill,
    api_get_skill_details,
    api_rate_skill_execution,
    api_recommend_proactive_skills,
    api_search_skills,
    api_update_skill,
)

def build_mcp_api_registry():
    """
    Menyusun dictionary terpadu yang memetakan fungsi-fungsi domain
    untuk digunakan oleh MCP Host (Streamable HTTP / SSE Protocol).
    """
    return {
        "MCP_MANIFEST": MCP_MANIFEST,
        "LOCOMO_HOME": settings.LOCOMO_HOME,

        # Functions
        "ensure_project_context": ensure_project_context,
        "get_cortex_state": get_cortex_state,
        "update_cortex_state": update_cortex_state,
        "resolve_cortex_task": resolve_cortex_task,
        "append_changelog": append_changelog,
        "append_error": append_error,
        "resolve_error_traces": resolve_error_traces,
        "query_memory": query_memory,
        "store_memory": store_memory,
        "api_memory_status": api_memory_status,
        "api_memory_backfill_start": api_memory_backfill_start,
        "api_memory_resolve": api_memory_resolve,
        "api_get_repo_map": api_get_repo_map,
        "api_lookup_symbols": api_lookup_symbols,

        "api_resolve_tool": api_resolve_tool,
        "api_register_tool": api_register_tool,
        "list_tools": list_tools,

        "api_list_worker_agents": api_list_worker_agents,
        "api_check_agents_health": api_check_agents_health,
        "api_delegate_task": api_delegate_task,
        "api_create_task": api_create_task,
        "api_claim_task": api_claim_task,
        "api_report_heartbeat": api_report_heartbeat,
        "api_complete_task": api_complete_task,
        "api_list_tasks": api_list_tasks,
        "api_list_projects": api_list_projects,

        "api_semantic_ask": api_semantic_ask,
        "api_list_models": api_list_models,
        "api_test_models": api_test_models,
        "api_semantic_search": api_semantic_search,

        # Payloads / Models
        "ProjectEnsurePayload": ProjectEnsurePayload,
        "CortexTransition": CortexTransition,
        "CortexTaskResolvePayload": CortexTaskResolvePayload,
        "LogPayload": LogPayload,
        "ErrorResolvePayload": ErrorResolvePayload,
        "MemoryQuery": MemoryQuery,
        "MemoryStore": MemoryStore,
        "MemoryBackfillStartPayload": MemoryBackfillStartPayload,
        "MemoryResolvePayload": MemoryResolvePayload,
        "RepoMapPayload": RepoMapPayload,
        "SymbolLookupPayload": SymbolLookupPayload,

        "ToolResolvePayload": ToolResolvePayload,
        "ToolRegisterPayload": ToolRegisterPayload,
        "ToolLogPayload": ToolLogPayload,

        "AgentDelegatePayload": AgentDelegatePayload,
        "AgentCapabilitiesSyncPayload": AgentCapabilitiesSyncPayload,
        "api_sync_agent_capabilities": api_sync_agent_capabilities,
        "api_get_agent_capabilities": api_get_agent_capabilities,
        "TaskCreatePayload": TaskCreatePayload,
        "TaskClaimPayload": TaskClaimPayload,
        "TaskHeartbeatPayload": TaskHeartbeatPayload,
        "TaskCompletePayload": TaskCompletePayload,

        "SemanticAskPayload": SemanticAskPayload,
        "SemanticSearchPayload": SemanticSearchPayload,

        # OS Service & MCP Registry (v12.5.0 / AD-018)
        "api_list_services": api_list_services,
        "api_discover_tools": api_discover_tools,
        "api_invoke_tool": api_invoke_tool,
        "list_eager_mcp_tools": list_eager_mcp_tools,
        "invoke_federated_tool": invoke_federated_tool,
        "is_federated_tool_name": is_federated_tool_name,
        "ToolDiscoverPayload": ToolDiscoverPayload,
        "ToolInvokePayload": ToolInvokePayload,

        # Apache AGE Graph DB & Hybrid GraphRAG
        "api_graph_status": api_graph_status,
        "api_graph_sync": api_graph_sync,
        "api_graph_query": api_graph_query,
        "api_graph_impact": api_graph_impact,
        "GraphQueryPayload": GraphQueryPayload,
        "GraphSyncPayload": GraphSyncPayload,

        # WikiSkills CRUD & Proactive Smart Brain
        "api_search_skills": api_search_skills,
        "api_get_skill_details": api_get_skill_details,
        "api_create_skill": api_create_skill,
        "api_update_skill": api_update_skill,
        "api_delete_skill": api_delete_skill,
        "api_rate_skill_execution": api_rate_skill_execution,
        "api_recommend_proactive_skills": api_recommend_proactive_skills,
        "api_execute_llm_skill": api_execute_llm_skill,
        "ProactiveRecommendPayload": ProactiveRecommendPayload,
        "SkillCreatePayload": SkillCreatePayload,
        "SkillUpdatePayload": SkillUpdatePayload,
        "SkillRatePayload": SkillRatePayload,
        "SkillExecutePayload": SkillExecutePayload,
    }
