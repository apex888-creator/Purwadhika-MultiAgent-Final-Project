"""
Agent RAG  ->  menjawab pertanyaan tentang PRODUK
(kategori, review pelanggan, rating, kota seller) dari dokumen di Qdrant.

Alur kerja (3 langkah):
    1. Ambil system prompt dari Langfuse   (prompt: "RAG-agent")
    2. Cari produk yang mirip di Qdrant
    3. LLM menjawab memakai hasil pencarian

Cara pakai:
    from agent_st.rag_agent import run_rag_agent
    jawaban = run_rag_agent("Produk parfum apa yang ratingnya bagus?")

Cara tes:
    poetry run python src/agent_st/rag_agent.py
"""

from langfuse import observe

from agent_st.langfuse_client import get_prompt_from_langfuse
from agent_st.llm_client import chat
from agent_st.qdrant_database import search_products

# =============================================================
# 1. PENGATURAN
# =============================================================
PROMPT_NAME = "RAG-agent"   # nama prompt di Langfuse (harus sama persis)
TOP_K = 5                   # jumlah produk yang diambil dari Qdrant


# =============================================================
# 2. FUNGSI KECIL (1 fungsi = 1 pekerjaan)
# =============================================================
def build_user_message(question: str, products: str) -> str:
    """Gabungkan pertanyaan dan data produk menjadi 1 pesan untuk LLM."""
    return (
        f"Pertanyaan:\n{question}\n\n"
        f"Data produk dari database:\n{products}"
    )


# =============================================================
# 3. FUNGSI UTAMA
# =============================================================
@observe(name="rag-agent")   # tercatat sebagai 1 langkah di trace Langfuse
def run_rag_agent(question: str) -> str:
    """Jawab pertanyaan produk memakai RAG."""
    # Langkah 1: prompt dari Langfuse
    system_prompt = get_prompt_from_langfuse(PROMPT_NAME)

    # Langkah 2: cari produk relevan
    products = search_products(question, top_k=TOP_K)

    # Langkah 3: LLM menjawab
    return chat(system_prompt, build_user_message(question, products))


# =============================================================
# 4. TES
# =============================================================
if __name__ == "__main__":
    print(run_rag_agent("Produk parfum apa yang ratingnya bagus?"))
