# Locomo Agent OS v11 — Central Cognitive Core (CCC) Architecture

Dokumen kanonis keputusan arsitektur untuk v11. Berlaku untuk seluruh instalasi dan *upgrade*.

## A1. Pemisahan Fundamental: Central Brain vs Target Project

Locomo Agent OS v11 tidak lagi menggunakan folder metadata besar (`.antigravity` atau `.agents`) di dalam setiap workspace.
- **Central Brain (`~/.locomo.agent/`)**: Pusat kognitif tunggal yang berjalan di host (biasanya WSL Ubuntu). Menyimpan database (pgvector), profil cortex semua proyek, Tool Registry, dan menjalankan **Gateway API (`http://localhost:8000`)**.
- **Target Project (Workspace)**: Folder tempat aplikasi pengguna berada. Hanya ditandai dengan file teks ringan `.locomo` yang berisi `project_code` dan `gateway_url`. Seluruh agen dilarang membuat folder metadata di luar workspace.

## A2. Dual-Host Mirroring Bridge (WSL + Windows)

Untuk mengakomodasi developer yang menggunakan Windows Host namun menempatkan Central Brain di WSL:
- **Windows Mirror**: Instalasi membuat `C:\Users\<user>\.locomo.agent\` berisi `mirror-bridge.json` dan wrapper CLI (`locomo.cmd`, `locomo.ps1`).
- **Routing Seamless**: Perintah yang dieksekusi di Windows (via Opencode/Cursor) akan diteruskan (di-forward) ke Central Brain di WSL menggunakan `wsl -d Ubuntu`.

## A3. Agnostic Cloud Embedding (768-Dim)

Skema database pgvector ditetapkan secara baku pada 768 dimensi untuk efisiensi dan komparabilitas vektor:
- **Primary**: Gemini Cloud (`gemini-embedding-001`, `outputDimensionality: 768`) via `GEMINI_API_KEY`. (Menghemat penyimpanan disk lokal).
- **Secondary**: Nomic / model lokal di Ollama yang memiliki output 768-dim.
- **Fallback**: Pseudo-embedding deterministik (algoritma *hash-based*) jika offline dan API gagal.

## A4. Tiered Execution & Tech-Stack Aware Delegation

Eksekusi perintah tidak lagi buta (selalu Docker atau Python). Alat dipilih berdasarkan Tier dan Tech Stack proyek:
1. **Tier 1**: Docker Container (untuk layanan terisolasi) ATAU Native OS/Host Executable jika ditandai oleh profil (misal: `sqlcmd` untuk SQL Server di `.NET`).
2. **Tier 2**: Runtime WSL (Node, Python, PHP asli).
3. **Tier 3**: Tools Host Windows (PowerShell, `dotnet.exe`).

Gateway API `tools/resolve` dan `project/metadata` menyimpan dan menginjeksi properti `tech_stack` agar agen mengetahui lingkungan optimal proyek.

## A5. Zero-Amnesia Protocol

Seluruh riwayat, fase, *changelog*, dan *error traces* dicatat ke dalam `/docs/{project_code}/` di Central Brain. Agen berinteraksi secara murni melalui MCP (Model Context Protocol) via Gateway API.
