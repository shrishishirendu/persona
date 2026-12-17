# CI/CD

How code gets from a branch to production. Owner: architect (see `docs/ARCHITECTURE.md`).

## Flow

1. Developer pushes a branch and opens a pull request.
2. **GitHub Actions CI** (`.github/workflows/ci.yml`) runs on every PR and on `main`:
   - Backend: `uv sync --frozen` from `backend/uv.lock`, then `pytest`.
   - Frontend: `npm ci`, `npm run lint`, `tsc --noEmit`, `npm run build`.
3. **Vercel preview deploy**: Vercel's GitHub integration builds every PR and posts a preview URL on it. Test the change there.
4. Merge when CI is green and the architect has reviewed.
5. **Vercel production deploy**: merging to `main` deploys production automatically.
6. Roll back from the Vercel dashboard (Deployments → a previous deployment → Promote to Production) if something breaks.

CI needs no secrets: tests use fakes and dummy env values. Deploy credentials live only in Vercel.

## One-time setup (owner)

1. In Vercel, open the project (or Add New → Project) and connect it to the GitHub repo `shrishishirendu/persona`. Production branch: `main`. Root directory: the repo root (`vercel.json` defines the frontend and backend services).
2. In the Vercel project's Settings → Environment Variables, add the backend variables listed in `CLAUDE.md` for **Production**, and for **Preview** too. Use a separate MongoDB database (or Atlas project) and a separate Blob store for Preview so previews never touch production data.
3. Optional, if the repo is on a GitHub plan that supports it for private repos: in GitHub Settings → Branches, protect `main` and require the "Backend tests" and "Frontend lint, type check and build" checks.

## Rules

- Never commit `.env` files; Vercel holds the real values.
- The frontend uses npm only (`package-lock.json`). The backend's source of truth for dependencies is `backend/uv.lock`; keep `requirements.txt` in step with it (see ARCHITECTURE.md A13).
- Database migrations (indexes, data fixes) run from `backend/scripts/migrate.py`, not on app startup (ARCHITECTURE.md A5).
