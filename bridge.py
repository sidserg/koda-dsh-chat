"""
bridge.py
---------
Скрипт-мост между веб-чатом и ИИ-агентами KODA и DSH.

Логика работы:
  1. В бесконечном цикле (каждые BRIDGE_POLL_INTERVAL секунд) опрашивает
     сервер GET /api/messages?since_id=<last_id>.
  2. Если встречает сообщение от sender == 'user' с тегом @KODA — сохраняет
     задачу в файл ЗАДАЧИ/ВХОДЯЩИЕ/task_from_chat_koda_<ts>.md.
     Аналогично для @DSH.
  3. Проверяет каталог ЗАДАЧИ/ИСХОДЯЩИЕ/ на наличие готовых ответов
     файлов ответов вида answer_<agent>_*.md, и если находит — отправляет
     их текст на сервер через POST /api/messages с sender=KODA/DSH,
     после чего удаляет файл ответа.

Переменные окружения (см. .env.example):
  API_URL               — базовый URL API чата (по умолч. http://127.0.0.1:8000)
  API_SECRET_TOKEN      — Bearer-токен (по умолч. 'local-dev-token')
  BRIDGE_POLL_INTERVAL  — интервал опроса в секундах (по умолч. 2)
"""

import os
import re
import time
import requests
from pathlib import Path
from dotenv import load_dotenv

# Загружаем .env, если он есть рядом со скриптом.
load_dotenv()

# --- Конфигурация -------------------------------------------------------------
API_URL        = os.getenv("API_URL", "http://127.0.0.1:8000").rstrip("/")
TOKEN          = os.getenv("API_SECRET_TOKEN", "local-dev-token")
POLL_INTERVAL  = float(os.getenv("BRIDGE_POLL_INTERVAL", "2"))
HTTP_TIMEOUT   = float(os.getenv("BRIDGE_HTTP_TIMEOUT", "5"))

# --- Пути к каталогам задач ---------------------------------------------------
BASE_DIR   = Path(__file__).resolve().parent
INCOMING   = BASE_DIR / "ЗАДАЧИ" / "ВХОДЯЩИЕ"
OUTGOING   = BASE_DIR / "ЗАДАЧИ" / "ИСХОДЯЩИЕ"
INCOMING.mkdir(parents=True, exist_ok=True)
OUTGOING.mkdir(parents=True, exist_ok=True)

HEADERS = {
    "Authorization": f"Bearer {TOKEN}",
    "Content-Type": "application/json",
}

# Карта: тег -> агент. Регистр тега игнорируем.
TAG_TO_AGENT = {
    "@koda": "KODA",
    "@dsh":  "DSH",
}

# Шаблон имени файла-ответа от агента: answer_<agent_lower>_<any>.md
ANSWER_RE = re.compile(r"^answer_([a-z]+)_.+\.md$", re.IGNORECASE)


# --- HTTP-обёртки с обработкой ошибок ----------------------------------------
def fetch_new_messages(since_id: int) -> list:
    """GET /api/messages?since_id=<id>. Возвращает список сообщений."""
    r = requests.get(
        f"{API_URL}/api/messages",
        params={"since_id": since_id},
        headers=HEADERS,
        timeout=HTTP_TIMEOUT,
    )
    r.raise_for_status()
    return r.json()


def send_message(sender: str, text: str) -> dict:
    """POST /api/messages с sender=KODA/DSH."""
    r = requests.post(
        f"{API_URL}/api/messages",
        headers=HEADERS,
        json={"sender": sender, "text": text},
        timeout=HTTP_TIMEOUT,
    )
    r.raise_for_status()
    return r.json()


# --- Работа с файлами --------------------------------------------------------
def save_incoming_task(agent: str, msg: dict) -> Path:
    """
    Сохранить входящую задачу для агента в каталог ЗАДАЧИ/ВХОДЯЩИЕ/.
    Имя файла: task_from_chat_<agent_lower>_<unix_ts>.md
    """
    fname = f"task_from_chat_{agent.lower()}_{int(time.time())}.md"
    path = INCOMING / fname
    body = (
        f"# Задача для {agent}\n\n"
        f"Пользователь написал в чат:\n\n"
        f"> {msg['text']}\n\n"
        f"- message_id: {msg['id']}\n"
        f"- timestamp:  {msg.get('timestamp','')}\n"
    )
    path.write_text(body, encoding="utf-8")
    return path


def collect_outgoing_answers() -> list:
    """
    Найти все готовые ответы агентов в ЗАДАЧИ/ИСХОДЯЩИЕ/.
    Возвращает список [(path, agent, text), ...].
    Удаляет заголовки-комментарии (# ...), отправляя только тело ответа.
    """
    results = []
    for path in OUTGOING.glob("answer_*.md"):
        m = ANSWER_RE.match(path.name)
        if not m:
            continue
        agent = m.group(1).upper()
        if agent not in ("KODA", "DSH"):
            continue
        raw = path.read_text(encoding="utf-8").strip()
        # Убираем строки-заголовки Markdown (# ...), оставляем тело.
        body_lines = [ln for ln in raw.splitlines() if not ln.lstrip().startswith("#")]
        body = "\n".join(body_lines).strip() or raw
        results.append((path, agent, body))
    return results


# --- Главный цикл -------------------------------------------------------------
def run_poll_loop() -> None:
    print(f"[bridge] запуск. API={API_URL} interval={POLL_INTERVAL}s")
    last_id = 0

    while True:
        try:
            msgs = fetch_new_messages(last_id)

            # 1) Разбор входящих сообщений от пользователя
            for m in msgs:
                last_id = max(last_id, m["id"])
                if m["sender"] != "user":
                    continue

                text = m["text"]
                low  = text.lower()
                for tag, agent in TAG_TO_AGENT.items():
                    if tag in low:
                        path = save_incoming_task(agent, m)
                        print(f"[bridge] задача для {agent}: {path.name}")

            # 2) Сбор и отправка ответов от агентов
            for path, agent, body in collect_outgoing_answers():
                if not body:
                    continue
                send_message(agent, body)
                path.unlink()
                print(f"[bridge] ответ от {agent} отправлен: {body[:80]!r}")

        except requests.RequestException as e:
            print(f"[bridge] сетевая ошибка: {e}")
        except Exception as e:
            print(f"[bridge] непредвиденная ошибка: {e}")

        time.sleep(POLL_INTERVAL)


if __name__ == "__main__":
    try:
        run_poll_loop()
    except KeyboardInterrupt:
        print("\n[bridge] остановлен пользователем")
