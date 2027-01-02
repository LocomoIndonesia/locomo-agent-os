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
            "name": "ensure_project_context",
            "description": "Idempotent auto-init (jika project belum terdaftar) atau auto-bootcheck/resync (jika sudah ada), multi-workspace & subproject aware, sekaligus mendeteksi apakah pointer .locomo & AGENTS.md perlu update versi",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project_code": {"type": "string"},
                    "project_name": {"type": "string"},
                    "wsl_path": {"type": "string"},
                    "windows_path": {"type": "string"},
                    "client_version": {"type": "string", "description": "Versi os_version/bootstrap_version dari file .locomo saat ini"},
                    "agent_name": {"type": "string"},
                    "parent_project_code": {"type": "string", "description": "Opsional: kode workspace induk untuk project_role='subproject'"},
                    "workspace_root": {"type": "string", "description": "Opsional: path root workspace bersama"},
                    "project_role": {"type": "string", "enum": ["standalone", "workspace", "subproject"], "description": "Opsional: peran project dalam hierarki multi-workspace"},
                    "context_boundary": {"type": "object", "description": "Opsional: batas isolasi cross_project_read/write dan path allowlist"}
                },
                "required": ["project_code"]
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
            "name": "transition_cortex",
            "description": "Memperbarui fase, status, dan/atau active_tasks di cortex.json sekaligus menyinkronkan ke tabel PostgreSQL cortex_state secara atomic",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project_code": {"type": "string"},
                    "phase": {"type": "string", "description": "Salah satu dari: TRIAGE, THINK, SYNC, ACT, REFLECT"},
                    "status": {"type": "string", "default": "RUNNING"},
                    "active_tasks": {"type": "array", "items": {"type": "object"}}
                },
                "required": ["project_code", "phase"]
            }
        },
        {
            "name": "resolve_cortex_task",
            "description": "Menandai selesai atau menghapus satu task (berdasarkan task_id) dari active_tasks di cortex.json secara atomic dan menyinkronkan ke DB cortex_state",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project_code": {"type": "string"},
                    "task_id": {"type": "string"},
                    "action": {"type": "string", "default": "remove", "description": "'remove' (hapus dari active_tasks) atau 'complete' (ubah status menjadi COMPLETED)"},
                    "note": {"type": "string"}
                },
                "required": ["project_code", "task_id"]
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
            "name": "resolve_error_trace",
            "description": "Menutup error trace aktif (OPEN -> RESOLVED) di DB error_traces dan menambahkan marker RESOLVED di error-traces.log",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project_code": {"type": "string"},
                    "resolution_note": {"type": "string"},
                    "error_id": {"type": "string", "description": "Opsional: ID error spesifik; jika dikosongkan menutup seluruh error OPEN pada proyek"}
                },
                "required": ["project_code", "resolution_note"]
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
            "name": "get_memory_status",
            "description": "Memeriksa cakupan embedding_v2 (1024-dim) vs legacy (1536-dim), jumlah duplikat content_hash, status HNSW v2, jumlah arsip, dan progres backfill cognitive_memories",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project_code": {"type": "string"},
                    "top_projects": {"type": "integer", "default": 50}
                }
            }
        },
        {
            "name": "run_memory_backfill_batch",
            "description": "Memulai satu batch backfill resumable embedding_v2 (1024-dim) pada cognitive_memories dengan single-flight lock",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project_code": {"type": "string"},
                    "batch_size": {"type": "integer", "default": 16},
                    "max_rows": {"type": "integer", "default": 64},
                    "sleep_ms": {"type": "integer", "default": 50},
                    "run_async": {"type": "boolean", "default": True}
                }
            }
        },
        {
            "name": "resolve_memory_entries",
            "description": "Membersihkan duplikat/noise secara soft-delete ke cognitive_memories_archive (rollback-safe) atau re-embed ke embedding_v2",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "description": "'deduplicate', 'archive', atau 'reembed'"},
                    "project_code": {"type": "string"},
                    "ids": {"type": "array", "items": {"type": "string"}},
                    "reason": {"type": "string", "default": "MANUAL"},
                    "note": {"type": "string"},
                    "max_rows": {"type": "integer", "default": 200}
                },
                "required": ["action"]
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
            "name": "get_graph_status",
            "description": "Memeriksa status Apache AGE Graph DB (locomo_kg) dan ringkasan sinkronisasi graf proyek",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project_code": {"type": "string", "description": "Opsional: filter status untuk project_code tertentu"}
                }
            }
        },
        {
            "name": "query_code_graph",
            "description": "Hybrid GraphRAG: mencari simbol kode, relasi graf (IMPORTS/DEFINES/INHERITS di Apache AGE locomo_kg), dan memori pgvector proyek dengan isolasi zero-bleed",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project_code": {"type": "string"},
                    "query": {"type": "string"},
                    "top_k": {"type": "integer", "default": 5},
                    "max_hops": {"type": "integer", "default": 2},
                    "scope": {"type": "string", "enum": ["project", "workspace"], "default": "project"},
                    "include_memories": {"type": "boolean", "default": True}
                },
                "required": ["project_code", "query"]
            }
        },
        {
            "name": "get_symbol_impact",
            "description": "Analisis blast-radius deterministik untuk sebuah simbol (file dependen & subclass) sebelum melakukan refactor",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project_code": {"type": "string"},
                    "symbol_name": {"type": "string"},
                    "max_hops": {"type": "integer", "default": 2}
                },
                "required": ["project_code", "symbol_name"]
            }
        },
        {
            "name": "sync_code_graph",
            "description": "Menyinkronkan hierarchy workspace, symbols.json, ontology packs, dan memori proyek ke Apache AGE Graph DB (locomo_kg)",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project_code": {"type": "string"},
                    "include_hierarchy": {"type": "boolean", "default": True},
                    "include_ontology": {"type": "boolean", "default": True},
                    "include_memories": {"type": "boolean", "default": True},
                    "force": {"type": "boolean", "default": False}
                },
                "required": ["project_code"]
            }
        },
        {
            "name": "recommend_proactive_context",
            "description": "Proactive Smart Brain: merekomendasikan WikiSkills + dependensi + Ontology invariants + Workflow/Gates sesuai intent tugas",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project_code": {"type": "string"},
                    "intent": {"type": "string"},
                    "top_skills": {"type": "integer", "default": 3},
                    "include_ontology": {"type": "boolean", "default": True},
                    "include_excerpt": {"type": "boolean", "default": True}
                },
                "required": ["project_code", "intent"]
            }
        },
        {
            "name": "search_skills",
            "description": "Pencarian semantik WikiSkills (pgvector HNSW 1024-dim + Bayesian reliability)",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "q": {"type": "string"},
                    "project_code": {"type": "string"},
                    "category": {"type": "string"},
                    "skill_type": {"type": "string", "enum": ["script", "api_call", "prompt_template", "composite", "instructional"]},
                    "threshold": {"type": "number", "default": 0.45},
                    "limit": {"type": "integer", "default": 3}
                },
                "required": ["q"]
            }
        },
        {
            "name": "get_skill_details",
            "description": "Membaca isi lengkap WikiSkill (Tier 2 Markdown) beserta dependensinya berdasarkan slug",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "slug": {"type": "string"},
                    "project_code": {"type": "string"}
                },
                "required": ["slug"]
            }
        },
        {
            "name": "upsert_wiki_skill",
            "description": "Membuat atau memperbarui WikiSkill / LLM prompt_template skill (auto-embed 1024-dim & versioning)",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "slug": {"type": "string"},
                    "title": {"type": "string"},
                    "content": {"type": "string"},
                    "description": {"type": "string"},
                    "category": {"type": "string", "default": "general"},
                    "skill_type": {"type": "string", "enum": ["script", "api_call", "prompt_template", "composite", "instructional"], "default": "instructional"},
                    "tags": {"type": "array", "items": {"type": "string"}},
                    "project_code": {"type": "string"},
                    "is_global": {"type": "boolean"},
                    "is_active": {"type": "boolean"}
                },
                "required": ["slug", "title", "content"]
            }
        },
        {
            "name": "delete_wiki_skill",
            "description": "Menghapus WikiSkill dari PostgreSQL berdasarkan slug",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "slug": {"type": "string"},
                    "remove_disk_file": {"type": "boolean", "default": False}
                },
                "required": ["slug"]
            }
        },
        {
            "name": "rate_skill_execution",
            "description": "Mencatat hasil eksekusi skill (sukses/gagal) untuk Validation Gating & ranking reliabilitas",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "slug": {"type": "string"},
                    "success": {"type": "boolean"},
                    "project_code": {"type": "string"},
                    "output_summary": {"type": "string"},
                    "error_message": {"type": "string"}
                },
                "required": ["slug", "success"]
            }
        },
        {
            "name": "execute_llm_skill",
            "description": "Menjalankan LLM skill bertipe prompt_template/instructional dengan proactive grounding & auto-telemetri",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "slug": {"type": "string"},
                    "project_code": {"type": "string"},
                    "input_params": {"type": "object"},
                    "model": {"type": "string"},
                    "provider": {"type": "string"}
                },
                "required": ["slug", "project_code"]
            }
        },
        {
            "name": "get_agent_capabilities",
            "description": "Membaca snapshot skill, plugin & MCP bawaan milik satu agent aktif saat ini",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "agent_name": {"type": "string"},
                    "project_code": {"type": "string"}
                },
                "required": ["agent_name"]
            }
        },
        {
            "name": "sync_agent_capabilities",
            "description": "Menyimpan snapshot skill, plugin & MCP bawaan milik satu agent aktif",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "agent_name": {"type": "string"},
                    "project_code": {"type": "string"},
                    "detected_via": {"type": "string"},
                    "skills": {"type": "array", "items": {"type": "object"}},
                    "plugins": {"type": "array", "items": {"type": "object"}},
                    "mcp_servers": {"type": "array", "items": {"type": "object"}},
                    "snapshot_hash": {"type": "string"}
                },
                "required": ["agent_name"]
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
            "description": "Worker Agent mengklaim task yang berstatus PENDING atau STALE untuk mulai dikerjakan dan mengembalikan fencing_token aktif",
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
            "description": "Worker Agent mengirim heartbeat berkala saat mengeksekusi task agar tidak dianggap STALE oleh watchdog (wajib fencing_token aktif dari claim_task)",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "string"},
                    "fencing_token": {"type": "integer", "minimum": 1, "description": "Fencing token aktif yang dikembalikan saat claim_task (anti stale worker)"}
                },
                "required": ["task_id", "fencing_token"]
            }
        },
        {
            "name": "complete_task",
            "description": "Menyelesaikan status task IN_PROGRESS (COMPLETED atau BLOCKED) dengan fencing_token aktif dan bukti verifier opsional, serta mencatat ringkasan hasil ke changelog",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "string"},
                    "fencing_token": {"type": "integer", "minimum": 1, "description": "Fencing token aktif yang dikembalikan saat claim_task (anti split-brain)"},
                    "worker_id": {"type": "string", "description": "Opsional: ID worker untuk verifikasi kepemilikan task"},
                    "status": {"type": "string", "default": "COMPLETED"},
                    "result_summary": {"type": "string"},
                    "verifier_exit_code": {"type": "integer", "description": "Exit code perintah verifier (wajib 0 bila task memiliki verifier_cmd)"},
                    "verifier_output": {"type": "string", "description": "Ringkasan output verifier"}
                },
                "required": ["task_id", "fencing_token"]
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
            "name": "registry_list_services",
            "description": "Melihat daftar MCP server / API service / aplikasi yang terdaftar pada OS Service Registry",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "service_kind": {"type": "string", "description": "Filter opsional: mcp_server, http_api, app_ui, plugin_pack"},
                    "status": {"type": "string", "description": "Filter opsional: ACTIVE, PENDING_APPROVAL, QUARANTINED, DISABLED"}
                }
            }
        },
        {
            "name": "registry_discover_tools",
            "description": "Mencari tool terfederasi dari service terdaftar secara progresif (hemat context window, hybrid vector 1024-dim + lexical)",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Deskripsi kapabilitas atau kata kunci tool yang dibutuhkan"},
                    "project_code": {"type": "string"},
                    "service_slug": {"type": "string"},
                    "top_k": {"type": "integer", "default": 5}
                },
                "required": ["query"]
            }
        },
        {
            "name": "registry_invoke_tool",
            "description": "Memanggil tool terfederasi (<slug>__<tool>) melalui zero-trust policy, project binding, dan DLP gate kernel",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "qualified_tool": {"type": "string", "description": "Nama tool terfederasi, mis. keylocker__list_refs"},
                    "arguments": {"type": "object", "default": {}},
                    "project_code": {"type": "string"}
                },
                "required": ["qualified_tool"]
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
    ],
    "prompts": [
        {
            "name": "locomo_boot_and_sync",
            "description": "Auto-boot, resync cortex/changelog/error, dan cek versi pointer .locomo proyek",
            "arguments": [
                {"name": "project_code", "description": "Kode proyek aktif", "required": True}
            ],
            "template": "Panggil MCP tool ensure_project_context untuk project_code='{project_code}', lalu laporkan fase aktif, task terakhir, dan status versi .locomo secara ringkas."
        },
        {
            "name": "locomo_plan_task",
            "description": "Rancang rencana kerja berbatas scope sebelum mengedit kode",
            "arguments": [
                {"name": "project_code", "description": "Kode proyek aktif", "required": True},
                {"name": "goal", "description": "Tujuan task", "required": True}
            ],
            "template": "Untuk project '{project_code}', baca konteks via query_memory lalu susun rencana atomik untuk: {goal}. Sertakan file scope dan kriteria verifikasi."
        },
        {
            "name": "locomo_verify_and_complete",
            "description": "Verifikasi bukti objektif lalu selesaikan task dengan fencing_token",
            "arguments": [
                {"name": "task_id", "description": "ID task aktif", "required": True},
                {"name": "fencing_token", "description": "Fencing token aktif dari claim_task", "required": True}
            ],
            "template": "Jalankan verifikasi nyata untuk task '{task_id}', lalu panggil complete_task dengan fencing_token={fencing_token}, verifier_exit_code, dan ringkasan bukti."
        },
        {
            "name": "locomo_record_decision",
            "description": "Simpan keputusan arsitektur & changelog secara zero-amnesia",
            "arguments": [
                {"name": "project_code", "description": "Kode proyek aktif", "required": True},
                {"name": "decision", "description": "Ringkasan keputusan", "required": True}
            ],
            "template": "Catat keputusan berikut ke store_memory (tanpa rahasia plaintext) dan append_changelog untuk '{project_code}': {decision}"
        }
    ]
}

