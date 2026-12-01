# Paperwork Navigator — Frontend

Next.js and TypeScript frontend for the UW Post-Completion OPT MVP.

## Local development

Start the backend first (see [backend/README.md](../backend/README.md)); it serves the API at http://127.0.0.1:8000. Then:

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:3000 and sign in with any email. Start the backend with `AUTH_ALLOW_MOCK_CODE=true`; it sends no email and the code is `000000`. Without that flag the API refuses the code.

## Talking to the backend

All data comes from the backend OPT API. The frontend keeps no rules or date math of its own.

- `lib/api.ts`: fetch wrapper and response types. Sends `Authorization: Bearer <token>`; the token from login is kept in localStorage.
- `lib/demo.ts`: shared client store behind `useDemoProfile()`. It maps API fields to the page fields, sends edits, and turns the backend plan into the Timeline view. A `401` sends the user back to `/login`.
- Backend URL: `NEXT_PUBLIC_API_BASE_URL` (see `.env.example`); defaults to http://127.0.0.1:8000.

| Frontend runs on | `NEXT_PUBLIC_API_BASE_URL` |
|---|---|
| `localhost` | http://127.0.0.1:8000 (default) |
| pre-prod | https://newcomer-navigator-preprod.vercel.app |
| prod | https://newcomer-navigator-backend.vercel.app |

The full API contract is the backend's `/docs` page.

## Production build

```bash
npm run build
```

## Current status

The pages are connected to the backend OPT API:
- Login is email plus a code. The backend sends no email. The code is `000000` only when the backend is started with `AUTH_ALLOW_MOCK_CODE=true`.
- Each user's data lives in the backend (Postgres when `DATABASE_URL` is set, otherwise memory).
- Task content, processing times, sources, and office contacts come from `backend/catalog/` (reviewed 2026-11-16).
- The AI assistant answers from that catalog and the student's plan, and refuses out-of-scope topics.

OPT timeline dates still need confirmation from UW ISS or USCIS before you file.

## Deployment

The frontend deploys from the `frontend/` directory with Next.js on Vercel. Set `NEXT_PUBLIC_API_BASE_URL` in each Vercel project to the matching backend.

Changes are submitted through a feature branch into pre-prod, then promoted to prod after testing.
