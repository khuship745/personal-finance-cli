import os
import tempfile
import sqlite3
import pytest
import shutil
import datetime
from app import init_db, register_user, login, add_transaction, monthly_report, get_conn, set_budget, get_budget_for, notify_if_budget_exceeded, export_transactions_csv

@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    db_path = str(tmp_path / "test_pfm.db")
    monkeypatch.setenv("PFM_DB", db_path)
    init_db(db_path)
    yield db_path
    try:
        os.remove(db_path)
    except:
        pass

def test_register_and_login(temp_db):
    assert register_user("alice", "password123")
    uid = login("alice", "password123")
    assert uid is not None
    # wrong password
    bad = login("alice", "wrongpass")
    assert bad is None

def test_add_and_report(temp_db, capsys):
    register_user("bob", "pass")
    uid = login("bob", "pass")
    # add income and expense
    add_transaction(uid, 5000.0, "income", "Salary", "monthly salary", "2025-01-15")
    add_transaction(uid, 1200.0, "expense", "Rent", "January rent", "2025-01-05")
    add_transaction(uid, 200.0, "expense", "Food", "groceries", "2025-01-10")
    # Run monthly report (should not raise)
    monthly_report(uid, 2025, 1)
    captured = capsys.readouterr()
    assert "Income" in captured.out and "Expense" in captured.out

def test_budgets_and_notifications(temp_db, capsys):
    register_user("carol", "pw")
    uid = login("carol", "pw")
    # set budget for Feb 2025
    set_budget(uid, "Food", 2025, 2, 100.0)
    assert get_budget_for(uid, "Food", 2025, 2) == 100.0
    # add an expense that stays within budget
    add_transaction(uid, 40.0, "expense", "Food", None, "2025-02-05")
    # add expense that exceeds budget
    add_transaction(uid, 70.0, "expense", "Food", None, "2025-02-10")
    captured = capsys.readouterr()
    assert "ALERT" in captured.out or "Budget exceeded" in captured.out

def test_export_csv(temp_db, tmp_path):
    register_user("dave", "pw2")
    uid = login("dave", "pw2")
    add_transaction(uid, 100.0, "income", "Gift", None, "2025-03-01")
    out = str(tmp_path / "out.csv")
    export_transactions_csv(uid, out)
    assert os.path.exists(out)
    with open(out, "r", encoding="utf-8") as f:
        data = f.read()
    assert "Gift" in data
