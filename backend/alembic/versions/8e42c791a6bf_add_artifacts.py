"""Add durable object-backed artifacts.

Revision ID: 8e42c791a6bf
Revises: da17ae5221c5
Create Date: 2026-07-19
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "8e42c791a6bf"
down_revision: Union[str, None] = "da17ae5221c5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column("reports", "file_path", existing_type=sa.String(), nullable=True)
    op.alter_column("reports", "extracted_data_path", existing_type=sa.String(), nullable=True)
    report_columns = {
        column["name"] for column in sa.inspect(op.get_bind()).get_columns("reports")
    }
    if "ml_data_path" in report_columns:
        op.alter_column(
            "reports", "ml_data_path", existing_type=sa.String(), nullable=True
        )
    else:
        op.add_column("reports", sa.Column("ml_data_path", sa.String(), nullable=True))
    op.alter_column("reports", "excel_path", existing_type=sa.String(), nullable=True)
    op.create_table(
        "artifacts",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("report_id", sa.Integer(), nullable=False),
        sa.Column("artifact_type", sa.String(length=100), nullable=False),
        sa.Column("storage_key", sa.String(), nullable=False),
        sa.Column("content_type", sa.String(), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("checksum", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["report_id"], ["reports.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("report_id", "artifact_type", name="uq_artifacts_report_type"),
        sa.UniqueConstraint("storage_key"),
    )
    op.create_index(op.f("ix_artifacts_report_id"), "artifacts", ["report_id"], unique=False)
    op.create_index(op.f("ix_artifacts_user_id"), "artifacts", ["user_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_artifacts_user_id"), table_name="artifacts")
    op.drop_index(op.f("ix_artifacts_report_id"), table_name="artifacts")
    op.drop_table("artifacts")
    op.alter_column("reports", "file_path", existing_type=sa.String(), nullable=False)
