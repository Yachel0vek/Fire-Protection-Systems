from dataclasses import dataclass

from catalog import CatalogError, _require_section, _text
from database import UserSession, connect


@dataclass(frozen=True)
class Dictionary:
    title: str
    table: str
    key: str
    protected: tuple[int, ...] = ()


DICTIONARIES = (
    Dictionary("Роли", "app_role", "role_id", (1, 2, 3, 4)),
    Dictionary("Состояния учётных записей", "account_state", "state_id", (1, 2)),
    Dictionary("Виды отчётов", "report_type", "report_type_id", (1, 2, 3)),
    Dictionary("Результаты ТО", "maintenance_result", "result_id"),
    Dictionary("Виды работ", "work_type", "work_type_id"),
    Dictionary("Статусы СПЗ", "spz_status", "status_id", (4,)),
    Dictionary("Типы СПЗ", "spz_type", "type_id"),
    Dictionary("Статусы проверок", "inspection_status", "status_id", (1, 2, 3)),
)


@dataclass(frozen=True)
class LookupEntry:
    entry_id: int
    name: str


@dataclass(frozen=True)
class Settings:
    entries: tuple[tuple[LookupEntry, ...], ...]
    default_months: int | None
    warning_days: int | None


def _dictionary(index: int) -> Dictionary:
    if not isinstance(index, int) or not 0 <= index < len(DICTIONARIES):
        raise CatalogError("Выберите справочник.")
    return DICTIONARIES[index]


def load_settings(session: UserSession) -> Settings:
    with connect() as connection, connection.cursor() as cursor:
        _require_section(cursor, session, "settings")
        entries = []
        for item in DICTIONARIES:
            cursor.execute(f"SELECT {item.key}, name FROM {item.table} ORDER BY name, {item.key}")
            entries.append(tuple(LookupEntry(*row) for row in cursor.fetchall()))
        cursor.execute("SELECT name, value, unit FROM term_parameter")
        values = {(name, unit): value for name, value, unit in cursor.fetchall()}
    return Settings(tuple(entries), values.get(("default_maintenance_months", "month")), values.get(("warning_days", "day")))


def save_entry(session: UserSession, index: int, entry_id: int | None, name: str):
    item = _dictionary(index)
    name = _text(name, "Наименование", 150)
    with connect() as connection, connection.cursor() as cursor:
        _require_section(cursor, session, "settings", write=True)
        if entry_id is None:
            cursor.execute(f"INSERT INTO {item.table} (name) VALUES (%s)", (name,))
            entry_id = cursor.lastrowid
        else:
            cursor.execute(f"SELECT {item.key} FROM {item.table} WHERE {item.key} = %s FOR UPDATE", (entry_id,))
            if cursor.fetchone() is None:
                raise CatalogError("Запись уже удалена. Обновите справочник.")
            cursor.execute(f"UPDATE {item.table} SET name = %s WHERE {item.key} = %s", (name, entry_id))
        connection.commit()
    return entry_id


def delete_entry(session: UserSession, index: int, entry_id: int):
    item = _dictionary(index)
    with connect() as connection, connection.cursor() as cursor:
        _require_section(cursor, session, "settings", write=True)
        if entry_id in item.protected:
            raise CatalogError("Эта запись используется правилами приложения. Её можно переименовать.")
        cursor.execute(f"DELETE FROM {item.table} WHERE {item.key} = %s", (entry_id,))
        if cursor.rowcount != 1:
            raise CatalogError("Запись уже удалена. Обновите справочник.")
        connection.commit()


def save_parameters(session: UserSession, months: str, days: str):
    try:
        months_count, days_count = int(months), int(days)
    except ValueError as error:
        raise CatalogError("Введите целые числа для периодичности и порога.") from error
    if not 1 <= months_count <= 2_147_483_647 or not 0 <= days_count <= 2_147_483_647:
        raise CatalogError("Периодичность должна быть больше нуля, порог — от нуля. Максимум — 2147483647.")

    with connect() as connection, connection.cursor() as cursor:
        _require_section(cursor, session, "settings", write=True)
        for key, value, unit in (
            ("default_maintenance_months", months_count, "month"),
            ("warning_days", days_count, "day"),
        ):
            cursor.execute(
                """
                INSERT INTO term_parameter (name, value, unit) VALUES (%s, %s, %s)
                ON DUPLICATE KEY UPDATE value = %s, unit = %s
                """,
                (key, value, unit, value, unit),
            )
        connection.commit()
