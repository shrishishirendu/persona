# Starter prompt for Claude Code

Paste the prompt below into Claude Code at the root of this repository. `CLAUDE.md` loads automatically; this prompt sets the plan.

---

You are joining development of Persona, an AI recruitment platform (Next.js 14 frontend, FastAPI backend, MongoDB, OpenAI). Read `CLAUDE.md` and `docs/REQUIREMENTS.md` first, then skim `backend/main.py`, `src/lib/api.ts` and `app/candidate-review/page.tsx` to understand the pipeline.

Work in this order (it mirrors `docs/ARCHITECTURE.md`). Finish and verify each step before starting the next, and stop to ask me when a requirement is unclear or one of the open questions in `docs/REQUIREMENTS.md` blocks you.

1. **Get it running.** Set up the backend and frontend locally, run the backend test suite, and tell me what fails or what env vars are missing. Add `backend/.env.example` and `.env.local.example` listing every variable with a one-line comment (no real values).
2. **Platform hygiene** (see `docs/ARCHITECTURE.md`, items A2, A3, A5, A7, A9, A13). CI already runs on every PR (`docs/DEPLOYMENT.md`); keep it green. Switch OpenAI calls to `AsyncOpenAI`; migrate `db.py` from Motor to PyMongo's async API; move startup dedupe and index creation into an idempotent `backend/scripts/migrate.py`; store login rate-limit attempts in a Mongo TTL collection; bump Next.js to the latest 14.2.x patch; regenerate `backend/requirements.txt` from `uv.lock` so the two agree. No behaviour change; tests must stay green.
2b. **Split video analysis into its own Vercel service** (`docs/ARCHITECTURE.md`, decision D1). Move `recording_observations.py` and torch/pyannote/MediaPipe/OpenCV out of the main backend's requirements into an `analysis/` service in `vercel.json`, called over HTTP with a shared secret. No change to what recruiters or candidates see.
2c. **Upgrade Next.js to the latest 15.5.x** (React 19), per `docs/ARCHITECTURE.md` A9. Fix async `params`/`searchParams` and any React 19 type changes; `npm audit` should show no critical Next advisories; keep CI green.
3. **Fix the known bugs** listed in `CLAUDE.md`: the "Not Willing" → `Sent` status mapping, rate-limiting/abuse of the public interview assessment and TTS endpoints (only allow assessment once per completed interview and TTS only for open, unexpired interviews), and remove or implement `POST /matches/analyse-top/{job_id}`. Reuse the Mongo rate limiter from step 2 for the public endpoints. Limit matching to the top N per job/candidate (`MATCH_TOP_N`, default 50; ARCHITECTURE.md A6). Add tests for each fix.
4. **Client management (FR-10.1).** CRUD for client companies and contacts using the existing `clients` collection, linked from jobs. Backend router in a new module, typed functions in `src/lib/api.ts`, and a Clients page in the sidebar.
5. **Client delivery (FR-9).** Replace the placeholder `app/delivery` page: pick generated profiles for a job, send them to a client contact by email with secure, expiring links to the PDFs, record what was sent/when/to whom, and move the match to `Sent` and the profile to `Delivered`. Then add client feedback (approve / reject / request interview) visible on the match.
6. **Admin for recruiter accounts (FR-1.6)** and an audit log of recruiter actions (NFR-7).
7. **Privacy and consent (NFR-5, NFR-6):** a consent step on the interview page stored on the interview record, and a retention/deletion job for CVs, videos and transcripts.

Rules:
- Keep the responsible-AI rules in `CLAUDE.md` intact.
- New backend code goes in new modules/routers rather than growing `main.py`; protect recruiter endpoints with `get_current_recruiter`.
- Use a branch per step, cut from the latest `main` and targeting `main` (never stack PRs), and open a pull request for each, with a short summary, how you tested it, and any follow-ups.
- Never commit secrets.
- An architect reviews each PR against the checklist in `docs/ARCHITECTURE.md`; address review comments in the same branch.
