"""SQLAlchemy engine and session factory."""
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from typing import Generator

from backend.app.core.config import settings

# Create engine — Supabase requires SSL, psycopg2 handles it via URL
engine = create_engine(
    settings.DATABASE_URL,
    pool_pre_ping=True,       # Verify connections before use
    pool_size=5,
    max_overflow=10,
    echo=settings.DEBUG,      # Log SQL when DEBUG=True
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency — provide one DB session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
