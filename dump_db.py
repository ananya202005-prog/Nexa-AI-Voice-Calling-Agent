# Helper Script to Inspect the Production SQLite Database Contents
import sqlite3
import json
import os

DB_PATH = os.path.join("data", "nexa.db")

def format_row(row, keys):
    return {k: row[i] for i, k in enumerate(keys)}

def inspect_db():
    if not os.path.exists(DB_PATH):
        print(f"Database file not found at {DB_PATH}")
        return

    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    print("======================================================================")
    print(" NEXA AI SQLITE PRODUCTION DATABASE DUMP")
    print("======================================================================\n")

    # 1. Inspect Companies
    try:
        cursor.execute("SELECT * FROM companies")
        rows = cursor.fetchall()
        columns = [description[0] for description in cursor.description]
        print(f"--- COMPANIES TABLE ({len(rows)} records) ---")
        for r in rows:
            data = format_row(r, columns)
            # Hide password in output for security
            if "password" in data:
                data["password"] = "[ENCRYPTED/HIDDEN]"
            print(json.dumps(data, indent=2))
        print()
    except Exception as e:
        print("Error reading companies table:", e)

    # 2. Inspect Calls
    try:
        cursor.execute("SELECT * FROM calls")
        rows = cursor.fetchall()
        columns = [description[0] for description in cursor.description]
        print(f"--- CALLS TABLE ({len(rows)} records) ---")
        for r in rows:
            data = format_row(r, columns)
            print(json.dumps(data, indent=2))
        print()
    except Exception as e:
        print("Error reading calls table:", e)

    # 3. Inspect Conversations
    try:
        cursor.execute("SELECT * FROM conversations")
        rows = cursor.fetchall()
        columns = [description[0] for description in cursor.description]
        print(f"--- CONVERSATIONS TABLE ({len(rows)} records) ---")
        for r in rows:
            data = format_row(r, columns)
            # Parse inner JSON strings for pretty display
            try:
                data["messages"] = json.loads(data["messages"])
            except:
                pass
            try:
                data["ragSources"] = json.loads(data["ragSources"])
            except:
                pass
            print(json.dumps(data, indent=2))
        print()
    except Exception as e:
        print("Error reading conversations table:", e)

    conn.close()

if __name__ == "__main__":
    inspect_db()
