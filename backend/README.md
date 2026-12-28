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

## Verification & Testing

- **Health Check**:
  ```sh
  curl http://127.0.0.1:8000/health
  ```
- **Database Connection Test**:
  ```python
  python -c "from app.database import engine; conn = engine.connect(); print('Connected successfully:', conn.closed == False); conn.close()"
  ```
