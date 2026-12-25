# Getting Started — Locomo Agent OS

## 1. Prasyarat

- Docker & Docker Compose (untuk PostgreSQL `pgvector`, Ollama lokal, dan Gateway)
- Python 3.11+ (opsional untuk CLI/skrip lokal)
- Git & GitHub CLI (`gh`) untuk pengelolaan branch & PR
- .NET SDK / Visual Studio 2022 (khusus build client `clients/LocomoVoice/`)

## 2. Konfigurasi Lingkungan

1. Salin template `.env`:
   ```bash
   cp drivers/.env.example drivers/.env
   ```
2. Isi variabel wajib di `drivers/.env`:
   - `POSTGRES_PASSWORD=<password_lokal_anda>` (wajib — Compose menolak hardcoded password)
   - `EMBEDDING_MODEL=qwen3-embedding:0.6b`
   - `EMBEDDING_DIM=1024`
   - `EMBEDDING_COLUMN=embedding_v2`
   - `OLLAMA_URL=http://ollama-local:11434`
   - `GEMINI_API_KEY=` *(opsional — biarkan kosong untuk mode 100% lokal)*
   - **Jangan pernah meng-commit `drivers/.env`.**

## 3. Verifikasi Layanan

```bash
# Cek Gateway DEV (source mounted dari repo ini)
curl http://localhost:8100/health

# Cek Gateway LIVE (runtime stabil)
curl http://localhost:8000/health
```

## 4. Alur Kerja Harian (Dev-First)

1. Buat branch fitur dari `dev`:
   ```bash
   git checkout dev
   git checkout -b feat/nama-fitur
   ```
2. Kembangkan & uji perubahan di **DEV (`:8100`)**.
3. Merge ke `dev` setelah verifikasi lulus.
4. Setelah stabil & disetujui untuk produksi, merge `dev` → `main` dan deploy ke runtime LIVE (`~/.locomo.agent`, `:8000`).

---

Kembali ke [Wiki Home](Home.md).
