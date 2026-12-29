from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker, declarative_base
from sqlalchemy import JSON, Column, Integer, String, Text, DateTime, ForeignKey
from datetime import datetime
import os

from .sqlite_config import configure_sqlite

DATABASE_URL = os.getenv("ASYNC_DATABASE_URL", "sqlite+aiosqlite:///./research.db")

async_engine = create_async_engine(DATABASE_URL, echo=False, future=True)
configure_sqlite(async_engine.sync_engine)
AsyncSessionLocal = sessionmaker(async_engine, class_=AsyncSession, expire_on_commit=False)
Base = declarative_base()

class ResearchSession(Base):
    __tablename__ = "sessions"
    id = Column(Integer, primary_key=True, index=True)
    topic = Column(String, nullable=False)
    status = Column(String, default="pending")
    created_at = Column(DateTime, default=datetime.utcnow)
    completed_at = Column(DateTime, nullable=True)
    special_instructions = Column(Text, nullable=True)
    final_report = Column(Text, nullable=True)
    claim_verification = Column(JSON, nullable=True)

class Source(Base):
    __tablename__ = "sources"
    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(Integer, ForeignKey("sessions.id"))
    title = Column(String)
    url = Column(String)
    snippet = Column(Text)
    publication_year = Column(String(4), nullable=True)
    link_status = Column(String, nullable=True)
    citation_metadata = Column(JSON, nullable=True)
    status = Column(String, default="pending")

class Article(Base):
    __tablename__ = "articles"
    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(Integer, ForeignKey("sessions.id"))
    content = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)

async def init_db():
    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # Graceful migration: add columns to existing tables
        from sqlalchemy import text
        try:
            await conn.execute(text("ALTER TABLE sessions ADD COLUMN completed_at DATETIME"))
        except Exception:
            pass
        try:
            await conn.execute(text("ALTER TABLE sessions ADD COLUMN special_instructions TEXT"))
        except Exception:
            pass  # Column already exists
        try:
            await conn.execute(text("ALTER TABLE sessions ADD COLUMN final_report TEXT"))
        except Exception:
            pass  # Column already exists

        columns = await conn.execute(text("PRAGMA table_info(sessions)"))
        if "claim_verification" not in {row[1] for row in columns}:
            await conn.execute(text("ALTER TABLE sessions ADD COLUMN claim_verification JSON"))

        source_columns = await conn.execute(text("PRAGMA table_info(sources)"))
        existing = {row[1] for row in source_columns}
        if "link_status" not in existing:
            await conn.execute(text("ALTER TABLE sources ADD COLUMN link_status VARCHAR"))
        if "citation_metadata" not in existing:
            await conn.execute(text("ALTER TABLE sources ADD COLUMN citation_metadata JSON"))
        if "publication_year" not in existing:
            await conn.execute(text("ALTER TABLE sources ADD COLUMN publication_year VARCHAR(4)"))
