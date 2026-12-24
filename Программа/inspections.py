from dataclasses import dataclass
from datetime import date

from catalog import ADMIN, INSPECTOR, CatalogError, _require_section, _text
from database import UserSession, connect
from registry import _date
from structure import BUILDING, _lock_node


@dataclass(frozen=True)
class Inspection:
    inspection_id: int
    organization_id: int
    organization_name: str
    building_id: int | None
    building_name: str | None
    inspector_id: int
    inspector_name: str
    status_id: int
    status: str
    planned: date
    result: str | None
    note: str | None


@dataclass(frozen=True)
class InspectionForm:
    organization_id: int | None
    building_id: int | None
    inspector_id: int | None
    status_id: int | None
    planned: str
    result: str
    note: str


@dataclass(frozen=True)
class InspectionDirectory:
    inspections: tuple[Inspection, ...]
    organizations: tuple[tuple[int, str], ...]
    buildings: tuple[tuple[int, str, int], ...]
    inspectors: tuple[tuple[int, str], ...]
    statuses: tuple[tuple[int, str], ...]


def can_edit_inspections(session: UserSession | None) -> bool:
    return session is not None and session.role_id in (ADMIN, INSPECTOR)


def load_inspections(session: UserSession) -> InspectionDirectory:
    with connect() as connection, connection.cursor() as cursor:
        _require_section(cursor, session, "inspections")
        scope = (session.organization_id, session.organization_id)
        cursor.execute(
            """
            SELECT i.inspection_id, o.organization_id, o.name, b.building_id, b.name,
                   u.user_id, u.full_name, s.status_id, s.name, i.planned_date, i.result, i.note
            FROM inspection AS i
            JOIN organization AS o ON o.organization_id = i.organization_id
            LEFT JOIN building AS b ON b.building_id = i.building_id
            JOIN user_account AS u ON u.user_id = i.inspector_id
            JOIN inspection_status AS s ON s.status_id = i.status_id
            WHERE (%s IS NULL OR i.organization_id = %s)
            ORDER BY i.planned_date DESC, i.inspection_id DESC
            """, scope,
        )
        records = tuple(Inspection(*row) for row in cursor.fetchall())
        organizations = buildings = statuses = inspectors = ()
        if can_edit_inspections(session):
            cursor.execute("SELECT organization_id, name FROM organization ORDER BY name, organization_id")
            organizations = tuple(cursor.fetchall())
            cursor.execute(
                "SELECT b.building_id, CONCAT(t.name, ' / ', b.name), t.organization_id "
                "FROM building AS b JOIN territory AS t ON t.territory_id = b.territory_id "
                "ORDER BY t.name, b.name, b.building_id"
            )
            buildings = tuple(cursor.fetchall())
            cursor.execute("SELECT status_id, name FROM inspection_status ORDER BY status_id")
            statuses = tuple(cursor.fetchall())
            if session.role_id == ADMIN:
                cursor.execute(
                    "SELECT user_id, full_name FROM user_account WHERE role_id = %s AND state_id = 1 "
                    "ORDER BY full_name, user_id", (INSPECTOR,),
                )
                inspectors = tuple(cursor.fetchall())
    return InspectionDirectory(records, organizations, buildings, inspectors, statuses)


def save_inspection(session: UserSession, inspection_id: int | None, form: InspectionForm):
    if not can_edit_inspections(session):
        raise CatalogError("У вашей роли нет права изменять проверки.")
    if not form.organization_id or not form.status_id:
        raise CatalogError("Выберите организацию и статус проверки.")
    planned = _date(form.planned.strip(), "Плановая дата проверки")
    result = _text(form.result, "Результат", 500, required=False)
    note = _text(form.note, "Примечание", 255, required=False)
    if form.status_id == 2 and not result:
        raise CatalogError("Укажите результат проведённой проверки.")

    with connect() as connection, connection.cursor() as cursor:
        _require_section(cursor, session, "inspections", write=True)
        previous = None
        if inspection_id is not None:
            cursor.execute("SELECT inspector_id FROM inspection WHERE inspection_id = %s FOR UPDATE", (inspection_id,))
            row = cursor.fetchone()
            if row is None:
                raise CatalogError("Запись проверки недоступна. Обновите список.")
            previous = row[0]
        if form.building_id is not None:
            organization_id, _ = _lock_node(cursor, session, BUILDING, form.building_id)
            if organization_id != form.organization_id:
                raise CatalogError("Выбранный корпус находится в другой организации.")

        inspector = form.inspector_id
        if session.role_id == INSPECTOR:
            inspector = previous if previous is not None else session.user_id
            if form.inspector_id is not None and form.inspector_id != inspector:
                raise CatalogError("Изменить назначенного инспектора может администратор.")
        if inspector is None:
            raise CatalogError("Выберите инспектора.")
        if inspector != previous:
            cursor.execute(
                "SELECT user_id FROM user_account WHERE user_id = %s AND role_id = %s AND state_id = 1 FOR UPDATE",
                (inspector, INSPECTOR),
            )
            if cursor.fetchone() is None:
                raise CatalogError("Выберите активную учётную запись инспектора.")

        values = (form.organization_id, form.building_id, inspector, form.status_id, planned, result, note)
        if inspection_id is None:
            cursor.execute(
                "INSERT INTO inspection (organization_id, building_id, inspector_id, status_id, planned_date, result, note) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)", values,
            )
            inspection_id = cursor.lastrowid
        else:
            cursor.execute(
                "UPDATE inspection SET organization_id = %s, building_id = %s, inspector_id = %s, "
                "status_id = %s, planned_date = %s, result = %s, note = %s WHERE inspection_id = %s",
                (*values, inspection_id),
            )
        connection.commit()
    return inspection_id
