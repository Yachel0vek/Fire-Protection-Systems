import configparser
import hashlib
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import NamedTemporaryFile

from mysql.connector import Error as MySQLError

from catalog import ADMIN, CatalogError, _require_section
from database import DatabaseSettings, UserSession, connect, load_settings


MARKER = b"-- Kursovaya MySQL backup v1 "
DEFINER = re.compile(rb"/\*!50013\s+DEFINER=`(?:``|[^`])*`@`(?:``|[^`])*`\s+SQL SECURITY DEFINER\s*\*/")


@dataclass(frozen=True)
class RestoreResult:
    database: str
    tables: int
    views: int


def _require_admin(session: UserSession):
    if session.role_id != ADMIN:
        raise CatalogError("Резервное копирование и восстановление доступны администратору.")
    with connect() as connection, connection.cursor() as cursor:
        _require_section(cursor, session, "users")


def _options():
    path = Path(os.environ.get("KURSOVAYA_CONFIG", str(Path(__file__).with_name("config.ini"))))
    parser = configparser.ConfigParser(interpolation=None)
    try:
        with path.open(encoding="utf-8-sig") as stream:
            parser.read_file(stream)
    except (OSError, configparser.Error) as error:
        raise CatalogError("Проверьте раздел [backup] в config.ini.") from error
    return parser["backup"] if parser.has_section("backup") else {}


def _restore_settings() -> DatabaseSettings:
    source = load_settings()
    options = _options()
    database = options.get("restore_database", "").strip()
    user = options.get("restore_user", "").strip()
    password = options.get("restore_password", "")
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9]{0,63}", database):
        raise CatalogError("В [backup] укажите имя отдельной базы из латинских букв и цифр, начиная с буквы.")
    if database.casefold() == source.database.casefold():
        raise CatalogError("Для восстановления укажите отдельную пустую базу.")
    if not user or user.casefold() == source.user.casefold() or not password:
        raise CatalogError("Для восстановления укажите отдельную учётную запись MySQL и её пароль.")
    return replace(source, database=database, user=user, password=password)


def restore_destination(session: UserSession) -> str:
    _require_admin(session)
    return _restore_settings().database


def create_backup(session: UserSession, path: Path):
    _require_admin(session)
    source = load_settings()
    program = _options().get("mysqldump", "").strip() or shutil.which("mysqldump")
    if not program:
        raise CatalogError("Укажите путь к mysqldump.exe в разделе [backup] файла config.ini.")
    if not re.fullmatch(r"[A-Za-z0-9_]+", source.database):
        raise CatalogError("Имя исходной базы для выгрузки должно состоять из латинских букв, цифр и подчёркиваний.")
    command = [
        program, "--no-defaults", "--no-login-paths", "--protocol=TCP", f"--host={source.host}",
        f"--port={source.port}", f"--user={source.user}", "--default-character-set=utf8mb4",
        "--single-transaction", "--no-tablespaces", "--set-gtid-purged=OFF", "--column-statistics=0",
        "--skip-add-drop-table", "--skip-add-locks", "--skip-disable-keys", "--skip-lock-tables",
        source.database,
    ]
    env = dict(os.environ, MYSQL_PWD=source.password)
    try:
        completed = subprocess.run(command, capture_output=True, env=env, timeout=120,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as error:
        raise CatalogError("Не удалось запустить mysqldump или истекло время выгрузки.") from error
    if completed.returncode != 0 or not completed.stdout.strip():
        raise CatalogError("MySQL не выгрузил базу. Проверьте подключение и права SELECT и SHOW VIEW.")

    sql = DEFINER.sub(b"", completed.stdout)
    digest = hashlib.sha256(sql).hexdigest().encode("ascii")
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(MARKER + digest + b"\n" + sql)
        os.replace(temporary, path)
    except OSError as error:
        raise CatalogError("Не удалось сохранить SQL-файл. Проверьте выбранную папку.") from error
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _read_backup(path: Path) -> str:
    try:
        header, _, sql = path.read_bytes().partition(b"\n")
        if header != MARKER + hashlib.sha256(sql).hexdigest().encode("ascii") or not sql.strip():
            raise ValueError
        return sql.decode("utf-8")
    except (OSError, ValueError) as error:
        raise CatalogError("Выберите целый SQL-файл, созданный функцией резервного копирования приложения.") from error


def _check_grants(cursor, database: str):
    cursor.execute("SHOW GRANTS FOR CURRENT_USER")
    allowed = {"SELECT", "INSERT", "CREATE", "DROP", "REFERENCES", "CREATE VIEW", "SHOW VIEW"}
    actual = set()
    for (grant,) in cursor.fetchall():
        if grant.startswith("GRANT USAGE ON *.* TO ") and " WITH GRANT OPTION" not in grant:
            continue
        pattern = rf"GRANT ([A-Z ,]+) ON `{database}`\.\* TO `[^`]+`@`[^`]+`"
        match = re.fullmatch(pattern, grant)
        if match is None:
            raise CatalogError("Учётная запись восстановления должна иметь права только на выбранную учебную базу.")
        actual.update(match[1].split(", "))
    if actual != allowed:
        raise CatalogError("Проверьте выданные права на отдельную базу. Список прав приведён в инструкции.")


def restore_backup(session: UserSession, path: Path, confirmed_database: str) -> RestoreResult:
    _require_admin(session)
    settings = _restore_settings()
    if settings.database != confirmed_database:
        raise CatalogError("База назначения изменилась. Подтвердите восстановление заново.")
    sql = _read_backup(path)
    key = hashlib.sha256(settings.database.lower().encode("ascii")).hexdigest()[:40]
    lock = f"kursovaya:restore:{key}"
    try:
        with connect(settings) as connection, connection.cursor() as cursor:
            _check_grants(cursor, settings.database)
            cursor.execute("SELECT GET_LOCK(%s, 0)", (lock,))
            if cursor.fetchone() != (1,):
                raise CatalogError("Эта база уже восстанавливается.")
            cursor.execute("SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = DATABASE()")
            if cursor.fetchone() != (0,):
                raise CatalogError("База назначения уже содержит таблицы или представления. Выберите пустую базу.")
            try:
                cursor.execute(sql)
                while True:
                    if cursor.with_rows:
                        cursor.fetchall()
                    if not cursor.nextset():
                        break
                connection.commit()
            except MySQLError as error:
                raise CatalogError("Восстановление прервалось. В базе назначения могли сохраниться частичные данные.") from error
            cursor.execute("SELECT table_type, COUNT(*) FROM information_schema.tables WHERE table_schema = %s GROUP BY table_type",
                           (settings.database,))
            counts = dict(cursor.fetchall())
            if not counts.get("BASE TABLE"):
                raise CatalogError("В выбранной копии не обнаружено восстановленных таблиц.")
    except MySQLError as error:
        raise CatalogError("Не удалось открыть отдельную базу восстановления. Проверьте [backup] в config.ini.") from error
    return RestoreResult(settings.database, counts["BASE TABLE"], counts.get("VIEW", 0))
