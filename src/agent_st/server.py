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
from langfuse import get_client
from pydantic import BaseModel

from agent_st.agent import run_main_agent
from agent_st.llm_client import start_usage_tracking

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
    query: str                       # pertanyaan user
    history: List[Message] = []      # riwayat chat sebelumnya (boleh kosong)


class ChatResponse(BaseModel):
    """Data yang DIKIRIM ke Streamlit."""
    response: str                # jawaban akhir
    input_tokens: int            # jumlah token masuk
    output_tokens: int           # jumlah token keluar
    tool_messages: List[str]     # catatan tool yang dipanggil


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
def chat(data: ChatRequest):
    """Alamat utama: terima pertanyaan, tanya agent, kirim jawaban."""
    if not data.query.strip():
        raise HTTPException(
            status_code=400, detail="Pertanyaan tidak boleh kosong.")

    logger.info("Pertanyaan masuk: %s", data.query)

    # Langkah 1: siapkan pencatat token & tool untuk permintaan ini
    usage = start_usage_tracking()

    # Langkah 2: ubah riwayat jadi daftar kamus biasa
    history = [message.model_dump() for message in data.history]

    # Langkah 3: tanya Agent Utama
    try:
        answer = run_main_agent(data.query, history)
    except Exception:
        # logger.exception mencetak detail error lengkap di terminal server
        logger.exception("Agent gagal memproses pertanyaan")
        raise HTTPException(
            status_code=500, detail="Terjadi error saat memproses pertanyaan.")

    # Langkah 4: kirim balik ke Streamlit
    return ChatResponse(
        response=answer,
        input_tokens=usage["input_tokens"],
        output_tokens=usage["output_tokens"],
        tool_messages=usage["tool_messages"],
    )


# Supaya bisa juga dijalankan dengan: python src/agent_st/server.py
if __name__ == "__main__":
    import uvicorn

    uvicorn.run("agent_st.server:app", host="0.0.0.0",
                port=int(os.getenv("PORT", "8080")))
