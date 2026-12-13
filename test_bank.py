import pytest

import bank_sqlite as bank


# ---------- helpers ----------

@pytest.fixture
def conn(tmp_path, monkeypatch):
    """A brand-new empty database for every test, so tests never affect each other."""
    monkeypatch.setattr(bank, "DB_FILE", str(tmp_path / "test.db"))
    connection = bank.connect()
    yield connection
    connection.close()


def make_account(conn, name="Ada", pin="1234", naira=0):
    number = bank.create_account(conn, name, pin)
    if naira:
        bank.deposit(conn, number, naira * 100)
    return number


def balance(conn, number):
    return bank.get_account(conn, number)["balance_kobo"]


# ---------- parse_amount / money ----------

def test_parse_amount_converts_naira_to_kobo():
    assert bank.parse_amount("2500.50") == 250050
    assert bank.parse_amount("100") == 10000


@pytest.mark.parametrize("text", ["abc", "", "0", "-5", "10.555", "NaN", "Infinity"])
def test_parse_amount_rejects_bad_input(text):
    with pytest.raises(bank.BankError):
        bank.parse_amount(text)


def test_money_formats_kobo():
    assert bank.money(250050) == "₦2,500.50"
    assert bank.money(0) == "₦0.00"


# ---------- create_account ----------

def test_account_numbers_start_and_increase(conn):
    first = make_account(conn)
    second = make_account(conn, name="Bola")
    assert first == "1000000001"
    assert second == "1000000002"


@pytest.mark.parametrize("pin", ["123", "12345", "abcd", "12 4", ""])
def test_create_account_rejects_bad_pin(conn, pin):
    with pytest.raises(bank.BankError, match="Invalid PIN"):
        bank.create_account(conn, "Ada", pin)


def test_create_account_rejects_empty_name(conn):
    with pytest.raises(bank.BankError, match="Name"):
        bank.create_account(conn, "   ", "1234")


def test_pin_is_not_stored_in_plain_text(conn):
    number = make_account(conn, pin="1234")
    account = bank.get_account(conn, number)
    assert account["pin_hash"] != b"1234"
    assert len(account["pin_hash"]) == 32  # SHA-256 output


def test_same_pin_gets_different_hashes(conn):
    a = bank.get_account(conn, make_account(conn, pin="1234"))
    b = bank.get_account(conn, make_account(conn, name="Bola", pin="1234"))
    assert a["salt"] != b["salt"]
    assert a["pin_hash"] != b["pin_hash"]


# ---------- login and lockout ----------

def test_login_with_correct_pin(conn):
    number = make_account(conn)
    bank.login(conn, number, "1234")  # should not raise


def test_login_unknown_account(conn):
    with pytest.raises(bank.BankError, match="does not exist"):
        bank.login(conn, "9999999999", "1234")


def test_wrong_pin_counts_down_attempts(conn):
    number = make_account(conn)
    with pytest.raises(bank.BankError, match="2 attempt"):
        bank.login(conn, number, "0000")
    with pytest.raises(bank.BankError, match="1 attempt"):
        bank.login(conn, number, "0000")


def test_account_locks_after_three_wrong_pins(conn):
    number = make_account(conn)
    for _ in range(2):
        with pytest.raises(bank.BankError, match="Incorrect PIN"):
            bank.login(conn, number, "0000")
    with pytest.raises(bank.BankError, match="locked"):
        bank.login(conn, number, "0000")


def test_locked_account_refuses_correct_pin(conn):
    number = make_account(conn)
    for _ in range(3):
        with pytest.raises(bank.BankError):
            bank.login(conn, number, "0000")
    with pytest.raises(bank.BankError, match="locked"):
        bank.login(conn, number, "1234")


def test_successful_login_resets_failed_counter(conn):
    number = make_account(conn)
    for _ in range(2):
        with pytest.raises(bank.BankError):
            bank.login(conn, number, "0000")
    bank.login(conn, number, "1234")
    assert bank.get_account(conn, number)["failed"] == 0


def test_lockout_survives_restart(conn):
    number = make_account(conn)
    for _ in range(3):
        with pytest.raises(bank.BankError):
            bank.login(conn, number, "0000")
    conn.close()

    reopened = bank.connect()  # same database file, like restarting the program
    try:
        with pytest.raises(bank.BankError, match="locked"):
            bank.login(reopened, number, "1234")
    finally:
        reopened.close()


# ---------- deposit and withdraw ----------

def test_deposit_increases_balance(conn):
    number = make_account(conn)
    bank.deposit(conn, number, 500000)
    assert balance(conn, number) == 500000


def test_withdraw_decreases_balance(conn):
    number = make_account(conn, naira=5000)
    bank.withdraw(conn, number, 200000)
    assert balance(conn, number) == 300000


def test_withdraw_exact_balance_is_allowed(conn):
    number = make_account(conn, naira=1000)
    bank.withdraw(conn, number, 100000)
    assert balance(conn, number) == 0


def test_overdraw_is_refused_and_balance_unchanged(conn):
    number = make_account(conn, naira=1000)
    with pytest.raises(bank.BankError, match="Insufficient"):
        bank.withdraw(conn, number, 100001)
    assert balance(conn, number) == 100000
    assert len(bank.get_history(conn, number)) == 1  # only the original deposit


# ---------- transfer ----------

def test_transfer_moves_money_between_accounts(conn):
    sender = make_account(conn, naira=5000)
    receiver = make_account(conn, name="Bola")
    bank.transfer(conn, sender, receiver, 200000)
    assert balance(conn, sender) == 300000
    assert balance(conn, receiver) == 200000


def test_transfer_keeps_total_money_the_same(conn):
    sender = make_account(conn, naira=5000)
    receiver = make_account(conn, name="Bola", naira=1000)
    before = balance(conn, sender) + balance(conn, receiver)
    bank.transfer(conn, sender, receiver, 123456)
    after = balance(conn, sender) + balance(conn, receiver)
    assert before == after


def test_transfer_to_self_is_refused(conn):
    number = make_account(conn, naira=5000)
    with pytest.raises(bank.BankError, match="yourself"):
        bank.transfer(conn, number, number, 100)
    assert balance(conn, number) == 500000


def test_transfer_to_unknown_account_is_refused(conn):
    number = make_account(conn, naira=5000)
    with pytest.raises(bank.BankError, match="does not exist"):
        bank.transfer(conn, number, "9999999999", 100)
    assert balance(conn, number) == 500000


def test_transfer_with_insufficient_funds_changes_nothing(conn):
    sender = make_account(conn, naira=1000)
    receiver = make_account(conn, name="Bola")
    with pytest.raises(bank.BankError, match="Insufficient"):
        bank.transfer(conn, sender, receiver, 100001)
    assert balance(conn, sender) == 100000
    assert balance(conn, receiver) == 0
    assert bank.get_history(conn, receiver) == []


def test_transfer_is_recorded_on_both_accounts(conn):
    sender = make_account(conn, naira=5000)
    receiver = make_account(conn, name="Bola")
    bank.transfer(conn, sender, receiver, 200000)

    sent = bank.get_history(conn, sender)[-1]
    received = bank.get_history(conn, receiver)[-1]
    assert sent["kind"] == f"Transfer to {receiver}"
    assert received["kind"] == f"Transfer from {sender}"
    assert sent["amount_kobo"] == received["amount_kobo"] == 200000


# ---------- history ----------

def test_history_is_in_order(conn):
    number = make_account(conn)
    bank.deposit(conn, number, 10000)
    bank.withdraw(conn, number, 2500)
    kinds = [row["kind"] for row in bank.get_history(conn, number)]
    assert kinds == ["Deposit", "Withdrawal"]
