"""Create the queue tables: users, courses, course_members, office_hours_sessions, queue_entries.

Revision ID: 0001
Revises:
Created: 2026-12-16 17:08:21.006812
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("email = lower(email)", name=op.f("ck_users_email_lowercase")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
        sa.UniqueConstraint("email", name=op.f("uq_users_email")),
    )
    op.create_table(
        "courses",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("code", sa.String(length=20), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("term", sa.String(length=40), nullable=False),
        sa.Column("join_code", sa.String(length=16), nullable=False),
        sa.Column("created_by", sa.BigInteger(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f("fk_courses_created_by_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_courses")),
        sa.UniqueConstraint("join_code", name=op.f("uq_courses_join_code")),
    )
    op.create_table(
        "course_members",
        sa.Column("course_id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "role",
            sa.Enum(
                "student",
                "ta",
                "instructor",
                name="role",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["course_id"],
            ["courses.id"],
            name=op.f("fk_course_members_course_id_courses"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_course_members_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("course_id", "user_id", name=op.f("pk_course_members")),
    )
    op.create_index(op.f("ix_course_members_user_id"), "course_members", ["user_id"], unique=False)
    op.create_table(
        "office_hours_sessions",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("course_id", sa.BigInteger(), nullable=False),
        sa.Column("opened_by", sa.BigInteger(), nullable=False),
        sa.Column(
            "opened_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "closed_at IS NULL OR closed_at >= opened_at",
            name=op.f("ck_office_hours_sessions_closed_after_opened"),
        ),
        sa.ForeignKeyConstraint(
            ["course_id"],
            ["courses.id"],
            name=op.f("fk_office_hours_sessions_course_id_courses"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["opened_by"], ["users.id"], name=op.f("fk_office_hours_sessions_opened_by_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_office_hours_sessions")),
    )
    op.create_index(
        "uq_office_hours_sessions_one_open_per_course",
        "office_hours_sessions",
        ["course_id"],
        unique=True,
        postgresql_where=sa.text("closed_at IS NULL"),
    )
    op.create_table(
        "queue_entries",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("session_id", sa.BigInteger(), nullable=False),
        sa.Column("student_id", sa.BigInteger(), nullable=False),
        sa.Column("topic", sa.String(length=200), nullable=False),
        sa.Column(
            "place",
            sa.Enum(
                "in_person",
                "zoom",
                name="place",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum(
                "waiting",
                "called",
                "helped",
                "no_show",
                "left",
                name="status",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            server_default="waiting",
            nullable=False,
        ),
        sa.Column(
            "joined_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("called_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("called_by", sa.BigInteger(), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(finished_at IS NOT NULL) = (status IN ('helped', 'no_show', 'left'))",
            name=op.f("ck_queue_entries_finished_at_matches_status"),
        ),
        sa.CheckConstraint("btrim(topic) <> ''", name=op.f("ck_queue_entries_topic_not_blank")),
        sa.CheckConstraint(
            "status NOT IN ('called', 'helped', 'no_show') OR called_at IS NOT NULL",
            name=op.f("ck_queue_entries_called_statuses_have_called_at"),
        ),
        sa.CheckConstraint(
            "(called_at IS NULL) = (called_by IS NULL)",
            name=op.f("ck_queue_entries_called_at_and_by_together"),
        ),
        sa.ForeignKeyConstraint(
            ["called_by"], ["users.id"], name=op.f("fk_queue_entries_called_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["office_hours_sessions.id"],
            name=op.f("fk_queue_entries_session_id_office_hours_sessions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["student_id"],
            ["users.id"],
            name=op.f("fk_queue_entries_student_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_queue_entries")),
    )
    op.create_index(
        "ix_queue_entries_waiting_order",
        "queue_entries",
        ["session_id", "joined_at", "id"],
        unique=False,
        postgresql_where=sa.text("status = 'waiting'"),
    )
    op.create_index(
        "uq_queue_entries_one_active_spot",
        "queue_entries",
        ["session_id", "student_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('waiting', 'called')"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_queue_entries_one_active_spot",
        table_name="queue_entries",
        postgresql_where=sa.text("status IN ('waiting', 'called')"),
    )
    op.drop_index(
        "ix_queue_entries_waiting_order",
        table_name="queue_entries",
        postgresql_where=sa.text("status = 'waiting'"),
    )
    op.drop_table("queue_entries")
    op.drop_index(
        "uq_office_hours_sessions_one_open_per_course",
        table_name="office_hours_sessions",
        postgresql_where=sa.text("closed_at IS NULL"),
    )
    op.drop_table("office_hours_sessions")
    op.drop_index(op.f("ix_course_members_user_id"), table_name="course_members")
    op.drop_table("course_members")
    op.drop_table("courses")
    op.drop_table("users")
