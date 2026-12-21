"""
src/agent_st/sql_database.py
============================
Database SQL untuk Agent SQL.

File ini hanya punya 2 tugas:
    1. SCHEMA_DESCRIPTION : penjelasan isi tabel untuk LLM
    2. run_sql_query()    : menjalankan query SQL dari LLM

Cara pakai di agent.py:
    from agent_st.sql_database import SCHEMA_DESCRIPTION, run_sql_query

    hasil = run_sql_query("SELECT COUNT(*) FROM olist_sales")
"""

import sqlite3
from pathlib import Path

# Lokasi database (sama seperti di preprocessing.py)
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DB_PATH = PROJECT_ROOT / "data" / "processed" / "olist.db"

MAX_ROWS = 50  # hasil dibatasi agar tidak terlalu panjang


# =============================================================
# 1. PENJELASAN TABEL UNTUK LLM
# =============================================================
# LLM tidak bisa melihat database. Teks ini satu-satunya
# informasi yang dia punya, jadi harus jelas.
SCHEMA_DESCRIPTION = """
Database SQLite dengan 1 tabel: olist_sales
1 baris = 1 ITEM pesanan (satu pesanan bisa punya beberapa baris).

Kolom:
- order_id               : ID pesanan
- product_id             : ID produk
- seller_id              : ID penjual
- price                  : harga produk (R$)
- freight_value          : ongkos kirim (R$)
- total_value            : price + freight_value
- order_status           : delivered, shipped, canceled, invoiced,
                           processing, approved, unavailable
- purchase_date          : tanggal beli, format 'YYYY-MM-DD'
- delivery_days          : lama pengiriman (hari), kosong jika belum sampai
- product_category       : kategori produk (bahasa Inggris, contoh: toys)
- seller_city            : kota seller (huruf kecil, contoh: 'sao paulo')
- seller_state           : negara bagian seller (huruf besar, contoh: 'SP')
- review_score           : rating 1-5, kosong jika tidak ada review
- review_comment_message : teks review (bahasa Portugis)
- payment_type           : credit_card, boleto, debit_card, voucher
- payment_installments   : jumlah cicilan

Tips menulis query:
- Jumlah pesanan  -> COUNT(DISTINCT order_id)
- Total penjualan -> SUM(price)
- Rata-rata rating -> AVG(review_score)
- Selalu pakai LIMIT
- Hanya boleh SELECT
""".strip()


# =============================================================
# 2. JALANKAN QUERY
# =============================================================
def run_sql_query(query: str) -> str:
    """
    Jalankan query SQL dan kembalikan hasilnya dalam bentuk teks.
    Kalau query salah, kembalikan pesan error (supaya agent bisa memperbaiki).
    """
    # Bersihkan pembungkus ```sql ... ``` yang sering dibuat LLM
    query = query.replace("```sql", "").replace("```", "").strip()
    query = query.rstrip(";")

    # Pengaman: hanya boleh query SELECT
    if not query.lower().startswith("select"):
        return "ERROR: Hanya query SELECT yang diperbolehkan."

    try:
        # mode=ro artinya read-only: data tidak bisa diubah
        conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        cursor = conn.execute(query)
        columns = [col[0] for col in cursor.description]
        rows = cursor.fetchmany(MAX_ROWS)
        conn.close()
    except Exception as error:
        return f"ERROR: {error}"

    if len(rows) == 0:
        return "Tidak ada data yang cocok."

    # Susun hasil menjadi teks
    lines = [" | ".join(columns)]
    for row in rows:
        lines.append(" | ".join(str(value) for value in row))
    return "\n".join(lines)


# =============================================================
# 3. TES  ->  python src/agent_st/sql_database.py
# =============================================================
if __name__ == "__main__":
    print(run_sql_query(
        "SELECT product_category, COUNT(*) AS jumlah FROM olist_sales "
        "GROUP BY product_category ORDER BY jumlah DESC LIMIT 5"
    ))
    print(run_sql_query("DELETE FROM olist_sales"))
