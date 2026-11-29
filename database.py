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

from dotenv import load_dotenv
from sqlalchemy import (
    create_engine,
    Column,
    Integer,
    String,
    Text,
    DateTime,
)
from sqlalchemy.orm import sessionmaker, declarative_base

# .env читается только локально; на Amvera переменные приходят из окружения.
load_dotenv()


def normalize_database_url(raw: str) -> str:
    """Привести строку подключения к виду, который понимает SQLAlchemy 2.x.

    При копировании DATABASE_URL на платформы часто попадают:
      * префикс ``postgres://`` (SQLAlchemy 2.x его больше не поддерживает
        и падает с ошибкой "Can't load plugin: sqlalchemy.dialects:postgres");
      * префикс ``psql://``;
      * пробелы/переводы строк по краям.
    """
    url = (raw or "").strip().strip('"').strip("'")
    for prefix in ("postgres://", "psql://"):
        if url.startswith(prefix):
            url = "postgresql://" + url[len(prefix):]
            break
    return _repair_missing_at(url)


def _repair_missing_at(url: str) -> str:
    """Восстановить потерянный разделитель '@' между паролем и хостом.

    При вставке строки в переменные Amvera символ '@' иногда теряется,
    и значение выглядит так::

        postgresql://user:secret00731415926cnpg-chat-postgres-rw:5432/db

    SQLAlchemy тогда читает ``00731415926cnpg-chat-postgres-rw:5432``
    как порт и падает с ValueError. У managed-PostgreSQL в Amvera хост
    всегда начинается с ``cnpg-``, поэтому разделитель можно вернуть.
    """
    prefix = "postgresql://"
    if not url.startswith(prefix):
        return url

    authority, sep, tail = url[len(prefix):].partition("/")
    if "@" in authority or "cnpg-" not in authority:
        return url

    idx = authority.find("cnpg-")
    if idx <= 0:
        return url

    return prefix + authority[:idx] + "@" + authority[idx:] + sep + tail


# --- Конфигурация подключения -------------------------------------------------
# Пример для Amvera/облака:
#   postgresql://user:password@host:5432/dbname
DATABASE_URL = normalize_database_url(
    os.getenv(
        "DATABASE_URL",
        "postgresql://postgres:postgres@localhost:5432/chat_db",
    )
)

# pool_pre_ping=True — проверяем соединение перед использованием,
# чтобы избежать ошибок после простоя (важно для облачного PostgreSQL).
# pool_recycle — переоткрывать соединения старше 30 минут.
# Размеры пула вынесены в переменные окружения: у облачных PostgreSQL
# есть лимит одновременных подключений.
engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    pool_recycle=1800,
    pool_size=int(os.getenv("DB_POOL_SIZE", "5")),
    max_overflow=int(os.getenv("DB_MAX_OVERFLOW", "5")),
)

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
