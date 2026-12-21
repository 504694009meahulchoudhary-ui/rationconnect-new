# Ration Connect

A multi-page product preview for a hybrid physical and digital public distribution information service. The product includes household, Fair Price Shop, warehouse, transporter, administration and grievance workflows; animated 3D presentation; status and tracking; and a responsive brand system.

## Run locally

Requires Python 3.10+, Docker Desktop with Compose, and the packages in `requirements.txt`.

1. Copy `.env.example` to `.env`.
2. Replace `POSTGRES_PASSWORD` with a strong password. Put the same password in `DATABASE_URL` (URL encode special characters). Replace `JWT_SECRET_KEY` with at least 32 random characters. You can generate one with `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
3. Install packages and start PostgreSQL:

```powershell
python -m pip install -r requirements.txt
docker compose up -d postgres
```

4. Create the first administrator account. The command prompts for the password and creates the PostgreSQL schema and sample product records:
python server.py create-user --role admin --email admin@example.com --name "Network Administrator"


5. Start the web product:
python server.py


Open http://127.0.0.1:8000. The server listens on localhost by default. Set COOKIE_SECURE=true behind HTTPS. The default local HTTP setting is intended only for development. For local password recovery only, set APP_ENV=development and EXPOSE_RESET_LINK=true; the reset link is then shown for testing. Before deployment, set APP_ENV=production, EXPOSE_RESET_LINK=false, APP_BASE_URL to the public HTTPS URL, COOKIE_SECURE=true, and configure SMTP_HOST, SMTP_PORT, SMTP_FROM, and SMTP credentials. Production recovery is disabled until SMTP is configured.

## Deploy on Vercel

The Vercel FastAPI entry point is the root `app.py`, which exports the ASGI adapter in `api/index.py`. Add these environment variables to the Vercel project for **Production**, **Preview**, and **Development** as needed, then redeploy:

- `DATABASE_URL`: the pooled Neon PostgreSQL connection string copied from Neon's **Connect** dialog (use the endpoint with `-pooler` and TLS enabled). Vercel cannot connect to the local database in `compose.yaml` or to `127.0.0.1`.
- `JWT_SECRET_KEY`: a unique random value with at least 32 characters. Generate one with `python -c "import secrets; print(secrets.token_urlsafe(48))"` and keep it private.
- `COOKIE_SECURE=true`
- `APP_ENV=production`
- `APP_BASE_URL=https://rationconnect.vercel.app` (use the deployed domain assigned to your project)
- `SMTP_HOST`, `SMTP_PORT`, `SMTP_FROM`, and, when required by the provider, `SMTP_USERNAME` and `SMTP_PASSWORD` for password recovery.

Vercel loads the FastAPI app from `app.py`; it does not start the standalone `ThreadingHTTPServer`. The app serves the frontend files bundled from `static/`, dispatches `/api/*` to the existing backend, and uses a small per-instance Psycopg pool. On startup it applies unapplied, numbered SQL migrations under a PostgreSQL advisory lock, then seeds the fictional preview records only when absent. Existing database contents are preserved.

The database user must be allowed to create tables and indexes for the initial migration. The `DATABASE_URL` should use Neon's pooled endpoint with TLS enabled; do not use a local Compose URL or commit connection strings. The website remains available if database settings are missing or the database cannot be reached. API endpoints then return a generic JSON `503` message while Vercel runtime logs record configuration or database errors. Redeploy after editing Vercel environment variables so the new function receives them.

Staff accounts are created by an administrator with python server.py create-user --role dealer|warehouse|transporter|grievance --email ... --name .... Public signup can create household (beneficiary) accounts only and checks that password confirmation matches. The forgot-password form sends a one-time link through SMTP in production; links expire after 30 minutes and reset all active sessions. Users cannot assign themselves staff or administrator access. Sign out invalidates the stored session as well as clearing the cookie.
Authentication and authorization
- PostgreSQL stores users, password hashes, roles, and revocable sessions alongside product records.
- Passwords use Argon2id through argon2-cffi; plaintext passwords are never stored.
- Login creates a signed HS256 JWT with issuer, audience, subject, issue time, expiry and session ID claims. The JWT is an HTTP-only, SameSite=Strict cookie. API requests validate the signature and expiry, then confirm the user remains active and the server-side session has not been revoked.
- API authorization uses the current role from PostgreSQL, not a role supplied by the browser or token. The public role picker and /api/demo/login endpoint have been removed.
- Same-origin checks are applied to auth mutations when a browser Origin header is present. Login attempts are limited per source IP.
- Configure a unique 32+ character JWT_SECRET_KEY. For a production deployment use HTTPS, set COOKIE_SECURE=true, restrict database network access, and manage secrets outside source control.
Pages and product workflows
Public pages include Home, About, How it works, Check status, Track consignment, Find a ration shop, Rights, Entitlements, Help, Grievance tracking, FAQ, Contact, Accessibility, Privacy, Sign in, Registration and Product walkthrough. Role workspace routes require a matching authenticated role.

The language control cycles English, Hindi and Kannada. Accessibility settings for larger text, contrast and reduced motion are stored in the browser.
- Warehouse dispatch: verify stock, create a consignment and record dispatch events.
- Transport checkpoints: record in-transit, delayed and arrived events. Delay is separate from delivery stage.
- Dealer verification: verify the received quantity. A mismatch is flagged and does not add stock.
- Distribution: check shop stock and illustrative monthly commodity caps; request keys prevent duplicate receipts.
- Grievances: household accounts submit concerns; grievance officers apply allowed status transitions.
- Administration: review network metrics and reset sample service records.
All consignments, people, shops, routes and quantities are fictional sample data. This is not connected to government identity, PDS records, messaging, maps, GPS or ePoS systems. Entitlement quantities are illustrative, not universal. Do not enter real beneficiary information or expose this development server to the public internet.
API
Method	Endpoint	Access	Purpose
GET	/api/health	Public	Service health
GET	/api/public/status	Public	Fictional household status
GET	/api/public/consignments/{id}	Public	Sample route and checkpoints
GET	/api/public/grievances/{id}	Public	Case status by reference
GET	/api/session	Public	Current authenticated user summary
POST	/api/auth/register	Public	Create beneficiary account only
POST	/api/auth/login	Public	Authenticate and issue JWT cookie
POST	/api/auth/forgot-password	Public	Request a one-time recovery link
POST	/api/auth/reset-password	Public	Consume a recovery token and revoke sessions
POST	/api/auth/logout	Signed in	Revoke session and clear cookie
GET	/api/state	Signed-in role	Role-filtered operational data
POST	/api/demo/reset	Admin	Reset local sample records
POST	/api/warehouse/dispatch	Warehouse	Create and dispatch a consignment
POST	/api/consignments/checkpoint	Transporter	Record a checkpoint or delay
POST	/api/consignments/verify	Dealer	Verify received quantity
POST	/api/transactions	Dealer	Stock- and entitlement-checked distribution
POST	/api/grievances	Beneficiary	Submit a concern
POST	/api/grievances/update	Grievance officer	Update a case
Project files
server.py             HTTP server, PostgreSQL persistence, JWT auth and role checks
app.py                Vercel FastAPI entry point
api/index.py          ASGI adapter for the existing API and static frontend
migrations/           Versioned PostgreSQL schema migrations
static/index.html     Product homepage and persistent site shell
static/pages.js       Public routes, auth forms, history navigation and translations
static/app.js         Role workspaces, product journeys and actions
static/app.css        Brand system and responsive layouts
static/routes.css     Product pages, 3D shipment and route animation
compose.yaml          Local PostgreSQL service
.env.example          Configuration template; copy to ignored .env
requirements.txt      Python dependencies
docs/IMPLEMENTATION.md Data model, permissions and source decisions


Not included
No external identity, government, SMS, WhatsApp, IVR, live GPS or map integration is configured. Password recovery requires SMTP settings in production; phone OTP is not configured. Database backups, managed hosting, audit retention policy, additional schema migrations and independent security review are needed before production use.

Once saved, reply **done**. We'll continue with `compose.yaml`.
