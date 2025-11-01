# Personal Finance CLI

## Requirements
- Python 3.8+
- Optional: pytest for unit tests (`pip install pytest`)

## Setup
1. Copy `app.py` into a folder.
2. (Optional) create virtual environment:
   python -m venv .venv
   source .venv/bin/activate   # mac/linux
   .venv\Scripts\activate      # windows
3. Run the app:
   python app.py

## Environment
- By default DB is `pfm.db` in the working directory.
- To change path: export PFM_DB=/path/to/dbfile (or set environment variable on Windows)

## Basic Usage
- Start the program, choose Register to create an account.
- Login with your credentials.
- Use the menu to add transactions (income/expense), set budgets, list transactions, and view monthly/yearly reports.
- CSV export, backup, and restore are available from the menu.

## Security
- Passwords are hashed using PBKDF2 with SHA-256 and a per-user salt.

## Backup and Restore
- Use the menu to backup DB to a chosen path.
- Restore requires confirmation and will save current DB as `.pre_restore.TIMESTAMP`.

## Running Tests
- Place test file as `tests/test_app.py` and run `pytest`.

