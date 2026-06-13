# Migration Script to Secure Existing Production Passwords via Hashing
import sqlite3
import os
import database as db

def migrate():
    print("Starting database migration...")
    
    # 1. Initialize DB to ensure new admins table exists
    db.init_db()
    
    # 2. Open sqlite connection
    conn = db.get_connection()
    cursor = conn.cursor()
    
    # Fetch all companies
    cursor.execute("SELECT id, email, password FROM companies")
    companies = cursor.fetchall()
    
    migrated_count = 0
    for co in companies:
        co_id = co["id"]
        email = co["email"]
        raw_pwd = co["password"]
        
        # Check if already hashed (contains '$' split character)
        if "$" not in raw_pwd:
            hashed_pwd = db.hash_password(raw_pwd)
            cursor.execute("UPDATE companies SET password = ? WHERE id = ?", (hashed_pwd, co_id))
            print(f"-> Migrated company '{email}' to hashed password format.")
            migrated_count += 1
        else:
            print(f"-> Company '{email}' already has a hashed password.")
            
    conn.commit()
    conn.close()
    
    print(f"Migration completed successfully! Hashed {migrated_count} plain-text company records.")

if __name__ == "__main__":
    migrate()
