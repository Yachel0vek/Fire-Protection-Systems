from collections import Counter
from datetime import date
from functools import partial
from pathlib import Path
from tkinter import Tk, TclError, filedialog

from kivy.app import App
from kivy.core.window import Window
from kivy.factory import Factory
from kivy.metrics import dp
from kivy.properties import BooleanProperty, StringProperty
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.checkbox import CheckBox
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.screenmanager import Screen
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner
from mysql.connector import IntegrityError

from catalog import (
    ADMIN, ENGINEER, INSPECTOR, RESPONSIBLE, SECTIONS, SECTION_KEYS,
    AccountForm, CatalogError, SessionExpired, can_edit_account,
    delete_account, delete_organization, list_accounts, list_organizations,
    save_account, save_organization,
)
from ui_tasks import error_message, run_background
from settings import DICTIONARIES, delete_entry, load_settings, save_entry, save_parameters
from registry import InstallationForm, WRITTEN_OFF, can_change_registry, load_registry, save_installation, write_off
from maintenance import MaintenanceForm, deadline_rows, delete_maintenance, load_deadlines, load_journal, save_maintenance
from inspections import InspectionForm, can_edit_inspections, load_inspections, save_inspection
from reports import MAINTENANCE, OVERDUE, ReportOptions, export_report, load_report_directory
from backup import create_backup, restore_backup, restore_destination
from structure import (
    BUILDING, FLOOR, ROOM, LEVELS, assign_engineer, can_assign, can_edit, delete_node,
    editable_levels, load_structure, save_node,
)


class Choice(Spinner):
    def __init__(self, items, selected=None, **kwargs):
        counts = Counter(name for _, name in items)
        self.options = {
            (name if counts[name] == 1 else f"{name} ({key})"): key
            for key, name in items
        }
        if selected is None and len(self.options) == 1:
            selected = next(iter(self.options.values()))
        text = next((name for name, key in self.options.items() if key == selected), "Выберите значение")
        super().__init__(text=text, values=tuple(self.options), size_hint_y=None, height=dp(40), **kwargs)

    @property
    def key(self):
        return self.options.get(self.text)


class FormDialog(Popup):
    def __init__(self, title, action="Сохранить"):
        content = BoxLayout(orientation="vertical", spacing=dp(8), padding=dp(12), size_hint_y=None)
        content.bind(minimum_height=content.setter("height"))
        self.body = BoxLayout(orientation="vertical", spacing=dp(6), size_hint_y=None)
        self.body.bind(minimum_height=self.body.setter("height"))
        scroll = ScrollView(do_scroll_x=False, size_hint_y=None, bar_width=dp(5))
        scroll.add_widget(self.body)
        self.body.bind(height=lambda _, height: setattr(scroll, "height", min(height, max(dp(90), Window.height - dp(195)))))
        scroll.height = 0
        content.add_widget(scroll)
        self.message = Factory.FormMessage()
        content.add_widget(self.message)
        buttons = BoxLayout(spacing=dp(8), size_hint_y=None, height=dp(40))
        self.cancel = Factory.WorkButton(text="Отмена")
        destructive = action in ("Удалить", "Списать")
        self.submit = Factory.WorkButton(text=action, primary=not destructive, destructive=destructive)
        buttons.add_widget(self.cancel)
        buttons.add_widget(self.submit)
        content.add_widget(buttons)
        super().__init__(title=title, content=content, auto_dismiss=False, size_hint=(None, None))
        self.width = min(dp(530), Window.width - dp(28))
        content.bind(height=lambda _widget, height: setattr(self, "height", height + dp(55)))
        self.height = content.height + dp(55)
        self.cancel.bind(on_release=lambda *_: self.dismiss())

    def field(self, label, widget):
        row = BoxLayout(spacing=dp(12), size_hint_y=None, height=widget.height)
        row.add_widget(Factory.WorkCell(text=label, size_hint_x=0.37))
        row.add_widget(widget)
        self.body.add_widget(row)
        return row

    def set_busy(self, busy):
        self.cancel.disabled = busy
        self.submit.disabled = busy


class WorkspaceScreen(Screen):
    full_name = StringProperty("")
    role_name = StringProperty("")
    section = StringProperty("")
    section_title = StringProperty("")
    message = StringProperty("")
    busy = BooleanProperty(False)

    sections = {
        "organizations": list_organizations, "users": list_accounts, "settings": load_settings,
        "structure": load_structure, "registry": load_registry, "maintenance": load_journal,
        "deadlines": load_deadlines, "inspections": load_inspections, "reports": load_report_directory,
    }

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.session = None
        self.directory = None
        self.settings = None
        self.dictionary_index = 0
        self.structure = None
        self.structure_org = None
        self.collapsed_nodes = set()
        self.registry = None
        self.registry_filters = {}
        self.journal = None
        self.journal_installation = None
        self.deadlines = None
        self.deadlines_org = 0
        self.inspections = None
        self.dialog = None

    def start_session(self, session):
        self.session = session
        self.full_name = session.full_name
        self.role_name = session.role_name
        allowed = SECTION_KEYS.get(session.role_id, ())
        self._render_navigation()
        for key in self.sections:
            if key in allowed:
                self.open_section(key)
                return
        self.section_title = "Главное меню"
        self.message = "Рабочие экраны для этой роли пока в разработке."

    def end_session(self):
        self.session = None
        self.directory = None
        self.settings = None
        self.dictionary_index = 0
        self.structure = None
        self.structure_org = None
        self.collapsed_nodes.clear()
        self.registry = None
        self.registry_filters.clear()
        self.journal = None
        self.journal_installation = None
        self.deadlines = None
        self.deadlines_org = 0
        self.inspections = None
        self.full_name = self.role_name = self.section = self.section_title = self.message = ""
        self.busy = False
        for name in ("navigation", "table_header", "rows", "settings_controls"):
            self.ids[name].clear_widgets()
        if self.dialog is not None:
            self.dialog.dismiss()
            self.dialog = None

    def _render_navigation(self):
        self.ids.navigation.clear_widgets()
        allowed = SECTION_KEYS.get(self.session.role_id, ())
        for key, title in SECTIONS:
            if key in allowed:
                button = Factory.WorkButton(
                    text=title,
                    primary=key == self.section,
                    disabled=key not in self.sections or self.busy,
                )
                button.bind(on_release=partial(self.open_section, key))
                self.ids.navigation.add_widget(button)

    def open_section(self, key, *_args):
        if self.session is None or self.busy or key not in self.sections:
            return
        if key not in SECTION_KEYS.get(self.session.role_id, ()):
            return
        self.section = key
        self.section_title = dict(SECTIONS)[key]
        self.directory = None
        self.settings = None
        self.structure = None
        self.registry = None
        self.inspections = None
        self.ids.settings_controls.clear_widgets()
        self.ids.table_header.clear_widgets()
        self.ids.rows.clear_widgets()
        self.refresh()

    def refresh(self, notice=""):
        if not self.section or self.busy:
            return
        self.message = "Загрузка…"
        loader = self.sections[self.section]
        owner = self.session
        self._run(lambda: loader(owner), lambda result: self._display(result, notice))

    def _run(self, operation, success, dialog=None):
        if self.busy:
            return
        owner = self.session
        self.busy = True
        self._render_navigation()
        if dialog is not None:
            dialog.set_busy(True)

        def finish():
            if self.session is not owner:
                return False
            self.busy = False
            self._render_navigation()
            if dialog is not None:
                dialog.set_busy(False)
            return True

        def on_success(result):
            if finish():
                success(result)

        def on_error(error):
            if not finish():
                return
            if isinstance(error, SessionExpired):
                App.get_running_app().sign_out(str(error))
            elif dialog is not None:
                if self.section == "settings" and isinstance(error, IntegrityError) and error.errno == 1062:
                    dialog.message.text = "В справочнике уже есть запись с таким названием."
                elif self.section == "structure" and isinstance(error, IntegrityError) and error.errno == 1062:
                    dialog.message.text = "В этой ветви уже есть элемент с таким названием или номером."
                elif self.section == "registry" and isinstance(error, IntegrityError) and error.errno == 1062:
                    dialog.message.text = "Установка с таким инвентарным номером уже существует."
                else:
                    dialog.message.text = error_message(error)
            else:
                self.message = error_message(error)

        run_background(operation, on_success, on_error)

    def _display(self, result, notice):
        if self.section == "reports":
            self._display_reports(result, notice)
            return
        if self.section == "inspections":
            self.inspections = result
            self._display_inspections(notice)
            return
        if self.section == "maintenance":
            self.journal = result
            self._display_journal(notice)
            return
        if self.section == "deadlines":
            self.deadlines = result
            self._display_deadlines(notice)
            return
        if self.section == "registry":
            self.registry = result
            self._display_registry(notice)
            return
        if self.section == "structure":
            self.structure = result
            self._display_structure(notice)
            return
        if self.section == "settings":
            self.settings = result
            self._display_settings(notice)
            return
        if self.section == "organizations":
            columns = (("Организация", 1.15), ("Ответственное лицо", 1.0), ("Примечание", 1.0))
            entries = [((row.name, row.responsible_name or "—", row.note or "—"), row, True) for row in result]
        else:
            self.directory = result
            self._display_backup_actions()
            columns = (("ФИО и логин", 1.3), ("Роль", 0.95), ("Организация", 1.05), ("Состояние", 0.8), ("Последний вход", 0.95))
            entries = [
                ((f"{row.full_name}\n{row.login}", row.role_name, row.organization_name or "—", row.state_name,
                  row.last_login_at.strftime("%d.%m.%Y %H:%M") if row.last_login_at else "—"),
                 row, can_edit_account(self.session, row.role_id, row.organization_id))
                for row in result.accounts
            ]
        self._render_table(columns, entries, notice)

    def _render_table(self, columns, entries, notice=""):
        header, rows = self.ids.table_header, self.ids.rows
        header.clear_widgets()
        rows.clear_widgets()
        for title, weight in columns:
            header.add_widget(Factory.WorkCell(text=title, size_hint_x=weight, bold=True))
        action_width = dp(0 if self.section == "deadlines" else 260 if self.section == "structure" and can_assign(self.session) else 166)
        header.add_widget(Label(size_hint_x=None, width=action_width))
        for values, record, editable in entries:
            row = Factory.WorkRow()
            cells = []
            for index, (value, (_, weight)) in enumerate(zip(values, columns)):
                tree_branch = self.section == "structure" and index == 0 and self._has_children(record)
                cell_type = Factory.TreeCell if tree_branch else Factory.WorkCell
                cell = cell_type(text=value, size_hint_x=weight)
                if self.section in ("registry", "deadlines") and index == len(values) - 1 and record.status_id != WRITTEN_OFF:
                    cell.color = {
                        "Просрочено": (0.67, 0.14, 0.18, 1),
                        "Срок приближается": (0.53, 0.33, 0.03, 1),
                        "В норме": (0.05, 0.39, 0.24, 1),
                    }.get(record.term_status, cell.color)
                if tree_branch:
                    cell.bind(on_release=lambda _, item=record: self._toggle_node(item))
                cells.append(cell)
                row.add_widget(cell)

            def fit_row(*_args, row=row, cells=tuple(cells)):
                row.height = max(dp(54), *(cell.texture_size[1] + dp(12) for cell in cells))

            for cell in cells:
                cell.bind(texture_size=fit_row)
            fit_row()
            operations = BoxLayout(spacing=dp(4), size_hint_x=None, width=action_width)
            if editable:
                edit = Factory.RowButton(text="Изменить")
                delete = Factory.RowButton(text="Удалить")
                if self.section == "settings":
                    delete.disabled = record.entry_id in DICTIONARIES[self.dictionary_index].protected
                edit.bind(on_release=lambda _button, item=record: self.edit(item))
                delete.bind(on_release=lambda _button, item=record: self.confirm_delete(item))
                operations.add_widget(edit)
                if self.section != "inspections" and (self.section != "structure" or record.level in editable_levels(self.session)):
                    operations.add_widget(delete)
                if self.section == "registry":
                    delete.text = "Списать"
                    delete.disabled = record.status_id == WRITTEN_OFF
            elif self.section in ("registry", "inspections"):
                read = Factory.RowButton(text="Открыть")
                read.bind(on_release=lambda _, item=record: self.edit(item))
                operations.add_widget(read)
            if self.section == "structure" and record.level == BUILDING and can_assign(self.session):
                assign = Factory.RowButton(text="Назначить")
                assign.bind(on_release=lambda _, item=record: self._assignment_dialog(item))
                operations.add_widget(assign)
            row.add_widget(operations)
            rows.add_widget(row)
        self.message = notice or ("" if entries else "Записей пока нет.")

    def _display_settings(self, notice):
        controls = self.ids.settings_controls
        controls.clear_widgets()
        toolbar = BoxLayout(spacing=dp(10), size_hint_y=None, height=dp(42))
        choice = Choice(tuple((index, item.title) for index, item in enumerate(DICTIONARIES)), self.dictionary_index)
        choice.bind(text=self._choose_dictionary)
        toolbar.add_widget(choice)
        parameters = Factory.WorkButton(text="Параметры ТО", size_hint_x=None, width=dp(142))
        parameters.bind(on_release=self._parameters_dialog)
        toolbar.add_widget(parameters)
        controls.add_widget(toolbar)
        months = self.settings.default_months
        days = self.settings.warning_days
        summary = f"Периодичность по умолчанию: {months if months is not None else '—'} мес.   ·   Порог предупреждения: {days if days is not None else '—'} дн."
        controls.add_widget(Factory.FormMessage(text=summary))
        self._render_dictionary(notice)

    def _choose_dictionary(self, choice, _text):
        if not self.busy and choice.key is not None:
            self.dictionary_index = choice.key
            self._render_dictionary()

    def _render_dictionary(self, notice=""):
        entries = [((row.name,), row, True) for row in self.settings.entries[self.dictionary_index]]
        self._render_table((("Наименование", 1),), entries, notice)

    def _display_structure(self, notice):
        organizations = self.structure.organizations
        available = dict(organizations)
        if self.structure_org not in available:
            self.structure_org = next(iter(available), None)
        controls = self.ids.settings_controls
        controls.clear_widgets()
        if organizations:
            toolbar = BoxLayout(spacing=dp(10), size_hint_y=None, height=dp(42))
            toolbar.add_widget(Factory.WorkCell(text="Организация", size_hint_x=0.24))
            choice = Choice(organizations, self.structure_org, disabled=len(organizations) == 1)
            choice.bind(text=self._choose_organization)
            toolbar.add_widget(choice)
            controls.add_widget(toolbar)
        self._render_structure(notice)

    def _choose_organization(self, choice, _text):
        if not self.busy and choice.key is not None:
            self.structure_org = choice.key
            self._render_structure()

    def _has_children(self, node):
        return (node.level, node.node_id) in self.structure_branches

    def _toggle_node(self, node):
        if self.busy:
            return
        key = (node.level, node.node_id)
        if key in self.collapsed_nodes:
            self.collapsed_nodes.remove(key)
        else:
            self.collapsed_nodes.add(key)
        self._render_structure()

    def _render_structure(self, notice=""):
        children = {}
        for node in self.structure.nodes:
            if node.organization_id == self.structure_org:
                children.setdefault((node.level - 1, node.parent_id), []).append(node)
        self.structure_branches = children

        def walk(level, node_id):
            for node in children.get((level, node_id), ()):
                key = (node.level, node.node_id)
                branch = ("▸ " if key in self.collapsed_nodes else "▾ ") if self._has_children(node) else ""
                title = f"{'  ' * node.level}{branch}{node.name}"
                values = (title, LEVELS[node.level].title, node.engineer_name or "—", node.note or "—")
                yield (values, node, can_edit(self.session, node.level))
                if key not in self.collapsed_nodes:
                    yield from walk(*key)

        entries = list(walk(-1, self.structure_org))
        columns = (("Элемент", 1.3), ("Тип", 0.65), ("Инженер", 1), ("Примечание", 0.95))
        self._render_table(columns, entries, notice or ("В выбранной организации нет доступных элементов." if not entries else ""))

    def can_add(self, section):
        if section == "inspections":
            return can_edit_inspections(self.session)
        if section in ("registry", "maintenance"):
            return can_change_registry(self.session)
        if section in ("deadlines", "reports"):
            return False
        return bool(section and (section != "structure" or editable_levels(self.session)))

    def _display_reports(self, directory, notice):
        controls = self.ids.settings_controls
        controls.clear_widgets()
        organizations = directory.organizations
        own = self.session.organization_id
        if own is None:
            organizations = ((0, "Все доступные организации"), *organizations)
        organization = Choice(organizations, own if own is not None else 0, disabled=own is not None)
        report_type = Choice(directory.types, directory.types[0][0] if directory.types else None)
        start = Factory.Field(hint_text="ДД.ММ.ГГГГ")
        end = Factory.Field(hint_text="ДД.ММ.ГГГГ")
        written_off = CheckBox(size_hint_x=None, width=dp(38), color=(0.05, 0.36, 0.39, 1))

        def add_field(label, widget):
            row = BoxLayout(spacing=dp(10), size_hint_y=None, height=dp(49))
            row.add_widget(Factory.WorkCell(text=label, size_hint_x=0.58))
            row.add_widget(widget)
            controls.add_widget(row)

        add_field("Организация", organization)
        add_field("Вид отчёта", report_type)
        add_field("Начало периода", start)
        add_field("Конец периода", end)
        add_field("Включать списанные СПЗ", written_off)

        def update_fields(*_args):
            start.disabled = end.disabled = report_type.key != MAINTENANCE
            written_off.disabled = report_type.key == OVERDUE

        report_type.bind(text=update_fields)
        update_fields()
        button = Factory.WorkButton(text="Сохранить PDF", primary=True, size_hint_x=None, width=dp(152))
        button.bind(on_release=lambda *_: self._save_report(
            ReportOptions(report_type.key, organization.key or None, start.text, end.text,
                          written_off.active and not written_off.disabled), report_type.text,
        ))
        controls.add_widget(button)
        self.message = notice

    def _choose_pdf_path(self, title):
        return self._choose_file(filedialog.asksaveasfilename, "Сохранить PDF", ".pdf", "Документ PDF", title + ".pdf")

    def _choose_file(self, picker, title, extension, file_type, filename=""):
        window = Tk()
        try:
            window.withdraw()
            window.attributes("-topmost", True)
            return picker(parent=window, title=title, initialfile=filename, defaultextension=extension,
                          filetypes=[(file_type, "*" + extension)])
        finally:
            window.destroy()

    def _display_backup_actions(self):
        controls = self.ids.settings_controls
        controls.clear_widgets()
        if self.session.role_id != ADMIN:
            return
        buttons = BoxLayout(spacing=dp(8), size_hint_y=None, height=dp(42))
        backup = Factory.WorkButton(text="Создать копию БД")
        restore = Factory.WorkButton(text="Восстановить из копии")
        backup.bind(on_release=self._save_backup)
        restore.bind(on_release=self._select_restore)
        buttons.add_widget(backup)
        buttons.add_widget(restore)
        controls.add_widget(buttons)

    def _save_backup(self, _button):
        if self.busy:
            return
        try:
            destination = self._choose_file(filedialog.asksaveasfilename, "Создать копию БД", ".sql", "Копия MySQL",
                                            f"Копия-СПЗ-{date.today():%Y-%m-%d}.sql")
        except TclError:
            self.message = "Не удалось открыть окно сохранения копии."
            return
        if destination:
            path = Path(destination)
            self.message = "Создание резервной копии…"
            self._run(partial(create_backup, self.session, path),
                      lambda _: setattr(self, "message", f"Копия сохранена: {path.name}."))

    def _select_restore(self, _button):
        if self.busy or self.dialog is not None:
            return
        try:
            source = self._choose_file(filedialog.askopenfilename, "Выбрать копию БД", ".sql", "Копия MySQL")
        except TclError:
            self.message = "Не удалось открыть окно выбора копии."
            return
        if source:
            self._run(partial(restore_destination, self.session), lambda name: self._confirm_restore(Path(source), name))

    def _confirm_restore(self, path, database):
        dialog = FormDialog("Восстановление базы", action="Восстановить")
        dialog.body.add_widget(Factory.FormMessage(text=f"Восстановить «{path.name}» в отдельную пустую базу «{database}»?"))
        owner = self.session

        def restore(_button):
            dialog.message.text = "Восстановление…"

            def done(result):
                dialog.dismiss()
                self.message = f"Восстановлено в {result.database}: таблиц {result.tables}, представлений {result.views}."

            self._run(partial(restore_backup, owner, path, database), done, dialog)

        dialog.submit.bind(on_release=restore)
        self._open_dialog(dialog)

    def _save_report(self, options, title):
        if self.busy:
            return
        if options.report_type is None:
            self.message = "Выберите вид отчёта."
            return
        safe_title = "".join("_" if char in '<>:"/\\|?*' else char for char in title).strip(" .") or "Отчёт"
        try:
            destination = self._choose_pdf_path(safe_title)
        except TclError:
            self.message = "Не удалось открыть окно сохранения PDF."
            return
        if not destination:
            return
        path = Path(destination)
        owner = self.session
        self.message = "Формирование PDF…"
        self._run(partial(export_report, owner, options, path),
                  lambda count: setattr(self, "message", f"Сохранено: {path.name}. Записей: {count}."))

    def _display_inspections(self, notice):
        editable = can_edit_inspections(self.session)
        entries = [
            ((row.organization_name, row.building_name or "Вся организация", row.planned.strftime("%d.%m.%Y"),
              row.status, row.inspector_name, row.result or "—"), row, editable)
            for row in self.inspections.inspections
        ]
        columns = (("Организация", 1.1), ("Корпус", 0.95), ("Плановая дата", 0.8),
                   ("Статус", 0.8), ("Инспектор", 1), ("Результат", 1.2))
        self._render_table(columns, entries, notice)

    def _display_journal(self, notice=""):
        controls = self.ids.settings_controls
        controls.clear_widgets()
        items = tuple((r.spz_id, f"{r.inventory} — {r.name}") for r in self.journal.registry.installations)
        if self.journal_installation not in dict(items):
            self.journal_installation = items[0][0] if items else None
        if items:
            choice = Choice(items, self.journal_installation)
            choice.bind(text=self._choose_journal_installation)
            controls.add_widget(choice)
        self._render_journal(notice)

    def _choose_journal_installation(self, choice, _text):
        if not self.busy and choice.key is not None:
            self.journal_installation = choice.key
            self._render_journal()

    def _render_journal(self, notice=""):
        controls = self.ids.settings_controls
        if controls.children and isinstance(controls.children[0], Factory.FormMessage):
            controls.remove_widget(controls.children[0])
        selected = next((r for r in self.journal.registry.installations if r.spz_id == self.journal_installation), None)
        if selected is not None:
            due = selected.due_date.strftime("%d.%m.%Y") if selected.due_date and selected.status_id != WRITTEN_OFF else "—"
            controls.add_widget(Factory.FormMessage(text=f"Следующее ТО: {due}"))
        entries = [
            ((r.performed.strftime("%d.%m.%Y"), r.work, r.result, r.performer, r.note or "—"), r,
             can_change_registry(self.session))
            for r in self.journal.records if r.spz_id == self.journal_installation
        ]
        columns = (("Дата ТО", 0.75), ("Вид работ", 1), ("Результат", 1), ("Исполнитель", 1.15), ("Примечание", 1))
        self._render_table(columns, entries, notice or ("Нет доступных установок." if selected is None else ""))

    def _display_deadlines(self, notice=""):
        controls = self.ids.settings_controls
        controls.clear_widgets()
        if self.session.role_id in (ADMIN, INSPECTOR):
            organizations = ((0, "Все организации"), *self.deadlines.structure.organizations)
            if self.deadlines_org not in dict(organizations):
                self.deadlines_org = 0
            choice = Choice(organizations, self.deadlines_org)
            choice.bind(text=self._choose_deadlines_organization)
            controls.add_widget(choice)
        self._render_deadlines(notice)

    def _choose_deadlines_organization(self, choice, _text):
        if not self.busy and choice.key is not None:
            self.deadlines_org = choice.key
            self._render_deadlines()

    def _render_deadlines(self, notice=""):
        controls = self.ids.settings_controls
        if controls.children and isinstance(controls.children[0], Factory.FormMessage):
            controls.remove_widget(controls.children[0])
        active, overdue = deadline_rows(self.deadlines.installations, self.deadlines_org or None)
        percentage = f"{100 * overdue / len(active) if active else 0:.1f}".replace(".", ",")
        controls.add_widget(Factory.FormMessage(text=f"Просрочено: {overdue} из {len(active)} · {percentage} %"))
        entries = []
        for item in active:
            location = f"{item.building_name}, этаж {item.floor_number}, каб. {item.room_number}"
            due = item.due_date.strftime("%d.%m.%Y") if item.due_date else "—"
            days = str(item.days_left) if item.days_left is not None else "—"
            entries.append(((item.inventory, item.name, location, due, days, item.term_status or "—"), item, False))
        columns = (("Инвентарный №", 0.85), ("Установка", 1.1), ("Размещение", 1.25),
                   ("Следующее ТО", 0.85), ("Дней", 0.48), ("Статус срока", 0.95))
        self._render_table(columns, entries, notice or ("Нет действующих установок." if not active else ""))

    def _display_registry(self, notice=""):
        controls = self.ids.settings_controls
        controls.clear_widgets()
        search_row = BoxLayout(spacing=dp(8), size_hint_y=None, height=dp(45))
        search = Factory.Field(text=self.registry_filters.get("query", ""), hint_text="Инвентарный номер или наименование")
        button = Factory.WorkButton(text="Найти", size_hint_x=None, width=dp(85))

        def find(*_args):
            if not self.busy:
                self.registry_filters["query"] = search.text
                self._render_registry()

        search.bind(on_text_validate=find)
        button.bind(on_release=find)
        search_row.add_widget(search)
        search_row.add_widget(button)
        controls.add_widget(search_row)
        filters = BoxLayout(spacing=dp(8), size_hint_y=None, height=dp(40))
        structure = self.registry.structure
        organization = self.registry_filters.get("organization", 0)
        buildings = tuple((node.node_id, str(node.name)) for node in structure.nodes
                          if node.level == BUILDING and (not organization or node.organization_id == organization))

        def add_filter(key, label, values):
            choices = ((0, label), *values)
            if self.registry_filters.get(key) not in dict(choices):
                self.registry_filters[key] = 0
            choice = Choice(choices, self.registry_filters[key])

            def select(_widget, _text):
                if self.busy or choice.key is None:
                    return
                self.registry_filters[key] = choice.key
                if key == "organization":
                    self.registry_filters["building"] = 0
                    self.registry_filters["query"] = search.text
                    self._display_registry()
                else:
                    find()

            choice.bind(text=select)
            filters.add_widget(choice)

        if self.session.role_id in (ADMIN, INSPECTOR):
            add_filter("organization", "Все организации", structure.organizations)
        add_filter("building", "Все корпуса", buildings)
        add_filter("type", "Все типы СПЗ", self.registry.types)
        add_filter("status", "Все статусы", self.registry.statuses)
        controls.add_widget(filters)
        self._render_registry(notice)

    def _render_registry(self, notice=""):
        filters = self.registry_filters
        query = filters.get("query", "").strip().casefold()
        entries = []
        for item in self.registry.installations:
            if query and query not in item.inventory.casefold() and query not in item.name.casefold():
                continue
            if any(filters.get(key, 0) not in (0, value) for key, value in (
                ("organization", item.organization_id), ("building", item.building_id),
                ("type", item.type_id), ("status", item.status_id),
            )):
                continue
            location = f"{item.building_name}, этаж {item.floor_number}, каб. {item.room_number}"
            due = item.due_date.strftime("%d.%m.%Y") if item.due_date and item.status_id != WRITTEN_OFF else "—"
            entries.append(((f"{item.inventory}\n{item.name}", item.type_name, location, item.status_name, due),
                            item, can_change_registry(self.session)))
        columns = (("Инвентарный № и наименование", 1.25), ("Тип СПЗ", 0.8), ("Размещение", 1.1),
                   ("Статус", 0.7), ("Следующее ТО", 0.8))
        self._render_table(columns, entries, notice or ("Установки по заданным условиям не найдены." if not entries else ""))

    def _open_dialog(self, dialog):
        self.dialog = dialog
        dialog.bind(on_dismiss=lambda *_: setattr(self, "dialog", None))
        dialog.open()

    def edit(self, record=None):
        if self.busy or self.dialog is not None:
            return
        if self.section == "organizations":
            self._organization_dialog(record)
        elif self.section == "users" and self.directory is not None:
            self._account_dialog(record)
        elif self.section == "settings" and self.settings is not None:
            self._lookup_dialog(record)
        elif self.section == "structure" and self.structure is not None and self.structure_org is not None:
            if record is not None or self.can_add("structure"):
                self._node_dialog(record)
        elif self.section == "registry" and self.registry is not None:
            if record is not None or self.can_add("registry"):
                self._installation_dialog(record)
        elif self.section == "maintenance" and self.journal is not None and self.can_add("maintenance"):
            if self.journal_installation is None:
                self.message = "Выберите установку для записи ТО."
            else:
                self._maintenance_dialog(record)
        elif self.section == "inspections" and self.inspections is not None:
            if record is not None or self.can_add("inspections"):
                self._inspection_dialog(record)

    def _inspection_dialog(self, record):
        owner, directory = self.session, self.inspections
        editable = can_edit_inspections(owner)
        dialog = FormDialog("Карточка проверки" if record else "Назначение проверки")

        def field(label, value="", *, multiline=False, read_only=False):
            widget = Factory.Field(text=value or "", readonly=not editable or read_only, multiline=multiline,
                                   height=dp(64 if multiline else 45))
            dialog.field(label, widget)
            return widget

        if not editable:
            field("Организация", record.organization_name)
            field("Корпус", record.building_name or "Вся организация")
            field("Плановая дата", record.planned.strftime("%d.%m.%Y"))
            field("Инспектор", record.inspector_name)
            field("Статус", record.status)
            field("Результат", record.result, multiline=True)
            field("Примечание", record.note, multiline=True)
            dialog.submit.parent.remove_widget(dialog.submit)
            dialog.cancel.text = "Закрыть"
            self._open_dialog(dialog)
            return

        organization = Choice(directory.organizations, record.organization_id if record else None)
        dialog.field("Организация", organization)
        building_host = BoxLayout(size_hint_y=None, height=dp(40))
        dialog.field("Корпус", building_host)

        def select_building(selected=0):
            options = [(0, "Вся организация")]
            options.extend((key, title) for key, title, org in directory.buildings if org == organization.key)
            building_host.clear_widgets()
            building_host.add_widget(Choice(tuple(options), selected, disabled=organization.key is None))

        organization.bind(text=lambda *_: select_building())
        select_building((record.building_id or 0) if record else 0)
        planned = field("Дата (ДД.ММ.ГГГГ)", record.planned.strftime("%d.%m.%Y") if record else "")
        inspector = None
        if owner.role_id == ADMIN:
            options = dict(directory.inspectors)
            if record is not None:
                options.setdefault(record.inspector_id, record.inspector_name)
            inspector = Choice(tuple(options.items()), record.inspector_id if record else None)
            dialog.field("Инспектор", inspector)
        else:
            field("Инспектор", record.inspector_name if record else owner.full_name, read_only=True)
        status = Choice(directory.statuses, record.status_id if record else 1)
        dialog.field("Статус", status)
        result = field("Результат", record.result if record else "", multiline=True)
        note = field("Примечание", record.note if record else "", multiline=True)

        def submit(_button):
            form = InspectionForm(organization.key, building_host.children[0].key or None, inspector.key if inspector else None,
                                  status.key, planned.text, result.text, note.text)
            operation = partial(save_inspection, owner, record.inspection_id if record else None, form)
            self._mutate(dialog, operation, "Проверка сохранена.")

        dialog.submit.bind(on_release=submit)
        self._open_dialog(dialog)

    def _maintenance_dialog(self, record):
        owner = self.session
        spz_id = record.spz_id if record else self.journal_installation
        installation = next(r for r in self.journal.registry.installations if r.spz_id == spz_id)
        dialog = FormDialog("Запись о выполненном ТО")
        dialog.body.add_widget(Factory.FormMessage(text=f"{installation.inventory} — {installation.name}"))
        performed = Factory.Field(text=record.performed.strftime("%d.%m.%Y") if record else "")
        work = Choice(self.journal.work_types, record.work_id if record else None)
        result = Choice(self.journal.results, record.result_id if record else None)
        performer = Factory.Field(text=record.performer if record else owner.full_name)
        note = Factory.Field(text=(record.note or "") if record else "", multiline=True, height=dp(72))
        dialog.field("Дата ТО (ДД.ММ.ГГГГ)", performed)
        dialog.field("Вид работ", work)
        dialog.field("Результат ТО", result)
        dialog.field("Исполнитель", performer)
        dialog.field("Примечание", note)

        def submit(_button):
            form = MaintenanceForm(performed.text, work.key, result.key, performer.text, note.text)
            operation = partial(save_maintenance, owner, spz_id, record.record_id if record else None, form)
            self._mutate(dialog, operation, "Запись ТО сохранена.")

        dialog.submit.bind(on_release=submit)
        self._open_dialog(dialog)

    def _installation_dialog(self, record):
        owner, registry = self.session, self.registry
        writable = can_change_registry(owner)
        dialog = FormDialog("Карточка СПЗ")
        if not writable:
            dialog.submit.parent.remove_widget(dialog.submit)
            dialog.cancel.text = "Закрыть"

        def field(label, value="", *, read_only=False):
            widget = Factory.Field(text=str(value) if value is not None else "", readonly=read_only or not writable)
            dialog.field(label, widget)
            return widget

        nodes = {(node.level, node.node_id): node for node in registry.structure.nodes}
        organizations = dict(registry.structure.organizations)
        locations = []
        for room in (node for node in nodes.values() if node.level == ROOM):
            floor = nodes[FLOOR, room.parent_id]
            building = nodes[BUILDING, floor.parent_id]
            locations.append((room.node_id, f"{organizations[room.organization_id]} / {building.name} / этаж {floor.name} / каб. {room.name}"))
        inventory = field("Инвентарный номер", record.inventory if record else "")
        name = field("Наименование", record.name if record else "")
        equipment_type = Choice(registry.types, record.type_id if record else None, disabled=not writable)
        dialog.field("Тип СПЗ", equipment_type)
        location = Choice(tuple(locations), record.room_id if record else None, disabled=not writable)
        dialog.field("Кабинет", location)
        manufacturer = field("Производитель", record.manufacturer if record else "")
        model = field("Модель", record.model if record else "")
        serial = field("Заводской номер", record.serial if record else "")
        commissioned = field("Дата ввода (ДД.ММ.ГГГГ)", record.commissioned.strftime("%d.%m.%Y") if record else "")
        period = field("Периодичность ТО, мес.", record.months if record else registry.default_months)
        historic = field("Последнее ТО" if record else "Исходная дата ТО",
                         record.last_maintenance.strftime("%d.%m.%Y") if record and record.last_maintenance else "",
                         read_only=record is not None)
        statuses = tuple((key, title) for key, title in registry.statuses
                         if (key == WRITTEN_OFF) == bool(record and record.status_id == WRITTEN_OFF))
        status = Choice(statuses, record.status_id if record else 1, disabled=not writable)
        dialog.field("Статус", status)
        note = field("Примечание", record.note if record else "")
        note.multiline = True

        def submit(_button):
            form = InstallationForm(inventory.text, name.text, location.key, equipment_type.key, status.key,
                                    manufacturer.text, model.text, serial.text, commissioned.text, period.text,
                                    historic.text, note.text)
            operation = partial(save_installation, owner, record.spz_id if record else None, form)
            self._mutate(dialog, operation, "Карточка СПЗ сохранена.")

        if writable:
            dialog.submit.bind(on_release=submit)
        self._open_dialog(dialog)

    def _node_dialog(self, record):
        owner = self.session
        dialog = FormDialog("Элемент структуры")
        levels = (record.level,) if record else editable_levels(owner)
        available_nodes = {
            (n.level, n.node_id): n for n in self.structure.nodes if n.organization_id == self.structure_org
        }
        level = Choice(tuple((index, LEVELS[index].title) for index in levels), levels[0], disabled=record is not None)
        parent_host = BoxLayout(size_hint_y=None, height=dp(40))
        name = Factory.Field(text=str(record.name) if record else "")
        note = Factory.Field(text=(record.note or "") if record else "", multiline=True, height=dp(72))
        dialog.field("Тип элемента", level)
        dialog.field("Вышестоящий элемент", parent_host)
        dialog.field("Наименование или номер", name)
        dialog.field("Примечание", note)

        def path(node):
            parent = available_nodes.get((node.level - 1, node.parent_id))
            return f"{path(parent)} / {node.name}" if parent else str(node.name)

        def select_parent(*_args):
            parent_host.clear_widgets()
            parent_type = level.key - 1
            if parent_type < 0:
                items = ((self.structure_org, dict(self.structure.organizations)[self.structure_org]),)
            else:
                items = tuple((node.node_id, path(node)) for node in available_nodes.values() if node.level == parent_type)
            locked = parent_type < 0 or (record is not None and record.level == BUILDING and owner.role_id == ENGINEER)
            parent_host.add_widget(Choice(items, record.parent_id if record else None, disabled=locked))

        level.bind(text=select_parent)
        select_parent()

        def submit(_button):
            parent = parent_host.children[0].key
            if parent is None:
                dialog.message.text = "Выберите вышестоящий элемент. Если его нет, сначала добавьте его."
                return
            values = (level.key, record.node_id if record else None, parent, name.text, note.text)
            self._mutate(dialog, partial(save_node, owner, *values), "Элемент структуры сохранён.")

        dialog.submit.bind(on_release=submit)
        self._open_dialog(dialog)

    def _assignment_dialog(self, building):
        if self.busy or self.dialog is not None:
            return
        owner = self.session
        dialog = FormDialog("Назначение инженера")
        choices = [(0, "Без назначения")]
        choices.extend((key, name) for key, name, org in self.structure.engineers if org == building.organization_id)
        selected = building.engineer_id if any(key == building.engineer_id for key, _ in choices) else 0
        engineer = Choice(tuple(choices), selected)
        dialog.body.add_widget(Factory.FormMessage(text=f"Корпус: {building.name}"))
        dialog.field("Инженер", engineer)

        def submit(_button):
            operation = partial(assign_engineer, owner, building.node_id, engineer.key or None)
            self._mutate(dialog, operation, "Назначение сохранено.")

        dialog.submit.bind(on_release=submit)
        self._open_dialog(dialog)

    def _lookup_dialog(self, record):
        index, owner = self.dictionary_index, self.session
        dialog = FormDialog(DICTIONARIES[index].title)
        name = Factory.Field(text=record.name if record else "")
        dialog.field("Наименование", name)

        def submit(_button):
            operation = partial(save_entry, owner, index, record.entry_id if record else None, name.text)
            self._mutate(dialog, operation, "Запись справочника сохранена.")

        dialog.submit.bind(on_release=submit)
        self._open_dialog(dialog)

    def _parameters_dialog(self, _button):
        if self.busy or self.dialog is not None or self.settings is None:
            return
        owner = self.session
        dialog = FormDialog("Параметры технического обслуживания")
        months = self.settings.default_months
        days = self.settings.warning_days
        period = Factory.Field(text=str(months) if months is not None else "")
        warning = Factory.Field(text=str(days) if days is not None else "")
        dialog.field("Периодичность, мес.", period)
        dialog.field("Порог предупреждения, дн.", warning)

        def submit(_button):
            operation = partial(save_parameters, owner, period.text, warning.text)
            self._mutate(dialog, operation, "Параметры ТО сохранены.")

        dialog.submit.bind(on_release=submit)
        self._open_dialog(dialog)

    def _organization_dialog(self, record):
        dialog = FormDialog("Организация")
        name = Factory.Field(text=record.name if record else "")
        note = Factory.Field(text=(record.note or "") if record else "", multiline=True, height=dp(72))
        dialog.field("Наименование", name)
        dialog.field("Примечание", note)
        owner = self.session

        def submit(_button):
            values = record.organization_id if record else None, name.text, note.text
            self._mutate(dialog, lambda: save_organization(owner, *values), "Организация сохранена.")

        dialog.submit.bind(on_release=submit)
        self._open_dialog(dialog)

    def _account_dialog(self, account):
        owner, directory = self.session, self.directory
        dialog = FormDialog("Учётная запись")
        login = Factory.Field(text=account.login if account else "")
        name = Factory.Field(text=account.full_name if account else "")
        password = Factory.Field(password=True)
        roles = tuple((key, label) for key, label in directory.roles if can_edit_account(owner, key, owner.organization_id))
        role = Choice(roles, account.role_id if account else None, disabled=owner.role_id != ADMIN)
        state = Choice(directory.states, account.state_id if account else 1)
        organization = Choice(directory.organizations, account.organization_id if account else None, disabled=owner.role_id == RESPONSIBLE)
        controller = Choice(directory.controllers, account.control_org_id if account else None)
        dialog.field("Логин", login)
        dialog.field("ФИО", name)
        dialog.field("Новый пароль" if account else "Пароль", password)
        dialog.field("Роль", role)
        dialog.field("Состояние", state)
        identity_rows = BoxLayout(orientation="vertical", size_hint_y=None, height=0)
        org_row = dialog.field("Организация", organization)
        control_row = dialog.field("Контролирующий орган", controller)
        dialog.body.remove_widget(org_row)
        dialog.body.remove_widget(control_row)
        dialog.body.add_widget(identity_rows)

        def show_identity(*_args):
            identity_rows.clear_widgets()
            row = org_row if role.key in (RESPONSIBLE, ENGINEER) else control_row if role.key == INSPECTOR else None
            if row is not None:
                identity_rows.add_widget(row)
            identity_rows.height = row.height if row is not None else 0

        role.bind(text=show_identity)
        show_identity()

        def submit(_button):
            if role.key is None or state.key is None:
                dialog.message.text = "Выберите роль и состояние учётной записи."
                return
            form = AccountForm(login.text, name.text, password.text, role.key, state.key, organization.key, controller.key)
            password.text = ""
            self._mutate(dialog, lambda: save_account(owner, account.user_id if account else None, form), "Учётная запись сохранена.")

        dialog.submit.bind(on_release=submit)
        self._open_dialog(dialog)

    def confirm_delete(self, record):
        if self.busy or self.dialog is not None:
            return
        owner = self.session
        if self.section == "organizations":
            operation = partial(delete_organization, owner, record.organization_id)
            name = record.name
        elif self.section == "settings":
            operation = partial(delete_entry, owner, self.dictionary_index, record.entry_id)
            name = record.name
        elif self.section == "structure":
            operation = partial(delete_node, owner, record.level, record.node_id)
            name = record.name
        elif self.section == "maintenance":
            operation = partial(delete_maintenance, owner, record.spz_id, record.record_id)
            name = f"ТО от {record.performed.strftime('%d.%m.%Y')}"
        elif self.section == "registry":
            dialog = FormDialog("Подтверждение списания", action="Списать")
            dialog.body.add_widget(Factory.FormMessage(text=f"Списать «{record.name}»? Карточка и история ТО сохранятся."))
            operation = partial(write_off, owner, record.spz_id)
            dialog.submit.bind(on_release=lambda *_: self._mutate(dialog, operation, "Установка списана."))
            self._open_dialog(dialog)
            return
        else:
            operation = partial(delete_account, owner, record.user_id)
            name = record.login
        dialog = FormDialog("Подтверждение удаления", action="Удалить")
        dialog.body.add_widget(Factory.FormMessage(text=f"Удалить «{name}»?"))
        dialog.submit.bind(on_release=lambda *_: self._mutate(dialog, operation, "Запись удалена."))
        self._open_dialog(dialog)

    def _mutate(self, dialog, operation, notice):
        dialog.message.text = "Сохранение…"

        def done(_result):
            dialog.dismiss()
            self.refresh(notice)

        self._run(operation, done, dialog)
