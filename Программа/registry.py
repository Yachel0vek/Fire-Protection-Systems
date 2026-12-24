from dataclasses import dataclass
from datetime import date, datetime

from catalog import ADMIN, ENGINEER, CatalogError, _require_section, _text
from database import UserSession, connect
from structure import ROOM, Structure, _lock_node, load_structure


WRITTEN_OFF = 4


@dataclass(frozen=True)
class Installation:
    spz_id: int
    inventory: str
    name: str
    room_id: int
    building_id: int
    organization_id: int
    type_id: int
    type_name: str
    status_id: int
    status_name: str
    building_name: str
    floor_number: int
    room_number: str
    manufacturer: str | None
    model: str | None
    serial: str | None
    commissioned: date
    months: int
    last_maintenance: date | None
    due_date: date | None
    days_left: int | None
    term_status: str | None
    note: str | None


@dataclass(frozen=True)
class InstallationForm:
    inventory: str
    name: str
    room_id: int | None
    type_id: int | None
    status_id: int | None
    manufacturer: str
    model: str
    serial: str
    commissioned: str
    months: str
    initial_maintenance: str
    note: str


@dataclass(frozen=True)
class Registry:
    installations: tuple[Installation, ...]
    structure: Structure
    types: tuple[tuple[int, str], ...]
    statuses: tuple[tuple[int, str], ...]
    default_months: int | None


def can_change_registry(session: UserSession) -> bool:
    return session.role_id in (ADMIN, ENGINEER)


def load_registry(session: UserSession) -> Registry:
    with connect() as connection, connection.cursor() as cursor:
        _require_section(cursor, session, "registry")
        cursor.execute(
            """
            SELECT s.spz_id, s.inventory_number, s.name, s.room_id, b.building_id,
                   visible.organization_id, s.type_id, ty.name, s.status_id, st.name,
                   b.name, f.floor_number, r.room_number, m.manufacturer, m.model_name,
                   s.serial_number, s.commissioning_date, s.maintenance_period_months,
                   COALESCE(GREATEST(s.initial_last_maintenance_date, h.last_date),
                            h.last_date, s.initial_last_maintenance_date),
                   d.due_date, d.days_left, d.term_status, s.note
            FROM visible_equipment AS visible
            JOIN fire_system AS s ON s.spz_id = visible.spz_id
            JOIN spz_type AS ty ON ty.type_id = s.type_id
            JOIN spz_status AS st ON st.status_id = s.status_id
            JOIN room AS r ON r.room_id = s.room_id
            JOIN floor_level AS f ON f.floor_id = r.floor_id
            JOIN building AS b ON b.building_id = f.building_id
            LEFT JOIN equipment_model AS m ON m.model_id = s.model_id
            LEFT JOIN maintenance_control AS d ON d.spz_id = s.spz_id
            LEFT JOIN (SELECT spz_id, MAX(performed_date) AS last_date FROM maintenance_record
                JOIN work_type AS wt USING (work_type_id)
                JOIN maintenance_result AS mr USING (result_id)
                WHERE wt.name = 'Плановое ТО' AND mr.name = 'Выполнено'
                GROUP BY spz_id) AS h
                  ON h.spz_id = s.spz_id
            WHERE visible.user_id = %s
            ORDER BY s.inventory_number, s.spz_id
            """,
            (session.user_id,),
        )
        records = tuple(Installation(*row) for row in cursor.fetchall())
        cursor.execute("SELECT type_id, name FROM spz_type ORDER BY name, type_id")
        types = tuple(cursor.fetchall())
        cursor.execute("SELECT status_id, name FROM spz_status ORDER BY name, status_id")
        statuses = tuple(cursor.fetchall())
        cursor.execute("SELECT value FROM term_parameter WHERE name = 'default_maintenance_months' AND unit = 'month'")
        default = cursor.fetchone()
    return Registry(records, load_structure(session), types, statuses, default[0] if default else None)


def _date(value: str, label: str) -> date:
    try:
        parsed = datetime.strptime(value, "%d.%m.%Y").date()
        if parsed.year < 1000 or parsed.strftime("%d.%m.%Y") != value:
            raise ValueError
    except ValueError as error:
        raise CatalogError(f"Укажите «{label}» в формате ДД.ММ.ГГГГ.") from error
    return parsed


def _lock_installation(cursor, session: UserSession, installation_id: int):
    cursor.execute(
        "SELECT room_id, status_id, initial_last_maintenance_date FROM fire_system WHERE spz_id = %s FOR UPDATE",
        (installation_id,),
    )
    row = cursor.fetchone()
    if row is None:
        raise CatalogError("Установка уже удалена. Обновите реестр.")
    _lock_node(cursor, session, ROOM, row[0])
    return row


def save_installation(session: UserSession, installation_id: int | None, form: InstallationForm):
    if not can_change_registry(session):
        raise CatalogError("У вашей роли нет права сохранять карточки СПЗ.")
    inventory = _text(form.inventory, "Инвентарный номер", 50)
    name = _text(form.name, "Наименование", 150)
    manufacturer = _text(form.manufacturer, "Производитель", 150, required=False)
    model = _text(form.model, "Модель", 150, required=False)
    if bool(manufacturer) != bool(model):
        raise CatalogError("Укажите производителя и модель вместе или оставьте оба поля пустыми.")
    serial = _text(form.serial, "Заводской номер", 80, required=False)
    note = _text(form.note, "Примечание", 255, required=False)
    commissioned = _date(form.commissioned.strip(), "Дата ввода в эксплуатацию")
    initial = _date(form.initial_maintenance.strip(), "Исходная дата ТО") if installation_id is None and form.initial_maintenance.strip() else None
    try:
        months = int(form.months)
    except ValueError as error:
        raise CatalogError("Периодичность ТО указывается целым числом месяцев.") from error
    if not 1 <= months <= 2_147_483_647:
        raise CatalogError("Периодичность ТО должна быть положительным числом в диапазоне MySQL INT.")
    if not all((form.room_id, form.type_id, form.status_id)):
        raise CatalogError("Выберите кабинет, тип и статус СПЗ.")

    with connect() as connection, connection.cursor() as cursor:
        _require_section(cursor, session, "registry", write=True)
        initial_date = initial
        existing_status = None
        if installation_id is not None:
            _, existing_status, initial_date = _lock_installation(cursor, session, installation_id)
            cursor.execute("SELECT MIN(performed_date) FROM maintenance_record WHERE spz_id = %s", (installation_id,))
            earliest = cursor.fetchone()[0]
            if earliest is not None and commissioned > earliest:
                raise CatalogError("Дата ввода не может быть позже записи о выполненном ТО.")
        _lock_node(cursor, session, ROOM, form.room_id)
        if (form.status_id == WRITTEN_OFF) != (existing_status == WRITTEN_OFF):
            raise CatalogError("Используйте команду «Списать» с подтверждением.")
        if initial_date is not None and not commissioned <= initial_date <= date.today():
            raise CatalogError("Исходная дата ТО должна быть между датой ввода и текущей датой.")

        model_id = None
        if manufacturer is not None:
            cursor.execute(
                "INSERT INTO equipment_model (manufacturer, model_name) VALUES (%s, %s) "
                "ON DUPLICATE KEY UPDATE model_id = LAST_INSERT_ID(model_id)",
                (manufacturer, model),
            )
            model_id = cursor.lastrowid
        values = (form.room_id, form.type_id, form.status_id, inventory, name, model_id, serial, commissioned, months, note)
        if installation_id is None:
            cursor.execute(
                """
                INSERT INTO fire_system (room_id, type_id, status_id, inventory_number, name, model_id,
                    serial_number, commissioning_date, maintenance_period_months, note, initial_last_maintenance_date)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """, (*values, initial_date),
            )
            installation_id = cursor.lastrowid
        else:
            cursor.execute(
                """
                UPDATE fire_system SET room_id = %s, type_id = %s, status_id = %s, inventory_number = %s,
                    name = %s, model_id = %s, serial_number = %s, commissioning_date = %s,
                    maintenance_period_months = %s, note = %s WHERE spz_id = %s
                """, (*values, installation_id),
            )
        connection.commit()
    return installation_id


def write_off(session: UserSession, installation_id: int):
    if not can_change_registry(session):
        raise CatalogError("У вашей роли нет права списывать СПЗ.")
    with connect() as connection, connection.cursor() as cursor:
        _require_section(cursor, session, "registry", write=True)
        _lock_installation(cursor, session, installation_id)
        cursor.execute("UPDATE fire_system SET status_id = %s WHERE spz_id = %s", (WRITTEN_OFF, installation_id))
        connection.commit()
