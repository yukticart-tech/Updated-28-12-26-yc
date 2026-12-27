# YuktiCart — PRD

## Original request
Imported repo (frontend = final UI, backend = working APIs). Task 1: audit & wire only, no UI changes; report and wait for approval.

## Stack
React 19 (CRA+craco, Tailwind, shadcn) · FastAPI + Motor/MongoDB · Emergent Object Storage (logos/media)

## Done (2026-12-27)
- Created missing backend/.env (MONGO_URL, DB_NAME=yukticart, CORS_ORIGINS, ADMIN_PHONES empty) and frontend/.env (REACT_APP_BACKEND_URL)
- Installed frontend node_modules + backend requirements; both services run, home compiles
- Added authenticated `POST /api/clicks`; it validates the active brand, records click ID/user/brand/timestamp in MongoDB, and returns the private tracking URL
- Wired the existing cashback CTA to `/go/:slug`; the redirect screen records the click and safely redirects to the backend-returned URL
- Provisioned Emergent Object Storage and verified a storage upload/download round-trip for existing logo/media routes
- Added quoted `ADMIN_PHONES` and `REACT_APP_WHATSAPP_NUMBER` placeholders; WhatsApp stays hidden until a valid number is supplied
- Focused verification passed: click endpoint no-link and happy paths, MongoDB click indexes/log record, browser CTA-to-redirect-screen flow, storage round-trip, API/frontend health

## Open items
- P1: Replace `ADMIN_PHONES` placeholder with the confirmed 10-digit admin mobile number
- P1: Add each brand's real HTTPS `trackier_url` in admin before enabling live redirects; currently no brand has one configured
- P2: Replace `REACT_APP_WHATSAPP_NUMBER` placeholder with the support WhatsApp number (country code included)
- P2: OTP is demo (returned in API response, no SMS)
- P2: Wallet entries remain sample preview data until live affiliate postbacks are integrated
