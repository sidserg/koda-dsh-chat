"""
main.py
-------
FastAPI-сервер для локального веб-чата между пользователем и ИИ-агентами
KODA и DSH.

Возможности:
  * GET  /                  — отдаёт HTML-страницу чата.
  * POST /api/messages      — сохранить сообщение и разослать всем WS-клиентам.
  * GET  /api/messages      — получить новые сообщения (since_id) для bridge.py.
  * WS   /ws                — real-time трансляция сообщений в браузер.

Безопасность:
  Вход выполняется по коду доступа (POST /api/login, переменная CHAT_ACCESS_CODE).
  В ответ на верный код сервер выдаёт Bearer-токен API_SECRET_TOKEN.
  Все API-эндпоинты (POST/GET /api/messages) и WebSocket защищены этим токеном.
  Токен берётся из переменной окружения API_SECRET_TOKEN
  (фолбэк 'local-dev-token' — только для локальной разработки).

Порт:
  Берётся из переменной окружения PORT.
  По умолчанию 8000 (локально), на Amvera обычно 80.
"""

import hmac
import os
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from dotenv import load_dotenv

# Локально читаем .env (на Amvera переменные приходят из окружения платформы).
# Вызов должен идти до импорта database.py — тот читает DATABASE_URL при импорте.
load_dotenv()

from fastapi import (
    FastAPI,
    WebSocket,
    WebSocketDisconnect,
    Depends,
    HTTPException,
    Header,
    Query,
    BackgroundTasks,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, constr
from sqlalchemy.orm import Session

from database import Message, SessionLocal, init_db, get_db

# --- Конфигурация -------------------------------------------------------------
API_SECRET_TOKEN = os.getenv("API_SECRET_TOKEN", "local-dev-token")
# Код доступа, который пользователь вводит на странице входа.
# Проверяется на сервере; взамен выдаётся API_SECRET_TOKEN (см. /api/login).
CHAT_ACCESS_CODE = os.getenv("CHAT_ACCESS_CODE", "007")
PORT = int(os.getenv("PORT", "8000"))

BASE_DIR = Path(__file__).parent
TEMPLATES_DIR = BASE_DIR / "templates"

ALLOWED_SENDERS = ("user", "KODA", "DSH")

# --- Приложение ---------------------------------------------------------------
app = FastAPI(title="KODA-DSH Chat", version="1.0.0")

# CORS для локальной разработки (фронт на 8000, при необходимости можно
# обращаться с других источников). В проде можно сузить список allow_origins.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# --- Менеджер WebSocket-соединений -------------------------------------------
class ConnectionManager:
    """Хранит активные WS-соединения и рассылает им сообщения."""

    def __init__(self) -> None:
        self.active: List[WebSocket] = []

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self.active.append(ws)

    def disconnect(self, ws: WebSocket) -> None:
        if ws in self.active:
            self.active.remove(ws)

    async def broadcast(self, payload: dict) -> None:
        """Разослать payload всем клиентам. Мёртвые соединения удаляем."""
        dead: List[WebSocket] = []
        for ws in self.active:
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)


manager = ConnectionManager()


# --- Pydantic-схемы -----------------------------------------------------------
class MessageIn(BaseModel):
    sender: constr(min_length=1, max_length=32)
    text: constr(min_length=1, max_length=5000)


class MessageOut(BaseModel):
    id: int
    sender: str
    text: str
    timestamp: datetime

    class Config:
        from_attributes = True


class LoginIn(BaseModel):
    """Тело запроса /api/login: код доступа, введённый пользователем."""

    code: constr(min_length=1, max_length=64)


# --- Авторизация --------------------------------------------------------------
def verify_token(authorization: Optional[str] = Header(None)) -> bool:
    """Dependency: проверяет заголовок 'Authorization: Bearer <token>'."""
    if not authorization:
        raise HTTPException(status_code=401, detail="Missing Authorization header")
    parts = authorization.split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise HTTPException(status_code=401, detail="Invalid Authorization scheme")
    if parts[1] != API_SECRET_TOKEN:
        raise HTTPException(status_code=403, detail="Invalid token")
    return True


@app.post("/api/login")
def login(payload: LoginIn) -> dict:
    """Проверяет код доступа и возвращает Bearer-токен для API.

    Код хранится в переменной окружения CHAT_ACCESS_CODE (по умолчанию '007').
    Сравнение идёт в константном времени, чтобы не утекала длина совпадения.
    """
    if not hmac.compare_digest(
        payload.code.encode("utf-8"), CHAT_ACCESS_CODE.encode("utf-8")
    ):
        raise HTTPException(status_code=401, detail="Invalid access code")
    return {"token": API_SECRET_TOKEN}


# --- Старт приложения ---------------------------------------------------------
@app.on_event("startup")
def on_startup() -> None:
    """Создаём таблицы при первом запуске."""
    init_db()


# --- Эндпоинты ----------------------------------------------------------------
@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    """Отдаём страницу чата (templates/index.html)."""
    html_path = TEMPLATES_DIR / "index.html"
    if not html_path.exists():
        raise HTTPException(status_code=404, detail="index.html not found")
    return HTMLResponse(html_path.read_text(encoding="utf-8"))


async def _broadcast_message(payload: dict) -> None:
    """Фоновая задача: рассылка сообщения через WebSocket."""
    await manager.broadcast(payload)


@app.post(
    "/api/messages",
    response_model=MessageOut,
    dependencies=[Depends(verify_token)],
)
async def post_message(
    msg: MessageIn,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
) -> Message:
    """
    Принимает JSON {"sender": "user|KODA|DSH", "text": "..."}.
    Сохраняет в БД и асинхронно рассылает всем WebSocket-клиентам.
    """
    if msg.sender not in ALLOWED_SENDERS:
        raise HTTPException(
            status_code=400,
            detail=f"sender must be one of {ALLOWED_SENDERS}",
        )

    row = Message(sender=msg.sender, text=msg.text)
    db.add(row)
    db.commit()
    db.refresh(row)

    # Рассылка идёт в фоне, чтобы не блокировать HTTP-ответ.
    background_tasks.add_task(_broadcast_message, row.as_dict())
    return row


@app.get(
    "/api/messages",
    response_model=List[MessageOut],
    dependencies=[Depends(verify_token)],
)
def list_messages(
    since_id: int = Query(0, ge=0),
    limit: int = Query(200, ge=1, le=1000),
    db: Session = Depends(get_db),
) -> List[Message]:
    """
    Возвращает сообщения с id > since_id, отсортированные по возрастанию id.
    Используется bridge.py для опроса новых сообщений.
    """
    return (
        db.query(Message)
        .filter(Message.id > since_id)
        .order_by(Message.id.asc())
        .limit(limit)
        .all()
    )


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket, token: Optional[str] = Query(None)) -> None:
    """
    WebSocket-эндпоинт.
    Токен передаётся query-параметром: /ws?token=<API_SECRET_TOKEN>.
    При подключении выгружает последние 50 сообщений (история),
    далее держит соединение открытым и получает широковещательные рассылки.
    """
    # Без валидного токена соединение не принимаем (код 1008 — policy violation).
    if token is None or not hmac.compare_digest(
        token.encode("utf-8"), API_SECRET_TOKEN.encode("utf-8")
    ):
        await ws.close(code=1008)
        return

    await manager.connect(ws)

    # Отправляем последние 50 сообщений для отображения истории в чате.
    db = SessionLocal()
    try:
        rows = (
            db.query(Message)
            .order_by(Message.id.desc())
            .limit(50)
            .all()
        )
        for r in reversed(rows):  # от старых к новым
            await ws.send_json(r.as_dict())
    except Exception as e:
        # Не рвём соединение при ошибке чтения истории — логируем в stderr.
        print(f"[ws] history error: {e}")
    finally:
        db.close()

    # Держим соединение: читаем входящие текстовые сообщения (keep-alive).
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(ws)
    except Exception:
        manager.disconnect(ws)


# --- Точка входа (для запуска `python main.py`) ------------------------------
if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=PORT, reload=False)
