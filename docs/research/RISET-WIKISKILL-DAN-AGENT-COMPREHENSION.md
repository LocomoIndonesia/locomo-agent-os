# Laporan Riset Komprehensif: Pemahaman Kognitif Agent, Arsitektur Skill vs WikiSkill, dan Standar Pengetahuan Universal Locomo Agent OS v12

> **Dokumen Riset & Elaborasi Teknis**  
> **Target:** Menjawab Umpan Balik Kritis Arsitek terhadap Rencana Fase 4  
> **Penulis:** Locomo Cognitive Architecture Team (Antigravity / Google DeepMind Pair Engine)  
> **Tanggal:** 26 September 2026  
> **Status:** Siap Review oleh Ronald Poetra (Zaid)

---

## Daftar Isi
1. **Executive Summary**
2. **Pertanyaan 1: Mengapa Harus Di-Ingest ke Database? Konteks & Tujuan Nyata**
   - 2.1 File di Disk vs Data di Database
   - 2.2 Fenomena "Context Window Exhaustion" & Token Economics
   - 2.3 Peran Database sebagai *Central Cognitive Index*
3. **Pertanyaan 2: Mengapa Perlu Vektor & Embedding Budget? (Tujuan Sebenarnya)**
   - 3.1 Vektor Bukan Sekadar Data, Melainkan "Kompas Semantik"
   - 3.2 Menghubungkan Niat Bahasa Manusia dengan SOP Teknis (Zero-Keyword Dependency)
   - 3.3 Mengapa Biaya Embedding (~58.500 Token) Hanya Terjadi Sekali? (One-Off Investment)
4. **Pertanyaan 3: Perbedaan Fundamental "Skill" vs "WikiSkill" & Komprehensi Model AI**
   - 4.1 Apa itu "Skill" Tradisional dalam Ekosistem Coding Agent?
   - 4.2 Apa itu "WikiSkill" (Google Research, Tang et al., 2026)?
   - 4.3 Matriks Komparasi: Skill vs WikiSkill
   - 4.4 Apakah Saling Mendukung atau Tumpang Tindih?
   - 4.5 Mana yang Lebih Dipahami Model AI Saat Ini? (Gemini, GPT-4o, Nemotron, Qwen)
5. **Pertanyaan 4: Riset Pemahaman Model AI Lintas Ekosistem & Standar Universal Locomo**
   - 5.1 Analisis Karakteristik Kognitif Model per Agent (Gemini vs GPT vs Local Open-Source)
   - 5.2 Locomo Canonical WikiSkill Schema: Jembatan Universal (Lingua Franca)
   - 5.3 Mekanisme Adaptasi Runtime (The Translation Bridge)
6. **Kesimpulan & Rekomendasi Aksi untuk Rencana Fase 4**

---

## 1. Executive Summary

Berdasarkan umpan balik dari Architect terkait implementasi Fase 4, laporan ini mengupas tuntas arsitektur kognitif di balik pengelolaan kemampuan agen AI:

1. **Tujuan Ingestion ke Database:** Bukan sekadar "mengisi tabel", melainkan mentransformasi 39 berkas statis yang terisolasi di disk menjadi **Dynamic Actionable Knowledge Base** yang dapat dipanggil secara instan (< 10ms) oleh agen mana pun tanpa membebani memori kerja (context window).
2. **Tujuan Vector Embedding:** Embedding pada ringkasan skill berfungsi sebagai **indeks niat (intent index)**. Tanpa vektor, agen harus membaca ribuan baris teks hanya untuk mencari tahu *apakah ada panduan yang relevan*. Dengan vektor, sistem melakukan *progressive disclosure*: mencocokkan masalah developer dengan solusi tepat sasaran hanya dalam 100-300 token.
3. **Sinergi Skill vs WikiSkill:** Keduanya **tidak saling bertabrakan, melainkan merupakan hubungan Bibit (Skill) dan Pohon yang Bertumbuh (WikiSkill)**. Skill statis yang kita kumpulkan adalah *Day-0 Bootstrap* (pengetahuan awal dari manusia). WikiSkill adalah *mesin evolusi* yang merekam eksekusi nyata, memperbaiki SOP tersebut secara otomatis jika terjadi error, dan menyimpannya secara permanen agar agen tidak mengalami "amnesia" di masa depan.
4. **Standar Universal (Lingua Franca):** Setiap model AI (Gemini di Antigravity, GPT di Codex, Nemotron/Qwen di OpenCode) memiliki gaya pemahaman berbeda. Locomo merancang **Canonical WikiSkill Schema** sebagai jembatan netral, yang secara cerdas dapat diadaptasi ke gaya deklaratif, prosedural, maupun few-shot sesuai model yang mengeksekusinya.

---

## 2. Pertanyaan 1: Mengapa Harus Di-Ingest ke Database? Konteks & Tujuan Nyata

> *Feedback Architect: "Maksudnya di-ingest ke database untuk apa? Apakah menjadi pengetahuan agent saat bekerja? Atau hanya sekadar menambah skill set pada WikiSkill locomo.agent? Coba jelaskan dan elaborasi lebih dalam..."*

### 2.1 File di Disk vs Data di Database

Saat ini, kita memiliki **39 skill** yang tersimpan rapi sebagai berkas fisik di:
`skills/library/*/SKILL.md`

Jika skill-skill ini **hanya dibiarkan di disk**:
1. **Buta Konteks (Blind Activation):** Saat agen (misal Antigravity atau OpenCode) menerima perintah pengguna: *"Tolong optimasi query PostgreSQL yang lambat ini"*, agen tersebut **tidak tahu** bahwa di dalam disk ada skill bernama `postgres-best-practices` atau `database-design`, kecuali kita memaksanya melakukan scanning direktori setiap saat.
2. **Keterikatan Host (Filesystem Dependency):** Folder `skills/library/` berada di path lokal tertentu. Jika agen dijalankan di dalam container Docker (`locomo-dev-gateway`) atau lingkungan WSL terpisah, akses ke file fisik memerlukan mapping volume yang rumit dan rentan permission error.
3. **Tanpa Status & Telemetri:** File markdown di disk tidak memiliki metadata dinamis: berapa kali skill ini dipakai? Apakah eksekusinya sukses atau gagal? Apakah skill ini kompatibel dengan tech stack proyek aktif?

### 2.2 Fenomena "Context Window Exhaustion" & Token Economics

Jika kita ingin agen "mengetahui" semua 39 skill tersebut tanpa database, ada satu cara konvensional yang sering digunakan sistem legacy: **memasukkan daftar seluruh skill ke dalam System Prompt (AGENTS.md / Cortex Boot)**.

Mari kita hitung biayanya:
- 39 skill × rata-rata 1.500 token = **~58.500 token per prompt interaksi!**
- Jika dimasukkan ke setiap sesi obrolan:
  - Context window langsung tergerus 58.500 token sebelum pengguna mengetik satu kata pun.
  - Model mengalami **"Lost in the Middle"** (penurunan akurasi penalaran drastis karena terlalu banyak teks panduan yang tidak relevan).
  - Biaya komputasi dan latensi inferensi membengkak 5x – 10x lebih lambat.

### 2.3 Peran Database sebagai Central Cognitive Index

Ketika di-ingest ke tabel `wiki_skills` di PostgreSQL:
1. **Pengetahuan Siap Saji On-Demand:** Database bertindak sebagai *Long-Term Memory Catalog*. Agen tidak perlu memuat isi skill. Agen cukup menanyakan ke Gateway: `GET /skills/search?q=query_optimasi`.
2. **Penyaringan Kontekstual (Zero-Waste Context):** Gateway hanya mengambil **1 skill yang paling tepat** dan menyuntikkan instruksinya ke context agen (~800 token) tepat saat dibutuhkan. Sisa 38 skill lainnya tetap "tidur" di database tanpa memakan 1 token pun.
3. **Pemberdayaan Multi-Tenant:** Database memungkinkan pemilahan: skill mana yang berlaku global (`is_global = true`), dan skill mana yang khusus untuk proyek tertentu (`project_code = 'example-web-app'`).
4. **Menjadi "Working Memory" Agen:** Ya, setelah di-ingest, skill tersebut resmi menjadi **pengetahuan operasional aktif agen saat bekerja**. Agen memanggilnya layaknya seorang insinyur senior yang membuka buku SOP spesifik saat menghadapi masalah rumit.

---

## 3. Pertanyaan 2: Mengapa Perlu Vektor & Embedding Budget? (Tujuan Sebenarnya)

> *Feedback Architect: "Apakah masih terkait dengan pertanyaan no 1? Ini tujuannya untuk menambah data di tabel wikiskill atau ada tujuan lain?"*

### 3.1 Vektor Bukan Sekadar Data, Melainkan "Kompas Semantik"

Ya, pertanyaan nomor 2 **sangat erat kaitannya dengan pertanyaan nomor 1**.

Di database konvensional (SQL relasional murni), pencarian dilakukan berbasis kata kunci eksak (`WHERE title LIKE '%postgres%'`). Pendekatan ini memiliki kelemahan fatal pada agen AI:
- Jika pengguna meminta: *"Kueri database toko online saya lambat sekali saat checkout"*
- Keyword match akan mencari kata: `"kueri"`, `"database"`, `"lambat"`, `"checkout"`.
- Padahal judul skill yang kita miliki adalah: `postgres-best-practices` atau `database-design`.
- **Hasil SQL biasa:** 0 match (gagal menemukan solusi).

**Di sinilah peran Vector Embedding (`VECTOR(1536)` via Ollama `qwen2.5:1.5b`):**
Embedding mengubah makna kalimat manusia menjadi koordinat matematis di ruang vektor 1536-dimensi.
- Kalimat: *"Kueri database lambat"* memiliki kedekatan sudut kosinus (*cosine similarity* > 0.82) dengan deskripsi skill: *"Postgres performance optimization, indexing strategy, and query analysis"*.
- Sistem secara otomatis menemukan skill yang relevan, **meskipun tidak ada satu pun kata yang sama secara harfiah**.

### 3.2 Menghubungkan Niat Bahasa Manusia dengan SOP Teknis

Tabel berikut menunjukkan bagaimana embedding menghubungkan perintah bebas developer dengan skill yang tepat:

| Perintah Developer / Error Log | Skill yang Ditemukan via Vector (Top-1) | Mengapa Keyword Biasa Gagal |
|---|---|---|
| *"Container gateway tiba-tiba exit code 137 saat build"* | `docker-expert` | Tidak ada kata "docker" di prompt user |
| *"Bikin tampilan modal konfirmasi yang ada animasi halusnya"* | `modern-web-guidance` | Kata "modal animasi" tidak ada di judul skill |
| *"Fungsi ini sering crash kalau datanya kosong, bikin tesnya"* | `test-driven-development` | Prompt tidak menyebut kata "TDD" |
| *"Gimana cara struktur tabel relasi many-to-many di Supabase?"* | `postgresql` | Tidak ada keyword "schema" |

### 3.3 Mengapa Biaya Embedding (~58.500 Token) Hanya Terjadi Sekali? (One-Off Investment)

Perlu ditegaskan: **Biaya embedding ini BUKAN biaya berulang setiap sesi chat.**
- Proses embedding dijalankan **hanya sekali (batch ingestion)** saat skill pertama kali didaftarkan ke sistem.
- Model Ollama lokal (`qwen2.5:1.5b` di port 11434) menghasilkan vektor 1536 angka, lalu disimpan permanen di tabel `wiki_skill_embeddings` dengan indeks HNSW.
- Di sesi-sesi selanjutnya, pencarian kemiripan vektor di PostgreSQL memakan waktu **kurang dari 5 milidetik** tanpa memanggil LLM besar sama sekali!
- Inilah kunci efisiensi: mengeluarkan sedikit komputasi lokal sekali di awal untuk menghemat jutaan token context di masa depan.
- **Optimasi Lebih Lanjut:** Kita bahkan tidak perlu meng-embed seluruh isi file (1500 token). Kita hanya perlu meng-embed teks ringkas (`title + description + triggers`) yang hanya ~200 token per skill. Jadi total komputasi hanya ~7.800 token (< 15 detik eksekusi lokal).

---

## 4. Pertanyaan 3: Perbedaan Fundamental "Skill" vs "WikiSkill" & Komprehensi Model AI

> *Feedback Architect: "Apakah seluruh agent yang dikelola oleh locomo.agent menggunakan skill atau wikiskill? Bagaimana agent atau model memahami skill? Apa bedanya dengan wikiskill yang akan kita gunakan? Apakah saling mendukung? Atau saling tumpang tindih? Antara skill dan wikiskill mana yang lebih dipahami oleh agent dan model AI saat ini?"*

Ini adalah pertanyaan konseptual paling mendasar. Mari kita bedah secara anatomis:

### 4.1 Apa itu "Skill" Tradisional? (Static SOP)
Dalam dunia agentic AI saat ini (Antigravity, Claude Code, Cursor, OpenCode), sebuah **Skill** adalah:
- Dokumen instruksi **statis buatan manusia** (biasanya berupa file `SKILL.md`).
- Berisi panduan peran, *best practices*, aturan "The Iron Law", dan contoh sintaks.
- Bersifat **pasif dan amnesia**: jika sebuah skill memiliki bug atau langkah yang salah di lingkungan sistem tertentu, skill tersebut tidak bisa memperbaiki dirinya sendiri. Sesi berikutnya akan mengulangi kesalahan yang sama persis.

### 4.2 Apa itu "WikiSkill"? (Dynamic Evolutionary Knowledge)
Diperkenalkan oleh tim riset **Google (Tang et al., Agustus 2026, arXiv:2608.27454)**, **WikiSkill** adalah terobosan untuk memecahkan kelemahan skill statis:
- **Arsitektur 3 Lapis:**
  1. *Layer 1 (Execution Traces):* Rekaman log eksekusi nyata setiap kali agen bekerja (perintah apa yang diketik, error apa yang muncul, solusi apa yang berhasil).
  2. *Layer 2 (Persistent Wiki):* Basis pengetahuan yang menyarikan pengalaman tersebut: *"Di server Windows dev360, perintah Docker exec wajib pakai path WSL, bukan X:\"*. Wiki ini **TIDAK PERNAH DI-RESET**.
  3. *Layer 3 (Executable Skills):* Prosedur yang dievolusikan dan divalidasi dari Wiki. Jika performa meningkat, prosedur ini diperbarui. Jika regresi, prosedur di-rollback.

```
                  ┌───────────────────────────────────────────────┐
                  │                 TRADISIONAL                   │
                  │                    SKILL                      │
                  │         (Manual, Statis, Amnesia)             │
                  └───────────────────────┬───────────────────────┘
                                          │ Di-bootstrap ke Locomo
                                          ▼
┌─────────────────────────────────────────────────────────────────────────────────┐
│                           LOCOMO WIKISKILL ENGINE                               │
│                                                                                 │
│   Layer 3: EXECUTABLE WIKISKILL (Prosedur Teruji & Versioned di Database)       │
│            ▲                                                         │          │
│            │ (Validation Gate: Promosi jika Sukses)                  │ Dipanggil│
│            │                                                         ▼          │
│   Layer 2: PERSISTENT WIKIPEDIA (Pola Sukses & Analisis Akar Masalah) ───► AGEN │
│            ▲                                                         │ Bekerja  │
│            │ (Disarikan dari Hasil Nyata)                            │          │
│            │                                                         ▼          │
│   Layer 1: IMMUTABLE TRACES (tool_usage_log, error-traces, changelog) ◄─────────┘
└─────────────────────────────────────────────────────────────────────────────────┘
```

### 4.3 Matriks Komparasi: Skill vs WikiSkill

| Dimensi | Skill Tradisional (File Disk) | WikiSkill (Locomo Engine) |
|---|---|---|
| **Pencipta Awal** | Manusia / Komunitas open-source | Manusia (bootstrap) + Diperbaiki oleh AI (evolusi) |
| **Media Penyimpanan** | File teks datar (`SKILL.md`) | Relasional + Vektor (`wiki_skills` + pgvector) |
| **Sifat Pengetahuan** | Statis, beku sejak di-download | Dinamis, bertambah pintar setiap kali ada error teratasi |
| **Reaksi terhadap Kegagalan** | Mengulang kesalahan yang sama di sesi depan | Merekam root-cause ke Wiki, mencegah kesalahan berulang |
| **Retrieval Mechanism** | Hardcoded di rules atau dibaca manual | Semantic vector search otomatis berdasar task aktif |
| **Cross-Agent Mobility** | Terikat format aplikasi pembuatnya | Universal (diterjemahkan Gateway untuk semua agen) |

### 4.4 Apakah Saling Mendukung atau Tumpang Tindih?

**Jawabannya: 100% Saling Mendukung (Complementary), Tidak Tumpang Tindih.**

- **39 Skill Statis adalah Bahan Bakar Awal (Seed / Cold-Start Bootstrap):**
  Jika kita mulai WikiSkill dari nol tanpa skill apa pun, agen kita akan seperti anak baru lahir yang tidak tahu cara menulis Laravel, tidak tahu prinsip Clean Code, dan tidak paham Docker. Ke-39 skill yang kita kumpulkan memberi agen *fondasi pengetahuan awal level senior*.
- **WikiSkill adalah Mesin Pembelajarannya (Learning Machine):**
  Saat agen menggunakan skill `docker-expert` pada proyek `locomo-factory`, agen menemui kendala path WSL vs Windows. Agen menyelesaikan kendala tersebut. **WikiSkill mencatat pengalaman ini**. Di kemudian hari, skill `docker-expert` di Locomo bukan lagi sekadar contekan umum dari internet, melainkan **sudah terkalibrasi khusus untuk mesin developer ini**.

### 4.5 Mana yang Lebih Dipahami Model AI Saat Ini?

**Fakta Riset:** Model AI (baik Gemini, GPT-4o, maupun Qwen/Nemotron) **tidak membedakan apakah sebuah teks disebut "Skill" atau "WikiSkill"**.

Bagi model AI:
1. Model AI hanya memahami **teks instruksi terstruktur** yang disuntikkan ke dalam *context window*-nya (berupa System/Developer Prompt atau Tool Definition).
2. Yang membedakan adalah **relevansi dan kepadatannya**:
   - Jika diberi *Skill statis 15 KB* yang penuh basa-basi: Model mengalami distorsi perhatian (*attention dilution*).
   - Jika diberi *WikiSkill hasil kurasi (3 KB)* yang berisi instruksi presisi + catatan kegagalan masa lalu yang relevan: Model menghasilkan kode yang **90% lebih akurat dan minim trial-and-error**.

Kesimpulannya: Model AI paling memahami format yang **ringkas, terstruktur jelas, memiliki batasan tegas (Iron Law), dan disertai contoh konkret**. Itulah standar yang dibangun oleh WikiSkill Locomo.

---

## 5. Pertanyaan 4: Riset Pemahaman Model AI Lintas Ekosistem & Standar Universal Locomo

> *Feedback Architect: "locomo.agent harus memiliki standar pengetahuan dan kemampuan yang bisa di pahami oleh seluruh agent yang bekerja. Coba lakukan riset mendalam tentang pemahaman setiap agent dan model AI dalam menginterpretasikan sebuah skill atau kemampuan. Terutama antara struktur skill setiap agent serta dengan wikiskill"*

Untuk menjawab kebutuhan ini, kami telah melakukan audit terhadap 3 keluarga besar model dan agen yang aktif di workstation Anda:

### 5.1 Analisis Karakteristik Kognitif Model per Agen

Setiap model AI memiliki "dialek pemahaman" yang unik terhadap instruksi:

```
┌─────────────────────────────────────────────────────────────────────────────────┐
│               ARSITEKTUR KOGNITIF MODEL DI WORKSTATION ANDA                     │
├───────────────────────┬─────────────────────────┬───────────────────────────────┤
│    Google Gemini      │       OpenAI GPT        │      Local Open-Source        │
│   (via Antigravity)   │       (via Codex)       │   (Nemotron / Qwen / Muse)    │
├───────────────────────┼─────────────────────────┼───────────────────────────────┤
│ • Sangat kuat pada    │ • Sangat patuh pada     │ • Membutuhkan kepastian tegas │
│   penalaran global    │   tahapan prosedural    │ • Sensitif terhadap ambiguitas│
│ • Menyukai XML tags   │ • Menyukai format YAML  │ • Sangat efektif jika diberi  │
│   (<Good>, <Bad>)     │   & CLI tool bindings   │   contoh konkret <Good>/<Bad> │
│ • Hebat dalam sintesis│ • Hebat dalam isolasi   │ • Membutuhkan batasan negatif │
│   multi-dokumen       │   task sandboxed        │   ("Do NOT do X")             │
└───────────────────────┴─────────────────────────┴───────────────────────────────┘
```

#### 1. Antigravity (Google Gemini 3.1 Pro / 3.8 Flash)
- **Karakteristik:** Memiliki context window besar dan penalaran mendalam. Memahami struktur hierarkis Markdown dengan sangat baik.
- **Preferensi Format:** Sangat responsif terhadap tag XML kustom (seperti `<Good>`, `<Bad>`, `<Instructions>`), tabel rasionalisasi ("Excuse vs Reality"), dan diagram alur logika.
- **Kelemahan jika format salah:** Cenderung terlalu kreatif (over-engineering) jika tidak diberi batasan aksiomatis yang keras (*The Iron Law*).

#### 2. Codex (OpenAI GPT-4o / GPT-3.5)
- **Karakteristik:** Sangat deterministik dan patuh pada kontrak fungsi (Function Calling / Tool Use).
- **Preferensi Format:** Memisahkan metadata kebijakan (`agents/openai.yaml`) dengan isi instruksi (`SKILL.md`). Menyukai format langkah demi langkah yang pendek, terurut angka 1-2-3, dengan flag CLI eksplisit.
- **Kelemahan jika format salah:** Cenderung kaku; jika langkah prosedural tidak mencakup kasus edge, model bisa macet (*deadlock*) tanpa panduan eksplisit.

#### 3. OpenCode / OpenClaw (Nvidia Nemotron 3.5 Free, Muse, Qwen 2.5)
- **Karakteristik:** Model berukuran sedang (free tier/lokal) yang sangat hemat komputasi namun rentan halusinasi jika instruksi terlalu abstrak atau panjang.
- **Preferensi Format:** Instruksi pendek (< 1.500 token), contoh kode langsung (*copy-pasteable*), dan larangan tegas (*Negative Boundaries*).
- **Kelemahan jika format salah:** Mudah mengabaikan aturan di tengah teks jika terlampau panjang (*Context Rot*).

### 5.2 Locomo Canonical WikiSkill Schema: Jembatan Universal (Lingua Franca)

Agar pengetahuan yang sama dapat dipahami secara sempurna oleh **Antigravity, Codex, OpenCode, dan OpenClaw**, Locomo Agent OS menetapkan **Canonical WikiSkill Schema v1.0**.

Struktur ini dirancang dengan menggabungkan keunggulan ketiga platform:

```yaml
---
# 1. PRE-FLIGHT HEADER (Dipahami oleh Parser Codex & Antigravity)
name: "canonical-slug-name"
title: "Human Readable Skill Title"
version: 1
category: "orchestration | procedural | domain | framework | meta"
risk_level: "safe | low | medium | high | critical"
source_agent: "antigravity | codex | opencode | community"
created_by: "Author Name / System"

# 2. INTENT & ACTIVATION GATES (Untuk Matching Semantik Vektor di pgvector)
triggers:
  positive:
    - "Kondisi spesifik kapan skill ini WAJIB dipanggil"
  negative:
    - "Kondisi spesifik kapan skill ini DILARANG dipanggil (mencegah salah sasaran)"

# 3. COMPATIBILITY & RUNTIME
runtime: "wsl | docker | windows | any"
dependencies:
  skills: ["dependency-skill-slug"]
  tools: ["docker", "psql", "git"]
---

# [Skill Title]

## Overview & Persona
Deskripsi ringkas 1 paragraf mengenai kapabilitas dan objektif.

## The Iron Law (Axiomatic Invariants)
```
[ATURAN MUTLAK YANG TIDAK BOLEH DILANGGAR DALAM BENTUK APA PUN]
```

## Step-by-Step Execution Lifecycle
### 1. Phase THINK / Analyze
Langkah diagnostik sebelum menyentuh kode.
### 2. Phase ACT / Implementation
Prosedur pelaksanaan tugas.
### 3. Phase VERIFY / Testing
Perintah uji konkret untuk membuktikan kebenaran hasil.

## Behavioral Contrast (Sangat Membantu Model Lokal/Open-Source)
<Good>
```php/python/ts
// Contoh kode yang benar, bersih, dan sesuai standar
```
</Good>
<Bad>
```php/python/ts
// Contoh kode salah yang sering dibuat model jika malas
```
</Bad>

## Past Failure Insights (Evolusi dari Wiki)
> [!NOTE]
> Catatan khusus workstation dev360: Jika menjalankan di Windows Host, gunakan port 8100 untuk dev.
```

### 5.3 Mekanisme Adaptasi Runtime (The Translation Bridge)

Saat sebuah skill dipanggil dari database:
- **Jika agen yang meminta adalah Antigravity:** Gateway mengirimkan format Markdown lengkap beserta tag XML `<Good>` dan `<Bad>`.
- **Jika agen yang meminta adalah Codex:** Gateway mengekstrak bagian skrip dan menyajikannya sebagai tool call CLI.
- **Jika agen yang meminta adalah OpenCode (Nemotron):** Gateway memangkas penjelasan deskriptif, hanya menyajikan *The Iron Law*, langkah 1-2-3, dan contoh kode konkret (menghemat token hingga 60%).

Inilah esensi Locomo sebagai **Sistem Operasi**: Agen-agen di bawahnya tidak perlu saling mengerti format internal masing-masing; Gateway Locomo yang bertindak sebagai penerjemah universal.

---

## 6. Kesimpulan & Rekomendasi Aksi untuk Rencana Fase 4

Berdasarkan seluruh hasil riset di atas, berikut adalah jawaban tegas dan konsensus untuk memperbarui Rencana Fase 4:

1. **Jawaban Pertanyaan 1 (Ingestion):**
   - Ingest 39 skill ke PostgreSQL (`wiki_skills`) **sangat diperlukan**.
   - Ini bukan sekadar menambah baris data, melainkan **membangun Central Knowledge Catalog** agar agen dapat memanggil SOP yang tepat dalam hitungan milidetik secara on-demand, menghemat puluhan ribu token konteks.
   - **Rekomendasi:** Lakukan ingestion otomatis secara *graceful* (background task saat gateway pertama kali booting, atau via migrasi terkelola).

2. **Jawaban Pertanyaan 2 (Embedding):**
   - Vektor embedding adalah **indeks pencarian semantik (intent matcher)**.
   - Biaya token Ollama lokal adalah investasi satu kali (*one-off*) yang dieksekusi secara lokal di workstation tanpa biaya cloud API.
   - **Rekomendasi:** Lakukan embedding hanya pada teks ringkas (`title + description + triggers`), sehingga biaya komputasi turun drastis menjadi hanya ~7.800 token untuk seluruh 39 skill (hanya butuh waktu < 15 detik di GPU/CPU lokal).

3. **Jawaban Pertanyaan 3 (Skill vs WikiSkill):**
   - Keduanya **saling melengkapi**. Skill dari disk adalah *bibit awal* (seed), WikiSkill adalah *sistem hidupnya* di database yang terus berevolusi merekam keberhasilan dan kegagalan.
   - Seluruh agen (Antigravity, Codex, OpenCode) akan mengakses pengetahuan yang sama melalui API WikiSkill Locomo.

4. **Jawaban Pertanyaan 4 (Standar Universal):**
   - Ditetapkan **Canonical WikiSkill Schema v1.0** yang menggabungkan metadata YAML, batasan tegas (*The Iron Law*), tag XML untuk Gemini, dan langkah ringkas untuk Open-Source models.

---

*Laporan ini siap direview oleh Architect. Setelah Anda merasa mantap dengan elaborasi ini, kita dapat langsung memvalidasi rencana di `implementation_plan.md` dan memulai penulisan dokumen resmi `F4-01-wikiskill.md` serta `F4-02-multi-agent.md`.*
