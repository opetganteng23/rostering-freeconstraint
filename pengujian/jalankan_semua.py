"""
Jalankan seluruh pengujian yang tidak butuh API key, lalu buat laporan.

    python pengujian/jalankan_semua.py            # pengaturan baku (sekitar 1 sampai 2 jam)
    python pengujian/jalankan_semua.py --cepat    # versi singkat untuk mencoba (beberapa menit)

Uji 5 (teks bebas, butuh ANTHROPIC_API_KEY) dijalankan terpisah:
    python pengujian/uji_5_freetext.py
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def run(script, *args):
    cmd = [sys.executable, os.path.join(HERE, script)] + list(args)
    print('\n>>> ' + ' '.join(cmd), flush=True)
    subprocess.run(cmd, check=True)


def main():
    quick = '--cepat' in sys.argv
    if quick:
        run('uji_1_2_constraint.py', '--runs', '2', '--ni', '20')
        run('uji_3_perbandingan.py', '--runs', '5', '--ni', '20')
        run('uji_4_skalabilitas.py', '--sizes', '10,25,50', '--periods', '30', '--runs', '1', '--ni', '20')
    else:
        run('uji_1_2_constraint.py')
        run('uji_3_perbandingan.py')
        run('uji_4_skalabilitas.py')
    run('uji_6_blackbox.py')
    if os.path.exists(os.path.join(HERE, 'hasil', 'uji5_jawaban.json')):
        run('uji_5_freetext.py', '--rescore')
    run('buat_laporan.py')


if __name__ == '__main__':
    main()
