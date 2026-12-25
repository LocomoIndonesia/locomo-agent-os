from core.config import settings

MCP_MANIFEST = {
    "schema_version": "v1",
    "name": "locomo-cognitive-gateway",
    "description": "Locomo Agent OS Cognitive Kernel & Memory Server",
    "version": settings.GATEWAY_VERSION,
    "embedding_model": settings.EMBEDDING_MODEL,
    "embedding_dim": settings.EMBEDDING_DIM,
    "tools": [
        {
            "name": "semantic_ask",
            "description": "Memanggil model AI dengan grounding context memori pgvector dan status Cortex proyek",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project_code": {"type": "string"},
                    "prompt": {"type": "string"},
                    "model": {"type": "string", "description": f"Nama model LLM generatif, misal: google/gemini-3.7-flash, gemini-3.6-flash, {settings.DEFAULT_OLLAMA_LLM_MODEL}"},
                    "provider": {"type": "string", "description": "Provider: openrouter, gemini, nvidia, ollama"}
                },
                "required": ["project_code", "prompt"]
            }
        },
        {
            "name": "get_cortex_state",
            "description": "Membaca status kognitif (fase aktif, task) sebuah project",
            "inputSchema": {
                "type": "object",
                "properties": {"project_code": {"type": "string"}},
                "required": ["project_code"]
            }
        },
        {
            "name": "append_changelog",
            "description": "Mencatat jejak perubahan dan penyelesaian pekerjaan ke changelog project",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project_code": {"type": "string"},
                    "message": {"type": "string"}
                },
                "required": ["project_code", "message"]
            }
        },
        {
            "name": "append_error_trace",
            "description": "Merekam error dan kendala teknis ke error trace log project",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project_code": {"type": "string"},
                    "message": {"type": "string"}
                },
                "required": ["project_code", "message"]
            }
        },
        {
            "name": "query_memory",
            "description": "Melakukan pencarian semantik (vector search) terhadap memori masa lalu project",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project_code": {"type": "string"},
                    "query": {"type": "string"},
                    "top_k": {"type": "integer", "default": 3}
                },
                "required": ["project_code", "query"]
            }
        },
        {
            "name": "store_memory",
            "description": "Menyimpan pengetahuan / wiki baru ke dalam database vector project",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project_code": {"type": "string"},
                    "type": {"type": "string"},
                    "content": {"type": "string"},
                    "metadata": {"type": "object"}
                },
                "required": ["project_code", "type", "content"]
            }
        },
        {
            "name": "resolve_tool_command",
            "description": "Menyelesaikan sintaks pemanggilan kanonis suatu tool untuk runtime OS tertentu (Docker, WSL, Windows)",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "tool_name": {"type": "string"},
                    "args": {"type": "string", "default": ""},
                    "runtime_os": {"type": "string", "default": "wsl"},
                    "service_name": {"type": "string"}
                },
                "required": ["tool_name"]
            }
        },
        {
            "name": "register_tool",
            "description": "Mendaftarkan tool baru ke dalam Smart Tool Registry secara dinamis",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "tool_name": {"type": "string"},
                    "category": {"type": "string"},
                    "description": {"type": "string"},
                    "docker_cmd": {"type": "string"},
                    "wsl_cmd": {"type": "string"},
                    "windows_cmd": {"type": "string"}
                },
                "required": ["tool_name"]
            }
        },
        {
            "name": "delegate_to_worker_agent",
            "description": "Mendelegasikan tugas penalaran/strategi arsitektural kepada Worker Agent khusus (seperti codex-architect, opencode-reviewer) sesuai kapabilitasnya",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "agent_id": {"type": "string", "description": "ID Worker Agent (misal: codex-architect)"},
                    "prompt": {"type": "string", "description": "Instruksi/pertanyaan penalaran tingkat tinggi"},
                    "project_code": {"type": "string", "description": "Kode proyek terkait"}
                },
                "required": ["agent_id", "prompt"]
            }
        },
        {
            "name": "list_worker_agents",
            "description": "Melihat daftar Worker Agents terdaftar beserta kapabilitas (capabilities), deskripsi, dan status kesehatan terakhir",
            "inputSchema": {
                "type": "object",
                "properties": {}
            }
        },
        {
            "name": "check_worker_agents_health",
            "description": "Menjalankan diagnostik status kesehatan seluruh Worker Agent (atau agent tertentu) untuk memastikan agen siap dipanggil",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "agent_id": {"type": "string", "description": "Opsional: ID agent spesifik (misal: agy, opencode, codex)"}
                }
            }
        },
        {
            "name": "get_repo_map",
            "description": "Mendapatkan ringkasan arsitektur (Repo-Map Skeleton) yang hanya berisi class, method, interface signature tanpa body kode (hemat 85-90% token, bebas noise)",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project_code": {"type": "string"},
                    "force_refresh": {"type": "boolean", "default": False}
                },
                "required": ["project_code"]
            }
        },
        {
            "name": "lookup_symbol",
            "description": "Mencari lokasi eksak nama file dan nomor baris dari sebuah class, fungsi, interface, atau konstanta dalam proyek secara deterministik",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project_code": {"type": "string"},
                    "query": {"type": "string", "description": "Nama fungsi/class yang dicari"}
                },
                "required": ["project_code", "query"]
            }
        },
        {
            "name": "create_orchestration_task",
            "description": "Membuat tugas baru dalam Task Orchestration Scheduler dengan seleksi kapabilitas dan model tiering dinamis",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project_code": {"type": "string"},
                    "label": {"type": "string", "description": "Ringkasan instruksi task"},
                    "complexity_score": {"type": "integer", "description": "Tingkat kerumitan task (1-10)", "default": 1},
                    "required_capabilities": {"type": "array", "items": {"type": "string"}, "description": "Kapabilitas yang dibutuhkan (misal: code_generation, architecture_design)"},
                    "target_agent": {"type": "string", "description": "Opsional: ID Worker Agent tertentu (misal: agy, opencode, codex, openclaw)"},
                    "fallback_chain": {"type": "array", "items": {"type": "string"}, "description": "Daftar agent cadangan jika agent utama gagal"}
                },
                "required": ["project_code", "label"]
            }
        },
        {
            "name": "claim_task",
            "description": "Worker Agent mengklaim task yang berstatus PENDING atau STALE untuk mulai dikerjakan",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "string"},
                    "worker_id": {"type": "string"}
                },
                "required": ["task_id", "worker_id"]
            }
        },
        {
            "name": "report_task_heartbeat",
            "description": "Worker Agent mengirim heartbeat berkala saat mengeksekusi task agar tidak dianggap STALE oleh watchdog",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "string"}
                },
                "required": ["task_id"]
            }
        },
        {
            "name": "complete_task",
            "description": "Menyelesaikan status task (COMPLETED atau BLOCKED) dan mencatat ringkasan hasil ke changelog",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "string"},
                    "status": {"type": "string", "default": "COMPLETED"},
                    "result_summary": {"type": "string"}
                },
                "required": ["task_id"]
            }
        },
        {
            "name": "list_active_tasks",
            "description": "Melihat daftar task yang sedang aktif (PENDING, IN_PROGRESS, STALE) dalam task registry",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project_code": {"type": "string"},
                    "status": {"type": "string"}
                }
            }
        },
        {
            "name": "list_projects",
            "description": "Melihat seluruh proyek yang terdaftar di Locomo Central Brain beserta path WSL dan Windows-nya",
            "inputSchema": {
                "type": "object",
                "properties": {}
            }
        },
        {
            "name": "keylocker_list_refs",
            "description": "Melihat daftar handle simbolik rahasia (0 byte plaintext) yang diizinkan di locomo.keylocker",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project_code": {"type": "string"},
                    "keylocker_token": {"type": "string", "description": "Scoped Agent Capability Token (lkl_tok_...)"}
                }
            }
        },
        {
            "name": "keylocker_ssh_session",
            "description": "Meminta sesi kerja SSH berbatas waktu (Pola 1) ke cPanel/VPS melalui locomo.keylocker (memicu HITL jika prod)",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "target_handle": {"type": "string"},
                    "policy_profile": {"type": "string", "enum": ["readonly_diag", "guarded_prod", "free_dev"], "default": "guarded_prod"},
                    "ttl_minutes": {"type": "integer", "default": 60},
                    "reason": {"type": "string"},
                    "project_code": {"type": "string"},
                    "keylocker_token": {"type": "string"}
                },
                "required": ["target_handle"]
            }
        },
        {
            "name": "keylocker_ssh_exec",
            "description": "Menjalankan perintah SSH via sesi aktif locomo.keylocker (Zero-Exposure + Policy Guardrail + Output Scrubber)",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "session_id": {"type": "string"},
                    "command": {"type": "string"},
                    "timeout_seconds": {"type": "integer", "default": 30},
                    "project_code": {"type": "string"},
                    "keylocker_token": {"type": "string"}
                },
                "required": ["session_id", "command"]
            }
        },
        {
            "name": "keylocker_request_ssh_cert",
            "description": "Meminta sertifikat SSH Ed25519 sementara (OpenSSH CA Pola 2) khusus VPS Ubuntu",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "target_handle": {"type": "string"},
                    "principal": {"type": "string"},
                    "ca_name": {"type": "string", "default": "locomo-vps-ca"},
                    "ttl_seconds": {"type": "integer", "default": 3600},
                    "project_code": {"type": "string"},
                    "keylocker_token": {"type": "string"}
                },
                "required": ["target_handle", "principal"]
            }
        },
        {
            "name": "keylocker_deploy_artifact",
            "description": "Men-deploy Sealed Artifact (Zero-Mount) ke cPanel/VPS/FTP + injeksi .env prod RAM-only via locomo.keylocker",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "artifact_id": {"type": "string"},
                    "target_handle": {"type": "string"},
                    "remote_target_dir": {"type": "string"},
                    "strategy": {"type": "string", "enum": ["remote_ssh_extract", "atomic_ssh", "remote_panel_extract", "stream_direct_ftp"], "default": "remote_ssh_extract"},
                    "inject_secret_files": {"type": "array", "items": {"type": "object"}},
                    "post_deploy_commands": {"type": "array", "items": {"type": "string"}},
                    "dry_run": {"type": "boolean", "default": False},
                    "project_code": {"type": "string"},
                    "keylocker_token": {"type": "string"}
                },
                "required": ["artifact_id", "target_handle", "remote_target_dir"]
            }
        },
        {
            "name": "keylocker_http_proxy",
            "description": "Memanggil API HTTPS pihak ketiga dengan injeksi secret transport-layer anti-SSRF via locomo.keylocker",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "secret_handle": {"type": "string"},
                    "url": {"type": "string"},
                    "method": {"type": "string", "enum": ["GET", "POST", "PUT", "PATCH", "DELETE"], "default": "GET"},
                    "secret_field": {"type": "string", "default": "api_key"},
                    "auth_scheme": {"type": "string", "enum": ["bearer", "header", "basic"], "default": "bearer"},
                    "auth_header_name": {"type": "string", "default": "Authorization"},
                    "headers": {"type": "object"},
                    "json_body": {},
                    "project_code": {"type": "string"},
                    "keylocker_token": {"type": "string"}
                },
                "required": ["secret_handle", "url"]
            }
        },
        {
            "name": "keylocker_git_remote",
            "description": "Operasi Git remote privat (ls-remote) memakai PAT di Vault tanpa ghp_ di .git/config",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "secret_handle": {"type": "string"},
                    "repo_url": {"type": "string"},
                    "action": {"type": "string", "default": "ls-remote"},
                    "ref": {"type": "string"},
                    "project_code": {"type": "string"},
                    "keylocker_token": {"type": "string"}
                },
                "required": ["secret_handle", "repo_url"]
            }
        },
        {
            "name": "keylocker_manage_lease",
            "description": "Membuat atau mencabut ephemeral tmpfs file lease (RAM-only + auto-purge TTL Reaper)",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["create", "revoke"]},
                    "handle": {"type": "string"},
                    "filename": {"type": "string", "default": ".env"},
                    "ttl_seconds": {"type": "integer", "default": 120},
                    "lease_id": {"type": "string"},
                    "project_code": {"type": "string"},
                    "keylocker_token": {"type": "string"}
                },
                "required": ["action"]
            }
        }
    ],
    "resources": [
        {
            "uri": "locomo://projects/list",
            "name": "Registered Locomo Projects",
            "mimeType": "application/json"
        },
        {
            "uri": "locomo://docs/{project_code}/cortex",
            "name": "Project Cortex State",
            "mimeType": "application/json"
        },
        {
            "uri": "locomo://docs/{project_code}/changelog",
            "name": "Project Changelog",
            "mimeType": "text/markdown"
        },
        {
            "uri": "locomo://docs/{project_code}/error-traces",
            "name": "Project Error Traces",
            "mimeType": "text/plain"
        },
        {
            "uri": "locomo://skills/roms/tools-registry",
            "name": "Locomo Tools Registry",
            "mimeType": "application/json"
        },
        {
            "uri": "locomo://skills/roms/worker-agents",
            "name": "Locomo Worker Agents Registry",
            "mimeType": "application/json"
        }
    ]
}

