from core.config import settings
from domains.mcp.manifest import MCP_MANIFEST
from domains.mcp.models import ToolRegisterPayload, ToolResolvePayload, ToolLogPayload
from domains.mcp.router import api_register_tool, api_resolve_tool, list_tools

from domains.cortex.models import (
    ProjectInit, CortexTransition, LogPayload, MemoryStore, MemoryQuery,
    RepoMapPayload, SymbolLookupPayload, ContextBundlePayload
)
from domains.cortex.router import (
    get_cortex_state, append_changelog, append_error, store_memory, query_memory,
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
    api_list_tasks, api_list_projects, api_check_agents_health
)

from domains.models_engine.models import SemanticAskPayload, SemanticSearchPayload
from domains.models_engine.router import api_semantic_ask, api_list_models, api_test_models, api_semantic_search

from domains.keylocker.models import (
    KeyLockerListRefsPayload, KeyLockerSSHSessionPayload, KeyLockerSSHExecPayload,
    KeyLockerSSHCertPayload, KeyLockerDeployPayload, KeyLockerHttpProxyPayload,
    KeyLockerGitRemotePayload, KeyLockerManageLeasePayload,
)
from domains.keylocker.router import (
    api_keylocker_list_refs, api_keylocker_ssh_session, api_keylocker_ssh_exec,
    api_keylocker_request_ssh_cert, api_keylocker_deploy_artifact, api_keylocker_http_proxy,
    api_keylocker_git_remote, api_keylocker_manage_lease,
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
        "get_cortex_state": get_cortex_state,
        "append_changelog": append_changelog,
        "append_error": append_error,
        "query_memory": query_memory,
        "store_memory": store_memory,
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

        "api_keylocker_list_refs": api_keylocker_list_refs,
        "api_keylocker_ssh_session": api_keylocker_ssh_session,
        "api_keylocker_ssh_exec": api_keylocker_ssh_exec,
        "api_keylocker_request_ssh_cert": api_keylocker_request_ssh_cert,
        "api_keylocker_deploy_artifact": api_keylocker_deploy_artifact,
        "api_keylocker_http_proxy": api_keylocker_http_proxy,
        "api_keylocker_git_remote": api_keylocker_git_remote,
        "api_keylocker_manage_lease": api_keylocker_manage_lease,

        # Payloads / Models
        "LogPayload": LogPayload,
        "MemoryQuery": MemoryQuery,
        "MemoryStore": MemoryStore,
        "RepoMapPayload": RepoMapPayload,
        "SymbolLookupPayload": SymbolLookupPayload,

        "ToolResolvePayload": ToolResolvePayload,
        "ToolRegisterPayload": ToolRegisterPayload,
        "ToolLogPayload": ToolLogPayload,

        "AgentDelegatePayload": AgentDelegatePayload,
        "TaskCreatePayload": TaskCreatePayload,
        "TaskClaimPayload": TaskClaimPayload,
        "TaskHeartbeatPayload": TaskHeartbeatPayload,
        "TaskCompletePayload": TaskCompletePayload,

        "SemanticAskPayload": SemanticAskPayload,
        "SemanticSearchPayload": SemanticSearchPayload,

        "KeyLockerListRefsPayload": KeyLockerListRefsPayload,
        "KeyLockerSSHSessionPayload": KeyLockerSSHSessionPayload,
        "KeyLockerSSHExecPayload": KeyLockerSSHExecPayload,
        "KeyLockerSSHCertPayload": KeyLockerSSHCertPayload,
        "KeyLockerDeployPayload": KeyLockerDeployPayload,
        "KeyLockerHttpProxyPayload": KeyLockerHttpProxyPayload,
        "KeyLockerGitRemotePayload": KeyLockerGitRemotePayload,
        "KeyLockerManageLeasePayload": KeyLockerManageLeasePayload,
    }
