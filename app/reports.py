"""Exportação de relatórios em PDF, Excel (.xlsx) e CSV."""
import csv
import io
from datetime import datetime
from zoneinfo import ZoneInfo

from flask import Blueprint, current_app, request, send_file
from flask_login import current_user, login_required
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .debtors import _list_args
from .main import period_args
from .models import ZERO, Debtor
from .security import owned_or_404
from .services import all_debtors, payments_in_period
from .utils import format_brl, format_cpf, format_date, format_phone, safe_cell

bp = Blueprint("reports", __name__, url_prefix="/relatorios")

STATUS_LABEL = {"aberta": "Em aberto", "quitada": "Quitada", "sem_dividas": "Sem dívidas"}
BRL_FORMAT = '"R$" #,##0.00'


@bp.before_request
@login_required
def _require_login():
    pass


def _now_str():
    tz = ZoneInfo(current_app.config["APP_TIMEZONE"])
    return datetime.now(tz).strftime("%d/%m/%Y %H:%M")


def _stamp():
    return datetime.now(ZoneInfo(current_app.config["APP_TIMEZONE"])).strftime("%Y%m%d-%H%M")


# ------------------------------------------------------------------ geradores
def _pdf(title, subtitle, summary, header, rows, col_widths, numeric_cols=(), orientation="landscape"):
    buffer = io.BytesIO()
    pagesize = landscape(A4) if orientation == "landscape" else A4
    doc = SimpleDocTemplate(buffer, pagesize=pagesize, leftMargin=14 * mm, rightMargin=14 * mm,
                            topMargin=14 * mm, bottomMargin=14 * mm, title=title, author="GM FINANÇAS")
    styles = getSampleStyleSheet()
    brand = ParagraphStyle("brand", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=9,
                           textColor=colors.HexColor("#6b6b6b"), spaceAfter=2)
    h1 = ParagraphStyle("h1", parent=styles["Title"], alignment=0, fontSize=18, spaceAfter=2)
    small = ParagraphStyle("small", parent=styles["Normal"], fontSize=8.5, textColor=colors.HexColor("#555555"))
    cell = ParagraphStyle("cell", parent=styles["Normal"], fontSize=8.5, leading=10.5)
    cell_r = ParagraphStyle("cellr", parent=cell, alignment=TA_RIGHT)
    head = ParagraphStyle("head", parent=cell, fontName="Helvetica-Bold", textColor=colors.white)

    story = [Paragraph("GM FINANÇAS", brand), Paragraph(title, h1),
             Paragraph(f"{subtitle} · Gerado em {_now_str()} por {current_user.name}", small),
             Spacer(1, 6 * mm)]

    if summary:
        sum_table = Table([[Paragraph(f"<font size=7.5 color='#6b6b6b'>{k.upper()}</font><br/>"
                                      f"<b><font size=11>{v}</font></b>", cell) for k, v in summary]])
        sum_table.setStyle(TableStyle([
            ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#d4d4d4")),
            ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#d4d4d4")),
            ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ]))
        story += [sum_table, Spacer(1, 6 * mm)]

    def esc(v):
        return (str(v) if v is not None else "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    data = [[Paragraph(esc(h), head) for h in header]]
    for r in rows:
        data.append([Paragraph(esc(v), cell_r if i in numeric_cols else cell) for i, v in enumerate(r)])
    if len(data) == 1:
        data.append([Paragraph("Nenhum registro encontrado.", cell)] + [""] * (len(header) - 1))

    width = pagesize[0] - 28 * mm
    table = Table(data, colWidths=[w * width for w in col_widths], repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0a0a0a")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f4f4f4")]),
        ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#dddddd")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(table)

    def footer(canvas, doc_):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(colors.HexColor("#888888"))
        canvas.drawString(14 * mm, 8 * mm, "GM FINANÇAS — documento confidencial")
        canvas.drawRightString(pagesize[0] - 14 * mm, 8 * mm, f"Página {doc_.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    buffer.seek(0)
    return buffer


def _xlsx(sheet_title, header, rows, money_cols=(), date_cols=(), total_row=None):
    wb = Workbook()
    ws = wb.active
    ws.title = sheet_title[:31]
    ws.append(header)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="0A0A0A")
        c.alignment = Alignment(vertical="center")
    for r in rows:
        ws.append([safe_cell(v) for v in r])
    if total_row:
        ws.append([safe_cell(v) for v in total_row])
        for c in ws[ws.max_row]:
            c.font = Font(bold=True)
    for idx in money_cols:
        for row in ws.iter_rows(min_row=2, min_col=idx + 1, max_col=idx + 1):
            row[0].number_format = BRL_FORMAT
    for idx in date_cols:
        for row in ws.iter_rows(min_row=2, min_col=idx + 1, max_col=idx + 1):
            row[0].number_format = "DD/MM/YYYY"
    for i, h in enumerate(header, start=1):
        longest = max([len(str(h))] + [len(str(r[i - 1])) for r in rows if r[i - 1] is not None] or [10])
        ws.column_dimensions[get_column_letter(i)].width = min(max(12, longest + 3), 60)
    ws.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def _csv(header, rows):
    text = io.StringIO()
    # Ponto e vírgula + BOM: abre direto e certinho no Excel em português.
    writer = csv.writer(text, delimiter=";")
    writer.writerow(header)
    for r in rows:
        writer.writerow([safe_cell(v) for v in r])
    return io.BytesIO(("﻿" + text.getvalue()).encode("utf-8"))


def _send(buf, name, fmt):
    mimetypes = {
        "pdf": "application/pdf",
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "csv": "text/csv; charset=utf-8",
    }
    return send_file(buf, mimetype=mimetypes[fmt], as_attachment=True, download_name=f"{name}.{fmt}")


def _money_csv(v):
    return format_brl(v, symbol=False)


# ------------------------------------------------------------------ devedores
@bp.route("/devedores.<fmt>")
def debtors_report(fmt):
    if fmt not in ("pdf", "xlsx", "csv"):
        return "Formato inválido", 404
    args = _list_args()
    items = all_debtors(current_user.id, args["q"], args["status"], args["ordem"])
    header = ["Nome", "Telefone", "CPF", "Emprestado", "Recebido", "Saldo devedor", "Situação", "Próx. vencimento"]
    totals = [sum((r.lent for r in items), ZERO), sum((r.received for r in items), ZERO),
              sum((r.pending for r in items), ZERO)]
    name = f"gm-financas-devedores-{_stamp()}"

    if fmt == "pdf":
        rows = [[r.debtor.full_name, format_phone(r.debtor.phone), r.debtor.cpf or "—", format_brl(r.lent),
                 format_brl(r.received), format_brl(r.pending), STATUS_LABEL[r.status], format_date(r.next_due)]
                for r in items]
        summary = [("Pessoas", str(len(items))), ("Emprestado", format_brl(totals[0])),
                   ("Recebido", format_brl(totals[1])), ("A receber", format_brl(totals[2]))]
        filt = f"Filtro: {dict(_status_names()).get(args['status'])}" + (f" · Busca: “{args['q']}”" if args["q"] else "")
        buf = _pdf("Pessoas que me devem", filt, summary, header, rows,
                   [0.22, 0.12, 0.11, 0.11, 0.11, 0.11, 0.1, 0.12], numeric_cols=(3, 4, 5))
        return _send(buf, name, "pdf")

    if fmt == "xlsx":
        rows = [[r.debtor.full_name, format_phone(r.debtor.phone), r.debtor.cpf or "", float(r.lent),
                 float(r.received), float(r.pending), STATUS_LABEL[r.status], r.next_due] for r in items]
        total = ["TOTAL", "", "", float(totals[0]), float(totals[1]), float(totals[2]), "", None]
        return _send(_xlsx("Devedores", header, rows, money_cols=(3, 4, 5), date_cols=(7,), total_row=total),
                     name, "xlsx")

    rows = [[r.debtor.full_name, format_phone(r.debtor.phone), r.debtor.cpf or "", _money_csv(r.lent),
             _money_csv(r.received), _money_csv(r.pending), STATUS_LABEL[r.status], format_date(r.next_due)]
            for r in items]
    return _send(_csv(header, rows), name, "csv")


def _status_names():
    from .services import STATUS_OPTIONS
    return STATUS_OPTIONS.items()


# ------------------------------------------------------------------ pagamentos
@bp.route("/pagamentos.<fmt>")
def payments_report(fmt):
    if fmt not in ("pdf", "xlsx", "csv"):
        return "Formato inválido", 404
    start, end, q = period_args()
    rows_db, total = payments_in_period(current_user.id, start, end, q)
    header = ["Data", "Pessoa", "Empréstimo", "Valor", "Observações"]
    name = f"gm-financas-pagamentos-{_stamp()}"
    period = f"Período: {format_date(start) if start else 'início'} a {format_date(end) if end else 'hoje'}"

    def debt_label(d):
        return d.description or f"Empréstimo de {format_date(d.loan_date)}"

    if fmt == "pdf":
        rows = [[format_date(p.paid_on), dr.full_name, debt_label(d), format_brl(p.amount), p.notes or ""]
                for p, d, dr in rows_db]
        summary = [("Pagamentos", str(len(rows_db))), ("Total recebido", format_brl(total))]
        buf = _pdf("Pagamentos recebidos", period + (f" · Busca: “{q}”" if q else ""), summary, header, rows,
                   [0.1, 0.25, 0.25, 0.13, 0.27], numeric_cols=(3,))
        return _send(buf, name, "pdf")
    if fmt == "xlsx":
        rows = [[p.paid_on, dr.full_name, debt_label(d), float(p.amount), p.notes or ""] for p, d, dr in rows_db]
        return _send(_xlsx("Pagamentos", header, rows, money_cols=(3,), date_cols=(0,),
                           total_row=["TOTAL", "", "", float(total), ""]), name, "xlsx")
    rows = [[format_date(p.paid_on), dr.full_name, debt_label(d), _money_csv(p.amount), p.notes or ""]
            for p, d, dr in rows_db]
    return _send(_csv(header, rows), name, "csv")


# ------------------------------------------------------------------ extrato individual
@bp.route("/pessoa/<int:debtor_id>.pdf")
def debtor_statement(debtor_id):
    debtor = owned_or_404(Debtor, debtor_id)
    header = ["Data", "Movimento", "Descrição", "Valor", "Saldo da dívida"]
    rows = []
    for debt in sorted(debtor.debts, key=lambda d: (d.loan_date, d.id)):
        label = debt.description or "Empréstimo"
        running = debt.amount
        rows.append([format_date(debt.loan_date), "Empréstimo", label, format_brl(debt.amount), format_brl(running)])
        for p in sorted(debt.payments, key=lambda p: (p.paid_on, p.id)):
            running -= p.amount
            rows.append([format_date(p.paid_on), "Pagamento", p.notes or label, "-" + format_brl(p.amount),
                         format_brl(running)])
        status = "QUITADA" if debt.status == "quitada" else "EM ABERTO"
        rows.append(["", f"Situação: {status}", "", "", ""])
    info = [f"Telefone: {format_phone(debtor.phone)}"]
    if debtor.cpf:
        info.append(f"CPF: {format_cpf(debtor.cpf)}")
    summary = [("Emprestado", format_brl(debtor.total_lent)), ("Recebido", format_brl(debtor.total_paid)),
               ("Saldo devedor", format_brl(debtor.total_pending))]
    buf = _pdf(f"Extrato — {debtor.full_name}", " · ".join(info), summary, header, rows,
               [0.13, 0.17, 0.36, 0.16, 0.18], numeric_cols=(3, 4), orientation="portrait")
    safe = "".join(ch for ch in debtor.full_name.lower().replace(" ", "-") if ch.isalnum() or ch == "-")[:40]
    return _send(buf, f"extrato-{safe or debtor.id}-{_stamp()}", "pdf")
