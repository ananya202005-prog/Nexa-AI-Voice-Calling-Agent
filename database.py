import sqlite3
import json
import os
from datetime import datetime
import hashlib
import secrets

DATA_DIR = os.path.join(os.path.dirname(os.path.realpath(__file__)), "data")
os.makedirs(DATA_DIR, exist_ok=True)
DB_PATH = os.path.join(DATA_DIR, "nexa.db")

def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    pwd_hash = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt.encode('utf-8'), 100000)
    return f"{salt}${pwd_hash.hex()}"

def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt, hex_hash = stored_hash.split("$")
        pwd_hash = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt.encode('utf-8'), 100000)
        return pwd_hash.hex() == hex_hash
    except:
        return False

def dict_factory(cursor, row):
    d = {}
    for idx, col in enumerate(cursor.description):
        d[col[0]] = row[idx]
    return d

def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = dict_factory
    return conn

def init_db():
    conn = get_connection()
    c = conn.cursor()
    # Admins
    c.execute('''
        CREATE TABLE IF NOT EXISTS admins (
            id TEXT PRIMARY KEY,
            email TEXT UNIQUE,
            password_hash TEXT
        )
    ''')
    # Seed default admin if table is empty
    c.execute("SELECT COUNT(*) FROM admins")
    if c.fetchone()['COUNT(*)'] == 0:
        admin_pwd_hash = hash_password("admin123")
        c.execute("INSERT INTO admins (id, email, password_hash) VALUES (?, ?, ?)", ("admin-1", "admin@nexa.ai", admin_pwd_hash))
    
    # Companies
    c.execute('''
        CREATE TABLE IF NOT EXISTS companies (
            id TEXT PRIMARY KEY,
            name TEXT,
            industry TEXT,
            website TEXT,
            phone TEXT,
            email TEXT UNIQUE,
            password TEXT,
            description TEXT,
            logo TEXT,
            status TEXT,
            registeredAt TEXT,
            social TEXT
        )
    ''')
    # Calls
    c.execute('''
        CREATE TABLE IF NOT EXISTS calls (
            id TEXT PRIMARY KEY,
            companyId TEXT,
            companyName TEXT,
            caller TEXT,
            startTime TEXT,
            duration INTEGER,
            status TEXT
        )
    ''')
    # Conversations
    c.execute('''
        CREATE TABLE IF NOT EXISTS conversations (
            id TEXT PRIMARY KEY,
            callId TEXT,
            companyId TEXT,
            companyName TEXT,
            caller TEXT,
            date TEXT,
            messages TEXT,
            ragSources TEXT
        )
    ''')
    conn.commit()
    conn.close()

init_db()

# --- Companies ---
def format_company(row):
    if not row: return None
    row['social'] = json.loads(row['social']) if row['social'] else {}
    return row

def get_companies():
    conn = get_connection()
    rows = conn.execute("SELECT * FROM companies").fetchall()
    conn.close()
    return [format_company(r) for r in rows]

def get_company_by_id(company_id):
    conn = get_connection()
    row = conn.execute("SELECT * FROM companies WHERE id=?", (company_id,)).fetchone()
    conn.close()
    return format_company(row)

def get_company_by_email(email):
    conn = get_connection()
    row = conn.execute("SELECT * FROM companies WHERE email=?", (email,)).fetchone()
    conn.close()
    return format_company(row)

def get_admin_by_email(email):
    conn = get_connection()
    row = conn.execute("SELECT * FROM admins WHERE email=?", (email,)).fetchone()
    conn.close()
    return row

def create_company(company_data):
    conn = get_connection()
    try:
        social_json = json.dumps(company_data.get('social', {}))
        pwd_hash = hash_password(company_data['password'])
        conn.execute('''
            INSERT INTO companies (id, name, industry, website, phone, email, password, description, logo, status, registeredAt, social)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            company_data['id'], company_data.get('name'), company_data.get('industry'), company_data.get('website'),
            company_data.get('phone'), company_data['email'], pwd_hash, company_data.get('description'),
            company_data.get('logo'), company_data.get('status', 'active'), company_data.get('registeredAt'), social_json
        ))
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False
    finally:
        conn.close()

def update_company(company_id, data):
    conn = get_connection()
    
    # Build update query dynamically based on provided fields
    fields = []
    values = []
    for key, val in data.items():
        if key == 'id': continue
        if key == 'social':
            val = json.dumps(val)
        fields.append(f"{key}=?")
        values.append(val)
    
    if not fields:
        conn.close()
        return False
        
    values.append(company_id)
    query = f"UPDATE companies SET {', '.join(fields)} WHERE id=?"
    
    conn.execute(query, values)
    conn.commit()
    conn.close()
    return True

def delete_company(company_id):
    conn = get_connection()
    conn.execute("DELETE FROM companies WHERE id=?", (company_id,))
    # Also clean up calls and conversations
    conn.execute("DELETE FROM calls WHERE companyId=?", (company_id,))
    conn.execute("DELETE FROM conversations WHERE companyId=?", (company_id,))
    conn.commit()
    conn.close()

# --- Calls ---
def get_calls():
    conn = get_connection()
    rows = conn.execute("SELECT * FROM calls ORDER BY startTime DESC").fetchall()
    conn.close()
    return rows

def get_call_by_id(call_id):
    conn = get_connection()
    row = conn.execute("SELECT * FROM calls WHERE id=?", (call_id,)).fetchone()
    conn.close()
    return row

def get_active_calls():
    conn = get_connection()
    rows = conn.execute("SELECT * FROM calls WHERE status='active'").fetchall()
    conn.close()
    return rows

def create_call(call_data):
    conn = get_connection()
    conn.execute('''
        INSERT INTO calls (id, companyId, companyName, caller, startTime, duration, status)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    ''', (
        call_data['id'], call_data.get('companyId'), call_data.get('companyName'), call_data.get('caller'),
        call_data.get('startTime'), call_data.get('duration', 0), call_data.get('status', 'active')
    ))
    conn.commit()
    conn.close()

def update_call(call_id, data):
    conn = get_connection()
    fields = []
    values = []
    for key, val in data.items():
        if key == 'id': continue
        fields.append(f"{key}=?")
        values.append(val)
    
    if not fields: return False
    values.append(call_id)
    
    conn.execute(f"UPDATE calls SET {', '.join(fields)} WHERE id=?", values)
    conn.commit()
    conn.close()
    return True

# --- Conversations ---
def format_conversation(row):
    if not row: return None
    row['messages'] = json.loads(row['messages']) if row['messages'] else []
    row['ragSources'] = json.loads(row['ragSources']) if row['ragSources'] else []
    return row

def get_conversations():
    conn = get_connection()
    rows = conn.execute("SELECT * FROM conversations ORDER BY date DESC").fetchall()
    conn.close()
    return [format_conversation(r) for r in rows]

def get_conversation_by_id(conv_id):
    conn = get_connection()
    row = conn.execute("SELECT * FROM conversations WHERE id=?", (conv_id,)).fetchone()
    conn.close()
    return format_conversation(row)

def save_conversation(conv_data):
    conn = get_connection()
    msgs_json = json.dumps(conv_data.get('messages', []))
    rag_json = json.dumps(conv_data.get('ragSources', []))
    
    # Insert or replace
    conn.execute('''
        INSERT OR REPLACE INTO conversations (id, callId, companyId, companyName, caller, date, messages, ragSources)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    ''', (
        conv_data['id'], conv_data.get('callId'), conv_data.get('companyId'), conv_data.get('companyName'),
        conv_data.get('caller'), conv_data.get('date'), msgs_json, rag_json
    ))
    conn.commit()
    conn.close()
