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

from werkzeug.security import generate_password_hash  # noqa: E402

import app as gm  # noqa: E402

EMAIL, PASSWORD = "admin@teste.com", "SenhaForte123"
AJAX = {"X-Requested-With": "fetch", "Accept": "application/json"}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.app = gm.create_app({"DATA_DIR": self.tmp, "TESTING": True, "SECRET_KEY": "test"})
        con = gm.connect(self.app.config["DATABASE"])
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
        return gm.connect(self.app.config["DATABASE"])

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
        app2 = gm.create_app({"DATA_DIR": self.tmp, "TESTING": True, "SECRET_KEY": "test"})   # "reinício" do servidor
        c2 = app2.test_client()
        with c2.session_transaction() as s:
            s["csrf"] = "t"
        c2.post("/entrar", data={"email": EMAIL, "password": PASSWORD, "csrf_token": "t"})
        self.assertIn("Persistente Souza", c2.get("/devedores").get_data(as_text=True))
        raw = sqlite3.connect(self.app.config["DATABASE"])
        self.assertEqual(raw.execute("SELECT name FROM debtors").fetchone()[0], "Persistente Souza")
        raw.close()

    def test_db_constraints_reject_invalid_rows(self):
        did = self.new_debtor()
        con = self.db()
        with self.assertRaises(sqlite3.IntegrityError):
            con.execute("INSERT INTO payments(debtor_id,amount_cents,paid_date,method,created_at,updated_at) "
                        "VALUES(?,?,?,?,?,?)", (did, -5, "2026-01-01", "PIX", "x", "x"))
        with self.assertRaises(sqlite3.IntegrityError):
            con.execute("INSERT INTO payments(debtor_id,amount_cents,paid_date,method,created_at,updated_at) "
                        "VALUES(?,?,?,?,?,?)", (9999, 5, "2026-01-01", "PIX", "x", "x"))
        con.close()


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

    def test_automatic_daily_backup_created(self):
        self.assertTrue(any(b["kind"] == "auto" for b in gm_backups(self.app)))

    def test_pages_render(self):
        for url in ["/painel", "/devedores", "/historico", "/historico?aba=alteracoes", "/seguranca",
                    "/historico?aba=alteracoes&tipo=sistema"]:
            self.assertEqual(self.c.get(url).status_code, 200, url)
        self.assertEqual(self.c.get("/nao-existe").status_code, 404)


if __name__ == "__main__":
    unittest.main(verbosity=2)
