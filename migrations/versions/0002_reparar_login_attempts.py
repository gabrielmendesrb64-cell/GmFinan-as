"""Garante a existência de login_attempts em bancos já migrados.

Revision ID: 0002
Revises: 0001

Esta migração de reparo cobre o caso em que a revisão 0001 foi registrada
no Alembic, mas a tabela login_attempts foi removida ou não chegou a existir.
Ela não apaga nem altera registros existentes.
"""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not inspector.has_table("login_attempts"):
        op.create_table(
            "login_attempts",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("email", sa.String(length=255), nullable=False),
            sa.Column("ip_address", sa.String(length=64), nullable=False),
            sa.Column("kind", sa.String(length=20), nullable=False),
            sa.Column("success", sa.Boolean(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id", name="pk_login_attempts"),
        )
        inspector = sa.inspect(bind)

    existing_indexes = {
        index["name"] for index in inspector.get_indexes("login_attempts")
    }
    for index_name, column_name in (
        ("ix_login_attempts_created_at", "created_at"),
        ("ix_login_attempts_email", "email"),
        ("ix_login_attempts_ip_address", "ip_address"),
    ):
        if index_name not in existing_indexes:
            op.create_index(index_name, "login_attempts", [column_name], unique=False)


def downgrade():
    # Migração de reparo: não remove a tabela, pois ela também pertence à
    # estrutura original 0001 e pode conter dados legítimos.
    pass
