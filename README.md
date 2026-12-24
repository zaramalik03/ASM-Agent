<!-- Document setup, startup, verification, and the synthetic-demo limitations. -->

# ASM-HF Pre-Visit Review Prototype

A synthetic-data heart-failure care-gap prototype with a React pre-visit review frontend connected to a FastAPI backend.

> **Prototype notice:** This project is not clinical or financial advice and does not calculate official CMS performance. Verify current measure specifications and value sets before relying on any result. Use synthetic data only; the backend may return generated patient names for this synthetic demo.

## Requirements

- macOS or Linux terminal (commands below use `source` and `cp`)
- Python 3.9 or newer
- Node.js 20.19 or newer, or 22.12 or newer (required by the current Vite version)
- npm
- Git, if cloning the repository

## First-time setup

### 1. Get the project

If you have not cloned the repository yet:

```bash
cd ~/Documents
git clone https://github.com/zaramalik03/ASM-Agent.git
cd ASM-Agent
```

If you already have the project, open its root folder (`ASM-Agent`) in VS Code and open a terminal there. The repository should be in a path without a colon so Vite can serve files correctly.

### 2. Set up the backend

Run these commands from the repository root:

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install fastapi httpx uvicorn pytest
```

Install its runtime and test packages with the command above. Activate `.venv` again in any new backend terminal before running the API or tests.

### 3. Set up the frontend

From the repository root, install the exact versions recorded in the lockfile:

```bash
cd frontend
npm ci
```

The frontend defaults to the local backend URL `http://127.0.0.1:8000`. To override it, copy the example environment file if you do not already have a `frontend/.env`:

```bash
cp -n .env.example .env
```

Edit `VITE_API_BASE_URL` in `frontend/.env` if the backend uses another URL. Restart Vite after changing it. The `.env` file is local and should not be committed.

## Run the application

Run the backend and frontend in **two separate terminals**. In each terminal, start from the repository root.

### Terminal 1: backend

```bash
cd backend
source .venv/bin/activate
uvicorn app.main:app --reload
```

The API is available at <http://127.0.0.1:8000>. Useful endpoints:

- Health check: <http://127.0.0.1:8000/health>
- Interactive API docs: <http://127.0.0.1:8000/docs>
- Population report: <http://127.0.0.1:8000/reports/care-gaps>
- Patient list: <http://127.0.0.1:8000/patients>

### Terminal 2: frontend

```bash
cd frontend
npm run build
npm run dev -- --host 127.0.0.1
```

Open the URL Vite prints, normally <http://127.0.0.1:5173/>. Choose a synthetic patient to load the backend-generated review and care-gap report. Both servers stop with **Ctrl+C**.

## Verify the setup

With the backend virtual environment activated:

```bash
cd backend
python -m pytest -q
```

In another terminal:

```bash
cd frontend
node --test src/previsitReview.test.js
npm run build
```

## Data and measure configuration

FHIR JSON Bundles are read from `backend/data/raw/fhir/`. They are synthetic fixtures; do not replace them with identifiable patient data.

Clinical measure code lists are intentionally not guessed or bundled. Where a required, licensed value set is not configured, the related measure remains `not_calculable`. Q492 and episode-based cost are claims-based CMS measures; this prototype reports drivers and does not calculate their scores or costs.
