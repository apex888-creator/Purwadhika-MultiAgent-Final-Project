"""
src/agent_st/preprocessing.py
=============================
Preprocessing dataset Olist.

Input  : file CSV mentah di folder  data/
Output : folder data/processed/
           - olist.db                  -> dipakai Agent SQL  (sql_database.py)
           - olist_rag_documents.jsonl -> dipakai Agent RAG  (qdrant_database.py)

Cara menjalankan (dari folder utama project):
    poetry run python src/agent_st/preprocessing.py

Struktur file ini (dibaca dari atas ke bawah):
    1. PENGATURAN    : path folder & konstanta
    2. LOAD          : baca CSV
    3. CLEAN         : 1 fungsi = membersihkan 1 tabel
    4. BUILD         : gabungkan tabel + buat dokumen RAG
    5. SAVE          : simpan ke SQLite & JSONL
    6. RUN           : urutan eksekusi (fungsi run_preprocessing)

Aturan maintain: 1 fungsi hanya mengerjakan 1 hal.
Kalau ada bug di tabel X, cari fungsi clean_X.
"""

import re
import sqlite3
import unicodedata
from pathlib import Path

import pandas as pd


# =============================================================
# 1. PENGATURAN
# =============================================================
# Path dihitung dari lokasi file ini, jadi aman dijalankan dari folder mana pun.
# preprocessing.py -> agent_st -> src -> (folder utama project)
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"
OUTPUT_DIR = DATA_DIR / "processed"

DB_PATH = OUTPUT_DIR / "olist.db"
RAG_PATH = OUTPUT_DIR / "olist_rag_documents.jsonl"

SQL_TABLE_NAME = "olist_sales"

# 2 kategori ini tidak ada di file terjemahan bawaan Olist
EXTRA_CATEGORY_TRANSLATION = {
    "pc_gamer": "pc_gamer",
    "portateis_cozinha_e_preparadores_de_alimentos": "portable_kitchen_food_preparers",
}

MAX_REVIEWS_PER_PRODUCT = 3   # jumlah contoh review di tiap dokumen RAG
MAX_REVIEW_CHARS = 200        # review dipotong agar dokumen tidak terlalu panjang


# =============================================================
# 2. LOAD
# =============================================================
def load_raw_data() -> dict:
    """Baca semua CSV, kembalikan dalam bentuk dictionary {nama: DataFrame}."""
    file_names = {
        "orders": "olist_orders_dataset.csv",
        "items": "olist_order_items_dataset.csv",
        "payments": "olist_order_payments_dataset.csv",
        "reviews": "olist_order_reviews_dataset.csv",
        "products": "olist_products_dataset.csv",
        "sellers": "olist_sellers_dataset.csv",
        "translation": "product_category_name_translation.csv",
    }
    tables = {}
    for name, file_name in file_names.items():
        tables[name] = pd.read_csv(DATA_DIR / file_name)
        print(f"  [load] {name:<12} {len(tables[name]):>7} baris")
    return tables


# =============================================================
# 3. CLEAN  (1 fungsi = 1 tabel)
# =============================================================
def clean_products(products: pd.DataFrame, translation: pd.DataFrame) -> pd.DataFrame:
    """Terjemahkan kategori ke Inggris, isi data kosong, pilih kolom penting."""
    # Tambahkan 2 kategori yang belum ada di tabel terjemahan
    extra = pd.DataFrame({
        "product_category_name": list(EXTRA_CATEGORY_TRANSLATION.keys()),
        "product_category_name_english": list(EXTRA_CATEGORY_TRANSLATION.values()),
    })
    translation = pd.concat([translation, extra], ignore_index=True)

    # merge = seperti VLOOKUP di Excel
    products = products.merge(
        translation, on="product_category_name", how="left")

    # Kategori kosong -> "unknown"
    products["product_category"] = products["product_category_name_english"].fillna(
        "unknown")

    # Berat & ukuran kosong -> isi dengan nilai tengah (median)
    size_columns = ["product_weight_g", "product_length_cm",
                    "product_height_cm", "product_width_cm"]
    for column in size_columns:
        products[column] = products[column].fillna(products[column].median())

    return products[["product_id", "product_category"] + size_columns]


def clean_reviews(reviews: pd.DataFrame) -> pd.DataFrame:
    """Sisakan 1 review (yang terbaru) per order, lalu rapikan teksnya."""
    # Ada order yang punya >1 review. Kalau dibiarkan, baris order akan dobel saat merge.
    reviews = reviews.sort_values("review_answer_timestamp", ascending=False)
    reviews = reviews.drop_duplicates(subset="order_id", keep="first")

    # Review tanpa teks -> string kosong; hapus enter agar 1 review = 1 baris
    reviews["review_comment_message"] = (
        reviews["review_comment_message"]
        .fillna("")
        .str.replace(r"[\r\n]+", " ", regex=True)
        .str.strip()
    )
    return reviews[["order_id", "review_score", "review_comment_message"]]


def clean_orders(orders: pd.DataFrame) -> pd.DataFrame:
    """Ubah teks tanggal jadi tanggal, hitung lama pengiriman."""
    date_columns = ["order_purchase_timestamp",
                    "order_delivered_customer_date"]
    for column in date_columns:
        orders[column] = pd.to_datetime(orders[column])

    # Kosong (NaN) untuk pesanan yang belum sampai. Sengaja tidak diisi.
    orders["delivery_days"] = (
        orders["order_delivered_customer_date"] -
        orders["order_purchase_timestamp"]
    ).dt.days

    orders["purchase_date"] = orders["order_purchase_timestamp"].dt.strftime(
        "%Y-%m-%d")
    return orders[["order_id", "order_status", "purchase_date", "delivery_days"]]


def clean_city_name(city: str) -> str:
    """
    Rapikan 1 nama kota. Contoh:
        'são paulo'             -> 'sao paulo'
        'lages - sc'            -> 'lages'
        'sao paulo / sao paulo' -> 'sao paulo'
        '04482255'              -> 'unknown'
    """
    city = str(city).lower().strip()
    # Hapus aksen (ã -> a, é -> e)
    city = unicodedata.normalize("NFKD", city).encode(
        "ascii", "ignore").decode("ascii")
    # Ambil bagian pertama sebelum tanda pemisah ( / , " - " )
    city = re.split(r"/|,| - ", city)[0].strip()
    # Kalau tidak ada huruf sama sekali (misal hanya angka) -> unknown
    if not re.search(r"[a-z]", city):
        return "unknown"
    return city


def clean_sellers(sellers: pd.DataFrame) -> pd.DataFrame:
    """Rapikan nama kota seller (di data asli ada yang berantakan)."""
    sellers["seller_city"] = sellers["seller_city"].apply(clean_city_name)
    sellers["seller_state"] = sellers["seller_state"].str.upper().str.strip()
    return sellers[["seller_id", "seller_city", "seller_state"]]


def summarize_payments(payments: pd.DataFrame) -> pd.DataFrame:
    """
    Ringkas pembayaran menjadi 1 baris per order.
    Satu order bisa dibayar dengan beberapa cara (misal voucher + kartu kredit).
    """
    # Metode utama = metode dengan nilai bayar terbesar
    biggest_first = payments.sort_values("payment_value", ascending=False)
    main_method = biggest_first.drop_duplicates(
        "order_id")[["order_id", "payment_type"]]

    totals = payments.groupby("order_id").agg(
        order_payment_value=("payment_value", "sum"),
        payment_installments=("payment_installments", "max"),
    ).reset_index()

    result = totals.merge(main_method, on="order_id")
    result["order_payment_value"] = result["order_payment_value"].round(2)
    return result


# =============================================================
# 4. BUILD
# =============================================================
def build_sales_table(tables: dict) -> pd.DataFrame:
    """Gabungkan semua tabel bersih menjadi 1 tabel (1 baris = 1 item pesanan)."""
    items = tables["items"]

    sales = (
        items
        .merge(clean_orders(tables["orders"]), on="order_id", how="left")
        .merge(clean_products(tables["products"], tables["translation"]), on="product_id", how="left")
        .merge(clean_sellers(tables["sellers"]), on="seller_id", how="left")
        .merge(clean_reviews(tables["reviews"]), on="order_id", how="left")
        .merge(summarize_payments(tables["payments"]), on="order_id", how="left")
    )

    sales["review_comment_message"] = sales["review_comment_message"].fillna(
        "")
    sales["total_value"] = (sales["price"] + sales["freight_value"]).round(2)
    sales = sales.drop(columns=["shipping_limit_date"])

    # Pengaman: merge yang benar TIDAK boleh menambah jumlah baris
    if len(sales) != len(items):
        raise ValueError(
            f"Jumlah baris berubah: {len(items)} -> {len(sales)}. Cek duplikat saat merge.")

    print(
        f"  [build] tabel gabungan: {len(sales)} baris, {sales.shape[1]} kolom")
    return sales


def pick_sample_reviews(sales: pd.DataFrame) -> pd.DataFrame:
    """Ambil maksimal beberapa contoh review ber-teks untuk tiap produk."""
    with_text = sales[sales["review_comment_message"] != ""]
    unique_text = with_text.drop_duplicates(
        ["product_id", "review_comment_message"])
    top_reviews = unique_text.groupby(
        "product_id").head(MAX_REVIEWS_PER_PRODUCT)

    top_reviews = top_reviews.assign(
        short_review=top_reviews["review_comment_message"].str.slice(
            0, MAX_REVIEW_CHARS)
    )
    return (
        top_reviews.groupby("product_id")["short_review"]
        .apply(" | ".join)
        .reset_index(name="sample_reviews")
    )


def make_document_text(row: pd.Series) -> str:
    """Susun 1 baris data produk menjadi 1 kalimat dokumen untuk RAG."""
    rating = "belum ada" if pd.isna(
        row["avg_review_score"]) else f"{row['avg_review_score']:.1f} dari 5"
    reviews = row["sample_reviews"] if isinstance(
        row["sample_reviews"], str) else "belum ada ulasan tertulis"
    payment = row["main_payment_type"] if isinstance(
        row["main_payment_type"], str) else "tidak diketahui"

    return (
        f"Produk kategori {row['product_category']}. "
        f"Harga rata-rata R$ {row['avg_price']:.2f}. "
        f"Rating pelanggan: {rating}. "
        f"Terjual {row['total_sold']} kali. "
        f"Dijual oleh seller dari kota {row['seller_cities']} ({row['seller_states']}). "
        f"Pembayaran paling umum: {payment}. "
        f"Ulasan pelanggan: {reviews}"
    )


def build_rag_documents(sales: pd.DataFrame) -> pd.DataFrame:
    """Buat 1 dokumen RAG per produk. Kolom lain disimpan sebagai metadata."""
    summary = sales.groupby("product_id").agg(
        product_category=("product_category", "first"),
        avg_price=("price", "mean"),
        avg_review_score=("review_score", "mean"),
        total_sold=("order_id", "count"),
        seller_cities=("seller_city", lambda x: ", ".join(
            sorted(set(x.dropna())))),
        seller_states=("seller_state", lambda x: ", ".join(
            sorted(set(x.dropna())))),
        main_payment_type=("payment_type", lambda x: x.mode(
        ).iloc[0] if x.notna().any() else None),
    ).reset_index()

    summary = summary.merge(pick_sample_reviews(sales),
                            on="product_id", how="left")
    summary["document_text"] = summary.apply(make_document_text, axis=1)

    summary["avg_price"] = summary["avg_price"].round(2)
    summary["avg_review_score"] = summary["avg_review_score"].round(2)

    print(f"  [build] dokumen RAG: {len(summary)} dokumen")
    return summary


# =============================================================
# 5. SAVE
# =============================================================
def save_to_sqlite(sales: pd.DataFrame) -> None:
    """Simpan tabel gabungan ke SQLite. Dipakai oleh sql_database.py."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    if DB_PATH.exists():
        DB_PATH.unlink()   # hapus db lama supaya selalu bersih

    with sqlite3.connect(DB_PATH) as conn:
        sales.to_sql(SQL_TABLE_NAME, conn, index=False)
        # Index = "daftar isi" agar query lebih cepat
        conn.execute(
            f"CREATE INDEX idx_category ON {SQL_TABLE_NAME}(product_category)")
        conn.execute(
            f"CREATE INDEX idx_seller_city ON {SQL_TABLE_NAME}(seller_city)")
        conn.execute(f"CREATE INDEX idx_order ON {SQL_TABLE_NAME}(order_id)")
    print(f"  [save] SQLite  -> {DB_PATH}")


def save_rag_documents(documents: pd.DataFrame) -> None:
    """Simpan dokumen RAG ke JSONL. Dibaca oleh qdrant_database.py."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    documents.to_json(RAG_PATH, orient="records",
                      lines=True, force_ascii=False)
    print(f"  [save] JSONL   -> {RAG_PATH}")


# =============================================================
# 6. RUN
# =============================================================
def run_preprocessing() -> None:
    """Urutan kerja: load -> build tabel -> build dokumen -> save."""
    print("1. Load data mentah")
    tables = load_raw_data()

    print("2. Bersihkan & gabungkan tabel")
    sales = build_sales_table(tables)

    print("3. Buat dokumen RAG")
    documents = build_rag_documents(sales)

    print("4. Simpan hasil")
    save_to_sqlite(sales)
    save_rag_documents(documents)

    print("Selesai.")


if __name__ == "__main__":
    run_preprocessing()
