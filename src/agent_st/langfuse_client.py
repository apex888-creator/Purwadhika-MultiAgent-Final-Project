"""
File pembantu: mengambil system prompt dari Langfuse.

Cara pakai di file lain:
    from agent_st.langfuse_client import get_prompt_from_langfuse

    teks = get_prompt_from_langfuse("main-agent")
    teks = get_prompt_from_langfuse("SQL-agent", skema="isi skema di sini")
"""

from dotenv import load_dotenv
from langfuse import get_client

# Baca file .env (isinya kunci rahasia Langfuse)
load_dotenv()

# Buat koneksi ke Langfuse (cukup sekali)
langfuse = get_client()


def get_prompt_from_langfuse(prompt_name, label="production", **variabel):
    """Ambil prompt dari Langfuse lalu kembalikan teksnya.

    prompt_name : nama prompt di Langfuse, contoh "main-agent"
    label       : versi prompt yang dipakai, biasanya "production"
    variabel    : isi untuk {{...}} di prompt, contoh skema="..."
    """

    # Langkah 1: ambil prompt dari Langfuse
    prompt = langfuse.get_prompt(prompt_name, label=label)

    # Langkah 2: isi variabel {{...}} dengan nilai yang kita kirim
    hasil = prompt.compile(**variabel)

    # Langkah 3a: kalau prompt bertipe "text", hasilnya sudah berupa teks
    if isinstance(hasil, str):
        return hasil

    # Langkah 3b: kalau prompt bertipe "chat", hasilnya daftar pesan.
    # Kita cari pesan yang role-nya "system".
    for pesan in hasil:
        if pesan["role"] == "system":
            return pesan["content"]

    # Langkah 4: kalau sampai sini, berarti tidak ada pesan system
    raise ValueError(
        f"Prompt '{prompt_name}' tidak punya pesan role 'system'.")
