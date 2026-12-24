from pathlib import Path
from kivy.app import App
from kivy.lang import Builder
from kivy.properties import BooleanProperty, StringProperty
from kivy.uix.screenmanager import Screen

from auth_service import authenticate, check_connection
from ui_tasks import error_message, run_background
from workspace import WorkspaceScreen


class LoginScreen(Screen):
    busy = BooleanProperty(False)
    connected = BooleanProperty(False)
    message = StringProperty("")
    message_kind = StringProperty("neutral")
    notice = ""

    def check_database(self):
        self.connected = False
        self._run(check_connection, self._connection_ready, "Подключение к MySQL…")

    def submit(self):
        if self.busy or not self.connected:
            return
        login = self.ids.login.text.strip()
        password = self.ids.password.text
        if not login or not password:
            self._show("Введите логин и пароль.", "error")
            return
        if len(login) > 80 or len(password) > 1024:
            self._show("Проверьте длину логина и пароля.", "error")
            return
        self.ids.password.text = ""
        self._run(
            lambda: authenticate(login, password),
            self._login_finished,
            "Проверка учётной записи…",
        )

    def _run(self, operation, on_success, message):
        if self.busy:
            return
        self.busy = True
        self._show(message)

        run_background(
            operation,
            lambda result: self._finish(on_success, result),
            lambda error: self._finish(self._connection_failed, error_message(error)),
        )

    def _finish(self, handler, result):
        self.busy = False
        handler(result)

    def _connection_ready(self, _result):
        self.connected = True
        self._show(self.notice or "Подключено к MySQL", "error" if self.notice else "success")
        self.notice = ""
        self.ids.login.focus = True

    def _connection_failed(self, message):
        self.connected = False
        self._show(message, "error")

    def _login_finished(self, session):
        if session is None:
            self._show("Неверный логин или пароль либо учётная запись заблокирована.", "error")
            self.ids.password.focus = True
            return
        self.ids.login.text = ""
        self._show("Подключено к MySQL", "success")
        App.get_running_app().open_session(session)

    def _show(self, message, kind="neutral"):
        self.message = message
        self.message_kind = kind


class FireSafetyApp(App):
    title = "Учёт противопожарного оборудования"

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.session = None

    def build(self):
        Builder.load_file(str(Path(__file__).with_name("workspace.kv")))
        return Builder.load_file(str(Path(__file__).with_name("entrance.kv")))

    def on_start(self):
        self.root.get_screen("login").check_database()

    def open_session(self, session):
        self.session = session
        self.root.get_screen("session").start_session(session)
        self.root.current = "session"

    def sign_out(self, notice=""):
        self.session = None
        self.root.get_screen("session").end_session()
        self.root.current = "login"
        login = self.root.get_screen("login")
        login.notice = notice
        login.check_database()


if __name__ == "__main__":
    FireSafetyApp().run()
