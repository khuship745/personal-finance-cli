#!/usr/bin/env python3
"""
Personal Finance Management CLI Application
Single-file app for registration/login, transactions, budgets, reports, backup/restore.
"""

import os
import sys
import sqlite3
import getpass
import hashlib
import binascii
import datetime
import csv
import shutil
from typing import Optional, Tuple

DB_FILENAME = os.environ.get("PFM_DB", "pfm.db")
PBKDF2_ROUNDS = 120_000
SALT_BYTES = 16

# -------------------------
# Database helpers
# -------------------------
def get_conn(path=DB_FILENAME):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn

def init_db(path=DB_FILENAME):
    first_time = not os.path.exists(path)
    conn = get_conn(path)
    c = conn.cursor()
    # Users
    c.execute("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY,
        username TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        salt TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """)
    # Transactions
    c.execute("""
    CREATE TABLE IF NOT EXISTS transactions (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL,
        amount REAL NOT NULL,
        type TEXT NOT NULL CHECK(type IN ('income','expense')),
        category TEXT NOT NULL,
        note TEXT,
        date TEXT NOT NULL,
        created_at TEXT NOT NULL,
        FOREIGN KEY(user_id) REFERENCES users(id)
    )
    """)
    # Budgets
    c.execute("""
    CREATE TABLE IF NOT EXISTS budgets (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL,
        category TEXT NOT NULL,
        year INTEGER NOT NULL,
        month INTEGER NOT NULL,
        amount REAL NOT NULL,
        created_at TEXT NOT NULL,
        UNIQUE(user_id, category, year, month),
        FOREIGN KEY(user_id) REFERENCES users(id)
    )
    """)
    conn.commit()
    conn.close()
    if first_time:
        print(f"[INIT] Database created at '{path}'")

# -------------------------
# Password hashing
# -------------------------
def hash_password(password: str, salt: Optional[bytes] = None) -> Tuple[str,str]:
    if salt is None:
        salt = os.urandom(SALT_BYTES)
    hashed = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ROUNDS)
    return binascii.hexlify(hashed).decode(), binascii.hexlify(salt).decode()

def verify_password(stored_hash_hex: str, stored_salt_hex: str, provided_password: str) -> bool:
    salt = binascii.unhexlify(stored_salt_hex)
    hashed = hashlib.pbkdf2_hmac("sha256", provided_password.encode("utf-8"), salt, PBKDF2_ROUNDS)
    return binascii.hexlify(hashed).decode() == stored_hash_hex

# -------------------------
# User management
# -------------------------
def register_user(username: str, password: str) -> bool:
    now = datetime.datetime.utcnow().isoformat()
    hashed, salt_hex = hash_password(password)
    conn = get_conn()
    c = conn.cursor()
    try:
        c.execute("INSERT INTO users (username, password_hash, salt, created_at) VALUES (?, ?, ?, ?)",
                  (username, hashed, salt_hex, now))
        conn.commit()
        print(f"[OK] User '{username}' registered.")
        return True
    except sqlite3.IntegrityError:
        print("[ERROR] Username already exists.")
        return False
    finally:
        conn.close()

def find_user(username: str) -> Optional[sqlite3.Row]:
    conn = get_conn()
    c = conn.cursor()
    c.execute("SELECT * FROM users WHERE username = ?", (username,))
    row = c.fetchone()
    conn.close()
    return row

def login(username: str, password: str) -> Optional[int]:
    row = find_user(username)
    if not row:
        print("[ERROR] No such user.")
        return None
    if verify_password(row["password_hash"], row["salt"], password):
        print(f"[OK] Logged in as '{username}'.")
        return row["id"]
    else:
        print("[ERROR] Incorrect password.")
        return None

# -------------------------
# Transaction CRUD
# -------------------------
VALID_TYPES = ("income", "expense")

def add_transaction(user_id: int, amount: float, ttype: str, category: str, note: Optional[str], date: Optional[str]) -> bool:
    assert ttype in VALID_TYPES
    if date is None:
        date = datetime.date.today().isoformat()
    now = datetime.datetime.utcnow().isoformat()
    conn = get_conn()
    c = conn.cursor()
    c.execute("""INSERT INTO transactions (user_id, amount, type, category, note, date, created_at)
                 VALUES (?, ?, ?, ?, ?, ?, ?)""",
              (user_id, amount, ttype, category, note, date, now))
    conn.commit()
    conn.close()
    # After adding, check budget exceed
    notify_if_budget_exceeded(user_id, category, date)
    print("[OK] Transaction recorded.")
    return True

def update_transaction(user_id: int, tx_id: int, **fields) -> bool:
    allowed = {"amount", "type", "category", "note", "date"}
    set_parts = []
    values = []
    for k,v in fields.items():
        if k in allowed and v is not None:
            set_parts.append(f"{k} = ?")
            values.append(v)
    if not set_parts:
        print("[ERROR] No valid fields to update.")
        return False
    values.append(user_id)
    values.append(tx_id)
    conn = get_conn()
    c = conn.cursor()
    c.execute(f"UPDATE transactions SET {', '.join(set_parts)} WHERE user_id = ? AND id = ?", values)
    if c.rowcount == 0:
        print("[ERROR] Transaction not found or not owned by you.")
        conn.close()
        return False
    conn.commit()
    conn.close()
    print("[OK] Transaction updated.")
    return True

def delete_transaction(user_id: int, tx_id: int) -> bool:
    conn = get_conn()
    c = conn.cursor()
    c.execute("DELETE FROM transactions WHERE user_id = ? AND id = ?", (user_id, tx_id))
    if c.rowcount == 0:
        print("[ERROR] Transaction not found or not owned by you.")
        conn.close()
        return False
    conn.commit()
    conn.close()
    print("[OK] Transaction deleted.")
    return True

def list_transactions(user_id: int, limit=50):
    conn = get_conn()
    c = conn.cursor()
    c.execute("SELECT * FROM transactions WHERE user_id = ? ORDER BY date DESC, created_at DESC LIMIT ?", (user_id, limit))
    rows = c.fetchall()
    conn.close()
    print("Recent transactions:")
    for r in rows:
        print(f"ID:{r['id']} | {r['date']} | {r['type']:<7} | {r['category']:<12} | {r['amount']:>8.2f} | {r['note'] or ''}")

# -------------------------
# Budget management
# -------------------------
def set_budget(user_id: int, category: str, year: int, month: int, amount: float) -> bool:
    now = datetime.datetime.utcnow().isoformat()
    conn = get_conn()
    c = conn.cursor()
    try:
        c.execute("""INSERT INTO budgets (user_id, category, year, month, amount, created_at)
                     VALUES (?, ?, ?, ?, ?, ?)""", (user_id, category, year, month, amount, now))
    except sqlite3.IntegrityError:
        c.execute("""UPDATE budgets SET amount = ?, created_at = ? WHERE user_id = ? AND category = ? AND year = ? AND month = ?""",
                  (amount, now, user_id, category, year, month))
    conn.commit()
    conn.close()
    print(f"[OK] Budget set: {category} {year}-{month:02d} -> {amount:.2f}")
    return True

def list_budgets(user_id: int):
    conn = get_conn()
    c = conn.cursor()
    c.execute("SELECT * FROM budgets WHERE user_id = ? ORDER BY year DESC, month DESC, category", (user_id,))
    rows = c.fetchall()
    conn.close()
    if not rows:
        print("No budgets set.")
        return
    print("Budgets:")
    for r in rows:
        print(f"{r['year']}-{r['month']:02d} | {r['category']:<12} | {r['amount']:>8.2f}")

def get_budget_for(user_id: int, category: str, year: int, month: int) -> Optional[float]:
    conn = get_conn()
    c = conn.cursor()
    c.execute("SELECT amount FROM budgets WHERE user_id = ? AND category = ? AND year = ? AND month = ?", (user_id, category, year, month))
    row = c.fetchone()
    conn.close()
    return row["amount"] if row else None

def notify_if_budget_exceeded(user_id: int, category: str, date_str: str):
    # Determine year/month
    try:
        d = datetime.date.fromisoformat(date_str)
    except Exception:
        d = datetime.date.today()
    year, month = d.year, d.month
    budget = get_budget_for(user_id, category, year, month)
    if budget is None:
        return
    # sum expenses for category in that month
    conn = get_conn()
    c = conn.cursor()
    start = datetime.date(year, month, 1).isoformat()
    if month == 12:
        end = datetime.date(year+1, 1, 1).isoformat()
    else:
        end = datetime.date(year, month+1, 1).isoformat()
    c.execute("""SELECT SUM(amount) as total FROM transactions
                 WHERE user_id = ? AND category = ? AND type = 'expense' AND date >= ? AND date < ?""",
              (user_id, category, start, end))
    row = c.fetchone()
    total = row["total"] or 0.0
    conn.close()
    if total > budget:
        print(f"[ALERT] Budget exceeded for {category} {year}-{month:02d}: spent {total:.2f} > budget {budget:.2f}")

# -------------------------
# Reports
# -------------------------
def monthly_report(user_id: int, year: int, month: int):
    conn = get_conn()
    c = conn.cursor()
    start = datetime.date(year, month, 1).isoformat()
    if month == 12:
        end = datetime.date(year+1, 1, 1).isoformat()
    else:
        end = datetime.date(year, month+1, 1).isoformat()
    c.execute("""SELECT type, SUM(amount) as total FROM transactions
                 WHERE user_id = ? AND date >= ? AND date < ?
                 GROUP BY type""", (user_id, start, end))
    totals = {r["type"]: r["total"] for r in c.fetchall()}
    income = totals.get("income", 0.0)
    expense = totals.get("expense", 0.0)
    savings = income - expense
    print(f"Report for {year}-{month:02d}: Income: {income:.2f}, Expense: {expense:.2f}, Savings: {savings:.2f}")
    # Per-category breakdown (expenses)
    c.execute("""SELECT category, SUM(amount) as total FROM transactions
                 WHERE user_id = ? AND type = 'expense' AND date >= ? AND date < ?
                 GROUP BY category ORDER BY total DESC""", (user_id, start, end))
    rows = c.fetchall()
    if rows:
        print("Expenses by category:")
        for r in rows:
            print(f"  {r['category']:<15} {r['total']:>8.2f}")
    conn.close()

def yearly_report(user_id: int, year: int):
    conn = get_conn()
    c = conn.cursor()
    start = datetime.date(year, 1, 1).isoformat()
    end = datetime.date(year+1, 1, 1).isoformat()
    c.execute("""SELECT type, SUM(amount) as total FROM transactions
                 WHERE user_id = ? AND date >= ? AND date < ?
                 GROUP BY type""", (user_id, start, end))
    totals = {r["type"]: r["total"] for r in c.fetchall()}
    income = totals.get("income", 0.0)
    expense = totals.get("expense", 0.0)
    savings = income - expense
    print(f"Yearly report {year}: Income: {income:.2f}, Expense: {expense:.2f}, Savings: {savings:.2f}")
    # Monthly breakdown
    c.execute("""SELECT SUBSTR(date,1,7) as month, type, SUM(amount) as total FROM transactions
                 WHERE user_id = ? AND date >= ? AND date < ?
                 GROUP BY month, type ORDER BY month""", (user_id, start, end))
    rows = c.fetchall()
    if rows:
        print("Monthly breakdown:")
        current_month = None
        for r in rows:
            if r["month"] != current_month:
                current_month = r["month"]
                print(f"  {current_month}:")
            print(f"    {r['type']:<7} {r['total']:>8.2f}")
    conn.close()

def export_transactions_csv(user_id: int, path: str):
    conn = get_conn()
    c = conn.cursor()
    c.execute("SELECT * FROM transactions WHERE user_id = ? ORDER BY date", (user_id,))
    rows = c.fetchall()
    conn.close()
    with open(path, "w", newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(["id","date","type","category","amount","note","created_at"])
        for r in rows:
            writer.writerow([r["id"], r["date"], r["type"], r["category"], r["amount"], r["note"] or "", r["created_at"]])
    print(f"[OK] Exported {len(rows)} transactions to '{path}'")

# -------------------------
# Backup / Restore
# -------------------------
def backup_db(dest_path: str, src_path=DB_FILENAME):
    shutil.copy2(src_path, dest_path)
    print(f"[OK] Database backed up to '{dest_path}'")

def restore_db(src_backup_path: str, dest_path=DB_FILENAME):
    if not os.path.exists(src_backup_path):
        print("[ERROR] Backup file not found.")
        return False
    # Optionally, backup current DB before overwrite
    timestamp = datetime.datetime.utcnow().strftime("%Y%m%d%H%M%S")
    if os.path.exists(dest_path):
        safe_copy = f"{dest_path}.pre_restore.{timestamp}"
        shutil.copy2(dest_path, safe_copy)
        print(f"[INFO] Current DB backed up to '{safe_copy}' before restore.")
    shutil.copy2(src_backup_path, dest_path)
    print(f"[OK] Database restored from '{src_backup_path}'")
    return True

# -------------------------
# Simple CLI
# -------------------------
def prompt(prompt_text: str) -> str:
    try:
        return input(prompt_text)
    except (EOFError, KeyboardInterrupt):
        print()
        return ""

def require_login_loop():
    print("Welcome to Personal Finance CLI")
    while True:
        print("\nChoose: [1] Login  [2] Register  [3] Quit")
        ch = prompt("Choice: ").strip()
        if ch == "1":
            username = prompt("Username: ").strip()
            password = getpass.getpass("Password: ")
            user_id = login(username, password)
            if user_id:
                return user_id, username
        elif ch == "2":
            username = prompt("Choose username: ").strip()
            password = getpass.getpass("Choose password: ")
            password2 = getpass.getpass("Confirm password: ")
            if password != password2:
                print("[ERROR] Passwords don't match.")
                continue
            if register_user(username, password):
                print("[INFO] You can now login.")
            else:
                print("[ERROR] Registration failed.")
        elif ch == "3":
            print("Bye.")
            sys.exit(0)
        else:
            print("Invalid choice.")

def main_loop(user_id: int, username: str):
    while True:
        print("\n--- Menu ---")
        print("1) Add transaction")
        print("2) Update transaction")
        print("3) Delete transaction")
        print("4) List recent transactions")
        print("5) Monthly report")
        print("6) Yearly report")
        print("7) Set budget")
        print("8) List budgets")
        print("9) Export transactions CSV")
        print("10) Backup DB")
        print("11) Restore DB")
        print("12) Logout / Exit")
        choice = prompt("Enter choice: ").strip()
        if choice == "1":
            ttype = prompt("Type (income/expense): ").strip().lower()
            if ttype not in VALID_TYPES:
                print("[ERROR] Invalid type.")
                continue
            try:
                amount = float(prompt("Amount: ").strip())
            except ValueError:
                print("[ERROR] Invalid amount.")
                continue
            category = prompt("Category: ").strip() or "Uncategorized"
            note = prompt("Note (optional): ").strip() or None
            date = prompt("Date (YYYY-MM-DD) [default today]: ").strip() or None
            add_transaction(user_id, amount, ttype, category, note, date)
        elif choice == "2":
            txid = int(prompt("Transaction ID to update: ").strip())
            amt = prompt("New amount (leave blank to skip): ").strip()
            ttype = prompt("New type (income/expense) (leave blank to skip): ").strip().lower() or None
            cat = prompt("New category (leave blank to skip): ").strip() or None
            note = prompt("New note (leave blank to skip): ").strip() or None
            date = prompt("New date (YYYY-MM-DD) (leave blank to skip): ").strip() or None
            kwargs = {}
            if amt: 
                try: kwargs["amount"] = float(amt)
                except: print("[ERROR] Invalid amount."); continue
            if ttype: kwargs["type"] = ttype
            if cat: kwargs["category"] = cat
            if note: kwargs["note"] = note
            if date: kwargs["date"] = date
            update_transaction(user_id, txid, **kwargs)
        elif choice == "3":
            txid = int(prompt("Transaction ID to delete: ").strip())
            confirm = prompt("Are you sure? Type YES to confirm: ")
            if confirm == "YES":
                delete_transaction(user_id, txid)
            else:
                print("Aborted.")
        elif choice == "4":
            n = prompt("How many recent? [default 50]: ").strip()
            try:
                nval = int(n) if n else 50
            except:
                nval = 50
            list_transactions(user_id, nval)
        elif choice == "5":
            y = prompt("Year (YYYY) [default this year]: ").strip()
            m = prompt("Month (1-12) [default this month]: ").strip()
            today = datetime.date.today()
            try:
                year = int(y) if y else today.year
                month = int(m) if m else today.month
                monthly_report(user_id, year, month)
            except Exception as e:
                print("[ERROR] Invalid input.", e)
        elif choice == "6":
            y = prompt("Year (YYYY) [default this year]: ").strip()
            try:
                year = int(y) if y else datetime.date.today().year
                yearly_report(user_id, year)
            except:
                print("[ERROR] Invalid year.")
        elif choice == "7":
            category = prompt("Category: ").strip()
            y = int(prompt("Year (YYYY): ").strip())
            m = int(prompt("Month (1-12): ").strip())
            amt = float(prompt("Amount (budget): ").strip())
            set_budget(user_id, category, y, m, amt)
        elif choice == "8":
            list_budgets(user_id)
        elif choice == "9":
            path = prompt("CSV path (e.g., export.csv): ").strip() or "transactions.csv"
            export_transactions_csv(user_id, path)
        elif choice == "10":
            dest = prompt("Backup destination path: ").strip()
            if dest:
                backup_db(dest)
        elif choice == "11":
            src = prompt("Backup file path to restore from: ").strip()
            if src:
                confirm = prompt("This will overwrite current DB. Type YES to proceed: ")
                if confirm == "YES":
                    restore_db(src)
                else:
                    print("Restore canceled.")
        elif choice == "12":
            print("Logging out. Bye.")
            break
        else:
            print("Invalid choice.")

def main():
    init_db()
    user_id, username = require_login_loop()
    main_loop(user_id, username)

if __name__ == "__main__":
    main()
