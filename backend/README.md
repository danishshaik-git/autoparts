# Galaxy AutoParts API

This is the frontend-independent FastAPI foundation. It currently provides a health check and CORS access for the local Vite development server; it does not connect to a database or expose inventory endpoints.

## Set up on macOS

From the project root, create a virtual environment:

```sh
cd backend
python3 -m venv .venv
```

Activate it in macOS Terminal:

```sh
source .venv/bin/activate
```

Install the backend packages:

```sh
python -m pip install -r requirements.txt
```

## Run the API

With the virtual environment active and the terminal in `backend/`:

```sh
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

The API is available at `http://127.0.0.1:8000`.

## Test it

In another terminal, request the health endpoint:

```sh
curl http://127.0.0.1:8000/health
```

Expected response:

```json
{"status":"ok","service":"galaxy-autoparts-api"}
```

Open the interactive API documentation at <http://127.0.0.1:8000/docs>.

Stop the server with `Ctrl+C`. To leave the virtual environment, run `deactivate`.