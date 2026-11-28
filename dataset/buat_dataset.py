"""
Membuat dataset uji berisi 100 personel fiktif untuk periode Desember 2026.

    python dataset/buat_dataset.py

Keluaran (di folder dataset/):
  personel_100.json   dimuat lewat tombol "Impor dataset" di aplikasi
  personel_100.csv    daftar personel beserta cuti, izin, diklat, sakit
  jadwal_acak.csv     jadwal acak per hari, TIDAK dijamin mematuhi aturan kerja
"""

import csv
import json
import os
import random

JUMLAH = 100
HARI = 31
BULAN = '2026-12'
SEED = 2026

DEPAN = ['Adi', 'Agus', 'Ahmad', 'Ani', 'Arif', 'Ayu', 'Bagus', 'Bella', 'Budi', 'Candra',
         'Citra', 'Dedi', 'Dewi', 'Dian', 'Eka', 'Eko', 'Fajar', 'Fitri', 'Galih', 'Gita',
         'Hadi', 'Hana', 'Indah', 'Irwan', 'Joko', 'Kartika', 'Lestari', 'Lukman', 'Maya', 'Mega',
         'Nanda', 'Novi', 'Putra', 'Putri', 'Rahmat', 'Rina', 'Sari', 'Surya', 'Taufik', 'Wulan']
BELAKANG = ['Santoso', 'Rahayu', 'Prasetyo', 'Handayani', 'Wibowo', 'Pertiwi', 'Kusuma',
            'Susilo', 'Hakim', 'Nugroho', 'Wijaya', 'Firmansyah', 'Hidayat', 'Atmaja',
            'Effendi', 'Marlina', 'Saputra', 'Anggraini', 'Setiawan', 'Maharani',
            'Purnomo', 'Utami', 'Gunawan', 'Permata', 'Ramadhan']

SHIFT = ['Pagi', 'Siang', 'Malam', 'Libur']
BOBOT = [27, 27, 18, 28]


def blok(rnd, peluang, minimum, maksimum, terpakai):
    """Satu rentang hari berurutan yang tidak bentrok, atau daftar kosong."""
    if rnd.random() >= peluang:
        return []
    panjang = rnd.randint(minimum, maksimum)
    awal = rnd.randint(1, HARI - panjang + 1)
    hari = list(range(awal, awal + panjang))
    if terpakai.intersection(hari):
        return []
    terpakai.update(hari)
    return hari


def main():
    rnd = random.Random(SEED)
    folder = os.path.dirname(os.path.abspath(__file__))
    nama = rnd.sample(['%s %s' % (d, b) for d in DEPAN for b in BELAKANG], JUMLAH)

    personel = []
    for i, n in enumerate(nama, 1):
        terpakai = set()
        personel.append({
            'id': 'P%03d' % i,
            'name': n,
            'leave_days': blok(rnd, 0.35, 2, 5, terpakai),
            'permit_days': blok(rnd, 0.15, 1, 1, terpakai),
            'training_days': blok(rnd, 0.12, 2, 3, terpakai),
            'sick_days': blok(rnd, 0.08, 1, 2, terpakai),
        })

    with open(os.path.join(folder, 'personel_100.json'), 'w', encoding='utf-8', newline='\n') as f:
        json.dump({'days': HARI, 'month': BULAN, 'personnel': personel}, f, indent=1)

    kolom = [('leave_days', 'Cuti'), ('permit_days', 'Izin'),
             ('training_days', 'Diklat'), ('sick_days', 'Sakit')]
    with open(os.path.join(folder, 'personel_100.csv'), 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(['ID', 'Nama'] + [judul for _, judul in kolom])
        for p in personel:
            w.writerow([p['id'], p['name']] +
                       [' '.join(map(str, p[k])) for k, _ in kolom])

    with open(os.path.join(folder, 'jadwal_acak.csv'), 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(['ID', 'Nama'] + ['%s-%02d' % (BULAN, d) for d in range(1, HARI + 1)])
        for p in personel:
            baris = []
            for d in range(1, HARI + 1):
                tetap = next((judul for k, judul in kolom if d in p[k]), None)
                baris.append(tetap or rnd.choices(SHIFT, BOBOT)[0])
            w.writerow([p['id'], p['name']] + baris)

    print('%d personel, %d hari -> %s' % (len(personel), HARI, folder))


if __name__ == '__main__':
    main()
