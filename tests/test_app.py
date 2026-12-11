"""Testes de ponta a ponta do GM FINANÇAS."""
import csv
import io
from datetime import date, timedelta
from decimal import Decimal

from openpyxl import load_workbook

from app.extensions import db
from app.models import Debt, Debtor, LoginAttempt, Payment, User
from app.security import make_reset_token
from app.utils import parse_money, valid_cpf


def _debt_of(debtor_id):
    return db.session.scalar(db.select(Debt).where(Debt.debtor_id == debtor_id))


def _pay(client, debt_id, amount, paid_on=date(2026, 2, 1), notes="", confirm=False):
    data = {"amount": amount, "paid_on": paid_on.isoformat(), "notes": notes}
    if confirm:
        data["confirm_overpay"] = "y"
    return client.post(f"/dividas/{debt_id}/pagamentos/novo", data=data)


# ------------------------------------------------------------------ utilidades
def test_parse_money_formats():
    assert parse_money("5.000,00") == Decimal("5000.00")
    assert parse_money("5000,5") == Decimal("5000.50")
    assert parse_money("5000.50") == Decimal("5000.50")
    assert parse_money("R$ 1.234,56") == Decimal("1234.56")
    assert parse_money("1.234.567") == Decimal("1234567.00")
    assert parse_money("abc") is None
    assert parse_money("1,2,3") is None
    assert parse_money("-5") is None


def test_cpf_validation():
    assert valid_cpf("529.982.247-25")
    assert not valid_cpf("111.111.111-11")
    assert not valid_cpf("123.456.789-00")


# ------------------------------------------------------------------ 1. cadastro de usuários
def test_register_first_user_is_admin(client, helpers):
    resp = helpers.register(client)
    assert resp.status_code == 200
    assert "Conta criada com sucesso" in resp.get_data(as_text=True)
    user = db.session.scalar(db.select(User))
    assert user.is_admin is True
    assert user.password_hash != "senha1234" and user.password_hash.startswith("scrypt:")
    helpers.logout(client)
    helpers.register(client, name="Beto", email="beto@example.com")
    beto = db.session.scalar(db.select(User).where(User.email == "beto@example.com"))
    assert beto.is_admin is False


def test_register_validation(client, helpers):
    resp = client.post("/cadastro", data={"name": "X", "email": "invalido", "password": "123", "confirm": "321"})
    html = resp.get_data(as_text=True)
    assert "E-mail inválido" in html and "pelo menos 8" in html
    helpers.register(client)
    helpers.logout(client)
    resp = helpers.register(client, email="ANA@example.com")
    assert "já está cadastrado" in resp.get_data(as_text=True)


# ------------------------------------------------------------------ 2. login e logout
def test_login_logout(client, helpers):
    helpers.register(client)
    helpers.logout(client)
    assert client.get("/").status_code == 302  # protegido
    resp = helpers.login(client, password="errada123")
    assert "E-mail ou senha incorretos" in resp.get_data(as_text=True)
    resp = helpers.login(client)
    assert "Olá, Ana" in resp.get_data(as_text=True)
    resp = helpers.logout(client)
    assert "Você saiu do sistema" in resp.get_data(as_text=True)
    assert client.get("/pessoas").status_code == 302
    assert client.get("/logout").status_code == 405  # logout só via POST (com CSRF)


def test_login_rate_limit(client, helpers):
    helpers.register(client)
    helpers.logout(client)
    for _ in range(5):
        helpers.login(client, password="errada123")
    resp = client.post("/login", data={"email": "ana@example.com", "password": "senha1234"})
    assert resp.status_code == 429  # bloqueado mesmo com a senha certa
    db.session.execute(db.update(LoginAttempt).values(created_at=LoginAttempt.created_at - timedelta(hours=1)))
    db.session.commit()
    resp = helpers.login(client)
    assert "Olá, Ana" in resp.get_data(as_text=True)


def test_inactive_account_cannot_login(client, helpers):
    helpers.register(client)
    helpers.logout(client)
    user = db.session.scalar(db.select(User))
    user.is_active_account = False
    db.session.commit()
    resp = client.post("/login", data={"email": "ana@example.com", "password": "senha1234"})
    assert resp.status_code == 403


def test_password_reset_flow(client, helpers, app):
    helpers.register(client)
    helpers.logout(client)
    resp = client.post("/esqueci-senha", data={"email": "ana@example.com"}, follow_redirects=True)
    assert "Se este e-mail estiver cadastrado" in resp.get_data(as_text=True)
    resp = client.post("/esqueci-senha", data={"email": "naoexiste@example.com"}, follow_redirects=True)
    assert "Se este e-mail estiver cadastrado" in resp.get_data(as_text=True)  # não revela

    user = db.session.scalar(db.select(User))
    token = make_reset_token(user)
    assert client.get(f"/redefinir-senha/{token}").status_code == 200
    resp = client.post(f"/redefinir-senha/{token}", data={"password": "novaSenha99", "confirm": "novaSenha99"},
                       follow_redirects=True)
    assert "Senha alterada com sucesso" in resp.get_data(as_text=True)
    # link é de uso único
    resp = client.get(f"/redefinir-senha/{token}", follow_redirects=True)
    assert "Link inválido ou expirado" in resp.get_data(as_text=True)
    assert "Olá" in helpers.login(client, password="novaSenha99").get_data(as_text=True)
    assert client.get("/redefinir-senha/token-falso").status_code == 302


def test_password_change_invalidates_other_sessions(app, helpers):
    c1, c2 = app.test_client(), app.test_client()
    helpers.register(c1)
    helpers.login(c2)
    assert c2.get("/").status_code == 200
    resp = c1.post("/perfil", data={"s-current_password": "senha1234", "s-password": "outra12345",
                                    "s-confirm": "outra12345"}, follow_redirects=True)
    assert "Senha alterada" in resp.get_data(as_text=True)
    assert c1.get("/").status_code == 200  # este aparelho continua
    assert c2.get("/").status_code == 302  # o outro foi desconectado


# ------------------------------------------------------------------ 3. devedores
def test_create_debtor_and_detail(client, helpers):
    helpers.register(client)
    did = helpers.create_debtor(client, cpf="529.982.247-25")
    debtor = db.session.get(Debtor, did)
    assert debtor.phone == "11988887777" and debtor.cpf == "529.982.247-25"
    debt = _debt_of(did)
    assert debt.amount == Decimal("5000.00") and debt.status == "aberta"
    html = client.get(f"/pessoas/{did}").get_data(as_text=True)
    assert "João da Silva" in html and "R$ 5.000,00" in html and "(11) 98888-7777" in html


def test_create_debtor_validation(client, helpers):
    helpers.register(client)
    resp = client.post("/pessoas/nova", data={"full_name": "", "phone": "123", "cpf": "111.111.111-11",
                                              "amount": "abc", "loan_date": "2026-01-10", "due_date": "2025-01-01"})
    html = resp.get_data(as_text=True)
    assert resp.status_code == 200
    for msg in ("Campo obrigatório", "DDD", "CPF inválido", "Valor inválido", "não pode ser anterior"):
        assert msg in html, msg
    assert db.session.scalar(db.select(db.func.count(Debtor.id))) == 0


def test_edit_and_delete_debtor(client, helpers):
    helpers.register(client)
    did = helpers.create_debtor(client)
    resp = client.post(f"/pessoas/{did}/editar", data={"full_name": "João Souza", "phone": "11977776666"},
                       follow_redirects=True)
    assert "João Souza" in resp.get_data(as_text=True)
    debt = _debt_of(did)
    _pay(client, debt.id, "100,00")
    resp = client.post(f"/pessoas/{did}/excluir", follow_redirects=True)
    assert "excluído" in resp.get_data(as_text=True)
    assert db.session.get(Debtor, did) is None
    assert db.session.scalar(db.select(db.func.count(Payment.id))) == 0  # cascata


# ------------------------------------------------------------------ 4. e 5. pagamentos e quitação
def test_partial_payments_and_settlement(client, helpers):
    helpers.register(client)
    did = helpers.create_debtor(client, amount="5.000,00")
    debt = _debt_of(did)
    assert _pay(client, debt.id, "1.000,00", date(2026, 2, 1)).status_code == 302
    assert _pay(client, debt.id, "500,00", date(2026, 3, 1)).status_code == 302
    db.session.expire_all()
    debt = db.session.get(Debt, debt.id)
    assert debt.total_paid == Decimal("1500.00")
    assert debt.balance == Decimal("3500.00")  # exemplo do enunciado
    assert debt.status == "aberta"
    html = client.get(f"/pessoas/{did}").get_data(as_text=True)
    assert "R$ 3.500,00" in html

    # Quitar total: formulário vem preenchido com o saldo
    html = client.get(f"/dividas/{debt.id}/pagamentos/novo?total=1").get_data(as_text=True)
    assert 'value="3.500,00"' in html
    resp = _pay(client, debt.id, "3.500,00", date(2026, 4, 1))
    assert resp.status_code == 302
    db.session.expire_all()
    debt = db.session.get(Debt, debt.id)
    assert debt.balance == 0 and debt.status == "quitada" and debt.settled_on == date(2026, 4, 1)

    # Excluir um pagamento reabre a dívida
    last = db.session.scalar(db.select(Payment).where(Payment.paid_on == date(2026, 4, 1)))
    client.post(f"/pagamentos/{last.id}/excluir")
    db.session.expire_all()
    debt = db.session.get(Debt, debt.id)
    assert debt.status == "aberta" and debt.balance == Decimal("3500.00") and debt.settled_on is None


def test_overpayment_requires_confirmation(client, helpers):
    helpers.register(client)
    did = helpers.create_debtor(client, amount="1.000,00")
    debt = _debt_of(did)
    resp = _pay(client, debt.id, "1.200,00")
    assert resp.status_code == 200
    assert "maior que o saldo devedor" in resp.get_data(as_text=True)
    assert db.session.scalar(db.select(db.func.count(Payment.id))) == 0
    resp = _pay(client, debt.id, "1.200,00", confirm=True)
    assert resp.status_code == 302
    db.session.expire_all()
    debt = db.session.get(Debt, debt.id)
    assert debt.status == "quitada" and debt.overpaid == Decimal("200.00") and debt.pending == 0


def test_payment_date_rules(client, helpers):
    helpers.register(client)
    did = helpers.create_debtor(client, loan_date=date(2026, 1, 10))
    debt = _debt_of(did)
    resp = _pay(client, debt.id, "10,00", date(2025, 12, 1))
    assert "anterior à data do empréstimo" in resp.get_data(as_text=True)
    resp = _pay(client, debt.id, "10,00", date.today() + timedelta(days=10))
    assert "futuro" in resp.get_data(as_text=True)
    resp = _pay(client, debt.id, "0,00")
    assert "maior que zero" in resp.get_data(as_text=True)


def test_edit_payment_and_debt_recalculate(client, helpers):
    helpers.register(client)
    did = helpers.create_debtor(client, amount="1.000,00")
    debt = _debt_of(did)
    _pay(client, debt.id, "400,00")
    pay = db.session.scalar(db.select(Payment))
    client.post(f"/pagamentos/{pay.id}/editar", data={"amount": "1.000,00", "paid_on": "2026-02-01"})
    db.session.expire_all()
    assert db.session.get(Debt, debt.id).status == "quitada"
    # aumentar o valor da dívida reabre
    client.post(f"/dividas/{debt.id}/editar", data={"amount": "1.500,00", "loan_date": "2026-01-10"})
    db.session.expire_all()
    debt = db.session.get(Debt, debt.id)
    assert debt.status == "aberta" and debt.balance == Decimal("500.00")


def test_multiple_debts_per_person(client, helpers):
    helpers.register(client)
    did = helpers.create_debtor(client, amount="1.000,00")
    client.post(f"/pessoas/{did}/dividas/nova", data={"amount": "250,00", "loan_date": "2026-03-01"})
    debtor = db.session.get(Debtor, did)
    assert len(debtor.debts) == 2 and debtor.total_lent == Decimal("1250.00")


# ------------------------------------------------------------------ 6. separação entre usuários
def test_data_isolation_between_users(app, helpers):
    alice, bob = app.test_client(), app.test_client()
    helpers.register(alice, name="Alice", email="alice@example.com")
    did = helpers.create_debtor(alice, name="Cliente da Alice")
    debt = _debt_of(did)
    _pay(alice, debt.id, "100,00")
    pay = db.session.scalar(db.select(Payment))

    helpers.register(bob, name="Bob", email="bob@example.com")
    # Bob não vê na listagem, no dashboard nem nos relatórios
    assert "Cliente da Alice" not in bob.get("/pessoas").get_data(as_text=True)
    assert "Cliente da Alice" not in bob.get("/").get_data(as_text=True)
    assert "Cliente da Alice" not in bob.get("/pagamentos").get_data(as_text=True)
    assert "Cliente da Alice" not in bob.get("/relatorios/devedores.csv").get_data().decode("utf-8-sig")
    assert "Cliente da Alice" not in bob.get("/relatorios/pagamentos.csv").get_data().decode("utf-8-sig")
    # Bob não acessa, edita nem exclui nada da Alice (404 = nem confirma que existe)
    for url in (f"/pessoas/{did}", f"/pessoas/{did}/editar", f"/dividas/{debt.id}/editar",
                f"/dividas/{debt.id}/pagamentos/novo", f"/pagamentos/{pay.id}/editar", f"/relatorios/pessoa/{did}.pdf"):
        assert bob.get(url).status_code == 404, url
    for url in (f"/pessoas/{did}/excluir", f"/dividas/{debt.id}/excluir", f"/pagamentos/{pay.id}/excluir"):
        assert bob.post(url).status_code == 404, url
    assert bob.post(f"/pessoas/{did}/editar", data={"full_name": "Hackeado", "phone": "11999999999"}).status_code == 404
    assert bob.post(f"/dividas/{debt.id}/pagamentos/novo", data={"amount": "1,00", "paid_on": "2026-02-01"}).status_code == 404
    db.session.expire_all()
    assert db.session.get(Debtor, did).full_name == "Cliente da Alice"
    assert db.session.scalar(db.select(db.func.count(Payment.id))) == 1
    # Alice continua vendo tudo
    assert "Cliente da Alice" in alice.get("/pessoas").get_data(as_text=True)


def test_admin_area_restricted(app, helpers):
    admin, user = app.test_client(), app.test_client()
    helpers.register(admin, email="admin@example.com")
    helpers.register(user, email="user@example.com")
    assert user.get("/admin/usuarios").status_code == 403
    assert admin.get("/admin/usuarios").status_code == 200
    uid = db.session.scalar(db.select(User.id).where(User.email == "user@example.com"))
    admin.post(f"/admin/usuarios/{uid}/ativo")
    assert user.get("/").status_code == 302  # sessão derrubada ao desativar


# ------------------------------------------------------------------ gerenciamento e relatórios
def test_search_filter_sort(client, helpers):
    helpers.register(client)
    a = helpers.create_debtor(client, name="Carlos Pequeno", amount="100,00")
    helpers.create_debtor(client, name="Maria Grande", amount="9.000,00")
    _pay(client, _debt_of(a).id, "100,00")  # Carlos quitado
    client.get("/")  # consome as mensagens de sucesso
    html = client.get("/pessoas?q=maria").get_data(as_text=True)
    assert "Maria Grande" in html and "Carlos Pequeno" not in html
    html = client.get("/pessoas?status=quitadas").get_data(as_text=True)
    assert "Carlos Pequeno" in html and "Maria Grande" not in html
    html = client.get("/pessoas?status=abertas").get_data(as_text=True)
    assert "Maria Grande" in html and "Carlos Pequeno" not in html
    html = client.get("/pessoas?ordem=maior").get_data(as_text=True)
    assert html.index("Maria Grande") < html.index("Carlos Pequeno")
    html = client.get("/pessoas?ordem=nome").get_data(as_text=True)
    assert html.index("Carlos Pequeno") < html.index("Maria Grande")
    for ordem in ("emprestado", "recentes", "vencimento", "invalida"):
        assert client.get(f"/pessoas?ordem={ordem}").status_code == 200
    assert client.get("/pessoas?q=%25_%27").status_code == 200  # caracteres especiais


def test_dashboard_numbers(client, helpers):
    helpers.register(client)
    a = helpers.create_debtor(client, name="Ana A", amount="5.000,00")
    b = helpers.create_debtor(client, name="Bia B", amount="1.000,00")
    _pay(client, _debt_of(a).id, "1.000,00")
    _pay(client, _debt_of(a).id, "500,00")
    _pay(client, _debt_of(b).id, "1.000,00")
    html = client.get("/").get_data(as_text=True)
    assert "R$ 3.500,00" in html   # a receber
    assert "R$ 2.500,00" in html   # recebido
    assert "R$ 6.000,00" in html   # emprestado
    assert 'id="chart-data"' in html


def test_payments_by_period(client, helpers):
    helpers.register(client)
    a = helpers.create_debtor(client, name="Pedro", amount="5.000,00")
    d = _debt_of(a).id
    _pay(client, d, "100,00", date(2026, 2, 5), notes="fev")
    _pay(client, d, "200,00", date(2026, 3, 5), notes="mar")
    html = client.get("/pagamentos?inicio=2026-03-01&fim=2026-03-31").get_data(as_text=True)
    assert "R$ 200,00" in html and "fev" not in html
    html = client.get("/pagamentos").get_data(as_text=True)
    assert "R$ 300,00" in html


def test_exports(client, helpers):
    helpers.register(client)
    a = helpers.create_debtor(client, name="=HYPERLINK(\"x\")", amount="1.234,56")
    _pay(client, _debt_of(a).id, "34,56", notes="+perigoso")
    r = client.get("/relatorios/devedores.pdf")
    assert r.status_code == 200 and r.mimetype == "application/pdf" and r.data[:4] == b"%PDF"
    r = client.get("/relatorios/devedores.xlsx")
    assert r.status_code == 200
    ws = load_workbook(io.BytesIO(r.data)).active
    assert ws["A2"].value.startswith("'=")  # proteção contra injeção de fórmula
    assert ws["D2"].value == 1234.56
    r = client.get("/relatorios/devedores.csv")
    rows = list(csv.reader(io.StringIO(r.data.decode("utf-8-sig")), delimiter=";"))
    assert rows[0][0] == "Nome" and rows[1][0].startswith("'=") and rows[1][3] == "1.234,56"
    for fmt in ("pdf", "xlsx", "csv"):
        assert client.get(f"/relatorios/pagamentos.{fmt}?inicio=2026-01-01&fim=2026-12-31").status_code == 200
    r = client.get("/relatorios/pagamentos.csv")
    assert "'+perigoso" in r.data.decode("utf-8-sig")
    r = client.get(f"/relatorios/pessoa/{a}.pdf")
    assert r.status_code == 200 and r.data[:4] == b"%PDF"
    assert client.get("/relatorios/devedores.exe").status_code == 404


# ------------------------------------------------------------------ segurança geral
def test_security_headers_and_xss(client, helpers):
    helpers.register(client)
    did = helpers.create_debtor(client, name="<script>alert(1)</script>")
    r = client.get(f"/pessoas/{did}")
    html = r.get_data(as_text=True)
    assert "<script>alert(1)</script>" not in html and "&lt;script&gt;" in html
    assert "default-src 'self'" in r.headers["Content-Security-Policy"]
    assert r.headers["X-Frame-Options"] == "DENY"
    assert r.headers["Cache-Control"] == "no-store"


def test_open_redirect_blocked(client, helpers):
    helpers.register(client)
    helpers.logout(client)
    r = client.post("/login?next=https://evil.com", data={"email": "ana@example.com", "password": "senha1234"})
    assert r.headers["Location"] == "/"


def test_csrf_protection(app, helpers):
    app.config["WTF_CSRF_ENABLED"] = True
    c = app.test_client()
    r = c.post("/login", data={"email": "x@example.com", "password": "senha1234"})
    assert r.status_code == 302  # rejeitado pelo CSRF e redirecionado
    assert db.session.scalar(db.select(db.func.count(LoginAttempt.id))) == 0


def test_error_pages(client, helpers):
    helpers.register(client)
    r = client.get("/pessoas/999999")
    assert r.status_code == 404 and "Página não encontrada" in r.get_data(as_text=True)
    assert client.get("/healthz").json == {"status": "ok"}


def test_ensure_admin_created_once(app, client, monkeypatch, helpers):
    monkeypatch.setenv("ADMIN_EMAIL", "Dono@Example.com")
    monkeypatch.setenv("ADMIN_PASSWORD", "DonoSenha123")
    runner = app.test_cli_runner()
    assert "criada" in runner.invoke(args=["ensure-admin"]).output
    user = db.session.scalar(db.select(User).where(User.email == "dono@example.com"))
    assert user.is_admin and user.check_password("DonoSenha123")
    # o dono troca a senha pelo site; reinícios não desfazem
    user.set_password("NovaSenha999")
    db.session.commit()
    assert "já existe" in runner.invoke(args=["ensure-admin"]).output
    db.session.expire_all()
    assert db.session.scalar(db.select(db.func.count(User.id))) == 1
    assert "Olá" in helpers.login(client, "dono@example.com", "NovaSenha999").get_data(as_text=True)


def test_remember_me_default(client, helpers):
    html = client.get("/login").get_data(as_text=True)
    assert 'id="remember"' in html and "checked" in html.split('id="remember"')[0][-200:] + html.split('id="remember"')[1][:50]


def test_db_down_shows_friendly_page(app, client, helpers, monkeypatch):
    from sqlalchemy.exc import OperationalError

    import app.auth as auth_mod

    def boom(email):
        raise OperationalError("SELECT 1", {}, Exception('FATAL:  password authentication failed for user "postgres"'))

    monkeypatch.setattr(auth_mod, "is_login_blocked", boom)
    app.debug = True  # mesmo com debug ligado não deve aparecer "Internal Server Error" cru
    r = client.post("/login", data={"email": "a@example.com", "password": "senha1234"})
    assert r.status_code == 503 and "Banco de dados indisponível" in r.get_data(as_text=True)


def test_auto_production_on_hosting(monkeypatch):
    from app import _detect_env

    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.setenv("RENDER", "true")
    assert _detect_env() == "production"
    monkeypatch.delenv("RENDER")
    assert _detect_env() == "development"


def test_favicon(client):
    assert client.get("/favicon.ico").status_code == 301


def test_prepare_database_idempotent_and_repairs(app):
    from app.db_setup import prepare_database

    logs = []
    db.session.remove()
    db.drop_all()
    db.session.execute(db.text("DROP TABLE IF EXISTS alembic_version"))
    db.session.commit()
    prepare_database(app, logs.append)          # banco vazio -> cria tudo
    db.session.add(User(name="X", email="x@example.com", password_hash="h"))
    db.session.commit()
    db.session.execute(db.text("DROP TABLE login_attempts"))
    db.session.commit()
    prepare_database(app, logs.append)          # repara tabela faltante
    prepare_database(app, logs.append)          # idempotente
    assert any("login_attempts" in m for m in logs)
    assert db.session.scalar(db.select(db.func.count(User.id))) == 1  # dados preservados
