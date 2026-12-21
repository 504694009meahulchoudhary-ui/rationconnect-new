# Implementation reference

## Scope

Ration Connect is a multi-page product preview with PostgreSQL-backed product data and authentication. Sample records are fictional; no government identity, PDS, or external provider integration is present.

## Deployment and database

- Vercel loads the FastAPI application exported by the root `app.py`; the standalone `ThreadingHTTPServer` is used only when running `server.py` directly.
- The ASGI adapter serves files from `static/` and routes `/api/*` requests through the existing API handler. Vercel includes `static/` and `migrations/` in the function bundle.
- Configure `DATABASE_URL` with the Neon pooled connection string and TLS enabled. A small per-instance Psycopg pool limits connections; use a Neon pooler endpoint for serverless deployments.
- Numbered SQL migrations are recorded in `schema_migrations` and applied once under a PostgreSQL advisory lock. The initial migration uses `IF NOT EXISTS` so an existing database created by the original schema setup can be adopted without recreating data.
- The database role needs permission to create tables and indexes for first-time setup. Keep the connection string in Vercel environment variables, never in source control.

## PostgreSQL schema

- `users`: unique email, display name, Argon2id password hash, authorised role and active state.
- `auth_sessions`: revocable server-side session IDs and expiration times linked to users. JWT `jti` maps to this session.
- `password_reset_tokens`: hashed one-time reset tokens with a 30-minute expiry and a used timestamp.
- `inventory`, `warehouse_inventory`: shop and warehouse quantities in kilograms.
- `consignments`, `events`: delivery status, independent delay flag and event history.
- `transactions`: distribution records, beneficiary account relation, and idempotency request key.
- `grievances`: case category, description, shop, status, resolution note, and submitting account relation.

Beneficiary API state includes only that account's grievances and receipts. Dealer state includes transactions but not grievance records; grievance officers and administrators can review the grievance queue. Distribution forms select an active beneficiary account rather than accepting a free-text household name.

Schema changes should be added as a new numbered migration. Migrations run in the same PostgreSQL transaction as their version record.

## Authentication

Login verifies the stored Argon2id password hash, then issues an HS256 JWT containing `sub`, `jti`, `iat`, `exp`, `iss` and `aud`. The token is held in an HTTP-only, SameSite Strict cookie. Protected requests verify the JWT and query PostgreSQL for an active user and unrevoked, unexpired session. Logout revokes the database session. The secret must be configured via `JWT_SECRET_KEY` and must be at least 32 characters.

Public registration always writes role `beneficiary`; the role is never read from registration input. Staff roles are provisioned locally through the `create-user` CLI. Authorization checks the role loaded from PostgreSQL for each protected request.

## Permissions

| Role | Read scoped state | Dispatch | Checkpoint | Verify receipt | Distribute | Submit grievance | Resolve grievance | Reset sample data |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Public | Public status only | - | - | - | - | - | - | - |
| Beneficiary | Yes | - | - | - | - | Yes | - | - |
| Dealer | Yes | - | - | Yes | Yes | - | - | - |
| Warehouse | Yes | Yes | - | - | - | - | - | - |
| Transporter | Yes | - | Yes | - | - | - | - | - |
| Administrator | Yes | - | - | - | - | - | - | Yes |
| Grievance officer | Yes | - | - | - | - | - | Yes | - |

## Product behavior

- RC-1024 begins in transit with 500 kg dispatched. Matching verification makes it available; 460 kg creates a discrepancy and adds no received stock.
- A delayed checkpoint stores a separate delay flag and preserves the delivery stage.
- Distribution checks available inventory and sample entitlement caps; a unique request key handles retries.
- Grievance status transitions are validated by the API.

## Limits before production

The product has no managed database backups or restore process, MFA, external phone verification, government integration, live GPS, or independent penetration and accessibility review. Production password recovery requires a configured SMTP service and public HTTPS base URL. Local-only reset links must be explicitly enabled with `APP_ENV=development` and `EXPOSE_RESET_LINK=true`; keep that flag false in deployment. Use HTTPS and `COOKIE_SECURE=true` in hosted environments. Configure a managed secret store, database backups, monitoring, retention policy, and operational account lifecycle before real household data is accepted.
