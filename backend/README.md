# Backend — Smart PC Builder

FastAPI + Supabase PostgreSQL. Backend adalah satu-satunya evaluator **Constraint Posting (CP)** untuk constraint C01–C13, plan graph, dan trace event sesuai `docs/api-contract.md`.

## Prasyarat

- Python 3.11+ (diuji dengan 3.13).
- Database PostgreSQL Supabase (atau PostgreSQL lain). SQLite didukung hanya untuk uji lokal.

## Persiapan

Jalankan dari folder `backend/`:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
Copy-Item .env.example .env
```

Isi `DATABASE_URL` di `.env` dengan connection string Supabase, misalnya:

```dotenv
DATABASE_URL=postgresql+psycopg://postgres.<project-ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres?sslmode=require
ADMIN_TOKEN=<token-acak-panjang>
```

- Gunakan URL pooler Supabase (port 5432 session mode atau 6543 transaction mode). Driver `psycopg` sudah diatur agar kompatibel dengan transaction pooler (tanpa prepared statement).
- Jangan commit `.env`; hanya `.env.example` yang diisi placeholder.
- `ADMIN_TOKEN` kosong menonaktifkan impor admin (semua request admin ditolak).

## Seed katalog

Katalog aktif non-demo (`2026.1`, label "Katalog Komponen PC 2026", 13 SKU non-demo, `synthetic=false`) dibangun dari struktur fixture kanonik `frontend/src/mocks/mock-data.json`:

```powershell
.\.venv\Scripts\python.exe -m app.seed_catalog
```

Untuk katalog fixture/demo (`demo-1`, `synthetic=true`) yang dipakai test:

```powershell
.\.venv\Scripts\python.exe -m app.seed
```

Keduanya idempoten: jika versi sudah ada, seed dilewati. Tabel dibuat otomatis saat aplikasi start atau seed dijalankan. Set `DEFAULT_CATALOG_VERSION=2026.1` di `.env` agar frontend memakai katalog aktif.

## Menjalankan server

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

- Dokumentasi interaktif: `http://127.0.0.1:8000/docs`.
- Base API: `http://127.0.0.1:8000/api/v1`.
- CORS default mengizinkan `http://localhost:5173`, `:4173`, `:4174`; ubah lewat `CORS_ORIGINS` (pisahkan dengan koma).
- Batas body request default 5.000.000 byte lewat `MAX_BODY_BYTES`.
- `DEFAULT_CATALOG_VERSION` opsional; jika kosong, versi tertua yang tersedia menjadi `default_version`.

## Menghubungkan frontend

Di `frontend/.env.local`:

```dotenv
VITE_API_MODE=http
VITE_API_BASE_URL=http://localhost:8000/api/v1
VITE_API_TIMEOUT_MS=10000
```

Restart `npm run dev` setelah mengubah env. Frontend tidak melakukan fallback diam-diam ke fixture saat HTTP gagal.

## Endpoint

| Method | Path | Catatan |
|---|---|---|
| GET | `/api/v1/catalog/versions` | Daftar versi katalog + `default_version` |
| GET | `/api/v1/components` | Filter `version`, `category`, `q`, `page`, `limit` |
| POST | `/api/v1/cp/runs` | Jalankan CP penuh dari snapshot awal; konflik tetap HTTP 200 |
| GET | `/api/v1/cp/runs/{id}` | Hasil run immutable |
| GET | `/api/v1/cp/runs/{id}/events` | Event trace, pagination 0-based `offset`/`limit` |
| POST | `/api/v1/builds` | Simpan referensi run (201) |
| GET | `/api/v1/builds/{id}` | Ambil build |
| POST | `/api/v1/admin/catalog/import` | Impor snapshot katalog; `Authorization: Bearer <ADMIN_TOKEN>` |

Detail wire DTO, status bisnis, error envelope, dan aturan C01–C13 ada di `docs/api-contract.md`.

## Pengujian

Test memakai SQLite sementara dan fixture kanonik frontend:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Status terakhir: 36 passed (warning deprecation Starlette/httpx, bukan kegagalan).

## Batasan saat ini

- Koneksi live ke Supabase belum diuji dalam repo ini; test hanya memakai SQLite.
- Belum ada rate limiting, migrasi Alembic, atau retensi trace otomatis.
- Tidak ada endpoint diagnostik untuk injeksi `DATA_INCOMPLETE`/`PLAN_CONFLICT`; jalur tersebut hanya diuji langsung di level engine.
- Belum ada CI/deployment; backend harus dijalankan di host yang mendukung proses Python dan HTTPS di depan reverse proxy.
