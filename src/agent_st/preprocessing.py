"""
=====================================================================
 PREPROCESS DATASET OLIST  (versi pemula)
=====================================================================

TUJUAN
    Mengubah 5 file CSV mentah menjadi 1 database SQLite yang rapi,
    supaya nanti bisa dipakai untuk analisis (SQL) dan RAG (pencarian teks review).

CARA PAKAI
    1. Install pandas:           pip install pandas
    2. Buat folder bernama "data" di samping file ini, isi dengan 5 CSV:
         - olist_orders_dataset.csv
         - olist_order_reviews_dataset.csv
         - olist_order_items_dataset.csv
         - olist_products_dataset.csv
         - product_category_name_translation.csv
    3. Jalankan:                 python preprocess_olist_pemula.py
    4. Hasilnya: file "olist.db"

ISTILAH YANG PERLU DIKETAHUI
    DataFrame  = tabel di Python (seperti sheet Excel). Biasanya diberi nama "df".
    Kolom      = satu "lajur" di tabel, mis. review_score.
    NaN / NULL = sel kosong (tidak ada isinya).
    merge      = menggabungkan 2 tabel lewat kolom yang sama
                 (mirip VLOOKUP di Excel).
    SQLite     = database sederhana yang isinya cuma 1 file (.db).

PETA ALUR (dibaca dari atas ke bawah)
    Langkah 1  Baca CSV
    Langkah 2  Lengkapi terjemahan kategori
    Langkah 3  Rapikan tabel products
    Langkah 4  Rapikan tabel orders (hitung keterlambatan)
    Langkah 5  Rapikan tabel reviews
    Langkah 6  Cari kategori produk di setiap order
    Langkah 7  Gabungkan semuanya jadi tabel review_category
    Langkah 8  Siapkan tabel rag_corpus (teks yang akan dicari)
    Langkah 9  Simpan ke database
    Langkah 10 Cek hasil
"""

import sqlite3          # untuk membuat database SQLite
import pandas as pd     # untuk mengolah tabel

# ---------------------------------------------------------------------
# PENGATURAN (ubah di sini kalau lokasi file kamu berbeda)
# ---------------------------------------------------------------------
FOLDER_DATA = "data"        # folder tempat CSV berada
FILE_DATABASE = "olist.db"  # nama database yang akan dibuat


# =====================================================================
# LANGKAH 1: BACA CSV
# =====================================================================
# pd.read_csv membaca file CSV menjadi DataFrame.
print("Langkah 1: membaca CSV ...")

orders = pd.read_csv(FOLDER_DATA + "/olist_orders_dataset.csv")
reviews = pd.read_csv(FOLDER_DATA + "/olist_order_reviews_dataset.csv")
items = pd.read_csv(FOLDER_DATA + "/olist_order_items_dataset.csv")
products = pd.read_csv(FOLDER_DATA + "/olist_products_dataset.csv")
terjemahan = pd.read_csv(
    FOLDER_DATA + "/product_category_name_translation.csv")

print("  jumlah baris orders  :", len(orders))
print("  jumlah baris reviews :", len(reviews))


# =====================================================================
# LANGKAH 2: LENGKAPI TERJEMAHAN KATEGORI
# =====================================================================
# Nama kategori di data asli berbahasa Portugis (mis. "beleza_saude").
# Tabel terjemahan mengubahnya ke Inggris ("health_beauty").
# Ada 2 kategori yang tidak punya terjemahan, jadi kita tambah sendiri.
print("Langkah 2: melengkapi terjemahan ...")

tambahan = pd.DataFrame({
    "product_category_name": [
        "pc_gamer",
        "portateis_cozinha_e_preparadores_de_alimentos",
    ],
    "product_category_name_english": [
        "pc_gamer",
        "portable_kitchen_and_food_preparers",
    ],
})

# pd.concat = menempelkan tabel "tambahan" di bawah tabel "terjemahan"
terjemahan = pd.concat([terjemahan, tambahan], ignore_index=True)


# =====================================================================
# LANGKAH 3: RAPIKAN TABEL PRODUCTS
# =====================================================================
print("Langkah 3: merapikan products ...")

# 3a. Betulkan typo nama kolom bawaan dataset ("lenght" -> "length")
products = products.rename(columns={
    "product_name_lenght": "product_name_length",
    "product_description_lenght": "product_description_length",
})

# 3b. Produk tanpa kategori diisi "unknown" (supaya tidak hilang saat digabung)
products["product_category_name"] = products["product_category_name"].fillna(
    "unknown")

# 3c. Tempelkan nama kategori bahasa Inggris (seperti VLOOKUP).
#     how="left" artinya: semua baris products dipertahankan.
products = products.merge(terjemahan, on="product_category_name", how="left")

# 3d. Kategori "unknown" tidak ada di tabel terjemahan, jadi hasilnya kosong.
#     Isi juga dengan "unknown".
products["product_category_name_english"] = products["product_category_name_english"].fillna(
    "unknown")


# =====================================================================
# LANGKAH 4: RAPIKAN TABEL ORDERS
# =====================================================================
print("Langkah 4: merapikan orders ...")

# 4a. Kolom tanggal awalnya berupa teks. Ubah ke format tanggal asli
#     supaya bisa dikurangkan.
kolom_tanggal = [
    "order_purchase_timestamp",
    "order_approved_at",
    "order_delivered_carrier_date",
    "order_delivered_customer_date",
    "order_estimated_delivery_date",
]
for nama_kolom in kolom_tanggal:
    orders[nama_kolom] = pd.to_datetime(orders[nama_kolom])

# 4b. Hitung selisih hari: tanggal barang tiba dikurangi tanggal estimasi.
#       hasil positif -> terlambat
#       hasil negatif -> lebih cepat dari estimasi
#       kosong        -> barang belum tiba (dibatalkan / masih dikirim)
selisih = orders["order_delivered_customer_date"] - \
    orders["order_estimated_delivery_date"]
orders["delivery_delay_days"] = (selisih.dt.total_seconds() / 86400).round(1)

# 4c. Buat kolom is_late: 1 = terlambat, 0 = tidak terlambat.
#     Kalau barang belum tiba, dibiarkan kosong (karena belum bisa dinilai).
orders["is_late"] = None
orders.loc[orders["delivery_delay_days"] > 0, "is_late"] = 1
orders.loc[orders["delivery_delay_days"] <= 0, "is_late"] = 0


# =====================================================================
# LANGKAH 5: RAPIKAN TABEL REVIEWS
# =====================================================================
print("Langkah 5: merapikan reviews ...")

# 5a. Hapus spasi di awal/akhir teks, dan ubah teks kosong ("") jadi NULL.
for nama_kolom in ["review_comment_title", "review_comment_message"]:
    reviews[nama_kolom] = reviews[nama_kolom].str.strip()
    reviews.loc[reviews[nama_kolom] == "", nama_kolom] = None

# 5b. Buat penanda (flag): 1 = ada isinya, 0 = kosong.
#     .notna() menghasilkan True/False, .astype(int) mengubahnya jadi 1/0.
reviews["has_title"] = reviews["review_comment_title"].notna().astype(int)
reviews["has_message"] = reviews["review_comment_message"].notna().astype(int)

# has_comment = 1 kalau title ATAU message ada (jumlahnya lebih dari 0)
reviews["has_comment"] = (
    (reviews["has_title"] + reviews["has_message"]) > 0).astype(int)

# 5c. Ubah kolom tanggal ke format tanggal
reviews["review_creation_date"] = pd.to_datetime(
    reviews["review_creation_date"])
reviews["review_answer_timestamp"] = pd.to_datetime(
    reviews["review_answer_timestamp"])

# 5d. review_id ternyata tidak unik sendirian. Pasangan (review_id, order_id)
#     yang dianggap unik. Buang baris yang pasangannya kembar.
reviews = reviews.drop_duplicates(subset=["review_id", "order_id"])


# =====================================================================
# LANGKAH 6: CARI KATEGORI PRODUK DI SETIAP ORDER
# =====================================================================
# Masalah: review menempel ke ORDER, bukan ke produk.
# Satu order bisa berisi banyak produk dari beberapa kategori.
# Jalurnya:  order -> items -> products -> kategori
print("Langkah 6: mencari kategori tiap order ...")

# 6a. Gabungkan items dengan products (ambil kolom kategorinya saja)
kategori_item = items[["order_id", "product_id"]].merge(
    products[["product_id", "product_category_name",
              "product_category_name_english"]],
    on="product_id",
    how="left",
)

# 6b. Satu order dengan 5 produk sekategori jangan dihitung 5 kali.
#     Simpan 1 baris per (order, kategori).
kategori_order = kategori_item.drop_duplicates(
    subset=["order_id", "product_category_name"])
kategori_order = kategori_order.drop(columns="product_id")

# 6c. Hitung ada berapa kategori berbeda di tiap order.
#     groupby = kelompokkan per order_id, size = hitung jumlah barisnya.
jumlah_kategori = kategori_order.groupby(
    "order_id").size().reset_index(name="n_categories_in_order")
kategori_order = kategori_order.merge(
    jumlah_kategori, on="order_id", how="left")


# =====================================================================
# LANGKAH 7: GABUNGKAN JADI TABEL review_category
# =====================================================================
# Ini tabel utama untuk analisis. Satu baris = satu review x satu kategori.
print("Langkah 7: membuat review_category ...")

# 7a. Tempelkan info order (status, tanggal, keterlambatan) ke setiap review
kolom_order = ["order_id", "order_status", "order_purchase_timestamp",
               "delivery_delay_days", "is_late"]
review_category = reviews.merge(orders[kolom_order], on="order_id", how="left")

# 7b. Tempelkan kategori produk
review_category = review_category.merge(
    kategori_order, on="order_id", how="left")

# 7c. Review yang ordernya tidak punya produk (dibatalkan / unavailable)
#     tidak punya kategori. Beri label "unknown".
review_category["product_category_name"] = review_category["product_category_name"].fillna(
    "unknown")
review_category["product_category_name_english"] = review_category["product_category_name_english"].fillna(
    "unknown")
review_category["n_categories_in_order"] = review_category["n_categories_in_order"].fillna(
    0).astype(int)

# 7d. Pilih kolom yang dipakai dan urutkan
review_category = review_category[[
    "review_id", "order_id", "review_score",
    "review_comment_title", "review_comment_message",
    "has_title", "has_message", "has_comment",
    "product_category_name", "product_category_name_english",
    "n_categories_in_order",
    "order_status", "order_purchase_timestamp",
    "delivery_delay_days", "is_late",
    "review_creation_date",
]]


# =====================================================================
# LANGKAH 8: SIAPKAN rag_corpus (TEKS YANG AKAN DICARI)
# =====================================================================
# RAG hanya butuh review yang punya teks (message). Ambil yang has_message = 1.
print("Langkah 8: membuat rag_corpus ...")

rag_corpus = review_category[review_category["has_message"] == 1].copy()

# Kolom "text" = isi yang nanti diubah jadi vektor (embedding).
# Awalnya isinya message. Kalau review punya judul, judul ditempel di depan.
rag_corpus["text"] = rag_corpus["review_comment_message"]
punya_judul = rag_corpus["has_title"] == 1
rag_corpus.loc[punya_judul, "text"] = (
    rag_corpus.loc[punya_judul, "review_comment_title"]
    + ". "
    + rag_corpus.loc[punya_judul, "review_comment_message"]
)

# doc_id = nomor identitas dokumen (review_id + kategori, supaya unik)
rag_corpus["doc_id"] = rag_corpus["review_id"] + \
    "_" + rag_corpus["product_category_name"]

rag_corpus = rag_corpus[[
    "doc_id", "review_id", "order_id", "text", "review_score",
    "product_category_name_english", "is_late", "delivery_delay_days",
    "order_status", "review_creation_date",
]]


# =====================================================================
# LANGKAH 9: SIMPAN KE DATABASE SQLITE
# =====================================================================
print("Langkah 9: menyimpan ke database ...")

koneksi = sqlite3.connect(FILE_DATABASE)   # membuat/membuka file database

# Daftar tabel yang akan disimpan: { nama_tabel_di_database : DataFrame }
daftar_tabel = {
    "orders": orders,
    "reviews": reviews,
    "order_items": items,
    "products": products,
    "category_translation": terjemahan,
    "review_category": review_category,
    "rag_corpus": rag_corpus,
}

for nama_tabel, df in daftar_tabel.items():
    # if_exists="replace" = kalau tabel sudah ada, timpa dengan yang baru
    df.to_sql(nama_tabel, koneksi, if_exists="replace", index=False)
    print("  tersimpan:", nama_tabel, "(", len(df), "baris )")

# Index = "daftar isi" supaya pencarian cepat dan data tidak kembar.
koneksi.executescript("""
CREATE UNIQUE INDEX IF NOT EXISTS ux_orders   ON orders(order_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_reviews  ON reviews(review_id, order_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_items    ON order_items(order_id, order_item_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_products ON products(product_id);
CREATE INDEX IF NOT EXISTS ix_rc_kategori ON review_category(product_category_name_english);
CREATE INDEX IF NOT EXISTS ix_rag_kategori ON rag_corpus(product_category_name_english);
""")
koneksi.commit()


# =====================================================================
# LANGKAH 10: CEK HASIL
# =====================================================================
print()
print("Langkah 10: cek hasil")

# Cek 1: tidak boleh ada review yang hilang
jumlah_review_asli = len(reviews)
jumlah_review_unik = review_category[[
    "review_id", "order_id"]].drop_duplicates().shape[0]
print("  review asli           :", jumlah_review_asli)
print("  review di tabel baru  :", jumlah_review_unik, "(harus sama)")

# Cek 2: contoh query SQL, rata-rata skor tepat waktu vs terlambat
hasil = pd.read_sql("""
    SELECT is_late,
           COUNT(*) AS jumlah,
           ROUND(AVG(review_score), 2) AS rata_rata_skor
    FROM review_category
    WHERE is_late IS NOT NULL
    GROUP BY is_late
""", koneksi)
print()
print("  Rata-rata skor (is_late: 0 = tepat waktu, 1 = terlambat)")
print(hasil.to_string(index=False))

koneksi.close()
print()
print("Selesai! Database tersimpan di:", FILE_DATABASE)
