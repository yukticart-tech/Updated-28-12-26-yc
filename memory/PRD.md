# YuktiCart — PRD

## Original request
Imported repo (frontend = final UI, backend = working APIs). Task 1: audit & wire only, no UI changes; report and wait for approval.

## Stack
React 19 (CRA+craco, Tailwind, shadcn) · FastAPI + Motor/MongoDB · Emergent Object Storage (logos/media)

## Done (2026-12-27)
- Created missing backend/.env (MONGO_URL, DB_NAME=yukticart, CORS_ORIGINS, ADMIN_PHONES empty) and frontend/.env (REACT_APP_BACKEND_URL)
- Installed frontend node_modules + backend requirements; both services run, home compiles

## Open items
- P0: POST /api/clicks missing in backend (RedirectScreen /go/:slug broken)
- P0: ADMIN_PHONES empty -> nobody can open /admin
- P1: EMERGENT_STORAGE_KEY missing -> logo/media upload & serving fail
- P2: REACT_APP_WHATSAPP_NUMBER missing -> WhatsApp button hidden
- P2: OTP is demo (returned in API response, no SMS)
