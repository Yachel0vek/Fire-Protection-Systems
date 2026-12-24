import hashlib
import hmac

import database
from database import UserSession


def check_connection() -> None:
    database.check_connection()


def _password_matches(password: str, stored_hash: str) -> bool:
    try:
        algorithm, iterations, salt_hex, digest_hex = stored_hash.split("$")
        if algorithm != "pbkdf2_sha256" or int(iterations) != 600_000:
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
    except ValueError:
        return False
    if len(salt) != 16 or len(expected) != 32:
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 600_000)
    return hmac.compare_digest(digest, expected)


def authenticate(login: str, password: str) -> UserSession | None:
    with database.login_transaction() as accounts:
        user = accounts.find_active_account(login)
        if user is None:
            return None

        user_id, full_name, role_id, organization_id, stored_hash = user
        if not _password_matches(password, stored_hash):
            return None

        role_name = accounts.record_successful_login(user_id, role_id)
    return UserSession(user_id, full_name, role_id, role_name, organization_id)
