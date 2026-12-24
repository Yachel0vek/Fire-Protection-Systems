from threading import Thread

from kivy.clock import Clock
from kivy.logger import Logger
from mysql.connector import Error as DatabaseError

from catalog import CatalogError
from database import ConfigurationError


def run_background(operation, on_success, on_error):
    def worker():
        try:
            result = operation()
        except (ConfigurationError, CatalogError, DatabaseError) as error:
            Clock.schedule_once(lambda _dt, failure=error: on_error(failure))
        except Exception:
            Logger.exception("Kursovaya: операция завершилась внутренней ошибкой")
            Clock.schedule_once(lambda _dt: on_error(None))
        else:
            Clock.schedule_once(lambda _dt: on_success(result))

    Thread(target=worker, daemon=True).start()


def error_message(error):
    if isinstance(error, (CatalogError, ConfigurationError)):
        return str(error)
    if isinstance(error, DatabaseError):
        return {
            1044: "У приложения нет доступа к выбранной базе MySQL.",
            1045: "MySQL отклонил подключение. Проверьте config.ini.",
            1049: "Учебная база ещё не создана. Проверьте config.ini.",
            1062: "Такой логин уже существует или у организации уже есть ответственное лицо.",
            1142: "Проверьте права пользователя MySQL.",
            1146: "Загрузите схему курсовой в выбранную базу MySQL.",
            1205: "Запись сейчас изменяется. Повторите операцию.",
            1213: "Запись сейчас изменяется. Повторите операцию.",
            1451: "Удаление невозможно: с записью связаны другие данные.",
            1452: "Связанная запись больше недоступна. Обновите список.",
        }.get(error.errno, "MySQL недоступен. Проверьте сервер и повторите попытку.")
    return "Не удалось выполнить операцию. Повторите попытку."
