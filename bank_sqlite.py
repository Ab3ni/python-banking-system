import hashlib
import hmac
import os
import sqlite3
from datetime import datetime
from decimal import Decimal, InvalidOperation

DB_FILE = "bank.db"
MAX_ATTEMPTS = 3
FIRST_ACCOUNT_NUMBER = 1000000001


# ---------- database setup ----------

def connect():
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS accounts (
            number       TEXT PRIMARY KEY,
            name         TEXT NOT NULL,
            salt         BLOB NOT NULL,
            pin_hash     BLOB NOT NULL,
            failed       INTEGER NOT NULL DEFAULT 0,
            locked       INTEGER NOT NULL DEFAULT 0,
            balance_kobo INTEGER NOT NULL DEFAULT 0 CHECK (balance_kobo >= 0)
        );

        CREATE TABLE IF NOT EXISTS transactions (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            account_number TEXT NOT NULL REFERENCES accounts(number),
            kind           TEXT NOT NULL,
            amount_kobo    INTEGER NOT NULL,
            created_at     TEXT NOT NULL
        );
        """
    )
    return conn


# ---------- security ----------

def hash_pin(pin, salt=None):
    if salt is None:
        salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt, 200_000)
    return salt, digest


def verify_pin(pin, salt, stored_digest):
    _, digest = hash_pin(pin, salt)
    return hmac.compare_digest(digest, stored_digest)


# ---------- money helpers ----------
# Money is stored as whole kobo (integers): N1.00 = 100 kobo.
# Integers never have rounding errors, unlike floats.

def parse_amount(text):
    """Turn user input like '2500.50' into kobo (250050)."""
    try:
        amount = Decimal(text)
    except InvalidOperation:
        raise BankError("Enter a valid number.")
    if (not amount.is_finite() or amount <= 0
            or amount.as_tuple().exponent < -2):
        raise BankError("Enter a positive amount, max 2 decimal places.")
    return int(amount * 100)


def money(kobo):
    return f"₦{Decimal(kobo) / 100:,.2f}"


# ---------- bank logic (no input() or print() in here) ----------

class BankError(Exception):
    """Raised when an operation is not allowed. The message is shown to the user."""


def get_account(conn, number):
    return conn.execute(
        "SELECT * FROM accounts WHERE number = ?", (number,)
    ).fetchone()


def record(conn, number, kind, kobo):
    conn.execute(
        "INSERT INTO transactions (account_number, kind, amount_kobo, created_at) "
        "VALUES (?, ?, ?, ?)",
        (number, kind, kobo, datetime.now().isoformat(timespec="seconds")),
    )


def create_account(conn, name, pin):
    if not name.strip():
        raise BankError("Name cannot be empty.")
    if len(pin) != 4 or not pin.isdigit():
        raise BankError("Invalid PIN. Enter exactly 4 digits.")

    salt, pin_hash = hash_pin(pin)
    with conn:  # commits on success, rolls back on error
        last = conn.execute(
            "SELECT MAX(CAST(number AS INTEGER)) FROM accounts"
        ).fetchone()[0]
        number = str(last + 1 if last else FIRST_ACCOUNT_NUMBER)
        conn.execute(
            "INSERT INTO accounts (number, name, salt, pin_hash) VALUES (?, ?, ?, ?)",
            (number, name.strip(), salt, pin_hash),
        )
    return number


def login(conn, number, pin):
    account = get_account(conn, number)
    if account is None:
        raise BankError("Account does not exist.")
    if account["locked"]:
        raise BankError("This account is locked. Contact the bank.")

    if verify_pin(pin, account["salt"], account["pin_hash"]):
        with conn:
            conn.execute("UPDATE accounts SET failed = 0 WHERE number = ?", (number,))
        return

    failed = account["failed"] + 1
    locked = 1 if failed >= MAX_ATTEMPTS else 0
    with conn:  # save the failed attempt BEFORE raising the error
        conn.execute(
            "UPDATE accounts SET failed = ?, locked = ? WHERE number = ?",
            (failed, locked, number),
        )
    if locked:
        raise BankError("Too many wrong attempts. Account locked.")
    raise BankError(f"Incorrect PIN. {MAX_ATTEMPTS - failed} attempt(s) left.")


def deposit(conn, number, kobo):
    with conn:
        conn.execute(
            "UPDATE accounts SET balance_kobo = balance_kobo + ? WHERE number = ?",
            (kobo, number),
        )
        record(conn, number, "Deposit", kobo)


def debit(conn, number, kobo):
    """Take money out only if enough is there, in a single atomic step."""
    cursor = conn.execute(
        "UPDATE accounts SET balance_kobo = balance_kobo - ? "
        "WHERE number = ? AND balance_kobo >= ?",
        (kobo, number, kobo),
    )
    if cursor.rowcount == 0:
        raise BankError("Insufficient funds.")


def withdraw(conn, number, kobo):
    with conn:
        debit(conn, number, kobo)
        record(conn, number, "Withdrawal", kobo)


def transfer(conn, sender, to_number, kobo):
    if to_number == sender:
        raise BankError("You can't transfer to yourself.")
    if get_account(conn, to_number) is None:
        raise BankError("Recipient account does not exist.")

    # Both balance changes and both history records succeed together,
    # or (if anything fails) none of them are saved.
    with conn:
        debit(conn, sender, kobo)
        conn.execute(
            "UPDATE accounts SET balance_kobo = balance_kobo + ? WHERE number = ?",
            (kobo, to_number),
        )
        record(conn, sender, f"Transfer to {to_number}", kobo)
        record(conn, to_number, f"Transfer from {sender}", kobo)


def get_history(conn, number):
    return conn.execute(
        "SELECT kind, amount_kobo, created_at FROM transactions "
        "WHERE account_number = ? ORDER BY id",
        (number,),
    ).fetchall()


# ---------- screens (input and print only) ----------

def create_account_screen(conn):
    print("\n--- Create Account ---")
    name = input("Full name: ")
    pin = input("Create a 4 digit PIN: ")
    try:
        number = create_account(conn, name, pin)
    except BankError as error:
        print(error)
        return
    print("\nAccount created successfully")
    print("Account Name:", name.strip())
    print("Account Number:", number)
    print("Opening Balance: ₦0.00")


def show_history(conn, number):
    history = get_history(conn, number)
    print("\n--- TRANSACTION HISTORY ---")
    if not history:
        print("No transactions yet.")
        return
    for i, row in enumerate(history, start=1):
        when = datetime.fromisoformat(row["created_at"])
        print(f"{i}. {when:%d %b %Y %H:%M} | {row['kind']}: {money(row['amount_kobo'])}")


def dashboard(conn, number):
    account = get_account(conn, number)
    print("\nLogin successful!")
    print("Welcome,", account["name"])
    print("Your balance is:", money(account["balance_kobo"]))

    while True:
        print("\n======= CUSTOMER DASHBOARD =======")
        print("1. Check Balance")
        print("2. Deposit Money")
        print("3. Withdraw Money")
        print("4. Transfer Money")
        print("5. Transaction History")
        print("6. Logout")

        option = input("Select an option: ")

        try:
            if option == "1":
                balance = get_account(conn, number)["balance_kobo"]
                print("Balance:", money(balance))

            elif option == "2":
                kobo = parse_amount(input("Enter deposit amount: ₦"))
                deposit(conn, number, kobo)
                balance = get_account(conn, number)["balance_kobo"]
                print("Deposit successful. Balance:", money(balance))

            elif option == "3":
                kobo = parse_amount(input("Enter withdrawal amount: ₦"))
                withdraw(conn, number, kobo)
                balance = get_account(conn, number)["balance_kobo"]
                print("Withdrawal successful. Balance:", money(balance))

            elif option == "4":
                to_number = input("Recipient account number: ")
                kobo = parse_amount(input("Enter transfer amount: ₦"))
                transfer(conn, number, to_number, kobo)
                balance = get_account(conn, number)["balance_kobo"]
                print("Transfer successful. Balance:", money(balance))

            elif option == "5":
                show_history(conn, number)

            elif option == "6":
                print("Logged out.")
                break

            else:
                print("Invalid option, please try again.")

        except BankError as error:
            print(error)


def login_screen(conn):
    print("\n--- CUSTOMER LOGIN ---")
    number = input("Enter your account number: ")
    pin = input("Enter your PIN: ")
    try:
        login(conn, number, pin)
    except BankError as error:
        print(error)
        return
    dashboard(conn, number)


def main():
    conn = connect()

    print("=" * 36)
    print("        Welcome to our bank")
    print("=" * 36)

    try:
        while True:
            print("\nMAIN MENU")
            print("1. Create Account")
            print("2. Login")
            print("3. Exit")

            choice = input("Select an option: ")

            if choice == "1":
                create_account_screen(conn)
            elif choice == "2":
                login_screen(conn)
            elif choice == "3":
                print("Thank you for banking with us")
                break
            else:
                print("Invalid option, please try again.")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
