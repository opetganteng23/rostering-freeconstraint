# Deploy - AILO Rostering

Aplikasi Flask. Akun, pola kerja, dan aturan disimpan sebagai file JSON di folder aplikasi (users.json, patterns.json, rules.json, builtin_rules.json); ikutkan file ini saat membuat cadangan.

## Jalankan lokal

```bash
pip install -r requirements.txt
python run_server.py --port 5000      # mode stabil, tanpa auto-reload
```

`python app.py` juga bisa, tetapi auto-reload-nya menghapus job yang
sedang berjalan setiap kali berkas tersentuh. Jangan dipakai untuk demo.

---

# Deploy ke VPS (Biznet Gio Neo Lite)

Kebutuhan sumber daya terukur:

| Komponen            | Konsumsi |
|---------------------|----------|
| App idle (RAM)      | ~210 MB |

Jalan nyaman di **1 vCPU / 1 GB RAM**. Bila paket Anda 512 MB, lihat
bagian *Bila RAM 512 MB* di bawah.

## 1. Siapkan sistem

```bash
sudo apt update && sudo apt install -y python3-venv python3-pip nginx git
sudo useradd --system --create-home --home-dir /opt/ailo-rostering ailo
```

## 2. Ambil kode

```bash
sudo -u ailo git clone <URL-REPO-ANDA> /opt/ailo-rostering
cd /opt/ailo-rostering
```

## 3. Virtualenv dan dependensi

```bash
sudo -u ailo python3 -m venv /opt/ailo-rostering/venv
sudo -u ailo /opt/ailo-rostering/venv/bin/pip install -r requirements.txt
```

Uji cepat sebelum lanjut:

```bash
sudo -u ailo /opt/ailo-rostering/venv/bin/python -c "from app import app; print('OK')"
```

## 4. Jalankan sebagai service

Buat file `.env` di `/opt/ailo-rostering` (file ini tidak boleh di-commit
ke GitHub) berdasarkan `.env.example`:

```bash
sudo -u ailo cp /opt/ailo-rostering/.env.example /opt/ailo-rostering/.env
sudo -u ailo nano /opt/ailo-rostering/.env
```

Isi `ADMIN_USERNAME`, `ADMIN_PASSWORD`, serta `FLASK_SECRET_KEY` dengan
nilai milik Anda. Username dan password ini membuka menu
Perbandingan, Eksperimen, serta perubahan parameter dan bobot penalti.

```bash
sudo cp deploy/ailo-rostering.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now ailo-rostering
sudo systemctl status ailo-rostering
```

Log: `sudo journalctl -u ailo-rostering -f`

## 5. Reverse proxy

Ganti `CONTOH.DOMAIN.ANDA` di berkas konfigurasi dengan domain atau IP
VPS Anda, lalu:

```bash
sudo cp deploy/nginx-ailo-rostering.conf /etc/nginx/sites-available/ailo-rostering
sudo ln -s /etc/nginx/sites-available/ailo-rostering /etc/nginx/sites-enabled/
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t && sudo systemctl reload nginx
```

Timeout proxy sengaja disetel 3600 detik. Dengan default Nginx (60
detik) koneksi terputus di tengah job dan pengguna melihat 504 meski
job sebenarnya masih berjalan.

## 6. Firewall

```bash
sudo ufw allow OpenSSH
sudo ufw allow 'Nginx Full'
sudo ufw enable
```

Gunicorn sengaja bind ke `127.0.0.1:8000`, bukan `0.0.0.0`, sehingga
hanya bisa dicapai lewat Nginx. Jangan membuka port 8000 di firewall.

## 7. HTTPS (bila punya domain)

```bash
sudo apt install -y certbot python3-certbot-nginx
sudo certbot --nginx -d domain-anda.com
```

Certbot menyunting blok server di atas dan memasang perpanjangan
otomatis. Lewati langkah ini bila hanya memakai IP.

## Memperbarui aplikasi

```bash
cd /opt/ailo-rostering
sudo -u ailo git pull
sudo -u ailo venv/bin/pip install -r requirements.txt
sudo systemctl restart ailo-rostering
```

Restart menghapus seluruh job yang sedang berjalan - lihat CATATAN SKALA.

---

## Bila RAM 512 MB

Jika proses instalasi atau benchmark kehabisan memori, tambahkan swap
1 GB lebih dulu:

```bash
sudo fallocate -l 1G /swapfile
sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

App idle memakai ~210 MB, jadi setelah terpasang ia tetap muat; swap
terutama dibutuhkan saat instalasi dan saat job besar berjalan.

---

## CATATAN SKALA - penting

Daftar job disimpan di memori proses (`jobs` di `app.py:58`), bukan di
database. Tiga konsekuensinya:

1. **Harus satu worker.** Unit systemd memakai `--workers 1`. Dengan
   lebih dari satu worker, permintaan status bisa mendarat di proses
   yang tidak memegang job tersebut, sehingga job seolah hilang.
   Konkurensi ditangani `--threads 8`.

2. **Restart menghapus semua job.** `systemctl restart` di tengah
   eksperimen membuang pekerjaan yang sedang berjalan.

3. **Job tidak dibatasi.** Siapa pun yang membuka URL dapat memicu
   optimisasi berjam-jam. Untuk URL publik, pertimbangkan menambahkan
   autentikasi sederhana atau membatasi `ni`/`personnel` dari sisi
   server sebelum disebarluaskan.

Bila kelak perlu banyak pengguna sekaligus, job harus dipindahkan ke
penyimpanan eksternal (Redis/database) dan dijalankan oleh worker
terpisah. Untuk demo dan pemakaian terbatas, konfigurasi sekarang cukup.

## Catatan CPU

Unit systemd menyetel `OMP_NUM_THREADS=2` agar NumPy tidak membuka thread
berlebihan pada VPS 1-2 vCPU.

---

# Vercel + backend di PC

Frontend (halaman) dilayani Vercel, backend Python berjalan di PC Anda.
Vercel meneruskan `/api/...`, `/admin/...`, dan `/logout` ke PC lewat
Tailscale Funnel. Data akun, aturan, dan job tetap di PC, jadi tidak
perlu database (Neon tidak dibutuhkan).

```
Pengguna -> https://nama-proyek.vercel.app  (halaman statis, folder web/)
              |  /api/*  (rewrite vercel.json)
              v
           https://nama-pc.ts.net:8443  (Tailscale Funnel)
              v
           127.0.0.1:5000  (serve.py di PC)
```

## Sekali saja

1. Salin `.env.example` menjadi `.env` bila belum ada, lalu isi:
   `ROSTER_PORT`, `ROSTER_TUNNEL=tailscale`, `ROSTER_FUNNEL_PORT=8443`,
   `ROSTER_API_ORIGIN` (alamat Tailscale PC + `:8443`) dan
   `ROSTER_PUBLIC_URL` (alamat Vercel, diisi setelah langkah 3).
2. Klik dua kali `Operasional\Nyalakan-AILO.bat`. Skrip menyiapkan `.venv`,
   memasang dependensi, menyalakan backend, dan membuka funnel di port 8443.
3. Di Vercel: Add New Project, pilih repository ini, Framework Preset
   **Other**, biarkan Build Command kosong. Vercel membaca `vercel.json`
   (outputDirectory `web`). `.vercelignore` memastikan hanya `web/` dan
   `vercel.json` yang diunggah, jadi kode Python tidak ikut terdeteksi.
4. Klik `Operasional\Aktifkan-Otomatis.bat` (jendela izin Administrator akan
   muncul, pilih Yes). Setelah itu AILO menyala sendiri saat Windows menyala,
   **tanpa perlu login**, dan dipantau tiap 2 menit. Tidur/hibernasi saat
   tersambung listrik dimatikan oleh skrip yang sama.

## Tombol di folder Operasional

| Tombol | Fungsi |
|---|---|
| Nyalakan-AILO.bat | Menyalakan backend + funnel, lalu menampilkan status |
| Matikan-AILO.bat | Mematikan backend dan funnel port 8443 saja |
| Status-AILO.bat | Cek backend, funnel, API publik, situs Vercel, kunci free text, mulai otomatis |
| Buka-Aplikasi.bat | Membuka situs Vercel (atau alamat lokal) |
| Perbarui-Frontend.bat | Membangun ulang `web/` dan `vercel.json` setelah tampilan diubah |
| Aktifkan-Otomatis.bat / Batalkan-Otomatis.bat | Memasang / menghapus dua tugas Windows: penyalaan saat boot dan pemantau 2 menit (minta izin Administrator sendiri) |

## Setelah mengubah tampilan

Jalankan `Perbarui-Frontend.bat` (atau `python build_web.py`), lalu commit
dan push folder `web/` beserta `vercel.json`. Perubahan kode backend cukup
dengan Matikan lalu Nyalakan.

## Menyala sendiri dan dipantau (tanpa login)

`Aktifkan-Otomatis.bat` memasang dua tugas Windows atas akun Anda
(jenis S4U: berjalan tanpa login dan tanpa menyimpan password):

- **Nyalakan layanan**: 60 detik setelah Windows menyala, menjalankan
  `start.ps1` (backend + funnel).
- **Pemantau**: tiap 2 menit menjalankan `pemantau.ps1`.
  - Backend lokal mati: dinyalakan lagi.
  - Backend sehat tetapi alamat publik (`ROSTER_API_ORIGIN/api/health`) gagal
    dua kali dan internet ada: funnel **port 8443 saja** dimatikan lalu
    dinyalakan lagi. Funnel proyek lain tidak disentuh.
  - Internet putus atau Tailscale terputus: hanya dicatat, tidak ada yang
    diubah.
  - Semua tindakan tercatat di `logs\pemantau.log` (berputar tiap 1 MB);
    hasil penyalaan di `logs\start.log`.

Skrip yang sama juga membuat layanan Tailscale bertipe Automatic dan
mengaktifkan mode unattended (`tailscale set --unattended`) agar Tailscale
tetap tersambung tanpa ada yang login.

Yang tidak bisa diatasi skrip:

- PC harus menyala sendiri saat listrik kembali: atur di BIOS
  **Restore on AC Power Loss = Power On**.
- Setelah listrik padam berulang, Windows kadang menampilkan layar
  "Automatic Repair"; pilih Continue.
- Wi-Fi harus tersimpan sebagai profil semua pengguna dan "Connect
  automatically", atau pakai kabel LAN.
- Bila Windows memakai login PIN/Windows Hello tanpa password, tugas S4U tetap
  berjalan karena tidak memakai password.

## Catatan

- Bila PC mati atau backend berhenti, situs tetap terbuka tetapi menampilkan
  pesan "Server penjadwalan sedang tidak aktif".
- Funnel AILO memakai port 8443 agar tidak bentrok dengan proyek lain yang
  memakai 443. Perintah `tailscale funnel reset` (misalnya dari skrip
  Matikan proyek lain) mematikan semua funnel termasuk milik AILO; cukup
  klik Nyalakan-AILO.bat lagi.
