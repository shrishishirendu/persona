# CLAUDE.md

Guidance for Claude Code working in this repository. Full product requirements live in `docs/REQUIREMENTS.md`; read the relevant section before starting a feature. Architecture decisions and the current work order live in `docs/ARCHITECTURE.md`; follow its **Decided** items and do not change the stack or add a service without the owner agreeing there first.

## What this is

Persona (shown to candidates and clients as "Talent iSOFT") is an AI recruitment platform for agency recruiters. Pipeline, stored on each match as `status`:

`Uploaded → Matched → Approved → Shortlisted → Interview Sent → Interview Completed → Uplifted → Sent`

Built: recruiter auth, JD and CV upload/parsing, vector matching, skill and GPT fit analysis, candidate review, AI video interview (TTS questions, 30 s video answers, Whisper), interview assessment with CV-consistency and video observations, profile uplifting to a branded PDF.
Not built: client delivery (`app/delivery` is a placeholder), client management (`clients` collection unused), admin UI for recruiter accounts.

## Layout

- `app/` Next.js 14 App Router pages. `app/interview/[token]` is the public candidate page; everything else is recruiter-only.
- `components/` UI (`ui/`, `layout/`, feature folders). `src/lib/api.ts` is the only place the frontend calls the backend; add new endpoints there with types.
- `app/api/interview-video-upload/route.ts` authorises direct Vercel Blob uploads for interview videos.
- `backend/` FastAPI. `main.py` holds most endpoints (large file; prefer adding new routers in new modules, the way `auth.py` does). `db.py` exposes Mongo collections, `prompts.py` holds parse prompts, `object_storage.py` abstracts local disk vs Vercel Blob, `weaviate_service.py` is the optional vector backend, `analysis_client.py` is the only route to video analysis, `profile_pdf.py` renders the uplift PDF.
- `analysis/` private FastAPI service for video analysis (OpenCV frames, MediaPipe head pose, pyannote speakers; ARCHITECTURE.md D1). Its own `pyproject.toml`/`uv.lock`/`requirements.txt` and tests. The backend calls it with `ANALYSIS_SHARED_SECRET`; never add torch/OpenCV/MediaPipe/pyannote to `backend/`. See `analysis/ANALYSIS_SETUP.md`.
- `vercel.json` routes `/api/backend/*` to the FastAPI service and everything else to Next.js; the `analysis` service has no public route and is bound to the backend as `ANALYSIS_SERVICE_URL`.

## Running

Backend (Python 3.12, as pinned in `backend/pyproject.toml`):
```
cd backend
python -m venv .venv && .venv/bin/pip install -r requirements.txt   # or: uv sync
python -m scripts.migrate        # idempotent: match dedupe + indexes; rerun after index changes
uvicorn main:app --reload        # http://127.0.0.1:8000/docs
python create_recruiter.py --email you@example.com --name "Your Name"
```
Required env in `backend/.env`: `OPENAI_API_KEY`, `MONGODB_URI`, `AUTH_SECRET` (required when `APP_ENV=production`), `FRONTEND_URL`. Optional: `VECTOR_BACKEND` (`mongodb`|`weaviate`) + `WEAVIATE_URL`/`WEAVIATE_API_KEY`, `BLOB_READ_WRITE_TOKEN`, `SMTP_HOST`/`SMTP_PORT`/`SMTP_USER`/`SMTP_PASSWORD`/`EMAIL_FROM`, `ANALYSIS_SERVICE_URL` (blank locally = in-process analysis) + `ANALYSIS_SHARED_SECRET`. Analysis service env (`ANALYSIS_SHARED_SECRET`, `BLOB_READ_WRITE_TOKEN`, `HUGGINGFACE_TOKEN`, `FACE_LANDMARKER_MODEL_PATH`): see `analysis/ANALYSIS_SETUP.md`.

Frontend:
```
npm install
NEXT_PUBLIC_API_URL=http://127.0.0.1:8000 npm run dev   # http://localhost:3000
npm run build && npm run lint
```

CI (`.github/workflows/ci.yml`, see `docs/DEPLOYMENT.md`) runs backend tests, analysis-service tests and frontend lint, type check and build on every PR; keep it green. Vercel deploys a preview per PR and production on merge to `main`.

Tests: `cd backend && python -m pytest -q` and `cd analysis && python -m pytest -q`. Run the specific test file for the area you change; add tests for new backend behaviour. There are no frontend tests yet.

## Conventions and rules

- Never commit secrets or `.env` files. API keys stay server-side; never expose them via `NEXT_PUBLIC_*`.
- Every recruiter endpoint must use `dependencies=[Depends(get_current_recruiter)]`. Public candidate endpoints are keyed by interview token and must check the token and expiry.
- MongoDB is the source of truth; the vector store holds only vectors and IDs.
- Store files through `ObjectStorage`, never by writing paths directly, so local and Vercel Blob both work.
- Responsible AI rules (do not weaken): AI output presents facts and scores, never a hiring decision; video observations stay separate from scores and must pass the prohibited-terms filter; no face or voice embeddings are stored; uplifted profiles use only CV-verified facts and need recruiter confirmation before generation.
- Keep long-running work (video assessment) in resumable, checkpointed stages to fit serverless limits.
- Models in use: `gpt-4o-mini` (parsing), `gpt-4o` (reasoning), `text-embedding-3-small` (1536-d), `tts-1`, `whisper-1`.
- Match the existing UI: Tailwind, crimson brand colour, components from `components/ui`.
- Call OpenAI through the async client (`AsyncOpenAI`) or `asyncio.to_thread`; never make a blocking call inside an `async def` endpoint.
- Do not add work to the FastAPI startup hook; one-off data fixes and indexes go in an idempotent migration script.
- When a change touches an area of `main.py`, move that area into its own router module in the same PR. No big-bang split.
- Frontend uses npm (`package-lock.json`) only.

## Known issues (see docs/REQUIREMENTS.md, "Gaps, risks and open questions")

- Candidate review maps disposition "Not Willing" to status `Sent`, which should mean "delivered to client".
- Uplift status `Delivered` is defined but never set.
- `POST /matches/analyse-top/{job_id}` is documented but not implemented; the frontend loops single analyses.
- Public interview assessment and TTS endpoints can be called repeatedly by anyone with a link (OpenAI cost).
- Matching is all-to-all on every upload; will not scale without limits or a queue.
