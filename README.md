# AILO Rostering

Aplikasi penjadwalan shift kerja (rostering) untuk tim dan organisasi apa pun:
rumah sakit, pabrik, toko, call center, keamanan, dan lain-lain. Admin
menyiapkan **pola kerja** (shift dan aturan utama), menulis aturan tambahan
dengan kalimat biasa, lalu sistem menyusun roster yang adil dan patuh aturan
memakai algoritma metaheuristik (KMA sebagai algoritma utama).

Ringkasnya:

- **Pola kerja** dibuat dan diubah admin, termasuk dengan kalimat biasa
  (lihat bagian 5). Tidak ada preset yang terkunci di kode.
- **Aturan tambahan free text** diterjemahkan sekali oleh Claude menjadi
  aturan terstruktur, lalu dicek oleh Python (bagian 0.6).
- **Aturan bawaan** dapat dinonaktifkan atau disembunyikan admin.

Proyek ini juga dipakai sebagai studi komparatif algoritma optimasi.
Sistem membandingkan **lima algoritma** pada masalah, dataset, dan fungsi
evaluasi yang identik:

| Algoritma | Jenis | Peran dalam penelitian |
|---|---|---|
| **HSA** | Metaheuristik single-objective | **Baseline** (murni, Geem et al. 2001) |
| **GA** | Evolusioner single-objective | Pembanding evolusioner klasik |
| **NSGA-II** | Evolusioner multi-objective | Pembanding multi-objective |
| **KMA** | Metaheuristik berbasis populasi | Pembanding metaheuristik terkini |
| **VNS** | Metaheuristik berbasis trajektori | Pembanding non-populasi |
| *HSA-plus* | HSA + 7 penguatan | *Ablation* (di luar perbandingan utama) |

### GA vs NSGA-II — ablation mekanisme seleksi

GA dan NSGA-II sengaja memakai **operator genetik yang sama persis**:
`crossover()` dan `mutate()` keduanya diwarisi dari `BaseOptimizer`, bukan
ditulis ulang di masing-masing kelas. Yang berbeda hanya **seleksinya**:

| | GA klasik | NSGA-II |
|---|---|---|
| Seleksi | Turnamen atas fitness skalar | Non-dominated sorting + crowding distance |
| Tujuan | Satu nilai lexicographic | Dua tujuan terpisah (hard, soft) |
| Kelestarian elit | `elite_count` individu terbaik | Elitist survival induk+anak |
| Keluaran | Satu solusi | Pareto front |

Karena operatornya identik, selisih hasil keduanya **mengisolasi
kontribusi mekanisme seleksi multi-objective**. Ini menjawab pertanyaan:
apakah memperlakukan hard dan soft sebagai dua tujuan terpisah benar-benar
membantu, atau cukup satu fitness skalar saja?

Pasangan ini melengkapi analisis mekanisme pencarian tanpa menjadikan
HSA-plus bagian dari perbandingan utama.

### Mengapa HSA baseline dibuat MURNI

`core/harmony_search.py` berisi HSA yang diperkuat tujuh mekanisme
tambahan: local search, close-to-zero, polish-soft, perturbasi, restart
adaptif, HMCR/PAR adaptif, dan bias pengisian shift. Versi itu bagus
sebagai sistem produksi, tetapi **tidak layak menjadi baseline**: bila
HSA-plus mengalahkannya, kita tidak dapat memastikan apakah kemenangan
berasal dari mekanisme penguatan atau dari baseline HSA.

Karena itu `core/hsa_pure.py` mengimplementasikan HSA kanonik apa adanya
— hanya tiga langkah dari paper aslinya:

1. Inisialisasi Harmony Memory secara acak
2. Improvisasi lewat *memory consideration*, *pitch adjustment*, dan
   *random selection*
3. Perbarui HM bila solusi baru lebih baik dari yang terburuk

Versi diperkuat tetap tersedia di CLI sebagai `hsa_plus` hanya untuk
analisis *ablation* tambahan:

```bash
python bench.py --algos hsa,hsa_plus --runs 30
```

### Catatan tentang `full_repair`

`full_repair` tetap dipakai HSA murni, dan ini **bukan** penguatan
algoritma melainkan penjaga validitas **representasi**: memastikan hari
cuti/izin/diklat/sakit yang diinput pengguna tidak pernah ditimpa, dan
penugasan yang mustahil secara fisik tidak muncul.

Fungsi ini dipakai **seragam oleh seluruh algoritma** (NSGA-II dan KMA
lewat `BaseOptimizer.mutate()` dan `random_solution()`), sehingga tidak
memberi keunggulan pada siapa pun — persis seperti fungsi evaluasi yang
juga dibuat identik. Yang dibandingkan tetap murni strategi pencarian.

### Cara Menjalankan
```bash
pip install -r requirements.txt

# 1. Web UI (pilih algoritma dari dropdown)
python app.py                     # http://localhost:5000 (landing), masuk di /login

# 2. Benchmark komparatif lima algoritma -> menghasilkan Tabel 3.2, 3.3, 3.4
python bench.py --runs 30 --ni 400
```

### Struktur File
```
ailo-rostering/
├── app.py                  ← Flask web server + REST API
├── bench.py                ← Benchmark komparatif 5 algoritma + uji Wilcoxon
├── core/
│   ├── config.py           ← SUMBER TUNGGAL semua angka constraint
│   ├── patterns.py         ← Pola kerja (preset) yang dikelola admin
│   ├── constraints.py      ← Data structure, evaluator, repair
│   ├── base.py             ← Fondasi bersama: scoring & operator seragam
│   ├── stats.py            ← Statistik roster (dipakai semua algoritma)
│   ├── hsa_pure.py         ← Optimizer HSA MURNI      (baseline)
│   ├── harmony_search.py   ← Optimizer HSA diperkuat  (ablation)
│   ├── ga.py               ← Optimizer GA klasik      (single-objective)
│   ├── nsga2.py            ← Optimizer NSGA-II        (multi-objective)
│   ├── komodo.py           ← Optimizer KMA            (Komodo Mlipir)
│   ├── vns.py              ← Optimizer VNS            (trajektori)
├── models/                 ← Artefak model (bila diperlukan)
├── hasil/                  ← Keluaran benchmark (CSV + JSON)
└── templates/
    └── index.html          ← Web UI (form constraint dibangun otomatis)
```

---

## 0. Perbandingan Algoritma

### Mengapa perbandingan ini adil

Ketiga hal berikut dijaga identik untuk seluruh algoritma, sehingga
perbedaan hasil murni berasal dari strategi pencarian:

1. **Representasi solusi sama** — `RosterSolution`, matriks personel × hari
2. **Fungsi evaluasi sama** — `ConstraintEvaluator` di `core/constraints.py`
3. **Kunci perbandingan sama** — lexicographic `(hard, soft, -fitness)`
   pada `core/base.py`, artinya hard constraint selalu mendominasi

Selain itu, benchmark memakai dataset yang sama dan seed yang sama untuk
run ke-*i* di semua algoritma, sehingga pasangan data memenuhi syarat uji
statistik berpasangan (Wilcoxon Signed-Rank).

### NSGA-II — dua tujuan

NSGA-II memperlakukan hard dan soft constraint sebagai dua tujuan terpisah:

```
f1 = jumlah pelanggaran hard constraint   (minimasi)
f2 = total penalti soft constraint         (minimasi)
```

Keluarannya adalah **Pareto front**. Karena tabel perbandingan menuntut
satu angka per run, satu wakil dipilih dari front memakai kunci
lexicographic yang sama dengan HSA. Pareto front lengkap tetap disimpan di
`hasil_lengkap.json` untuk analisis tambahan.

### KMA — adaptasi ke ruang diskrit

KMA asli bekerja pada vektor bilangan real dengan gerakan
`w = r·(k_j − k_i)`. Roster bersifat kategorikal, sehingga "selisih dua
posisi" diterjemahkan menjadi **himpunan sel yang berbeda** antara dua
solusi:

| Konsep KMA asli | Padanan diskrit di sini |
|---|---|
| `k_j − k_i` (vektor selisih) | Himpunan sel `(personel, hari)` yang berbeda |
| Bergerak mendekat (attraction) | Menyalin sebagian sel berbeda dari solusi lain |
| Bergerak menjauh (distraction) | Mengacak sel berbeda ke nilai valid lain |
| `r₁` (kecepatan) | Proporsi acak sel yang disalin |
| Mlipir rate `d` | Probabilitas tiap sel ikut disalin |

Tiga kelompok dan gerakannya tetap sesuai paper: **big male** (HILE),
**female** (MIME: kawin atau partenogenesis), **small male** (LIHE/mlipir),
termasuk skema adaptasi ukuran populasi.

---

### VNS — pembanding berbasis trajektori

VNS (Mladenović & Hansen 1997) adalah **satu-satunya pembanding
non-populasi**: ia menelusuri SATU solusi, bukan memelihara sekumpulan.
Ini melengkapi dua pasangan ablation yang sudah ada:

| Pasangan | Yang diisolasi |
|---|---|
| HSA vs HSA-plus | Kontribusi mekanisme penguatan HSA |
| GA vs NSGA-II | Kontribusi seleksi multi-objective |
| **VNS vs sisanya** | **Kontribusi pencarian berbasis populasi** |

Menjawab: apakah memelihara sekumpulan solusi memang perlu, atau
menelusuri satu solusi secara sistematis sudah cukup?

Empat struktur ketetanggaan dipakai, dari paling lokal ke paling luas:

| Struktur | Operasi | Sifat |
|---|---|---|
| `N₁` | Ganti shift | Mengubah komposisi beban |
| `N₂` | Tukar antarhari | **Mempertahankan** total jam personel |
| `N₃` | Tukar antarpersonel | **Mempertahankan** staffing per shift |
| `N₄` | Acak blok | Guncangan terkuat |

Radius tiap struktur membesar seiring `k`, sehingga guncangan makin kuat
ketika pencarian makin lama mandek. Statistik perbaikan per struktur
dilaporkan lewat `vns_stats()` — berguna untuk menganalisis struktur mana
yang paling produktif pada masalah rostering.

---

## 0.1 Dua Cara Membandingkan Algoritma

Ada dua jalur, dengan tujuan berbeda. Pilih sesuai kebutuhan:

| | Menu Perbandingan (web) | `bench.py` (CLI) |
|---|---|---|
| Jumlah run | 1 per algoritma | N run (mis. 30) |
| Waktu | menit | puluhan menit sampai jam |
| Uji statistik | tidak | **ya** (Wilcoxon) |
| Untuk apa | melihat gambaran & demo | **data publikasi** |

### Menu Perbandingan di web

Klik **Bandingkan Algoritma** pada panel kiri. Sistem menjalankan lima algoritma secara berurutan pada dataset, constraint, dan
jumlah iterasi yang sama, lalu tab **Perbandingan** menampilkan:

- **Kartu ringkasan** berperingkat, pemenang ditandai
- **Tabel metrik** dengan nilai terbaik tiap baris ditebalkan
- **Kurva konvergensi** seluruh algoritma dalam satu grafik
- **Rincian pelanggaran** per jenis constraint, hard dan soft dipisah

Peringkat memakai kriteria lexicographic yang sama dengan seluruh
optimizer: hard violation dulu, lalu soft, baru fitness. Artinya solusi
yang legal selalu menang atas solusi yang sekadar nyaman.

> **Penting untuk publikasi.** Menu ini menjalankan **satu run** per
> algoritma. Algoritma metaheuristik bersifat stokastik, sehingga satu run
> tidak cukup untuk menyimpulkan algoritma mana yang lebih baik. Untuk
> jurnal, gunakan `bench.py` dengan minimal 30 run.

### Membaca hasil soft constraint

Pelanggaran soft yang tinggi belum tentu berarti jadwalnya buruk. Periksa
rinciannya di tabel **Rincian Pelanggaran**:

- `understaffed` — shift terisi **di atas batas minimum legal** tapi di
  bawah jumlah ideal. Ini menandakan **jumlah personel kurang**, bukan
  algoritma gagal. Solusinya menambah personel atau menyesuaikan target
  staffing, bukan mengganti algoritma.
- `workload_spread`, `weekend_off`, `night_spread` — inilah ukuran
  **kualitas penjadwalan** yang sebenarnya. Angka-angka inilah yang layak
  dibandingkan antar algoritma.

---

## 0.2 Halaman Eksperimen Constraint

Halaman terpisah di **`/eksperimen`** untuk menguji apa yang terjadi bila
soft constraint dinaikkan menjadi hard constraint. Halaman utama sama
sekali tidak terpengaruh — modul `core/experiment.py` hanya menukar isi
`HARD_KEYS`/`SOFT_KEYS` pada level *instance* evaluator.

| Skenario | Yang dinaikkan | Pertanyaan yang dijawab |
|---|---|---|
| **Normal** | — | Bagaimana performa pada konfigurasi standar? |
| **Semua Wajib** | seluruh 7 soft | Apakah masalah ini masih punya solusi bila semua preferensi jadi kewajiban? |

Karena seluruh optimizer membaca klasifikasi lewat `self.eval`,
reklasifikasi otomatis berlaku pada seluruh algoritma yang tersedia
**tanpa satu baris pun perubahan di kelas optimizer**.

Pilihan **"Semua algoritma"** menjalankan keempatnya pada setiap skenario,
sehingga satu tabel dapat membandingkan algoritma dan skenario sekaligus.

### Cara membaca hasilnya

Menaikkan constraint menjadi hard **tidak** membuat algoritma bekerja
lebih keras — ia hanya mengubah cara solusi *dinilai*. Karena itu:

- Bila `understaffed` **turun drastis** setelah jadi wajib → kekurangan
  itu memang bisa diatasi, sebelumnya dibiarkan karena hanya preferensi
- Bila `understaffed` **tetap tinggi** → bukti bahwa jumlah personel
  memang kurang, bukan algoritmanya yang lemah
- Bila skenario *Semua Wajib* **infeasible** → membuktikan soft
  constraint tidak dapat dipenuhi semua sekaligus, sehingga pemisahan
  hard/soft bukan pelonggaran standar melainkan **syarat agar masalah
  ini punya jawaban**

Halaman menyusun interpretasinya sendiri berdasarkan angka yang benar-benar
keluar, sehingga dapat langsung dikutip ke laporan.

---

## 0.5 Benchmark & Tabel Laporan

```bash
python bench.py --runs 30 --ni 400 --personnel 50 --days 30
```

Menghasilkan di folder `hasil/`:

| Berkas | Isi |
|---|---|
| `tabel_3_2_fitness_per_run.csv` | Fitness tiap run + selisih & kategori |
| `tabel_3_3_metrik.csv` | Rekap: fitness, konvergensi, HC/SC violation, waktu |
| `tabel_3_4_wilcoxon.csv` | N, W+, W−, W, Z-score, p-value, kesimpulan |
| `convergence_curve.csv` | Kurva konvergensi rata-rata (siap diplot) |
| `hasil_lengkap.json` | Seluruh data mentah + Pareto front NSGA-II |

Uji Wilcoxon dihitung **manual mengikuti Langkah 1–7** proposal Bab 2.5
(termasuk penanganan *ties* dan rank rata-rata), lalu diverifikasi silang
dengan `scipy.stats.wilcoxon` bila tersedia.

Opsi berguna:
```bash
python bench.py --algos hsa,hsa_plus --runs 30    # ablation opsional
python bench.py --baseline hsa_plus               # baseline ablation opsional
python bench.py --verbose                         # tampilkan log tiap run
python bench.py --resume                          # lanjutkan yang terputus
```

### Melanjutkan benchmark yang terputus

Benchmark menyimpan seluruh hasil setelah setiap run lengkap selesai.
Jika proses berhenti, jalankan kembali **perintah yang sama** dengan
tambahan `--resume`:

```powershell
python bench.py --algos hsa,ga,nsga2,kma,vns `
  --baseline hsa --runs 30 --ni 400 --pop 20 `
  --personnel 80 --days 30 --category high --fitness paper `
  --out hasil_baru\utama --resume
```

Resume melanjutkan dari run lengkap terakhir, bukan dari algoritma yang
sedang berjalan ketika proses terputus. Parameter eksperimen harus sama;
program akan menolak mencampur hasil bila konfigurasi berubah. Status
selesai dapat diperiksa pada `hasil_lengkap.json`:

```json
{
  "completed_runs": 30,
  "planned_runs": 30,
  "complete": true
}
```

### Hasil disimpan setiap run

Benchmark penuh (30 run x 5 algoritma) dapat memakan belasan jam, karena
itu **seluruh berkas keluaran ditulis ulang setiap satu run selesai**.
Bila proses terhenti di tengah jalan, hasil yang sudah ada tetap dapat
dipakai:

```
[Run 8/30]  seed=49
   HSA      fitness=0.7153  hard=0   soft=68   konv@312   28.4s
   ...
   [tersimpan: 8/30 run -> hasil_konteks/]
```

`hasil_lengkap.json` mencatat status penyelesaiannya:

| Field | Arti |
|---|---|
| `completed_runs` | Jumlah run yang benar-benar selesai |
| `planned_runs` | Jumlah run yang direncanakan |
| `complete` | `true` bila seluruh run selesai |
| `calibration` | Skala Pmax yang dipakai (untuk reproduksi) |

**Melanjutkan yang terputus**: jalankan perintah yang sama dengan
tambahan `--resume`. Run yang sudah selesai tidak diulang.

```bash
python bench.py --runs 30 --ni 400 --personnel 80 --out hasil_konteks --resume
```

Resume hanya berlaku bila daftar algoritmanya sama persis; bila berbeda,
benchmark mulai dari awal agar hasil tidak tercampur.

---

## 0.4 Fungsi Fitness

### Rumus utama — Mahlous & Mahlous (2023)

Fungsi fitness mengikuti **Persamaan (1)** pada Mahlous & Mahlous (2023),
*Student timetabling genetic algorithm accounting for student preferences*,
PeerJ Computer Science 9:e1200:

```
F(x) = Σ(wᵢ × SCᵢ) − ( Σ(wᵢ × HCᵢ) )²
```

dengan `SCᵢ` = jumlah soft constraint ke-i yang **dipenuhi**, `HCᵢ` =
jumlah hard constraint ke-i yang **dilanggar**, dan `wᵢ` bobot masing-masing.

Pengkuadratan penalti hard menjamin — mengutip paper — *"no amount of
satisfied soft constraints can make up for the violation of even 1 hard
constraint"*. Konsekuensinya:

| Nilai fitness | Arti |
|---|---|
| **positif** | solusi **feasible** (semua hard terpenuhi) |
| **negatif** | solusi **infeasible** |

Contoh terukur pada 80 personel × 30 hari:

| TC_hard | TC_soft | fitness |
|---|---|---|
| 0 | 341 | **+1.832** |
| 9 | 334 | −323.052 |
| 119 | 614 | −59.134.990 |

### Adaptasi: pelanggaran → pemenuhan

Paper menghitung soft constraint yang **dipenuhi**, sedangkan sistem ini
mencatat yang **dilanggar**. Konversinya:

```
SC_dipenuhi = SC_maksimum − SC_dilanggar
```

`SC_maksimum` diturunkan dari struktur masalah, bukan dari sampling:

| Soft constraint | Maksimum |
|---|---|
| `understaffed` | n_hari × n_shift × n_sektor |
| `shift_imbalance` | n_shift |
| `workload_spread` | n_personel |
| `night_spread` | n_personel |
| `weekend_off` | n_personel × min_weekend_off |
| `isolated_off` | n_personel × (n_hari ÷ 2) |
| `leave_cluster` | n_hari |

Selisihnya tidak dipotong di nol, sehingga solusi yang sangat buruk tetap
dapat dibedakan satu sama lain.

Karena nilai tidak ternormalisasi (sesuai rumus aslinya), fitness hanya
sebanding **dalam satu konfigurasi dataset yang sama**.

### Mode alternatif

```bash
python bench.py --fitness paper    # default, sesuai Mahlous & Mahlous (2023)
python bench.py --fitness gated    # ternormalisasi [0,1]; feasible >= 0,5
python bench.py --fitness legacy   # rumus awal 1 - P/Pmax teoretis
```

---

### Rumus mode `gated`

Notasi: $v_k(S)$ = jumlah pelanggaran jenis $k$, $w_k$ = bobotnya.

```
TC_hard = Σ v_k        untuk k ∈ HARD    (hitungan mentah)
TC_soft = Σ v_k        untuk k ∈ SOFT
P_hard  = Σ v_k · w_k  untuk k ∈ HARD    (penalti berbobot)
P_soft  = Σ v_k · w_k  untuk k ∈ SOFT
```

**Mode `gated` (default)** memisahkan dua rentang yang tidak bertumpang:

```
            ⎧ 0,5 + 0,5 × (1 − P_soft / Pmax_soft)   bila TC_hard = 0
fitness(S) =⎨
            ⎩ 0,5 × (1 − P_hard / Pmax_hard)         bila TC_hard > 0
```

| Kondisi | Rentang fitness |
|---|---|
| Infeasible (`TC_hard > 0`) | `[0 , 0,5)` |
| Feasible (`TC_hard = 0`) | `[0,5 , 1]` |

Artinya **nilai fitness saja sudah menyatakan feasibility**: di bawah 0,5
berarti ada hard constraint yang dilanggar. Ini menegakkan *feasibility
rules* langsung pada skala fitness, bukan hanya pada kunci seleksi.

### Normalisasi terkalibrasi

`Pmax_hard` dan `Pmax_soft` **tidak** memakai skenario terburuk teoretis.
Keduanya dikalibrasi dari penalti tertinggi yang benar-benar teramati
pada sampel solusi acak (`calibrate_normalization()`), lalu diberi
kelonggaran 20%.

Kalibrasi dijalankan **sekali** dengan seed tetap, lalu **dibagikan ke
seluruh algoritma dan seluruh run**. Ini syarat mutlak: bila tiap
algoritma mengkalibrasi sendiri dari populasi awalnya, skalanya berbeda
dan nilai fitness tidak lagi dapat dibandingkan antar algoritma.

Dampaknya pada contoh 50 personel × 30 hari:

| | Lama (worst-case teoretis) | Baru (terkalibrasi) |
|---|---|---|
| Pmax | 148.500 | hard 10.872 · soft 2.335 |
| Roster 119 pelanggaran hard | **93,60%** | **14,63%** |
| Roster 62 pelanggaran hard | **96,12%** | **32,06%** |

Rumus lama membuat solusi ilegal terlihat hampir sempurna. Rumus baru
menyebar dan jujur.

### Mode `legacy`

Rumus lama tetap tersedia untuk mereproduksi hasil eksperimen terdahulu:

```bash
python bench.py --fitness legacy
```

```
fitness(S) = max(0, 1 − P / Pmax_teoretis)
Pmax_teoretis = (n × m × max_bobot_hard) + (m × |shift| × w_min_staffing)
```

### TC bukan fitness

Perlu ditegaskan: `TC` (hitungan mentah) dan `P` (penalti berbobot)
adalah dua besaran berbeda dengan kegunaan berbeda:

| Besaran | Dipakai untuk |
|---|---|
| `TC_hard`, `TC_soft` | **Seleksi**: `score = (TC_hard, TC_soft, −fitness)` |
| `P_hard`, `P_soft` | **Fitness**: pembilang pada rumus di atas |

Pada contoh nyata: `TC = 733` tetapi `P = 9.500,5` — berbeda jauh karena
tiap jenis constraint punya bobot sendiri (hard 30–90, soft 1–3).

---

## 0.6 Aturan Tambahan (Teks Bebas) dan KMA sebagai Algoritma Utama

**KMA adalah algoritma utama** untuk membuat roster di web (`DEFAULT_ALGORITHM`
di `app.py`). HSA, GA, NSGA-II, dan VNS tetap tersedia sebagai pembanding.

**Aturan tambahan** ditulis admin dengan bahasa bebas di panel *Aturan tambahan free text*:

1. Admin menulis aturan, mis. *"Setiap personel maksimal 2 kali dinas malam dalam seminggu"*.
2. Tombol **Proses aturan** memanggil Claude API (`core/rule_translator.py`)
   **sekali** untuk memetakan teks ke pola aturan terstruktur (`core/custom_rules.py`).
   Teks yang tidak cocok dengan pola apa pun atau ambigu ditolak beserta alasannya.
3. Admin memeriksa hasil terjemahan lalu **Simpan & Aktifkan**. Aturan disimpan di `rules.json`.
4. Saat optimasi, aturan aktif dicek oleh `ConstraintEvaluator` dengan Python murni
   (Claude tidak dipanggil selama optimasi), sehingga berlaku untuk KMA dan algoritma lain.

Pola yang didukung: `max_count`, `min_count`, `max_consecutive`, `forbidden_sequence`,
`forbid`, `require`, `staffing_min`, `staffing_max`, `fairness_spread`, `max_hours`.
Menambah pola baru: tambahkan di `TEMPLATES` dan `evaluate_rule()` pada `core/custom_rules.py`.

Konfigurasi `.env`: `ANTHROPIC_API_KEY` (wajib untuk menerjemahkan), `ANTHROPIC_MODEL`
(opsional, default `claude-sonnet-5-5`; bisa diganti `claude-opus-5-5` untuk aturan rumit), `RULES_FILE` (opsional).

`bench.py` dan halaman eksperimen **tidak** memakai aturan tambahan, sehingga hasil
benchmark penelitian tetap sebanding dengan hasil sebelumnya.

---

## 0.7 Akun Pengguna, Login, dan Lupa Password

Tampilan web memakai identitas **AILO Rostering** (logo dan favicon dari `static/img/`),
tema polos *cloud white*, dan ditujukan untuk penjadwalan shift kerja umum.

Web sekarang punya **landing page** (`/`), **login** (`/login`), dan **lupa password**
(`/forgot-password`). Halaman penjadwalan pindah ke **`/app`** dan hanya bisa dibuka setelah login.
Tidak ada pendaftaran mandiri: **akun dibuat oleh admin** di menu *Pengguna* (`/users`).

- **Admin pertama** dibuat otomatis dari `ADMIN_USERNAME` dan `ADMIN_PASSWORD` di `.env`
  saat aplikasi pertama kali jalan (hanya jika `users.json` belum berisi akun apa pun).
  Setelah itu password diubah lewat aplikasi, bukan lewat `.env`.
- **Peran**: *Admin* (kelola pengguna, aturan tambahan, konfigurasi, perbandingan) dan
  *Pengguna* (menyusun roster).
- Akun disimpan di `users.json` (password di-hash dengan Werkzeug). Lokasi bisa diubah
  dengan `USERS_FILE`. File ini tidak di-commit.
- Login dibatasi 5 kali gagal per 5 menit untuk setiap kombinasi akun dan alamat IP.

**Lupa password** punya dua jalur:

1. Jika SMTP diisi di `.env` dan pengguna punya email, link reset dikirim ke email.
2. Jika tidak, permintaan masuk ke menu *Pengguna*. Admin menekan **Buat link reset**,
   lalu mengirimkan link tersebut (mis. lewat WhatsApp).

Link reset berlaku 24 jam dan hanya bisa dipakai sekali. Respons halaman lupa password
selalu sama, sehingga tidak membocorkan username mana yang terdaftar.

Pengaturan SMTP (opsional): `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`,
`SMTP_FROM`, `SMTP_SSL`.

**Aturan bawaan** (18 aturan di `WEIGHT_SCHEMA`) dapat diatur admin di panel *Aturan bawaan*:

- Setiap aturan dapat **dinonaktifkan**. Aturan nonaktif dikeluarkan dari perhitungan
  pelanggaran dan fitness oleh semua algoritma (`ConstraintEvaluator(disabled_keys=...)`).
- **Sembunyikan dari pengguna**: pengguna biasa hanya melihat aturan tambahan free text,
  tanpa ringkasan dan pelanggaran aturan bawaan.
- Pengaturan disimpan di `builtin_rules.json` (lokasi bisa diubah dengan `BUILTIN_RULES_FILE`).
- `bench.py` dan halaman eksperimen tetap memakai seluruh aturan bawaan.

Font: aplikasi memakai font sistem, sehingga tampil dengan **SF Pro** di perangkat Apple
dan **Inter** di perangkat lain (SF Pro tidak boleh di-host di web menurut lisensi Apple).

---

## 1. Mengubah Constraint TANPA Menyentuh Kodingan

Seluruh definisi constraint hidup di **`core/config.py`** sebagai metadata,
lalu ditampilkan otomatis sebagai form di web. Nilai yang dipakai berasal
dari **pola kerja** yang dipilih (bagian 5).

**Dari web** (admin): panel kiri, **Pengaturan lanjutan**, **Nilai aturan**.
Perubahan di sini hanya berlaku untuk penyusunan kali itu. Untuk mengubah
secara permanen, ubah pola kerjanya lewat **Kelola pola kerja**.

**Menambah constraint baru**: cukup tambahkan satu entri di
`CONSTRAINT_SCHEMA` (`core/config.py`). Form web, validasi, dan atribut
`RosterConstraints` terbentuk sendiri, HTML tidak perlu diubah.

```python
dict(field='nama_field', label='Label di web', unit='jam',
     default=8, min=4, max=12, step=1, kind='hard',
     group='Nama Panel', ref='Penjelasan singkat'),
```

Nilai dari web selalu di-*clamp* ke rentang `min`–`max` di server
(`sanitize_constraints`), sehingga input tak wajar tidak bisa merusak model.

---

## 2. Hard Constraint (wajib nol)

Nilai bawaan berikut adalah batas umum manajemen kelelahan kerja shift.
Setiap pola kerja dapat menimpanya.

| Constraint | Bawaan |
|---|---|
| Durasi shift maksimal | mengikuti shift terpanjang pada pola |
| Durasi shift malam maksimal | 10 jam |
| Hari kerja berturut maksimal | 5 hari (pola 24 jam), 6 hari (lainnya) |
| Libur setelah blok kerja pendek / panjang | 48 / 60 jam |
| Jeda antar shift minimal | 11 jam |
| Jam kerja per minggu maksimal | 40 jam (pola 24 jam), 48 jam (lainnya) |
| Shift malam berturut maksimal | 2 kali |
| Istirahat setelah 1 / 2 shift malam | 30 / 54 jam |
| Rentang jam malam | 01.30 sampai 05.30 |
| Cuti / izin minimal berturut | 2 / 1 hari |
| Personel minimal per shift | 3 orang |
| Rotasi tugas aktif di dalam shift | **opsional, nonaktif bawaan** |

Rotasi tugas aktif hanya relevan untuk tim yang bergiliran mengisi posisi di
dalam satu shift. Admin dapat menyalakannya dari panel **Aturan bawaan**.

## 3. Soft Constraint (diminimalkan)

| Constraint | Bawaan |
|---|---|
| Target personel per shift | 4 orang (diatur per pola) |
| Max porsi satu jenis shift | 40 % |
| Max selisih jam kerja antar personel | 12 jam |
| Max selisih shift malam antar personel | 2 kali |
| Min libur akhir pekan per personel | 2 hari |
| Max libur terisolasi (1 hari) | 2 kali |
| Max personel cuti/izin per hari | 20 % |

---

## 4. Cuti & Izin Ditetapkan Sebelum Roster Dibuat

Tanggal **cuti, izin, diklat, dan sakit** dimasukkan pada kartu personel
*sebelum* optimisasi dijalankan. Hari-hari tersebut **dikunci**: algoritma
tidak pernah menimpanya, sehingga jadwal yang dihasilkan selalu menghormati
cuti yang sudah disetujui.

Web memvalidasi panjang blok sebelum job dikirim. Di sisi server
`repair_leave_blocks()` memanjangkan blok yang masih terlalu pendek.

Kode hari: `OFF` Libur · `LEAVE` Cuti · `PERMIT` Izin · `TRAINING` Diklat ·
`SICK` Sakit.

---

## 5. Pola Kerja

Pola kerja menentukan daftar shift (nama, jam mulai, jam selesai) dan nilai
aturan utama: durasi shift, hari kerja berturut, jam per minggu, jeda antar
shift, shift malam berturut, serta personel minimal dan target per shift.
Pola disimpan di `patterns.json` (lokasi dapat diubah lewat `PATTERNS_FILE`)
dan berlaku untuk semua pengguna.

Saat pertama jalan tersedia tiga pola umum: **3 shift 24 jam**, **2 shift**,
dan **1 shift harian**. Semuanya dapat diubah atau dihapus.

Admin membuat pola baru dari panel **Kelola pola kerja**:

- **Proses pola**: tulis penjelasan dengan kalimat biasa, misalnya
  *"Tim keamanan kerja 2 shift 12 jam, siang 07.00 sampai 19.00 dan malam
  19.00 sampai 07.00, minimal 2 orang per shift"*. Claude mengubahnya menjadi
  pola terstruktur, admin memeriksa di editor, lalu menyimpan.
- **Buat manual**: isi nama, shift, dan parameter langsung di editor.

Shift yang menyentuh rentang jam malam otomatis dihitung sebagai shift malam.
Parameter yang dikosongkan memakai nilai bawaan; durasi shift maksimal
otomatis mengikuti shift terpanjang agar pola tidak melanggar aturannya sendiri.

Personel dapat dikelompokkan per tim (`sector` pada API). Kebutuhan minimum
dihitung per tim per shift, dan filter tim di panel Personel muncul sendiri
bila ada lebih dari satu tim.

---

## 6. Algoritma HSA

Geem, Kim & Loganathan (2001). *A New Heuristic Optimization Algorithm:
Harmony Search.* Simulation, 76(2), 60–68.

HMS (ukuran memori) · HMCR (peluang ambil dari memori) ·
PAR (peluang pitch adjustment) · NI (jumlah improvisasi).

Penguatan agar pelanggaran hard mencapai nol:

1. **Seleksi leksikografis** `(hard, soft, −fitness)`: solusi dengan hard
   lebih sedikit **selalu** menang, berapa pun nilai soft-nya.
2. **Multi-start harmony memory**: HM diisi dari banyak seed berbeda.
3. **Adaptive HMCR/PAR**: eksplorasi di awal, eksploitasi di akhir.
4. **Local search terarah**: hanya menyentuh slot yang benar-benar melanggar.
5. **Zero-hard closer**: tahap akhir yang mengisi shift yang kekurangan
   personel sampai hard mencapai nol.
6. **Perturbasi & restart adaptif** saat stagnan; **elitism + re-injection**.
7. **`full_repair()`** dijalankan setelah setiap improvisasi.

### Dataset benchmark

`bench.py` memakai dataset sintetis penelitian yang tetap (profil 24 jam
5 shift, dua tim) agar hasil lama dapat direproduksi. Dataset itu terpisah
dari aplikasi dan tidak memengaruhi pola kerja di web.

---

## 7. REST API

| Endpoint | Fungsi |
|---|---|
| `GET /api/patterns` | Daftar pola kerja |
| `POST /api/patterns` · `PUT/DELETE /api/patterns/<id>` | Kelola pola (admin) |
| `POST /api/patterns/translate` | Pola dari kalimat biasa (admin) |
| `GET /api/constraints/schema` | Skema constraint, bobot, parameter pola |
| `GET /api/demo?pattern=<id>&days=30` | Data personel contoh |
| `POST /api/optimize` | Mulai job |
| `GET /api/job/<id>` | Status, progres, dan hasil |
| `GET /api/rosters` | Daftar bulan yang punya roster tersimpan |
| `GET /api/rosters/<YYYY-MM>?version=<id>` | Buka roster tersimpan bulan itu |
| `DELETE /api/rosters/<YYYY-MM>/<id>` | Hapus satu versi roster (admin) |

Contoh `POST /api/optimize`:
```json
{
  "pattern": "tiga-shift", "days": 30, "month": "2026-04",
  "personnel": [
    {"id":"P01","name":"Budi",
     "leave_days":[5,6,7],"permit_days":[15],
     "training_days":[],"sick_days":[]}
  ],
  "algorithm": "kma"
}
```

Admin juga boleh mengirim `constraints`, `weights`, dan `shifts` untuk
menimpa nilai pola pada job tersebut.

Setiap roster yang selesai otomatis disimpan ke bulan periodenya
(`month`). Satu bulan menyimpan 5 versi terakhir. Datanya ada di folder
`rosters/` (atur dengan `ROSTER_DIR`), atau di database bila
`DATABASE_URL` terisi. Di halaman Hasil roster, pemilih bulan dan tahun
membuka roster bulan itu kembali.

---

## Referensi
1. Geem, Kim & Loganathan (2001). Harmony Search. *Simulation*, 76(2).
2. Mahlous & Mahlous (2023), fungsi fitness rostering.
3. Suyanto, Ariyanto & Ariyanto (2022). Komodo Mlipir Algorithm. *Applied Soft Computing*, 114.
4. Deb et al. (2002). NSGA-II. *IEEE Trans. Evolutionary Computation*.
5. Mladenovic & Hansen (1997). Variable Neighborhood Search. *Computers & OR*.

## Penyimpanan data

Akun, aturan tambahan, pengaturan aturan bawaan, dan pola kerja disimpan lewat
`core/storage.py`. Bila `DATABASE_URL` terisi di `.env`, data masuk ke PostgreSQL
(mis. Neon) pada tabel `app_documents`, yang dibuat otomatis. Isi file JSON yang
sudah ada disalin sekali saat pertama dipakai. Bila kosong, data disimpan di file
JSON. Jalankan backend sebagai satu proses saja. Hasil roster tidak disimpan di database.
