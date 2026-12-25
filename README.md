# Python Banking System

A command-line banking app built with Python and SQLite. Customers can create
accounts, log in, deposit, withdraw, transfer money and view their transaction
history. The focus is on getting the money logic right: no overdrafts, no
half-finished transfers and no plain-text PINs.

## Features

- **Accounts and login:** auto-numbered accounts with a 4-digit PIN
- **Secure PINs:** hashed with PBKDF2-SHA256 and a random salt per account
  (the PIN itself is never stored)
- **Lockout:** an account locks after 3 wrong PIN attempts, and the lock
  survives restarts
- **Deposits, withdrawals and transfers** with a timestamped history
- **Atomic transfers:** the debit, the credit and both history records are saved
  together, or not at all
- **No overdrafts:** enforced in the database (`UPDATE ... WHERE balance >= amount`
  plus a `CHECK` constraint)
- **Money as integer kobo:** no floating-point rounding errors
- **Automated tests:** pytest suite covering amounts, PIN rules, lockout,
  overdrafts and transfers

## Project structure

```
bank_sqlite.py   # bank logic (no input/print) + command-line screens
test_bank.py     # pytest tests, each using a fresh temporary database
requirements.txt
```

The bank rules are plain functions that raise `BankError` when something is not
allowed. The screens only handle `input()` and `print()`, so the same logic can
later be reused by a web API.

## Run it

```
python bank_sqlite.py
```

A `bank.db` file is created in the same folder the first time you run it.

## Run the tests

```
pip install -r requirements.txt
python -m pytest -v
```

## Screenshots

<!-- Add 2-3 terminal screenshots here, for example: -->
<!-- ![Transfer](screenshots/transfer.png) -->

## What I learned

- Why money should be stored as integers instead of floats
- How database transactions keep transfers consistent
- Why the overdraft check belongs in the database, not only in the menu code
- Hashing and salting PINs, and why lockout matters for 4-digit PINs
- Writing tests that prove the rules hold

## Roadmap

- [x] REST API version with FastAPI and login tokens: [banking-api-fastapi](https://github.com/Ab3ni/Banking-API-FastAPI)
- [ ] Admin option to unlock accounts
- [ ] Docker setup

## Notes

This is a learning project. It is not a real banking system and should not be
used with real money or real customer data.
