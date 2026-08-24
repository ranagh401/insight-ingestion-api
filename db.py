"""
db.py
-----
Database module for connecting to SQL Server and inserting records
into dbo.insights and dbo.plans.
"""

import os

import pyodbc

# SQL Server connection string — reads from environment variable for security.
# Set the DB_CONNECTION_STRING env var, e.g.:
#   Driver={ODBC Driver 18 for SQL Server};Server=tcp:<server>,1433;
#   Database=<db>;Uid=<user>;Pwd=<password>;Encrypt=yes;
#   TrustServerCertificate=no;Connection Timeout=30;
CONNECTION_STRING = os.getenv("DB_CONNECTION_STRING", "")


def get_connection() -> pyodbc.Connection:
    """Open and return a pyodbc connection to SQL Server."""
    return pyodbc.connect(CONNECTION_STRING)


def insert_insight(conn: pyodbc.Connection, record: dict) -> int:
    """
    Insert a row into dbo.insights and return the auto-generated id.

    Parameters
    ----------
    record : dict with keys matching dbo.insights columns
        (insight, metadata, category, priority, tags, bookmarks,
         potential_loss, category_name)
    """
    sql = """
        INSERT INTO dbo.insights
            (insight, metadata, category, priority, tags,
             bookmarks, created_date, potential_loss, category_name)
        OUTPUT INSERTED.id
        VALUES (?, ?, ?, ?, ?, ?, GETDATE(), ?, ?)
    """
    params = (
        record["insight"],
        record["metadata"],
        record["category"],
        record["priority"],
        record["tags"],
        record["bookmarks"],
        record["potential_loss"],
        record["category_name"],
    )
    cursor = conn.cursor()
    cursor.execute(sql, params)
    row = cursor.fetchone()
    inserted_id = row[0]
    return inserted_id


def insert_plan(conn: pyodbc.Connection, insight_id: int, record: dict) -> None:
    """
    Insert a row into dbo.plans.

    Parameters
    ----------
    insight_id : int — the id from dbo.insights (same row)
    record : dict with keys Insights, Plan1, Plan2
    """
    sql = """
        INSERT INTO dbo.plans (InsightsId, Insights, Plan1, Plan2)
        VALUES (?, ?, ?, ?)
    """
    params = (
        insight_id,
        record["Insights"],
        record["Plan1"],
        record["Plan2"],
    )
    cursor = conn.cursor()
    cursor.execute(sql, params)


def delete_latest_insights(conn: pyodbc.Connection, count: int) -> list[int]:
    """
    Delete the latest `count` insights from dbo.insights (by highest id)
    and their corresponding rows from dbo.plans.

    Returns the list of deleted insight IDs.
    """
    cursor = conn.cursor()

    # 1. Get the IDs of the latest N insights
    cursor.execute(
        "SELECT TOP (?) id FROM dbo.insights ORDER BY id DESC", (count,)
    )
    ids = [row[0] for row in cursor.fetchall()]

    if not ids:
        return []

    placeholders = ",".join("?" * len(ids))

    # 2. Delete from dbo.plans first (foreign key relationship)
    cursor.execute(
        f"DELETE FROM dbo.plans WHERE InsightsId IN ({placeholders})", ids
    )

    # 3. Delete from dbo.insights
    cursor.execute(
        f"DELETE FROM dbo.insights WHERE id IN ({placeholders})", ids
    )

    conn.commit()
    return ids
