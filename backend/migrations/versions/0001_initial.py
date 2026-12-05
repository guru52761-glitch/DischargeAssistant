"""Baseline schema — reflects app/db/models.py (DATABASE_SCHEMA.md).

The dev boot path uses metadata.create_all(); this migration exists for
PostgreSQL deployments. Generate the full revision with:
    alembic revision --autogenerate -m "schema"   (against an empty database)
"""

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    from app.db import models  # noqa: F401
    from app.db.base import Base
    from app.db.session import engine

    Base.metadata.create_all(bind=engine)


def downgrade() -> None:
    from app.db.base import Base
    from app.db.session import engine

    Base.metadata.drop_all(bind=engine)
