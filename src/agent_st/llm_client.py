"""
File pembantu: semua urusan memanggil LLM ada di sini.

Dipakai oleh 3 agent supaya kodenya tidak diulang-ulang:
    chat()            : tanya LLM 1x, dapat jawaban teks   (dipakai Agent RAG)
    run_with_tools()  : LLM boleh memanggil "tool" berkali-kali sampai
                        jawabannya siap                    (dipakai Agent Utama & Agent SQL)

Ada juga "pencatat pemakaian" (start_usage_tracking) yang dipakai server.py
untuk menghitung total token dan mencatat tool apa saja yang dipanggil.

Ganti model cukup di file .env:
    AGENT_MODEL=openai/gpt-4o-mini
"""

import json
import os
from contextvars import ContextVar
from pathlib import Path

from dotenv import load_dotenv

# OpenAI dari langfuse = OpenAI biasa, tapi setiap panggilan LLM
# otomatis tercatat (trace) di dashboard Langfuse.
from langfuse.openai import OpenAI

# =============================================================
# 1. PENGATURAN
# =============================================================
PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")

OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")
if not OPENROUTER_API_KEY:
    raise ValueError("Variabel OPENROUTER_API_KEY belum diisi di file .env")

# Nama model (format OpenRouter: "penyedia/nama-model")
CHAT_MODEL = os.getenv("AGENT_MODEL", "openai/gpt-4o-mini")

MAX_STEPS = 5   # batas putaran tool, supaya agent tidak berputar selamanya

llm_client = OpenAI(
    api_key=OPENROUTER_API_KEY,
    base_url="https://openrouter.ai/api/v1",
)


# =============================================================
# 2. PENCATAT PEMAKAIAN (token & tool)
# =============================================================
# "Kotak catatan" untuk 1 permintaan. ContextVar membuat tiap permintaan
# punya kotak sendiri, jadi 2 user yang bertanya bersamaan tidak tercampur.
_usage_box = ContextVar("usage_box", default=None)


def start_usage_tracking() -> dict:
    """Siapkan kotak catatan baru. Dipanggil 1x di awal tiap permintaan."""
    box = {"input_tokens": 0, "output_tokens": 0, "tool_messages": []}
    _usage_box.set(box)
    return box


def record_usage(response) -> None:
    """Tambahkan jumlah token dari 1 jawaban LLM ke kotak catatan."""
    box = _usage_box.get()
    if box is None or response.usage is None:
        return
    box["input_tokens"] += response.usage.prompt_tokens or 0
    box["output_tokens"] += response.usage.completion_tokens or 0


def record_tool(name: str, arguments: str, result: str) -> None:
    """Catat 1 pemanggilan tool (nama, input, dan hasilnya)."""
    box = _usage_box.get()
    if box is None:
        return
    box["tool_messages"].append(
        f"Tool  : {name}\nInput : {arguments}\nHasil : {result}")


# =============================================================
# 3. CHAT SEDERHANA (tanpa tool)
# =============================================================
def chat(system_prompt: str, user_message: str) -> str:
    """Kirim 1 pertanyaan ke LLM, kembalikan jawabannya (teks)."""
    response = llm_client.chat.completions.create(
        model=CHAT_MODEL,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_message},
        ],
        temperature=0.2,   # kecil = jawaban konsisten, tidak mengarang
    )
    record_usage(response)
    return response.choices[0].message.content


# =============================================================
# 4. CHAT DENGAN TOOL (LLM boleh memanggil fungsi)
# =============================================================
def run_with_tools(system_prompt, question, tools, functions, history=None) -> str:
    """
    Jalankan LLM yang boleh memanggil tool.

    system_prompt : instruksi untuk agent
    question      : pertanyaan user
    tools         : daftar tool (deskripsi untuk LLM)
    functions     : kamus {nama_tool: fungsi_python_nya}
    history       : riwayat chat sebelumnya (opsional),
                    bentuk: [{"role": "user", "content": "..."}, ...]

    Cara kerjanya (berputar):
        LLM jawab -> kalau minta tool: jalankan tool, kirim hasilnya ke LLM -> ulangi
                  -> kalau tidak minta tool: itu jawaban akhir.
    """
    messages = [{"role": "system", "content": system_prompt}]
    messages += history or []
    messages.append({"role": "user", "content": question})

    for _ in range(MAX_STEPS):
        response = llm_client.chat.completions.create(
            model=CHAT_MODEL,
            messages=messages,
            tools=tools,
            temperature=0.2,
        )
        record_usage(response)
        message = response.choices[0].message

        # Tidak ada permintaan tool -> ini jawaban akhir
        if not message.tool_calls:
            return message.content

        # Ada permintaan tool -> simpan dulu permintaannya, lalu jalankan
        messages.append(message)
        for call in message.tool_calls:
            result = run_one_tool(call, functions)
            messages.append({
                "role": "tool",
                "tool_call_id": call.id,
                "content": result,
            })

    return "Maaf, saya belum berhasil menemukan jawabannya. Coba ulangi dengan pertanyaan lain."


def run_one_tool(call, functions: dict) -> str:
    """Jalankan 1 permintaan tool dari LLM. Error dikembalikan sebagai teks."""
    name = call.function.name
    arguments = call.function.arguments

    if name not in functions:
        result = f"ERROR: tool '{name}' tidak dikenal."
    else:
        try:
            result = str(functions[name](**json.loads(arguments)))
        except Exception as error:
            result = f"ERROR: {error}"

    record_tool(name, arguments, result)
    return result
