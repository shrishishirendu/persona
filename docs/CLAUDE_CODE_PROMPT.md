# Starter prompt for Claude Code

Paste the prompt below into Claude Code at the root of this repository. `CLAUDE.md` loads automatically; this prompt sets the plan.

---

You are joining development of Persona, an AI recruitment platform (Next.js 14 frontend, FastAPI backend, MongoDB, OpenAI). Read `CLAUDE.md` and `docs/REQUIREMENTS.md` first, then skim `backend/main.py`, `src/lib/api.ts` and `app/candidate-review/page.tsx` to understand the pipeline.

Work in this order. Finish and verify each step before starting the next, and stop to ask me when a requirement is unclear or one of the open questions in `docs/REQUIREMENTS.md` blocks you.

1. **Get it running.** Set up the backend and frontend locally, run the backend test suite, and tell me what fails or what env vars are missing. Add `backend/.env.example` and `.env.local.example` listing every variable with a one-line comment (no real values).
2. **Fix the known bugs** listed in `CLAUDE.md`: the "Not Willing" → `Sent` status mapping, rate-limiting/abuse of the public interview assessment and TTS endpoints (only allow assessment once per completed interview and TTS only for open, unexpired interviews), and remove or implement `POST /matches/analyse-top/{job_id}`. Add tests for each fix.
3. **Client management (FR-10.1).** CRUD for client companies and contacts using the existing `clients` collection, linked from jobs. Backend router in a new module, typed functions in `src/lib/api.ts`, and a Clients page in the sidebar.
4. **Client delivery (FR-9).** Replace the placeholder `app/delivery` page: pick generated profiles for a job, send them to a client contact by email with secure, expiring links to the PDFs, record what was sent/when/to whom, and move the match to `Sent` and the profile to `Delivered`. Then add client feedback (approve / reject / request interview) visible on the match.
5. **Admin for recruiter accounts (FR-1.6)** and an audit log of recruiter actions (NFR-7).
6. **Privacy and consent (NFR-5, NFR-6):** a consent step on the interview page stored on the interview record, and a retention/deletion job for CVs, videos and transcripts.

Rules:
- Keep the responsible-AI rules in `CLAUDE.md` intact.
- New backend code goes in new modules/routers rather than growing `main.py`; protect recruiter endpoints with `get_current_recruiter`.
- Use a branch per step and open a pull request for each, with a short summary, how you tested it, and any follow-ups.
- Never commit secrets.
