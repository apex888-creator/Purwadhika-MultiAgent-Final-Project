"""
Agent UTAMA  ->  agent yang pertama kali berbicara dengan user.

Tugasnya hanya memutuskan:
    - pertanyaan soal produk / review / rekomendasi  -> panggil Agent RAG
    - pertanyaan soal angka / total / rata-rata      -> panggil Agent SQL
    - pertanyaan campuran                            -> panggil keduanya
    - sapaan / obrolan umum                          -> jawab sendiri

Struktur multi-agent:

              USER
               |
         Agent Utama   (prompt Langfuse: "main-agent")
           /       \\
    Agent RAG     Agent SQL
    (Qdrant)      (SQLite)

Cara pakai:
    from agent_st.agent import run_main_agent
    jawaban = run_main_agent("Berapa total penjualan kategori toys?")

Cara tes:
    poetry run python src/agent_st/agent.py
"""

from langfuse import observe

from agent_st.langfuse_client import get_prompt_from_langfuse
from agent_st.llm_client import run_with_tools
from agent_st.rag_agent import run_rag_agent
from agent_st.sql_agent import run_sql_agent

# =============================================================
# 1. PENGATURAN
# =============================================================
PROMPT_NAME = "main-agent"   # nama prompt di Langfuse (harus sama persis)

# Deskripsi 2 tool untuk LLM. Kalimat "description" sangat penting:
# dari situlah LLM memutuskan harus memanggil agent yang mana.
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "ask_rag_agent",
            "description": (
                "Tanya Agent RAG. Gunakan untuk pertanyaan tentang PRODUK: "
                "isi review pelanggan, produk dengan rating bagus, rekomendasi produk, "
                "deskripsi produk per kategori."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {"type": "string", "description": "Pertanyaan lengkap tentang produk."},
                },
                "required": ["question"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ask_sql_agent",
            "description": (
                "Tanya Agent SQL. Gunakan untuk pertanyaan ANGKA / DATA: "
                "total penjualan, jumlah pesanan, rata-rata rating atau harga, "
                "ranking kategori, lokasi seller, status pesanan, lama pengiriman."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {"type": "string", "description": "Pertanyaan lengkap tentang data/angka."},
                },
                "required": ["question"],
            },
        },
    },
]

# Kamus: nama tool -> fungsi Python yang dijalankan
FUNCTIONS = {
    "ask_rag_agent": run_rag_agent,
    "ask_sql_agent": run_sql_agent,
}


# =============================================================
# 2. FUNGSI UTAMA
# =============================================================
@observe(name="main-agent")   # trace induk: agent RAG & SQL muncul di dalamnya
def run_main_agent(question: str, history: list = None) -> str:
    """
    Jawab pertanyaan user.

    question : pertanyaan terbaru dari user
    history  : riwayat chat sebelumnya (opsional), bentuk:
               [{"role": "user", "content": "..."},
                {"role": "assistant", "content": "..."}]
    """
    system_prompt = get_prompt_from_langfuse(PROMPT_NAME)
    return run_with_tools(system_prompt, question, TOOLS, FUNCTIONS, history)


# =============================================================
# 3. TES
# =============================================================
if __name__ == "__main__":
    tes = [
        "Halo!",                                             # dijawab sendiri
        "Produk parfum apa yang reviewnya bagus?",           # -> Agent RAG
        "Berapa total penjualan kategori toys?",             # -> Agent SQL
    ]
    for pertanyaan in tes:
        print("User :", pertanyaan)
        print("Agent:", run_main_agent(pertanyaan))
        print("-" * 40)
