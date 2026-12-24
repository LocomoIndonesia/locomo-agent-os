# Locomo Agent OS v12: riset dan penilaian arsitektur central brain

Tanggal riset: 30 September 2026. Fokus: penggunaan pribadi untuk pengembangan perangkat lunak dengan beberapa asisten coding.

## 1. Penilaian utama

Locomo memiliki arah yang layak diteruskan. Kekuatan terbesarnya adalah menggabungkan status pekerjaan, konteks proyek, batas akses, dan riwayat hasil lintas agent. Nilai praktisnya harus dibuktikan melalui berkurangnya penjelasan ulang, kesalahan konteks, pekerjaan ulang, waktu penyelesaian, atau biaya per hasil yang diterima.

Istilah Agent OS cocok sebagai nama produk. Secara teknis, rancangan ini adalah lapisan orkestrasi aplikasi di atas Windows/WSL/Docker: pusat kendali, memori, dan runtime koordinasi. Ia tidak menggantikan kernel sistem operasi. Central brain juga tidak harus berupa satu LLM yang menalar pada setiap peristiwa; banyak keputusan harus dijalankan kode deterministik.

Rekomendasi utama saya: pertahankan FastAPI, PostgreSQL, pemisahan DEV/LIVE, dan gagasan context bundle. Prioritaskan satu alur coding yang selesai dan terverifikasi, baru handoff lintas agent, kemudian paralelisme terkontrol dan pembelajaran skill. Jangan menjadikan banyaknya domain, endpoint, atau agent sebagai ukuran keberhasilan.

### Batas pemeriksaan

Dokumen yang dianalisis adalah `F0-00-agent-os-orchestration.md`, mencakup bagian 1–13. Source code, database, container, log mentah, hasil benchmark, dan dokumen referensi turunannya tidak dilampirkan. Karena itu:

- **Fakta dokumen:** sesuatu tertulis di lampiran, termasuk status yang oleh penulis diberi label “terverifikasi”.
- **Bukti eksternal:** temuan dari paper, spesifikasi, atau dokumentasi resmi yang dirujuk.
- **Analisis/usulan:** kesimpulan desain saya, belum diuji pada instalasi Locomo.

Laporan ini merupakan tinjauan terarah atas bidang yang relevan, bukan klaim telah mencakup seluruh publikasi orkestrasi AI. Paper benchmark memberi hipotesis yang berguna; hasilnya tidak otomatis berlaku pada proyek atau hardware pengguna. Tidak ada perubahan atau deployment terhadap Locomo yang dilakukan.

## 2. Apa yang telah dicapai menurut dokumen

| Area | Bukti di lampiran | Penilaian saya |
|---|---|---|
| DEV/LIVE | Bagian 3 dan 13: port dan DB terpisah, gateway healthy | Fondasi operasional yang tepat; isolasi izin dan resource belum terbukti |
| Context bundle | Bagian 5, 8, 13: endpoint fungsional, struktur kode dan event terkini | Jalur konteks sudah dirancang; relevansi dan penghematan token belum diukur |
| Bootstrap/migrasi | Bagian 9, 13: dry-run dan verifikasi DEV | Ada pekerjaan konkret; rollback lintas DB/filesystem belum dibuktikan |
| Event capture | Bagian 8, 13: 100+ event tercatat | Membuktikan pencatatan menurut dokumen, belum membuktikan pemulihan state atau penangkapan intent |
| Voice | Bagian 13: STT ready, Edge-TTS online di DEV | Kesiapan komponen backend, belum bukti pengalaman suara lengkap |
| WPF | Bagian 13: sprint selesai, menunggu build VS2022 | Belum dapat dinyatakan build/run/end-to-end tervalidasi |
| Task orchestration | Bagian 13: aktivasi worker loop untuk enam task PENDING masih next action | Titik kritis: proses orkestrasi eksekusi belum dibuktikan oleh lampiran |
| Skill evolution | Bagian 6: format, API, lifecycle | Belum ada hasil pembandingan kualitas sebelum/sesudah skill |
| Efisiensi | Klaim lookup <5 ms, interceptor <1 ms | Perlakukan sebagai target sampai tersedia metode ukur dan hasil |

Posisi paling jujur saat ini: **fondasi platform yang telah didokumentasikan dan sebagian dilaporkan beroperasi, dengan validasi loop orkestrasi coding sebagai milestone utama berikutnya.** Ini bukan penilaian negatif terhadap besarnya pekerjaan yang sudah dilakukan; justru memperjelas pekerjaan yang akan menghasilkan bukti manfaat.

## 3. Peta riset dan hubungannya dengan Locomo

| Bidang | Bukti primer | Implikasi untuk Locomo |
|---|---|---|
| Agent OS | AIOS memisahkan layanan scheduling, konteks, memori, penyimpanan, dan access control dari aplikasi agent [S01] | Posisi arsitektur Locomo masuk akal; istilah OS sendiri bukan kebaruan |
| Workflow dan agent | Anthropic membedakan alur terprogram dan keputusan dinamis agent [S02] | Gunakan kode untuk invariant; LLM untuk keputusan yang memerlukan penalaran |
| Skalabilitas multi-agent | Studi 180 konfigurasi menemukan manfaat bergantung pada sifat tugas dan overhead koordinasi [S03] | Satu worker menjadi baseline; tambah worker pada bagian independen |
| Context engineering | Konteks perlu dipilih dan dipadatkan sesuai tugas [S04] | Bundle harus relevan dan dibatasi token, bukan seluruh isi memori |
| Navigasi kode | Aider memilih bagian repository map dengan ranking graf dan token budget [S05] | Graphify relevan, tetapi skeleton seluruh repo tidak perlu selalu dikirim |
| Agent-computer interface | SWE-agent meneliti pengaruh desain antarmuka agent terhadap pekerjaan software [S06] | Kualitas tool dan feedback error dapat lebih penting daripada persona baru |
| Memori pengalaman | WikiSkill memisahkan raw experience, wiki, dan skills; update skill melalui validasi [S07] | Tambahkan lapisan pengetahuan dan promotion gate |
| Adaptasi konteks | ACE mengembangkan pembaruan playbook secara terstruktur dan inkremental [S08] | Hindari ringkasan berulang yang menghilangkan keputusan penting |
| Kelanjutan sesi | Harness jangka panjang menggunakan catatan progres dan bukti kerja yang dapat dilanjutkan [S09] | Handoff harus membawa artefak, constraint, dan langkah berikutnya |
| Persistence | LangGraph memisahkan checkpoint thread dan store lintas thread [S10] | Runtime state dan memori semantik memiliki peran berbeda |
| Interoperabilitas | MCP menyediakan pertukaran konteks/tool; A2A menyediakan kontrak interaksi antar-agent [S11–S12] | Protokol bukan scheduler dan bukan bukti kontrol penuh atas IDE |
| Evaluasi | Evals agent memeriksa hasil di lingkungan, bukan hanya klaim transcript [S13] | Status completed harus disokong diff, tes, dan acceptance criteria |

Tidak ada dasar untuk menganggap semua task akan lebih baik jika dikerjakan beberapa agent. Studi scaling [S03] bukan benchmark khusus seluruh alur coding Locomo, sehingga angka kenaikannya tidak layak dijadikan proyeksi penghematan proyek ini. Yang dapat diadopsi adalah cara menguji kapan koordinasi menguntungkan.

## 4. Bagian arsitektur yang kuat

### 4.1 Agent sebagai klien platform

Pemisahan Locomo dari Antigravity/Codex/OpenCode/OpenClaw membantu mengurangi ketergantungan pada satu UI atau provider. Namun pisahkan tiga identitas: **harness** atau aplikasi agent, **model** yang dipakai harness, dan **role** saat suatu task. Codex tidak selalu harus executor dan Antigravity tidak selalu architect. Kemampuan berubah menurut model, konfigurasi, versi tool, dan jenis tugas.

### 4.2 Pemisahan lingkungan

DB DEV/LIVE terpisah, gate deployment, backup, dan larangan pseudo-embedding merupakan keputusan baik. Kegagalan harus terlihat; data palsu akan merusak debugging dan memori. Berbagi container PostgreSQL/Ollama dapat diterima untuk pribadi, asalkan jelas bahwa ini isolasi logis dengan resource komputasi bersama.

### 4.3 Context bundle dan tool manifest

Mengurangi panggilan awal dan menyaring tool sesuai proyek dapat mengurangi biaya orientasi. Pertahankan endpoint bundle, tetapi ubah kontraknya menjadi paket untuk task dan snapshot tertentu. Tool manifest juga harus tetap menyediakan jalan eksplisit untuk kebutuhan di luar fingerprint awal; proyek Laravel dapat memerlukan browser, SQL, Docker, dan JavaScript sekaligus.

### 4.4 Event capture tanpa LLM pada setiap perubahan file

Keputusan mencatat peristiwa murah lalu memproses ringkasan di background sangat masuk akal. Namun event hanya mencatat hal yang benar-benar diobservasi. Rename file tidak membuktikan alasan rename; tool sukses tidak membuktikan kebutuhan pengguna terpenuhi.

## 5. Temuan kritis dan perbaikan yang diprioritaskan

### P0 — 5.1 Worker yang bekerja sampai hasil diterima

Bagian 13.2 secara eksplisit menempatkan aktivasi worker loop sebagai pekerjaan berikutnya. Karena itu, prioritas pertama adalah satu vertical slice:

1. Task memiliki tujuan, snapshot repo, batas perubahan, dan acceptance criteria.
2. Scheduler memilih satu worker yang memang bisa dijalankan melalui adapter.
3. Claim dilakukan atomik; worker memperoleh attempt dan lease yang jelas.
4. Worker menerima konteks, mengubah worktree, dan menghasilkan artefak.
5. Verifier menjalankan pemeriksaan relevan pada artefak persis tersebut.
6. Status hanya menjadi SUCCEEDED jika kriteria terpenuhi; integrasi dan deployment tetap tahap terpisah.
7. Setelah restart, Locomo dapat menentukan apa yang selesai, tertunda, atau perlu rekonsiliasi.

API `complete` saja belum merupakan kontrak keberhasilan. Pisahkan task pengguna, job orkestrasi, attempt worker, verification result, dan deployment record dengan relasi ID. Satu task pengguna dapat memiliki beberapa job; satu job dapat memiliki beberapa attempt.

### P0 — 5.2 Lease 300 detik tidak menjamin zero race condition

Skenario yang belum dijawab lampiran: worker A berhenti heartbeat karena terputus tetapi masih menulis; lease habis; worker B mengambil task; A kembali mengirim hasil. Auto-release lock dapat menciptakan dua pelaksana yang sama-sama merasa sah.

Usulan:

- Atomic claim menggunakan transaksi/conditional update; queue consumer PostgreSQL dapat memakai `FOR UPDATE SKIP LOCKED` [S14].
- Simpan `attempt_id`, `lease_owner`, `lease_expires_at`, dan nomor generasi/fencing yang meningkat.
- Semua perubahan state dan penerimaan artefak memeriksa generasi aktif; hasil attempt lama ditolak.
- Fencing hanya bekerja di resource yang benar-benar memeriksanya. Agent dengan akses tulis filesystem langsung tidak otomatis terhalang oleh nomor di database.
- Satu worktree per attempt membatasi dampak penulis lama; hanya integrator yang menerima commit/patch ke branch bersama. Worktree mengisolasi working tree, bukan izin OS [S15].
- Lock tetap digunakan untuk resource bersama: deployment, migrasi, environment tes, dan integrasi. Lock file saja tidak mendeteksi konflik makna antar-file.
- Heartbeat berasal dari supervisor runtime, bukan bergantung pada LLM mengingat untuk memanggil tool. Bedakan heartbeat proses dan bukti kemajuan task.

Mulai dari satu writer aktif per proyek. Paralel read-only review lebih mudah diadopsi, tetapi tetap harus memperhitungkan resource tes dan snapshot yang dibaca.

### P0 — 5.3 Zero-Bleed perlu enforcement di luar prompt

Boundary `.locomo` merupakan deklarasi kebijakan. Middleware hanya melindungi akses yang melewatinya. Shell native, tool bawaan IDE, symlink, mount, credential DB, atau akses Docker dapat berada di luar jangkauan middleware.

Usulan minimum: principal terautentikasi yang dipetakan ke proyek; kredensial DEV tidak dapat menulis LIVE; scope per job; mount terbatas; resolusi path kanonis; validasi symlink/traversal; dan pemeriksaan konteks proyek pada query DB, cache, event, serta vector search. Cache key wajib membawa identitas proyek/environment/revisi yang sesuai.

`User-Agent` boleh membantu observability, tetapi bukan bukti identitas tepercaya. Trust L3 tidak boleh menghapus batas proyek atau memberi semua tool pada semua pekerjaan. Terapkan eligibility keamanan sebagai filter wajib sebelum ranking kemampuan.

Jika keterbatasan adapter membuat enforcement menyeluruh belum mungkin, tampilkan statusnya sebagai **cooperative integration**, bukan mengklaim semua aksi sudah dikontrol Locomo.

### P0 — 5.4 Dua penyimpanan event membutuhkan satu sumber kebenaran

JSONL append-only dan PostgreSQL tidak bertransaksi bersama. Proses dapat crash setelah menulis salah satunya. Selain itu, apabila `task_registry` disebut single source of truth tetapi event sourcing juga disebut otoritatif, siapa yang menang ketika keduanya berbeda?

Untuk kebutuhan sekarang saya merekomendasikan:

- State operasional PostgreSQL menjadi otoritatif.
- Update task dan event/outbox disimpan dalam satu transaksi.
- Worker mengirim event ke JSONL/UI secara asynchronous; JSONL menjadi proyeksi yang dapat dibuat ulang.
- Beri setiap event ID unik, versi skema, job/attempt ID, urutan per entitas, dan waktu kejadian/penerimaan.
- Consumer harus tahan duplikasi dan melanjutkan dari cursor; jangan mengasumsikan pengiriman exactly-once.

Pola transactional outbox menangani kegagalan antara perubahan state dan publikasi event [S16]. Jika ingin full event sourcing, state harus bisa direkonstruksi dari event yang lengkap dan terversi [S17]. Sampai ada bukti replay, istilah yang lebih presisi ialah durable state dengan append-only audit log.

### P0 — 5.5 Verifikasi hasil harus memiliki otoritas sendiri

Worker jangan menjadi satu-satunya pihak yang menetapkan dirinya berhasil. Untuk coding, bukti minimum adalah base commit, diff/commit hasil, file yang berubah, perintah tes, exit status, hasil pemeriksaan, dan batasan yang tersisa. Verifier terpisah dapat berupa kode deterministik; tidak harus agent LLM kedua.

Ikatan hasil ke commit/hash penting: tes pada patch A tidak membuktikan patch B yang berubah kemudian. Jalankan pemeriksaan integrasi lagi bila merge mengubah hasil. Acceptance criteria tetap berasal dari tujuan pengguna; tes hijau yang tidak relevan tidak cukup.

### P1 — 5.6 Telemetry bukan intent dan tidak mencakup semua aksi secara otomatis

Intersepsi MCP hanya melihat MCP yang melewati Locomo. Tool bawaan harness, edit manual, atau proses subprocess mungkin tidak tercakup. Tambahkan adapter event native jika tersedia; tandai cakupan sebagai full/partial/unknown. Jangan mengganti data yang hilang dengan asumsi.

Bedakan:

- permintaan dan constraint pengguna;
- tindakan yang diobservasi;
- hasil yang diverifikasi;
- hipotesis agent;
- alasan keputusan yang secara eksplisit dicatat.

Simpan alasan singkat dan evidence pointers, bukan mengasumsikan akses ke pikiran internal agent. Log parameter tool juga perlu redaksi secret sebelum disimpan atau diringkas; memori proyek tidak boleh menjadi tempat menyalin token akses.

### P1 — 5.7 Zero-Amnesia perlu diganti dengan continuity yang bisa diuji

Sepuluh sampai dua puluh event terbaru tidak menjamin constraint lama masih terbawa. Event berulang dapat menyingkirkan keputusan penting. Ringkasan juga dapat salah atau kedaluwarsa.

Pisahkan jenis state:

| Jenis | Contoh | Perlakuan |
|---|---|---|
| Kebijakan | dilarang deploy otomatis | Terversi, tidak dibuang oleh compaction |
| Keputusan | alasan memilih format data | Status accepted/superseded dan bukti sumber |
| Runtime | siapa pemilik job saat ini | Transaksional, query exact |
| Episode | percobaan sebelumnya gagal karena fixture | Scope proyek/commit dan evidence pointers |
| Skill | prosedur tervalidasi yang dapat dipakai ulang | Versioning, prasyarat, validasi, rollback |
| Indeks kode | simbol dan dependency | Turunan dari snapshot kode, dapat diregenerasi |

Tetapkan namespace memori minimal: pribadi/global yang disetujui, proyek, branch/worktree, task, dan attempt. Pemakaian lintas proyek hanya untuk skill yang secara eksplisit digeneralisasi dan dibersihkan dari data proyek. Ringkasan baru tidak boleh menghapus sumber mentah atau diam-diam menimpa fakta terverifikasi.

### P1 — 5.8 Context bundle harus terikat task dan freshness

Usulan parameter: `project_id`, `task_id`, `worktree_id`, `repo_commit`, `working_tree_revision`, `token_budget`, `agent_capabilities`. Usulan metadata hasil: `bundle_id`, `generated_at`, `index_revision`, `memory_revision`, `sources`, `stale_components`, dan batas cakupan observasi.

Urutan isi: tujuan/constraint aktif, state job, keputusan yang relevan, cuplikan kode/tes terpilih, bukti error, skill yang cocok, lalu ringkasan progres. Gunakan hard token cap dan ambil rincian saat diperlukan. Bangun bagian statis dan dinamis secara terpisah agar cache tidak selalu invalid hanya karena satu event baru.

Retrieval sebaiknya menggabungkan exact path/symbol, pencarian teks, dependency, dan semantic search sesuai jenis pertanyaan. Teks literal seperti nama error sering lebih tepat dicari secara exact daripada embedding. Jangan menghapus `rg`; gunakan sebagai fallback, untuk konfigurasi, SQL/string, grammar yang belum didukung, dan verifikasi indeks.

Untuk contoh awal, uji bundle 4k dan 8k token pada task yang sama. Angka ini usulan eksperimen, bukan ukuran ideal universal. Jangan mengorbankan constraint penting untuk memenuhi target kecil.

### P1 — 5.9 Graphify perlu correctness sebelum klaim latensi

AST membantu mengenali struktur, tetapi tree-sitter saja tidak menjamin resolusi semantik lengkap untuk dynamic dispatch, dependency injection, macro, atau relasi framework. Indeks harus memuat identitas simbol yang tidak ambigu, path, bahasa, rentang lokasi, hash file, dan revisi.

Key hanya berdasarkan `{name}` berisiko tabrakan antar-class/module. Hasil lookup perlu freshness check terhadap file aktual. Saat file baru saja diedit, lakukan on-demand refresh atau kembalikan tanda stale dan baca file langsung.

Bagian 5 menyebut throttle 30 detik, sedangkan bagian 2, 8, 10 menyebut daemon 15 detik. Keduanya mungkin polling dan debounce yang berbeda, tetapi dokumen belum menjelaskannya. Ukur interval observasi, lag indeks, dan latency API secara terpisah.

### P1 — 5.10 Embedding 1536: kompatibilitas tidak membuktikan kualitas retrieval

Konfigurasi resmi Qwen2.5-1.5B-Instruct memiliki `hidden_size: 1536` dan arsitektur causal language model [S18]. Jadi tidak tepat menyimpulkan angka 1536 pasti salah. Namun dimensi hidden state tidak membuktikan kualitas sentence embedding maupun bahwa endpoint pada versi Ollama pengguna menghasilkan vektor yang sesuai.

Dokumentasi Ollama memisahkan penggunaan model embedding dan menganjurkan model yang sama untuk indexing/query [S19]. Model khusus embedding layak menjadi pembanding, tetapi laporan ini tidak mengusulkan perubahan langsung pada AD-001/002 tanpa pengujian dan persetujuan.

Audit yang diperlukan:

1. Catat versi Ollama, digest model, endpoint, pooling/prompt/preprocessing, panjang vektor aktual, normalisasi, dan finite values.
2. Buat sekitar 30 pasangan query–bukti relevan dari kebutuhan Locomo: kode, keputusan arsitektur, error, Bahasa Indonesia dan istilah Inggris.
3. Ukur Recall@5, MRR, waktu cold/warm, dan penggunaan RAM terhadap lexical baseline.
4. Bila perlu, uji model embedding pembanding pada indeks terpisah; jangan campurkan ruang vektor walaupun dimensinya sama.
5. Jika penggantian disepakati, rencanakan re-embedding dan cutover eksplisit. Dilarang padding, random vector, atau pseudo-hash untuk menyamarkan ketidakcocokan.

Ketika embedding gagal, simpan event/checkpoint nyata dan status `embedding_pending`. Query semantik boleh gagal eksplisit atau menyediakan fallback lexical yang diberi label. Kegagalan pencarian vektor sebaiknya tidak menghancurkan task state yang sudah valid.

### P1 — 5.11 WikiSkill masih membutuhkan wiki dan validasi promosi

Paper WikiSkill memisahkan raw traces, wiki pengetahuan, dan skill; update skill diterima berdasarkan validation set, sedangkan wiki mempertahankan pengalaman termasuk ketika skill ditolak. Paper juga menguji domain yang tidak identik dengan coding Locomo [S07]. Karena itu, tabel berisi kode, embedding, dan rating belum cukup untuk menyatakan implementasi metode yang sama.

Usulan Locomo: pengalaman sukses/gagal → kandidat pelajaran → wiki dengan bukti/prasyarat → kandidat skill → tes pada tugas lain → review/promotion → active skill. Skill yang gagal harus bisa ditarik tanpa menghapus riwayat alasan kegagalannya. Simpan negative cases dan versi dependency.

Tidak setiap task sukses perlu menjadi skill. Pilih pola berulang dengan manfaat jelas. Jalankan evolusi secara batch/idle dengan budget, karena biaya pembelajaran dapat melebihi manfaat skill yang jarang dipakai. Ini adaptasi pengetahuan melalui artefak, bukan otomatis melatih ulang bobot model.

### P1 — 5.12 Routing perlu hard constraints, hasil nyata, dan budget

Rumus `CM×100 + CA + HB + TL×50 + SB − RP` belum memiliki skala, normalisasi, atau kalibrasi di lampiran. Risiko: bobot trust mendominasi kemampuan, recency penalty memindahkan pekerjaan tanpa alasan, atau health dianggap sama dengan kapasitas.

Lakukan dua tahap. Pertama, filter izin, ketersediaan adapter, resource, dependency, dan budget. Kedua, pilih dari kandidat berdasarkan hasil terverifikasi pada kategori task, estimasi latensi/biaya, antrean, dan biaya handoff. Untuk pribadi, aturan sederhana yang dapat diaudit lebih mudah dipelihara daripada scoring kompleks yang belum memiliki data.

Tambahkan global concurrency budget agar coordinator tidak menyalakan tiga worker yang masing-masing menyalakan subagent tanpa perhitungan. Track token, durasi, tool call, retry, dan local compute. Usage yang tidak diekspos provider ditandai unknown; jangan dianggap nol.

### P1 — 5.13 Retry harus berdasarkan jenis kegagalan

Retry tiga kali adalah batas awal, bukan strategi pemulihan. Bedakan gangguan sementara, quota/rate limit, error test deterministik, izin kurang, kebutuhan informasi pengguna, dan outcome side effect yang tidak diketahui. Kasus terakhir perlu rekonsiliasi sebelum menjalankan ulang. Tambahkan backoff/jitter hanya untuk kategori yang tepat, serta batas waktu dan total biaya, bukan jumlah retry saja.

Approval menunggu pengguna memerlukan state `WAITING_APPROVAL`, deadline, dan aturan reservation tersendiri. Jangan salah menandainya sebagai worker mati hanya karena manusia belum menjawab.

### P1 — 5.14 Bootstrap dan deployment perlu audit crash consistency

Tujuh langkah menyentuh DB, file, pointer, dan registry tidak otomatis menjadi satu transaksi atomik. Gunakan jurnal migrasi dengan ID, langkah idempotent, checkpoint, dan kompensasi/pemulihan yang teruji. `ADD COLUMN/INDEX` tidak otomatis bebas risiko; lock dan durasi tergantung operasi, data, dan versi.

Urutan sumber versi berbobot adalah heuristic, bukan truth. Pisahkan versi gateway, schema DB, template workspace, dan protocol adapter. Ketidaksesuaian harus terlihat. Rewrite `AGENTS.md` berisiko menghapus instruksi pengguna: gunakan bagian managed yang ditandai, tampilkan diff, dan pertahankan isi di luar bagian tersebut.

Untuk deployment: commit sumber yang diuji → artefak release → verifikasi → persetujuan → promosi artefak yang sama → health/smoke check. Backup source tidak setara dengan source-of-truth versioned. Pertahankan lokasi MASTER sesuai keputusan pengguna, tetapi jelaskan perannya sebagai repo kanonis atau arsip, bukan keduanya secara ambigu.

Code rollback dan DB rollback adalah masalah berbeda. Restore `pg_dump` dapat menghilangkan write setelah backup jika LIVE menerima aktivitas; perlu aturan quiescence/maintenance dan rencana pemulihan. Lebih aman menjaga migrasi backward-compatible bila memungkinkan. Gate LIVE yang sudah dipilih pengguna tetap dipertahankan.

### P2 — 5.15 Voice, UI, dan self-update

Voice memberikan kenyamanan, tetapi tidak perlu menghalangi kernel coding. Mulai dengan text/hotkey, status, pause/cancel, dan approval card. Audio 1.2 detik end-of-speech saja sudah melebihi satu detik; bedakan latensi sejak pengguna berhenti bicara, sejak final transcript, dan sejak token/audio pertama.

Dialog approval harus dibangun dari data action yang dipercaya: ID, target, lingkungan, versi artefak, dan masa berlaku. HTML atau teks yang dibuat agent tidak boleh mendefinisikan sendiri otoritas persetujuan. Ucapan generik “Ya, setuju” perlu terikat ke satu action aktif, mengantisipasi echo TTS atau suara lain. Untuk awal, klik eksplisit pada deploy/destructive card lebih mudah diaudit.

WebView2 memerlukan validasi origin/message dan pembatasan host capabilities; label sandboxed saja belum cukup [S20]. Pisahkan rendering konten agent dari komponen pemberi izin.

Ollama `/api/ps` hanya melihat model yang sedang dimuat [S21]; pengaturan masa tinggal model dilakukan dengan `keep_alive` atau konfigurasi terkait [S22]. AD-013 sebaiknya membedakan observasi resource dan kebijakan load/unload. Berbagi Ollama antara DEV/LIVE membutuhkan prioritas agar compaction DEV tidak menghambat penggunaan interaktif LIVE.

## 6. Rancangan inti yang disarankan

Pertahankan modular monolith. Pisahkan proses API dan worker agar inferensi, kompilasi, atau tes panjang tidak menghambat gateway. PostgreSQL tetap sumber state; tidak perlu menambah broker/graf database hanya karena ada banyak domain.

| Lapisan | Tanggung jawab | Batas |
|---|---|---|
| Interface | text, WPF, voice, editor | Tidak menjadi otoritas task atau izin |
| Control plane | identity, policy, scheduler, budget, job state | Deterministik untuk invariant |
| Context service | retrieval, index, bundle, keputusan, memory scope | Menghasilkan konteks dengan provenance |
| Execution adapters | start/resume/cancel, status, event, artifacts | Tidak boleh diam-diam mengasumsikan semua kemampuan tersedia |
| Verification/integration | cek hasil, terima patch, serialisasi merge | Bukti terikat artefak |
| Learning worker | episode, wiki, kandidat skill, eval | Tidak berada pada jalur kritis setiap task |

LLM coordinator digunakan saat task memang membutuhkan dekomposisi atau diagnosis. Task sederhana dapat langsung menuju worker setelah policy/context preparation. Satu central authority atas state tidak berarti satu prompt raksasa atau satu LLM memutuskan seluruh aksi.

### Kontrak job minimum

Contoh konseptual, bukan skema final yang sudah diimplementasikan:

```json
{
  "job_id": "job-001",
  "project_id": "project-A",
  "goal": "Perbaiki bug dengan cakupan yang disepakati",
  "base_commit": "<commit>",
  "acceptance_criteria": ["Kasus bug lulus", "Tidak ada regresi relevan"],
  "constraints": ["Tidak deploy LIVE"],
  "allowed_paths": ["src/", "tests/"],
  "dependencies": [],
  "budget": {"max_attempts": 2, "max_runtime_seconds": 1800},
  "verification_profile": "project-tests-v1"
}
```

Attempt menyimpan adapter/model/version, worktree, native session ID, context bundle ID, lease/fencing, dan usage. Handoff memindahkan state pekerjaan serta pointer artefak, bukan menjanjikan transfer state internal LLM antar-vendor. Jika berpindah harness, agen penerima melanjutkan dari bukti eksternal yang cukup.

Lifecycle yang disarankan: QUEUED → RUNNING → VERIFYING → SUCCEEDED; cabang eksplisit WAITING_APPROVAL, BLOCKED, FAILED, CANCELLED, serta RECONCILING untuk outcome yang belum diketahui. State itu dapat disederhanakan dalam kode awal, tetapi maknanya jangan dicampur.

### Integrasi produk yang realistis

| Harness/protokol | Permukaan resmi yang ditemukan | Usulan adopsi |
|---|---|---|
| Codex | App Server: thread start/resume, event dan approval [S23] | Pilih satu jalur programmatic yang sesuai versi terpasang; rekam native thread/turn ID |
| OpenCode | HTTP server dan SSE event [S24] | Adapter job/session/status; validasi event completion/error |
| Antigravity | MCP serta Python SDK stateful [S25–S26] | Bedakan integrasi IDE sebagai pemakai context tools dan runtime SDK sebagai pelaksana |
| OpenClaw | Gateway WebSocket dengan roles/scopes [S27] | Gunakan untuk otomasi yang memang dibutuhkan; jangan jadi prasyarat loop coding |
| MCP | Tool/resource/context exchange [S11] | Locomo adalah server ketika menyediakan tool kepada harness; host/client hanya pada koneksi yang ia kelola sendiri |
| A2A | Task, message, artifact, discovery [S12] | Referensi kontrak; implementasi penuh ditunda sampai interoperabilitas eksternal dibutuhkan |

Dokumentasi resmi menunjukkan adanya permukaan integrasi, bukan bukti bahwa versi yang terpasang di laptop sudah mendukung semuanya. Lakukan capability handshake dan contract tests per adapter. MCP connection sendiri tidak memberi gateway kuasa menjalankan, menginterupsi, atau melihat seluruh tool bawaan agent.

Kontrak internal sebaiknya punya `start`, `observe`, `cancel`, `collect_artifacts`, dan capability flags untuk resume/events/approval/usage. Bila resume tidak tersedia, buat attempt baru menggunakan checkpoint eksternal dan catat bahwa ini continuation, bukan native session resume.

## 7. Strategi efisiensi untuk penggunaan pribadi

1. **Kurangi orientasi ulang.** Simpan tujuan, keputusan, artefak, dan status yang dapat dipercaya.
2. **Kurangi konteks tak relevan.** Bundle task-aware, tool discovery bertahap, dan output ringkas dengan pointer ke detail.
3. **Kurangi pekerjaan ulang.** Verifikasi sesuai task, test failure yang jelas, dan provenance perubahan.
4. **Kurangi jumlah transisi.** Hindari handoff hanya untuk mempertahankan pembagian persona.
5. **Gunakan paralelisme selektif.** Review independen, modul terpisah dengan kontrak jelas, atau alternatif diagnosis. Refactor pada file inti yang sama cenderung membutuhkan serialisasi.
6. **Jadwalkan kerja background.** Compaction, embedding, dan skill evolution berjalan ketika resource tersedia; gunakan batch dan dedup hash konten.
7. **Tunda abstraksi yang belum dibutuhkan.** Kalender, email, alarm, UI generatif, dan self-update penuh dapat tetap menjadi modul roadmap.

Jangan mengoptimalkan semua hal untuk request <1 ms. Pisahkan biaya pencatatan event, persistensi durable, pencarian indeks, pembuatan bundle, inferensi, build/test, dan review manusia. Ukuran utama adalah hasil diterima per waktu/biaya, bukan latency satu dictionary lookup.

## 8. Rencana evaluasi yang dapat dijalankan

### Baseline bertahap

| Konfigurasi | Tujuan pembandingan |
|---|---|
| A: satu agent tanpa Locomo | Baseline workflow sekarang |
| B: agent yang sama + bundle/checkpoint Locomo | Isolasi manfaat continuity/context |
| C: B + skill tervalidasi | Isolasi manfaat memori prosedural |
| D: B/C + worker kedua pada task independen | Uji nilai koordinasi setelah core stabil |

Mulai A dan B dengan sekitar 12 task representatif serta dua pengulangan per kondisi bila budget cukup. Ini pilot untuk menemukan efek besar dan kegagalan, bukan bukti statistik final. Bila menjanjikan, perluas ke 20–30 task dan pengulangan tambahan sesuai variasi hasil. Jangan langsung menjalankan semua kombinasi.

Task meliputi bug satu file, bug lintas file, endpoint baru, migrasi data kecil, refactor, kelanjutan sesi, pencarian keputusan lama, dan kasus indeks stale. Gunakan proyek DEV/salinan yang aman dan input nyata yang boleh dipakai. Untuk benchmark, samakan base commit, model/harness version, tool access, budget, dan kondisi cache; catat perubahan provider yang tidak dapat dikunci.

Pisahkan data pembentukan skill dari data penilaian. Reset state antar-trial; trial B tidak boleh mendapat patch/jawaban dari trial A. Untuk evaluasi memori, bekukan corpus yang memang dirancang tersedia dan jangan menyisipkan solusi test secara tidak sengaja.

### Metrik

| Metrik | Definisi |
|---|---|
| Verified success rate | Proporsi task yang memenuhi acceptance criteria |
| Waktu sampai diterima | Dari task diterima hingga hasil lolos verifikasi/review |
| Human active minutes | Waktu pengguna menjelaskan ulang, mengarahkan, memperbaiki, dan memeriksa |
| Cost per accepted task | Seluruh biaya run, retry, koordinasi, dan learning yang dialokasikan dibagi hasil diterima |
| Token overhead | Token koordinasi/context terhadap total; cached vs uncached bila diketahui |
| Continuation correctness | Constraint dan pekerjaan yang tersisa tetap benar setelah interupsi |
| Retrieval Recall@k/MRR | Bukti relevan muncul dalam hasil pencarian |
| Index freshness | Lag perubahan file sampai indeks sesuai |
| Rework/merge failure | Perubahan yang ditolak/dikerjakan ulang atau gagal integrasi |
| Boundary violations | Percobaan/kejadian akses di luar scope, dengan hasil enforcement |
| Maintenance cost | Waktu dan resource merawat Locomo sendiri |

OpenTelemetry menyediakan konvensi untuk span agent dan usage [S28]. Locomo dapat memakai ID korelasi serupa tanpa wajib memasang stack observability besar. Cukup mulai dari tabel/log terstruktur dan laporan yang benar. Subscription dengan usage tak tersedia harus dilabeli; token bukan selalu ekuivalen dengan biaya uang aktual.

### Failure-injection minimum

| Skenario | Invariant yang diharapkan |
|---|---|
| Gateway restart saat worker aktif | Status dipulihkan; tidak langsung menggandakan side effect |
| Worker kehilangan heartbeat lalu kembali | Attempt lama tidak boleh menerbitkan hasil sebagai pemilik aktif |
| Complete dikirim dua kali | Transisi/artefak tidak terduplikasi |
| DB commit berhasil, JSONL write gagal | Proyeksi dapat mengejar dari event/outbox |
| Indeks tertinggal | Ada deteksi stale dan fallback sesuai file aktual |
| Embedding tidak tersedia | Tidak ada vektor palsu; state task tetap tersimpan |
| Dua task menyentuh kode terkait | Integrasi menguji gabungan, bukan hanya patch terpisah |
| Approval timeout lalu replay | Izin lama tidak mengotorisasi action baru |
| Handoff lintas harness | Tujuan/constraint/artefak yang diperlukan tetap ada |
| Proyek A meminta data B | Gateway dan retrieval menolak akses di luar scope |

Contoh kriteria penerimaan pilot yang dapat disepakati: success rate tidak menurun, waktu aktif pengguna turun, dan tidak ada pelanggaran invariant dalam skenario yang diuji. Target numerik seperti pengurangan waktu 20% adalah target produk yang dipilih, bukan janji hasil riset. Laporkan median/rentang dan kasus gagal, tidak hanya run terbaik.

## 9. Roadmap berdasarkan bukti, bukan jumlah fitur

| Milestone | Yang dikerjakan | Bukti selesai |
|---|---|---|
| M0: inventaris aktual | Audit kode/config/versi, DB, adapter, role akses, kemampuan yang sudah aktif | Peta implemented/tested/planned yang ditautkan ke bukti |
| M1: satu loop coding | Satu adapter, satu writer, job/attempt, worktree, verifier, cancel | Task nyata selesai dengan diff/tes, tanpa deployment otomatis |
| M2: continuity/recovery | Checkpoint, handoff packet, lease ownership, idempotency, outbox | Restart, retry, dan stale worker ditangani sesuai invariant |
| M3: konteks terukur | Freshness index, retrieval hybrid, scoped memory, audit embedding | Pembandingan A/B menunjukkan manfaat atau mengungkap apa yang harus diperbaiki |
| M4: dua harness | Tambahkan adapter kedua; handoff dan pekerjaan independen | Hasil tetap dapat diverifikasi dan overhead diketahui |
| M5: skill evolution | Wiki, candidate skill, validation/promotion, rollback | Perbaikan pada task terpisah tanpa regresi kritis |
| M6: kenyamanan | Voice/WPF, rich preview, notifikasi, integrasi tambahan | Mengurangi friction pengguna tanpa melemahkan otoritas kernel |

Estimasi minggu belum layak diberikan tanpa code audit dan informasi waktu pengerjaan. Fitur voice yang sudah dibuat tidak perlu dibuang; pisahkan critical path-nya. Tidak perlu rewrite total atau mengganti stack untuk mengikuti roadmap ini.

## 10. Koreksi dokumentasi yang disarankan

| Frasa/kontrak saat ini | Perumusan yang lebih dapat diuji |
|---|---|
| Zero race condition | Kontrol konkurensi dengan cakupan enforcement dan hasil fault tests |
| Zero-Amnesia | Continuity dengan checkpoint, source pointers, dan evaluasi retensi constraint |
| Zero-Bleed | Batas scope yang diuji pada API, filesystem, DB, cache, dan retrieval |
| Semua intent tertangkap otomatis | Aksi terobservasi dan intent eksplisit tercatat, dengan coverage |
| Self-learning dari setiap sukses | Kandidat pengetahuan/skill dari pengalaman, promosi melalui validasi |
| Atomic migration tujuh langkah | Workflow migrasi resumable dengan transaksi lokal dan recovery teruji |
| MCP host pada endpoint gateway | MCP server pada sisi penyedia tool; peran lain dijelaskan per koneksi |
| `last_agent` proyek | Metadata tampilan; ownership sebenarnya per job/attempt |
| `DONE` vs `COMPLETED` | Satu kontrak status kanonis dan mapping event yang eksplisit |
| `project_event_stream` vs `live_stream_events` | Tabel otoritatif dan proyeksi ditetapkan, bukan nama yang dipertukarkan |
| Auto-bootstrap dari header versi | Compatibility matrix dan migration ledger otoritatif |
| Immutable architecture decisions | ADR stabil dengan mekanisme supersede yang disetujui pengguna |

AD-001/002 tidak diubah oleh laporan ini. Usulan audit, pembandingan, dan revisi dokumentasi bukan instruksi bagi agent untuk melanggar keputusan pengguna.

## 11. Makna strategis proyek

Untuk penggunaan pribadi, keberhasilan Locomo terlihat ketika pengguna dapat mengatakan “lanjutkan task kemarin”, memilih agent yang tersedia, dan menerima hasil yang benar tanpa merekonstruksi konteks secara manual. Sistem juga harus jelas ketika informasi tidak cukup, resource habis, atau hasil belum lolos tes.

Potensi diferensiasi yang layak diuji adalah continuity lintas harness, enforcement scope lokal, dan pemilihan konteks berdasarkan bukti pekerjaan. Klaim kebaruan atau kesiapan pendanaan belum dapat disimpulkan dari arsitektur ini saja. Jika nanti kembali ke pendanaan, demo task end-to-end, benchmark terhadap baseline, biaya pemeliharaan, dan bukti manfaat pengguna akan lebih kuat daripada menambah istilah atau modul.

Untuk audit kode selanjutnya, materi paling berguna: service task/locks/watchdog, context bundle builder, event writer/compactor, adapter aktual, konfigurasi deployment yang sudah disanitasi, serta log satu task dari create sampai verification. Jangan sertakan secret. Setelah itu baru dapat dinilai apakah risiko dalam laporan ini telah ditangani implementasi atau memang perlu perubahan.

## 12. Sumber primer

Seluruh sumber diakses 30 September 2026. URL dokumentasi yang bergerak perlu dikunci versi/commit saat implementasi. Penjelasan desain Locomo dalam laporan adalah analisis penulis; rujukan berikut mendukung prinsip/fitur yang disebut, bukan membuktikan kode Locomo.

- **S01** — Mei dkk., *AIOS: LLM Agent Operating System*, arXiv:2403.16971, versi yang dibuka direvisi 12 Agustus 2025. https://arxiv.org/abs/2403.16971
- **S02** — Anthropic, *Building Effective Agents*, 19 Desember 2024. https://www.anthropic.com/engineering/building-effective-agents
- **S03** — Google Research, *Towards a science of scaling agent systems*, 28 Januari 2026; paper arXiv:2512.08296. https://research.google/blog/towards-a-science-of-scaling-agent-systems-when-and-why-agent-systems-work/ ; https://arxiv.org/abs/2512.08296
- **S04** — Anthropic, *Effective context engineering for AI agents*, 29 September 2025. https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents
- **S05** — Aider, *Repository map*. https://aider.chat/docs/repomap.html
- **S06** — Yang dkk., *SWE-agent: Agent-Computer Interfaces Enable Automated Software Engineering*, arXiv:2405.15793. https://arxiv.org/abs/2405.15793
- **S07** — Tang dkk., Google Research/Virginia Tech, *WikiSkill: Compiling Agent Experience into Persistent Knowledge for Skill Evolution*, arXiv:2608.27454v1, 27 Agustus 2026. https://arxiv.org/html/2608.27454
- **S08** — Zhang dkk., *Agentic Context Engineering: Evolving Contexts for Self-Improving Language Models*, arXiv:2510.04618, versi yang dibuka direvisi 29 Maret 2026. https://arxiv.org/abs/2510.04618
- **S09** — Anthropic, *Effective harnesses for long-running agents*, 26 November 2025. https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents
- **S10** — LangGraph, *Persistence*. https://docs.langchain.com/oss/python/langgraph/persistence
- **S11** — Model Context Protocol, *Architecture overview*, halaman yang dibuka diarahkan ke versi 2026-07-28. https://modelcontextprotocol.io/docs/2026-07-28/learn/architecture
- **S12** — A2A, *Specification*. https://a2a-protocol.org/latest/specification/
- **S13** — Anthropic, *Demystifying evals for AI agents*, 9 Januari 2026. https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents
- **S14** — PostgreSQL 15, *SELECT — Locking Clause*. https://www.postgresql.org/docs/15/sql-select.html
- **S15** — Git, *git-worktree*. https://git-scm.com/docs/git-worktree
- **S16** — Microsoft Azure Architecture Center, *Transactional Outbox Pattern*. Prinsip transaksi/outbox dipakai; bukan rekomendasi pindah ke Cosmos DB. https://learn.microsoft.com/en-us/azure/architecture/databases/guide/transactional-out-box-cosmos
- **S17** — Microsoft Azure Architecture Center, *Event Sourcing Pattern*. https://learn.microsoft.com/en-us/azure/architecture/patterns/event-sourcing
- **S18** — Qwen, *Qwen2.5-1.5B-Instruct config.json*. https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct/blob/main/config.json
- **S19** — Ollama, *Embeddings*. https://docs.ollama.com/capabilities/embeddings ; model yang disebut dokumen: https://ollama.com/library/qwen2.5:1.5b
- **S20** — Microsoft, *Develop secure WebView2 apps*. https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/security
- **S21** — Ollama, *List running models*. https://docs.ollama.com/api/ps
- **S22** — Ollama, *FAQ — keep_alive*. https://docs.ollama.com/faq
- **S23** — OpenAI, *Codex App Server*. https://learn.chatgpt.com/docs/app-server
- **S24** — OpenCode, *Server*. https://opencode.ai/docs/server/
- **S25** — Google Antigravity, *MCP*. https://antigravity.google/docs/mcp
- **S26** — Google Antigravity, *SDK Overview*. https://www.antigravity.google/docs/sdk/overview
- **S27** — OpenClaw, *Gateway protocol*. https://docs.openclaw.ai/gateway/protocol
- **S28** — OpenTelemetry, *GenAI agent spans*. https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/gen-ai-agent-spans.md

Sumber internal utama: `F0-00-agent-os-orchestration.md`, lampiran pengguna, bertanggal pembaruan 30 September 2026. Rujukan bagian dalam laporan mengacu ke lampiran tersebut.
