"""
Server backend untuk dipakai sehari-hari (mis. di belakang Vercel + Tailscale).

    python serve.py                     # 127.0.0.1:ROSTER_PORT (default 5000)
    python serve.py --port 5050

Memakai waitress bila terpasang (lebih tahan untuk banyak pengguna),
bila tidak, memakai server bawaan Flask tanpa auto-reload.
Bind ke 127.0.0.1 saja: akses publik lewat tunnel, bukan membuka port di PC.

Satu proses saja, karena daftar job optimisasi disimpan di memori.
"""

import argparse
import os

from app import app


def main():
    ap = argparse.ArgumentParser(description='Jalankan backend AILO Rostering')
    ap.add_argument('--host', default=os.environ.get('ROSTER_HOST', '127.0.0.1'))
    ap.add_argument('--port', type=int, default=int(os.environ.get('ROSTER_PORT', '5000')))
    args = ap.parse_args()
    print('AILO Rostering backend: http://%s:%d' % (args.host, args.port), flush=True)
    try:
        from waitress import serve
    except ImportError:
        print('waitress belum terpasang, memakai server bawaan Flask.', flush=True)
        app.run(host=args.host, port=args.port, debug=False, use_reloader=False, threaded=True)
        return
    serve(app, host=args.host, port=args.port, threads=8,
          channel_timeout=3600, ident='ailo-rostering')


if __name__ == '__main__':
    main()
