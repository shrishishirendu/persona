# Persona architecture assessment

Dec 17, 2026. Written by the architect (Claude) for the project owner and the developer session. `CLAUDE.md` holds the short rules; this file holds the reasoning and the plan. Decisions marked **Decided** are in force; **Proposed** ones wait for the owner.

## Verdict on the stack

**Keep the stack.** Next.js 14 + FastAPI + MongoDB Atlas + OpenAI on Vercel is a sound, common setup for a product at this stage, and the code already handles the hard serverless parts (direct-to-Blob uploads, private blobs, resumable checkpointed video assessment). A rewrite would cost months and fix nothing the owner can see. The problems below are fixable in place, each in a small PR.

The one structural change worth making is to move the heavy video-analysis code (torch, pyannote, MediaPipe, OpenCV) out of the main API function (see A1).

## How it fits together today

```
Browser (recruiter)        Browser (candidate, /interview/[token])
        \                         |            \
         Next.js 14 (Vercel)      |             Vercel Blob (direct video upload,
         app/, components/        |             authorised by app/api/interview-video-upload)
              | src/lib/api.ts    |
              v                   v
        /api/backend/*  ->  FastAPI (one Vercel Python function, backend/main.py)
                              |-- MongoDB Atlas (records + default vector search)
                              |-- Weaviate (optional vectors)
                              |-- OpenAI (parse, embed, reason, TTS, Whisper)
                              |-- Vercel Blob (CVs, videos, PDFs; private)
                              |-- SMTP (invites, password reset)
                              '-- MediaPipe + pyannote + torch (video observations)
```

## Pain points and recommendations

Ordered by value for effort. "Size" is a rough PR size.

| # | Pain point | Why it matters | Recommendation | Size |
|---|---|---|---|---|
| A1 | torch, torchaudio, pyannote, MediaPipe and OpenCV ship in the same function as every API endpoint | The bundle is close to Vercel's 500 MB Python limit and needs the "large functions" beta to grow; every endpoint, including login, pays for that bundle on cold start and in deploy time | **Done** (step 2b, PRs #5/#6): video analysis is the private `analysis/` Vercel service, called via `backend/analysis_client.py` | M |
| A2 | Sync `OpenAI()` client called inside `async def` endpoints (about 12 call sites) | Each OpenAI call blocks the event loop, so one slow GPT-4o call stalls every other request on that instance (Vercel fluid compute shares instances) | **Done** (step 2, PR #4): one shared `AsyncOpenAI` client | S |
| A3 | Motor is deprecated; it passed end of life on May 14, 2026 and gets only critical fixes until May 14, 2027 | No more bug fixes; must move before May 2027 | **Done** (step 2, PR #4): `AsyncMongoClient` | S |
| A4 | No CI | Nothing checks a PR before merge; review relies on trust | **Done** (Dec 17, 2026): GitHub Actions CI plus Vercel preview/production deploys; see `docs/DEPLOYMENT.md` | S |
| A5 | Startup hook dedupes all matches and creates indexes on every cold start | Slow cold starts and wasted Atlas work as data grows | **Done** (step 2, PR #4): `python -m scripts.migrate`; run it once per environment after deploys that add indexes | S |
| A6 | Matching is all-to-all and writes a match row for every candidate on every upload | Cost and latency grow as jobs x candidates; the match list fills with noise | **Decided:** keep the top N (default 50, env `MATCH_TOP_N`) per job/candidate. A background queue comes later only if volume needs it | S |
| A7 | Login rate limit held in process memory | Resets on every cold start and is not shared across instances, so it barely limits anything on Vercel | **Done** (step 2, PR #4): `backend/rate_limit.py`, Mongo `rate_limit_events` with TTL | S |
| A8 | `main.py` is 4,300 lines | Hard to review, merge conflicts between steps | **Decided:** no big-bang split. New features go in new router modules; when a step touches an area of `main.py`, move that area into its own router in the same PR (interviews, matches, uplift, jobs/candidates) | ongoing |
| A9 | Frontend: 50-60 KB page files, no tests, two lockfiles (`package-lock.json` and `pnpm-lock.yaml`), Next.js pinned to 14.2.5 | Hard to change safely; lockfile drift; missed security patches | **Decided** (updated Dec 17, 2026): npm only and Next 14.2.35 are done. `npm audit` still lists critical and high advisories for every 14.x; fixes exist only in 15.5.x+. Mitigated now: the image optimizer is off (`images.unoptimized`); the app uses no Server Actions, Next rewrites, middleware or WebSockets, and runs on Linux, so the rest have little reach. **Upgrade to the latest Next 15.5.x (React 19) as step 2c, before production launch.** Split big pages when touched | S |
| A10 | Logging is `print()` | Hard to search Vercel logs or trace one interview | Use the `logging` module with a request/interview id; do as part of A8 moves | S |
| A11 | No data ownership: every recruiter sees every job, candidate and client | Fine for one agency; blocks multi-agency use | Waiting on the owner's answer to the tenancy question in `docs/REQUIREMENTS.md`. If one agency only, no change | - |
| A12 | Docs drift: backend README says Render; `CLAUDE.md` said Python 3.13 while `pyproject.toml` pins 3.12 | Onboarding confusion | Fixed in this PR for `CLAUDE.md`; README fix goes with step 1 | S |
| A13 | `requirements.txt` allows `vercel>=0.5,<1` while `uv.lock` pins 0.10.0; with 0.13 the Blob client import breaks | Whichever file a deploy installs from decides whether storage works | **Done** (PRs #2, #4): `requirements.txt` files are exported from each `uv.lock` | S |

What is already good and should stay: private Vercel Blob storage behind `ObjectStorage`; direct browser-to-Blob video uploads (avoids the 4.5 MB request limit); the claim/checkpoint pattern for video assessment; lazy imports of the ML libraries; the vector-backend switch; Argon2 + JWT cookies with session versioning; the responsible-AI filters and their tests.

## Decision D1: where video analysis runs (Decided, Dec 17, 2026: option 2; built in step 2b)

| Option | What it means | Trade-off |
|---|---|---|
| 1. Leave it in the main API (enable Vercel large functions) | No code change | Every endpoint keeps the heavy bundle and slow cold starts; relies on a beta |
| **2. Second Vercel service in the same project (recommended)** | A small `analysis/` FastAPI app holding `recording_observations.py` and its ML deps; the main API calls it over HTTP with a shared secret. Main backend drops torch/pyannote/MediaPipe/OpenCV from its requirements | Same repo, same deploy, no new vendor; main API becomes small and fast |
| 3. Separate container host (Railway, Cloud Run, Fly) | Same split, but the analysis service runs as a long-lived container | No serverless time limits, but a second platform, bill and deploy to manage |

The owner chose option 2: it keeps everything in one place. Option 3 only becomes worth it if interview volume makes the checkpointed serverless runs too slow.

## Revised work order for the developer

Step numbers match `docs/CLAUDE_CODE_PROMPT.md`.

1. Get it running (+ `.env.example` files, README fix).
2. ~~Platform hygiene~~ done (PR #4). 2b ~~Video analysis service~~ done (PR #5). Both reached `main` through PR #6.
2c. **Next.js 15.5 upgrade** (A9): latest 15.5.x patch with React 19; `params` become async in route components; keep CI green; check every page on a preview deploy.
3. Known bugs. Use the Mongo rate limiter from A7 for the public endpoints; include A6. Move the interviews area of `main.py` into its own router in the same PR (A8).
4. Client management (FR-10.1), as a new router.
5. Client delivery (FR-9).
6. Admin for recruiter accounts (FR-1.6) and audit log (NFR-7).
7. Privacy and consent (NFR-5, NFR-6).

D1 (option 2) goes in as its own PR after step 2, as step 2b: add an `analysis/` service to `vercel.json`, move `recording_observations.py` and its ML dependencies there, call it from the main API with a shared secret (`ANALYSIS_SERVICE_URL`, `ANALYSIS_SHARED_SECRET`), keep the checkpointed stages, and keep the existing tests passing against the new module. Locally, the main API may import the module directly when `ANALYSIS_SERVICE_URL` is unset.

## Working rules for PRs

- Branch every step from the latest `main` and target `main`. Do not stack PRs: GitHub does not retarget a stacked PR when its base branch is kept, so merging it lands the code on the base branch instead of `main` (this happened with #4 and #5).

## PR review checklist (what the architect checks)

- One step per PR, with a summary, how it was tested, and follow-ups.
- CI green; new backend behaviour has tests.
- Recruiter endpoints use `get_current_recruiter`; public endpoints check token and expiry.
- New endpoints live in a router module, typed in `src/lib/api.ts`.
- Files go through `ObjectStorage`; no secrets or `.env` files; no keys in `NEXT_PUBLIC_*`.
- Responsible-AI rules in `CLAUDE.md` untouched or strengthened.
- No new dependency or service without a line in this file saying why.
