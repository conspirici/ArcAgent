"""
Migration: add Module 3 completion columns
Adds new columns to `leads` and `clients` tables.
Safe to re-run — uses IF NOT EXISTS pattern via ALTER TABLE ... ADD COLUMN IF NOT EXISTS.
"""
import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))

from sqlalchemy import create_engine, text

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://arcagent:arcpassword@localhost:5432/arcagent"
)

engine = create_engine(DATABASE_URL)

MIGRATIONS = [
    # FR-3.3: activity tracking on leads
    "ALTER TABLE leads ADD COLUMN IF NOT EXISTS last_activity_at TIMESTAMPTZ;",
    # FR-3.8: Closed-Lost loss reason + 90-day reactivation
    "ALTER TABLE leads ADD COLUMN IF NOT EXISTS loss_reason TEXT;",
    "ALTER TABLE leads ADD COLUMN IF NOT EXISTS reactivation_due TIMESTAMPTZ;",
    # FR-3.12: step completion tracking
    "ALTER TABLE clients ADD COLUMN IF NOT EXISTS completed_steps JSONB DEFAULT '[]'::jsonb;",
    # FR-3.14: paused reason + 60-day check-in
    "ALTER TABLE clients ADD COLUMN IF NOT EXISTS pause_reason TEXT;",
    "ALTER TABLE clients ADD COLUMN IF NOT EXISTS checkin_due TIMESTAMPTZ;",
]

def run():
    with engine.begin() as conn:
        for stmt in MIGRATIONS:
            print(f"Running: {stmt}")
            conn.execute(text(stmt))
            print("  OK")
    print("\nMigration complete.")

if __name__ == "__main__":
    run()
