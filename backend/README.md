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
