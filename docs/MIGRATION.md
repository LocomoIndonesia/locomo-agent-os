# Panduan Migrasi Otomatis v10 ke v11 (Zero-Touch Migration)

Pada v11, manajemen workspace mengalami perubahan drastis untuk menjamin integritas folder proyek pengguna dan menghindari keruwetan metadata.

## 1. Indikasi Legacy v10
Sebuah proyek terdeteksi sebagai legacy v10 jika:
- Workspace tidak memiliki file `.locomo`.
- Terdapat folder `.antigravity/` atau `.agents/` di dalam direktori root proyek.
- File instruksi agen (`AGENTS.md`) masih menggunakan path relatif atau memerintahkan agen membaca Trinity lokal.

## 2. Proses Auto-Upgrade (locomo migrate)
Ketika agen, skrip instalasi, atau `locomo.py` mendeteksi v10, protokol migrasi otomatis (Zero-Touch) akan:
1. **Ekstraksi Memori**: Membaca file `id.json`, `cortex-core.json`, dan file memori lama.
2. **Sinkronisasi ke Central Brain**: Mengirimkan data via POST ke `http://localhost:8000/project/init` untuk menyalin Cortex State ke `~/.locomo.agent/docs/{project_code}/`.
3. **Penyuntikan Pointer**: Menulis file ringan `.locomo` ke root proyek.
4. **Pembaruan Instruksi**: Menulis ulang `AGENTS.md` agar mengarahkan agen ke Gateway HTTP.
5. **Pembersihan (Cleanup)**: Secara aman menghapus (atau merelokasi) folder `.antigravity/` dan `.agents/` dari root proyek pengguna.

## 3. Eksekusi Manual
Pengguna dapat memicu migrasi ini secara eksplisit dari Terminal:
```bash
# Di dalam folder proyek (WSL)
python3 $HOME/.locomo.agent/cli/locomo.py migrate

# Di Windows (menggunakan Mirror Bridge)
locomo migrate
```
