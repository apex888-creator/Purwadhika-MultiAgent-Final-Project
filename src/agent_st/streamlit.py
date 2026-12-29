"""
streamlit.py  -  Tampilan halaman chat.

Alurnya:
    User -> streamlit.py -> server.py (/chat) -> agent

Cara menjalankan (server.py harus sudah menyala):
    poetry run streamlit run src/agent_st/streamlit.py

Cara baca file ini:
    1. Pengaturan
    2. Bicara dengan server
    3. Fungsi tampilan
    4. Halaman utama (program mulai berjalan di sini)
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
MAX_HISTORY = 20          # jumlah pesan lama yang dikirim ke server
TIMEOUT = 130             # detik
MAX_PHOTO_SIZE = 5_000_000  # byte (5 MB)

# Perkiraan biaya (harga gpt-4o-mini per 1 juta token, USD)
USD_TO_IDR = 17_000
PRICE_INPUT = 0.15
PRICE_OUTPUT = 0.60

# Tombol contoh di halaman awal: label -> pertanyaan
EXAMPLES = {
    "⭐ Produk terpopuler": "Rekomendasikan produk terbaik.",
    "💬 Isi review": "Produk parfum apa yang reviewnya bagus?",
    "📊 Data penjualan": "Berapa total penjualan kategori toys?",
    "🔎 Cari produk": "Carikan mainan anak dengan harga di bawah R$ 100.",
}

# Sedikit CSS untuk merapikan tampilan (boleh dihapus, aplikasi tetap jalan)
STYLE = """
<style>
.block-container { max-width: 820px; padding-top: 3rem; }
.hero {
    background: linear-gradient(120deg, #0f4c5c, #17806d);
    color: white; border-radius: 16px;
    padding: 1.4rem 1.6rem; margin-bottom: 1.2rem;
}
.hero h1 { color: white; font-size: 1.8rem; padding: 0; margin: 0; }
.hero p { margin: .4rem 0 0; opacity: .9; }
</style>
"""


# =============================================================
# 2. BICARA DENGAN SERVER
# =============================================================
def server_is_online() -> bool:
    """Cek apakah server.py menyala."""
    try:
        return requests.get(f"{API_URL}/health", timeout=3).ok
    except requests.RequestException:
        return False


def send_chat(payload: dict) -> dict:
    """Kirim pertanyaan ke server, kembalikan jawabannya."""
    response = requests.post(f"{API_URL}/chat", json=payload, timeout=TIMEOUT)
    response.raise_for_status()
    return response.json()


def get_audio(text: str) -> bytes:
    """Minta server membacakan teks."""
    response = requests.post(
        f"{API_URL}/tts", json={"text": text}, timeout=TIMEOUT)
    response.raise_for_status()
    return base64.b64decode(response.json()["audio_base64"])


def to_base64(file) -> str:
    """Ubah file menjadi teks supaya bisa dikirim lewat JSON."""
    return base64.b64encode(file.getvalue()).decode()


def calculate_price(input_tokens: int, output_tokens: int) -> float:
    """Perkiraan biaya dalam Rupiah."""
    usd = (input_tokens * PRICE_INPUT
           + output_tokens * PRICE_OUTPUT) / 1_000_000
    return usd * USD_TO_IDR


# =============================================================
# 3. FUNGSI TAMPILAN
# =============================================================
def safe_markdown(text: str) -> None:
    """Tampilkan teks. Tanda $ diamankan supaya 'R$' tidak jadi rumus."""
    st.markdown(text.replace("$", "\\$"))


def reset_chat() -> None:
    """Mulai percakapan baru."""
    st.session_state.messages = []
    st.session_state.session_id = str(uuid.uuid4())


def pick_example(question: str) -> None:
    """Simpan contoh pertanyaan yang diklik."""
    st.session_state.example = question


def show_sidebar() -> None:
    """Menu samping: status server, ringkasan pemakaian, tombol reset."""
    with st.sidebar:
        st.header("🛍️ Asisten Olist")

        if server_is_online():
            st.success("Server terhubung")
        else:
            st.error("Server belum terhubung. Jalankan server.py dulu.")

        # Jumlahkan pemakaian dari semua jawaban
        results = [m["result"] for m in st.session_state.messages
                   if "result" in m]
        tokens = sum(r["input_tokens"] + r["output_tokens"] for r in results)
        price = sum(calculate_price(r["input_tokens"], r["output_tokens"])
                    for r in results)

        left, right = st.columns(2)
        left.metric("Total token", f"{tokens:,}")
        right.metric("Biaya (Rp)", f"{price:,.2f}")

        st.button("🗑️ Chat baru", on_click=reset_chat, width="stretch")
        st.caption("Harga produk memakai Real Brasil (R$).")


def show_welcome() -> None:
    """Contoh pertanyaan, hanya muncul saat chat masih kosong."""
    st.subheader("Mau mulai dari mana?")
    columns = st.columns(2)
    for number, (label, question) in enumerate(EXAMPLES.items()):
        columns[number % 2].button(
            label, help=question, width="stretch",
            on_click=pick_example, args=(question,))


def show_details(message: dict) -> None:
    """Detail teknis: tool, riwayat, dan token (dalam bentuk tab)."""
    result = message["result"]

    with st.expander("🔍 Lihat proses di balik jawaban"):
        tab_tool, tab_history, tab_usage = st.tabs(
            ["Tool", "Riwayat", "Token"])

        with tab_tool:
            if not result["tool_messages"]:
                st.write("Tidak ada tool yang dipanggil.")
            for note in result["tool_messages"]:
                st.code(note, wrap_lines=True)

        with tab_history:
            if not message["history"]:
                st.write("Belum ada riwayat.")
            for old in message["history"]:
                st.text(f'{old["role"]}: {old["content"]}')

        with tab_usage:
            price = calculate_price(
                result["input_tokens"], result["output_tokens"])
            first, second, third = st.columns(3)
            first.metric("Input", f'{result["input_tokens"]:,}')
            second.metric("Output", f'{result["output_tokens"]:,}')
            third.metric("Biaya (Rp)", f"{price:,.2f}")


def show_message(number: int, message: dict) -> None:
    """Tampilkan 1 pesan."""
    avatar = "🧑" if message["role"] == "user" else "🛍️"

    with st.chat_message(message["role"], avatar=avatar):
        if "image" in message:
            st.image(message["image"], width=220)
        safe_markdown(message["content"])

        # Tombol suara dan detail hanya untuk jawaban yang berhasil
        if "result" not in message:
            return

        if st.button("🔊 Dengarkan", key=f"tts_{number}"):
            try:
                with st.spinner("Membuat suara..."):
                    message["audio"] = get_audio(message["content"])
            except Exception as error:
                st.error(f"Gagal membuat suara: {error}")
        if "audio" in message:
            st.audio(message["audio"], format="audio/wav")

        show_details(message)


def process_input(text: str, photo=None, audio=None) -> None:
    """Kirim input user ke server, lalu simpan ke riwayat chat."""
    # Pesan yang gagal tidak ikut dikirim sebagai riwayat
    history = [
        {"role": m["role"], "content": m["content"]}
        for m in st.session_state.messages
        if not m.get("failed")
    ][-MAX_HISTORY:]

    # Nama field harus sama dengan ChatRequest di server.py
    payload = {
        "query": text,
        "history": history,
        "session_id": st.session_state.session_id,
    }
    user_message = {"role": "user",
                    "content": text or "(foto / rekaman suara)"}

    if photo:
        payload["image_base64"] = to_base64(photo)
        payload["image_type"] = photo.type
        user_message["image"] = photo.getvalue()
    if audio:
        payload["audio_base64"] = to_base64(audio)

    # Tampilkan pesan user dulu supaya tidak terasa menunggu
    with st.chat_message("user", avatar="🧑"):
        if photo:
            st.image(photo, width=220)
        safe_markdown(user_message["content"])

    try:
        with st.spinner("Sedang mencari jawaban..."):
            data = send_chat(payload)
        user_message["content"] = data["question"]
        answer = {"role": "assistant", "content": data["response"],
                  "result": data, "history": history}
    except Exception as error:
        user_message["failed"] = True
        answer = {"role": "assistant", "failed": True,
                  "content": f"Gagal mendapat jawaban. Coba lagi.\n\n`{error}`"}

    st.session_state.messages += [user_message, answer]
    st.rerun()   # gambar ulang halaman, termasuk angka di sidebar


# =============================================================
# 4. HALAMAN UTAMA
# =============================================================
st.set_page_config(page_title="Asisten Olist", page_icon="🛍️")
st.markdown(STYLE, unsafe_allow_html=True)

# session_state = "ingatan" Streamlit selama halaman dibuka
if "messages" not in st.session_state:
    reset_chat()

show_sidebar()

st.markdown(
    '<div class="hero"><h1>Asisten Belanja Olist</h1>'
    "<p>Tanya produk, review, atau data penjualan lewat teks, suara, "
    "atau foto.</p></div>",
    unsafe_allow_html=True,
)

prompt = st.chat_input(
    "Ketik, rekam, atau lampirkan foto...",
    accept_file=True,
    file_type=["jpg", "jpeg", "png", "webp"],
    accept_audio=True,
)
example = st.session_state.pop("example", None)

for number, message in enumerate(st.session_state.messages):
    show_message(number, message)

if prompt:
    photo = prompt.files[0] if prompt.files else None
    if photo and photo.size > MAX_PHOTO_SIZE:
        st.error("Ukuran foto maksimal 5 MB.")
    else:
        process_input(prompt.text or "", photo, prompt.audio)
elif example:
    process_input(example)
elif not st.session_state.messages:
    show_welcome()
