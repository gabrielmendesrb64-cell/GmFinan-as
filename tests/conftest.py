"""Configuração dos testes automatizados.

Por padrão os testes usam SQLite em memória (rápido). Para testar no
PostgreSQL de verdade, defina TEST_DATABASE_URL antes de rodar o pytest:

    TEST_DATABASE_URL=postgresql://usuario:senha@localhost/gm_test pytest
"""
import contextvars
import re
from datetime import date

import pytest
from flask import has_app_context
from flask.testing import FlaskClient

from app import create_app
from app.extensions import db as _db


class IsolatedClient(FlaskClient):
    """Cada requisição roda em um contexto novo, como num servidor real.

    Sem isso, o Flask reaproveitaria o contexto do teste entre requisições de
    clientes diferentes e mascararia erros de sessão/isolamento.
    """

    def open(self, *args, **kwargs):
        response = contextvars.Context().run(super().open, *args, **kwargs)
        if has_app_context():
            _db.session.expire_all()  # o teste passa a ver os dados atualizados
        return response


@pytest.fixture()
def app():
    app = create_app("testing")
    app.test_client_class = IsolatedClient
    with app.app_context():
        _db.drop_all()
        _db.create_all()
        yield app
        _db.session.remove()
        _db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


def register(client, name="Ana Teste", email="ana@example.com", password="senha1234"):
    return client.post("/cadastro", data={"name": name, "email": email, "password": password, "confirm": password},
                       follow_redirects=True)


def login(client, email="ana@example.com", password="senha1234"):
    return client.post("/login", data={"email": email, "password": password}, follow_redirects=True)


def logout(client):
    return client.post("/logout", follow_redirects=True)


def create_debtor(client, name="João da Silva", amount="5.000,00", phone="(11) 98888-7777", loan_date=None, **extra):
    data = {
        "full_name": name, "phone": phone, "cpf": "", "description": "Empréstimo pessoal", "notes": "",
        "amount": amount, "loan_date": (loan_date or date(2026, 1, 10)).isoformat(), "due_date": "", "debt_notes": "",
    }
    data.update(extra)
    resp = client.post("/pessoas/nova", data=data)
    assert resp.status_code == 302, resp.get_data(as_text=True)[:2000]
    debtor_id = int(re.search(r"/pessoas/(\d+)", resp.headers["Location"]).group(1))
    return debtor_id


@pytest.fixture()
def helpers():
    class H:
        pass
    h = H()
    h.register, h.login, h.logout, h.create_debtor = register, login, logout, create_debtor
    return h
