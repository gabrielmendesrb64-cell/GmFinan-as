import io
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from werkzeug.security import generate_password_hash  # noqa: E402

import app as gm  # noqa: E402

EMAIL, PASSWORD = "admin@teste.com", "SenhaForte123"
PG = bool(os.environ.get("GM_TEST_PG"))          # GM_TEST_PG=1 -> roda tudo contra PostgreSQL real
only_sqlite = unittest.skipIf(PG, "recurso exclusivo do modo SQLite")
only_pg = unittest.skipUnless(PG, "recurso exclusivo do modo PostgreSQL")
if PG:
    from pg_harness import PsqlSession  # noqa: E402


def make_app(tmp, **extra):
    cfg = {"DATA_DIR": tmp, "TESTING": True, "SECRET_KEY": "test", "DATABASE_URL": None}
    if PG:
        cfg.update(DATABASE_URL="postgresql://teste@localhost/gmtest", PG_FACTORY=lambda url: PsqlSession())
    cfg.update(extra)
    return gm.create_app(cfg)


def reset_pg(app):
    if PG:
        con = gm.open_db(app.config)
        con.execute("TRUNCATE users, debtors, payments, expenses, audit_log, password_resets RESTART IDENTITY CASCADE")
        con.close()

AJAX = {"X-Requested-With": "fetch", "Accept": "application/json"}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.app = make_app(self.tmp)
        reset_pg(self.app)
        gm.limiter.reset("setup:127.0.0.1")
        con = gm.open_db(self.app.config)
        con.execute("INSERT INTO users(email,password_hash,created_at) VALUES(?,?,?)",
                    (EMAIL, generate_password_hash(PASSWORD), "2026-01-01 00:00:00"))
        con.close()
        self.c = self.app.test_client()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # helpers
    def token(self, c=None):
        with (c or self.c).session_transaction() as s:
            return s.setdefault("csrf", "tok")

    def login(self, c=None, email=EMAIL, password=PASSWORD):
        c = c or self.c
        return c.post("/entrar", data={"email": email, "password": password, "csrf_token": self.token(c)})

    def post(self, url, data=None, c=None, ajax=True):
        c = c or self.c
        d = dict(data or {}, csrf_token=self.token(c))
        return c.post(url, data=d, headers=AJAX if ajax else {})

    def db(self):
        return gm.open_db(self.app.config)

    def new_debtor(self, name="Rafael Almeida", total="10.000,00", due_days=30, **extra):
        t = date.today()
        data = {"name": name, "total": total, "created_date": t.isoformat(),
                "due_date": (t + timedelta(days=due_days)).isoformat(), "contact": "(12) 99999-0000",
                "description": "Empréstimo", "notes": "obs"}
        data.update(extra)
        r = self.post("/devedores/novo", data)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        return int(re.search(r"/devedores/(\d+)", r.get_json()["redirect"]).group(1))

    def pay(self, did, amount, method="PIX", day=None, **extra):
        data = {"amount": amount, "paid_date": (day or date.today()).isoformat(), "method": method}
        data.update(extra)
        return self.post(f"/devedores/{did}/pagamentos", data)

    def debtor(self, did):
        with self.app.app_context():
            con = self.db()
            try:
                return gm.decorate(con.execute(gm.DEBTOR_SQL + " WHERE d.id=?", (did,)).fetchone())
            finally:
                con.close()


class AuthTests(Base):
    def test_protected_pages_redirect_to_login(self):
        for url in ["/painel", "/devedores", "/devedores/1", "/historico", "/relatorios",
                    "/relatorios/exportar/pdf", "/relatorios/exportar/xlsx", "/seguranca"]:
            r = self.c.get(url)
            self.assertEqual(r.status_code, 302, url)
            self.assertIn("/entrar", r.headers["Location"], url)
        r = self.c.get("/painel", headers=AJAX)
        self.assertEqual(r.status_code, 401)

    def test_protected_posts_blocked_without_login(self):
        for url in ["/devedores/novo", "/devedores/1/pagamentos", "/devedores/1/excluir",
                    "/pagamentos/1/excluir", "/seguranca/senha", "/seguranca/backup"]:
            r = self.post(url, {"name": "x"})
            self.assertEqual(r.status_code, 401, url)

    def test_no_public_signup(self):
        for url in ["/cadastro", "/registrar", "/signup", "/register"]:
            self.assertEqual(self.c.get(url).status_code, 404)
        self.assertEqual(self.c.post("/cadastro", data={}).status_code, 404)

    def test_login_ok_and_wrong_password(self):
        r = self.login(password="errada")
        self.assertEqual(r.status_code, 401)
        self.assertIn("incorretos", r.get_data(as_text=True))
        r = self.login(email="outro@x.com")
        self.assertEqual(r.status_code, 401)
        r = self.login()
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/painel"))
        self.assertEqual(self.c.get("/painel").status_code, 200)

    def test_open_redirect_blocked(self):
        with self.c.session_transaction() as s:
            s["csrf"] = "tok"
        r = self.c.post("/entrar", data={"email": EMAIL, "password": PASSWORD, "csrf_token": "tok",
                                         "next": "//evil.com"})
        self.assertTrue(r.headers["Location"].endswith("/painel"))

    def test_csrf_required(self):
        self.login()
        r = self.c.post("/devedores/novo", data={"name": "x"}, headers=AJAX)
        self.assertEqual(r.status_code, 400)
        r = self.c.post("/devedores/novo", data={"name": "x", "csrf_token": "forjado"}, headers=AJAX)
        self.assertEqual(r.status_code, 400)

    def test_lockout_after_failures(self):
        for _ in range(5):
            self.login(password="errada")
        r = self.login()                       # senha correta, mas bloqueado
        self.assertEqual(r.status_code, 429)
        con = self.db()
        con.execute("UPDATE users SET locked_until=NULL")
        con.close()
        self.assertEqual(self.login().status_code, 302)

    def test_logout_clears_session(self):
        self.login()
        r = self.post("/sair", ajax=False)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.c.get("/painel").status_code, 302)

    def test_password_reset_flow(self):
        r = self.c.post("/recuperar-senha", data={"email": EMAIL, "csrf_token": self.token()})
        self.assertEqual(r.status_code, 200)
        self.assertIn("Verifique seu e-mail", r.get_data(as_text=True))
        log = Path(self.app.config["RESET_LOG"]).read_text()
        link = re.search(r"(/redefinir-senha/[\w-]+)", log).group(1)
        self.assertEqual(self.c.get(link).status_code, 200)
        r = self.c.post(link, data={"password": "curta", "confirm": "curta", "csrf_token": self.token()})
        self.assertEqual(r.status_code, 422)
        r = self.c.post(link, data={"password": "NovaSenha2026", "confirm": "NovaSenha2026",
                                    "csrf_token": self.token()})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.c.get(link).status_code, 400)          # link de uso único
        self.assertEqual(self.login(password=PASSWORD).status_code, 401)
        self.assertEqual(self.login(password="NovaSenha2026").status_code, 302)

    def test_reset_unknown_email_same_response_no_token(self):
        r = self.c.post("/recuperar-senha", data={"email": "naoexiste@x.com", "csrf_token": self.token()})
        self.assertIn("Verifique seu e-mail", r.get_data(as_text=True))
        con = self.db()
        self.assertEqual(con.execute("SELECT COUNT(*) FROM password_resets").fetchone()[0], 0)
        con.close()

    def test_reset_token_expired(self):
        self.c.post("/recuperar-senha", data={"email": EMAIL, "csrf_token": self.token()})
        link = re.search(r"(/redefinir-senha/[\w-]+)", Path(self.app.config["RESET_LOG"]).read_text()).group(1)
        con = self.db()
        con.execute("UPDATE password_resets SET expires_at='2020-01-01 00:00:00'")
        con.close()
        self.assertEqual(self.c.get(link).status_code, 400)

    def test_change_password(self):
        self.login()
        r = self.post("/seguranca/senha", {"current": "errada", "password": "NovaSenha2026", "confirm": "NovaSenha2026"})
        self.assertEqual(r.status_code, 422)
        self.assertIn("current", r.get_json()["errors"])
        r = self.post("/seguranca/senha", {"current": PASSWORD, "password": "NovaSenha2026", "confirm": "NovaSenha2026"})
        self.assertEqual(r.status_code, 200)
        c2 = self.app.test_client()
        self.assertEqual(self.login(c2, password="NovaSenha2026").status_code, 302)

    def test_security_headers_and_no_store(self):
        self.login()
        r = self.c.get("/painel")
        self.assertEqual(r.headers["X-Frame-Options"], "DENY")
        self.assertIn("no-store", r.headers["Cache-Control"])
        self.assertIn("default-src 'self'", r.headers["Content-Security-Policy"])
        self.assertTrue(self.c.get("/robots.txt").get_data(as_text=True).startswith("User-agent"))


class MoneyTests(unittest.TestCase):
    def test_parse_money(self):
        cases = {"10.000,00": 1000000, "2000": 200000, "1.234,56": 123456, "0,50": 50, "1234.56": 123456,
                 "R$ 8.000,00": 800000, "1.234": 123400, "7,5": 750}
        for raw, cents in cases.items():
            self.assertEqual(gm.parse_money(raw), cents, raw)
        for bad in ["", "abc", "1,234,5x", "1,005", "-5", "1e3", None]:
            with self.assertRaises(ValueError, msg=str(bad)):
                gm.parse_money(bad)

    def test_brl(self):
        self.assertEqual(gm.brl(1000000), "R$ 10.000,00")
        self.assertEqual(gm.brl(5), "R$ 0,05")
        self.assertEqual(gm.brl(-12345), "-R$ 123,45")


class DebtorTests(Base):
    def setUp(self):
        super().setUp()
        self.login()

    def test_create_validation(self):
        r = self.post("/devedores/novo", {"name": "", "total": "0", "created_date": "x", "due_date": ""})
        self.assertEqual(r.status_code, 422)
        errs = r.get_json()["errors"]
        for k in ("name", "total", "created_date", "due_date"):
            self.assertIn(k, errs)
        r = self.post("/devedores/novo", {"name": "Ana", "total": "100,00", "created_date": "2026-05-10",
                                          "due_date": "2026-05-01"})
        self.assertIn("due_date", r.get_json()["errors"])
        r = self.post("/devedores/novo", {"name": "Ana", "total": "-100", "created_date": "2026-05-10",
                                          "due_date": "2026-06-01"})
        self.assertIn("total", r.get_json()["errors"])

    def test_create_and_detail_and_dashboard(self):
        did = self.new_debtor()
        r = self.c.get(f"/devedores/{did}")
        html = r.get_data(as_text=True)
        self.assertEqual(r.status_code, 200)
        self.assertIn("Rafael Almeida", html)
        self.assertIn("R$ 10.000,00", html)
        self.assertIn("Registrar Pagamento", html)
        dash = self.c.get("/painel").get_data(as_text=True)
        self.assertIn("Adicionar Devedor", dash)
        self.assertIn("R$ 10.000,00", dash)

    def test_html_is_escaped(self):
        did = self.new_debtor(name="<script>alert(1)</script>", description="<img src=x onerror=alert(1)>")
        for url in (f"/devedores/{did}", "/devedores", "/painel", "/historico?aba=alteracoes"):
            html = self.c.get(url).get_data(as_text=True)
            self.assertNotIn("<script>alert(1)</script>", html, url)
            self.assertNotIn("<img src=x", html, url)

    def test_example_from_brief(self):
        """R$10.000 - R$2.000 = R$8.000; depois +R$1.000 => R$7.000."""
        did = self.new_debtor(total="10.000,00")
        r = self.pay(did, "2.000,00")
        self.assertEqual(r.status_code, 200)
        d = self.debtor(did)
        self.assertEqual((d["total_cents"], d["paid_cents"], d["remaining_cents"]), (1000000, 200000, 800000))
        self.assertEqual(d["status"], "parcial")
        html = self.c.get(f"/devedores/{did}").get_data(as_text=True)
        self.assertIn("R$ 8.000,00", html)
        r = self.pay(did, "1.000,00")
        d = self.debtor(did)
        self.assertEqual((d["paid_cents"], d["remaining_cents"]), (300000, 700000))
        html = self.c.get(f"/devedores/{did}").get_data(as_text=True)
        self.assertIn("R$ 7.000,00", html)
        dash = self.c.get("/painel").get_data(as_text=True)
        self.assertIn('data-value="300000"', dash)      # total recebido
        self.assertIn('data-value="700000"', dash)      # pendente

    def test_payment_validation_server_side(self):
        did = self.new_debtor(total="1.000,00")
        bad = [("0", "PIX"), ("-5", "PIX"), ("abc", "PIX"), ("1.000,01", "PIX"), ("100,00", "Cheque"), ("100,001", "PIX")]
        for amount, method in bad:
            r = self.pay(did, amount, method)
            self.assertEqual(r.status_code, 422, (amount, method))
        r = self.pay(did, "10,00", day=date.today() + timedelta(days=3))
        self.assertEqual(r.status_code, 422)
        self.assertIn("paid_date", r.get_json()["errors"])
        r = self.pay(did, "10,00", paid_date="31/02/2026")
        self.assertEqual(r.status_code, 422)
        self.assertEqual(self.debtor(did)["paid_cents"], 0)
        self.assertEqual(self.post("/devedores/9999/pagamentos", {"amount": "1", "paid_date": "2026-01-01",
                                                                  "method": "PIX"}).status_code, 404)

    def test_full_payment_marks_quitado_and_blocks_extra(self):
        did = self.new_debtor(total="500,00")
        self.assertEqual(self.pay(did, "200,00").status_code, 200)
        r = self.pay(did, "300,00")
        self.assertIn("quitada", r.get_json()["message"])
        d = self.debtor(did)
        self.assertEqual(d["status"], "quitado")
        self.assertEqual(d["remaining_cents"], 0)
        self.assertFalse(d["overdue"])
        self.assertIn("totalmente quitada", self.c.get(f"/devedores/{did}").get_data(as_text=True))
        r = self.pay(did, "0,01")
        self.assertEqual(r.status_code, 422)
        self.assertIn("quitada", r.get_json()["message"])

    def test_payment_methods_all_accepted(self):
        did = self.new_debtor(total="1.000,00")
        for m in ["PIX", "Dinheiro", "Transferência", "Outro"]:
            self.assertEqual(self.pay(did, "10,00", m).status_code, 200, m)
        self.assertEqual(self.debtor(did)["paid_cents"], 4000)

    def test_edit_debtor_and_audit_diff(self):
        did = self.new_debtor(total="1.000,00")
        self.pay(did, "300,00")
        r = self.post(f"/devedores/{did}/editar", {"name": "Rafael A. Almeida", "total": "2.000,00",
                      "created_date": date.today().isoformat(), "due_date": (date.today() + timedelta(days=60)).isoformat()})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        d = self.debtor(did)
        self.assertEqual((d["name"], d["total_cents"], d["remaining_cents"]), ("Rafael A. Almeida", 200000, 170000))
        html = self.c.get(f"/devedores/{did}").get_data(as_text=True)
        self.assertIn("Valor da dívida", html)       # diff no registro de alterações
        self.assertIn("R$ 1.000,00", html)
        # não pode reduzir abaixo do já recebido
        r = self.post(f"/devedores/{did}/editar", {"name": "X Y", "total": "200,00",
                      "created_date": date.today().isoformat(), "due_date": (date.today() + timedelta(days=60)).isoformat()})
        self.assertEqual(r.status_code, 422)
        self.assertIn("total", r.get_json()["errors"])
        self.assertEqual(self.debtor(did)["total_cents"], 200000)

    def test_edit_payment_recalculates(self):
        did = self.new_debtor(total="1.000,00")
        self.pay(did, "400,00")
        con = self.db(); pid = con.execute("SELECT id FROM payments").fetchone()[0]; con.close()
        base = {"paid_date": date.today().isoformat(), "method": "Dinheiro", "notes": "corrigido"}
        r = self.post(f"/pagamentos/{pid}/editar", dict(base, amount="250,00"))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.debtor(did)["remaining_cents"], 75000)
        r = self.post(f"/pagamentos/{pid}/editar", dict(base, amount="1.000,00"))   # exatamente o total: ok
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.debtor(did)["status"], "quitado")
        r = self.post(f"/pagamentos/{pid}/editar", dict(base, amount="1.000,01"))   # excede
        self.assertEqual(r.status_code, 422)
        self.assertEqual(self.debtor(did)["paid_cents"], 100000)
        con = self.db()
        row = con.execute("SELECT method, notes FROM payments WHERE id=?", (pid,)).fetchone()
        con.close()
        self.assertEqual((row["method"], row["notes"]), ("Dinheiro", "corrigido"))

    def test_delete_payment_restores_balance(self):
        did = self.new_debtor(total="1.000,00")
        self.pay(did, "1.000,00")
        self.assertEqual(self.debtor(did)["status"], "quitado")
        con = self.db(); pid = con.execute("SELECT id FROM payments").fetchone()[0]; con.close()
        self.assertEqual(self.post(f"/pagamentos/{pid}/excluir").status_code, 200)
        d = self.debtor(did)
        self.assertEqual((d["remaining_cents"], d["status"]), (100000, "aberto"))
        self.assertEqual(self.post(f"/pagamentos/{pid}/excluir").status_code, 404)

    def test_delete_debtor_cascades_and_keeps_backup_and_audit(self):
        did = self.new_debtor(total="1.000,00")
        self.pay(did, "100,00")
        r = self.post(f"/devedores/{did}/excluir")
        self.assertEqual(r.status_code, 200)
        con = self.db()
        self.assertEqual(con.execute("SELECT COUNT(*) FROM debtors").fetchone()[0], 0)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM payments").fetchone()[0], 0)
        row = con.execute("SELECT before_json FROM audit_log WHERE action='excluir' AND entity='devedor'").fetchone()
        con.close()
        snap = json.loads(row["before_json"])
        self.assertEqual(len(snap["payments"]), 1)
        if not PG:
            self.assertTrue(any(b["kind"] == "antes-excluir" for b in gm_backups(self.app)))
        self.assertEqual(self.c.get(f"/devedores/{did}").status_code, 404)
        self.assertEqual(self.post(f"/devedores/{did}/excluir").status_code, 404)

    def test_overdue_logic(self):
        late = self.new_debtor("Atrasado Silva", due_days=-10, created_date=(date.today() - timedelta(days=40)).isoformat())
        ok = self.new_debtor("Em Dia Souza", due_days=10)
        paid_late = self.new_debtor("Quitou Atrasado", total="100,00", due_days=-5,
                                    created_date=(date.today() - timedelta(days=40)).isoformat())
        self.pay(paid_late, "100,00")
        self.assertTrue(self.debtor(late)["overdue"])
        self.assertFalse(self.debtor(ok)["overdue"])
        self.assertFalse(self.debtor(paid_late)["overdue"])
        html = self.c.get("/devedores?status=atrasado").get_data(as_text=True)
        rows = set(re.findall(r'<tr class="row-link" data-href="/devedores/(\d+)"', html))
        self.assertEqual(rows, {str(late)})          # só a dívida vencida e ainda aberta

    def test_list_filters_and_search(self):
        a = self.new_debtor("José Ávila", total="1.000,00")                     # aberto
        b = self.new_debtor("Maria Parcial", total="1.000,00"); self.pay(b, "100,00")
        c = self.new_debtor("Carlos Quitado", total="100,00"); self.pay(c, "100,00")
        def names(qs):
            html = self.c.get("/devedores" + qs).get_data(as_text=True)
            return {n for n in ("José Ávila", "Maria Parcial", "Carlos Quitado") if n in html}
        self.assertEqual(names(""), {"José Ávila", "Maria Parcial", "Carlos Quitado"})
        self.assertEqual(names("?status=aberto"), {"José Ávila"})
        self.assertEqual(names("?status=parcial"), {"Maria Parcial"})
        self.assertEqual(names("?status=quitado"), {"Carlos Quitado"})
        self.assertEqual(names("?q=jose"), {"José Ávila"})          # sem acento / sem caixa
        self.assertEqual(names("?q=MARIA"), {"Maria Parcial"})
        self.assertEqual(names("?q=zzz"), set())
        self.assertEqual(self.c.get("/devedores?sort=saldo&dir=desc&q=%25").status_code, 200)

    def test_history_filters_and_balance(self):
        did = self.new_debtor("Pedro Histórico", total="1.000,00")
        self.pay(did, "300,00", "PIX", day=date.today() - timedelta(days=20))
        self.pay(did, "200,00", "Dinheiro", day=date.today() - timedelta(days=5))
        html = self.c.get("/historico").get_data(as_text=True)
        self.assertIn("Pedro Histórico", html)
        self.assertIn("R$ 700,00", html)                 # ainda deve após o 1º
        self.assertIn("R$ 500,00", html)                 # ainda deve após o 2º
        self.assertIn("Total: R$ 500,00", html)
        self.assertIn("Total: R$ 200,00", self.c.get("/historico?forma=Dinheiro").get_data(as_text=True))
        de = (date.today() - timedelta(days=10)).isoformat()
        self.assertIn("Total: R$ 200,00", self.c.get(f"/historico?de={de}").get_data(as_text=True))
        self.assertIn("1 pagamento", self.c.get("/historico?q=pedro&forma=PIX").get_data(as_text=True))
        self.assertEqual(self.c.get("/historico?p=999&q=%25").status_code, 200)

    def test_audit_trail_records_everything(self):
        did = self.new_debtor(total="1.000,00")
        self.pay(did, "100,00")
        con = self.db(); pid = con.execute("SELECT id FROM payments").fetchone()[0]; con.close()
        base = {"paid_date": date.today().isoformat(), "method": "PIX"}
        self.post(f"/pagamentos/{pid}/editar", dict(base, amount="150,00"))
        self.post(f"/pagamentos/{pid}/excluir")
        con = self.db()
        acts = [(r["entity"], r["action"]) for r in con.execute(
            "SELECT entity, action FROM audit_log WHERE entity IN ('devedor','pagamento') ORDER BY id")]
        edit = con.execute("SELECT before_json, after_json FROM audit_log WHERE entity='pagamento' AND action='editar'").fetchone()
        con.close()
        self.assertEqual(acts, [("devedor", "criar"), ("pagamento", "criar"), ("pagamento", "editar"), ("pagamento", "excluir")])
        self.assertEqual(json.loads(edit["before_json"])["amount_cents"], 10000)
        self.assertEqual(json.loads(edit["after_json"])["amount_cents"], 15000)
        html = self.c.get("/historico?aba=alteracoes").get_data(as_text=True)
        self.assertIn("alterado de R$ 100,00 para R$ 150,00", html)
        self.assertIn("excluído", html)

    def test_data_persists_in_real_database_file(self):
        self.new_debtor("Persistente Souza")
        app2 = make_app(self.tmp)   # "reinício" do servidor
        c2 = app2.test_client()
        with c2.session_transaction() as s:
            s["csrf"] = "t"
        c2.post("/entrar", data={"email": EMAIL, "password": PASSWORD, "csrf_token": "t"})
        self.assertIn("Persistente Souza", c2.get("/devedores").get_data(as_text=True))
        raw = self.db()
        self.assertEqual(raw.execute("SELECT name FROM debtors").fetchone()[0], "Persistente Souza")
        raw.close()

    def test_db_constraints_reject_invalid_rows(self):
        did = self.new_debtor()
        con = self.db()
        with self.assertRaises(Exception):
            con.execute("INSERT INTO payments(debtor_id,amount_cents,paid_date,method,created_at,updated_at) "
                        "VALUES(?,?,?,?,?,?)", (did, -5, "2026-01-01", "PIX", "x", "x"))
        with self.assertRaises(Exception):
            con.execute("INSERT INTO payments(debtor_id,amount_cents,paid_date,method,created_at,updated_at) "
                        "VALUES(?,?,?,?,?,?)", (9999, 5, "2026-01-01", "PIX", "x", "x"))
        con.close()


class SetupTests(unittest.TestCase):
    """Rota /setup: criação do primeiro administrador pelo site publicado."""

    def mk(self, **extra):
        self.tmp = tempfile.mkdtemp()
        self.app = make_app(self.tmp, **extra)
        reset_pg(self.app)
        gm.limiter.reset("setup:127.0.0.1")
        self.c = self.app.test_client()
        with self.c.session_transaction() as s:
            s["csrf"] = "t"

    def tearDown(self):
        shutil.rmtree(getattr(self, "tmp", "."), ignore_errors=True)

    def users(self):
        con = gm.open_db(self.app.config)
        try:
            return [dict(r) for r in con.execute("SELECT * FROM users").fetchall()]
        finally:
            con.close()

    def setup(self, email="Dono@Exemplo.com", pw="SenhaForte123", confirm=None, **extra):
        data = {"email": email, "password": pw, "confirm": pw if confirm is None else confirm, "csrf_token": "t"}
        data.update(extra)
        return self.c.post("/setup", data=data)

    def test_redirects_to_setup_when_no_admin(self):
        self.mk()
        for url in ("/", "/entrar", "/painel"):
            r = self.c.get(url)
            self.assertEqual(r.status_code, 302, url)
        self.assertTrue(self.c.get("/entrar").headers["Location"].endswith("/setup"))
        self.assertEqual(self.c.get("/setup").status_code, 200)

    def test_invalid_input_creates_nothing(self):
        self.mk()
        for kw in ({"pw": "curta1"}, {"pw": "somenteletrasaqui"}, {"pw": "1234567890123"},
                   {"email": "nao-e-email"}, {"pw": "SenhaForte123", "confirm": "SenhaForte124"}):
            r = self.setup(**kw)
            self.assertEqual(r.status_code, 422, kw)
        self.assertEqual(self.users(), [])

    def test_create_admin_hashes_password_and_allows_login(self):
        self.mk()
        r = self.setup()
        self.assertEqual(r.status_code, 302)
        u = self.users()
        self.assertEqual(len(u), 1)
        self.assertEqual(u[0]["email"], "dono@exemplo.com")
        self.assertNotIn("SenhaForte123", u[0]["password_hash"])
        self.assertTrue(u[0]["password_hash"].startswith(("scrypt:", "pbkdf2:")))
        ok = self.c.post("/entrar", data={"email": "dono@exemplo.com", "password": "SenhaForte123", "csrf_token": "t"})
        self.assertEqual(ok.status_code, 302)
        self.assertEqual(self.c.get("/painel").status_code, 200)

    def test_setup_locked_after_first_admin(self):
        self.mk()
        self.setup()
        self.assertEqual(self.c.get("/setup").status_code, 302)
        r = self.setup(email="invasor@x.com", pw="OutraSenha123")
        self.assertEqual(r.status_code, 302)
        self.assertEqual(len(self.users()), 1)
        self.assertEqual(self.users()[0]["email"], "dono@exemplo.com")

    def test_setup_code(self):
        self.mk(SETUP_CODE="segredo-123")
        self.assertEqual(self.setup().status_code, 422)
        self.assertEqual(self.setup(code="errado").status_code, 422)
        self.assertEqual(self.users(), [])
        self.assertEqual(self.setup(code="segredo-123").status_code, 302)
        self.assertEqual(len(self.users()), 1)

    def test_setup_rate_limited(self):
        self.mk()
        codes = [self.setup(pw="curta1").status_code for _ in range(11)]
        self.assertEqual(codes[:10], [422] * 10)
        self.assertEqual(codes[10], 429)

    def test_concurrent_setup_creates_exactly_one_admin(self):
        import threading
        self.mk()
        out = []

        def go(i):
            c = self.app.test_client()
            with c.session_transaction() as s:
                s["csrf"] = "t"
            out.append(c.post("/setup", data={"email": f"a{i}@x.com", "password": "SenhaForte123",
                                              "confirm": "SenhaForte123", "csrf_token": "t"}).status_code)
        ts = [threading.Thread(target=go, args=(i,)) for i in range(2)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(len(self.users()), 1, out)


class ExpenseTests(Base):
    def spend(self, desc="Supermercado", amount="150,00", method="Cartão de crédito", cat="Mercado", day=None, **extra):
        data = {"description": desc, "amount": amount, "spent_date": (day or date.today()).isoformat(),
                "category": cat, "method": method}
        data.update(extra)
        return self.post("/gastos/novo", data)

    def rows(self):
        con = self.db()
        try:
            return [dict(r) for r in con.execute("SELECT * FROM expenses ORDER BY id").fetchall()]
        finally:
            con.close()

    def test_requires_login(self):
        c = self.app.test_client()
        for url in ("/gastos", "/gastos/1/editar", "/gastos/novo"):
            r = c.get(url) if url == "/gastos" else c.post(url)
            self.assertIn(r.status_code, (302, 401, 403), url)
        self.assertEqual(c.get("/gastos").status_code, 302)

    def test_create_list_and_totals(self):
        self.login()
        self.assertEqual(self.spend().status_code, 200)
        self.spend("Uber", "32,50", "PIX", "Transporte")
        self.spend("Netflix", "55,90", "Cartão de crédito", "Assinaturas", card="Nubank")
        r = self.spend("Almoço", "40,00", "Dinheiro", "Alimentação", card="ignorado")
        self.assertEqual(r.status_code, 200)
        rows = self.rows()
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[2]["card"], "Nubank")
        self.assertIsNone(rows[3]["card"])                         # cartão só vale para forma "Cartão"
        html = self.c.get("/gastos").get_data(as_text=True)
        self.assertIn("Supermercado", html)
        self.assertIn("R$ 278,40", html)                           # 150 + 32,50 + 55,90 + 40
        self.assertIn("R$ 205,90", html)                           # só cartão de crédito
        self.assertIn("Netflix", html)
        with self.app.app_context():
            con = self.db()
            first, nxt, _ = gm.month_bounds("")
            sm = gm.expense_summary(con, first, nxt)
            con.close()
        self.assertEqual((sm["total"], sm["count"]), (27840, 4))
        self.assertEqual(sm["cats"][0]["k"], "Mercado")
        self.assertIsInstance(sm["total"], int)

    def test_validation(self):
        self.login()
        for bad in ({"description": ""}, {"amount": "0,00"}, {"amount": "abc"}, {"amount": "-5"},
                    {"category": "Inexistente"}, {"method": "Cheque"}, {"spent_date": "31/02/2026"},
                    {"description": "x" * 121}):
            r = self.spend(**bad) if "description" not in bad or bad["description"] != "" else self.spend(desc="")
            self.assertEqual(r.status_code, 422, bad)
        self.assertEqual(self.rows(), [])

    def test_edit_delete_and_audit(self):
        self.login()
        self.spend("Gasolina", "200,00", "Cartão de débito", "Transporte")
        eid = self.rows()[0]["id"]
        r = self.post(f"/gastos/{eid}/editar", {"description": "Gasolina posto", "amount": "210,00",
                      "spent_date": date.today().isoformat(), "category": "Transporte", "method": "PIX"})
        self.assertEqual(r.status_code, 200)
        row = self.rows()[0]
        self.assertEqual((row["description"], row["amount_cents"], row["method"]), ("Gasolina posto", 21000, "PIX"))
        self.assertEqual(self.post("/gastos/99999/editar", {"description": "a", "amount": "1,00",
                         "spent_date": date.today().isoformat(), "category": "Outros", "method": "PIX"}).status_code, 404)
        r = self.post(f"/gastos/{eid}/excluir", {"return_to": "/gastos?categoria=Transporte"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["redirect"], "/gastos?categoria=Transporte")
        self.assertEqual(self.rows(), [])
        self.assertEqual(self.post(f"/gastos/{eid}/excluir").status_code, 404)
        con = self.db()
        acts = [x["action"] for x in con.execute("SELECT action FROM audit_log WHERE entity='gasto' ORDER BY id").fetchall()]
        con.close()
        self.assertEqual(acts, ["criar", "editar", "excluir"])
        self.assertEqual(self.post(f"/gastos/{eid}/excluir", {"return_to": "//evil.com"}).status_code, 404)

    def test_open_redirect_blocked_on_delete(self):
        self.login()
        self.spend()
        eid = self.rows()[0]["id"]
        r = self.post(f"/gastos/{eid}/excluir", {"return_to": "//evil.com"})
        self.assertTrue(r.get_json()["redirect"].startswith("/gastos"))

    def test_month_filter_search_and_filters(self):
        self.login()
        self.spend("Pão de queijo", "12,00", "PIX", "Alimentação")
        self.spend("Cinema", "60,00", "Cartão de crédito", "Lazer", day=date.today().replace(day=1) - timedelta(days=3))
        html = self.c.get("/gastos").get_data(as_text=True)
        self.assertIn("Pão de queijo", html)
        self.assertNotIn("Cinema", html)
        prev = (date.today().replace(day=1) - timedelta(days=3)).strftime("%Y-%m")
        self.assertIn("Cinema", self.c.get(f"/gastos?mes={prev}").get_data(as_text=True))
        self.assertIn("Pao de Queijo".lower(), self.c.get("/gastos?q=pao+de+QUEIJO").get_data(as_text=True).lower())
        self.assertNotIn("Pão de queijo", self.c.get("/gastos?categoria=Lazer").get_data(as_text=True))
        self.assertNotIn("Pão de queijo", self.c.get("/gastos?forma=Dinheiro").get_data(as_text=True))
        self.assertEqual(self.c.get("/gastos?mes=lixo&categoria=%27&forma=x&q=%25_").status_code, 200)

    def test_html_is_escaped(self):
        self.login()
        self.spend("<script>alert(1)</script>")
        html = self.c.get("/gastos").get_data(as_text=True)
        self.assertNotIn("<script>alert(1)</script>", html)

    def test_export_json_includes_expenses(self):
        self.login()
        self.spend()
        data = json.loads(self.c.get("/seguranca/exportar").data)
        self.assertEqual(len(data["expenses"]), 1)

    def test_history_has_expense_filter(self):
        self.login()
        self.spend()
        html = self.c.get("/historico?aba=alteracoes&tipo=gasto").get_data(as_text=True)
        self.assertIn("Gasto de R$ 150,00", html)


@only_pg
class ForeignTablesTests(unittest.TestCase):
    """Banco com tabelas de outro sistema (mesmo nome, colunas diferentes), como no Supabase do usuário."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        con = PsqlSession()
        con.execute("DROP TABLE IF EXISTS expenses, password_resets, audit_log, payments, debtors, users CASCADE")
        con.execute("CREATE TABLE debtors(id serial primary key, nome text)")
        con.execute("CREATE TABLE payments(id serial primary key, valor numeric)")
        self.con = con

    def tearDown(self):
        self.con.execute("DROP TABLE IF EXISTS expenses, password_resets, audit_log, payments, debtors, users CASCADE")
        self.con.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_empty_foreign_tables_are_recreated(self):
        app = make_app(self.tmp)
        con = gm.open_db(app.config)
        cols = {r[0] for r in con.execute("SELECT column_name FROM information_schema.columns "
                                          "WHERE table_name='payments'").fetchall()}
        con.close()
        self.assertIn("debtor_id", cols)

    def test_foreign_tables_with_data_are_never_dropped(self):
        self.con.execute("INSERT INTO debtors(nome) VALUES ('x')")
        with self.assertRaises(RuntimeError) as ctx:
            make_app(self.tmp)
        self.assertIn("Nada foi apagado", str(ctx.exception))
        self.assertEqual(int(self.con.execute("SELECT COUNT(*) AS n FROM debtors").fetchone()["n"]), 1)


@only_sqlite
class ManageCliTests(unittest.TestCase):
    """Roda o manage.py de verdade (subprocesso), como o usuário fará."""

    def run_cli(self, cmd, stdin_text, tmp):
        import subprocess
        env = dict(os.environ, GM_DATA_DIR=tmp, PYTHONWARNINGS="ignore")
        # start_new_session: sem terminal de controle, getpass lê da entrada padrão
        return subprocess.run([sys.executable, "manage.py", cmd], input="\n".join(stdin_text) + "\n",
                              capture_output=True, text=True, env=env, start_new_session=True,
                              cwd=str(Path(__file__).resolve().parent.parent), timeout=60)

    def test_create_admin_then_login_and_reset(self):
        tmp = tempfile.mkdtemp()
        try:
            r = self.run_cli("criar-admin", ["dono@exemplo.com", "curta", "curta", "SenhaForte123", "SenhaForte123"], tmp)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("Administrador criado", r.stdout)
            self.assertIn("pelo menos", r.stdout)                       # 1ª senha rejeitada
            r2 = self.run_cli("criar-admin", ["outro@exemplo.com"], tmp)
            self.assertEqual(r2.returncode, 1)                           # só um administrador
            self.assertIn("Já existe", r2.stdout)
            app = gm.create_app({"DATA_DIR": tmp, "TESTING": True, "SECRET_KEY": "k"})
            c = app.test_client()
            with c.session_transaction() as s:
                s["csrf"] = "t"
            ok = c.post("/entrar", data={"email": "dono@exemplo.com", "password": "SenhaForte123", "csrf_token": "t"})
            self.assertEqual(ok.status_code, 302)
            r3 = self.run_cli("redefinir-senha", ["NovaSenha2026", "NovaSenha2026"], tmp)
            self.assertEqual(r3.returncode, 0, r3.stdout + r3.stderr)
            c2 = app.test_client()
            with c2.session_transaction() as s:
                s["csrf"] = "t"
            self.assertEqual(c2.post("/entrar", data={"email": "dono@exemplo.com", "password": "SenhaForte123",
                                                      "csrf_token": "t"}).status_code, 401)
            self.assertEqual(c2.post("/entrar", data={"email": "dono@exemplo.com", "password": "NovaSenha2026",
                                                      "csrf_token": "t"}).status_code, 302)
            r4 = self.run_cli("backup", [], tmp)
            self.assertEqual(r4.returncode, 0, r4.stdout + r4.stderr)
            r5 = self.run_cli("dados-demo", [], tmp)
            self.assertEqual(r5.returncode, 0, r5.stdout + r5.stderr)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


def gm_backups(app):
    with app.app_context():
        return gm.list_backups()


class ReportAndBackupTests(Base):
    def setUp(self):
        super().setUp()
        self.login()
        a = self.new_debtor("Ana Relatório", total="3.000,00")
        self.pay(a, "1.000,00", day=date.today() - timedelta(days=40))
        self.pay(a, "500,00")
        b = self.new_debtor("Bruno =CMD()", total="200,00")
        self.pay(b, "200,00")

    def test_report_page_numbers(self):
        html = self.c.get("/relatorios").get_data(as_text=True)
        self.assertIn("Ana Relatório", html)
        self.assertIn('data-value="1700"'.replace("1700", "170000"), html)     # recebido no período
        self.assertIn('data-value="150000"', html)                              # pendente (3.000 - 1.500)
        self.assertEqual(self.c.get("/relatorios?de=2026-01-01&ate=2026-03-01").status_code, 200)
        self.assertEqual(self.c.get("/relatorios?de=lixo&ate=").status_code, 200)

    def test_export_pdf(self):
        r = self.c.get("/relatorios/exportar/pdf")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.mimetype, "application/pdf")
        self.assertTrue(r.data.startswith(b"%PDF"))
        self.assertGreater(len(r.data), 3000)
        self.assertIn("attachment", r.headers["Content-Disposition"])

    def test_export_xlsx_content(self):
        from openpyxl import load_workbook
        r = self.c.get("/relatorios/exportar/xlsx")
        self.assertEqual(r.status_code, 200)
        wb = load_workbook(io.BytesIO(r.data))
        self.assertEqual(wb.sheetnames, ["Resumo", "Recebido por mês", "Maiores devedores", "Quitadas",
                                         "Recebimentos", "Todos os devedores"])
        res = {wb["Resumo"].cell(i, 1).value: wb["Resumo"].cell(i, 2).value for i in range(4, 13)}
        self.assertEqual(res["Total geral a receber"], 3200.0)
        self.assertEqual(res["Total já recebido"], 1700.0)
        self.assertEqual(res["Saldo pendente"], 1500.0)
        ws = wb["Todos os devedores"]
        names = [ws.cell(i, 1).value for i in range(2, ws.max_row + 1)]
        self.assertIn("Bruno =CMD()", names)
        cell = [ws.cell(i, 1) for i in range(2, ws.max_row + 1) if ws.cell(i, 1).value == "Bruno =CMD()"][0]
        self.assertNotEqual(cell.data_type, "f")        # nunca vira fórmula
        self.assertEqual(len(wb["Quitadas"]["A"]) - 1, 1)
        self.assertEqual(wb["Recebimentos"].max_row - 1, 3)      # Ana 2x + Bruno 1x

    def test_export_bad_format(self):
        self.assertEqual(self.c.get("/relatorios/exportar/doc").status_code, 404)

    @only_sqlite
    def test_manual_backup_is_valid_and_downloadable(self):
        r = self.post("/seguranca/backup", ajax=False)
        self.assertEqual(r.status_code, 302)
        backups = gm_backups(self.app)
        self.assertTrue(backups)
        name = backups[0]["name"]
        dl = self.c.get(f"/seguranca/backup/{name}")
        self.assertEqual(dl.status_code, 200)
        out = Path(self.tmp) / "restored.db"
        out.write_bytes(dl.data)
        con = sqlite3.connect(out)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM debtors").fetchone()[0], 2)
        self.assertEqual(con.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        con.close()
        self.assertEqual(self.c.get("/seguranca/backup/../../etc/passwd").status_code, 404)
        self.assertEqual(self.c.get("/seguranca/backup/evil.db").status_code, 404)

    @only_sqlite
    def test_automatic_daily_backup_created(self):
        self.assertTrue(any(b["kind"] == "auto" for b in gm_backups(self.app)))

    def test_json_export_has_all_data(self):
        r = self.c.get("/seguranca/exportar")
        self.assertEqual(r.status_code, 200)
        data = json.loads(r.data)
        self.assertEqual(len(data["debtors"]), 2)
        self.assertTrue(data["payments"] and data["audit_log"])
        self.assertNotIn("password", r.get_data(as_text=True).lower())

    def test_concurrent_payments_never_exceed_debt(self):
        import threading
        did = self.new_debtor("Concorrente", total="1.000,00")
        res = []

        def go():
            c = self.app.test_client()
            self.login(c)
            res.append(self.post(f"/devedores/{did}/pagamentos",
                                 {"amount": "300,00", "paid_date": date.today().isoformat(), "method": "PIX"},
                                 c=c).status_code)
        ts = [threading.Thread(target=go) for _ in range(5)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        d = self.debtor(did)
        self.assertLessEqual(d["paid_cents"], 100000)
        self.assertEqual(res.count(200), 3, res)
        self.assertEqual(d["paid_cents"], 90000)

    @only_pg
    def test_pg_rls_and_types(self):
        con = self.db()
        for t in ("users", "debtors", "payments", "expenses", "audit_log", "password_resets"):
            self.assertTrue(con.execute("SELECT relrowsecurity FROM pg_class WHERE oid = %s::regclass".replace("%s", "?"),
                                        (f"public.{t}",)).fetchone()[0], t)
        self.assertFalse(con.execute("SELECT has_table_privilege('anon','public.debtors','SELECT')").fetchone()[0])
        self.assertFalse(con.execute("SELECT has_table_privilege('authenticated','public.payments','SELECT')").fetchone()[0])
        con.close()
        with self.app.app_context():
            con = self.db()
            d = gm.all_debtors(con)[0]
            con.close()
        self.assertIsInstance(d["paid_cents"], int)

    def test_dashboard_has_new_blocks(self):
        html = self.c.get("/painel").get_data(as_text=True)
        self.assertIn("Quem mais deve", html)
        self.assertIn("Média mensal", html)
        self.assertIn("data-theme-toggle", html)

    def test_whatsapp_link_only_with_valid_phone(self):
        d = {"name": "Ana Souza", "contact": "(12) 99999-0000", "remaining_cents": 5000, "due_date": "2026-12-31"}
        link = gm.whatsapp_link(d)
        self.assertTrue(link.startswith("https://wa.me/5512999990000?text="))
        self.assertEqual(gm.whatsapp_link(dict(d, contact="sem telefone")), "")
        self.assertEqual(gm.whatsapp_link(dict(d, contact=None)), "")

    def test_pages_render(self):
        for url in ["/painel", "/devedores", "/historico", "/historico?aba=alteracoes", "/seguranca",
                    "/historico?aba=alteracoes&tipo=sistema"]:
            self.assertEqual(self.c.get(url).status_code, 200, url)
        self.assertEqual(self.c.get("/nao-existe").status_code, 404)


if __name__ == "__main__":
    unittest.main(verbosity=2)
