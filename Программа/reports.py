import os
from dataclasses import dataclass
from datetime import date
from html import escape
from pathlib import Path
from tempfile import NamedTemporaryFile

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont, TTFError
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle

from catalog import CatalogError, _require_section
from database import UserSession, connect
from maintenance import deadline_rows, load_journal
from registry import WRITTEN_OFF, _date, load_registry


EQUIPMENT, MAINTENANCE, OVERDUE = 1, 2, 3


@dataclass(frozen=True)
class ReportOptions:
    report_type: int | None
    organization_id: int | None
    start: str = ""
    end: str = ""
    include_written_off: bool = False


@dataclass(frozen=True)
class ReportDirectory:
    types: tuple[tuple[int, str], ...]
    organizations: tuple[tuple[int, str], ...]


@dataclass(frozen=True)
class Report:
    title: str
    scope: str
    period: str
    columns: tuple[tuple[str, int], ...]
    rows: tuple[tuple[str, ...], ...]
    generated: date


def load_report_directory(session: UserSession) -> ReportDirectory:
    with connect() as connection, connection.cursor() as cursor:
        _require_section(cursor, session, "reports")
        cursor.execute("SELECT report_type_id, name FROM report_type WHERE report_type_id IN (%s, %s, %s) ORDER BY report_type_id",
                       (EQUIPMENT, MAINTENANCE, OVERDUE))
        types = tuple(cursor.fetchall())
        org = session.organization_id
        cursor.execute("SELECT organization_id, name FROM organization WHERE (%s IS NULL OR organization_id = %s) ORDER BY name, organization_id",
                       (org, org))
        return ReportDirectory(types, tuple(cursor.fetchall()))


def _fmt(value: date | None) -> str:
    return value.strftime("%d.%m.%Y") if value else "-"


def prepare_report(session: UserSession, options: ReportOptions) -> Report:
    directory = load_report_directory(session)
    names = dict(directory.organizations)
    titles = dict(directory.types)
    key = options.report_type
    if key not in titles:
        raise CatalogError("Выберите вид отчёта.")
    org = options.organization_id or session.organization_id
    if org is not None and org not in names:
        raise CatalogError("Организация недоступна для отчёта.")

    period = ""
    if key == MAINTENANCE:
        start = _date(options.start.strip(), "Начало периода")
        end = _date(options.end.strip(), "Конец периода")
        if end < start:
            raise CatalogError("Конец периода не может быть раньше начала.")
        period = f"Период: {_fmt(start)} - {_fmt(end)} включительно"
        journal = load_journal(session)
        registry = journal.registry
    else:
        registry = load_registry(session)

    scoped = tuple(item for item in registry.installations if org is None or item.organization_id == org)
    selected = {item.spz_id: item for item in scoped if options.include_written_off or item.status_id != WRITTEN_OFF}

    def location(item):
        return f"{item.building_name}, этаж {item.floor_number}, каб. {item.room_number}"

    if key == EQUIPMENT:
        columns = (("Инв. номер", 74), ("Наименование и тип СПЗ", 173), ("Организация", 105),
                   ("Размещение", 133), ("Производитель и модель", 107), ("Статус СПЗ", 83), ("Следующее ТО", 85))
        rows = tuple((r.inventory, f"{r.name}\n{r.type_name}", names[r.organization_id], location(r),
                      f"{r.manufacturer}\n{r.model}" if r.manufacturer else "-", r.status_name,
                      _fmt(r.due_date) if r.status_id != WRITTEN_OFF else "-") for r in selected.values())
    elif key == MAINTENANCE:
        columns = (("Дата ТО", 68), ("Инв. номер и СПЗ", 136), ("Организация", 108), ("Вид работ", 112),
                   ("Результат и примечание", 211), ("Исполнитель", 125))
        rows = tuple((r.performed.strftime("%d.%m.%Y"), f"{item.inventory}\n{item.name}", names[item.organization_id],
                      r.work, f"{r.result}\n{r.note}" if r.note else r.result, r.performer)
                     for r in journal.records if start <= r.performed <= end
                     and (item := selected.get(r.spz_id)) is not None)
    else:
        columns = (("Инв. номер", 84), ("Наименование СПЗ", 175), ("Организация", 134),
                   ("Размещение", 164), ("Следующее ТО", 107), ("Дней просрочки", 96))
        active, _ = deadline_rows(scoped)
        rows = tuple((r.inventory, r.name, names[r.organization_id], location(r), _fmt(r.due_date), str(-r.days_left))
                     for r in active if r.days_left is not None and r.days_left < 0)

    return Report(titles[key], names[org] if org is not None else "Все доступные организации", period, columns, rows, date.today())


def _font_names() -> tuple[str, str]:
    regular, bold = "KursovayaArial", "KursovayaArialBold"
    if bold not in pdfmetrics.getRegisteredFontNames():
        directory = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        try:
            pdfmetrics.registerFont(TTFont(regular, str(directory / "arial.ttf")))
            pdfmetrics.registerFont(TTFont(bold, str(directory / "arialbd.ttf")))
        except (OSError, TTFError) as error:
            raise CatalogError("Для PDF нужен системный шрифт Arial с кириллицей.") from error
    return regular, bold


def _render_pdf(report: Report, destination):
    regular, bold = _font_names()
    ink = colors.HexColor("#183039")
    muted = colors.HexColor("#45616A")
    header = colors.HexColor("#14565C")
    cell = ParagraphStyle("Cell", fontName=regular, fontSize=9, leading=12, textColor=ink, alignment=TA_LEFT)
    heading = ParagraphStyle("Column", parent=cell, fontName=bold, textColor=colors.white)
    title = ParagraphStyle("Title", parent=cell, fontName=bold, fontSize=22, leading=26, spaceAfter=9)
    meta = ParagraphStyle("Meta", parent=cell, fontSize=10, leading=14, textColor=muted)

    def paragraph(text, style=cell):
        return Paragraph(escape(text).replace("\n", "<br/>"), style)

    pdf = SimpleDocTemplate(destination, pagesize=landscape(A4), leftMargin=30, rightMargin=30,
                            topMargin=31, bottomMargin=38, title=report.title, author="Учёт противопожарного оборудования")
    content = [paragraph(report.title, title), paragraph(f"Организация: {report.scope}", meta)]
    if report.period:
        content.append(paragraph(report.period, meta))
    content += [paragraph(f"Дата формирования: {_fmt(report.generated)}    |    Записей: {len(report.rows)}", meta), Spacer(1, 14)]
    if report.rows:
        data = [[paragraph(label, heading) for label, _ in report.columns]]
        data.extend([paragraph(value) for value in row] for row in report.rows)
        table = LongTable(data, colWidths=[width for _, width in report.columns], repeatRows=1, hAlign="LEFT")
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), header),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), (colors.white, colors.HexColor("#EFF5F5"))),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ("LINEBELOW", (0, 0), (-1, 0), 0.5, header),
        ]))
        content.append(table)
    else:
        content.append(paragraph("По выбранным условиям записей нет.", meta))

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(colors.HexColor("#CAD9DB"))
        canvas.line(doc.leftMargin, 29, doc.pagesize[0] - doc.rightMargin, 29)
        canvas.setFillColor(muted)
        canvas.setFont(regular, 8)
        canvas.drawString(doc.leftMargin, 17, report.title)
        canvas.drawRightString(doc.pagesize[0] - doc.rightMargin, 17, f"Страница {doc.page}")
        canvas.restoreState()

    pdf.build(content, onFirstPage=footer, onLaterPages=footer)


def export_report(session: UserSession, options: ReportOptions, path: Path) -> int:
    report = prepare_report(session, options)
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            _render_pdf(report, stream)
        os.replace(temporary, path)
    except OSError as error:
        raise CatalogError("Не удалось сохранить PDF. Проверьте папку и закройте открытый файл.") from error
    finally:
        if temporary is not None and temporary.is_file():
            temporary.unlink(missing_ok=True)
    return len(report.rows)
