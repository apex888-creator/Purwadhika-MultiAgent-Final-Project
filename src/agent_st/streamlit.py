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

import base64
import os
import uuid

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


def send_chat(payload: dict) -> dict:
    """
    Kirim pertanyaan ke server.py, kembalikan hasilnya dalam bentuk kamus.
    Kalau gagal, kembalikan pesan error (supaya halaman tidak crash).
    """
    try:
        response = requests.post(
            f"{API_URL}/chat",
            # Nama field di sini HARUS sama dengan ChatRequest di server.py
            json=payload,
            timeout=TIMEOUT,
        )
        response.raise_for_status()
        data = response.json()

        # Nama field di sini HARUS sama dengan ChatResponse di server.py
        return {
            "question": data["question"],
            "answer": data["response"],
            "input_tokens": data["input_tokens"],
            "output_tokens": data["output_tokens"],
            "tool_messages": data["tool_messages"],
            "price": calculate_price(data["input_tokens"], data["output_tokens"]),
        }
    except Exception as error:
        st.error(f"Gagal memanggil API ({API_URL}): {error}")
        return {
            "question": payload["query"] or "(input gagal diproses)",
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


def to_base64(file) -> str:
    """Ubah file menjadi teks base64 supaya bisa dikirim lewat JSON."""
    return base64.b64encode(file.getvalue()).decode()


def build_payload(prompt, history: list) -> dict:
    """Susun data untuk server dari teks, lampiran, dan rekaman."""
    payload = {"query": prompt.text or "", "history": history}
    if prompt.files:
        payload["image_base64"] = to_base64(prompt.files[0])
        payload["image_type"] = prompt.files[0].type
    if prompt.audio:
        payload["audio_base64"] = to_base64(prompt.audio)
    return payload


def speak(message: dict) -> None:
    """Minta suara ke server, simpan di pesan supaya tidak dibuat ulang."""
    try:
        response = requests.post(
            f"{API_URL}/tts", json={"text": message["content"]}, timeout=TIMEOUT)
        response.raise_for_status()
        message["audio"] = base64.b64decode(response.json()["audio_base64"])
    except Exception as error:
        st.error(f"Gagal membuat suara: {error}")


def show_message(number: int, message: dict) -> None:
    """Tampilkan 1 pesan. Jawaban agent punya tombol Dengarkan dan detail."""
    with st.chat_message(message["role"]):
        st.markdown(message["content"])
        if message["role"] != "assistant":
            return
        if st.button("🔊 Dengarkan", key=f"tts_{number}"):
            if "audio" not in message:
                speak(message)
        if "audio" in message:
            st.audio(message["audio"], format="audio/wav")
        # Pesan dari versi lama tidak punya detail, jadi dicek dulu
        if "result" in message:
            show_details(message["result"], message["history"])


# =============================================================
# 3. TAMPILAN HALAMAN
# =============================================================
st.title("Chatbot Olist")
st.caption("Tanya lewat teks, suara, atau foto produk.")

if st.sidebar.button("Hapus riwayat chat"):
    st.session_state.messages = []
    st.session_state.session_id = str(uuid.uuid4())   # sesi Langfuse baru

if "messages" not in st.session_state:
    st.session_state.messages = []

if "session_id" not in st.session_state:
    st.session_state.session_id = str(uuid.uuid4())

# Kotak input: ada tombol lampiran file dan tombol mikrofon
prompt = st.chat_input(
    "Ketik, rekam, atau lampirkan foto...",
    accept_file=True,
    file_type=["jpg", "jpeg", "png", "webp"],
    accept_audio=True,
)

# Kalau user mengirim sesuatu: cek foto -> kirim ke server -> simpan hasil
if prompt:
    if prompt.files and prompt.files[0].size > 5_000_000:
        st.error("Ukuran foto maksimal 5 MB.")
    else:
        history = [
            {"role": m["role"], "content": m["content"]}
            for m in st.session_state.messages[-MAX_HISTORY:]
        ]
        with st.spinner("Agent sedang berpikir..."):
            payload = build_payload(prompt, history)
            payload["session_id"] = st.session_state.session_id
            result = send_chat(payload)
        st.session_state.messages.append(
            {"role": "user", "content": result["question"]})
        st.session_state.messages.append(
            {"role": "assistant", "content": result["answer"],
             "result": result, "history": history})

# Streamlit menjalankan ulang file ini setiap ada klik,
# jadi semua pesan digambar ulang dari session_state.
# (digambar ulang setiap ada tombol diklik)
for number, message in enumerate(st.session_state.messages):
    show_message(number, message)
