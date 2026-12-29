# Galaxy AutoParts API

This is the FastAPI backend for Galaxy AutoParts, featuring PostgreSQL connection foundation via SQLAlchemy.

## Setup & Configuration on macOS

1. Navigate to `backend/`:
   ```sh
   cd backend
   ```
2. Create and activate the virtual environment at `backend/.venv`:
   ```sh
   python3 -m venv .venv
   source .venv/bin/activate
   ```
3. Install dependencies:
   ```sh
   pip install -r requirements.txt
   ```
4. Configure environment:
   Copy `.env.example` to `.env` and set `DATABASE_URL`:
   ```sh
   cp .env.example .env
   ```
   *(Ensure `.env` points to your PostgreSQL database, e.g. using Unix socket `/tmp`: `DATABASE_URL=postgresql+psycopg://postgresql@/galaxy_autoparts_dev?host=/tmp`)*
5. Ensure the development database `galaxy_autoparts_dev` exists in PostgreSQL:
   ```sh
   createdb -h /tmp galaxy_autoparts_dev
   ```

## Database Migrations (Alembic)

With the virtual environment active in `backend/`:
```sh
alembic current
alembic heads
alembic upgrade head
```

To generate a new migration after editing `app/models.py`:
```sh
alembic revision --autogenerate -m "describe change"
```

## Run the API

With the virtual environment active in `backend/`:
```sh
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

The API is available at `http://127.0.0.1:8000`.

## API Endpoints

### GET /api/categories
List all categories.

### GET /api/suppliers
List all suppliers.

### GET /api/vehicles
List all vehicles.

### GET /api/parts
List parts with search, filters, and pagination.

**Query parameters:**
- `search` (string) - Search across part number, part name, and brand
- `category_id` (int, optional) - Filter by category ID
- `supplier_id` (int, optional) - Filter by supplier ID
- `vehicle_id` (int, optional) - Filter by compatible vehicle ID
- `status` (Literal["available", "low_stock", "out_of_stock"], optional) - Filter by stock status
- `limit` (int, 1-200, default 100) - Pagination limit
- `offset` (int, default 0) - Pagination offset

**Stock status rule:**
- `quantity = 0` → `out_of_stock`
- `quantity ≤ minimum_stock` → `low_stock`
- `quantity > minimum_stock` → `available`

**Deterministic ordering:** by `part_number`, then `id`

### GET /api/parts/{part_id}
Get a single part by ID. Returns 404 if not found.

### GET /api/inventory/summary
Get inventory summary statistics.

**Returns:**
- `total_parts` - Total count of parts
- `available` - Parts with `quantity > minimum_stock`
- `low_stock` - Parts with `0 < quantity ≤ minimum_stock`
- `out_of_stock` - Parts with `quantity = 0`
- `estimated_reorder_cost` - Calculated using the reorder formula:
  - For every part where `quantity ≤ minimum_stock`:
    - `suggested_order_quantity = max(minimum_stock * 2 - quantity, minimum_stock)`
    - `estimated_reorder_cost += suggested_order_quantity * purchase_price`

## Health Check

```sh
curl http://127.0.0.1:8000/health
```

**Expected response:**
```json
{"status": "ok", "service": "galaxy-autoparts-api"}
```

## Example Requests

```sh
# List all categories
curl http://127.0.0.1:8000/api/categories

# List parts with search
curl "http://127.0.0.1:8000/api/parts?search=brake"

# List available parts only
curl "http://127.0.0.1:8000/api/parts?status=available"

# Get inventory summary
curl http://127.0.0.1:8000/api/inventory/summary
```
## Master-data write endpoints

Categories, suppliers and vehicles support create, partial update and delete:

| Method | Endpoint | Success |
|---|---|---:|
| POST | `/api/categories` | 201 |
| PATCH | `/api/categories/{category_id}` | 200 |
| DELETE | `/api/categories/{category_id}` | 204 |
| POST | `/api/suppliers` | 201 |
| PATCH | `/api/suppliers/{supplier_id}` | 200 |
| DELETE | `/api/suppliers/{supplier_id}` | 204 |
| POST | `/api/vehicles` | 201 |
| PATCH | `/api/vehicles/{vehicle_id}` | 200 |
| DELETE | `/api/vehicles/{vehicle_id}` | 204 |

Example category creation:

```bash
curl -X POST http://127.0.0.1:8000/api/categories \
  -H "Content-Type: application/json" \
  -d '{"name":"Brakes","description":"Brake parts"}'
```

Example supplier creation. GSTIN is optional; when provided it is trimmed, uppercased and must contain exactly 15 alphanumeric characters:

```bash
curl -X POST http://127.0.0.1:8000/api/suppliers \
  -H "Content-Type: application/json" \
  -d '{"name":"Example Supplier","gstin":"36ABCDE1234F1Z5"}'
```

Example vehicle creation. `vehicle_type` must be one of `bike`, `scooter`, `moped`, `three_wheeler` or `other`, and `year_from` must not be greater than `year_to`:

```bash
curl -X POST http://127.0.0.1:8000/api/vehicles \
  -H "Content-Type: application/json" \
  -d '{"make":"Honda","model":"Activa","vehicle_type":"scooter","fuel_type":"petrol","year_from":2018,"year_to":2024}'
```

PATCH requests update only supplied fields. Invalid input returns `422`, a missing record returns `404`, and duplicates or deleting a record still referenced by parts/compatibility returns `409`. Referenced records are not cascade-deleted.

## Parts write endpoints

Parts support create, partial update (including atomic vehicle compatibility replacement) and delete:

| Method | Endpoint | Success |
|---|---|---:|
| POST | `/api/parts` | 201 |
| PATCH | `/api/parts/{part_id}` | 200 |
| DELETE | `/api/parts/{part_id}` | 204 |

Example part creation (`part_name`, `part_number` and `category_id` are required; `unit` defaults to `piece`; `compatible_vehicle_ids` defaults to `[]` and duplicates are removed preserving order):

```bash
curl -X POST http://127.0.0.1:8000/api/parts \
  -H "Content-Type: application/json" \
  -d '{
    "part_name": "Front Brake Pad Set",
    "part_number": "HRO-SPL-BRK01",
    "brand": "Example Brand",
    "category_id": 1,
    "supplier_id": 1,
    "quantity": 10,
    "minimum_stock": 5,
    "unit": "set",
    "rack_location": "A-12",
    "purchase_price": "110.00",
    "selling_price": "180.00",
    "compatible_vehicle_ids": [1, 2]
  }'
```

Example partial update (omitted fields stay unchanged; providing `compatible_vehicle_ids` replaces the full compatibility set atomically; explicit `null` for `compatible_vehicle_ids` returns `422`):

```bash
curl -X PATCH http://127.0.0.1:8000/api/parts/1 \
  -H "Content-Type: application/json" \
  -d '{
    "part_name": "Front Brake Pad Set Updated",
    "quantity": 8,
    "purchase_price": "115.50",
    "compatible_vehicle_ids": [1]
  }'
```

Error handling:
- `422`: blank/whitespace-only required text, invalid `unit` (must be `piece`, `pair`, `set`, `kit`, `bottle`, `pack`, or `roll`), negative quantity/minimum_stock/prices, explicit `null` for non-nullable fields or `compatible_vehicle_ids`, or non-existent referenced `category_id`, `supplier_id` or `compatible_vehicle_ids`.
- `404`: missing part on `PATCH` or `DELETE`.
- `409`: duplicate `part_number` (case-insensitive, trimmed), or deleting a part still referenced by `stock_movements` (stock history is never cascade-deleted).

Deleting an unreferenced part removes its `part_compatibility` rows and the part atomically. Initial `quantity` may be set on create, without creating a stock movement record.

## Stock movements and adjustments

Adjust a part's stock balance atomically (with row-level locking via `SELECT ... FOR UPDATE`) and inspect its paginated movement history:

| Method | Endpoint | Success |
|---|---|---:|
| POST | `/api/parts/{part_id}/stock-movements` | 201 |
| GET | `/api/parts/{part_id}/stock-movements` | 200 |

Allowed `movement_type` values and sign rules:
- `stock_in`: `quantity_change` must be **positive** (`> 0`)
- `return`: `quantity_change` must be **positive** (`> 0`)
- `sale`: `quantity_change` must be **negative** (`< 0`)
- `damage`: `quantity_change` must be **negative** (`< 0`)
- `adjustment`: `quantity_change` may be positive or negative, but **never `0`**

Example stock increase:

```bash
curl -X POST http://127.0.0.1:8000/api/parts/1/stock-movements \
  -H "Content-Type: application/json" \
  -d '{
    "quantity_change": 5,
    "movement_type": "stock_in",
    "reason": "Supplier delivery",
    "note": "Invoice #1042"
  }'
```

Example stock decrease:

```bash
curl -X POST http://127.0.0.1:8000/api/parts/1/stock-movements \
  -H "Content-Type: application/json" \
  -d '{
    "quantity_change": -12,
    "movement_type": "sale",
    "reason": "Counter sale"
  }'
```

Example paginated history (newest first, deterministic order `created_at DESC, id DESC`; `limit` 1–200 default 100, `offset >= 0` default 0):

```bash
curl "http://127.0.0.1:8000/api/parts/1/stock-movements?limit=10&offset=0"
```

Error handling:
- `422`: `quantity_change = 0`, invalid `movement_type`, sign-rule mismatch (e.g., negative `stock_in` or positive `sale`), or invalid `limit`/`offset`.
- `404`: missing part on `POST` or `GET`.
- `409`: insufficient stock (removal would make quantity negative); no movement is created and quantity remains unchanged.

Note: `reason` and `note` are optional in the API request (trimmed; blank becomes `null`). Because `stock_movements.reason` is `NOT NULL` and non-blank in PostgreSQL, when `reason` is omitted or blank it is stored as a default label derived from `movement_type` (e.g. `Stock in`).

## Catalog Seed Audit and Import

The canonical sample catalog lives at `backend/data/catalog_seed.csv` (111 records: **45** original parts from `src/data.js` + **66** expanded parts from `src/expanded-catalog.csv`). It is generated reproducibly from the frontend catalog logic with:

```sh
node scripts/export-catalog-seed.mjs
```

Audit `backend/data/catalog_seed.csv` against schema validation rules and current PostgreSQL rows without modifying the database:

```sh
cd backend
.venv/bin/python scripts/seed_catalog.py
```

You can also pass a different CSV path with `--csv PATH`.

Safety rules:
- Default mode is **dry-run only** — no rows are inserted, updated, or deleted.
- Rows containing `TEST` in `part_number` or `part_name` are excluded.
- No fake supplier records (`Sample supplier`) are created; `supplier_id` remains `NULL`.
- Free-text `type` and `compatible_vehicle` values are preserved and reported for manual mapping; no vehicle records or compatibility links are invented automatically.
- Existing parts matched by case-insensitive trimmed `part_number` are never overwritten (preserving live quantities and prices).
- To import missing categories/parts after reviewing the dry-run, run `.venv/bin/python scripts/seed_catalog.py --apply` from `backend/`.
- Apply is idempotent and single-transaction: existing parts are skipped untouched, no rows are deleted, and errors roll back.
- On apply, free-text vehicle type/compatibility is preserved in `parts.notes` as unverified manual-mapping information.


## Authentication & Role Permissions (Task G1)

All `/api/*` inventory endpoints require authentication via a signed JWT stored in an `HttpOnly`, `SameSite=Lax` cookie (`gap_session`). `GET /health` remains public. There is no public signup.

### Environment variables
Documented with placeholders in `backend/.env.example`:
- `AUTH_SECRET_KEY`: required random string (at least 32 characters). Startup/auth fails clearly if missing or too short.
- `APP_ENV`: `development` (default) or `production`.
- `AUTH_COOKIE_SECURE`: optional override (`true`/`false`). Defaults to `true` when `APP_ENV=production` (HTTPS).
- `AUTH_TOKEN_EXPIRE_MINUTES`: session expiry in minutes (default `480`).

### Auth endpoints
| Method | Endpoint | Access | Notes |
|---|---|---|---|
| POST | `/api/auth/login` | Public | Verifies Argon2id password hash, sets `HttpOnly`, `SameSite=Lax` cookie. Generic `401` on invalid/inactive user. |
| POST | `/api/auth/logout` | Public | Clears the session cookie. |
| GET | `/api/auth/me` | Authenticated | Returns `{ "username", "role" }` only. |

### Roles
- **`owner`**: full access — sees `purchase_price` and `estimated_reorder_cost`, can create/update/delete master data and parts, and can adjust stock.
- **`staff`**: can read inventory and master data, add/edit parts, and adjust stock (`+/-`). Cannot delete parts or write master data (`403`). Cannot see `purchase_price` or `estimated_reorder_cost` (returned as `null`). Explicitly sending `purchase_price` on part create/update returns `403`.

### Create or manage users (local CLI)
```sh
# Create a new user
cd backend
.venv/bin/python scripts/create_user.py

# List users (never prints passwords or hashes)
backend/.venv/bin/python backend/scripts/manage_user.py list

# Reset a user's password (leaves active status unchanged; optional --visible)
backend/.venv/bin/python backend/scripts/manage_user.py reset-password <username>

# Deactivate / activate a user (refuses to deactivate the last active owner)
backend/.venv/bin/python backend/scripts/manage_user.py deactivate <username>
backend/.venv/bin/python backend/scripts/manage_user.py activate <username>
```
Reads passwords interactively (never pass passwords in CLI arguments or commit them). With `--visible`, do not screenshot or share the terminal.

### CORS & frontend note
CORS allows credentials (`allow_credentials=True`) for Vite origins (`http://localhost:5173`, `http://127.0.0.1:5173`) without wildcards. Until Task G2 wires the frontend login UI and `credentials: 'include'`, the frontend will fall back to offline/local mode because unauthenticated API requests now return `401`.

## Backup, Verify & Restore (Task J1)

> **Security & privacy warning:** PostgreSQL backups contain business data and **user password hashes**. Store backup files privately, never commit them to Git (`backups/`, `*.dump`, and `*.dump.part` are ignored), and never share them publicly.

Both scripts resolve paths relative to the project root, so they can be run from either the project root or `backend/`. They read `DATABASE_URL` from the environment or `backend/.env` and pass credentials to PostgreSQL client tools via environment variables only—never printing URLs or passwords.

### 1. Create a backup
```sh
backend/.venv/bin/python backend/scripts/backup_db.py --verify
```
Creates a timestamped custom-format archive at `backups/galaxy-autoparts-YYYYMMDD-HHMMSS.dump` (using `--no-owner --no-privileges`), writes safely via a temporary `.part` file, and prints only safe facts (path, database name, size, and archive entry count with `--verify`).

### 2. Verify a backup without modifying any database
```sh
backend/.venv/bin/python backend/scripts/restore_db.py --verify backups/galaxy-autoparts-YYYYMMDD-HHMMSS.dump
```
Runs `pg_restore --list` to confirm the archive is readable and prints the entry count.

### 3. Restore into a separate test database first (recommended)
Stop the API server or avoid concurrent writes before restoring. The script never drops or creates databases automatically:

```sh
createdb -h /tmp galaxy_autoparts_restore_test
backend/.venv/bin/python backend/scripts/restore_db.py \
  --backup backups/galaxy-autoparts-YYYYMMDD-HHMMSS.dump \
  --target-db galaxy_autoparts_restore_test \
  --confirm-restore
```

Guard rules:
- Refuses to run without both `--backup PATH` and `--target-db NAME`.
- Refuses to run without `--confirm-restore`.
- Refuses to restore into `galaxy_autoparts_dev` unless `--allow-dev-overwrite` is also passed.
- Runs pre-restore archive verification, then restores with `--exit-on-error --single-transaction --no-owner --no-privileges`.
- `--clean` (optional): adds `--clean --if-exists` to drop existing tables/objects inside the target database before recreating them. **This is destructive to existing contents in the target database.**

### 4. Post-restore checks
After restoring, verify both Alembic revision and inventory summary against the expected state before pointing the app at the restored database:
```sh
cd backend
.venv/bin/alembic current
```
Then confirm total parts, available / low-stock / out-of-stock counts, and estimated reorder cost in the app or via `GET /api/inventory/summary`.

## Automated Backend Tests (Task K1)

> **Warning:** Tests must **never** run against `galaxy_autoparts_dev`. `backend/tests/conftest.py` fails loudly if the resolved database name is `galaxy_autoparts_dev` or does not contain `test`.

### Install dev test dependencies
```sh
backend/.venv/bin/pip install -r backend/requirements-dev.txt
```

### Ensure the disposable test database exists
```sh
createdb -h /tmp galaxy_autoparts_test
```

### Run tests from the project root
```sh
backend/.venv/bin/pytest backend/tests -v
```
To use a different disposable PostgreSQL database, set `TEST_DATABASE_URL` (its name must contain `test`).

### Covered areas
- Public `GET /health` and `401` protection on unauthenticated `/api/*` routes.
- Owner/staff login, `/api/auth/me`, and generic `401` error on wrong password or unknown user.
- Staff masking of `purchase_price` (list/detail) and `estimated_reorder_cost` (summary).
- Staff `403` enforcement on master-data writes, part deletion, and submitting `purchase_price`.
- Stock movement sign rules (`stock_in`/`return` positive, `sale`/`damage` negative, `adjustment` nonzero) and oversell `409` rollback protection.
- Inventory summary status counts (including quantity `0`) and reorder cost formula.
- Conflict (`409`) protection for deleting referenced categories/suppliers/vehicles/parts and duplicate part numbers, category names, and supplier GSTINs.

## Production Deployment Checklist (Task L2)

### Required environment variables
**Backend:**
- `DATABASE_URL` — PostgreSQL connection string (use TLS/SSL on managed hosts).
- `AUTH_SECRET_KEY` — random secret, **at least 32 characters** (placeholders rejected at startup).
- `APP_ENV=production` — enables fail-fast production checks and defaults session cookies to `Secure`.
- `CORS_ALLOWED_ORIGINS` — comma-separated explicit HTTPS frontend origins (no `*` wildcards allowed with credentials).
- `AUTH_COOKIE_SECURE` — leave unset in production (or set `true`). Setting `false` when `APP_ENV=production` fails startup.
- `LOGIN_MAX_FAILED_ATTEMPTS` — positive integer (default `5` failed attempts per username+IP).
- `LOGIN_WINDOW_MINUTES` — positive integer sliding window in minutes (default `15`).
- `TRUST_PROXY_HEADERS` — default `false`; set `true` only behind a trusted reverse proxy that overwrites `X-Forwarded-For`.

**Frontend:**
- `VITE_API_BASE_URL` — production API base URL (HTTPS, no trailing slash).
- `VITE_ALLOW_OFFLINE_DEMO` — leave unset or `false` in production so an unreachable backend shows **Server unavailable** instead of exposing local/sample buy prices.

### Production commands
```sh
# Backend
cd backend
pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}

# Frontend (from project root)
npm ci
npm run build
```

### Important safety notes
- **Never run `seed_catalog.py --apply` on production** — it contains 111 sample parts and prices.
- **Same-site deployment:** session cookies use `HttpOnly` + `SameSite=Lax`. Host the frontend and API on the same registrable domain (or proxy `/api` under the frontend origin) so browsers reliably send the session cookie.
- **Login rate limiting & security headers (Task L6a):** `POST /api/auth/login` uses a thread-safe **in-process** sliding-window limiter (default: 5 failures / 15 min per normalized username + IP, returning `429` with `Retry-After`). Because state is in-process, multi-worker/multi-instance deployments should also enforce rate limiting at the reverse proxy or shared store. API responses include `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy`, and `Strict-Transport-Security` when `APP_ENV=production`. CSP is intentionally deferred so FastAPI `/docs` continues working in development. Auth events are logged via Python `logging` with username/IP/status only (never passwords, cookies, hashes, or secrets).

## Render Single-Origin Deployment (Task L6b)

One Docker web service serves both the built frontend (`dist/`) and the FastAPI API from the same HTTPS origin, backed by managed PostgreSQL. Run **1 instance and 1 Uvicorn worker** while login rate limiting is in-process.

### Packaging files
- `Dockerfile` — multi-stage build (`node:24-slim` runs `npm ci && npm run build`; `python:3.14-slim` installs `backend/requirements.txt`, copies `backend/` and `dist/`).
- `.dockerignore` — excludes `.git`, `node_modules`, `dist`, `.venv`, tests, backups, and `.env*` files.
- `backend/scripts/start_prod.sh` — runs `alembic upgrade head`, then `python scripts/bootstrap.py` (no-op unless bootstrap env vars are set), then `exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --workers 1`.
- `render.yaml` — Blueprint for `galaxy-autoparts-web` + `galaxy-autoparts-db` on `plan: free` in `region: singapore` (no secrets or plan prices hardcoded).

### Render Free limitations (test/demo only)
- Free web services **sleep after inactivity** (cold start on next request) and have **no Shell/SSH or one-off jobs**.
- Free PostgreSQL databases **expire after 30 days** (plus Render's grace period). **Upgrade to paid plans with automated backups before storing real shop data.**

### Required Render environment variables
- `APP_ENV=production`
- `DATABASE_URL` — auto-wired from `galaxy-autoparts-db`
- `AUTH_SECRET_KEY` — auto-generated strong random secret (>= 32 chars)
- `AUTH_COOKIE_SECURE=true`
- `CORS_ALLOWED_ORIGINS` — exact HTTPS Render origin (e.g. `https://<service>.onrender.com`, no wildcard)
- `LOGIN_MAX_FAILED_ATTEMPTS=5`
- `LOGIN_WINDOW_MINUTES=15`
- `TRUST_PROXY_HEADERS` — default `false`. Enable (`true`) only after confirming Render's edge proxy overwrites `X-Forwarded-For` cleanly so attackers cannot spoof IPs.
- `BOOTSTRAP_OWNER_USERNAME` — initial owner username (used only when `users` table is empty).
- `BOOTSTRAP_OWNER_PASSWORD` — initial owner password (min 8 chars; never logged).
- `BOOTSTRAP_CATALOG_ONLY` — set `true` once for initial catalog-only seed (zero stock/prices, blank supplier/rack), then set back to `false`.
- `BOOTSTRAP_LARGE_CATALOG` — set exact `true` (case-insensitive) **once** to run the idempotent large Indian bike-parts catalog import on startup; default/absent/`false` skips it.
- `VITE_ALLOW_OFFLINE_DEMO` — leave **unset / false** at build time so unreachable API shows **Server unavailable** instead of sample buy prices.

### Remaining manual Render steps
1. Sign in to Render and connect this GitHub repo; create services from `render.yaml` (free tier in Singapore for initial test/demo).
2. Set `CORS_ALLOWED_ORIGINS` to the exact `https://<service>.onrender.com` URL, plus `BOOTSTRAP_OWNER_USERNAME`, `BOOTSTRAP_OWNER_PASSWORD`, and `BOOTSTRAP_CATALOG_ONLY=true` if you want the zeroed catalog seeded on first boot.
3. Confirm deploy passes `/health`, log in as owner, and verify the catalog summary (`0` available / `0` low / all out of stock / `₹0` reorder cost when catalog-only bootstrap was enabled).
4. **Immediately after first successful login/verify:** remove `BOOTSTRAP_OWNER_PASSWORD` from Render env vars and set `BOOTSTRAP_CATALOG_ONLY=false` (or remove it), then redeploy/restart.
5. Smoke-test staff price masking, editing/stocking a part, and mobile layout on a phone.

### One-time production rollout for large catalog (no Shell required)
1. Push the code (even while `BOOTSTRAP_LARGE_CATALOG=true` is already set). Uvicorn binds the port and passes `/health` **immediately**; the large catalog import runs in a single **background daemon thread** protected by a PostgreSQL advisory lock so duplicate starts cannot run concurrently.
2. Monitor Render logs until you see `bootstrap_large_catalog complete: rows=... added=... matched_replaced=... final_total=... elapsed=...s` (progress logs print every 10,000 rows; batches commit incrementally so the app stays usable and partial runs resume cleanly via `source_key`).
3. Verify in the app:
   - Total Parts expected: **107,980** (`107,869` catalog rows + `111` old unmatched parts; note any difference if extra parts were manually added).
   - Existing stocked/available parts are preserved (e.g. production's `2` available parts remain intact).
   - Search `Bajaj`, compatibility `Platina`, and `break` — confirm results, dropdowns, and cleaned names/numbers work.
   - Open **Reorder list** as owner — confirm zero-minimum catalog rows are excluded.
4. **Immediately after verifying:** set `BOOTSTRAP_LARGE_CATALOG=false` (or delete the env var) and redeploy so normal startups stay idle.
5. **Warning:** Render Free web services sleep after inactivity and Free PostgreSQL expires after 30 days. Upgrade to paid plans with automated backups before relying on real shop stock.

## Large Indian Bike-Parts Catalog Backend (Task V1)

Prepares PostgreSQL and FastAPI for the 107,869-row Indian bike-parts catalog (`backend/data/indian_bike_parts_catalog.csv.gz`). Imported catalog rows are real `parts` rows included in Total Parts.

### Schema & uniqueness design
Migration `c7a1f4e82b10` adds:
- `part_type` (nullable text)
- `compatibility_text` (nullable text)
- `source` (text, default `manual`)
- `source_key` (nullable text, unique when present)
- `part_number` is now nullable for catalog rows with blank part numbers; manual parts still require a non-blank unique part number via partial unique index `idx_parts_manual_part_number_lower` (`WHERE source = 'manual' AND part_number IS NOT NULL`).
- Additional B-tree indexes on `lower(brand)`, `lower(part_type)`, `lower(btrim(part_number))`, and `source` (no superuser `pg_trgm` extension required).

### Importer usage
```sh
backend/.venv/bin/python backend/scripts/import_catalog.py           # dry-run (default)
backend/.venv/bin/python backend/scripts/import_catalog.py --apply   # batched write
```
Expected headers: `Part Name, Part Number, Brand, Part Type, Category, Compatibility`.
- Category paths with `>` are trimmed, junk placeholders (`-`, `N/A`, `none`, etc.) removed, and rejoined with ` > ` (empty falls back to `Uncategorized`).
- Merge order: exact `source_key` → normalized non-blank `part_number` + matching brand or name (single match only) → strong combo `(part_name, brand, compatibility_text)` (single match only). Ambiguous matches are never guessed.
- Matched updates replace catalog fields only and strictly preserve shop/inventory fields (`quantity`, `minimum_stock`, `purchase_price`, `selling_price`, `rack_location`, `supplier_id`, `supplier_part_number`, stock movements, `is_active`).

### API additions
- `GET /api/parts` now supports `brand`, `part_type`, `compatibility`, `source`, and `search` across part number, name, brand, part type, category, and compatibility text.
- `GET /api/catalog/brands` — distinct non-blank brands with counts, sorted.
- `GET /api/catalog/compatibilities?q=&limit=` — distinct matching compatibility values with counts (default limit 25, max 100).
- `GET /api/catalog/part-names?q=&limit=` — distinct matching part-name suggestions with counts (default limit 25, max 100).
- `GET /api/inventory/summary` counts all active parts (including catalog rows) in `total_parts`/`out_of_stock`, while `estimated_reorder_cost` excludes parts with `minimum_stock = 0`.
