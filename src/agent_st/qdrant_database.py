"""
Vector database (Qdrant) untuk Agent RAG.

File ini punya 2 tugas:
    1. upload_documents() : upload dokumen ke Qdrant (dijalankan 1x saja)
    2. search_products()  : cari produk (dipakai Agent RAG)

Cara menjalankan:
    python src/agent_st/qdrant_database.py          -> upload data
    python src/agent_st/qdrant_database.py --test   -> tes pencarian
"""

import json
import os
import sys
import uuid
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams

load_dotenv()  # baca file .env

# =============================================================
# 1. PENGATURAN
# =============================================================
PROJECT_ROOT = Path(__file__).resolve().parents[2]
RAG_PATH = PROJECT_ROOT / "data" / "processed" / "olist_rag_documents.jsonl"

COLLECTION_NAME = "olist_products"
EMBEDDING_MODEL = "text-embedding-3-small"
VECTOR_SIZE = 1536   # ukuran angka untuk model di atas
BATCH_SIZE = 100     # upload 100 dokumen sekali jalan

qdrant = QdrantClient(url=os.getenv("QDRANT_URL"),
                      api_key=os.getenv("QDRANT_API_KEY"))
openai_client = OpenAI()


# =============================================================
# 2. TEKS -> ANGKA
# =============================================================
def embed(texts: list) -> list:
    """Ubah daftar teks menjadi daftar angka (embedding)."""
    response = openai_client.embeddings.create(
        model=EMBEDDING_MODEL, input=texts)
    return [item.embedding for item in response.data]


# =============================================================
# 3. UPLOAD DOKUMEN (cukup dijalankan 1x)
# =============================================================
def upload_documents() -> None:
    """Baca file JSONL lalu upload ke Qdrant."""
    # Buat collection (seperti tabel) kalau belum ada
    if not qdrant.collection_exists(COLLECTION_NAME):
        qdrant.create_collection(
            collection_name=COLLECTION_NAME,
            vectors_config=VectorParams(
                size=VECTOR_SIZE, distance=Distance.COSINE),
        )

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
