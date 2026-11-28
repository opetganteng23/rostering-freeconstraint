"""
Peluncur server tanpa auto-reload.

MENGAPA BERKAS INI ADA
----------------------
`python app.py` menjalankan Flask dengan debug mode aktif, yang memantau
perubahan berkas dan me-restart server begitu ada berkas tersentuh.

Daftar job optimisasi disimpan di MEMORI, sehingga setiap restart
menghapus seluruh job yang sedang berjalan. Untuk eksperimen panjang -
misalnya membandingkan enam algoritma sekaligus - satu restart di tengah
jalan membuang seluruh pekerjaan yang sudah berjalan.

Peluncur ini mematikan auto-reload sehingga server kebal terhadap
perubahan berkas. Konsekuensinya: bila kode diubah, server harus
dihentikan dan dijalankan ulang secara manual.

PEMAKAIAN
---------
    python run_server.py                 # port 5000
    python run_server.py --port 8080
    python run_server.py --host 127.0.0.1

Gunakan `python app.py` bila sedang mengembangkan kode dan ingin
perubahan langsung terpakai tanpa restart manual.
"""

import argparse

from app import app


def main():
    ap = argparse.ArgumentParser(
        description='Jalankan server ATC Rostering tanpa auto-reload')
    ap.add_argument('--host', default='0.0.0.0',
                    help='alamat bind (default: 0.0.0.0, dapat diakses dari LAN)')
    ap.add_argument('--port', type=int, default=5000)
    args = ap.parse_args()

    sep = '=' * 68
    print("\n%s" % sep)
    print("  ATC ROSTERING SYSTEM - mode stabil (tanpa auto-reload)")
    print("  %s" % ('-' * 64))
    print("  Buka: http://127.0.0.1:%d" % args.port)
    print()
    print("  Server TIDAK akan restart meski berkas berubah, sehingga")
    print("  eksperimen panjang aman dari terputus di tengah jalan.")
    print()
    print("  Bila kode diubah, hentikan (Ctrl+C) lalu jalankan lagi.")
    print("%s\n" % sep)

    # threaded=True agar polling status job tetap dilayani sementara
    # optimisasi berjalan di thread latar.
    app.run(host=args.host, port=args.port, debug=False,
            use_reloader=False, threaded=True)


if __name__ == '__main__':
    main()
