# ASM-HF Pre-Visit Review Prototype

A synthetic-data heart-failure care-gap prototype with a browser-only pre-visit review frontend and a FastAPI backend.

> **Prototype notice:** This project is not clinical or financial advice and does not calculate official CMS performance. Verify current measure specifications and value sets before relying on any result. Use synthetic data or de-identified internal IDs only.

## Requirements

- Python 3.9 or newer
- Node.js 20.19 or newer, or 22.12 or newer (required by the current Vite version)
- npm

## Start the backend

The backend reads local FHIR JSON Bundles from `backend/data/raw/fhir/`. Run it from the `backend` directory so Python can import the `app` package.

### First-time setup

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install fastapi uvicorn
```

There is currently no backend `requirements.txt`; the commands above install the runtime dependencies used to serve the API.

### Start the API

In a terminal, from the `backend` directory:

```bash
source .venv/bin/activate
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Stop the server with **Ctrl+C**.

Useful URLs:

- Health check: <http://127.0.0.1:8000/health>
- Interactive API docs: <http://127.0.0.1:8000/docs>
- Care-gap report: <http://127.0.0.1:8000/reports/care-gaps>

## Start the frontend

The frontend is currently a standalone prototype and is **not connected to the backend**. Its patient panel is held in React memory for the current page session; refreshing clears it.

### Install frontend dependencies

```bash
cd frontend
npm ci
```

### Run the frontend from this workspace location

The repository path contains a colon (`work:internship prep`). Vite's development server rejects that path with a 403, so use its production preview:

```bash
./node_modules/.bin/vite build
./node_modules/.bin/vite preview --host 127.0.0.1 --port 4173
```

Open <http://127.0.0.1:4173/>. Stop the preview server with **Ctrl+C**. Rebuild after frontend code changes before refreshing the page.

For Vite hot reload, move or clone the repository to a path without a colon, then run this from `frontend/`:

```bash
npm run dev -- --host 127.0.0.1
```

The development server will print its URL, normally <http://127.0.0.1:5173/>.

## Run frontend and backend together

Open two terminals:

1. Start the backend from `backend/` using the API command above.
2. Start the frontend from `frontend/` using the production-preview commands above.

They run on separate ports. The frontend does not make API requests yet, so starting both does not connect them.

## Run backend tests

With the backend virtual environment activated:

```bash
cd backend
python -m pip install pytest
python -m pytest -q
```
