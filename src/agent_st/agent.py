"""
Agent UTAMA  ->  agent yang pertama kali berbicara dengan user.

Tugasnya hanya memilih alat yang tepat:
    - review / penjelasan produk     -> Agent RAG
    - angka / total / rata-rata      -> Agent SQL
    - cari / rekomendasi produk      -> alat di product_tools.py
    - sapaan / obrolan umum          -> jawab sendiri

              USER
               |
          Agent Utama
        /      |       \\
  Agent RAG  Agent SQL  Product Tools

Cara pakai:
    from agent_st.agent import run_main_agent
    jawaban = run_main_agent("Berapa total penjualan kategori toys?")

Cara tes:
    poetry run python src/agent_st/agent.py
"""

from langfuse import observe

from agent_st.langfuse_client import get_prompt_from_langfuse
from agent_st.llm_client import run_with_tools
from agent_st.product_tools import PRODUCT_FUNCTIONS, PRODUCT_TOOLS, make_tool
from agent_st.rag_agent import run_rag_agent
from agent_st.sql_agent import run_sql_agent

# =============================================================
# 1. PENGATURAN
# =============================================================
PROMPT_NAME = "main-agent"   # nama prompt di Langfuse (harus sama persis)

# Agent Utama punya 5 alat:
#   - 2 alat di file ini : Agent RAG dan Agent SQL
#   - 3 alat produk      : ada di product_tools.py


def make_agent_tool(name: str, description: str) -> dict:
    """Bungkus 1 agent menjadi alat. Semua agent menerima 1 input: question."""
    inputs = {"question": {"type": "string",
                           "description": "Pertanyaan lengkap."}}
    return make_tool(name, description, inputs, ["question"])


# LLM memilih alat dari kalimat deskripsi ini, jadi tulis dengan jelas
RAG_TOOL = make_agent_tool(
    "ask_rag_agent",
    "Tanya Agent RAG tentang isi review pelanggan dan penjelasan produk.",
)

SQL_TOOL = make_agent_tool(
    "ask_sql_agent",
    "Tanya Agent SQL untuk angka / data: total penjualan, jumlah pesanan, "
    "rata-rata rating atau harga, ranking kategori, lokasi seller, "
    "status pesanan, lama pengiriman.",
)

# Daftar semua alat (+ artinya digabung)
TOOLS = [RAG_TOOL, SQL_TOOL] + PRODUCT_TOOLS

# Kamus: nama alat -> fungsi Python. Tanda ** artinya "masukkan semua isinya"
FUNCTIONS = {
    "ask_rag_agent": run_rag_agent,
    "ask_sql_agent": run_sql_agent,
    **PRODUCT_FUNCTIONS,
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
