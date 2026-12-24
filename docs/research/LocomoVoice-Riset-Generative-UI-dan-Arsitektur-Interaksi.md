# LocomoVoice: riset generative UI dan arsitektur interaksi

Tanggal: 30 September 2026. Fokus: asisten personal berbasis suara dan visual, terhubung dengan cognitive memory serta layanan Locomo Agent OS.

## 1. Kesimpulan desain

LocomoVoice sebaiknya menjadi **antarmuka utama yang memahami konteks kerja pengguna**. Avatar merupakan titik masuk; percakapan mengarahkan interaksi; ruang kerja visual memperlihatkan bukti, proyek, memori, dan tindakan yang dapat dilakukan.

Rekomendasi saya adalah mempertahankan WPF sebagai shell native untuk avatar, hotkey, audio, dan integrasi Windows; menggunakan workspace web melalui WebView2 untuk tampilan kaya; serta membatasi generasi UI pada penyusunan komponen yang sudah didaftarkan dan diuji. Data aktual berasal dari gateway, bukan dari angka atau status yang dikarang model.

Untuk generative UI, A2UI layak menjadi kandidat utama kontrak eksternal, sementara event interaksi dapat mengikuti AG-UI melalui adapter. Keduanya bukan syarat untuk menulis ulang seluruh gateway. Mulai dengan satu renderer, katalog komponen kecil, dan pemetaan terhadap API Locomo yang sudah ada.

Target produk yang membedakan LocomoVoice adalah kesinambungan antara **mendiskusikan → melihat bukti → mengambil keputusan → menjalankan → memeriksa hasil** dalam konteks proyek yang jelas. Keberhasilan tidak cukup diukur dari animasi avatar atau tampilan yang berubah-ubah.

Laporan ini memanfaatkan dokumen `F0-00-agent-os-orchestration.md` yang telah dibaca dalam percakapan, penjelasan terbaru pengguna tentang evolusi skill → project-based → host-based → otomasi, dan sumber primer di bagian terakhir. Belum ada inspeksi source code WPF/gateway atau koneksi ke runtime pengguna. Desain, endpoint baru, ukuran UI, dan target pengujian di bawah merupakan usulan, bukan fitur yang dinyatakan sudah berjalan.

## 2. Kebutuhan produk yang harus dipertahankan

1. Avatar menjadi gerbang menuju seluruh fitur dan data yang diizinkan, bukan sekadar dekorasi.
2. Pengguna dapat melihat seluruh proyek terdaftar, riwayat, memori, pekerjaan aktif, dan parameter pendukung.
3. Pengguna bisa berdiskusi tentang kondisi yang sudah, belum, dan akan dikerjakan.
4. Hasil diskusi dapat menjadi keputusan atau task dengan hubungan ke sumbernya.
5. Perpindahan agent tidak memutus konteks kerja.
6. Komponen yang dibangun dapat digunakan pada proyek baru dengan adapter dan tema berbeda.
7. Pengguna tetap bisa mengakses fungsi dasar tanpa harus berbicara atau menunggu model.

Nilai reuse harus diterjemahkan menjadi batas modul yang nyata. Komponen tampilan dan protokol dapat dibagi; kredensial host, akses filesystem, data proyek, dan hak menjalankan perintah tidak otomatis ikut dibagi.

## 3. Temuan riset yang paling relevan

### 3.1 Generative UI adalah penyusunan antarmuka dengan kontrak

A2UI mengirim deskripsi deklaratif yang dirender oleh komponen milik client. Dokumentasi yang dibuka menandai v0.9.1 sebagai current production release dan v1.0 sebagai candidate; tabel renderer menyatakan dukungan stable untuk React/Lit/Angular pada v0.9.1, dengan v1.0 masih planned [R01–R02]. Status ini perlu dikunci saat implementasi karena ekosistem bergerak.

Implikasi saya: jangan menjadikan setiap jawaban model sebagai HTML/JavaScript baru yang langsung dieksekusi. Agent memilih komponen, binding, susunan, dan action yang sah. Penambahan jenis komponen baru tetap merupakan perubahan software yang diuji.

Data binding dan katalog menyediakan dasar untuk memisahkan bentuk UI dari isinya [R03–R04]. Locomo perlu menambahkan otorisasi data dan validasi server sendiri; penggunaan format deklaratif bukan jaminan keamanan menyeluruh.

### 3.2 Protokol interaksi berbeda dari bahasa tampilan

AG-UI menyediakan event untuk lifecycle run, pesan, tool call, state, dan aktivitas [R05–R06]. A2UI berfokus pada deskripsi UI. Dengan demikian, AG-UI dapat menjadi lapisan pertukaran event sementara A2UI menjadi payload permukaan visual. Tidak perlu memakai semua fitur kedua protokol sekaligus.

Event `RunFinished` tidak boleh langsung dipetakan menjadi “proyek selesai”. Itu hanya akhir satu run percakapan/agent; status domain job dan bukti verifikasi tetap ditentukan Locomo.

### 3.3 Pilihan renderer perlu mengikuti pekerjaan yang sudah ada

Adaptive Cards WPF menyediakan renderer dan properti `SupportedSchemaVersion` [R07]. Dokumentasi Locomo menyebut schema 1.5, tetapi versi paket dan dukungan setiap fitur di instalasi pengguna belum diperiksa. Jangan menyimpulkan bahwa seluruh fitur schema terbaru otomatis didukung WPF.

json-render merupakan alternatif berbasis katalog, schema, actions, dan rendering progresif [R08]. Ini layak dibandingkan pada spike kecil jika kebutuhan sangat React-centric. Saya tidak menyarankan memasang json-render, Adaptive Cards, dan A2UI sebagai tiga renderer utama sekaligus.

### 3.4 Voice natural membutuhkan pengelolaan giliran

Dokumentasi LiveKit membedakan turn detection, interupsi, dan false interruptions [R09]. Bagi Locomo, VAD berbasis energi membantu mendeteksi suara, tetapi belum cukup untuk mengetahui apakah pengguna telah selesai berpikir atau hanya berhenti sejenak. Prinsip ini dapat diadopsi tanpa langsung mengganti stack audio.

### 3.5 UI personal-agent sudah menjadi ranah riset

Macaron-A2UI meneliti antarmuka generatif untuk pengumpulan informasi, penyempurnaan preferensi, konfirmasi, dan organisasi beberapa tujuan [R10]. Ini mendukung arah interaksi yang kamu inginkan, tetapi hasil model/benchmark tersebut bukan bukti bahwa integrasi WPF, Bahasa Indonesia, atau data Locomo otomatis bekerja baik.

Riset desain generative AI juga menempatkan kontrol pengguna, ketidaksempurnaan hasil, dan pemahaman kemampuan sistem sebagai masalah desain utama [R11]. Karena itu, UI harus bisa dikoreksi, menyatakan sumber, dan mempertahankan pilihan pengguna.

## 4. Pengalaman yang disarankan: satu asisten, tiga ukuran interaksi

### A. Companion: hadir di desktop

Avatar kecil menunjukkan keadaan nyata dan menyediakan akses satu klik/hotkey. Usulan ukuran awal sekitar 56–72 logical pixels, diuji pada DPI Windows; angka ini titik awal desain, bukan spesifikasi final.

Fungsi minimum: buka percakapan, buka workspace, mute, dan notifikasi yang dikelompokkan. Drag tetap tersedia. Mode fokus menyembunyikan notifikasi biasa; avatar tidak perlu selalu merebut perhatian. Pengguna dapat mengubah always-on-top atau menyembunyikannya ketika presentasi/rapat.

Karakter visual belum dipilih. Jangan mengunci bentuk pet hanya karena konsep awal memakai sprite sheet. Karakter, orb, atau figur abstrak dapat diuji belakangan tanpa mengubah arsitektur interaksi.

### B. Conversation capsule: interaksi singkat

Panel ringkas menampilkan input suara/teks, transcript yang bisa dikoreksi, scope proyek, jawaban pendek, dan tindakan lanjutan relevan. Contoh: “Apa yang tertunda di proyek ini?” Jawaban disertai kartu ringkas dan tautan bukti.

Tidak semua permintaan membuka dashboard besar. Detail dapat diperluas saat pengguna ingin membandingkan, membaca timeline, atau meninjau keputusan.

### C. Workspace: bekerja dengan informasi

Workspace menampilkan area utama sesuai kebutuhan: daftar proyek, detail proyek, riwayat, memory explorer, perbandingan, atau rencana. Percakapan tetap ada sebagai pendamping sehingga pengguna dapat menunjuk objek lalu bertanya “mengapa ini tertunda?”.

Bagian tetap: scope, navigasi kembali, identitas Locomo, input, status koneksi/mikrofon, dan akses pause/cancel yang relevan. Bagian adaptif: susunan informasi dan komponen sesuai permintaan.

Pengguna dapat pin tampilan agar AI tidak memindahkannya. Perubahan data memperbarui nilai pada komponen yang sama, bukan membangun ulang seluruh halaman. Ketika pengguna sedang mengetik atau memilih teks, jangan mengganti fokus dan urutan elemen secara tiba-tiba.

## 5. Arah visual: modern, tenang, dan berorientasi pekerjaan

Usulan: palet netral terang/gelap dengan aksen hijau-teal yang terbatas, hierarki tipografi jelas, whitespace, permukaan opak yang mudah dibaca, dan gerak pendek untuk menjelaskan perubahan keadaan. Efek transparansi dapat digunakan di shell bila lolos uji keterbacaan dan performa; tidak perlu diterapkan pada seluruh isi.

Gunakan animasi avatar untuk menunjukkan listening/speaking/attention, bukan animasi terus-menerus pada semua panel. Hindari graph node besar sebagai halaman utama jika pengguna hanya ingin mencari pekerjaan yang tertunda. Grafik relasi memori layak sebagai drill-down bila hubungan tersebut benar-benar membantu keputusan.

Status dipasangkan dengan teks, bukan hanya warna. Sediakan keyboard navigation, label kontrol, ukuran hit target yang memadai, reduced motion, transcript, dan input teks. Tampilan suara boleh dominan dalam identitas, tetapi tidak menjadi satu-satunya jalur akses.

Yang membuat UI terasa pintar adalah kesesuaian tampilan terhadap pertanyaan serta konsistensi konteksnya. Desain dekoratif tidak menggantikan kemampuan ini.

## 6. Informasi proyek dan riwayat

### Daftar seluruh proyek

Sumber awal menurut dokumen ialah `os_projects` dan API `GET /projects`. Perlu memeriksa apakah API aktual mendukung status, sorting, dan pagination. “Seluruh” berarti semua proyek yang diizinkan dapat ditelusuri, termasuk archived bila dipilih; bukan hanya beberapa proyek terakhir yang masuk context bundle.

Setiap proyek dapat menampilkan nama, ringkasan tujuan, status, aktivitas bermakna terakhir, job aktif/blocked, dan ringkasan memory. Empty state harus dibedakan dari loading, filter kosong, disconnected, dan permission denied. Permintaan daftar proyek tidak membutuhkan LLM; model baru diperlukan ketika pengguna meminta interpretasi.

Jangan menyamakan `updated_at` metadata atau heartbeat dengan progres. “Aktivitas terakhir” perlu menunjukkan apa yang berubah. Jangan mengarang progress 75% jika tidak ada denominator pekerjaan yang valid; gunakan “3 dari 5 kriteria selesai” hanya jika kriterianya memang tersedia.

### Detail proyek

Empat bagian yang mudah dipahami: kondisi sekarang, pekerjaan yang tertunda, keputusan arsitektur, dan langkah berikutnya. Langkah berikutnya dari rencana tersimpan dibedakan dari saran baru Locomo. Sumber serta timestamp tersedia pada detail.

### Riwayat yang dapat dipakai berdiskusi

Pisahkan tiga jenis riwayat yang tetap saling ditautkan:

| Riwayat | Isi | Hubungan |
|---|---|---|
| Percakapan | Pertanyaan, diskusi, koreksi | Session/turn ID |
| Pekerjaan | Task, attempt, tool, diff, hasil tes | Job/attempt/artifact ID |
| Keputusan | Pilihan yang disepakati, alasan, supersession | Decision ID dan sumber diskusi |

View timeline dapat menggabungkannya, tetapi detail tetap menyatakan jenis kejadian. Deteksi “belum berjalan” harus membandingkan rencana dengan bukti pelaksanaan, bukan menganggap tidak ada event sebagai bukti tidak ada pekerjaan. Jika observability parsial, Locomo perlu menyatakannya.

## 7. Memory explorer: jumlah dan makna

Jangan memakai satu angka “memory” untuk semua objek. Satu dokumen/catatan dapat dipecah menjadi beberapa chunk; tiap chunk dapat memiliki embedding versi berbeda. Model berdimensi 1536 berarti panjang satu vektor, bukan jumlah memori.

| Metrik | Definisi yang disarankan | Catatan |
|---|---|---|
| Catatan pengetahuan | Catatan logis aktif dalam scope | Definisikan apakah episode/decision/skill dihitung terpisah |
| Chunk aktif | Unit retrieval dari sumber yang berlaku | Dedup berdasarkan identitas dan revisi |
| Vektor aktif | Baris embedding yang valid untuk model/index aktif | Tidak menghitung model lama dua kali |
| Belum di-embed | Chunk eligible yang belum memiliki embedding aktif | Bukan otomatis error |
| Gagal di-embed | Chunk yang gagal diproses | Tampilkan alasan dan retry status |
| Cakupan embedding | Chunk eligible dengan embedding aktif / seluruh chunk eligible | Nol denominator menjadi “belum ada data” |
| Dimensi/model | Profil embedding yang dipakai | Metadata diagnostik |
| Penyimpanan | Ukuran data dan indeks aktual | Hindari estimasi yang ditampilkan sebagai angka terukur |
| Terakhir diperbarui | Waktu snapshot/ingestion relevan | Tampilkan scope dan freshness |

Jumlah vektor adalah metrik volume, bukan skor kecerdasan. Kualitas lebih dekat ke: apakah keputusan yang relevan ditemukan, apakah sumber masih berlaku, dan apakah jawaban didukung bukti. Jangan membuat “memory health 97%” tanpa definisi yang dapat diaudit.

Memory detail menampilkan isi, jenis, scope, sumber, revisi, status verified/hypothesis/superseded, dan hubungan dengan keputusan/task. Angka metric dihitung service/query terstruktur. Pencarian semantik dipakai untuk menemukan isi relevan, bukan menghitung total baris.

Konteks pribadi lintas proyek dan memori proyek perlu namespace berbeda. Shared skill yang disetujui dapat ditemukan lintas proyek; detail proyek tidak otomatis dicampur hanya karena pengguna sedang berada di overview global.

## 8. Generative UI yang disarankan

Gunakan tiga tingkat adaptasi:

1. **Tampilan tetap berbasis data.** Daftar proyek, riwayat, status koneksi, dan memory counters selalu tersedia. Tidak bergantung pada model.
2. **Komposisi kontekstual.** Agent memilih komponen yang tepat, misalnya timeline + blocker list untuk pertanyaan “mengapa belum selesai?”. Ini target generative UI awal.
3. **Komponen baru.** Kode komponen dibuat dalam proses development, diuji, lalu diregistrasikan sebagai versi katalog baru. Ini jalur pengembangan software, bukan eksekusi HTML bebas pada sesi pengguna.

Katalog awal bisa berisi 10–12 komponen semantik: `ProjectCollection`, `ProjectOverview`, `MetricGroup`, `ActivityTimeline`, `MemorySummary`, `MemoryList`, `EvidencePanel`, `DecisionRecord`, `ComparisonTable`, `PlanChecklist`, `ActionProposal`, dan `TaskProgress`.

Tampilan reusable dibangun dari primitives umum seperti collection, metric, timeline, evidence, form, dan status. Komponen domain mengikatnya ke proyek. AI tidak perlu mendapat seluruh katalog setiap permintaan; service menyediakan subset sesuai intent dan izin.

Jika model menghasilkan layout invalid, unknown component, binding tak tersedia, atau action terlarang: tolak bagian tersebut, gunakan tampilan fallback teruji, dan tampilkan penjelasan singkat. Jangan memperbaiki tanpa batas; maksimal satu percobaan perbaikan layout sebagai kebijakan awal, lalu fallback.

Tidak ada jaminan bahwa JSON valid berarti UI mudah digunakan. Validasi tetap mencakup ukuran, jumlah elemen, aksesibilitas, data source, dan action mapping.

## 9. Arsitektur implementasi yang sesuai dengan Locomo sekarang

### Batas komponen

| Komponen | Tanggung jawab |
|---|---|
| WPF host | Avatar, tray, hotkey, window management, capture/playback, status mikrofon |
| Workspace web | Renderer, design system, navigation, component state, keyboard/visual interaction |
| Interaction service | Session, project focus, discussion state, user intent, dialog continuity |
| Query facade | Project list/detail, timeline, memory stats, evidence dari sumber otoritatif |
| UI composer | Memilih komponen dan binding dari katalog yang diizinkan |
| Action gateway | Validasi scope, capability, revision, dan idempotency sebelum tindakan |
| Event adapter | Mapping domain events ke update UI dan status percakapan |

React + TypeScript merupakan pilihan kandidat untuk workspace karena jalur renderer A2UI dan reuse web. Ini tambahan pada shell WPF, bukan anjuran rewrite aplikasi native. Jika tim/implementasi lebih nyaman dengan Lit, pilihan tersebut juga dapat diuji pada kontrak yang sama [R02].

Inisialisasi WebView2 saat workspace dibutuhkan. Microsoft menyarankan UI awal ringan dan menghindari instance WebView2 berlebihan [R12]. Pisahkan jalur capture/playback native dari rendering workspace sehingga menutup panel tidak otomatis menghentikan worker atau merusak sesi suara.

Untuk overlay WPF di atas WebView2, ada persoalan airspace. `WebView2CompositionControl` merupakan opsi resmi dengan trade-off yang dijelaskan spesifikasinya [R13]. Uji pada Windows, GPU, DPI, multi-monitor, fokus keyboard, dan drag/drop aktual. Alternatif awal yang lebih sederhana adalah window avatar terpisah dan workspace tanpa overlap rumit.

### Jalur data

Permintaan pengguna → resolve scope → query terstruktur/retrieval → evidence bundle → narasi singkat dan usulan surface → schema/policy validation → renderer → user action → action gateway → domain event → patch state UI.

Narasi dan UI harus memakai snapshot/evidence bundle yang sama. Jangan meminta LLM menghitung ulang metric yang sudah dihitung DB. Contoh: model boleh mengatakan “ada tiga pekerjaan tertunda” hanya ketika tiga objek atau count sah diberikan service pada scope yang benar.

### Integrasi API

Menurut lampiran, endpoint `/projects`, `/context/{project}/bundle`, `/events/stream/{project}`, `/agents/health`, dan domain memory sudah menjadi fondasi. Kontrak respons aktual belum diperiksa. Jika belum tersedia, facade berikut dapat ditambahkan sebagai usulan:

- `GET /ui/projects`: paginated read model untuk seluruh proyek yang diizinkan.
- `GET /ui/projects/{id}/overview`: ringkasan state, blocker, dan bukti.
- `GET /ui/projects/{id}/timeline`: cursor-based history.
- `GET /ui/projects/{id}/memory-stats`: counts dengan profil embedding dan snapshot time.
- `GET /ui/evidence/{id}`: detail sumber yang sudah diotorisasi.
- `POST /ui/actions`: typed action; bukan generic shell endpoint.

Gunakan adapter/facade di atas service domain yang ada, hindari salinan business logic. Stats besar dapat dihitung asynchronous atau disimpan sebagai read model dengan waktu snapshot; jangan menjalankan agregasi mahal setiap frame audio atau setiap token.

## 10. Kontrak internal untuk mencegah UI dan percakapan berbeda konteks

Contoh berikut adalah **kontrak internal usulan Locomo**, bukan contoh payload resmi A2UI/AG-UI:

```json
{
  "schema_version": "locomo.surface.v1",
  "surface_id": "project-overview",
  "session_id": "session-example",
  "project_id": "project-example",
  "scope_revision": 12,
  "view_revision": 4,
  "catalog_version": "locomo-ui.v1",
  "data_snapshot_id": "snapshot-example",
  "layout": [
    {"component": "ProjectOverview", "binding": "project_summary"},
    {"component": "ActivityTimeline", "binding": "recent_activity"}
  ],
  "allowed_actions": ["project.open", "evidence.open", "discussion.start"]
}
```

Binding dipetakan server ke data yang berhak dilihat; model tidak mengisi URL/SQL bebas. Action registry menentukan input schema, authorization, dan efek. Frontend mempertahankan `surface_id` dan komponen ID agar update tidak menghapus form draft, selection, atau scroll.

Ketika pengguna pindah dari proyek A ke B, naikkan scope revision dan batalkan/abaikan respons UI lama untuk A. Identitas proyek tetap dibawa pada setiap action; jangan menggunakan mutable global `current_project` sebagai satu-satunya acuan.

Event envelope sebaiknya memuat event ID, session/run/job ID yang relevan, project ID, urutan/revision, dan timestamp. Reconnect meminta snapshot serta delta berikutnya; duplikasi aman; gap/out-of-order memicu resync. Jangan mengirim seluruh dataset ulang untuk setiap perubahan kecil.

Data memiliki status loading/ready/stale/error/empty. API gagal tidak boleh ditampilkan sebagai nol proyek atau nol memori. Pada offline view tampilkan snapshot terakhir dengan label stale, dan nonaktifkan tindakan yang membutuhkan pemeriksaan server.

## 11. Percakapan yang memahami pekerjaan

“Asisten pintar” membutuhkan grounding dan hubungan antarobjek. Untuk pertanyaan “apa yang belum berjalan?”, interaction service perlu mendapatkan rencana/acceptance criteria, task state, hasil tes, error terbaru, serta keputusan yang relevan. Jawaban membedakan fakta, dugaan, dan rekomendasi.

Contoh hipotetis:

> “Catatan terakhir menyebut build desktop belum diverifikasi. Backend suara sudah dilaporkan siap. Saya belum melihat bukti build yang lebih baru. Kamu ingin meninjau catatannya atau menyusun langkah pengujian?”

Respons tersebut menggunakan batas bukti, tidak menganggap dokumen lama sebagai keadaan LIVE sekarang. UI memperlihatkan sumber yang dipakai.

Sediakan mode perilaku yang jelas: **diskusi** mengembangkan opsi; **rencana** menyusun pekerjaan; **eksekusi** menjalankan tindakan yang diminta dan diizinkan. Tidak perlu tiga agent terpisah. Tujuannya agar percakapan eksploratif tidak diam-diam berubah menjadi perubahan file.

Pengguna dapat menunjuk card sambil berkata “yang ini”. UI harus mengirim selected entity ID dan scope, bukan hanya teks. Jika beberapa kandidat sama-sama masuk akal, tampilkan pilihan singkat. Koreksi transcript nama proyek sebelum tindakan yang berpengaruh.

Pisahkan session chat dari long-term memory. Hipotesis dalam percakapan tidak langsung menjadi keputusan arsitektur. Simpan keputusan ketika pengguna memang memilih/menegaskan, dengan sumber turn dan status yang dapat diperbarui.

## 12. Voice engineering untuk rasa interaksi yang hidup

Pertahankan pipeline yang ada sebagai baseline: capture → VAD/wake word → STT → interaction service → respons teks/visual → TTS → playback. Tambahkan kemampuan berikut secara bertahap.

### State yang saling independen

Audio: muted, standby, listening, speaking, interrupted. Dialog: idle, resolving, waiting-input. Job: queued, running, blocked, succeeded/failed. Surface: loading, ready, stale/error. Avatar dapat menunjukkan ringkasan, tetapi indikator suara dan job tetap terpisah: job dapat berjalan ketika mikrofon dimute.

### Interupsi

Ketika pengguna menyela, hentikan audio yang sedang diputar, kosongkan antrean speech yang tidak berlaku, dan kaitkan respons baru dengan turn baru. Jangan menyamakan “berhenti bicara” dengan membatalkan job. Jika pengguna meminta penghentian pekerjaan, kirim cancel ke job yang teridentifikasi dan tampilkan sampai status penghentian terkonfirmasi.

Track bagian speech yang benar-benar sudah diputar. Riwayat percakapan tidak boleh menganggap pengguna telah mendengar keseluruhan teks yang dibatalkan di tengah jalan. False interruption perlu dipulihkan dengan hati-hati [R09].

### Endpointing dan STT

Faster-Whisper menyediakan mesin transkripsi; README merujuk implementasi streaming terpisah [R14]. Jika implementasi Locomo baru menunggu silence dan memproses segmen, itu perlu dijelaskan sebagai segment-based, walaupun transport memakai WebSocket. Tambahkan partial/final transcript dan strategi stabilisasi hanya bila dibutuhkan.

Uji ucapan Indonesia bercampur istilah teknis, nama proyek, jeda berpikir, koreksi diri, angka, dan negasi. Initial vocabulary prompt membantu tetapi tidak menjamin pengenalan. Partial transcript boleh tampil, tetapi tindakan berdampak tidak dieksekusi dari teks yang masih dapat direvisi.

### Echo dan kanal audio

WASAPI shared memungkinkan koeksistensi capture, tetapi tidak membuktikan echo cancellation. Suara TTS yang masuk kembali ke mikrofon bisa memicu agent sendiri. Noise suppression dan echo cancellation memiliki fungsi berbeda [R15]. Uji headset dan speaker; bila perlu tambahkan pemrosesan dengan playback reference pada jalur capture native. WebRTC browser setting tidak otomatis memperbaiki capture NAudio di WPF.

Pertahankan PCM di jalur audio; jangan melewatkan frame 20 ms melalui state renderer atau JSON/base64 UI. UI cukup menerima level mic yang didownsample serta status. WebSocket lokal dapat dipertahankan; WebRTC/LiveKit baru dibutuhkan bila pengujian atau kebutuhan perangkat/jaringan tambahan membenarkannya.

### Respons lisan dan visual

Narasi menyampaikan intisari, tampilan menyimpan detail. Jangan membacakan semua baris tabel atau raw JSON. Sentence streaming perlu mempertimbangkan angka desimal, singkatan, dan nama kode; tanda koma bukan selalu titik pemotongan yang baik.

Tampilkan aktivitas faktual seperti “Mengambil riwayat proyek” ketika query memang berjalan. Jangan memakai filler panjang untuk menutupi latensi atau mengatakan “sudah selesai” sebelum hasil tersedia.

### Latensi

Ukur terpisah: akhir ucapan → final transcript; final transcript → data siap; data siap → token bermakna pertama; token → audio pertama; action → UI update; interupsi → audio berhenti. Angka end-of-speech 1.2 detik di dokumen sudah menjadi salah satu komponen tunggu. Jangan mengklaim sub-second end-to-end tanpa definisi ukur.

## 13. Kewenangan dan keamanan sebagai bagian desain

Renderer menerima komponen terdaftar, data terotorisasi, dan action bernama. Larang payload UI menentukan shell command, SQL, script, arbitrary navigation, atau method host bebas. Markdown/link/media juga perlu aturan sumber dan ukuran.

WebView2 perlu origin validation, pembatasan host objects/messages, dan validasi input [R16]. Approval card dibangun dari action server yang nyata, berisi target, efek, lingkungan, dan masa berlaku. Agent tidak boleh membuat tombol “setujui” yang mengubah arti action melalui label.

Read-only navigation, filter, dan pembukaan data dalam scope tidak membutuhkan konfirmasi berulang. Aksi dengan konsekuensi mengikuti izin yang sudah diberikan pengguna. Deployment LIVE tetap mengikuti gate yang telah ditetapkan di Locomo.

Berikan indikator mic yang jujur dan tombol mute native yang tersedia walaupun workspace web error. Rencana proaktif juga perlu quiet mode, cooldown, dan batas notifikasi. Jangan menangkap konteks layar/aplikasi lain sebagai efek samping hanya karena avatar hadir di desktop.

## 14. Reuse untuk berbagai proyek baru

Pisahkan modul secara konseptual dahulu; tidak harus menjadi banyak service atau package terpublikasi sejak awal.

| Modul | Reusable | Spesifik Locomo |
|---|---|---|
| Design system | Token, theme, layout, accessibility | Identitas/avatar Locomo |
| UI catalog | Timeline, metric, collection, evidence, action proposal | Nama komponen domain dan data mapping |
| Renderer | Schema validation, rendering, error boundary | Host integration |
| Interaction client | State/event, selection, resume UI | Scope proyek dan task vocabulary |
| Voice adapter | Transcript, playback, mute/interruption events | Native capture backend dan voice persona |
| Domain adapter | Interface read/action/evidence | Endpoint, policy, dan entitas tiap aplikasi |
| Memory views | Sources, revisions, search result, metric presentation | Definisi memory dan embedding profile |

Cara menguji reuse: gunakan satu komponen timeline dan evidence panel pada dua domain berbeda dengan adapter yang berbeda, tanpa mengubah renderer. Contoh domain kedua dapat berupa portal wisata atau aplikasi internal pengguna, tetapi tidak perlu memberi aplikasi tersebut akses ke perangkat pribadi atau database Locomo.

Fitur dinamis berarti konten dan susunan dapat berubah melalui protokol. Penambahan executable plugin/komponen baru tetap membutuhkan release, compatibility test, dan rollback. Jangan menyamakan dinamika UI dengan self-update tanpa batas.

## 15. Prioritas implementasi sesuai kebutuhan saat ini

### Tahap 1 — Workspace data nyata dari avatar

Bangun avatar → capsule → workspace, daftar proyek lengkap, detail singkat, timeline, dan memory stats. Sambungkan ke API read-only aktual, tampilkan scope/freshness, serta empty/error/offline states. Jalur klik dan teks bekerja meskipun LLM tidak tersedia.

Selesai bila counts cocok dengan query yang sama scope-nya, seluruh proyek dapat ditelusuri, pemilihan proyek benar, dan tidak ada angka demo tersisa pada runtime.

### Tahap 2 — Percakapan berbasis bukti

Tambahkan tiga intent: ringkas kondisi, jelaskan blocker, dan telusuri keputusan. Respons mengacu ke snapshot yang sama dengan UI, sumber dapat dibuka, dan pindah proyek tidak mencampur hasil lama. Diskusi belum otomatis mengeksekusi task.

### Tahap 3 — Komposisi generatif

Uji A2UI renderer dengan katalog kecil. Model memilih susunan komponen dan binding. Tambahkan fallback ketika schema atau data gagal. Templated view tetap tersedia. Bandingkan dengan alternatif seperti json-render hanya jika ada hambatan konkret, bukan menjalankan beberapa renderer utama sekaligus.

### Tahap 4 — Voice multimodal

Integrasikan partial/final transcript, koreksi nama proyek, interrupt speech, playback acknowledgement, dan speech singkat yang sinkron dengan surface. Uji speaker/headset, device change, mute, dan aplikasi panggilan lain.

### Tahap 5 — Tindakan dan reuse

Mulai tindakan kecil yang jelas: membuat draft task, mencatat keputusan yang disepakati, dan membuka bukti. Kemudian gunakan action gateway untuk menjalankan job yang diotorisasi. Uji ulang komponen pada domain kedua sebelum mengklaim menjadi platform reusable.

Urutan ini memusatkan pekerjaan pada prioritas UI/voice pengguna; tidak menunda antarmuka sampai seluruh platform otomasi selesai.

## 16. Skenario uji penerimaan

| Skenario | Bukti keberhasilan |
|---|---|
| “Tampilkan semua proyek” | Daftar sesuai registry dan pagination, tanpa LLM mengarang entri |
| “Apa yang tertunda di proyek A?” | Task/bukti yang relevan, hipotesis diberi label |
| Pindah ke B saat jawaban A terlambat | Jawaban lama tidak mengubah scope/panel B |
| “Berapa memori proyek ini?” | Count dan definisi jelas; vektor dibedakan dari catatan |
| Koneksi putus | Last snapshot berlabel stale; nol tidak digunakan untuk error |
| Klik item sambil berkata “jelaskan yang ini” | Entity ID terpilih menjadi konteks, bukan tebakan urutan |
| Pengguna menyela ucapan | Audio berhenti; job tidak ikut batal tanpa permintaan |
| Perintah tidak dikenali/nama proyek mirip | Koreksi/pilihan singkat sebelum aksi berdampak |
| UI generation invalid | Fallback usable; data tidak hilang |
| Agent mengusulkan perubahan | Target dan akibat terlihat; status menunggu keputusan jelas |
| Tutup lalu buka workspace | Context, selection, dan draft pulih sesuai kebijakan |
| UI dipakai domain lain | Renderer/komponen tetap; adapter mengganti data/action |

Untuk evaluasi awal, gunakan sekitar 20 skenario Bahasa Indonesia dengan variasi ujaran. Ukur task success, salah scope, salah entity, waktu sampai informasi berguna terlihat, jumlah koreksi, latensi p50/p95, serta resource standby/active. Jumlah skenario merupakan usulan pilot, bukan jaminan cakupan statistik.

Jangan menggunakan “terlihat hidup” sebagai satu-satunya kriteria. Asisten harus menampilkan keadaan aktual, bisa dikoreksi, dan memberi hasil yang dapat ditelusuri.

## 17. Keputusan yang dapat diambil sekarang

- Pertahankan WPF/native voice yang sudah dikembangkan.
- Jadikan avatar gerbang ke capsule dan workspace, dengan akses keyboard/teks setara.
- Pilih satu workspace renderer web dan satu katalog komponen.
- Gunakan UI deklaratif untuk komposisi; data dan izin tetap berasal dari gateway.
- Mulai dari proyek, riwayat, memory stats, dan percakapan berbukti.
- Pisahkan state suara, dialog, job, dan surface.
- Uji reuse melalui dua adapter domain sebelum memperluas abstraksi.

Yang belum dapat ditentukan dari materi saat ini: paket/versi WPF aktual, binding WebView2 yang dipakai, bentuk respons API, layout/avatar yang sudah dibuat, kualitas STT pada perangkat pengguna, dan budget resource. Audit tahap berikutnya sebaiknya membaca bagian tersebut; tidak perlu menanyakan ulang visi produk.

## 18. Referensi primer

Diakses 30 September 2026. Tautan “current” berubah; pin versi/commit saat implementasi. Pernyataan arsitektur usulan dalam laporan merupakan sintesis penulis, bukan klaim bahwa seluruh sumber merekomendasikan stack yang sama.

- **R01** — [A2UI: specification versions dan overview](https://a2ui.org/).
- **R02** — [A2UI: renderers](https://a2ui.org/reference/renderers/).
- **R03** — [A2UI: data binding](https://a2ui.org/concepts/data-binding/).
- **R04** — [A2UI: catalogs](https://a2ui.org/concepts/catalogs/).
- **R05** — [AG-UI: overview](https://docs.ag-ui.com/introduction).
- **R06** — [AG-UI: events](https://docs.ag-ui.com/concepts/events).
- **R07** — [Microsoft: Adaptive Cards WPF rendering](https://learn.microsoft.com/en-us/adaptive-cards/sdk/rendering-cards/net-wpf/render-a-card).
- **R08** — [json-render: catalog dan renderer](https://json-render.dev/).
- **R09** — [LiveKit: turn detection dan interruptions](https://docs.livekit.io/agents/logic/turns/).
- **R10** — [Macaron-A2UI: A Model for Generative UI in Personal Agents, arXiv:2605.24830](https://arxiv.org/abs/2605.24830).
- **R11** — [Design Principles for Generative AI Applications, arXiv:2401.14484](https://arxiv.org/abs/2401.14484).
- **R12** — [Microsoft: WebView2 performance](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/performance).
- **R13** — [Microsoft: WPF WebView2CompositionControl specification](https://github.com/MicrosoftEdge/WebView2Feedback/blob/main/specs/WPF_WebView2CompositionControl.md).
- **R14** — [SYSTRAN: Faster-Whisper](https://github.com/SYSTRAN/faster-whisper).
- **R15** — [LiveKit: noise dan echo cancellation](https://docs.livekit.io/transport/media/noise-cancellation/).
- **R16** — [Microsoft: WebView2 security](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/security).

Sumber internal: lampiran `F0-00-agent-os-orchestration.md` serta penjelasan pengguna dalam percakapan ini. Contoh UI dan payload dalam laporan adalah ilustrasi; tidak mewakili telemetry aktual.
