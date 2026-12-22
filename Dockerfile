# Используем официальный легковесный образ Python
FROM python:3.11-slim

# Устанавливаем ffmpeg и системные утилиты для аудио
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    curl \
    unzip \
    && rm -rf /var/lib/apt/lists/*

# Устанавливаем рабочую директорию в контейнере
WORKDIR /app

# Копируем файл зависимостей
COPY requirements.txt .

# Устанавливаем зависимости
RUN pip install --no-cache-dir -r requirements.txt

# Копируем все файлы проекта в контейнер
COPY . .

# Запускаем приложение от непривилегированного пользователя (UID/GID 1000 совпадает с ubuntu на VPS для bind mounts)
RUN groupadd -g 1000 appuser && \
    useradd -u 1000 -g 1000 -m -s /bin/bash appuser && \
    chown -R appuser:appuser /app

USER appuser

# Открываем порт 8080 (стандарт для Yandex Serverless Containers)
EXPOSE 8080

# Команда для запуска приложения с помощью uvicorn (доверие к localhost и Docker bridge reverse proxy)
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8080", "--proxy-headers", "--forwarded-allow-ips=127.0.0.1,172.16.0.0/12"]
