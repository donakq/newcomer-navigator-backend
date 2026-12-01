# Paperwork Navigator

Helps first-time UW F-1 students apply for post-completion OPT: what to do next, the latest date for each step, and who to ask.

This repo holds both parts of the app:

| Folder | What | Details |
|---|---|---|
| [`backend/`](backend/README.md) | FastAPI API: rules engine, task catalog, chat | [backend/README.md](backend/README.md) |
| [`frontend/`](frontend/README.md) | Next.js web UI | [frontend/README.md](frontend/README.md) |
| `docs/` | Implementation plans | |

## Environments

| | Pre-prod (testing) | Production |
|---|---|---|
| Branch | `pre-prod` | `prod` |
| Backend | https://newcomer-navigator-preprod.vercel.app | https://newcomer-navigator-backend.vercel.app |
| Frontend | https://newcomer-navigator-web-preprod.vercel.app | https://newcomer-navigator-web.vercel.app |

All sites are public. The backend serves its API docs at `/docs`; its root `/` redirects there.

## Workflow

1. Create a branch from `pre-prod`, make your changes, and open a PR into `pre-prod`.
2. After the PR is merged, Vercel redeploys pre-prod automatically. Test on the pre-prod URLs.
3. When it looks good, open a PR from `pre-prod` into `prod`. Merging it updates production.

Never push directly to `prod`. A change that touches both the API and the UI goes in one PR, so both parts move to pre-prod and prod together.

## Run everything locally

Backend (terminal 1):

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
AUTH_ALLOW_MOCK_CODE=true uvicorn app.main:app --reload
```

Frontend (terminal 2):

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:3000. The frontend calls the backend at http://127.0.0.1:8000 (set `NEXT_PUBLIC_API_BASE_URL` to change it). With `AUTH_ALLOW_MOCK_CODE=true`, sign in with any email and the code `000000`. That code is refused when the flag is unset.

## Status

The OPT flow is wired end to end: onboarding, the date engine, task templates T01–T06, and a checklist and timeline that share one plan.

- **Content** in `backend/catalog/` is the reviewed 2026-11-16 UW post-completion OPT text (official sources, task steps, and federal filing rules). It is not placeholder copy. The policy pack still has no named reviewer; the API adds a warning for that.
- **AI assistant** classifies a question, then answers from that catalog and the student's plan. A date in an answer has to come from the date engine. When the model is unavailable, the assistant does not guess a next step: it points to an official source and to UW ISS.
- **Login.** The code `000000` works only when `AUTH_ALLOW_MOCK_CODE=true` (local development, the test suite, and pre-prod if that project sets the flag). This app does not send email. When the flag is unset, sign-in fails closed (`503 login_unavailable`) instead of accepting `000000`. Do not set the flag on production.
- **Data** is stored in Postgres when `DATABASE_URL` is set (the Vercel backends use Neon). Without it, data stays in memory.

Environment variables for the Vercel backends are listed in [backend/README.md](backend/README.md#deployment-vercel).
