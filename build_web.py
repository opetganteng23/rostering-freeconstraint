"""
Membangun frontend statis untuk Vercel.

Halaman Jinja di templates/ dirender menjadi file HTML biasa di folder web/,
lalu folder static/ ikut disalin. Data pengguna dan semua proses penjadwalan
tetap diambil dari backend di PC lewat /api/... (diteruskan Vercel ke tunnel).

PEMAKAIAN
---------
    python build_web.py

Jalankan ulang setiap kali tampilan (templates/ atau static/) diubah, lalu
commit dan push folder web/ serta vercel.json. Vercel otomatis memperbarui situs.

Alamat backend publik dibaca dari ROSTER_API_ORIGIN di .env, misalnya
    ROSTER_API_ORIGIN=https://nama-pc.tailnet-anda.ts.net:8443
Bila kosong, alamat Tailscale PC ini dicari otomatis (port ROSTER_FUNNEL_PORT).
"""

import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, 'web')

# (template, file keluaran)
PAGES = [
    ('landing.html', 'index.html'),
    ('login.html', 'login.html'),
    ('forgot.html', 'forgot-password.html'),
    ('reset.html', 'reset-password.html'),
    ('index.html', 'app.html'),
    ('users.html', 'users.html'),
    ('eksperimen.html', 'eksperimen.html'),
]

# Path yang diteruskan Vercel ke backend di PC
PROXY_PATHS = ['/api/:path*', '/admin/:path*', '/logout']


def _env(name, default=''):
    return (os.environ.get(name) or default).strip()


def _tailscale_origin(port):
    exe = shutil.which('tailscale') or r'C:\Program Files\Tailscale\tailscale.exe'
    try:
        out = subprocess.run([exe, 'status', '--json'], capture_output=True,
                             text=True, timeout=10).stdout
        dns = (json.loads(out).get('Self') or {}).get('DNSName', '').rstrip('.')
    except Exception:
        return ''
    if not dns:
        return ''
    return 'https://%s%s' % (dns, '' if str(port) == '443' else ':%s' % port)


def api_origin():
    origin = _env('ROSTER_API_ORIGIN').rstrip('/')
    if origin:
        return origin
    return _tailscale_origin(_env('ROSTER_FUNNEL_PORT', '8443'))


def vercel_config(origin):
    rewrites = [{'source': p, 'destination': origin + p} for p in PROXY_PATHS]
    rewrites.append({'source': '/reset-password/:token', 'destination': '/reset-password.html'})
    return {
        'framework': None,
        'buildCommand': '',
        'installCommand': '',
        'outputDirectory': 'web',
        'cleanUrls': True,
        'trailingSlash': False,
        'rewrites': rewrites,
        'headers': [
            {'source': '/(.*)', 'headers': [
                {'key': 'X-Content-Type-Options', 'value': 'nosniff'},
                {'key': 'X-Frame-Options', 'value': 'DENY'},
                {'key': 'Referrer-Policy', 'value': 'strict-origin-when-cross-origin'},
                {'key': 'Strict-Transport-Security', 'value': 'max-age=15552000; includeSubDomains'},
            ]},
            {'source': '/static/(.*)', 'headers': [
                {'key': 'Cache-Control', 'value': 'no-cache'},
            ]},
        ],
    }


def build():
    from dotenv import load_dotenv
    load_dotenv(os.path.join(ROOT, '.env'))
    sys.path.insert(0, ROOT)
    from app import app

    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    os.makedirs(OUT)

    with app.test_request_context('/'):
        for tpl, name in PAGES:
            html = app.jinja_env.get_template(tpl).render()
            with open(os.path.join(OUT, name), 'w', encoding='utf-8', newline='\n') as f:
                f.write(html)
            print('  halaman  %-22s <- templates/%s' % (name, tpl))

    shutil.copytree(os.path.join(ROOT, 'static'), os.path.join(OUT, 'static'),
                    ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    ico = os.path.join(ROOT, 'static', 'favicon.ico')
    if os.path.exists(ico):
        shutil.copy(ico, os.path.join(OUT, 'favicon.ico'))
    print('  aset     static/ disalin')

    origin = api_origin()
    if origin:
        with open(os.path.join(ROOT, 'vercel.json'), 'w', encoding='utf-8', newline='\n') as f:
            json.dump(vercel_config(origin), f, indent=2)
            f.write('\n')
        print('  vercel   vercel.json -> backend %s' % origin)
    else:
        print('  vercel   vercel.json TIDAK diubah: isi ROSTER_API_ORIGIN di .env '
              '(alamat Tailscale tidak ditemukan)')

    print('\nSelesai. Commit dan push folder web/ serta vercel.json agar Vercel memperbarui situs.')


if __name__ == '__main__':
    build()
