"""
Upload data lowongan (jobs_clean.jsonl) ke Qdrant.

Cara menjalankan (dari folder utama project):
    poetry run python src/agent_st/ingest_jobs.py

Ringkasnya, script ini melakukan 5 langkah:
    1. Baca file jobs_clean.jsonl
    2. Ubah tiap baris jadi "Document" (teks + info tambahan)
    3. Siapkan koneksi ke Qdrant dan model embedding
    4. Buat collection di Qdrant (kalau belum ada)
    5. Upload semua Document sedikit demi sedikit (per batch)

Script ini AMAN dijalankan berkali-kali: ID tiap data sudah tetap,
jadi data yang sama hanya akan ditimpa, bukan dobel.
"""

import json
import os
from pathlib import Path

from dotenv import load_dotenv
from langchain_core.documents import Document
from langchain_openai.embeddings import OpenAIEmbeddings
from langchain_qdrant import QdrantVectorStore
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PayloadSchemaType, VectorParams

# Baca isi file .env (QDRANT_URL, QDRANT_API_KEY, dll.)
load_dotenv()

# ---------------------------------------------------------------
# PENGATURAN (ubah di sini kalau perlu)
# ---------------------------------------------------------------
# Lokasi file data: <folder project>/dataset/jobs_clean.jsonl
FOLDER_PROJECT = Path(__file__).resolve().parents[2]
FILE_DATA = FOLDER_PROJECT / "dataset" / "jobs_clean.jsonl"

# Nama collection di Qdrant. Sengaja BEDA dari collection movies.
NAMA_COLLECTION = os.getenv("QDRANT_COLLECTION_NAME")
if not NAMA_COLLECTION:
    raise SystemExit("QDRANT_COLLECTION_NAME belum diisi di file .env")

# Berapa data yang diupload sekali kirim
UKURAN_BATCH = 32


# ---------------------------------------------------------------
# LANGKAH 1 & 2: Baca file dan ubah jadi Document
# ---------------------------------------------------------------
def baca_data(path_file):
    """Baca file JSONL. Hasilnya dua daftar: daftar Document dan daftar ID."""
    daftar_dokumen = []
    daftar_id = []

    # JSONL = satu baris satu data JSON
    with open(path_file, encoding="utf-8") as f:
        for baris in f:
            if not baris.strip():  # lewati baris kosong
                continue

            data = json.loads(baris)  # ubah teks JSON jadi dictionary Python

            # Isi "payload" = info tambahan (kota, gaji, dll.)
            # Kita buang key "text" dari sini karena teksnya
            # sudah kita simpan terpisah sebagai page_content.
            info_tambahan = dict(data["payload"])
            info_tambahan.pop("text", None)

            dokumen = Document(
                page_content=data["text"],  # teks yang akan diubah jadi vector
                metadata=info_tambahan,     # info tambahan, dipakai untuk filter
            )
            daftar_dokumen.append(dokumen)
            # ID sudah disiapkan di preprocessing
            daftar_id.append(data["id"])

    print(f"Selesai baca file: {len(daftar_dokumen)} data")
    return daftar_dokumen, daftar_id


# ---------------------------------------------------------------
# LANGKAH 3: Koneksi ke Qdrant dan model embedding
# ---------------------------------------------------------------
def siapkan_koneksi():
    client = QdrantClient(
        url=os.getenv("QDRANT_URL"),
        api_key=os.getenv("QDRANT_API_KEY"),
    )

    # Embedding = mengubah teks jadi deretan angka (vector)
    # supaya komputer bisa mencari teks yang "mirip artinya".
    embeddings = OpenAIEmbeddings(
        model=os.getenv("EMBEDDING_MODEL"),
        api_key=os.getenv("OPENROUTER_API_KEY"),
        base_url="https://openrouter.ai/api/v1",
        check_embedding_ctx_length=False,  # wajib untuk OpenRouter
    )
    return client, embeddings


# ---------------------------------------------------------------
# LANGKAH 4: Buat collection (seperti "tabel" di database biasa)
# ---------------------------------------------------------------
def buat_collection(client, embeddings):
    # Cek dulu: berapa panjang vector dari model ini?
    # Setiap model punya panjang berbeda (misal 1536 atau 3072).
    panjang_vector = len(embeddings.embed_query("tes"))

    if client.collection_exists(NAMA_COLLECTION):
        print(f"Collection '{NAMA_COLLECTION}' sudah ada, dipakai lagi.")
    else:
        client.create_collection(
            collection_name=NAMA_COLLECTION,
            vectors_config=VectorParams(
                size=panjang_vector,
                distance=Distance.COSINE,  # cara mengukur kemiripan
            ),
        )
        print(
            f"Collection '{NAMA_COLLECTION}' dibuat (panjang vector {panjang_vector}).")

    # Index = "daftar isi" supaya filter cepat.
    # Isi dari metadata disimpan di bawah key "metadata.",
    # makanya nama field diawali "metadata.".
    field_untuk_filter = {
        "metadata.province": PayloadSchemaType.KEYWORD,
        "metadata.city": PayloadSchemaType.KEYWORD,
        "metadata.work_mode": PayloadSchemaType.KEYWORD,
        "metadata.work_type": PayloadSchemaType.KEYWORD,
        "metadata.salary_min": PayloadSchemaType.INTEGER,
        "metadata.salary_max": PayloadSchemaType.INTEGER,
    }
    for nama_field, tipe in field_untuk_filter.items():
        client.create_payload_index(NAMA_COLLECTION, nama_field, tipe)


# ---------------------------------------------------------------
# LANGKAH 5: Upload per batch
# ---------------------------------------------------------------
def upload(client, embeddings, daftar_dokumen, daftar_id):
    vector_store = QdrantVectorStore(
        client=client,
        collection_name=NAMA_COLLECTION,
        embedding=embeddings,
    )

    total = len(daftar_dokumen)
    for awal in range(0, total, UKURAN_BATCH):
        akhir = awal + UKURAN_BATCH

        # Ambil sepotong data: dari urutan 'awal' sampai sebelum 'akhir'
        dokumen_batch = daftar_dokumen[awal:akhir]
        id_batch = daftar_id[awal:akhir]

        # Baris ini: teks -> embedding -> disimpan ke Qdrant
        vector_store.add_documents(documents=dokumen_batch, ids=id_batch)

        print(f"Terupload {min(akhir, total)} dari {total}")


# ---------------------------------------------------------------
# PROGRAM UTAMA: jalankan semua langkah berurutan
# ---------------------------------------------------------------
def main():
    daftar_dokumen, daftar_id = baca_data(FILE_DATA)
    client, embeddings = siapkan_koneksi()
    buat_collection(client, embeddings)
    upload(client, embeddings, daftar_dokumen, daftar_id)

    jumlah = client.count(NAMA_COLLECTION).count
    print(
        f"Selesai! Collection '{NAMA_COLLECTION}' sekarang berisi {jumlah} data.")


if __name__ == "__main__":
    main()
