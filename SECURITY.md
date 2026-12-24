# Security Policy — Locomo Agent OS

## Penanganan Kredensial & Rahasia

- **Dilarang keras** meng-commit file `.env`, API key, Personal Access Token (`ghp_`, `github_pat_`, `sk-`, `AIza`, `nvapi-`), private key, atau nomor/identitas pribadi ke dalam repositori.
- Semua konfigurasi lokal wajib menggunakan environment variable melalui `drivers/.env` (yang di-ignore oleh Git).
- Gunakan `drivers/.env.example` hanya untuk placeholder kosong/aman.

## Isolasi Keamanan (Zero-Bleed & DEV/LIVE)

- Pisahkan kredensial dan database antara lingkungan **DEV** (`locomo_memory_dev`) dan **LIVE** (`locomo_memory`).
- Endpoint sensitif seperti migrasi/bootstrap otomatis hanya boleh aktif ketika `LOCOMO_ENV != production` (eksklusif DEV).
- Operasi destruktif dan deployment ke LIVE memerlukan konfirmasi eksplisit developer (*Destructive Gate*).

## Pelaporan Kerentanan

Selama repositori berstatus **private**, laporkan temuan keamanan secara langsung kepada maintainer **LocomoIndonesia** melalui kanal internal atau GitHub Security Advisory / Issue private. Jangan mempublikasikan detail kredensial atau eksploitasi di tempat publik.
