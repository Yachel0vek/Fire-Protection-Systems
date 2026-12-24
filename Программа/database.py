import configparser
import hashlib
import os
import secrets
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import mysql.connector


class ConfigurationError(Exception):
    pass


@dataclass(frozen=True)
class DatabaseSettings:
    host: str
    port: int
    database: str
    user: str
    password: str


@dataclass(frozen=True)
class UserSession:
    user_id: int
    full_name: str
    role_id: int
    role_name: str
    organization_id: int | None


def load_settings() -> DatabaseSettings:
    default_path = Path(__file__).with_name("config.ini")
    path = Path(os.environ.get("KURSOVAYA_CONFIG", str(default_path)))
    parser = configparser.ConfigParser(interpolation=None)
    try:
        with path.open(encoding="utf-8-sig") as config_file:
            parser.read_file(config_file)
        mysql = parser["mysql"]
        settings = DatabaseSettings(
            host=mysql["host"].strip(),
            port=mysql.getint("port"),
            database=mysql["database"].strip(),
            user=mysql["user"].strip(),
            password=mysql["password"],
        )
        if not all((settings.host, settings.database, settings.user)):
            raise ValueError("Пустое поле подключения")
        if not 1 <= settings.port <= 65535:
            raise ValueError("Недопустимый порт")
    except FileNotFoundError as error:
        raise ConfigurationError(
            "Создайте config.ini по образцу config.example.ini."
        ) from error
    except (OSError, configparser.Error, KeyError, TypeError, ValueError) as error:
        raise ConfigurationError(
            "Проверьте параметры MySQL в config.ini."
        ) from error
    return settings


def connect(settings: DatabaseSettings | None = None):
    if settings is None:
        settings = load_settings()
    return mysql.connector.connect(
        host=settings.host,
        port=settings.port,
        database=settings.database,
        user=settings.user,
        password=settings.password,
        charset="utf8mb4",
        connection_timeout=3,
        read_timeout=5,
        write_timeout=5,
    )


def check_connection() -> None:
    with connect() as connection, connection.cursor() as cursor:
        cursor.execute("SELECT user_id FROM user_account LIMIT 0")
        cursor.fetchall()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 600_000)
    return f"pbkdf2_sha256$600000${salt.hex()}${digest.hex()}"


class LoginRepository:
    def __init__(self, connection, cursor):
        self._connection = connection
        self._cursor = cursor

    def find_active_account(self, login: str):
        self._cursor.execute(
            """
            SELECT user_id, full_name, role_id, organization_id, password_hash
            FROM user_account
            WHERE login = %s AND state_id = 1
            FOR UPDATE
            """,
            (login,),
        )
        return self._cursor.fetchone()

    def record_successful_login(self, user_id: int, role_id: int) -> str:
        self._cursor.execute("SELECT name FROM app_role WHERE role_id = %s", (role_id,))
        role_name = self._cursor.fetchone()[0]
        self._cursor.execute(
            "UPDATE user_account SET last_login_at = CURRENT_TIMESTAMP WHERE user_id = %s",
            (user_id,),
        )
        self._connection.commit()
        return role_name


@contextmanager
def login_transaction():
    with connect() as connection, connection.cursor() as cursor:
        yield LoginRepository(connection, cursor)
