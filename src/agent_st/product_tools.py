"""
PRODUCT TOOLS  ->  "alat" yang bisa dipakai Agent Utama untuk urusan produk.

Ada 3 alat:
    1. search_catalog()   : cari produk (bisa difilter kategori, harga, rating)
    2. similar_products() : rekomendasi dari 1 produk
    3. popular_products() : rekomendasi produk terbaik

Cara baca file ini (dari atas ke bawah):
    1. PENGATURAN
    2. FUNGSI PEMBANTU
    3. TIGA ALAT
    4. DAFTAR ALAT UNTUK LLM
    5. BUAT INDEX (dijalankan 1x saja):
       poetry run python src/agent_st/product_tools.py
"""

import sqlite3
import uuid
from contextlib import closing

from langfuse import observe
from qdrant_client.models import FieldCondition, Filter, MatchValue, Range

from agent_st.preprocessing import DB_PATH
from agent_st.qdrant_database import COLLECTION_NAME, embed, qdrant

# =============================================================
# 1. PENGATURAN
# =============================================================
TOP_K = 5          # jumlah produk yang ditampilkan
MIN_REVIEWS = 10   # agar produk dengan 1 review saja tidak langsung juara


# =============================================================
# 2. FUNGSI PEMBANTU
# =============================================================
def query_database(sql: str, params: tuple = ()) -> list:
    """Jalankan SQL di olist.db (hanya baca), kembalikan daftar baris."""
    address = f"{DB_PATH.as_uri()}?mode=ro"   # ro = read only
    with closing(sqlite3.connect(address, uri=True)) as conn:
        return conn.execute(sql, params).fetchall()


def format_products(points: list) -> str:
    """Ubah hasil Qdrant menjadi teks yang bisa dibaca LLM."""
    if not points:
        return "Tidak ada produk yang cocok."

    texts = []
    for point in points:
        product_id = point.payload["product_id"]
        description = point.payload["document_text"]
        texts.append(f"product_id: {product_id}\n{description}")
    return "\n\n".join(texts)


def build_filter(category, min_price, max_price, min_rating):
    """Susun syarat pencarian. Yang tidak diisi user akan dilewati."""
    conditions = []

    if category:
        conditions.append(FieldCondition(
            key="product_category", match=MatchValue(value=category)))

    if min_price is not None or max_price is not None:
        # gte = lebih besar/sama dengan, lte = lebih kecil/sama dengan
        conditions.append(FieldCondition(
            key="avg_price", range=Range(gte=min_price, lte=max_price)))

    if min_rating is not None:
        conditions.append(FieldCondition(
            key="avg_review_score", range=Range(gte=min_rating)))

    if not conditions:
        return None
    return Filter(must=conditions)   # must = semua syarat harus terpenuhi


# =============================================================
# 3. TIGA ALAT
# =============================================================
@observe(as_type="tool")
def search_catalog(query: str, category: str = None, min_price: float = None,
                   max_price: float = None, min_rating: float = None) -> str:
    """ALAT 1: cari produk yang maknanya mirip dengan kalimat user."""
    result = qdrant.query_points(
        collection_name=COLLECTION_NAME,
        query=embed([query])[0],   # kalimat diubah jadi angka
        query_filter=build_filter(category, min_price, max_price, min_rating),
        limit=TOP_K,
    )
    return format_products(result.points)


def find_bought_together(product_id: str) -> str:
    """Cari produk lain yang ada di order yang sama."""
    sql = """
        SELECT product_id, product_category, COUNT(DISTINCT order_id) AS total
        FROM olist_sales
        WHERE order_id IN (
                  SELECT order_id FROM olist_sales WHERE product_id = ?
              )
          AND product_id != ?
        GROUP BY product_id
        ORDER BY total DESC
        LIMIT ?
    """
    rows = query_database(sql, (product_id, product_id, TOP_K))

    if not rows:
        return "Belum ada data."

    lines = []
    for other_id, category, total in rows:
        lines.append(
            f"product_id: {other_id} | {category} | {total} order bersama")
    return "\n".join(lines)


def find_similar(point_id: str) -> str:
    """Cari produk di Qdrant yang mirip dengan produk ini."""
    result = qdrant.query_points(
        collection_name=COLLECTION_NAME, query=point_id, limit=TOP_K)
    return format_products(result.points)


@observe(as_type="tool")
def similar_products(product_id: str) -> str:
    """ALAT 2: rekomendasi dari 1 produk."""
    # ID di Qdrant dibuat dengan cara yang sama seperti di qdrant_database.py
    point_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, product_id))

    if not qdrant.retrieve(COLLECTION_NAME, ids=[point_id]):
        return "product_id tidak ditemukan."

    return (
        f"SERING DIBELI BERSAMA:\n{find_bought_together(product_id)}\n\n"
        f"PRODUK MIRIP:\n{find_similar(point_id)}"
    )


@observe(as_type="tool")
def popular_products(category: str = None) -> str:
    """ALAT 3: produk terbaik, boleh dibatasi 1 kategori."""
    # Skor = rata-rata rating yang "ditahan" ke rata-rata semua produk,
    # sehingga produk dengan sedikit review tidak mudah menang.
    sql = """
        WITH produk AS (
            SELECT product_id, product_category,
                   AVG(review_score) AS rating,
                   COUNT(review_score) AS jumlah
            FROM olist_sales
            WHERE (? IS NULL OR product_category = ?)
            GROUP BY product_id
        )
        SELECT product_id, product_category, ROUND(rating, 2), jumlah
        FROM produk
        WHERE jumlah > 0
        ORDER BY (jumlah * rating + ? * (SELECT AVG(review_score) FROM olist_sales))
                 / (jumlah + ?) DESC
        LIMIT ?
    """
    rows = query_database(
        sql, (category, category, MIN_REVIEWS, MIN_REVIEWS, TOP_K))

    if not rows:
        return "Tidak ada produk di kategori itu."

    lines = []
    for product_id, name, rating, total in rows:
        lines.append(
            f"product_id: {product_id} | {name} | rating {rating} ({total} penilaian)")
    return "\n".join(lines)


# =============================================================
# 4. DAFTAR ALAT UNTUK LLM
#    LLM tidak membaca kode. Ia memilih alat dari "description".
# =============================================================
def make_tool(name: str, description: str, inputs: dict, required: list) -> dict:
    """Bungkus info 1 alat ke format yang dimengerti LLM."""
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": inputs,
                "required": required,
            },
        },
    }


# Ambil daftar kategori dari database supaya LLM tidak mengarang nama
rows = query_database("SELECT DISTINCT product_category FROM olist_sales")
CATEGORY_LIST = ", ".join(row[0] for row in rows)

TEXT = {"type": "string"}
NUMBER = {"type": "number"}
CATEGORY = {"type": "string",
            "description": f"Salah satu dari: {CATEGORY_LIST}"}

PRODUCT_TOOLS = [
    make_tool(
        "search_catalog",
        "Cari produk sesuai kebutuhan user. Harga dalam Real Brasil (R$).",
        {"query": TEXT, "category": CATEGORY, "min_price": NUMBER,
         "max_price": NUMBER, "min_rating": NUMBER},
        ["query"],
    ),
    make_tool(
        "similar_products",
        "Rekomendasi dari 1 produk. Butuh product_id dari hasil sebelumnya.",
        {"product_id": TEXT},
        ["product_id"],
    ),
    make_tool(
        "popular_products",
        "Rekomendasi produk terbaik jika user belum menyebut produk tertentu.",
        {"category": CATEGORY},
        [],
    ),
]

# Kamus: nama alat -> fungsi Python yang dijalankan
PRODUCT_FUNCTIONS = {
    "search_catalog": search_catalog,
    "similar_products": similar_products,
    "popular_products": popular_products,
}


# =============================================================
# 5. BUAT INDEX (supaya filter di Qdrant bisa dipakai)
# =============================================================
if __name__ == "__main__":
    indexes = {
        "product_category": "keyword",   # teks
        "avg_price": "float",            # angka desimal
        "avg_review_score": "float",
    }
    for field, field_type in indexes.items():
        qdrant.create_payload_index(
            COLLECTION_NAME, field, field_schema=field_type)
        print("index dibuat:", field)
