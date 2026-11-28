# Deploy - ATC Rostering System

Aplikasi Flask. Tidak menulis apa pun ke disk saat berjalan.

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
sudo useradd --system --create-home --home-dir /opt/atc-rostering atc
```

## 2. Ambil kode

```bash
sudo -u atc git clone <URL-REPO-ANDA> /opt/atc-rostering
cd /opt/atc-rostering
```

## 3. Virtualenv dan dependensi

```bash
sudo -u atc python3 -m venv /opt/atc-rostering/venv
sudo -u atc /opt/atc-rostering/venv/bin/pip install -r requirements.txt
```

Uji cepat sebelum lanjut:

```bash
sudo -u atc /opt/atc-rostering/venv/bin/python -c "from app import app; print('OK')"
```

## 4. Jalankan sebagai service

Buat file `.env` di `/opt/atc-rostering` (file ini tidak boleh di-commit
ke GitHub) berdasarkan `.env.example`:

```bash
sudo -u atc cp /opt/atc-rostering/.env.example /opt/atc-rostering/.env
sudo -u atc nano /opt/atc-rostering/.env
```

Isi `ADMIN_USERNAME`, `ADMIN_PASSWORD`, serta `FLASK_SECRET_KEY` dengan
nilai milik Anda. Username dan password ini membuka menu
Perbandingan, Eksperimen, serta perubahan parameter dan bobot penalti.

```bash
sudo cp deploy/atc-rostering.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now atc-rostering
sudo systemctl status atc-rostering
```

Log: `sudo journalctl -u atc-rostering -f`

## 5. Reverse proxy

Ganti `CONTOH.DOMAIN.ANDA` di berkas konfigurasi dengan domain atau IP
VPS Anda, lalu:

```bash
sudo cp deploy/nginx-atc-rostering.conf /etc/nginx/sites-available/atc-rostering
sudo ln -s /etc/nginx/sites-available/atc-rostering /etc/nginx/sites-enabled/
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
cd /opt/atc-rostering
sudo -u atc git pull
sudo -u atc venv/bin/pip install -r requirements.txt
sudo systemctl restart atc-rostering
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
