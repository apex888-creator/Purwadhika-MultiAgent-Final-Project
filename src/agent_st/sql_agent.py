"""
Agent SQL  ->  menjawab pertanyaan ANGKA / DATA
(total penjualan, jumlah pesanan, rata-rata rating, harga, kota seller, dll)
dengan menulis query SQL ke database olist.db.

Alur kerja:
    1. Ambil system prompt dari Langfuse   (prompt: "SQL-agent", variabel {{skema}})
    2. LLM menulis query SQL dan memanggil tool run_sql_query
    3. Kalau query error, LLM melihat pesan errornya lalu memperbaiki sendiri
    4. LLM menjawab berdasarkan hasil query

Cara pakai:
    from agent_st.sql_agent import run_sql_agent
    jawaban = run_sql_agent("Berapa total penjualan kategori toys?")

Cara tes:
    poetry run python src/agent_st/sql_agent.py
"""

from langfuse import observe

from agent_st.langfuse_client import get_prompt_from_langfuse
from agent_st.llm_client import run_with_tools
from agent_st.sql_database import SCHEMA_DESCRIPTION, run_sql_query

# =============================================================
# 1. PENGATURAN
# =============================================================
PROMPT_NAME = "SQL-agent"   # nama prompt di Langfuse (harus sama persis)

# Deskripsi tool untuk LLM
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "run_sql_query",
            "description": "Jalankan query SELECT pada tabel olist_sales dan kembalikan hasilnya.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Query SQL (hanya SELECT)."},
                },
                "required": ["query"],
            },
        },
    }
]

# Kamus: nama tool -> fungsi Python yang dijalankan
FUNCTIONS = {"run_sql_query": run_sql_query}


# =============================================================
# 2. FUNGSI UTAMA
# =============================================================
@observe(name="sql-agent")   # tercatat sebagai 1 langkah di trace Langfuse
def run_sql_agent(question: str) -> str:
    """Jawab pertanyaan data memakai SQL."""
    system_prompt = get_prompt_from_langfuse(
        PROMPT_NAME,
        skema=SCHEMA_DESCRIPTION,   # mengisi {{skema}} di prompt Langfuse
    )
    return run_with_tools(system_prompt, question, TOOLS, FUNCTIONS)


# =============================================================
# 3. TES
# =============================================================
if __name__ == "__main__":
    print(run_sql_agent("Berapa total penjualan untuk 5 kategori produk terbesar?"))
