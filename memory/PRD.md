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
- Configured phone `9156968318` as the admin account
- Focused verification passed: click endpoint no-link and happy paths, MongoDB click indexes/log record, browser CTA-to-redirect-screen flow, storage round-trip, API/frontend health
- Built modular affiliate cashback backend modules: `affiliate.py`, `ledger.py`, `wallet.py`, and `claims.py`
- Click tracking now stores user/brand/network/status and appends each generated click ID using the brand-configured sub-ID query parameter
- Added authenticated GET/POST affiliate postbacks with sanitized raw logs, transaction idempotency, commission-based cashback rates/caps, and pending/confirmed/rejected ledger updates
- Wallet balances now derive only from `wallet_transactions`; legacy preview cashback stays stored but is excluded
- Added manual UPI withdrawal requests (₹10 minimum), atomic wallet locking, admin approval/rejection, paid status and UTR recording
- Claims now match same-user/same-brand clicks from the prior 30 days and flag normalized duplicate Order IDs without cross-user ID leakage
- Added admin APIs for affiliate settings, clicks, postback logs, claims and withdrawals; affiliate configuration remains hidden from the public catalog
- Focused independent regression: 14/14 affiliate cashback tests passed after malformed-postback and claim-privacy fixes
- Added immutable, unique indexed IDs in `YC-XXXXXX` format for new users and backfilled every existing user; linked clicks/ledger/claims/reviews now use the permanent ID
- Added current-admin-only User-360 APIs: explicit user search plus complete profile, ledger balances/history, clicks, claims, withdrawals and reviews
- Added an existing-style Users search/detail tab inside `/admin`; public pages, fonts and colors remain unchanged
- User-360 does not list users before search, returns complete uncapped histories, and exposes no Mongo `_id` values
- Focused independent verification passed: 8/8 User-360 tests plus desktop/mobile admin browser flows

## Open items
- P1: Configure each brand through `/api/admin/brands/{slug}/affiliate` with its real network template, sub-ID parameter, commission share and cap
- P1: Give each affiliate network the configured `POSTBACK_SECRET` and its `/api/postback/{network}` URL
- P2: Replace `REACT_APP_WHATSAPP_NUMBER` placeholder with the support WhatsApp number (country code included)
- P2: OTP is demo (returned in API response, no SMS)
- P2: Wallet entries remain sample preview data until live affiliate postbacks are integrated
