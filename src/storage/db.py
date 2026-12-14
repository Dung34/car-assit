"""Database factories. Settings are supplied by the CLI or API composition root."""

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from alembic.util import CommandError
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session, sessionmaker

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"


def make_engine(database_url: str) -> Engine:
    if not database_url:
        raise ValueError("DATABASE_URL is required")
    return create_engine(database_url, pool_pre_ping=True, hide_parameters=True)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)


def schema_error(engine: Engine) -> str | None:
    """Lý do không được ghi khi DB khác migration với code (DB chung: một máy chạy code cũ hoặc
    chưa migrate sẽ ghi sai schema); None khi khớp."""
    script = ScriptDirectory.from_config(Config(str(ALEMBIC_INI)))
    head = script.get_current_head()
    with engine.connect() as connection:
        try:
            current = connection.execute(text("SELECT version_num FROM alembic_version")).scalar()
        except ProgrammingError:
            current = None
    if current == head:
        return None
    if current is not None:
        try:
            script.get_revision(current)
        except CommandError:
            return f"DB ở migration {current}, code chỉ biết tới {head}: cập nhật code (git pull)"
    return f"DB ở migration {current}, code cần {head}: backup rồi chạy alembic upgrade head"
