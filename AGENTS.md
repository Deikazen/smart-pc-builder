# AGENTS.md — Smart PC Builder

Panduan coding agent dan kontributor untuk seluruh repository. Ikuti juga instruksi subfolder bila ada. UI dan dokumentasi berbahasa Indonesia.

## Status dan sumber kebenaran

- Frontend React + TypeScript + Vite (SPA) ada di `frontend/`; halaman Home, Katalog, Builder, Visualizer + replay, dan Summary beserta tesnya tersedia dalam mode fixture.
- Backend FastAPI + SQLAlchemy 2 + Supabase PostgreSQL ada di `backend/`; CP Engine C01–C13, trace, plan graph, dan 8 rute `/api/v1` sudah diimplementasikan dan diuji dengan SQLite sementara + fixture. Koneksi Supabase live, E2E frontend–backend live, benchmark p95, dan deployment belum diverifikasi; jangan klaim sudah berjalan.
- Baca sesuai perubahan, urut otoritas: `docs/prd/PRD_Smart_PC_Builder_IFB305.md` (kebutuhan, C01–C13, CP/plan, batas metode) → `docs/design.md` (light mode mengatasi usulan dark di PRD) → `docs/frontend-spec.md` → `docs/api-contract.md` (wire DTO/endpoint/error; v0.1.0 perlu persetujuan) → `frontend/src/mocks/mock-data.json` (fixture kanonik, data sintetis bukan fakta pasar).
- Perubahan produk, semantic constraint, metode AI, schema breaking, atau arsitektur lintas tim: minta persetujuan; jangan menebak atau mengubah kontrak agar implementasi mudah.

## Perintah (jalankan dari `frontend/`)

- Node 24.14.0 (`frontend/.nvmrc`, `engines` `^24.14.0`), npm, dan `package-lock.json`; jalankan `npm ci` setelah lockfile berubah. Tidak ada `package.json` di root.
- `npm run dev`, `npm run typecheck` (`tsc -b`), `npm run lint`, `npm run format:check`, `npm run test`, `npm run build` (`tsc -b && vite build`), `npm run preview`.
- Vitest memakai dua project: `data` (environment node, `tests/{unit,integration}/**/*.test.ts`) dan `ui` (jsdom, `tests/components/**/*.test.tsx`, setup `tests/components/setup.ts`, timeout 20 dtk). File di luar pola nama/ekstensi itu tidak dijalankan. Pilih project: `npm run test -- --project data`; satu file: `npm run test -- --project ui tests/components/builder.test.tsx`.
- E2E: `npx playwright install chromium` sekali, `npm run build` lebih dulu, lalu `npm run test:e2e`. Playwright menyajikan `dist` mode HTTP di :4173 dan membangun sendiri bundle fixture ke `node_modules/.tmp/e2e-fixture` (:4174). Jangan menjalankan preview/build lain bersamaan (Vite menolak preview ganda); pastikan `.env.local` tidak membuat `dist` E2E menjadi mode fixture. Project: `desktop-1280` dan `mobile-390`; satu tes: `npx playwright test tests/e2e/shell.spec.ts --project=desktop-1280`.
- Env: `VITE_API_MODE` default `http`; `fixture` harus eksplisit dan UI wajib menampilkan **MODE DEMO / DATA SINTETIS**. `createApiClient` memvalidasi `VITE_API_*` sekali saat modul dimuat. `.env.local` di-ignore; `.env.example` hanya placeholder publik. Kegagalan HTTP tidak pernah fallback diam-diam ke fixture.

## Perintah backend (jalankan dari `backend/`)

- Python 3.11+ (diuji 3.13), virtualenv `.venv`, dependensi di `requirements.txt` / `requirements-dev.txt` (rentang versi); jangan commit `.venv` atau `.env`.
- Env wajib `DATABASE_URL` (Supabase PostgreSQL `postgresql+psycopg://...`; SQLite hanya test/lokal), `ADMIN_TOKEN` opsional (kosong = impor admin ditolak), `CORS_ORIGINS`, `MAX_BODY_BYTES`, `DEFAULT_CATALOG_VERSION`. `.env.example` hanya placeholder.
- Seed katalog aktif non-demo (`2026.1`, `synthetic=false`): `.venv/Scripts/python.exe -m app.seed_catalog`; seed katalog fixture/demo `demo-1` untuk test: `.venv/Scripts/python.exe -m app.seed` (keduanya idempoten, tidak menduplikasi `mock-data.json`).
- Server: `.venv/Scripts/python.exe -m uvicorn app.main:app --reload --port 8000`.
- Test: `.venv/Scripts/python.exe -m pytest -q` (SQLite sementara, fixture kanonik; status terakhir 36 passed).
- Docs setup/endpoint/batasan: `backend/README.md`. Admin memakai `Authorization: Bearer <ADMIN_TOKEN>`; token tidak boleh ada di source/fixture/frontend.

## Arsitektur frontend

- Stack aktual: React 19, React Router 8 (`react-router`, bukan `react-router-dom`), TanStack Query 5, Zustand 5, React Hook Form + Zod 4, Tailwind 4 lewat `@tailwindcss/vite` (tanpa `tailwind.config`), token di `src/styles/tokens.css`, React Flow lewat `@xyflow/react` (renderer graph, bukan planner). Jangan ganti stack atau tambah library besar tanpa alasan.
- `src/app/routes.tsx`: Home dimuat eager; halaman lain lazy. `errorElement` dan hydrate fallback berada di dalam `MainLayout` agar navigasi tetap tersedia. Route: `/`, `/builder`, `/visualizer`, `/summary`, `/catalog`, `*`; parameter query mengikuti frontend-spec.
- Batas modul: `pages` orkestrasi; `components/*` UI/feature; `hooks` query/mutation/replay; `stores/buildStore.ts` input + revision + ticket; `api` port, adapter, schema Zod, mapper, query key; `types` DTO dan model UI; `lib` formatting, kandidat, proyeksi trace. Fetch hanya lewat adapter ApiPort; jangan hard-code hostname atau fetch langsung di page.
- Data network bertipe `unknown` sampai divalidasi Zod. DTO snake_case, model UI camelCase; pertahankan nilai dan identitas, jangan `any`/type assertion paksa. TypeScript strict termasuk `noUncheckedIndexedAccess`, `verbatimModuleSyntax`, `noUnused*`.
- `buildStore`: `RunTicket` lokal mengikat input immutable + revision + `AbortController`; hanya tiket terbaru boleh settle, sehingga respons usang/reset/ganti versi tidak menimpa state. Perubahan input menaikkan revision dan menandai run lama stale (tampil sebagai hasil sebelumnya). `selections` hanya pilihan eksplisit; reset `{}`, hapus dengan menghapus key, jangan kirim `null`.
- POST run lewat mutation, bukan GET cache; retry POST hanya atas aksi pengguna, GET boleh retry terbatas. Timeout default 10 dtk adalah kebijakan transport, bukan benchmark CP. Cache dipisah per mode, versi/filter/page, atau runId/offset/limit; run historis dipertahankan read-only dan tidak menimpa input aktif.

## Aturan AI/CP (wajib)

- Satu-satunya metode: **Constraint Posting (CP)** — planning non-linear/partial-order dengan constraint propagation sebagai teknik internal. Jangan menambah BFS, DFS, UCS, A*, greedy, hill climbing, backtracking, generate-and-test, Graphplan/GSP, metaheuristic, ML, fuzzy, atau solver eksternal.
- Frontend tidak boleh menjadi solver CP: jangan mencari kombinasi, memilih/mengganti SKU, menyelesaikan threat/cycle, atau membuat hasil demo seolah hasil engine aktual. Sorting katalog, validasi schema, format rupiah, cache, replay log, dan render graph bukan algoritma AI tambahan.
- Domain memakai 8 kategori persis: `CPU, MB, RAM, GPU, PSU, STORAGE, CASE, COOLER`; satu slot per kategori; SKU string opaque unik per snapshot versi. Selections hanya binding eksplisit pengguna; singleton hasil inferensi tidak boleh masuk selections. Input selalu lengkap `version, budget_idr, selections, revision`; budget positif, uang integer IDR aman.
- Recompute backend dari snapshot awal saat budget/selection/version berubah; jangan melanjutkan domain yang sudah dipangkas. C01–C13 mengikuti PRD dan kontrak; C11 `ceil(1.25*(cpu.power_w+gpu.power_w+50))`; C13 total harga ≤ anggaran. Data hilang bukan nol/PASS; lower bound bukan total final.
- Propagasi berhenti di fixed point atau konflik; PARTIAL tidak menjamin solusi global ada. COMPLETE mensyaratkan 8 singleton, 13 PASS, `plan.status` VALID, `plan.complete` true, goal `VerifiedBuild`, tanpa goal/ancaman terbuka; payload COMPLETE yang tidak konsisten adalah protocol/data error. Konflik CP adalah HTTP 200, input pengguna dipertahankan; jangan sebut sebagai minimal conflict set atau kompatibilitas hardware universal.

## Fixture dan API

- `mock-data.json` memuat metadata, `catalog_versions`, `components`, `constraint_registry`, `scenarios`, `saved_builds`, `error_fixtures`, `transport_test_cases`; file ini bukan response standar satu endpoint. Jangan menambah `duration_ms`/benchmark palsu. Fixture baru harus expected result manual atau capture backend aktual, dilabeli, dan diuji konsistensinya.
- Fixture adapter: cocokkan `exact_input` dengan urutan key diabaikan, echo `revision`, buat ID run lokal unik + snapshot immutable agar GET konsisten; input tak didukung → "Skenario demo belum tersedia". Skenario `diagnostic_only` hanya lewat `createFixtureApiAdapter({ diagnosticScenarioId })` di test harness, bukan input normal. Pagination event 0-based dengan `seq`/`total` utuh.
- Kontrak `/api/v1`: Must `GET /catalog/versions`, `GET /components`, `POST /cp/runs`, `GET /cp/runs/{id}`, `GET /cp/runs/{id}/events`; Should `/builds`, `/admin/catalog/import`. Jangan tambah endpoint tanpa review. Error non-2xx memakai envelope kontrak; bedakan 404/422/5xx/timeout/schema rusak/network.
- Status UI: PARTIAL (belum lengkap), COMPLETE (hanya jika bukti lengkap), CONFLICT (tampilkan rule/reason, pilihan tetap), PLAN_CONFLICT, DATA_INCOMPLETE (jangan klaim PASS), ERROR transport (retry eksplisit, draft tetap ada). Hanya COMPLETE yang boleh menampilkan total final.

## CP Visualizer

- Pisahkan domain graph dan plan graph. Domain graph: 8 variabel dan edge berdasarkan scope C01–C13; C11/C12 ternary hub, C13 global; jangan mengubah constraint n-ary menjadi asumsi pairwise. Bedakan binding eksplisit vs inferred.
- Plan graph hanya merender node/edge dari backend atau fixture: START, 8 Select, ValidateBuild, PrepareBoard, PrepareCase, Integrate, VerifyPlan, FINISH; PAD, binding, open goals, ordering, causal link, threat/repair hanya yang diberikan. PrepareBoard dan PrepareCase independen. Status PARTIAL tanpa plan tidak boleh diisi template; validasi referensi ID, jangan perbaiki DAG, dan layout visual tidak menambah dependency logis.
- Replay: muat semua halaman event run tertentu, cek run ID, `seq` mulai 1 tanpa gap, `event_count`, dan deduplikasi. Terapkan `removed_skus` persis dan periksa count; plan snapshot hanya mengganti state visual; RESULT harus cocok dengan data final. Log rusak/terpotong → hentikan replay dengan pesan jelas, tabel log tetap terbaca. Jangan mengarang event/link/durasi/nilai; play/pause/seek hanya untuk log immutable, bukan request CP baru. Graph interaktif wajib punya alternatif tabel.

## Desain, UX, aksesibilitas, keamanan

- Ikuti `design.md` light mode: background `#F7F8FA`, surface `#FFFFFF`, primary `#F7CD19`, on-primary `#17212C`, link `#1D4ED8`, text `#18212B`. Gunakan token/semantic state, jangan menyalin warna per komponen. UI Indonesia; tampilan rupiah dengan `Intl.NumberFormat("id-ID")`, state tetap integer.
- Bukan toko online: tanpa promo, rating, checkout, wishlist, atau testimoni; jangan menyalin UI/brand retail. Gambar hanya aset lokal berizin atau placeholder kategori; `image_url: null` bukan alasan mengambil aset berlisensi.
- Acceptance desktop 1280 px dan mobile 390 px. Semua kontrol punya label, fokus terlihat, keyboard, kontras, status bukan warna saja, serta state loading/empty/error/disabled. Tanpa chart performa palsu.
- Backend: satu-satunya evaluator CP; validasi tipe, referensi katalog, data penting, `rules_version`, dan izin resource. Snapshot katalog immutable (import tidak menimpa versi lama); simpan input, status, trace, plan secara konsisten; query parameterized; admin butuh auth server (ID opaque bukan kontrol akses); batas payload/rate, retensi, HTTPS, CORS origin. Yang belum ada: migrasi Alembic, rate limit, auth pengguna/build untuk publik, retensi otomatis, dan pembatasan ukuran body untuk request tanpa `Content-Length`.
- Jangan menaruh token/password/credential/data personal di source, fixture, `VITE_*`, atau log. Hindari `innerHTML`/`eval` dari data API; validasi URL dari API sebelum fetch. Jangan mempublikasikan materi dosen/aset tanpa izin, mengganti lisensi, membuka repo, deploy, mengubah izin, atau menghapus data tanpa persetujuan.

## Workflow dan verifikasi

- Cek konteks dan perubahan yang sudah ada; jangan revert, `reset --hard`, force-push, atau menghapus kerja orang lain. Perubahan minimal, tanpa refactor tak terkait.
- Perubahan lintas DTO/constraint wajib menyertakan update schema, fixture, test, dan docs; perubahan breaking dikoordinasikan kedua tim dan bila perlu versi baru.
- Jalankan checks relevan dan catat hasil faktual. Jangan menutupi kegagalan, mematikan lint/typecheck, atau menghapus assertion. Jangan commit/push/merge/deploy/publish otomatis; jika diminta commit, sertakan hanya perubahan terkait tanpa `node_modules`, `dist`, cache, `.env.local`, credential, atau artifact besar. Prefix commit `feat/fix/docs/test/refactor/chore`; usulan branch `feat/frontend-builder`, `feat/cp-engine`, `fix/trace-replay`, `docs/api-contract`.
- Test minimum: schema/adapter dan error, fixture matching, CSP sample (P2 budget 10 juta: 13→12→9 dan 25%; P2+U1: COMPLETE, 9,6 juta, 27,27%, 294 W; budget 9 juta: CONFLICT C13), user binding, COMPLETE guard, race/timeout/no silent fallback, replay visualizer, route/UI/a11y di 1280 dan 390 px, serta test backend C01–C13/engine/plan/API/import atomik. Target p95 engine ≤ 1 detik diukur dengan backend asli, bukan delay fixture; angka p95 belum diukur.
- Handoff berisi file yang diubah, alasan, perintah/test yang benar-benar dijalankan beserta hasilnya, asumsi/keputusan, dan batasan yang tersisa. Jangan menyatakan selesai jika blocker masih ada.
- Sudah ditetapkan: React/Vite di `frontend/`, FastAPI + Supabase PostgreSQL di `backend/`, `rules_version` `cp-rules-1`, auth admin bearer token. Belum ditetapkan: finalisasi persetujuan wire DTO v0.1.0, retensi trace, hosting/port, auth pengguna/build publik, rate limit, scope fitur Should, anggota/repo URL, lisensi, dan izin aset. Versi Node dan dependency frontend dipin di `frontend/`; dependency Python dipin dengan rentang di `backend/requirements*.txt`.
