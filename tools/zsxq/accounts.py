"""Account operations; callers never receive a database connection or cursor."""

from core.paths import accounts_db_path
from storage.sqlite.account import AccountDatabase


def _db():
    return AccountDatabase(str(accounts_db_path()))


def default_cookie():
    account = _db().get_default_account(mask_cookie=False)
    return account["cookie"] if account else None


def create_account(cookie, name=None):
    return _db().add_account(cookie, name)


def list_accounts():
    return _db().list_accounts()
