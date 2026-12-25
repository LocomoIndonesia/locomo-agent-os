# Panduan Kontribusi — Locomo Agent OS

Terima kasih telah berkontribusi pada **Locomo Agent OS** (`LocomoIndonesia/locomo-agent-os`).

## Strategi Branch (Dev-First Pipeline)

```text
feat/*  ──►  dev (sandbox DEV :8100)  ──►  verifikasi  ──►  main (rilis stabil / LIVE :8000)
```

- **`main`**: Snapshot stabil yang siap di-deploy ke runtime LIVE (`~/.locomo.agent`, port `:8000`). Jangan push perubahan eksperimental langsung ke `main`.
- **`dev`**: Branch integrasi harian yang terhubung langsung ke sandbox DEV (`locomo-dev-gateway`, port `:8100`, DB `locomo_memory_dev`).
- **`feat/<nama>`** atau **`fix/<nama>`**: Branch kerja spesifik per fitur atau perbaikan bug (disarankan menggunakan `git worktree` untuk pekerjaan paralel antar agen).

## Guardrails Wajib

1. **Jangan mengubah spesifikasi vektor** (`AD-015`: `qwen3-embedding:0.6b`, `VECTOR(1024)`, HNSW `vector_cosine_ops`) tanpa persetujuan arsitek & bukti benchmark.
2. **Zero Pseudo-Hashing**: Jangan mengembalikan mock/hash jika Ollama atau provider lokal gagal — error wajib dilempar secara eksplisit.
3. **Safe SQL Migrations**: Gunakan hanya operasi aditif (`CREATE TABLE`, `ADD COLUMN`, `ADD INDEX`). Hindari `DROP`/`TRUNCATE` tanpa rencana migrasi & backup eksplisit.
4. **Zero-Bleed & Zero-Secrets**:
   - Jangan pernah commit file `.env`, API key, token, log runtime proyek, atau path/kredensial pribadi.
   - Akses lintas proyek wajib melalui Gateway API, bukan filesystem langsung.
5. **Verifikasi Sebelum Merge**:
   - Uji endpoint `/health` di DEV (`:8100`) dan regression check dasar sebelum merge ke `main` atau deploy ke LIVE.

## Konvensi Commit

Gunakan format ringkas [Conventional Commits](https://www.conventionalcommits.org/):
- `feat(agents): ...` — fitur baru
- `fix(mcp): ...` — perbaikan bug
- `docs(wiki): ...` — dokumentasi
- `chore(git): ...` — pemeliharaan repo / konfigurasi
