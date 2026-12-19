# Tutorial: Deploying Agent HR (FastAPI) ke AWS Lambda

Panduan ini mendeploy aplikasi FastAPI (Agent HR) ke **AWS Lambda (container image)** dengan **Function URL** (HTTPS publik). Image disimpan di **Amazon ECR**.

Kenapa Lambda: masuk **free tier** (1 juta request dan 400.000 GB-detik per bulan), tanpa server yang menyala terus. Cocok untuk belajar. Trade-off: *cold start* sekitar 15-20 detik di request pertama.

> **Catatan:** AWS App Runner (padanan terdekat Cloud Run) tidak dipakai di sini. Ia tidak gratis, dan di sebagian akun organisasi diblokir SCP (`explicit deny in a service control policy`). Lihat bagian Troubleshooting.

---

## 1. Persiapan Awal

1. Akun **AWS**.
2. [AWS CLI v2](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html) versi **2.32+** (untuk `aws login`). Mac: `brew install awscli`.
3. **Docker** terinstal dan berjalan.
4. `Dockerfile` di root project. Sudah berisi **Lambda Web Adapter** yang membuat image FastAPI/uvicorn yang sama bisa jalan di Lambda:
   ```dockerfile
   COPY --from=public.ecr.aws/awsguru/aws-lambda-adapter:0.9.1 /lambda-adapter /opt/extensions/lambda-adapter
   ENV AWS_LWA_PORT=8080
   ```
   Di luar Lambda (Docker lokal, Cloud Run) baris ini tidak berpengaruh.
5. File `.env` berisi `OPENAI_API_KEY`, `QDRANT_*`, `LANGFUSE_*` (lihat `.env.example`).

---

## 2. Login & Variabel Dasar

`aws login` membuka browser, login dengan akun AWS Console Anda (root, IAM user, atau SSO). Tanpa access key.

```bash
aws login

# Cek berhasil
aws sts get-caller-identity

# Variabel untuk langkah berikutnya
export AWS_REGION=ap-southeast-2
export AWS_DEFAULT_REGION=$AWS_REGION
export AWS_ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
export ECR_REPO=agent-resume
export IMAGE_URI=${AWS_ACCOUNT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com/${ECR_REPO}:latest
```

Ganti region sesuai kebutuhan (misal `ap-southeast-1`). Pakai region yang sama di semua langkah.

---

## 3. Buat Repository ECR

```bash
aws ecr create-repository --repository-name $ECR_REPO --region $AWS_REGION
```

---

## 4. Build & Push Image

> **Mac Apple Silicon:** Lambda x86_64 butuh `linux/amd64`. Wajib `--platform linux/amd64`, kalau tidak: `exec format error`.

```bash
# Login Docker ke ECR
aws ecr get-login-password --region $AWS_REGION \
  | docker login --username AWS --password-stdin \
    ${AWS_ACCOUNT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com

# Build + push
docker build --platform linux/amd64 -t $IMAGE_URI .
docker push $IMAGE_URI
```

Catatan builder:
- Lambda menolak image dengan manifest OCI/attestation. Kalau memakai **buildx/BuildKit**, tambahkan `--provenance=false`.
- Docker dengan *legacy builder* tidak mengenal flag itu (`unknown flag: --provenance`). Di builder itu cukup tanpa flag.
- Pastikan adapter ikut masuk image sebelum push:
  ```bash
  docker run --rm --platform linux/amd64 --entrypoint ls $IMAGE_URI /opt/extensions
  # harus menampilkan: lambda-adapter
  ```
- Jangan gabung `docker build | tail && docker push`: exit code `tail` selalu 0, jadi push tetap jalan walau build gagal (image lama ter-push).

---

## 5. Buat IAM Role untuk Lambda

```bash
cat > trust-lambda.json <<'EOF'
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": { "Service": "lambda.amazonaws.com" },
    "Action": "sts:AssumeRole"
  }]
}
EOF

aws iam create-role --role-name agent-resume-lambda-role \
  --assume-role-policy-document file://trust-lambda.json

aws iam attach-role-policy --role-name agent-resume-lambda-role \
  --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole
```

Tunggu ~10 detik agar role siap dipakai.

---

## 6. Siapkan Environment Variable

Buat `lambda-env.json` dari `.env` (jangan di-commit, sudah berisi secret):

```bash
set -a; . ./.env; set +a
python3 - <<'PY' > lambda-env.json
import json, os
keys = ["QDRANT_URL", "QDRANT_API_KEY", "OPENAI_API_KEY", "QDRANT_COLLECTION_NAME",
        "LLM_MODEL", "EMBEDDING_MODEL",
        "LANGFUSE_SECRET_KEY", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_BASE_URL"]
print(json.dumps({"Variables": {k: os.environ[k] for k in keys if os.environ.get(k)}}))
PY
```

> Env var Lambda terenkripsi at-rest oleh AWS. Untuk produksi, ambil secret dari Secrets Manager/SSM saat startup. Lambda tidak bisa mereferensikan SSM langsung seperti App Runner.

---

## 7. Buat Lambda Function

```bash
aws lambda create-function \
  --function-name agent-resume \
  --package-type Image \
  --code ImageUri=$IMAGE_URI \
  --role arn:aws:iam::${AWS_ACCOUNT_ID}:role/agent-resume-lambda-role \
  --architectures x86_64 \
  --memory-size 1024 \
  --timeout 120 \
  --environment file://lambda-env.json

aws lambda wait function-active-v2 --function-name agent-resume
```

---

## 8. Buat Function URL (publik)

Function URL tanpa auth butuh **dua** permission (sejak Oktober 2025):

```bash
aws lambda add-permission --function-name agent-resume \
  --statement-id url-public --action lambda:InvokeFunctionUrl \
  --principal "*" --function-url-auth-type NONE

aws lambda add-permission --function-name agent-resume \
  --statement-id url-public-invoke --action lambda:InvokeFunction \
  --principal "*" --invoked-via-function-url

aws lambda create-function-url-config --function-name agent-resume \
  --auth-type NONE --query FunctionUrl --output text
```

> **Peringatan:** URL ini publik. Siapa pun yang tahu URL bisa memakai kuota OpenAI Anda. Hapus setelah selesai belajar (langkah 11), atau ganti ke `--auth-type AWS_IAM`.

---

## 9. Verifikasi

```bash
URL=https://xxxx.lambda-url.${AWS_REGION}.on.aws

curl -s -o /dev/null -w "%{http_code} (%{time_total}s)\n" $URL/docs

curl -s -X POST $URL/chat -H 'content-type: application/json' \
  -d '{"query":"find HR managers","history":""}'
```

- Request pertama lambat (cold start ~15-20 detik), berikutnya ~1-2 detik.
- Buka `$URL/docs` di browser untuk Swagger UI.

---

## 10. Update / Redeploy

```bash
docker build --platform linux/amd64 -t $IMAGE_URI .
docker push $IMAGE_URI

aws lambda update-function-code --function-name agent-resume --image-uri $IMAGE_URI
aws lambda wait function-updated-v2 --function-name agent-resume
```

Ganti env var (**menimpa semua** variabel, jadi kirim lengkap dari `lambda-env.json`):

```bash
aws lambda update-function-configuration --function-name agent-resume \
  --environment file://lambda-env.json
```

---

## 11. Hapus Resource (hindari biaya)

```bash
aws lambda delete-function-url-config --function-name agent-resume
aws lambda delete-function --function-name agent-resume
aws ecr delete-repository --repository-name $ECR_REPO --force
aws iam detach-role-policy --role-name agent-resume-lambda-role \
  --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole
aws iam delete-role --role-name agent-resume-lambda-role
rm -f lambda-env.json trust-lambda.json
```

---

## Perbandingan GCP vs AWS

| Hal | GCP | AWS (panduan ini) |
|---|---|---|
| Compute | Cloud Run | Lambda (container image) |
| Registry | Container/Artifact Registry | ECR |
| Build | Cloud Build | `docker build` lokal |
| URL publik | otomatis | Function URL |
| Secret | `--set-env-vars` | env var Lambda |
| Adaptasi image | `$PORT` | Lambda Web Adapter |

---

## Troubleshooting Cepat

*   **`aws: error: argument command: Invalid choice 'login'`**: CLI terlalu lama. `brew upgrade awscli`.
*   **`Unable to locate credentials` / token expired**: jalankan `aws login` lagi.
*   **`exec format error`**: image dibuild di ARM. Build ulang dengan `--platform linux/amd64`.
*   **`/docs` timeout atau 502 / `Runtime.ExitError`**: adapter tidak ada di image. Cek dengan `ls /opt/extensions` (langkah 4), lalu build ulang dan push.
*   **`The image manifest, config or layer media type ... is not supported`**: image berformat OCI/attestation. Build dengan `--provenance=false` (buildx).
*   **`AccessDeniedException ... explicit deny in a service control policy`**: akun ada di AWS Organization yang memblokir layanan itu (misal `apprunner:CreateService`). Tidak bisa dilewati. Minta admin org membukanya, atau pakai layanan lain seperti Lambda ini.
*   **`The role defined for the function cannot be assumed by Lambda`**: role baru dibuat, tunggu ~10 detik lalu ulangi.
*   **403 `Forbidden` di Function URL**: salah satu dari dua `add-permission` di langkah 8 belum dijalankan.
*   **`/chat` mengembalikan 500 `Incorrect API key provided` (401)**: OpenAI API key di `.env` salah atau sudah dicabut. Perbarui `.env`, jalankan ulang langkah 6, lalu `update-function-configuration`.
*   **Timeout di request panjang**: naikkan `--timeout` (maks 900 detik) dan `--memory-size`.
