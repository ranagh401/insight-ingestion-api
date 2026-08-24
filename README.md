# Insight Ingestion API

FastAPI service that accepts CSV / Excel uploads of business insights, transforms each row into structured JSON, and inserts them into SQL Server (`dbo.insights` and `dbo.plans`).

## Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/` | Health / welcome |
| `POST` | `/api/upload-insights` | Upload a CSV or Excel file; each row is transformed and inserted |
| `DELETE` | `/api/delete-latest-insights` | Delete the latest N insights (and their plans) |

Interactive docs at `/docs` once running.

## Project layout

| File | Purpose |
| --- | --- |
| `main.py` | FastAPI app and endpoints |
| `transformer.py` | Pure logic converting flat CSV rows into the structured JSON formats |
| `db.py` | pyodbc connection + inserts into `dbo.insights` / `dbo.plans` |

## Setup

1. Install dependencies:

```bash
pip install -r requirements.txt
```

2. Set the connection string (ODBC Driver 18 for SQL Server):

```bash
DB_CONNECTION_STRING="Driver={ODBC Driver 18 for SQL Server};Server=tcp:<server>,1433;Database=<db>;Uid=<user>;Pwd=<password>;Encrypt=yes;TrustServerCertificate=no;Connection Timeout=30;"
```

3. Run:

```bash
uvicorn main:app --reload
```

## Deploy

- `Dockerfile` included (installs the Microsoft ODBC driver).
- `render.yaml` deploys as a Docker web service on Render — set `DB_CONNECTION_STRING` as a secret in the dashboard, never in code.
