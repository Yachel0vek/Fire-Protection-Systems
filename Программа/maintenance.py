from dataclasses import dataclass
from datetime import date

from catalog import CatalogError, _require_section, _text
from database import UserSession, connect
from registry import Installation, Registry, WRITTEN_OFF, _date, _lock_installation, can_change_registry, load_registry


@dataclass(frozen=True)
class MaintenanceRecord:
    record_id: int
    spz_id: int
    performed: date
    work_id: int
    work: str
    result_id: int
    result: str
    performer: str
    note: str | None


@dataclass(frozen=True)
class Journal:
    registry: Registry
    records: tuple[MaintenanceRecord, ...]
    work_types: tuple[tuple[int, str], ...]
    results: tuple[tuple[int, str], ...]


@dataclass(frozen=True)
class MaintenanceForm:
    performed: str
    work_id: int | None
    result_id: int | None
    performer: str
    note: str


def load_journal(session: UserSession) -> Journal:
    registry = load_registry(session)
    with connect() as connection, connection.cursor() as cursor:
        _require_section(cursor, session, "maintenance")
        cursor.execute(
            """
            SELECT m.record_id, m.spz_id, m.performed_date, m.work_type_id, w.name,
                   m.result_id, res.name, m.performer_name, m.note
            FROM visible_equipment AS visible
            JOIN maintenance_record AS m ON m.spz_id = visible.spz_id
            JOIN work_type AS w ON w.work_type_id = m.work_type_id
            JOIN maintenance_result AS res ON res.result_id = m.result_id
            WHERE visible.user_id = %s
            ORDER BY m.performed_date DESC, m.record_id DESC
            """,
            (session.user_id,),
        )
        records = tuple(MaintenanceRecord(*row) for row in cursor.fetchall())
        cursor.execute("SELECT work_type_id, name FROM work_type ORDER BY name, work_type_id")
        work_types = tuple(cursor.fetchall())
        cursor.execute("SELECT result_id, name FROM maintenance_result ORDER BY name, result_id")
        results = tuple(cursor.fetchall())
    return Journal(registry, records, work_types, results)


def _require_edit(cursor, session: UserSession, spz_id: int):
    if not can_change_registry(session):
        raise CatalogError("У вашей роли нет права изменять журнал ТО.")
    _require_section(cursor, session, "maintenance", write=True)
    _lock_installation(cursor, session, spz_id)


def _lock_record(cursor, spz_id: int, record_id: int):
    cursor.execute(
        "SELECT record_id FROM maintenance_record WHERE record_id = %s AND spz_id = %s FOR UPDATE",
        (record_id, spz_id),
    )
    if cursor.fetchone() is None:
        raise CatalogError("Запись ТО недоступна для выбранной установки. Обновите журнал.")


def save_maintenance(session: UserSession, spz_id: int, record_id: int | None, form: MaintenanceForm):
    performed = _date(form.performed.strip(), "Дата выполнения ТО")
    performer = _text(form.performer, "Исполнитель", 150)
    note = _text(form.note, "Примечание", 255, required=False)
    if not form.work_id or not form.result_id:
        raise CatalogError("Выберите вид работ и результат ТО.")
    values = (performed, form.work_id, form.result_id, performer, note)
    with connect() as connection, connection.cursor() as cursor:
        _require_edit(cursor, session, spz_id)
        cursor.execute("SELECT commissioning_date, CURRENT_DATE FROM fire_system WHERE spz_id = %s", (spz_id,))
        commissioned, today = cursor.fetchone()
        if not commissioned <= performed <= today:
            raise CatalogError("Дата ТО должна быть между датой ввода в эксплуатацию и текущей датой.")
        if record_id is None:
            cursor.execute(
                "INSERT INTO maintenance_record (performed_date, work_type_id, result_id, performer_name, note, spz_id) "
                "VALUES (%s, %s, %s, %s, %s, %s)", (*values, spz_id),
            )
            record_id = cursor.lastrowid
        else:
            _lock_record(cursor, spz_id, record_id)
            cursor.execute(
                "UPDATE maintenance_record SET performed_date = %s, work_type_id = %s, result_id = %s, "
                "performer_name = %s, note = %s WHERE record_id = %s", (*values, record_id),
            )
        connection.commit()
    return record_id


def delete_maintenance(session: UserSession, spz_id: int, record_id: int):
    with connect() as connection, connection.cursor() as cursor:
        _require_edit(cursor, session, spz_id)
        _lock_record(cursor, spz_id, record_id)
        cursor.execute("DELETE FROM maintenance_record WHERE record_id = %s", (record_id,))
        connection.commit()


def load_deadlines(session: UserSession) -> Registry:
    with connect() as connection, connection.cursor() as cursor:
        _require_section(cursor, session, "deadlines")
    return load_registry(session)


def deadline_rows(installations: tuple[Installation, ...], organization_id: int | None = None):
    active = tuple(
        item for item in installations
        if item.status_id != WRITTEN_OFF and (organization_id is None or item.organization_id == organization_id)
    )
    overdue = sum(item.days_left is not None and item.days_left < 0 for item in active)
    return sorted(active, key=lambda item: (item.due_date is None, item.due_date, item.inventory)), overdue
