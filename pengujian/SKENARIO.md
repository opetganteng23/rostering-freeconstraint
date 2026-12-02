# Skenario Pengujian AILO Rostering

Folder ini berisi skenario, skrip, dan hasil pengujian aplikasi. Semua skrip memakai jalur yang sama dengan aplikasi web: `_run_config`, `_build_personnel`, dan `_build_optimizer` di `app.py`, dengan fitness mode `gated` dan kalibrasi per job. Data aplikasi (pola, aturan, pengguna, arsip roster) diarahkan ke folder sementara dan `DATABASE_URL` diabaikan, jadi pengujian tidak mengubah data asli.

## Cara menjalankan

| Perintah | Isi |
|---|---|
| `python pengujian/jalankan_semua.py` | Uji 1, 2, 3, 4, dan 6, lalu membuat laporan (sekitar 1 sampai 2 jam) |
| `python pengujian/jalankan_semua.py --cepat` | Versi singkat untuk mencoba (beberapa menit) |
| `python pengujian/uji_5_freetext.py` | Uji 5, memanggil Claude API (butuh `ANTHROPIC_API_KEY` di `.env`) |
| `python pengujian/buat_laporan.py` | Membuat ulang Excel, PDF, dan kuesioner SUS dari file di `hasil/` |

Butuh paket: `openpyxl`, `reportlab`, `matplotlib`, dan `scipy` (opsional, untuk p-value yang lebih presisi). Pasang dengan `pip install openpyxl reportlab matplotlib scipy`.

Setiap skrip uji punya opsi seperti `--runs`, `--ni`, `--personnel`, dan `--days`. Lihat `--help`.

## Dataset

Personel dibangkitkan dengan seed tetap (`common.make_personnel`): sekitar 1 dari 6 orang cuti 3 hari berurutan, 1 dari 8 izin 1 hari, 1 dari 10 diklat 2 hari, dan 1 dari 12 sakit 1 hari. Tanggal ketidakhadiran tidak saling bertabrakan.

## Uji 1. Kepatuhan hard constraint

- **Tujuan:** memastikan roster mematuhi semua aturan wajib.
- **Skenario:** KMA pada tiga pola bawaan (3 shift 24 jam, 2 shift, 1 shift harian), 30 personel, 30 hari, 10 run per pola dengan seed berbeda.
- **Yang diukur:** jumlah pelanggaran hard per aturan, persentase roster valid (hard = 0), dan validasi silang independen:
  - tanggal cuti, izin, diklat, dan sakit tidak tertimpa shift,
  - jumlah personel setiap shift setiap hari memenuhi minimum,
  - jeda antara shift hari ini dan besok memenuhi batas.
- **Kriteria lulus:** 100% roster valid dan validasi silang 0 pelanggaran.
- **Skrip:** `uji_1_2_constraint.py`, hasil `hasil/uji1_2_per_run.csv`.

## Uji 2. Kualitas soft constraint

- **Tujuan:** menilai kualitas roster di luar aturan wajib.
- **Skenario:** run yang sama dengan Uji 1.
- **Yang diukur:**
  - fitness (0 sampai 1),
  - jumlah dan penalti pelanggaran soft per jenis,
  - simpangan baku dan indeks Gini total jam kerja serta jumlah shift malam per personel. Dihitung pada personel tanpa ketidakhadiran; Gini 0 berarti merata sempurna.
- **Preferensi:** aplikasi belum punya isian preferensi per orang. Preferensi diwakili aturan soft bawaan dan aturan tambahan admin, jadi "preferensi terpenuhi" dilaporkan sebagai jumlah run tanpa pelanggaran untuk tiap aturan soft.

## Uji 3. Perbandingan algoritma

- **Tujuan:** membandingkan KMA dengan HSA, GA, NSGA-II, dan VNS.
- **Skenario:** 30 run per algoritma, pola 3 shift 24 jam, 30 personel, 30 hari, 100 iterasi, populasi 20. Run ke-i memakai seed yang sama di semua algoritma, sehingga datanya berpasangan.
- **Yang diukur:** fitness rata-rata, terbaik, terburuk, dan simpangan baku; run valid; waktu; iterasi konvergen; kurva konvergensi.
- **Uji statistik:**
  - Friedman untuk kelima algoritma sekaligus,
  - Wilcoxon signed-rank KMA vs tiap pembanding, dengan koreksi Holm (alfa 0,05).
- **Catatan:** anggaran yang disamakan adalah jumlah iterasi, bukan jumlah evaluasi, mengikuti `bench.py`. Baca waktu komputasi bersama fitness.
- **Skrip:** `uji_3_perbandingan.py` dan `statistik.py`.

## Uji 4. Skalabilitas

- **Tujuan:** melihat pertumbuhan waktu dan kualitas terhadap ukuran masalah.
- **Skenario:** KMA, pola 3 shift 24 jam, 10, 25, 50, dan 100 personel x 30, 60, dan 90 hari, 3 run per kombinasi.
- **Catatan:** halaman web membatasi satu roster 7 sampai 31 hari. Periode 60 dan 90 hari memanggil mesin optimasi langsung.
- **Skrip:** `uji_4_skalabilitas.py`.

## Uji 5. Akurasi penerjemah teks bebas

- **Tujuan:** mengukur ketepatan Claude menerjemahkan aturan kalimat menjadi aturan terstruktur.
- **Dataset:** `dataset_freetext.json`, 40 kalimat berlabel:
  - 30 kalimat status ok, mencakup 10 template, hard dan soft, per personel, per tanggal, dan per hari,
  - 5 kalimat unsupported,
  - 5 kalimat ambiguous.
- **Penilaian:** sebuah kalimat dihitung tepat bila status dan semua field yang dilabeli cocok, yaitu template, jenis, kode, angka batas, periode, tanggal, hari, dan personel. Juga dilaporkan akurasi status, template, dan field.
- **Skrip:** `uji_5_freetext.py`. Jawaban API disimpan di `hasil/uji5_jawaban.json`; `--rescore` menilai ulang tanpa memanggil API.

## Uji 6. Black-box dan SUS

- **Black-box otomatis** (`uji_6_blackbox.py`): kasus uji lewat API untuk:
  - login dan hak akses,
  - pengguna,
  - pola kerja,
  - personel,
  - aturan bawaan dan tambahan, termasuk bukti roster mematuhi aturan tambahan,
  - penyusunan roster,
  - arsip bulanan.
- **Black-box manual:** kasus tampilan yang diisi saat uji di browser, tercantum di file hasil yang sama:
  - navigasi dan tampilan HP,
  - impor Excel,
  - filter dan panel detail,
  - unduh PPT/Excel,
  - teks bebas.
- **SUS:** `hasil/kuesioner_SUS.xlsx` berisi lembar kuesioner 10 pernyataan dan sheet rekap yang menghitung skor otomatis. Skor di atas 68 tergolong layak. Disarankan minimal 10 responden.

## File hasil

| File | Isi |
|---|---|
| `hasil/laporan_pengujian.pdf` | Laporan lengkap: skenario, tabel, grafik, pembacaan |
| `hasil/hasil_pengujian.xlsx` | Semua tabel, satu sheet per bagian |
| `hasil/*.csv` | Data per run tiap uji |
| `hasil/*_mentah.json` | Data mentah termasuk kurva konvergensi dan konfigurasi |
| `hasil/kuesioner_SUS.xlsx` | Kuesioner dan rekap SUS |
| `hasil/grafik/*.png` | Grafik yang dipakai di laporan |
