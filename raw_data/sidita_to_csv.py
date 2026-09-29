#!/usr/bin/env python3
"""
Ekstrak data destinasi wisata dari halaman peta SIDITA (Leaflet) ke CSV.

Kolom output:
    Nama Destinasi, Latitude, Longitude, Type, Catatan Kualitas Data

Cara pakai:
    1. Simpan halaman https://sidita.disbudpar.jatimprov.go.id/destinasi
       (klik kanan > Save as, atau Ctrl+S) sebagai sidita.html
    2. python sidita_to_csv.py sidita.html destinasi_sidita.csv

    Atau langsung dari URL:
    python sidita_to_csv.py https://sidita.disbudpar.jatimprov.go.id/destinasi destinasi_sidita.csv

Catatan: kolom Type diturunkan dari warna ikon marker (BUKAN label resmi):
    greenIcon  -> Wisata Alam
    redIcon    -> Wisata Budaya
    violetIcon -> Wisata Buatan
    (tanpa ikon / ikon default biru) -> Desa Wisata
Verifikasi dulu dengan filter "Jenis Destinasi" di situs aslinya.
"""

import csv
import html
import re
import sys
import urllib.request
from collections import defaultdict

# ----------------------------------------------------------------------------
# Konfigurasi
# ----------------------------------------------------------------------------
ICON_TO_TYPE = {
    "greenIcon": "Wisata Alam",
    "redIcon": "Wisata Budaya",
    "violetIcon": "Wisata Buatan",
    None: "Desa Wisata",
}

# Kotak kasar wilayah Jawa Timur (termasuk Pulau Bawean & Madura)
LAT_MIN, LAT_MAX = -9.0, -5.5
LNG_MIN, LNG_MAX = 110.5, 116.0

# 38 wilayah Jawa Timur (nama dasar, tanpa "Kabupaten"/"Kota")
WILAYAH = [
    "Bangkalan", "Banyuwangi", "Blitar", "Bojonegoro", "Bondowoso", "Gresik",
    "Jember", "Jombang", "Kediri", "Lamongan", "Lumajang", "Madiun", "Magetan",
    "Malang", "Mojokerto", "Nganjuk", "Ngawi", "Pacitan", "Pamekasan",
    "Pasuruan", "Ponorogo", "Probolinggo", "Sampang", "Sidoarjo", "Situbondo",
    "Sumenep", "Trenggalek", "Tuban", "Tulungagung", "Batu", "Surabaya",
]

KATA_MENCURIGAKAN = ["sumatera", "sulawesi", "kalimantan", "jawa barat", "jawa tengah"]

MARKER_RE = re.compile(
    r'L\.marker\(\s*\[\s*([-\d.]+)\s*,\s*([-\d.]+)\s*\]\s*'
    r'(?:,\s*\{\s*icon:\s*(\w+)\s*\})?\s*\)\.addTo\(map\);\s*'
    r'marker\.bindPopup\(\s*"((?:[^"\\]|\\.)*)"(.*?)\);',
    re.S,
)


# ----------------------------------------------------------------------------
# Fungsi bantu
# ----------------------------------------------------------------------------
def baca_sumber(sumber):
    if sumber.startswith("http"):
        req = urllib.request.Request(sumber, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.read().decode("utf-8", errors="replace")
    with open(sumber, encoding="utf-8", errors="replace") as f:
        return f.read()


def hapus_komentar_js(teks):
    """Buang baris yang diawali // agar marker yang di-comment tidak ikut terbaca."""
    return "\n".join(b for b in teks.splitlines() if not b.lstrip().startswith("//"))


def unescape_penuh(teks):
    """Unescape entitas HTML berulang (mis. &amp;amp;#039;) sampai stabil."""
    sebelum = None
    while sebelum != teks:
        sebelum = teks
        teks = html.unescape(teks)
    return teks


def bersihkan_js_string(s):
    s = s.replace('\\"', '"').replace("\\r\\n", " ").replace("\\n", " ").replace("\\/", "/")
    return s


def rapikan(teks):
    return re.sub(r"\s+", " ", teks).strip()


def normal(nama):
    return re.sub(r"[^a-z0-9]", "", nama.lower())


def label_wilayah(alamat):
    """Nama wilayah di akhir teks alamat (label yang ditempel SIDITA)."""
    a = alamat.lower().rstrip(" .,")
    terbaik = None
    for w in WILAYAH:
        if a.endswith(w.lower()):
            if terbaik is None or len(w) > len(terbaik):
                terbaik = w
    return terbaik


def wilayah_disebut(alamat):
    """Wilayah yang disebut eksplisit sebagai 'Kabupaten X' / 'Kota X' / 'Kab. X'."""
    hasil = set()
    for w in WILAYAH:
        if re.search(r"\b(kabupaten|kab\.?|kota|city|regency)\s+" + re.escape(w) + r"\b",
                     alamat, re.I):
            hasil.add(w)
    return hasil


# ----------------------------------------------------------------------------
# Ekstraksi
# ----------------------------------------------------------------------------
def ekstrak(teks_html):
    teks = hapus_komentar_js(teks_html)
    rows = []
    for m in MARKER_RE.finditer(teks):
        lat_s, lng_s, icon, popup, sisa = m.groups()
        popup = bersihkan_js_string(popup)

        h6 = re.search(r"<h6[^>]*>(.*?)</h6>", popup, re.S)
        nama_raw = h6.group(1) if h6 else ""
        alamat_raw = re.split(r"<hr[^>]*>", popup, maxsplit=1)[-1] if "<hr" in popup else ""
        alamat_raw = re.sub(r"<[^>]+>", " ", alamat_raw)

        idm = re.search(r"/detail/([0-9a-f]+)(-\d+)?", sisa)
        rows.append({
            "nama_raw": nama_raw,
            "nama": rapikan(unescape_penuh(re.sub(r"<[^>]+>", "", nama_raw))),
            "alamat": rapikan(unescape_penuh(alamat_raw)),
            "lat_s": lat_s,
            "lng_s": lng_s,
            "icon": icon,
            "type": ICON_TO_TYPE.get(icon, f"Tidak diketahui ({icon})"),
            "id_base": idm.group(1) if idm else None,
        })
    return rows


# ----------------------------------------------------------------------------
# Pemeriksaan kualitas data
# ----------------------------------------------------------------------------
def cek_kualitas(rows):
    catatan = [[] for _ in rows]
    baris = lambda i: i + 2  # nomor baris di spreadsheet (baris 1 = header)

    by_id = defaultdict(list)
    by_nama = defaultdict(list)
    by_koord = defaultdict(list)

    for i, r in enumerate(rows):
        if r["id_base"]:
            by_id[r["id_base"]].append(i)
        by_nama[normal(r["nama"])].append(i)
        by_koord[(r["lat_s"], r["lng_s"])].append(i)

    for i, r in enumerate(rows):
        c = catatan[i]

        # --- nama ---
        if not r["nama"]:
            c.append("Nama kosong")
        elif len(r["nama"]) <= 4:
            c.append("Nama sangat pendek, cek manual")
        if "&" in r["nama_raw"]:
            c.append("Nama mengandung entitas HTML (sudah dibersihkan)")

        # --- koordinat ---
        try:
            lat, lng = float(r["lat_s"]), float(r["lng_s"])
        except ValueError:
            c.append("Koordinat bukan angka")
            lat = lng = None

        if lat is not None:
            if abs(lat) > 90 or abs(lng) > 180:
                c.append("Koordinat di luar rentang lat/long (kemungkinan format UTM)")
            elif LAT_MIN <= lng <= LAT_MAX and LNG_MIN <= lat <= LNG_MAX:
                c.append("Latitude dan longitude kemungkinan tertukar")
            elif lat > 0 and LNG_MIN <= lng <= LNG_MAX:
                c.append("Latitude positif (kemungkinan tanda minus hilang)")
            elif not (LAT_MIN <= lat <= LAT_MAX and LNG_MIN <= lng <= LNG_MAX):
                c.append("Koordinat di luar wilayah Jawa Timur")

        # --- alamat / wilayah ---
        label = label_wilayah(r["alamat"])
        disebut = wilayah_disebut(r["alamat"])
        if label and disebut and label not in disebut:
            c.append(f"Wilayah di alamat ({', '.join(sorted(disebut))}) "
                     f"berbeda dengan label wilayah ({label})")
        for k in KATA_MENCURIGAKAN:
            if k in r["alamat"].lower():
                c.append(f"Alamat menyebut wilayah di luar Jawa Timur ('{k}')")
                break

        # --- duplikat ---
        if r["id_base"] and len(by_id[r["id_base"]]) > 1:
            lain = [str(baris(j)) for j in by_id[r["id_base"]] if j != i]
            c.append(f"Duplikat ID detail dengan baris {', '.join(lain)}")

        sama_nama = [j for j in by_nama[normal(r["nama"])]
                     if j != i and rows[j]["id_base"] != r["id_base"]]
        if r["nama"] and sama_nama:
            c.append("Nama sama dengan baris " + ", ".join(str(baris(j)) for j in sama_nama))

        sama_koord = [j for j in by_koord[(r["lat_s"], r["lng_s"])]
                      if j != i and normal(rows[j]["nama"]) != normal(r["nama"])]
        if sama_koord:
            c.append("Koordinat sama dengan baris " + ", ".join(str(baris(j)) for j in sama_koord))

        # --- ikon tidak dikenal ---
        if r["type"].startswith("Tidak diketahui"):
            c.append("Ikon marker tidak dikenal, Type tidak bisa ditentukan")

    return ["; ".join(c) if c else "OK" for c in catatan]


# ----------------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------------
def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)

    sumber = sys.argv[1]
    keluar = sys.argv[2] if len(sys.argv) > 2 else "destinasi_sidita.csv"

    teks = baca_sumber(sumber)
    rows = ekstrak(teks)
    if not rows:
        print("Tidak ada marker ditemukan. Pastikan file adalah halaman /destinasi yang "
              "disimpan lengkap (bukan hasil filter kosong).")
        sys.exit(1)

    catatan = cek_kualitas(rows)

    with open(keluar, "w", newline="", encoding="utf-8-sig") as f:  # utf-8-sig agar Excel benar
        w = csv.writer(f)
        w.writerow(["Nama Destinasi", "Latitude", "Longitude", "Type", "Catatan Kualitas Data"])
        for r, cat in zip(rows, catatan):
            w.writerow([r["nama"], r["lat_s"], r["lng_s"], r["type"], cat])

    # Ringkasan
    bermasalah = sum(1 for c in catatan if c != "OK")
    print(f"Total marker      : {len(rows)}")
    print(f"Data OK           : {len(rows) - bermasalah}")
    print(f"Ada catatan       : {bermasalah}")
    for t in sorted({r['type'] for r in rows}):
        print(f"  {t:<15}: {sum(1 for r in rows if r['type'] == t)}")
    print(f"File tersimpan    : {keluar}")


if __name__ == "__main__":
    main()
