from dataclasses import dataclass
from datetime import datetime

from database import UserSession, connect, hash_password


ADMIN, INSPECTOR, RESPONSIBLE, ENGINEER = 1, 2, 3, 4

SECTIONS = (
    ("registry", "Реестр СПЗ"),
    ("structure", "Структура"),
    ("maintenance", "Обслуживание"),
    ("deadlines", "Контроль сроков"),
    ("inspections", "Проверки"),
    ("reports", "Отчёты"),
    ("organizations", "Организации"),
    ("settings", "Настройки"),
    ("users", "Пользователи"),
)

SECTION_KEYS = {
    ADMIN: frozenset(key for key, _ in SECTIONS),
    INSPECTOR: frozenset(key for key, _ in SECTIONS if key != "settings"),
    RESPONSIBLE: frozenset(("registry", "structure", "maintenance", "deadlines", "inspections", "reports", "users")),
    ENGINEER: frozenset(("registry", "structure", "maintenance", "deadlines")),
}


class CatalogError(Exception):
    pass


class SessionExpired(CatalogError):
    pass


@dataclass(frozen=True)
class Organization:
    organization_id: int
    name: str
    note: str | None
    responsible_name: str | None


@dataclass(frozen=True)
class Account:
    user_id: int
    login: str
    full_name: str
    role_id: int
    role_name: str
    organization_id: int | None
    organization_name: str | None
    control_org_id: int | None
    state_id: int
    state_name: str
    last_login_at: datetime | None


@dataclass(frozen=True)
class AccountForm:
    login: str
    full_name: str
    password: str
    role_id: int
    state_id: int
    organization_id: int | None
    control_org_id: int | None


@dataclass(frozen=True)
class Directory:
    accounts: tuple[Account, ...]
    roles: tuple[tuple[int, str], ...]
    states: tuple[tuple[int, str], ...]
    organizations: tuple[tuple[int, str], ...]
    controllers: tuple[tuple[int, str], ...]


def can_edit_account(session: UserSession, role_id: int, organization_id: int | None) -> bool:
    return (
        session.role_id == ADMIN
        or (session.role_id == INSPECTOR and role_id == RESPONSIBLE)
        or (
            session.role_id == RESPONSIBLE
            and role_id == ENGINEER
            and organization_id == session.organization_id
        )
    )


def _require_section(cursor, session: UserSession, section: str, *, write: bool = False):
    if section not in SECTION_KEYS.get(session.role_id, ()):
        raise CatalogError("У вашей роли нет доступа к этому разделу.")
    lock = " FOR UPDATE" if write else ""
    cursor.execute(
        "SELECT role_id, organization_id, control_org_id FROM user_account "
        "WHERE user_id = %s AND state_id = 1" + lock,
        (session.user_id,),
    )
    row = cursor.fetchone()
    if row is None or row[:2] != (session.role_id, session.organization_id):
        raise SessionExpired("Права учётной записи изменились. Войдите снова.")
    return row[2]


def _text(value: str, label: str, limit: int, *, required: bool = True) -> str | None:
    value = value.strip()
    if (required and not value) or len(value) > limit:
        if required:
            raise CatalogError(f"Поле «{label}» должно содержать от 1 до {limit} символов.")
        raise CatalogError(f"Поле «{label}» должно содержать не более {limit} символов.")
    return value or None


def list_organizations(session: UserSession) -> tuple[Organization, ...]:
    with connect() as connection, connection.cursor() as cursor:
        _require_section(cursor, session, "organizations")
        cursor.execute(
            """
            SELECT o.organization_id, o.name, o.note, u.full_name
            FROM organization AS o
            LEFT JOIN user_account AS u ON u.responsible_organization_id = o.organization_id
            ORDER BY o.name, o.organization_id
            """
        )
        return tuple(Organization(*row) for row in cursor.fetchall())


def save_organization(session: UserSession, organization_id: int | None, name: str, note: str):
    name = _text(name, "Наименование", 200)
    note = _text(note, "Примечание", 255, required=False)
    with connect() as connection, connection.cursor() as cursor:
        control_org_id = _require_section(cursor, session, "organizations", write=True)
        if organization_id is None:
            if control_org_id is None:
                cursor.execute("SELECT control_org_id FROM control_org ORDER BY control_org_id LIMIT 1")
                row = cursor.fetchone()
                if row is None:
                    raise CatalogError("В базе отсутствует контролирующая организация.")
                control_org_id = row[0]
            cursor.execute(
                "INSERT INTO organization (control_org_id, name, note) VALUES (%s, %s, %s)",
                (control_org_id, name, note),
            )
            organization_id = cursor.lastrowid
        else:
            cursor.execute("SELECT organization_id FROM organization WHERE organization_id = %s FOR UPDATE", (organization_id,))
            if cursor.fetchone() is None:
                raise CatalogError("Организация уже удалена. Обновите список.")
            cursor.execute("UPDATE organization SET name = %s, note = %s WHERE organization_id = %s", (name, note, organization_id))
        connection.commit()
    return organization_id


def delete_organization(session: UserSession, organization_id: int):
    with connect() as connection, connection.cursor() as cursor:
        _require_section(cursor, session, "organizations", write=True)
        cursor.execute("DELETE FROM organization WHERE organization_id = %s", (organization_id,))
        if cursor.rowcount != 1:
            raise CatalogError("Организация уже удалена. Обновите список.")
        connection.commit()


def list_accounts(session: UserSession) -> Directory:
    with connect() as connection, connection.cursor() as cursor:
        _require_section(cursor, session, "users")
        condition, params = {
            ADMIN: ("", ()),
            INSPECTOR: (" WHERE u.role_id IN (%s, %s)", (RESPONSIBLE, ENGINEER)),
            RESPONSIBLE: (" WHERE u.role_id = %s AND u.organization_id = %s", (ENGINEER, session.organization_id)),
        }[session.role_id]
        cursor.execute(
            """
            SELECT u.user_id, u.login, u.full_name, u.role_id, r.name,
                   u.organization_id, COALESCE(o.name, c.name), u.control_org_id,
                   u.state_id, s.name, u.last_login_at
            FROM user_account AS u JOIN app_role AS r ON r.role_id = u.role_id
            JOIN account_state AS s ON s.state_id = u.state_id
            LEFT JOIN organization AS o ON o.organization_id = u.organization_id
            LEFT JOIN control_org AS c ON c.control_org_id = u.control_org_id
            """ + condition + " ORDER BY u.full_name, u.login", params,
        )
        accounts = tuple(Account(*row) for row in cursor.fetchall())
        cursor.execute("SELECT role_id, name FROM app_role ORDER BY role_id")
        roles = tuple(row for row in cursor.fetchall() if row[0] in SECTION_KEYS)
        cursor.execute("SELECT state_id, name FROM account_state ORDER BY state_id")
        states = tuple(cursor.fetchall())
        if session.role_id == RESPONSIBLE:
            cursor.execute("SELECT organization_id, name FROM organization WHERE organization_id = %s", (session.organization_id,))
        else:
            cursor.execute("SELECT organization_id, name FROM organization ORDER BY name, organization_id")
        organizations = tuple(cursor.fetchall())
        controllers = ()
        if session.role_id == ADMIN:
            cursor.execute("SELECT control_org_id, name FROM control_org ORDER BY name, control_org_id")
            controllers = tuple(cursor.fetchall())
        return Directory(accounts, roles, states, organizations, controllers)


def _editable_target(cursor, session: UserSession, user_id: int):
    cursor.execute(
        "SELECT role_id, organization_id, control_org_id FROM user_account WHERE user_id = %s FOR UPDATE",
        (user_id,),
    )
    target = cursor.fetchone()
    if target is None or not can_edit_account(session, target[0], target[1]):
        raise CatalogError("Учётная запись недоступна для изменения.")
    return target


def save_account(session: UserSession, user_id: int | None, form: AccountForm):
    login = _text(form.login, "Логин", 80)
    full_name = _text(form.full_name, "ФИО", 150)
    if len(form.password) > 1024 or (user_id is None and not form.password):
        raise CatalogError("Укажите пароль длиной до 1024 символов.")
    if form.role_id not in SECTION_KEYS or not can_edit_account(session, form.role_id, form.organization_id):
        raise CatalogError("Нельзя назначить выбранную роль или организацию.")
    organization_id = form.organization_id if form.role_id in (RESPONSIBLE, ENGINEER) else None
    control_org_id = form.control_org_id if form.role_id == INSPECTOR else None
    if form.role_id in (RESPONSIBLE, ENGINEER) and organization_id is None:
        raise CatalogError("Выберите организацию.")
    if form.role_id == INSPECTOR and control_org_id is None:
        raise CatalogError("Выберите контролирующую организацию.")
    password_hash = hash_password(form.password) if form.password else None
    fields = (login, full_name, form.role_id, form.state_id, organization_id, control_org_id, password_hash)
    with connect() as connection, connection.cursor() as cursor:
        _require_section(cursor, session, "users", write=True)
        if user_id is None:
            cursor.execute(
                """
                INSERT INTO user_account (login, full_name, role_id, state_id, organization_id, control_org_id, password_hash)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """, fields,
            )
            user_id = cursor.lastrowid
        else:
            old_role, old_org, old_control_org = _editable_target(cursor, session, user_id)
            if old_role == ENGINEER and (form.role_id, organization_id) != (old_role, old_org):
                cursor.execute("SELECT 1 FROM building_assignment WHERE engineer_id = %s LIMIT 1", (user_id,))
                if cursor.fetchone() is not None:
                    raise CatalogError("Сначала снимите назначения инженера на корпуса.")
            if old_role == INSPECTOR and (form.role_id, control_org_id) != (old_role, old_control_org):
                cursor.execute("SELECT 1 FROM inspection WHERE inspector_id = %s LIMIT 1", (user_id,))
                if cursor.fetchone() is not None:
                    raise CatalogError("Нельзя изменить роль или принадлежность инспектора, пока к нему привязаны проверки.")
            cursor.execute(
                """
                UPDATE user_account SET login = %s, full_name = %s, role_id = %s, state_id = %s,
                    organization_id = %s, control_org_id = %s, password_hash = COALESCE(%s, password_hash)
                WHERE user_id = %s
                """, (*fields, user_id),
            )
        connection.commit()
    return user_id


def delete_account(session: UserSession, user_id: int):
    with connect() as connection, connection.cursor() as cursor:
        _require_section(cursor, session, "users", write=True)
        _editable_target(cursor, session, user_id)
        cursor.execute("DELETE FROM user_account WHERE user_id = %s", (user_id,))
        connection.commit()
