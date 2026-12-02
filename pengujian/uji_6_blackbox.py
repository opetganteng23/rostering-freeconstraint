"""
Uji 6a: black-box test per fitur lewat API aplikasi.

Setiap kasus uji mengirim permintaan ke aplikasi (Flask test client, tanpa
server sungguhan) dan membandingkan respons dengan hasil yang diharapkan,
tanpa melihat isi kode. Semua data ditulis ke folder sementara.

Fitur yang tidak bisa diuji lewat API (tampilan, unduh PPT/Excel di browser,
impor Excel di browser) dicantumkan sebagai kasus uji MANUAL di file hasil
agar diisi saat pengujian langsung di browser.

Pemakaian:
    python pengujian/uji_6_blackbox.py
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as U

A = U.A
CASES = []


def case(fitur, skenario, harapan):
    def deco(fn):
        CASES.append((fitur, skenario, harapan, fn))
        return fn
    return deco


def login(c, user=U.TEST_ADMIN[0], pw=U.TEST_ADMIN[1]):
    return c.post('/api/auth/login', json={'username': user, 'password': pw})


def wait_job(c, jid, limit=1800):
    t0 = time.time()
    while time.time() - t0 < limit:
        j = c.get('/api/job/' + jid).get_json()
        if j['status'] in ('done', 'completed', 'error'):
            return j
        time.sleep(0.5)
    return {'status': 'timeout'}


ctx = {}
anon = A.app.test_client()
adm = A.app.test_client()
usr = A.app.test_client()


# ---------------------------------------------------------------- akun
@case('Login', 'Login admin dengan username dan password benar', 'HTTP 200, data pengguna berperan admin')
def _():
    r = login(adm)
    return r.status_code == 200 and r.get_json()['user']['role'] == 'admin', 'HTTP %d' % r.status_code


@case('Login', 'Login dengan password salah', 'HTTP 401 dan pesan kesalahan')
def _():
    r = login(anon, U.TEST_ADMIN[0], 'salah-sekali')
    return r.status_code == 401 and 'salah' in r.get_json()['error'], 'HTTP %d: %s' % (r.status_code, r.get_json().get('error'))


@case('Login', 'Membuka API tanpa login', 'HTTP 401, diminta login')
def _():
    r = anon.get('/api/patterns')
    return r.status_code == 401, 'HTTP %d' % r.status_code


@case('Login', 'Membuka halaman /app tanpa login', 'Dialihkan ke halaman login')
def _():
    r = anon.get('/app')
    return r.status_code in (301, 302) and '/login' in r.headers.get('Location', ''), 'HTTP %d ke %s' % (r.status_code, r.headers.get('Location'))


@case('Halaman', 'Halaman landing, login, dan aplikasi dapat dibuka', 'HTTP 200 untuk /, /login, /app (setelah login)')
def _():
    codes = [anon.get('/').status_code, anon.get('/login').status_code, adm.get('/app').status_code]
    return codes == [200, 200, 200], str(codes)


# ---------------------------------------------------------------- pengguna
@case('Pengguna', 'Admin membuat akun pengguna biasa', 'HTTP 201, akun baru berperan user')
def _():
    r = adm.post('/api/users', json={'username': 'operator1', 'name': 'Operator Satu',
                                     'email': 'operator1@contoh.test', 'role': 'user',
                                     'password': 'Operator-12345'})
    ok = r.status_code == 201
    if ok:
        ctx['uid'] = r.get_json()['id']
    return ok, 'HTTP %d' % r.status_code


@case('Pengguna', 'Membuat akun dengan username yang sudah dipakai', 'HTTP 400, ditolak')
def _():
    r = adm.post('/api/users', json={'username': 'operator1', 'name': 'X', 'email': 'x@contoh.test',
                                     'role': 'user', 'password': 'Operator-12345'})
    return r.status_code == 400, 'HTTP %d: %s' % (r.status_code, r.get_json().get('error'))


@case('Hak akses', 'Pengguna biasa membuka daftar pengguna (khusus admin)', 'HTTP 403, ditolak')
def _():
    login(usr, 'operator1', 'Operator-12345')
    r = usr.get('/api/users')
    return r.status_code in (401, 403), 'HTTP %d' % r.status_code


@case('Hak akses', 'Pengguna biasa membuat pola kerja (khusus admin)', 'Ditolak')
def _():
    r = usr.post('/api/patterns', json={'name': 'X', 'shifts': [{'name': 'A', 'start': 8, 'end': 16}]})
    return r.status_code in (401, 403), 'HTTP %d' % r.status_code


# ---------------------------------------------------------------- pola kerja
@case('Pola kerja', 'Melihat daftar pola kerja bawaan', 'Tiga pola bawaan tersedia')
def _():
    ids = [p['id'] for p in adm.get('/api/patterns').get_json()['patterns']]
    return all(i in ids for i in ('tiga-shift', 'dua-shift', 'satu-shift')), ', '.join(ids)


@case('Pola kerja', 'Admin membuat pola kerja baru 4 shift', 'HTTP 201, pola tersimpan dengan 4 shift')
def _():
    r = adm.post('/api/patterns', json={'name': 'Uji 4 shift', 'description': 'uji', 'base': 'high',
                                        'shifts': [{'name': 'A', 'start': 0, 'end': 6}, {'name': 'B', 'start': 6, 'end': 12},
                                                   {'name': 'C', 'start': 12, 'end': 18}, {'name': 'D', 'start': 18, 'end': 24}],
                                        'params': {'min_per_shift': 2, 'target_per_shift': 3}})
    ok = r.status_code == 201 and len(r.get_json()['shifts']) == 4
    if r.status_code == 201:
        ctx['pid'] = r.get_json()['id']
    return ok, 'HTTP %d' % r.status_code


@case('Pola kerja', 'Membuat pola kerja tanpa shift', 'HTTP 400, ditolak dengan pesan')
def _():
    r = adm.post('/api/patterns', json={'name': 'Kosong', 'shifts': []})
    return r.status_code == 400, 'HTTP %d: %s' % (r.status_code, (r.get_json() or {}).get('error'))


@case('Pola kerja', 'Mengubah nama pola kerja', 'HTTP 200, nama berubah')
def _():
    r = adm.put('/api/patterns/' + ctx.get('pid', 'x'), json={'name': 'Uji 4 shift (ubah)', 'base': 'high',
                'shifts': [{'name': 'A', 'start': 0, 'end': 6}, {'name': 'B', 'start': 6, 'end': 12},
                           {'name': 'C', 'start': 12, 'end': 18}, {'name': 'D', 'start': 18, 'end': 24}]})
    return r.status_code == 200 and r.get_json()['name'].endswith('(ubah)'), 'HTTP %d' % r.status_code


@case('Pola kerja', 'Menghapus pola kerja buatan', 'HTTP 200, pola hilang dari daftar')
def _():
    r = adm.delete('/api/patterns/' + ctx.get('pid', 'x'))
    ids = [p['id'] for p in adm.get('/api/patterns').get_json()['patterns']]
    return r.status_code == 200 and ctx.get('pid') not in ids, 'HTTP %d' % r.status_code


# ---------------------------------------------------------------- personel
@case('Personel', 'Mengambil data personel contoh untuk pola 3 shift', 'Daftar personel terisi, ada yang cuti')
def _():
    d = adm.get('/api/demo?pattern=tiga-shift&n=30&days=30').get_json()
    ctx['pers'] = d['personnel']
    has_leave = any(p.get('leave_days') for p in d['personnel'])
    return len(d['personnel']) == 30 and has_leave, '%d personel' % len(d['personnel'])


# ---------------------------------------------------------------- aturan
@case('Aturan bawaan', 'Melihat daftar aturan bawaan', 'Aturan hard dan soft tampil')
def _():
    rules = adm.get('/api/builtin-rules').get_json()['rules']
    kinds = {r['kind'] for r in rules}
    return kinds == {'hard', 'soft'}, '%d aturan' % len(rules)


@case('Aturan bawaan', 'Menonaktifkan aturan soft "Libur akhir pekan" lalu mengaktifkan lagi', 'Status aktif berubah sesuai')
def _():
    r1 = adm.put('/api/builtin-rules', json={'disabled': ['weekend_off']}).get_json()
    off = [r for r in r1['rules'] if r['key'] == 'weekend_off'][0]['active'] is False
    r2 = adm.put('/api/builtin-rules', json={'disabled': []}).get_json()
    on = [r for r in r2['rules'] if r['key'] == 'weekend_off'][0]['active'] is True
    return off and on, 'nonaktif=%s, aktif lagi=%s' % (off, on)


@case('Aturan tambahan', 'Menyimpan aturan terstruktur "maks 4 shift malam per orang"', 'HTTP 201, aturan aktif tersimpan')
def _():
    r = adm.post('/api/rules', json={'text': 'Maksimal 4 shift malam per orang sebulan', 'active': True,
                                     'rules': [{'template': 'max_count', 'kind': 'hard', 'weight': 80,
                                                'codes': ['NIGHT'], 'max': 4}]})
    if r.status_code == 201:
        ctx['rid'] = r.get_json()['id']
    return r.status_code == 201, 'HTTP %d' % r.status_code


@case('Aturan tambahan', 'Menyimpan aturan dengan template yang tidak dikenal', 'HTTP 400, ditolak')
def _():
    r = adm.post('/api/rules', json={'text': 'aneh', 'rules': [{'template': 'tidak_ada', 'kind': 'hard'}]})
    return r.status_code == 400, 'HTTP %d: %s' % (r.status_code, (r.get_json() or {}).get('error'))


@case('Aturan teks bebas', 'Menerjemahkan teks kosong', 'Ditolak dengan pesan, aplikasi tidak error')
def _():
    r = adm.post('/api/rules/translate', json={'text': '', 'pattern': 'tiga-shift'})
    return r.status_code == 400 and r.get_json().get('error'), 'HTTP %d: %s' % (r.status_code, r.get_json().get('error'))


# ---------------------------------------------------------------- penyusunan roster
@case('Susun roster', 'Menyusun roster 30 personel, 30 hari, pola 3 shift, algoritma KMA (400 iterasi, bawaan aplikasi)', 'Job selesai, roster tanpa pelanggaran hard')
def _():
    r = adm.post('/api/optimize', json={'pattern': 'tiga-shift', 'days': 30, 'month': '2026-04',
                                        'personnel': ctx['pers'], 'algorithm': 'kma'})
    if r.status_code != 200:
        return False, 'HTTP %d: %s' % (r.status_code, r.get_json())
    j = wait_job(adm, r.get_json()['job_id'])
    ctx['job'] = j
    st = (j.get('result') or {}).get('stats') or {}
    return j['status'] == 'completed' and st.get('hard_violations') == 0, \
        'status %s, hard %s, soft %s' % (j['status'], st.get('hard_violations'), st.get('soft_violations'))


@case('Aturan tambahan', 'Roster mematuhi aturan tambahan "maks 4 shift malam per orang"', 'Tidak ada personel dengan lebih dari 4 shift malam')
def _():
    st = ((ctx.get('job') or {}).get('result') or {}).get('stats') or {}
    nights = [p['night_shifts'] for p in st.get('personnel_stats', [])]
    return bool(nights) and max(nights) <= 4, 'shift malam terbanyak = %s' % (max(nights) if nights else '-')


@case('Susun roster', 'Cuti, izin, diklat, dan sakit yang diinput tetap utuh di roster', 'Semua tanggal ketidakhadiran tercatat dengan kode yang sama')
def _():
    st = ((ctx.get('job') or {}).get('result') or {}).get('stats') or {}
    by = {p['id']: p['schedule'] for p in st.get('personnel_stats', [])}
    code = {'leave_days': 'LEAVE', 'permit_days': 'PERMIT', 'training_days': 'TRAINING', 'sick_days': 'SICK'}
    bad = 0
    for p in ctx['pers']:
        for k, cd in code.items():
            for d in p.get(k) or []:
                if by[p['id']][d - 1] != cd:
                    bad += 1
    return bad == 0 and bool(by), '%d tanggal tidak sesuai' % bad


@case('Susun roster', 'Menyusun roster dengan personel kurang dari kebutuhan minimal', 'HTTP 400 dengan pesan jumlah personel minimal')
def _():
    r = adm.post('/api/optimize', json={'pattern': 'tiga-shift', 'days': 30, 'personnel': ctx['pers'][:5]})
    return r.status_code == 400 and 'minimal' in r.get_json()['error'], 'HTTP %d: %s' % (r.status_code, r.get_json().get('error'))


@case('Susun roster', 'Memilih algoritma yang tidak dikenal', 'HTTP 400, ditolak')
def _():
    r = adm.post('/api/optimize', json={'pattern': 'tiga-shift', 'days': 30, 'personnel': ctx['pers'], 'algorithm': 'xyz'})
    return r.status_code == 400, 'HTTP %d' % r.status_code


@case('Susun roster', 'Pengguna biasa menyusun roster (pola 2 shift, algoritma GA)', 'Job selesai')
def _():
    d = usr.get('/api/demo?pattern=dua-shift&n=20&days=30').get_json()
    r = usr.post('/api/optimize', json={'pattern': 'dua-shift', 'days': 30, 'month': '2026-05',
                                        'personnel': d['personnel'], 'algorithm': 'ga'})
    if r.status_code != 200:
        return False, 'HTTP %d' % r.status_code
    j = wait_job(usr, r.get_json()['job_id'])
    return j['status'] == 'completed', 'status %s' % j['status']


# ---------------------------------------------------------------- arsip bulanan
@case('Arsip bulanan', 'Roster yang selesai tersimpan di bulannya', 'Bulan 2026-04 dan 2026-05 muncul di daftar arsip')
def _():
    months = [m['month'] for m in adm.get('/api/rosters').get_json()['months']]
    return '2026-04' in months and '2026-05' in months, ', '.join(months)


@case('Arsip bulanan', 'Membuka kembali roster bulan April', 'Roster dan data personel dikembalikan')
def _():
    r = adm.get('/api/rosters/2026-04')
    d = r.get_json()
    ctx['ver'] = d.get('result', {}).get('archive', {}).get('id')
    return r.status_code == 200 and len(d.get('personnel', [])) == 30, 'HTTP %d' % r.status_code


@case('Arsip bulanan', 'Membuka bulan yang belum punya roster', 'HTTP 404 dengan pesan')
def _():
    r = adm.get('/api/rosters/2025-01')
    return r.status_code == 404, 'HTTP %d' % r.status_code


@case('Arsip bulanan', 'Format bulan salah', 'HTTP 400')
def _():
    r = adm.get('/api/rosters/2026-13')
    return r.status_code == 400, 'HTTP %d' % r.status_code


@case('Arsip bulanan', 'Pengguna biasa menghapus versi roster (khusus admin)', 'Ditolak')
def _():
    r = usr.delete('/api/rosters/2026-04/' + str(ctx.get('ver')))
    return r.status_code in (401, 403), 'HTTP %d' % r.status_code


@case('Arsip bulanan', 'Admin menghapus versi roster', 'HTTP 200, bulan hilang dari daftar')
def _():
    r = adm.delete('/api/rosters/2026-04/' + str(ctx.get('ver')))
    months = [m['month'] for m in adm.get('/api/rosters').get_json()['months']]
    return r.status_code == 200 and '2026-04' not in months, 'HTTP %d' % r.status_code


# ---------------------------------------------------------------- logout
@case('Login', 'Logout lalu membuka API', 'Setelah logout API kembali HTTP 401')
def _():
    usr.post('/api/auth/logout')
    r = usr.get('/api/patterns')
    return r.status_code == 401, 'HTTP %d' % r.status_code


MANUAL = [
    ('Tampilan', 'Menu navigasi kiri berpindah halaman (Pola kerja, Personel, Aturan, Hasil roster, Laporan)', 'Halaman sesuai menu tampil tanpa memuat ulang'),
    ('Tampilan', 'Membuka aplikasi di layar HP', 'Menu menjadi laci, tabel roster bisa digeser'),
    ('Personel', 'Mengunduh template Excel personel', 'File .xlsx terunduh dengan kolom ID, Nama, Tim, Cuti, Izin, Diklat, Sakit'),
    ('Personel', 'Mengimpor personel dari file Excel yang sudah diisi', 'Personel dan tanggal cuti masuk ke tabel'),
    ('Personel', 'Mengimpor file Excel dengan format tanggal salah', 'Muncul pesan baris yang bermasalah'),
    ('Hasil roster', 'Memilih bulan lain lewat tombol sebelum/sesudah', 'Roster bulan itu tampil, atau keterangan belum ada roster'),
    ('Hasil roster', 'Mencentang/menghapus centang status (mis. Malam)', 'Sel status yang tidak dicentang menjadi redup'),
    ('Hasil roster', 'Mencari personel lewat nama/ID dan filter "hanya yang izin/cuti"', 'Hanya baris yang cocok yang tampil'),
    ('Hasil roster', 'Klik satu sel roster', 'Panel detail menampilkan jam shift dan cek aturan hari itu'),
    ('Hasil roster', 'Klik nama personel', 'Panel ringkasan bulanan personel tampil'),
    ('Laporan', 'Mengunduh executive summary PPT', 'File .pptx terunduh dan bisa dibuka'),
    ('Laporan', 'Mengunduh laporan Excel saat filter aktif', 'Excel memuat baris Filter dan hanya personel yang tersaring'),
    ('Aturan teks bebas', 'Menulis aturan dalam kalimat lalu menekan Terjemahkan (butuh API key)', 'Hasil terjemahan tampil untuk dikonfirmasi'),
    ('Pola kerja', 'Membuat pola kerja dari kalimat (butuh API key)', 'Pola terstruktur tampil untuk diperiksa sebelum disimpan'),
]


def main():
    rows = []
    for i, (fitur, sken, harap, fn) in enumerate(CASES, 1):
        t0 = time.time()
        try:
            ok, actual = fn()
        except Exception as e:
            ok, actual = False, 'Error: %s' % e
        rows.append({'ID': 'BB-%02d' % i, 'Fitur': fitur, 'Skenario': sken, 'Hasil yang diharapkan': harap,
                     'Hasil aktual': actual, 'Status': 'Lulus' if ok else 'Gagal',
                     'Cara uji': 'Otomatis (API)', 'Detik': round(time.time() - t0, 2)})
        print('%-6s %-6s %-18s %s | %s' % (rows[-1]['ID'], rows[-1]['Status'], fitur, sken, actual))
    for j, (fitur, sken, harap) in enumerate(MANUAL, 1):
        rows.append({'ID': 'BM-%02d' % j, 'Fitur': fitur, 'Skenario': sken, 'Hasil yang diharapkan': harap,
                     'Hasil aktual': '', 'Status': 'Belum diuji', 'Cara uji': 'Manual (browser)', 'Detik': ''})
    U.write_csv(os.path.join(U.OUT_DIR, 'uji6_blackbox.csv'), rows)
    auto = [r for r in rows if r['Cara uji'].startswith('Otomatis')]
    print('Lulus %d dari %d kasus otomatis' % (sum(r['Status'] == 'Lulus' for r in auto), len(auto)))


if __name__ == '__main__':
    main()
