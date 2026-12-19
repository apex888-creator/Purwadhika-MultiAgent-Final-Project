"""
Database SQL (SQLite) untuk data lowongan. Dipakai oleh Agent SQL.

Cara membuat database (dari folder utama project):
    poetry run python src/agent_st/sql_database.py

Hasilnya sebuah file: dataset/jobs.db

Isi file ini (dari atas ke bawah):
    1. Pengaturan
    2. buat_database()   -> baca jobs_clean.jsonl, isi ke tabel
    3. jalankan_query()  -> jalankan query SELECT (aman, hanya baca)
    4. ringkasan_skema() -> teks penjelasan tabel untuk prompt Agent SQL

Catatan: satu lowongan bisa terpecah jadi beberapa baris (chunk) di
jobs_clean.jsonl. Di database SQL kita simpan SATU BARIS PER LOWONGAN.
"""

import json
import os
import sqlite3
from pathlib import Path

# ---------------------------------------------------------------
# 1. PENGATURAN (ubah di sini kalau perlu)
# ---------------------------------------------------------------
FOLDER_PROJECT = Path(__file__).resolve().parents[2]
FILE_DATA = FOLDER_PROJECT / "dataset" / "jobs_clean.jsonl"
FILE_DB = Path(
    os.getenv("SQL_DB_PATH", FOLDER_PROJECT / "dataset" / "jobs.db"))

# Maksimal baris hasil query yang dikirim ke agent
MAKS_BARIS = 50

# Rancangan tabel. Kalau mau menambah kolom, tambah di sini
# DAN di fungsi buat_database() di bawah.
PERINTAH_BUAT_TABEL = """
CREATE TABLE jobs (
    job_id           TEXT PRIMARY KEY,  -- sama dengan job_id di Qdrant
    job_title        TEXT,              -- contoh: Data Analyst
    company_name     TEXT,
    location         TEXT,              -- contoh: Karawaci, Banten
    city             TEXT,              -- sering kosong (NULL)
    province         TEXT,              -- contoh: Jakarta Raya, Banten
    work_mode        TEXT,              -- remote / hybrid / unspecified
    work_type        TEXT,              -- full_time / contract / part_time / casual
    salary_min       INTEGER,           -- rupiah per bulan, NULL = tidak dicantumkan
    salary_max       INTEGER,           -- rupiah per bulan, NULL = tidak dicantumkan
    salary_text      TEXT,              -- tulisan gaji asli dari lowongan
    scraped_at       TEXT               -- tanggal data diambil
)
"""

# Kolom yang sering dipakai untuk filter diberi index supaya query cepat
DAFTAR_INDEX = [
    "CREATE INDEX idx_province ON jobs(province)",
    "CREATE INDEX idx_city ON jobs(city)",
    "CREATE INDEX idx_work_mode ON jobs(work_mode)",
    "CREATE INDEX idx_work_type ON jobs(work_type)",
    "CREATE INDEX idx_salary_min ON jobs(salary_min)",
    "CREATE INDEX idx_salary_max ON jobs(salary_max)",
]


# ---------------------------------------------------------------
# 2. MEMBUAT DATABASE
# ---------------------------------------------------------------
def buat_database(path_data=FILE_DATA, path_db=FILE_DB):
    """Baca jobs_clean.jsonl lalu isi tabel jobs."""

    # Hapus database lama supaya hasilnya selalu bersih
    path_db = Path(path_db)
    path_db.parent.mkdir(parents=True, exist_ok=True)
    if path_db.exists():
        path_db.unlink()

    # Buka database (file dibuat otomatis) dan buat tabelnya
    conn = sqlite3.connect(path_db)
    conn.execute(PERINTAH_BUAT_TABEL)
    for perintah in DAFTAR_INDEX:
        conn.execute(perintah)

    # Baca file JSONL: satu baris = satu data JSON
    sudah_masuk = set()  # job_id yang sudah dimasukkan
    with open(path_data, encoding="utf-8") as f:
        for baris in f:
            if not baris.strip():  # lewati baris kosong
                continue

            data = json.loads(baris)
            info = data["payload"]

            # Satu lowongan bisa punya beberapa chunk. Ambil chunk pertama saja.
            if info["job_id"] in sudah_masuk:
                continue
            sudah_masuk.add(info["job_id"])

            conn.execute(
                "INSERT INTO jobs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    info["job_id"],
                    info["job_title"],
                    info["company_name"],
                    info["location"],
                    info["city"],
                    info["province"],
                    info["work_mode"],
                    info["work_type"],
                    info["salary_min"],
                    info["salary_max"],
                    info["salary_text"],
                    info["scraped_at"],
                ),
            )

    conn.commit()
    conn.close()
    print(f"Database dibuat: {path_db} ({len(sudah_masuk)} lowongan)")


def pastikan_db_ada():
    """Buat database kalau filenya belum ada."""
    if not FILE_DB.exists():
        buat_database()


# ---------------------------------------------------------------
# 3. MENJALANKAN QUERY (HANYA BACA)
# ---------------------------------------------------------------
def buka_db_hanya_baca(path_db=FILE_DB):
    """Buka database dalam mode baca-saja.
    Dengan mode ini, perintah yang mengubah data akan DITOLAK oleh SQLite."""
    return sqlite3.connect(f"file:{path_db}?mode=ro", uri=True)


def jalankan_query(sql, path_db=FILE_DB):
    """Jalankan satu query SELECT, hasilnya berupa teks.
    Kalau gagal, teks diawali 'ERROR:' supaya agent bisa memperbaiki query-nya."""

    sql = sql.strip().rstrip(";")

    # Aturan keamanan 1: harus diawali SELECT (atau WITH untuk query bertingkat)
    huruf_kecil = sql.lower()
    if not (huruf_kecil.startswith("select") or huruf_kecil.startswith("with")):
        return "ERROR: hanya query SELECT yang diizinkan."

    # Aturan keamanan 2: hanya satu query sekali jalan
    if ";" in sql:
        return "ERROR: hanya boleh satu query sekali jalan."

    # Jalankan query. Kalau SQL salah, kembalikan pesan error-nya.
    try:
        conn = buka_db_hanya_baca(path_db)
        kursor = conn.execute(sql)
        nama_kolom = [kolom[0] for kolom in kursor.description]
        semua_baris = kursor.fetchall()
        conn.close()
    except sqlite3.Error as error:
        return f"ERROR: {error}"

    if len(semua_baris) == 0:
        return "(0 baris) Tidak ada data yang cocok."

    # Susun hasil jadi teks: baris pertama nama kolom, sisanya data
    hasil = [" | ".join(nama_kolom)]
    for baris in semua_baris[:MAKS_BARIS]:
        nilai = []
        for isi in baris:
            nilai.append("NULL" if isi is None else str(isi))
        hasil.append(" | ".join(nilai))

    if len(semua_baris) > MAKS_BARIS:
        hasil.append(
            f"... hasil dipotong, hanya {MAKS_BARIS} baris pertama dari {len(semua_baris)}.")

    return "\n".join(hasil)


# ---------------------------------------------------------------
# 4. PENJELASAN TABEL UNTUK AGENT SQL
# ---------------------------------------------------------------
def daftar_nilai(kolom, path_db=FILE_DB):
    """Ambil semua nilai berbeda dari satu kolom, beserta jumlahnya.
    Contoh hasil: "'full_time' (400), 'contract' (61)" """
    conn = buka_db_hanya_baca(path_db)
    baris = conn.execute(
        f"SELECT {kolom}, COUNT(*) FROM jobs GROUP BY {kolom} ORDER BY COUNT(*) DESC"
    ).fetchall()
    conn.close()

    hasil = []
    for nilai, jumlah in baris:
        hasil.append(f"'{nilai}' ({jumlah})")
    return ", ".join(hasil)


def ringkasan_skema(path_db=FILE_DB):
    """Teks penjelasan tabel + isi datanya, dimasukkan ke prompt Agent SQL."""
    conn = buka_db_hanya_baca(path_db)
    total, ada_gaji = conn.execute(
        "SELECT COUNT(*), COUNT(salary_min) FROM jobs").fetchone()
    conn.close()

    return (
        f"Tabel jobs berisi {total} lowongan, {ada_gaji} di antaranya mencantumkan gaji.\n"
        f"Rancangan tabel:{PERINTAH_BUAT_TABEL}\n"
        f"Isi kolom province: {daftar_nilai('province', path_db)}\n"
        f"Isi kolom work_mode: {daftar_nilai('work_mode', path_db)}\n"
        f"Isi kolom work_type: {daftar_nilai('work_type', path_db)}"
    )


# Dijalankan kalau file ini dipanggil langsung:
#     poetry run python src/agent_st/sql_database.py
if __name__ == "__main__":
    buat_database()
