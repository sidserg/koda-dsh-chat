# Локальный веб-чат для общения пользователя с ИИ-агентами KODA и DSH

Простой локальный веб-чат на **FastAPI + PostgreSQL + WebSocket**, рассчитанный на 10+
одновременных пользователей. Может запускаться локально, а затем переносится в облако
**Amvera** без изменения кода (порт берётся из переменной окружения `PORT`).

## Возможности

- Real-time обновление интерфейса через WebSocket.
- История сообщений хранится в PostgreSQL.
- API защищён Bearer-токеном (`API_SECRET_TOKEN`).
- Скрипт-мост `bridge.py` пересылает сообщения пользователя с тегами `@KODA` / `@DSH`
  в каталог `ЗАДАЧИ/ВХОДЯЩИЕ/` и отправляет ответы агентов обратно в чат.

## Структура проекта

```
chat_project/
├── main.py              # FastAPI-сервер, WebSocket, API
├── database.py          # SQLAlchemy-модели, подключение к PostgreSQL
├── bridge.py            # Скрипт-мост (опрос сервера + эмуляция агентов)
├── requirements.txt     # Зависимости
├── Dockerfile           # Деплой через Docker (локально и на Amvera)
├── amvera.yml           # Конфигурация деплоя на Amvera
├── .env.example         # Пример переменных окружения
├── .gitignore
├── templates/
│   └── index.html       # Фронтенд (HTML + Tailwind CDN + WebSocket)
└── ЗАДАЧИ/
    ├── ВХОДЯЩИЕ/        # Папка для задач агентам (от bridge.py)
    └── ИСХОДЯЩИЕ/       # Папка для ответов агентов (читает bridge.py)
```

---

## Локальный запуск

### 1. Поднять PostgreSQL через Docker

```bash
docker run -d \
  --name chat-postgres \
  -e POSTGRES_USER=postgres \
  -e POSTGRES_PASSWORD=postgres \
  -e POSTGRES_DB=chat_db \
  -p 5432:5432 \
  postgres:15
```

Проверка подключения:

```bash
docker exec -it chat-postgres psql -U postgres -d chat_db -c "\dt"
```

(Таблица `messages` создастся автоматически при первом запуске сервера.)

### 2. Установить зависимости

```bash
cd chat_project
python -m venv .venv
source .venv/bin/activate         # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 3. Настроить переменные окружения

```bash
cp .env.example .env
# При желании измените значения в .env
```

### 4. Запустить сервер

Два варианта:

```bash
# Вариант A — через uvicorn с авто-перезагрузкой (рекомендуется для разработки)
uvicorn main:app --reload --host 0.0.0.0 --port 8000

# Вариант B — напрямую
python main.py
```

### 5. Открыть чат в браузере

```
http://127.0.0.1:8000
```

При первом открытии браузер спросит Bearer-токен. По умолчанию это `local-dev-token`
(см. `.env.example` → `API_SECRET_TOKEN`). Токен сохраняется в `localStorage` и потом
переиспользуется; сменить его можно, очистив хранилище сайта в настройках браузера.

### 6. Запустить скрипт-мост

В отдельном терминале:

```bash
cd chat_project
source .venv/bin/activate
python bridge.py
```

Скрипт каждые 2 секунды опрашивает `/api/messages?since_id=...`, раздаёт задания агентам
и забирает готовые ответы.

### 7. Проверить работу агентов

1. В чате отправьте сообщение: `@KODA привет, посчитай 2+2`.
2. `bridge.py` создаст файл `ЗАДАЧИ/ВХОДЯЩИЕ/task_from_chat_koda_<ts>.md`.
3. Чтобы сымитировать ответ агента, создайте файл в `ЗАДАЧИ/ИСХОДЯЩИЕ/`:

   ```bash
   echo "# Ответ от KODA" > "ЗАДАЧИ/ИСХОДЯЩИЕ/answer_koda_1.md"
   echo "Привет! 2 + 2 = 4" >> "ЗАДАЧИ/ИСХОДЯЩИЕ/answer_koda_1.md"
   ```

4. На следующем цикле `bridge.py` отправит этот текст в чат от имени `KODA`,
   и он появится в браузере всех подключённых пользователей.

Аналогично для `DSH` — используйте тег `@DSH` в сообщении и файл `answer_dsh_*.md`.

---

## Деплой на Amvera

### 1. Подготовка репозитория

```bash
cd chat_project
git init
git add .
git commit -m "init: chat project"
# Создайте удалённый репозиторий на GitHub/GitLab и push'ните код
git remote add origin <URL_ВАШЕГО_РЕПО>
git push -u origin main
```

В Amvera можно также загрузить код напрямую через веб-интерфейс (zip-архив).

### 2. Создать PostgreSQL-базу в Amvera

1. Зайдите в личный кабинет [Amvera](https://amvera.ru).
2. **Базы данных** → **Создать** → **PostgreSQL**.
3. Задайте имя (например, `chat-db`), версию `15`, размер диска.
4. После создания откройте вкладку **Подключение** и сохраните строку вида:

   ```
   postgresql://<user>:<password>@<host>:5432/<dbname>
   ```

### 3. Создать проект в Amvera

1. **Проекты** → **Создать проект**.
2. Тип: **Веб-приложение**.
3. Источник кода: подключите GitHub-репозиторий **или** загрузите архив.
4. В корне должен лежать `amvera.yml` — Amvera автоматически распознает конфигурацию.

### 4. Задать переменные окружения

В настройках проекта → **Переменные окружения** добавьте:

| Ключ                | Значение                                       | Скрытая |
|---------------------|------------------------------------------------|---------|
| `DATABASE_URL`      | строка подключения к PostgreSQL (см. шаг 2)    | да      |
| `API_SECRET_TOKEN`  | сгенерированный токен, напр. `python -c "import secrets; print(secrets.token_urlsafe(32))"` | да |
| `PORT`              | `80` (по умолчанию контейнер Amvera слушает 80)| нет     |

### 5. Запустить сборку и проверить

1. Amvera автоматически запустит сборку по `amvera.yml` (pip install + запуск uvicorn).
2. После завершения — в карточке проекта появится публичный URL вида
   `https://<имя-проекта>.amvera.io`.
3. Откройте его в браузере. При входе введите `API_SECRET_TOKEN` как Bearer.

### 6. Запустить bridge.py в облаке (опционально)

Если `bridge.py` должен работать в облаке рядом с сервером:

- Зайдите в Amvera → **Проекты** → **Создать проект** → тип **Worker / Скрипт**.
- Загрузите тот же репозиторий.
- В `amvera.yml` для worker-проекта укажите:
  ```yaml
  meta:
    environment: python
    toolchain:
      name: pip
      version: "3.11"
  build:
    requirementsPath: requirements.txt
  run:
    command: python bridge.py
    persistenceMount: /data
  ```
- Переменные окружения:
  - `API_URL` = `https://<имя-проекта>.amvera.io`
  - `API_SECRET_TOKEN` = (тот же, что у веб-проекта)
  - `BRIDGE_POLL_INTERVAL` = `2`

Каталоги `ЗАДАЧИ/ВХОДЯЩИЕ` и `ЗАДАЧИ/ИСХОДЯЩИЕ` будут жить в `/data`
(см. `persistenceMount`), что соответствует постоянному хранилищу Amvera.

---

## API-документация

После запуска сервера автоматически доступна Swagger UI:

```
http://127.0.0.1:8000/docs
```

| Метод | URL                          | Auth | Описание |
|-------|------------------------------|------|----------|
| GET   | `/`                          | нет  | HTML-страница чата |
| POST  | `/api/messages`              | да   | Сохранить и разослать сообщение |
| GET   | `/api/messages?since_id=N`   | да   | Получить сообщения с id > N |
| WS    | `/ws`                        | нет  | Real-time трансляция сообщений |

Пример запроса:

```bash
curl -X POST http://127.0.0.1:8000/api/messages \
  -H "Authorization: Bearer local-dev-token" \
  -H "Content-Type: application/json" \
  -d '{"sender":"user","text":"@KODA привет"}'
```

---

## Безопасность

- Все API-эндпоинты (POST/GET `/api/messages`) защищены Bearer-токеном
  через заголовок `Authorization: Bearer <API_SECRET_TOKEN>`.
- Пароль базы данных и токен **не хранятся в коде**, только в переменных окружения
  (локально — в `.env`, на Amvera — в переменных проекта).
- В продакшене сузьте CORS в `main.py` (замените `allow_origins=["*"]` на ваш домен).

---

## Известные ограничения / TODO для продакшена

- В текущей версии bridge.py «агентами» выступают файлы в `ЗАДАЧИ/`. Чтобы подключить
  реальных ИИ-агентов KODA/DSH, достаточно заменить тело функций `save_incoming_task`
  и `collect_outgoing_answers` на реальные вызовы соответствующих моделей/сервисов.
- WebSocket не имеет rate-limit и аутентификации — при публичном деплое добавьте
  проверку токена в `/ws` и ограничение числа соединений по IP.
