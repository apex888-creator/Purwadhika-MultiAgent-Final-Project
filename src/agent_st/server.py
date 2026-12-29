"""
server.py  -  "Pintu depan" aplikasi (Rest API).

Alurnya:
    Streamlit (simulation.py) --kirim pertanyaan--> server.py --panggil--> agent.py
    Streamlit (simulation.py) <--terima jawaban---- server.py <--hasil---- agent.py

Tugas file ini hanya 4 hal:
    1. Menyalakan server (FastAPI)
    2. Menerima pertanyaan dari Streamlit lewat alamat /chat
    3. Meneruskan pertanyaan ke Agent Utama
    4. Mengirim jawaban + info token + hasil tool kembali ke Streamlit

Cara menjalankan (dari folder utama project):
    poetry run uvicorn agent_st.server:app --reload --port 8080
Lalu buka http://localhost:8080/docs untuk mencoba.
"""

import logging
import os
from contextlib import asynccontextmanager
from typing import List

from fastapi import FastAPI, HTTPException
from langfuse import get_client, observe
from pydantic import BaseModel

from agent_st.agent import run_main_agent
from agent_st.llm_client import start_usage_tracking
from agent_st.multimodal import audio_to_text, image_to_text, text_to_audio

# Supaya pesan proses muncul di terminal (berguna saat mencari error)
logging.basicConfig(level="INFO")
logger = logging.getLogger("agent_st.server")


# =============================================================
# 1. STARTUP & SHUTDOWN
# =============================================================
# Kode sebelum "yield" jalan SEKALI saat server menyala.
# Kode setelah "yield" jalan SEKALI saat server dimatikan.
@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Server menyala.")
    yield
    # Saat server dimatikan: kirim sisa catatan (trace) ke Langfuse
    try:
        get_client().flush()
    except Exception:
        logger.exception("Gagal mengirim sisa trace ke Langfuse")


app = FastAPI(title="Olist Multi-Agent API", lifespan=lifespan)


# =============================================================
# 2. BENTUK DATA
#    Ini "formulir" yang HARUS cocok dengan simulation.py.
#    Kalau nama field di sini diubah, simulation.py juga harus diubah.
# =============================================================
class Message(BaseModel):
    """1 pesan dalam riwayat chat."""
    role: str       # "user" atau "assistant"
    content: str    # isi pesan


class ChatRequest(BaseModel):
    """Data yang DITERIMA dari Streamlit."""
    query: str = ""                  # pertanyaan teks (boleh kosong)
    image_base64: str = ""           # foto (opsional)
    image_type: str = "image/jpeg"   # jenis foto
    audio_base64: str = ""           # rekaman suara WAV (opsional)
    history: List[Message] = []      # riwayat chat sebelumnya (boleh kosong)
    session_id: str = ""             # penanda percakapan (untuk Langfuse)


class ChatResponse(BaseModel):
    """Data yang DIKIRIM ke Streamlit."""
    question: str                # pertanyaan dalam bentuk teks
    response: str                # jawaban akhir
    input_tokens: int            # jumlah token masuk
    output_tokens: int           # jumlah token keluar
    tool_messages: List[str]     # catatan tool yang dipanggil


class SpeechRequest(BaseModel):
    """Teks yang mau dibacakan."""
    text: str


def build_question(data: ChatRequest) -> str:
    """
    Ubah semua input menjadi 1 pertanyaan teks.
    Contoh hasil: teks ketikan + isi rekaman + penjelasan foto.
    """
    parts = []

    if data.query.strip():                       # 1. teks ketikan
        parts.append(data.query.strip())

    if data.audio_base64:                        # 2. rekaman suara
        parts.append(audio_to_text(data.audio_base64))

    if data.image_base64:                        # 3. foto
        description = image_to_text(data.image_base64, data.image_type)
        parts.append(f"Cari produk seperti di foto: {description}")

    return "\n".join(parts)


# =============================================================
# 3. ALAMAT-ALAMAT (ENDPOINT)
# =============================================================
@app.get("/")
def home():
    """Tes cepat: buka http://localhost:8080/ di browser."""
    return {"message": "Server berjalan"}


@app.get("/health")
def health():
    """Cek server hidup (dipakai Docker / Cloud Run)."""
    return {"status": "ok"}


@app.post("/chat", response_model=ChatResponse)
# 1 pertanyaan = 1 trace. Capture dimatikan agar base64 tidak ikut terkirim.
@observe(name="chat-request", capture_input=False, capture_output=False)
def chat(data: ChatRequest):
    """Alamat utama: terima pertanyaan, tanya agent, kirim jawaban."""
    if not (data.query.strip() or data.image_base64 or data.audio_base64):
        raise HTTPException(
            status_code=400, detail="Pertanyaan tidak boleh kosong.")

    logger.info("Pertanyaan masuk: %s", data.query)

    # Langkah 1: siapkan pencatat token & tool untuk permintaan ini
    usage = start_usage_tracking()

    # Langkah 2: ubah riwayat jadi daftar kamus biasa
    history = [message.model_dump() for message in data.history]

    # Kelompokkan trace per percakapan
    get_client().update_current_trace(session_id=data.session_id or None)

    # Langkah 3: tanya Agent Utama
    try:
        question = build_question(data)
        answer = run_main_agent(question, history)
        get_client().update_current_trace(input=question, output=answer)
    except Exception:
        # logger.exception mencetak detail error lengkap di terminal server
        logger.exception("Agent gagal memproses pertanyaan")
        raise HTTPException(
            status_code=500, detail="Terjadi error saat memproses pertanyaan.")

    # Langkah 4: kirim balik ke Streamlit
    return ChatResponse(
        question=question,
        response=answer,
        input_tokens=usage["input_tokens"],
        output_tokens=usage["output_tokens"],
        tool_messages=usage["tool_messages"],
    )


@app.post("/tts")
def tts(data: SpeechRequest):
    """Ubah teks menjadi suara."""
    try:
        return {"audio_base64": text_to_audio(data.text)}
    except Exception:
        logger.exception("Gagal membuat suara")
        raise HTTPException(status_code=500, detail="Gagal membuat suara.")


# Supaya bisa juga dijalankan dengan: python src/agent_st/server.py
if __name__ == "__main__":
    import uvicorn

    uvicorn.run("agent_st.server:app", host="0.0.0.0",
                port=int(os.getenv("PORT", "8080")))
