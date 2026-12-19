"""
server.py  -  "Pintu depan" aplikasi pencari lowongan kerja.

Alurnya:
    Streamlit (simulation.py)  --kirim pertanyaan-->  server.py  --panggil-->  agent.py
    Streamlit (simulation.py)  <--terima jawaban----  server.py  <--hasil----  agent.py

Tugas file ini hanya 4 hal:
    1. Menyalakan server (FastAPI)
    2. Menerima pertanyaan dari Streamlit lewat alamat /chat
    3. Meneruskan pertanyaan ke agent
    4. Mengirim jawaban + info token kembali ke Streamlit

Cara menjalankan (dari folder utama project):
    python -m uvicorn agent_st.server:app --port 8080
"""

import json
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from langchain_core.messages import AIMessage, ToolMessage
from langfuse import get_client
from langfuse.langchain import CallbackHandler
from pydantic import BaseModel

# Supaya pesan proses muncul di terminal (berguna saat mencari error)
logging.basicConfig(level="INFO")
logger = logging.getLogger("agent_st.server")


# ---------------------------------------------------------------
# 1. STARTUP & SHUTDOWN
#    Kode sebelum "yield" jalan SEKALI saat server menyala.
#    Kode setelah "yield" jalan SEKALI saat server dimatikan.
# ---------------------------------------------------------------
@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Server menyala, memuat agent...")

    # agent.py baru di-import di sini, karena file itu langsung
    # menyambung ke Qdrant dan Langfuse saat di-import.
    from agent_st.agent import buat_supervisor_agent

    # Kita simpan FUNGSI pembuatnya (bukan agent jadinya).
    # Agent dibuat baru di setiap request supaya prompt dari Langfuse selalu yang terbaru.
    app.state.buat_agent = buat_supervisor_agent

    logger.info("Agent siap.")
    yield

    # Saat server dimatikan: kirim sisa catatan (trace) ke Langfuse
    try:
        get_client().flush()
    except Exception:
        logger.exception("Gagal mengirim sisa trace ke Langfuse")


app = FastAPI(title="Agent Lowongan Kerja API", lifespan=lifespan)


# ---------------------------------------------------------------
# 2. BENTUK DATA
#    Ini "formulir" yang harus cocok dengan simulation.py.
#    Kalau nama field di sini diubah, simulation.py juga harus diubah.
# ---------------------------------------------------------------
class ChatRequest(BaseModel):
    """Data yang DITERIMA dari Streamlit."""
    query: str            # pertanyaan user
    history: str = ""     # riwayat chat sebelumnya (teks biasa)


class ChatResponse(BaseModel):
    """Data yang DIKIRIM ke Streamlit."""
    response: str               # jawaban akhir
    input_tokens: int           # jumlah token masuk
    output_tokens: int          # jumlah token keluar
    tool_messages: list[str]    # hasil dari tool yang dipanggil


# ---------------------------------------------------------------
# 3. FUNGSI BANTU KECIL
# ---------------------------------------------------------------
def jadikan_teks(isi) -> str:
    """Isi pesan kadang berupa teks, kadang berupa list/dict. Selalu ubah jadi teks."""
    if isinstance(isi, str):
        return isi
    if isinstance(isi, list):
        potongan = []
        for bagian in isi:
            if isinstance(bagian, str):
                potongan.append(bagian)
            elif isinstance(bagian, dict) and bagian.get("type") == "text":
                potongan.append(bagian.get("text", ""))
        return "".join(potongan)
    return json.dumps(isi, ensure_ascii=False, default=str)


def hitung_token(pesan_ai: AIMessage) -> tuple[int, int]:
    """Ambil jumlah token (masuk, keluar) dari satu pesan AI."""
    usage = pesan_ai.usage_metadata
    if usage:
        return usage.get("input_tokens", 0), usage.get("output_tokens", 0)
    return 0, 0


# ---------------------------------------------------------------
# 4. ALAMAT-ALAMAT (ENDPOINT)
# ---------------------------------------------------------------
@app.get("/")
def halaman_utama():
    """Tes cepat: buka http://localhost:8080/ di browser."""
    return {"message": "Server berjalan"}


@app.get("/health")
def cek_kesehatan():
    """Dipakai untuk mengecek server hidup (misalnya oleh Docker nanti)."""
    return {"status": "ok"}


@app.post("/chat", response_model=ChatResponse)
def chat(data: ChatRequest, request: Request):
    """Alamat utama: terima pertanyaan, tanya agent, kirim jawaban."""

    # Langkah 1: gabungkan pertanyaan dan riwayat jadi satu teks
    isi_pesan = data.query
    if data.history:
        isi_pesan += "\n\nRiwayat chat:\n" + data.history

    logger.info("Pertanyaan masuk: %s", data.query)

    # Langkah 2: tanya agent
    # CallbackHandler = alat pencatat supaya jejak agent terlihat di Langfuse
    try:
        agent = request.app.state.buat_agent()
        hasil = agent.invoke(
            {"messages": [{"role": "user", "content": isi_pesan}]},
            config={"callbacks": [CallbackHandler()]},
        )
    except Exception:
        # logger.exception mencetak detail error lengkap di terminal server
        logger.exception("Agent gagal memproses pertanyaan")
        raise HTTPException(
            status_code=500, detail="Terjadi error saat memproses pertanyaan.")

    # Langkah 3: ambil jawaban akhir (pesan paling terakhir)
    semua_pesan = hasil["messages"]
    jawaban = jadikan_teks(semua_pesan[-1].content)

    # Langkah 4: hitung token dan kumpulkan hasil tool
    total_masuk = 0
    total_keluar = 0
    daftar_tool = []

    for pesan in semua_pesan:
        if isinstance(pesan, AIMessage):
            masuk, keluar = hitung_token(pesan)
            total_masuk += masuk
            total_keluar += keluar
        elif isinstance(pesan, ToolMessage):
            daftar_tool.append(jadikan_teks(pesan.content))

    # Langkah 5: kirim balik ke Streamlit
    return ChatResponse(
        response=jawaban,
        input_tokens=total_masuk,
        output_tokens=total_keluar,
        tool_messages=daftar_tool,
    )


# Supaya bisa juga dijalankan dengan: python src/agent_st/server.py
if __name__ == "__main__":
    import uvicorn

    uvicorn.run("agent_st.server:app", host="0.0.0.0",
                port=int(os.getenv("PORT", "8080")))
