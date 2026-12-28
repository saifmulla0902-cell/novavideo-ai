# NovaVideo AI — Backend

Standalone FastAPI + Pydantic + SQLAlchemy + Alembic API and background worker (deployed independently on Render Free).

## Prerequisites

- Python `>=3.10` (3.11 or 3.12 recommended)

## Local Setup

```powershell
Copy-Item .env.example .env
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

API base URL: `http://127.0.0.1:8000/api/v1`

## Run Tests

```powershell
pytest
```
