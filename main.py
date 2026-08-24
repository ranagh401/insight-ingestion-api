"""
main.py
-------
FastAPI application that accepts CSV / Excel file uploads,
transforms each row into the structured JSON formats, and
inserts them into dbo.insights and dbo.plans in SQL Server.

Run with:
    uvicorn main:app --reload
"""

import io
import json
import traceback

import pandas as pd
from fastapi import FastAPI, File, UploadFile, Query, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from transformer import transform_row
from db import get_connection, insert_insight, insert_plan, delete_latest_insights

app = FastAPI(
    title="Insight Ingestion API",
    description="Upload a CSV/Excel file of insights and automatically "
                "insert them into dbo.insights and dbo.plans.",
    version="1.0.0",
)

# Allow CORS for local development / frontend integration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Health check ──────────────────────────────────────────────────────────

@app.get("/")
def root():
    return {"status": "ok", "message": "Insight Ingestion API is running."}


# ── Upload endpoint ──────────────────────────────────────────────────────

@app.post("/api/upload-insights")
async def upload_insights(
    file: UploadFile = File(..., description="CSV or Excel file (.csv, .xlsx, .xls)"),
    category: int = Query(2, description="Category ID for dbo.insights"),
    category_name: str = Query("Operational Insights", description="Category name for dbo.insights"),
    dry_run: bool = Query(False, description="If true, return transformed JSON without inserting into DB"),
):
    """
    Upload a CSV or Excel file containing insights from the business
    gatherer. Each row is transformed and inserted into dbo.insights
    and dbo.plans.

    **Required CSV columns:**
    S.no, Severity, Insight, Key words, Operational Insights,
    Key Details, Impact Insight, Impact Insight: Key Details,
    Mitigation Scenario 1, Mitigation Scenario 2
    """
    # ── 1. Read the file into a DataFrame ────────────────────────────────
    filename = file.filename.lower() if file.filename else ""
    content = await file.read()

    try:
        if filename.endswith(".csv"):
            df = pd.read_csv(io.BytesIO(content))
        elif filename.endswith((".xlsx", ".xls")):
            df = pd.read_excel(io.BytesIO(content))
        else:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported file type: '{filename}'. Use .csv, .xlsx, or .xls",
            )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to read file: {e}")

    # Strip whitespace from column names and collapse double spaces
    df.columns = [c.strip() for c in df.columns]

    # ── Column name normalization ────────────────────────────────────────
    # Map CSV column names to the canonical names used by transformer.py.
    # Each canonical name has a list of known aliases (case-insensitive).
    CANONICAL_COLUMNS = {
        "Insight":                     ["Insight", "Insights"],
        "Severity":                    ["Severity", "Priority"],
        "Key words":                   ["Key words", "Key Words", "Keywords", "Key Word"],
        "Operational Insights":        ["Operational Insights", "Operational Insight"],
        "Key Details":                 ["Key Details", "Key Detail"],
        "Impact Insight":              ["Impact Insight", "Impact Insights"],
        "Impact Insight: Key Details": ["Impact Insight: Key Details",
                                        "Impact Insights: Key Details",
                                        "Impact Insight : Key Details",
                                        "Impact Insights : Key Details"],
        "Mitigation Scenario 1":       ["Mitigation Scenario 1", "Mitigation Scenario1"],
        "Mitigation Scenario 2":       ["Mitigation Scenario 2", "Mitigation Scenario2"],
    }

    def _normalize(s: str) -> str:
        """Lowercase, strip, collapse multiple spaces."""
        return " ".join(s.lower().split())

    rename_map = {}
    for canonical, aliases in CANONICAL_COLUMNS.items():
        alias_norms = [_normalize(a) for a in aliases]
        for col in df.columns:
            if _normalize(col) in alias_norms:
                if col != canonical:
                    rename_map[col] = canonical
                break

    df.rename(columns=rename_map, inplace=True)

    # ── 2. Transform each row ───────────────────────────────────────────
    results = []
    errors = []

    for idx, pandas_row in df.iterrows():
        row = pandas_row.to_dict()

        # Skip empty rows
        insight_text = str(row.get("Insight", "")).strip()
        if not insight_text or insight_text.lower() == "nan":
            continue

        try:
            transformed = transform_row(row, category=category, category_name=category_name)
            results.append({
                "row_index": int(idx),
                "sno": row.get("S.no", idx + 1),
                "insight_preview": insight_text[:100],
                "insight_record": transformed["insight_record"],
                "plan_record": transformed["plan_record"],
            })
        except Exception as e:
            errors.append({
                "row_index": int(idx),
                "error": str(e),
                "traceback": traceback.format_exc(),
            })

    # ── 3. Dry-run: return transformed data without DB insert ───────────
    if dry_run:
        return {
            "mode": "dry_run",
            "total_rows": len(results),
            "errors": errors,
            "transformed": results,
        }

    # ── 4. Insert into SQL Server ───────────────────────────────────────
    inserted = []
    try:
        conn = get_connection()
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Database connection failed: {e}",
        )

    try:
        for item in results:
            try:
                # Insert into dbo.insights → get auto-generated id
                insight_id = insert_insight(conn, item["insight_record"])

                # Insert into dbo.plans with the same id
                item["plan_record"]["InsightsId"] = insight_id
                insert_plan(conn, insight_id, item["plan_record"])

                conn.commit()

                inserted.append({
                    "sno": item["sno"],
                    "insight_id": insight_id,
                    "insight_preview": item["insight_preview"],
                    "status": "inserted",
                })
            except Exception as e:
                conn.rollback()
                errors.append({
                    "sno": item["sno"],
                    "error": str(e),
                    "traceback": traceback.format_exc(),
                })
    finally:
        conn.close()

    return {
        "mode": "insert",
        "total_inserted": len(inserted),
        "total_errors": len(errors),
        "inserted": inserted,
        "errors": errors,
    }


# ── Delete endpoint ─────────────────────────────────────────────────────

DELETE_PASSWORD = "ranaji"

@app.delete("/api/delete-latest-insights")
def delete_latest(
    count: int = Query(..., ge=1, le=100, description="Number of latest insights to delete"),
    password: str = Query(..., description="Password required to authorize deletion"),
):
    """
    Delete the latest N insights (by highest id) and their associated plans.
    Requires password for authorization.
    """
    if password != DELETE_PASSWORD:
        raise HTTPException(status_code=403, detail="Invalid password.")

    try:
        conn = get_connection()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database connection failed: {e}")

    try:
        deleted_ids = delete_latest_insights(conn, count)
        return {
            "status": "deleted",
            "count": len(deleted_ids),
            "deleted_ids": sorted(deleted_ids),
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Deletion failed: {e}")
    finally:
        conn.close()
