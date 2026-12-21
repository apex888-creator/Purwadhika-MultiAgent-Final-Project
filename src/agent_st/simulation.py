"""
simulation.py  -  Tampilan Streamlit (halaman chat untuk user).

Alurnya:
    User ketik pertanyaan -> simulation.py -> server.py (/chat) -> agent
    User melihat jawaban  <- simulation.py <- server.py

File ini TIDAK memanggil agent langsung. Semua lewat Rest API (server.py),
jadi bisa dipakai untuk server di laptop maupun server di cloud.

Cara menjalankan (server.py harus sudah menyala lebih dulu):
    poetry run streamlit run src/agent_st/simulation.py

Alamat server diatur di file .env:
    API_URL=http://localhost:8080          (di laptop)
    API_URL=https://nama-service.run.app   (setelah deploy ke cloud)
"""

import os

import requests
import streamlit as st
from dotenv import load_dotenv

load_dotenv()

# =============================================================
# 1. PENGATURAN
# =============================================================
API_URL = os.getenv("API_URL", "http://localhost:8080")

MAX_HISTORY = 20    # jumlah pesan terakhir yang dikirim sebagai riwayat
TIMEOUT = 130       # detik; agent bisa memanggil beberapa tool, jadi cukup lama

# Perkiraan biaya (hanya perkiraan, sesuaikan dengan model yang dipakai).
# Angka di bawah = harga gpt-4o-mini per 1 juta token, dalam USD.
USD_TO_IDR = 17_000
PRICE_INPUT_PER_MILLION = 0.15
PRICE_OUTPUT_PER_MILLION = 0.60


# =============================================================
# 2. FUNGSI KECIL (1 fungsi = 1 pekerjaan)
# =============================================================
def calculate_price(input_tokens: int, output_tokens: int) -> float:
    """Hitung perkiraan biaya dalam Rupiah."""
    usd = (input_tokens * PRICE_INPUT_PER_MILLION
           + output_tokens * PRICE_OUTPUT_PER_MILLION) / 1_000_000
    return usd * USD_TO_IDR


def format_history(history: list) -> str:
    """Ubah riwayat chat jadi teks, hanya untuk ditampilkan di layar."""
    if not history:
        return "(belum ada riwayat)"
    return "\n".join(f'{msg["role"]}: {msg["content"]}' for msg in history)


def send_chat(question: str, history: list) -> dict:
    """
    Kirim pertanyaan ke server.py, kembalikan hasilnya dalam bentuk kamus.
    Kalau gagal, kembalikan pesan error (supaya halaman tidak crash).
    """
    try:
        response = requests.post(
            f"{API_URL}/chat",
            # Nama field di sini HARUS sama dengan ChatRequest di server.py
            json={"query": question, "history": history},
            timeout=TIMEOUT,
        )
        response.raise_for_status()
        data = response.json()

        # Nama field di sini HARUS sama dengan ChatResponse di server.py
        return {
            "answer": data["response"],
            "input_tokens": data["input_tokens"],
            "output_tokens": data["output_tokens"],
            "tool_messages": data["tool_messages"],
            "price": calculate_price(data["input_tokens"], data["output_tokens"]),
        }
    except Exception as error:
        st.error(f"Gagal memanggil API ({API_URL}): {error}")
        return {
            "answer": "Maaf, terjadi error saat menghubungi server.",
            "input_tokens": 0,
            "output_tokens": 0,
            "tool_messages": [],
            "price": 0,
        }


def show_details(result: dict, history: list) -> None:
    """Tampilkan 3 kotak detail: tool, riwayat, dan pemakaian token."""
    with st.expander("**Tool Calls:**"):
        if result["tool_messages"]:
            for note in result["tool_messages"]:
                st.code(note)
        else:
            st.write("Tidak ada tool yang dipanggil.")

    with st.expander("**History Chat:**"):
        st.code(format_history(history))

    with st.expander("**Usage Details:**"):
        st.code(
            f'input token  : {result["input_tokens"]}\n'
            f'output token : {result["output_tokens"]}\n'
            f'perkiraan biaya : Rp {result["price"]:,.2f}'
        )


# =============================================================
# 3. TAMPILAN HALAMAN
# =============================================================
st.title("Chatbot Olist")
st.caption(
    "Tanya soal produk & review (Agent RAG) atau angka penjualan (Agent SQL).")

# Tombol di sidebar untuk mengulang percakapan dari awal
if st.sidebar.button("Hapus riwayat chat"):
    st.session_state.messages = []

# Siapkan tempat menyimpan riwayat chat (hanya sekali, saat halaman pertama dibuka)
if "messages" not in st.session_state:
    st.session_state.messages = []

# Tampilkan semua pesan sebelumnya
for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])

# Kotak input di bagian bawah. Kode di dalam "if" jalan saat user menekan Enter.
if prompt := st.chat_input("Tanya apa saja tentang produk Olist..."):

    # Langkah 1: ambil riwayat SEBELUM pertanyaan baru ditambahkan
    history = st.session_state.messages[-MAX_HISTORY:]

    # Langkah 2: tampilkan & simpan pertanyaan user
    with st.chat_message("user"):
        st.markdown(prompt)
    st.session_state.messages.append({"role": "user", "content": prompt})

    # Langkah 3: kirim ke server, tampilkan & simpan jawaban
    with st.chat_message("assistant"):
        with st.spinner("Agent sedang berpikir..."):
            result = send_chat(prompt, history)
        st.markdown(result["answer"])
    st.session_state.messages.append(
        {"role": "assistant", "content": result["answer"]})

    # Langkah 4: tampilkan detail (tool, riwayat, token)
    show_details(result, history)
