# ============================================================
# DOCKERFILE: resep membuat "kotak" (image) berisi aplikasi
# Dibaca dari atas ke bawah, satu perintah = satu langkah.
# ============================================================

# LANGKAH 1: Pilih sistem dasar (Python versi 3.11, ukuran kecil)
FROM python:3.11-slim

# LANGKAH 2: Pengaturan dasar
#  - PYTHONUNBUFFERED : log langsung tampil, tidak tertahan
#  - PYTHONPATH       : memberi tahu Python lokasi kode kita (folder src)
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app/src

# LANGKAH 3: Tentukan folder kerja di dalam kotak
WORKDIR /app

# LANGKAH 4: Pasang alat pendukung (curl untuk cek kesehatan, poetry untuk install library)
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl build-essential \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir "poetry==2.1.3"

# LANGKAH 5: Pasang semua library
# Hanya 2 file ini yang disalin dulu, supaya kalau cuma kode yang berubah,
# library tidak perlu di-install ulang (build jadi cepat).
COPY pyproject.toml poetry.lock ./
RUN poetry config virtualenvs.create false \
    && poetry install --only main --no-root --no-interaction

# LANGKAH 6: Salin kode aplikasi
COPY src ./src

# LANGKAH 7: Aplikasi berjalan di port 8000
EXPOSE 8000

# LANGKAH 8: Perintah yang dijalankan saat kotak dinyalakan
# "agent_st.server:app" = file src/agent_st/server.py, objek bernama "app"
CMD ["uvicorn", "agent_st.server:app", "--host", "0.0.0.0", "--port", "8000"]