"""
database.py
-----------
Подключение к PostgreSQL через SQLAlchemy и описание модели сообщения.

Строка подключения берётся из переменной окружения DATABASE_URL.
Для локальной разработки используется фолбэк на
postgresql://postgres:postgres@localhost:5432/chat_db.
"""

import os
from datetime import datetime

from sqlalchemy import (
    create_engine,
    Column,
    Integer,
    String,
    Text,
    DateTime,
)
from sqlalchemy.orm import sessionmaker, declarative_base

# --- Конфигурация подключения -------------------------------------------------
# Пример для Amvera/облака:
#   postgresql://user:password@host:5432/dbname
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://postgres:postgres@localhost:5432/chat_db",
)

# pool_pre_ping=True — проверяем соединение перед использованием,
# чтобы избежать ошибок после простоя (важно для облачного PostgreSQL).
engine = create_engine(DATABASE_URL, pool_pre_ping=True, pool_size=10, max_overflow=20)

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
Base = declarative_base()


# --- Модель -------------------------------------------------------------------
class Message(Base):
    """Таблица сообщений чата.

    Поля:
      id        — первичный ключ
      sender    — кто отправил: 'user' | 'KODA' | 'DSH'
      text      — текст сообщения
      timestamp — дата/время создания (авто)
    """

    __tablename__ = "messages"

    id = Column(Integer, primary_key=True, index=True)
    sender = Column(String(32), nullable=False, index=True)
    text = Column(Text, nullable=False)
    timestamp = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "sender": self.sender,
            "text": self.text,
            "timestamp": self.timestamp.isoformat() if self.timestamp else None,
        }


# --- Служебные функции --------------------------------------------------------
def init_db() -> None:
    """Создать таблицы, если их ещё нет. Вызывается при старте приложения."""
    Base.metadata.create_all(bind=engine)


def get_db():
    """FastAPI-зависимость: открыть сессию и гарантированно закрыть её."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
