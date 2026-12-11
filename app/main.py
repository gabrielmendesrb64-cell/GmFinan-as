"""Dashboard e consulta de pagamentos por período."""
from flask import Blueprint, render_template, request
from flask_login import current_user, login_required

from .extensions import db
from .services import dashboard_stats, monthly_series, payments_in_period, recent_payments, upcoming_due
from .utils import parse_iso_date, today_local

bp = Blueprint("main", __name__)


@bp.route("/healthz")
def healthz():
    """Usado pelas hospedagens para saber se o sistema está no ar."""
    try:
        db.session.execute(db.text("SELECT 1"))
        return {"status": "ok"}, 200
    except Exception:  # noqa: BLE001
        return {"status": "erro"}, 503


@bp.route("/favicon.ico")
def favicon():
    from flask import redirect, url_for
    return redirect(url_for("static", filename="img/favicon.svg"), code=301)


@bp.route("/")
@login_required
def dashboard():
    today = today_local()
    stats = dashboard_stats(current_user.id, today)
    series = monthly_series(current_user.id, today)
    chart_data = {
        "overview": {
            "labels": ["Emprestado", "Recebido", "Pendente"],
            "values": [float(stats["total_lent"]), float(stats["total_received"]), float(stats["total_pending"])],
        },
        "monthly": series,
    }
    return render_template(
        "dashboard.html", stats=stats, chart_data=chart_data,
        recent=recent_payments(current_user.id), upcoming=upcoming_due(current_user.id), today=today,
    )


def period_args():
    start = parse_iso_date(request.args.get("inicio"))
    end = parse_iso_date(request.args.get("fim"))
    if start and end and start > end:
        start, end = end, start
    q = (request.args.get("q") or "").strip()[:100]
    return start, end, q


@bp.route("/pagamentos")
@login_required
def payments():
    start, end, q = period_args()
    rows, total = payments_in_period(current_user.id, start, end, q)
    return render_template("payments/index.html", rows=rows, total=total, start=start, end=end, q=q)
