"""
Tiga agent untuk aplikasi pencari lowongan kerja:

    Agent Utama  -> melayani user, memutuskan harus bertanya ke siapa
        |-- Agent RAG -> mencari lowongan berdasarkan ISI/MAKNA (Qdrant)
        |-- Agent SQL -> menjawab pertanyaan ANGKA/statistik (database SQL)

Isi file ini (dari atas ke bawah):
    1. Koneksi (Qdrant, embedding, model LLM)
    2. Agent RAG
    3. Agent SQL
    4. Agent Utama

PERUBAHAN PENTING dibanding versi lama:
    Agent tidak lagi dibuat sekali saat file di-import, tapi dibuat lewat
    fungsi buat_xxx_agent(). Dengan begitu, setiap request ke server
    memakai prompt Langfuse versi terbaru (tanpa restart server).

File lain (server.py) cukup memakai: buat_supervisor_agent dan langfuse_handler
"""

import os

from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from langchain_openai.chat_models import ChatOpenAI
from langchain_openai.embeddings import OpenAIEmbeddings
from langchain_qdrant import QdrantVectorStore
from langfuse.langchain import CallbackHandler
from qdrant_client import QdrantClient
from qdrant_client.models import FieldCondition, Filter, MatchValue, Range

from agent_st.langfuse_client import get_prompt_from_langfuse
from agent_st.sql_database import jalankan_query, pastikan_db_ada, ringkasan_skema

load_dotenv()

# ---------------------------------------------------------------
# 1. KONEKSI
# ---------------------------------------------------------------
langfuse_handler = CallbackHandler()  # untuk memantau agent di Langfuse

NAMA_COLLECTION = os.getenv("QDRANT_COLLECTION_NAME")
if not NAMA_COLLECTION:
    raise SystemExit("QDRANT_COLLECTION_NAME belum diisi di file .env")

qdrant_client = QdrantClient(
    url=os.getenv("QDRANT_URL"),
    api_key=os.getenv("QDRANT_API_KEY"),
)

# PENTING: model embedding di sini harus SAMA dengan saat upload (database.py),
# kalau beda, hasil pencarian jadi ngawur. Makanya sama-sama pakai OpenRouter.
embeddings = OpenAIEmbeddings(
    model=os.getenv("EMBEDDING_MODEL"),
    api_key=os.getenv("OPENROUTER_API_KEY"),
    base_url="https://openrouter.ai/api/v1",
    check_embedding_ctx_length=False,
)

model = ChatOpenAI(
    model=os.getenv("LLM_MODEL"),
    openai_api_key=os.getenv("OPENROUTER_API_KEY"),
    base_url="https://openrouter.ai/api/v1"
)

# Pastikan file database SQL sudah ada (dibuat otomatis kalau belum)
pastikan_db_ada()


# ---------------------------------------------------------------
# 2. AGENT RAG
# ---------------------------------------------------------------
@tool
def cari_lowongan(
    query: str,
    province: str = "",
    city: str = "",
    work_mode: str = "",
    work_type: str = "",
    min_salary: int = 0,
    jumlah: int = 5,
) -> str:
    """Cari lowongan yang paling mirip maknanya dengan query (pencarian semantik).

    query: peran/skill yang dicari, contoh "data analyst SQL Python dashboard".
    province: contoh "Jakarta Raya", "Banten", "Jawa Barat". Kosongkan kalau tidak perlu.
    city: contoh "Surabaya", "Tangerang". Kosongkan kalau tidak perlu.
    work_mode: "remote", "hybrid", atau "unspecified". Kosongkan kalau tidak perlu.
    work_type: "full_time", "contract", "part_time", atau "casual". Kosongkan kalau tidak perlu.
    min_salary: gaji minimal per bulan (rupiah). 0 berarti tanpa filter gaji.
    jumlah: berapa lowongan yang dikembalikan.
    """

    # Susun daftar syarat filter. Hanya yang diisi yang dipakai.
    syarat = []
    if province != "":
        syarat.append(FieldCondition(key="metadata.province",
                      match=MatchValue(value=province)))
    if city != "":
        syarat.append(FieldCondition(key="metadata.city",
                      match=MatchValue(value=city)))
    if work_mode != "":
        syarat.append(FieldCondition(key="metadata.work_mode",
                      match=MatchValue(value=work_mode)))
    if work_type != "":
        syarat.append(FieldCondition(key="metadata.work_type",
                      match=MatchValue(value=work_type)))
    if min_salary > 0:
        syarat.append(FieldCondition(
            key="metadata.salary_max", range=Range(gte=min_salary)))

    filter_qdrant = None
    if len(syarat) > 0:
        filter_qdrant = Filter(must=syarat)

    vector_store = QdrantVectorStore(
        client=qdrant_client,
        collection_name=NAMA_COLLECTION,
        embedding=embeddings,
    )

    # Ambil 4x lebih banyak dulu, karena satu lowongan bisa muncul
    # beberapa kali (per chunk). Duplikat dibuang di bawah.
    hasil_cari = vector_store.similarity_search_with_score(
        query, k=jumlah * 4, filter=filter_qdrant
    )

    daftar_hasil = []
    job_id_sudah_tampil = []
    for dokumen, skor in hasil_cari:
        info = dokumen.metadata

        if info["job_id"] in job_id_sudah_tampil:
            continue  # lowongan ini sudah ditampilkan
        job_id_sudah_tampil.append(info["job_id"])

        gaji = info.get("salary_text") or "tidak dicantumkan"
        teks = (
            f"Lowongan {len(daftar_hasil) + 1} (skor kemiripan {skor:.3f})\n"
            f"- Posisi: {info['job_title']}\n"
            f"- Perusahaan: {info['company_name']}\n"
            f"- Lokasi: {info['location']}\n"
            f"- Jenis kerja: {info['work_type_raw']} | Mode: {info['work_mode']}\n"
            f"- Gaji: {gaji}\n"
            f"- Cuplikan: {dokumen.page_content[:400]}..."
        )
        daftar_hasil.append(teks)

        if len(daftar_hasil) == jumlah:
            break

    if len(daftar_hasil) == 0:
        return "Tidak ada lowongan yang cocok."
    return "\n\n".join(daftar_hasil)


def buat_rag_agent():
    """Buat Agent RAG. Prompt diambil dari Langfuse setiap fungsi ini dipanggil."""
    prompt = get_prompt_from_langfuse("RAG-agent")
    return create_agent(
        model=model,
        tools=[cari_lowongan],
        system_prompt=prompt,
    )


# ---------------------------------------------------------------
# 3. AGENT SQL
# ---------------------------------------------------------------
@tool
def jalankan_sql(sql: str) -> str:
    """Jalankan SATU query SELECT (SQLite) pada tabel jobs dan kembalikan hasilnya.
    Kalau hasilnya diawali 'ERROR:', perbaiki query lalu coba lagi."""
    return jalankan_query(sql)


def buat_sql_agent():
    """Buat Agent SQL. Variabel {{skema}} di prompt diisi dengan skema tabel."""
    skema = ringkasan_skema()
    prompt = get_prompt_from_langfuse("SQL-agent", skema=skema)
    return create_agent(
        model=model,
        tools=[jalankan_sql],
        system_prompt=prompt,
    )


# ---------------------------------------------------------------
# 4. AGENT UTAMA
# Agent RAG dan Agent SQL "dibungkus" jadi tool, supaya Agent Utama
# bisa memanggil keduanya seperti memanggil tool biasa.
# ---------------------------------------------------------------
def tanya_sub_agent(buat_agent, query, history, config):
    """Kirim pertanyaan ke sub-agent, lalu ambil jawaban terakhirnya.

    buat_agent : fungsi pembuat agent (buat_rag_agent atau buat_sql_agent)
    config     : pengaturan dari agent utama. Kita teruskan ke sub-agent
                 supaya di Langfuse jejaknya tersusun rapi di bawah agent utama.
    """
    agent = buat_agent()  # buat agent dengan prompt terbaru

    pesan = f"Riwayat chat: {history}\n\nPermintaan user: {query}"
    hasil = agent.invoke(
        {"messages": [{"role": "user", "content": pesan}]},
        config=config,
    )
    return hasil["messages"][-1].text


# Catatan: parameter "config" diisi otomatis oleh LangChain.
# LLM tidak melihatnya, jadi tidak perlu ditulis di docstring.
@tool
def tanya_agent_rag(query: str, history: str, config: RunnableConfig) -> str:
    """Cari lowongan berdasarkan isi/makna: skill, tanggung jawab, kualifikasi, jenis peran.
    Pakai saat user ingin MENEMUKAN atau minta REKOMENDASI lowongan.

    query: permintaan user, ditulis lengkap.
    history: ringkasan singkat percakapan sebelumnya.
    """
    return tanya_sub_agent(buat_rag_agent, query, history, config)


@tool
def tanya_agent_sql(query: str, history: str, config: RunnableConfig) -> str:
    """Jawab pertanyaan ANGKA/statistik: jumlah, rata-rata gaji, ranking, filter
    lokasi/jenis kerja/gaji. Pakai saat user menanyakan data atau angka lowongan.

    query: pertanyaan user, ditulis lengkap.
    history: ringkasan singkat percakapan sebelumnya.
    """
    return tanya_sub_agent(buat_sql_agent, query, history, config)


def buat_supervisor_agent():
    """Buat Agent Utama. Panggil fungsi ini di dalam endpoint server."""
    prompt = get_prompt_from_langfuse("main-agent")
    return create_agent(
        model=model,
        tools=[tanya_agent_rag, tanya_agent_sql],
        system_prompt=prompt,
    )
