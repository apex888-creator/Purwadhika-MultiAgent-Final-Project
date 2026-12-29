"""
Vector database (Qdrant) untuk Agent RAG.

File ini punya 2 tugas:
    1. upload_documents() : upload dokumen ke Qdrant (dijalankan 1x saja)
    2. search_products()  : cari produk (dipakai Agent RAG)

Cara menjalankan:
    poetry run python src/agent_st/qdrant_database.py          -> upload data
    poetry run python src/agent_st/qdrant_database.py --test   -> tes pencarian
"""

import json
import os
import sys
import uuid
from pathlib import Path

from dotenv import load_dotenv
from langfuse import observe
from langfuse.openai import OpenAI   # embedding ikut tercatat di Langfuse
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams

# =============================================================
# 1. PENGATURAN
# =============================================================
PROJECT_ROOT = Path(__file__).resolve().parents[2]
RAG_PATH = PROJECT_ROOT / "data" / "processed" / "olist_rag_documents.jsonl"

# Baca file .env yang ada di folder utama project
load_dotenv(PROJECT_ROOT / ".env")

QDRANT_URL = os.getenv("QDRANT_URL")
QDRANT_API_KEY = os.getenv("QDRANT_API_KEY")
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")

# Kalau di .env kosong, pakai nilai bawaan (setelah tanda "or")
COLLECTION_NAME = os.getenv("QDRANT_COLLECTION_NAME")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL")

# OpenRouter butuh nama model dengan awalan penyedia, contoh: openai/...
# Kalau di .env belum ada awalan, kita tambahkan otomatis.
if "/" not in EMBEDDING_MODEL:
    EMBEDDING_MODEL = "openai/" + EMBEDDING_MODEL

BATCH_SIZE = 100  # upload 100 dokumen sekali jalan

# Cek dulu: kalau ada variabel .env yang kosong, beri pesan yang jelas
for name, value in [("QDRANT_URL", QDRANT_URL),
                    ("QDRANT_API_KEY", QDRANT_API_KEY),
                    ("OPENROUTER_API_KEY", OPENROUTER_API_KEY)]:
    if not value:
        raise ValueError(f"Variabel {name} belum diisi di file .env")

# Sambungan ke Qdrant
qdrant = QdrantClient(url=QDRANT_URL, api_key=QDRANT_API_KEY)

# Sambungan ke OpenRouter (cara pakainya sama dengan OpenAI,
# hanya alamat server dan kuncinya berbeda)
embedding_client = OpenAI(
    api_key=OPENROUTER_API_KEY,
    base_url="https://openrouter.ai/api/v1",
)


# =============================================================
# 2. TEKS -> ANGKA
# =============================================================
def embed(texts: list) -> list:
    """Ubah daftar teks menjadi daftar angka (embedding)."""
    response = embedding_client.embeddings.create(
        model=EMBEDDING_MODEL, input=texts)
    return [item.embedding for item in response.data]


# =============================================================
# 3. UPLOAD DOKUMEN (cukup dijalankan 1x)
# =============================================================
def upload_documents() -> None:
    """Baca file JSONL lalu upload ke Qdrant."""
    # Buat collection (seperti tabel) kalau belum ada
    if not qdrant.collection_exists(COLLECTION_NAME):
        # Ukuran angka tiap model berbeda, jadi kita cek langsung
        # dengan mengubah 1 teks percobaan.
        vector_size = len(embed(["tes"])[0])
        qdrant.create_collection(
            collection_name=COLLECTION_NAME,
            vectors_config=VectorParams(
                size=vector_size, distance=Distance.COSINE),
        )
        print(f"Collection '{COLLECTION_NAME}' dibuat (ukuran {vector_size})")

    # Baca dokumen (1 baris = 1 dokumen)
    documents = []
    with open(RAG_PATH, encoding="utf-8") as file:
        for line in file:
            if line.strip():
                documents.append(json.loads(line))
    print(f"Jumlah dokumen: {len(documents)}")

    # Upload per 100 dokumen
    for start in range(0, len(documents), BATCH_SIZE):
        batch = documents[start:start + BATCH_SIZE]
        vectors = embed([doc["document_text"] for doc in batch])

        points = []
        for doc, vector in zip(batch, vectors):
            points.append(PointStruct(
                # ID dibuat dari product_id, jadi kalau dijalankan ulang
                # data tidak dobel
                id=str(uuid.uuid5(uuid.NAMESPACE_DNS, doc["product_id"])),
                vector=vector,
                payload=doc,   # seluruh data dokumen ikut disimpan
            ))
        qdrant.upsert(collection_name=COLLECTION_NAME, points=points)
        print(f"  terupload: {start + len(batch)}")


# =============================================================
# 4. CARI PRODUK (dipakai Agent RAG)
# =============================================================
@observe(as_type="retriever")
def search_products(question: str, top_k: int = 5) -> str:
    """Cari produk yang paling mirip dengan pertanyaan, hasilnya berupa teks."""
    hasil = qdrant.query_points(
        collection_name=COLLECTION_NAME,
        query=embed([question])[0],
        limit=top_k,
    )

    if len(hasil.points) == 0:
        return "Tidak ada produk yang cocok."

    lines = []
    for number, point in enumerate(hasil.points, start=1):
        lines.append(f"[{number}] product_id: {point.payload['product_id']}")
        lines.append(point.payload["document_text"])
        lines.append("")
    return "\n".join(lines)


# =============================================================
# 5. RUN
# =============================================================
if __name__ == "__main__":
    if "--test" in sys.argv:
        print(search_products("parfum dengan rating bagus", top_k=3))
    else:
        upload_documents()
