from dataclasses import dataclass

from catalog import ADMIN, ENGINEER, RESPONSIBLE, CatalogError, _require_section, _text
from database import UserSession, connect


@dataclass(frozen=True)
class Level:
    title: str
    table: str
    alias: str
    key: str
    parent: str
    value: str
    limit: int
    source: str


TERRITORY, BUILDING, FLOOR, ROOM = range(4)
TERRITORIES = "territory AS t"
BUILDINGS = TERRITORIES + " JOIN building AS b ON b.territory_id = t.territory_id"
FLOORS = BUILDINGS + " JOIN floor_level AS f ON f.building_id = b.building_id"
LEVELS = (
    Level("Территория", "territory", "t", "territory_id", "organization_id", "name", 150, TERRITORIES),
    Level("Корпус", "building", "b", "building_id", "territory_id", "name", 150, BUILDINGS),
    Level("Этаж", "floor_level", "f", "floor_id", "building_id", "floor_number", 0, FLOORS),
    Level("Кабинет", "room", "r", "room_id", "floor_id", "room_number", 50, FLOORS + " JOIN room AS r ON r.floor_id = f.floor_id"),
)


@dataclass(frozen=True)
class Node:
    level: int
    node_id: int
    parent_id: int
    organization_id: int
    name: str | int
    note: str | None
    engineer_id: int | None
    engineer_name: str | None


@dataclass(frozen=True)
class Structure:
    organizations: tuple[tuple[int, str], ...]
    nodes: tuple[Node, ...]
    engineers: tuple[tuple[int, str, int], ...]


def editable_levels(session: UserSession) -> tuple[int, ...]:
    return {
        ADMIN: (TERRITORY, BUILDING, FLOOR, ROOM),
        RESPONSIBLE: (TERRITORY, BUILDING),
        ENGINEER: (FLOOR, ROOM),
    }.get(session.role_id, ())


def can_edit(session: UserSession, level: int) -> bool:
    return level in editable_levels(session) or (session.role_id == ENGINEER and level == BUILDING)


def can_assign(session: UserSession) -> bool:
    return session.role_id in (ADMIN, RESPONSIBLE)


def load_structure(session: UserSession) -> Structure:
    with connect() as connection, connection.cursor() as cursor:
        _require_section(cursor, session, "structure")
        org = session.organization_id
        cursor.execute(
            "SELECT organization_id, name FROM organization WHERE (%s IS NULL OR organization_id = %s) ORDER BY name, organization_id",
            (org, org),
        )
        organizations = tuple(cursor.fetchall())
        nodes = []
        for index, level in enumerate(LEVELS):
            alias = level.alias
            source = level.source
            engineer = "NULL, NULL"
            if index == BUILDING:
                source += " LEFT JOIN building_assignment AS a ON a.building_id = b.building_id LEFT JOIN user_account AS u ON u.user_id = a.engineer_id"
                engineer = "a.engineer_id, u.full_name"
            scope = "WHERE (%s IS NULL OR t.organization_id = %s)"
            params = (org, org)
            if session.role_id == ENGINEER:
                if index == TERRITORY:
                    scope += " AND EXISTS (SELECT 1 FROM building_assignment AS ab JOIN building AS bb ON bb.building_id = ab.building_id WHERE bb.territory_id = t.territory_id AND ab.engineer_id = %s)"
                else:
                    scope += " AND EXISTS (SELECT 1 FROM building_assignment AS ab WHERE ab.building_id = b.building_id AND ab.engineer_id = %s)"
                params += (session.user_id,)
            cursor.execute(
                f"SELECT {alias}.{level.key}, {alias}.{level.parent}, t.organization_id, "
                f"{alias}.{level.value}, {alias}.note, {engineer} FROM {source} {scope} "
                f"ORDER BY {alias}.{level.value}, {alias}.{level.key}",
                params,
            )
            nodes.extend(Node(index, *row) for row in cursor.fetchall())
        engineers = ()
        if can_assign(session):
            cursor.execute(
                "SELECT user_id, full_name, organization_id FROM user_account WHERE role_id = %s "
                "AND state_id = 1 AND (%s IS NULL OR organization_id = %s) ORDER BY full_name, user_id",
                (ENGINEER, org, org),
            )
            engineers = tuple(cursor.fetchall())
    return Structure(organizations, tuple(nodes), engineers)


def _check_organization(session: UserSession, org: int):
    if session.organization_id is not None and session.organization_id != org:
        raise CatalogError("Элемент находится в другой организации.")


def _lock_node(cursor, session: UserSession, index: int, node_id: int):
    level = LEVELS[index]
    building_id = "b.building_id" if index >= BUILDING else "NULL"
    cursor.execute(
        f"SELECT t.organization_id, {building_id}, {level.alias}.{level.parent} "
        f"FROM {level.source} WHERE {level.alias}.{level.key} = %s FOR UPDATE",
        (node_id,),
    )
    row = cursor.fetchone()
    if row is None:
        raise CatalogError("Элемент уже удалён. Обновите структуру.")
    org, building, parent = row
    _check_organization(session, org)
    if session.role_id == ENGINEER:
        cursor.execute("SELECT engineer_id FROM building_assignment WHERE building_id = %s FOR UPDATE", (building,))
        if cursor.fetchone() != (session.user_id,):
            raise CatalogError("Корпус больше не назначен вам.")
    return org, parent


def _name(level: Level, value: str):
    if level.table != "floor_level":
        return _text(value, "Наименование или номер", level.limit)
    try:
        number = int(value)
    except ValueError as error:
        raise CatalogError("Номер этажа должен быть целым числом.") from error
    if not -2_147_483_648 <= number <= 2_147_483_647:
        raise CatalogError("Номер этажа выходит за допустимый диапазон.")
    return number


def save_node(session: UserSession, index: int, node_id: int | None, parent_id: int, name: str, note: str):
    if index not in editable_levels(session) and not (node_id is not None and can_edit(session, index)):
        raise CatalogError("Ваша роль не может сохранять элементы этого типа.")
    level = LEVELS[index]
    name = _name(level, name)
    note = _text(note, "Примечание", 255, required=False)
    with connect() as connection, connection.cursor() as cursor:
        _require_section(cursor, session, "structure", write=True)
        current_org = None
        if node_id is not None:
            current_org, current_parent = _lock_node(cursor, session, index, node_id)
            if index == BUILDING and session.role_id == ENGINEER and parent_id != current_parent:
                raise CatalogError("Инженер может редактировать сведения о корпусе. Перенос корпуса выполняет ответственное лицо или администратор.")
        if index == TERRITORY:
            _check_organization(session, parent_id)
            parent_org = parent_id
        elif index == BUILDING and session.role_id == ENGINEER:
            parent_org = current_org
        else:
            parent_org, _ = _lock_node(cursor, session, index - 1, parent_id)
        if current_org is not None and current_org != parent_org:
            raise CatalogError("Перенос элемента в другую организацию недоступен.")
        if node_id is None:
            cursor.execute(
                f"INSERT INTO {level.table} ({level.parent}, {level.value}, note) VALUES (%s, %s, %s)",
                (parent_id, name, note),
            )
            node_id = cursor.lastrowid
        else:
            cursor.execute(
                f"UPDATE {level.table} SET {level.parent} = %s, {level.value} = %s, note = %s WHERE {level.key} = %s",
                (parent_id, name, note, node_id),
            )
        connection.commit()
    return node_id


def delete_node(session: UserSession, index: int, node_id: int):
    if index not in editable_levels(session):
        raise CatalogError("Ваша роль не может удалять элементы этого типа.")
    level = LEVELS[index]
    with connect() as connection, connection.cursor() as cursor:
        _require_section(cursor, session, "structure", write=True)
        _lock_node(cursor, session, index, node_id)
        cursor.execute(f"DELETE FROM {level.table} WHERE {level.key} = %s", (node_id,))
        connection.commit()


def assign_engineer(session: UserSession, building_id: int, engineer_id: int | None):
    if not can_assign(session):
        raise CatalogError("У вашей роли нет права назначать инженеров.")
    with connect() as connection, connection.cursor() as cursor:
        _require_section(cursor, session, "structure", write=True)
        org, _ = _lock_node(cursor, session, BUILDING, building_id)
        if engineer_id is None:
            cursor.execute("DELETE FROM building_assignment WHERE building_id = %s", (building_id,))
        else:
            cursor.execute(
                "SELECT user_id FROM user_account WHERE user_id = %s AND role_id = %s AND state_id = 1 AND organization_id = %s FOR UPDATE",
                (engineer_id, ENGINEER, org),
            )
            if cursor.fetchone() is None:
                raise CatalogError("Выберите активного инженера этой организации.")
            cursor.execute(
                "INSERT INTO building_assignment (building_id, engineer_id) VALUES (%s, %s) ON DUPLICATE KEY UPDATE engineer_id = %s",
                (building_id, engineer_id, engineer_id),
            )
        connection.commit()
