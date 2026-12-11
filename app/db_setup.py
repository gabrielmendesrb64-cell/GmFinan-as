"""
Preparação AUTOMÁTICA, SEGURA e IDEMPOTENTE do banco de dados.

Roda sozinha toda vez que o servidor inicia (gunicorn.conf.py -> on_starting)
e também pode ser chamada pelo terminal com:  flask prepare-db

O que ela faz, nesta ordem:
  1. Espera o banco responder (tenta de novo algumas vezes se o Supabase
     estiver acordando) e explica em português falhas como senha errada.
  2. Pega um "cadeado" no PostgreSQL (advisory lock) para que dois servidores
     nunca migrem o banco ao mesmo tempo.
  3. Aplica as migrations pendentes (Alembic / Flask-Migrate).
     - Banco vazio: cria tudo do zero.
     - Banco criado sem controle de versão: cria o que falta e registra a versão.
  4. Confere TODAS as tabelas e índices dos modelos e cria os que faltarem
     (ex.: alguém apagou a tabela login_attempts no Supabase).
  5. Verifica se tabelas, colunas e versão do banco batem com o código.
  6. Cria a conta do administrador (ADMIN_EMAIL/ADMIN_PASSWORD) se não existir.

O que ela NUNCA faz: apagar tabelas, apagar dados, recriar o banco ou alterar
contas existentes. Rodar 1 ou 100 vezes dá o mesmo resultado.
"""
import os
import re
import time
from contextlib import contextmanager

from flask import current_app
from sqlalchemy import inspect, text
from sqlalchemy.exc import InterfaceError, OperationalError

from .extensions import db

# Número fixo do "cadeado" do GM FINANÇAS no PostgreSQL (qualquer inteiro serve).
ADVISORY_LOCK_KEY = 48_291_731
MIGRATIONS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "migrations")

# Erros que não adianta repetir (configuração errada).
PERMANENT_ERRORS = ("password authentication failed", "tenant or user not found", "does not exist",
                    "could not translate host name", "name or service not known", "invalid dsn",
                    "invalid connection option")


class DatabaseSetupError(RuntimeError):
    """Falha na preparação do banco, com mensagem clara em português."""


def db_error_hint(message):
    """Explica em português as falhas de conexão mais comuns (sem expor a senha)."""
    m = (message or "").lower()
    if "password authentication failed" in m:
        return ("CAUSA: senha do banco incorreta na DATABASE_URL. Confira se trocou [YOUR-PASSWORD] pela senha real "
                "(sem colchetes) e se a senha não tem caracteres especiais como @ # / ? sem codificação. "
                "No Supabase use o usuário postgres.SEU_PROJETO na URL do pooler.")
    if "tenant or user not found" in m:
        return "CAUSA: usuário errado. No pooler do Supabase o usuário é postgres.SEU_PROJETO (com o ponto)."
    if "could not translate host name" in m or "name or service not known" in m:
        return "CAUSA: endereço (host) do banco errado na DATABASE_URL."
    if "timeout" in m or "timed out" in m or "network is unreachable" in m:
        return ("CAUSA: o servidor não alcançou o banco. No Supabase use a URL do 'Session pooler' "
                "(a conexão direta exige IPv6, que o Render não tem).")
    if "connection refused" in m:
        return "CAUSA: o servidor do banco recusou a conexão (endereço/porta errados ou banco desligado)."
    if "does not exist" in m and "database" in m:
        return ("CAUSA: o nome do banco no final da DATABASE_URL não existe "
                "(no Supabase ele é 'postgres'; confira se não sobrou texto colado depois da URL).")
    if "ssl" in m:
        return "CAUSA: problema de SSL. Adicione ?sslmode=require ao final da DATABASE_URL."
    return "Confira a variável DATABASE_URL."


# ---------------------------------------------------------------- etapas
def wait_for_database(engine, log, attempts=6):
    """Testa a conexão; tenta de novo com espera crescente se for falha temporária."""
    delay = 2
    for attempt in range(1, attempts + 1):
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            if attempt > 1:
                log(f"Banco respondeu na tentativa {attempt}.")
            return
        except (OperationalError, InterfaceError) as exc:
            msg = str(exc)
            permanent = any(p in msg.lower() for p in PERMANENT_ERRORS)
            if permanent or attempt == attempts:
                raise DatabaseSetupError(f"Não foi possível conectar ao banco. {db_error_hint(msg)}") from None
            log(f"Banco ainda não respondeu (tentativa {attempt}/{attempts}); nova tentativa em {delay}s...")
            time.sleep(delay)
            delay = min(delay * 2, 15)


def _uses_transaction_pooler(engine):
    return engine.url.port == 6543  # Supabase "Transaction pooler" não mantém sessão


@contextmanager
def migration_lock(engine, log):
    """Cadeado no PostgreSQL: só um servidor por vez prepara o banco."""
    if engine.dialect.name != "postgresql" or _uses_transaction_pooler(engine):
        yield
        return
    conn = engine.connect()
    try:
        conn.execute(text("SELECT pg_advisory_lock(:k)"), {"k": ADVISORY_LOCK_KEY})
        conn.commit()
        yield
    finally:
        try:
            conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": ADVISORY_LOCK_KEY})
            conn.commit()
        finally:
            conn.close()


def _alembic_config():
    migrate_ext = current_app.extensions["migrate"]
    return migrate_ext.migrate.get_config(MIGRATIONS_DIR)


def _current_revision(engine):
    from alembic.migration import MigrationContext

    with engine.connect() as conn:
        return MigrationContext.configure(conn).get_current_revision()


def _head_revision(config):
    from alembic.script import ScriptDirectory

    return ScriptDirectory.from_config(config).get_current_head()


def _model_tables():
    return db.metadata.sorted_tables


def run_migrations(engine, log):
    """Aplica migrations pendentes sem nunca apagar dados."""
    from alembic import command

    config = _alembic_config()
    head = _head_revision(config)
    current = _current_revision(engine)
    existing = set(inspect(engine).get_table_names())
    app_tables = {t.name for t in _model_tables()}

    if current is None and existing & app_tables:
        # Tabelas criadas fora das migrations (ex.: manualmente ou por create_all).
        # Cria só o que falta e registra a versão atual, sem tocar nos dados.
        log("Banco sem controle de versão, mas com tabelas existentes: conferindo compatibilidade.")
        quarantine_incompatible_tables(engine, log)
        create_missing_tables(engine, log)
        command.stamp(config, "head")
        log(f"Versão do banco registrada como {head}.")
        return

    if current == head:
        log(f"Migrations em dia (versão {head}). Nada a aplicar.")
        return

    log(f"Aplicando migrations: {current or 'banco vazio'} -> {head} ...")
    command.upgrade(config, "head")
    log("Migrations aplicadas com sucesso.")


def _incompatible_tables(engine):
    """Tabelas existentes (do sistema) que não têm todas as colunas esperadas."""
    insp = inspect(engine)
    existing = set(insp.get_table_names())
    bad = {}
    for table in _model_tables():
        if table.name in existing:
            cols = {c["name"] for c in insp.get_columns(table.name)}
            missing = [c.name for c in table.columns if c.name not in cols]
            if missing:
                bad[table.name] = missing
    return bad


def quarantine_incompatible_tables(engine, log):
    """Tabelas antigas com estrutura diferente NÃO são apagadas: vão (com todos os dados,
    índices e relações) para um schema de backup chamado gmf_backup_AAAAMMDDHHMMSS.
    Depois o sistema cria as tabelas corretas do zero."""
    bad = _incompatible_tables(engine)
    if not bad:
        return
    if engine.dialect.name != "postgresql":
        raise DatabaseSetupError("Tabelas existentes com estrutura incompatível: "
                                 + "; ".join(f"{t} sem {', '.join(c)}" for t, c in bad.items()))
    existing = set(inspect(engine).get_table_names())
    schema = "gmf_backup_" + time.strftime("%Y%m%d%H%M%S")
    log("ATENÇÃO: tabelas antigas incompatíveis encontradas: "
        + "; ".join(f"{t} (faltam {', '.join(c)})" for t, c in bad.items()))
    with engine.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
        for table in _model_tables():
            if table.name in existing:
                conn.execute(text(f'ALTER TABLE public."{table.name}" SET SCHEMA "{schema}"'))
    log(f"As tabelas antigas foram movidas, com todos os dados, para o schema '{schema}' (nada foi apagado). "
        "Novas tabelas corretas serão criadas.")


def create_missing_tables(engine, log):
    """Cria tabelas e índices dos modelos que não existirem. Nunca altera os existentes."""
    insp = inspect(engine)
    existing = set(insp.get_table_names())
    missing = [t for t in _model_tables() if t.name not in existing]
    if missing:
        db.metadata.create_all(bind=engine, tables=missing, checkfirst=True)
        log("Tabelas que faltavam foram criadas: " + ", ".join(t.name for t in missing) + ".")

    insp = inspect(engine)
    for table in _model_tables():
        if table in missing:
            continue
        existing_idx = {i["name"] for i in insp.get_indexes(table.name)}
        existing_idx |= {u["name"] for u in insp.get_unique_constraints(table.name)}
        for index in table.indexes:
            if index.name not in existing_idx:
                index.create(bind=engine, checkfirst=True)
                log(f"Índice que faltava foi criado: {index.name}.")


def verify_schema(engine):
    """Confere se o banco tem tudo o que o código precisa. Lança erro claro se não tiver."""
    problems = []
    insp = inspect(engine)
    existing = set(insp.get_table_names())
    for table in _model_tables():
        if table.name not in existing:
            problems.append(f"tabela '{table.name}' não existe")
            continue
        cols = {c["name"] for c in insp.get_columns(table.name)}
        missing_cols = [c.name for c in table.columns if c.name not in cols]
        if missing_cols:
            problems.append(f"tabela '{table.name}' sem as colunas: {', '.join(missing_cols)}")

    head = _head_revision(_alembic_config())
    current = _current_revision(engine)
    if current != head:
        problems.append(f"versão do banco ({current}) diferente da versão do código ({head})")

    if problems:
        raise DatabaseSetupError(
            "O banco não está com a estrutura esperada: " + "; ".join(problems) + ". "
            "Nenhum dado foi apagado. Se você alterou os modelos, crie uma migration com "
            "'flask db migrate' e publique de novo."
        )


def ensure_admin_account(log):
    """Cria a conta do dono (ADMIN_EMAIL/ADMIN_PASSWORD) apenas se ela ainda não existir."""
    from .models import User

    email = (os.environ.get("ADMIN_EMAIL") or "").strip().lower()
    password = os.environ.get("ADMIN_PASSWORD") or ""
    name = (os.environ.get("ADMIN_NAME") or "Administrador").strip() or "Administrador"
    if not email or not password:
        log("ADMIN_EMAIL/ADMIN_PASSWORD não definidos: nenhuma conta criada automaticamente.")
        return "skipped"
    if db.session.scalar(db.select(User.id).where(User.email == email)):
        log(f"Conta {email} já existe — mantida sem alterações.")
        return "exists"
    if len(password) < 8 or not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        # Não derruba o site: só avisa. O dono ainda pode criar a conta pela tela de cadastro.
        log("ATENÇÃO: ADMIN_PASSWORD fraca (use 8+ caracteres com letras e números). Conta NÃO criada.")
        return "weak"
    user = User(name=name, email=email, is_admin=True)
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    log(f"Conta do administrador {email} criada. Ela fica salva no banco permanentemente.")
    return "created"


# ---------------------------------------------------------------- orquestração
def prepare_database(app, log=None):
    """Executa todas as etapas. Lança DatabaseSetupError com mensagem clara se algo falhar."""
    log = log or (lambda msg: app.logger.info(msg))
    with app.app_context():
        engine = db.engine
        try:
            backend = engine.url.get_backend_name()
            log(f"Preparando banco de dados ({backend} em {engine.url.host or 'arquivo local'})...")
            wait_for_database(engine, log)
            with migration_lock(engine, log):
                try:
                    run_migrations(engine, log)
                    create_missing_tables(engine, log)
                    verify_schema(engine)
                except DatabaseSetupError:
                    raise
                except (OperationalError, InterfaceError) as exc:
                    raise DatabaseSetupError(f"Conexão perdida durante a preparação. {db_error_hint(str(exc))}") from None
                except Exception as exc:  # noqa: BLE001
                    detail = str(exc).splitlines()[0][:300]
                    raise DatabaseSetupError(
                        f"Falha ao aplicar migrations ({type(exc).__name__}: {detail}). "
                        "Nenhum dado foi apagado: cada migration roda dentro de uma transação."
                    ) from None
            log("Estrutura do banco conferida: todas as tabelas, colunas e índices estão corretos.")
            ensure_admin_account(log)
        finally:
            db.session.remove()
            if engine.dialect.name == "postgresql":
                engine.dispose()  # não deixa conexões abertas para os processos filhos do gunicorn
    return True


def run_startup_preparation(logger):
    """Chamado pelo gunicorn antes de abrir o site. Retorna True/False."""
    if os.environ.get("SKIP_DB_SETUP", "").strip().lower() in ("1", "true", "yes", "sim"):
        logger.info("GM FINANÇAS: SKIP_DB_SETUP ativo — preparação automática do banco ignorada.")
        return True

    def log(msg):
        logger.info("GM FINANÇAS: %s", msg)

    try:
        from . import create_app

        app = create_app()
        prepare_database(app, log)
        logger.info("GM FINANÇAS: banco pronto. Iniciando o site.")
        return True
    except DatabaseSetupError as exc:
        reason = str(exc)
    except Exception as exc:  # noqa: BLE001 - ex.: ConfigError (SECRET_KEY/DATABASE_URL)
        reason = f"{type(exc).__name__}: {str(exc).splitlines()[0][:300] if str(exc) else ''}"
    bar = "=" * 72
    logger.error(
        "\n%s\nGM FINANÇAS: O SITE NÃO FOI INICIADO — falha ao preparar o banco de dados.\n%s\n%s",
        bar, reason, bar,
    )
    return False
