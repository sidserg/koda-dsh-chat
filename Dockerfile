# =============================================================
# Dockerfile для локального запуска и деплоя на Amvera.
# =============================================================
FROM python:3.11-slim

WORKDIR /app

# Системные библиотеки для psycopg2-binary (libpq) и сборки при необходимости.
RUN apt-get update && apt-get install -y --no-install-recommends \
        libpq5 libpq-dev gcc \
    && rm -rf /var/lib/apt/lists/*

# Сначала копируем только requirements — для лучшего кеширования слоёв.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Копируем исходный код проекта.
COPY . .

# Каталоги для скрипта-моста (если bridge запускается внутри контейнера).
RUN mkdir -p "ЗАДАЧИ/ВХОДЯЩИЕ" "ЗАДАЧИ/ИСХОДЯЩИЕ"

# Порт берётся из переменной окружения PORT (по умолчанию 8000 локально,
# на Amvera обычно 80). См. main.py -> if __name__ == "__main__".
EXPOSE 8000

# Запускаем uvicorn, читая PORT из окружения.
# Используем shell-форму, чтобы сработала подстановка ${PORT}.
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000}"]
