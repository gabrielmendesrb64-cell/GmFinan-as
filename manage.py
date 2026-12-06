#!/usr/bin/env python3
"""Utilitário de administração do GM Finanças.

Uso:
  python manage.py criar-admin        Cria o único usuário administrador
  python manage.py redefinir-senha    Define uma nova senha para o administrador
  python manage.py backup             Cria um backup do banco agora
  python manage.py dados-demo         Carrega dados fictícios para conhecer o sistema
"""
import getpass
import re
import sys
from datetime import date, timedelta

from werkzeug.security import generate_password_hash

from app import (MIN_PASSWORD, connect, create_app, iso_now, make_backup, today,
                 validate_new_password)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def ask_password():
    while True:
        pw = getpass.getpass(f"Senha (mínimo {MIN_PASSWORD} caracteres, com letras e números): ")
        confirm = getpass.getpass("Repita a senha: ")
        err = validate_new_password(pw, confirm)
        if err:
            print("  ->", err)
            continue
        return pw


def cmd_create_admin(app):
    con = connect(app.config["DATABASE"])
    try:
        if con.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
            print("Já existe um administrador. O sistema aceita apenas um usuário.\n"
                  "Para trocar a senha use: python manage.py redefinir-senha")
            return 1
        email = input("E-mail do administrador: ").strip().lower()
        if not EMAIL_RE.match(email):
            print("E-mail inválido.")
            return 1
        pw = ask_password()
        con.execute("INSERT INTO users(email, password_hash, created_at) VALUES(?,?,?)",
                    (email, generate_password_hash(pw), iso_now()))
        print(f"\nAdministrador criado: {email}\nAgora inicie o sistema e acesse /entrar.")
        return 0
    finally:
        con.close()


def cmd_reset_password(app):
    con = connect(app.config["DATABASE"])
    try:
        row = con.execute("SELECT id, email FROM users ORDER BY id LIMIT 1").fetchone()
        if not row:
            print("Nenhum administrador cadastrado. Use: python manage.py criar-admin")
            return 1
        print(f"Redefinindo a senha de {row['email']}")
        pw = ask_password()
        con.execute("UPDATE users SET password_hash=?, failed_attempts=0, locked_until=NULL WHERE id=?",
                    (generate_password_hash(pw), row["id"]))
        print("Senha redefinida com sucesso.")
        return 0
    finally:
        con.close()


def cmd_backup(app):
    with app.app_context():
        path = make_backup("manual")
    print("Backup criado:", path)
    return 0


DEMO = [
    # nome, contato, total, dias atrás da criação, dias até vencer (negativo = vencida), descrição, pagamentos[(dias atrás, valor, forma)]
    ("Rafael Almeida", "(12) 99812-3456", 10000, 140, 20, "Empréstimo para reforma da casa",
     [(95, 2000, "PIX"), (60, 1000, "PIX"), (21, 1500, "Transferência")]),
    ("Camila Ferreira", "camila.f@email.com", 4500, 100, -12, "Venda parcelada de notebook",
     [(70, 1500, "PIX")]),
    ("Bruno Tavares", "(11) 98700-1122", 2800, 75, 15, "Adiantamento de viagem", [(30, 2800, "Dinheiro")]),
    ("Juliana Rocha", "", 15000, 200, 60, "Empréstimo para abertura de loja",
     [(160, 3000, "Transferência"), (120, 3000, "Transferência"), (80, 3000, "PIX"), (40, 2000, "PIX")]),
    ("Marcos Vinícius Lima", "(12) 99111-4040", 1200, 50, -25, "Conserto do carro", []),
    ("Patrícia Nogueira", "(21) 97766-5544", 6000, 120, 30, "Empréstimo pessoal",
     [(90, 1000, "PIX"), (55, 1000, "PIX"), (20, 1000, "PIX")]),
    ("Eduardo Salles", "", 3200, 45, 10, "Mensalidade da faculdade", [(10, 800, "Dinheiro")]),
    ("Fernanda Castro", "(12) 98877-0099", 900, 180, -90, "Compra de móveis usados", [(150, 900, "PIX")]),
    ("Thiago Moreira", "(11) 95544-3322", 7500, 30, 90, "Sociedade — aporte inicial", []),
    ("Larissa Duarte", "larissa.d@email.com", 2000, 160, -5, "Empréstimo de emergência",
     [(110, 500, "PIX"), (45, 500, "PIX")]),
]


def cmd_demo(app):
    con = connect(app.config["DATABASE"])
    try:
        if con.execute("SELECT COUNT(*) FROM debtors").fetchone()[0]:
            print("O banco já possui devedores cadastrados; dados de demonstração não foram carregados.")
            return 1
    finally:
        con.close()
    with app.app_context():
        t = today()
        con = connect(app.config["DATABASE"])
        try:
            ts = iso_now()
            for name, contact, total, ago, due_in, desc, pays in DEMO:
                created = (t - timedelta(days=ago)).isoformat()
                cur = con.execute(
                    "INSERT INTO debtors(name,contact,total_cents,created_date,due_date,description,notes,created_at,updated_at)"
                    " VALUES(?,?,?,?,?,?,?,?,?) RETURNING id",
                    (name, contact or None, total * 100, created, (t + timedelta(days=due_in)).isoformat(),
                     desc, None, ts, ts))
                debtor_id = cur.fetchone()["id"]
                for days_ago, value, method in pays:
                    con.execute(
                        "INSERT INTO payments(debtor_id,amount_cents,paid_date,method,notes,created_at,updated_at)"
                        " VALUES(?,?,?,?,?,?,?)",
                        (debtor_id, value * 100, (t - timedelta(days=days_ago)).isoformat(), method, None, ts, ts))
        finally:
            con.close()
    print("Dados de demonstração carregados (10 devedores fictícios).")
    return 0


COMMANDS = {"criar-admin": cmd_create_admin, "redefinir-senha": cmd_reset_password,
            "backup": cmd_backup, "dados-demo": cmd_demo}

if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in COMMANDS:
        print(__doc__)
        sys.exit(2)
    _app = create_app()
    with _app.app_context():
        sys.exit(COMMANDS[sys.argv[1]](_app))
