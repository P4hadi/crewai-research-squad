from sqlalchemy import create_engine, Column, Integer, String, Text, DateTime, ForeignKey
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, relationship
from datetime import datetime
import os

from .sqlite_config import configure_sqlite

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./research.db")

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
configure_sqlite(engine)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

class ResearchSession(Base):
    __tablename__ = "sessions"
    id = Column(Integer, primary_key=True, index=True)
    topic = Column(String, nullable=False)
    status = Column(String, default="pending")  # pending, awaiting_approval, writing, completed, failed
    created_at = Column(DateTime, default=datetime.utcnow)

class Source(Base):
    __tablename__ = "sources"
    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(Integer, ForeignKey("sessions.id"))
    title = Column(String)
    url = Column(String)
    snippet = Column(Text)
    status = Column(String, default="pending") # pending, approved, rejected

    session = relationship("ResearchSession", backref="sources")

class Article(Base):
    __tablename__ = "articles"
    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(Integer, ForeignKey("sessions.id"))
    content = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)

def init_db():
    Base.metadata.create_all(bind=engine)
