# 1. Используем официальный slim-образ Python 3.12
FROM python:3.12-slim

# 2. Устанавливаем рабочую директорию в контейнере
WORKDIR /app

# 3. Копируем файл зависимостей и устанавливаем их
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 4. Создаем директорию для базы данных
RUN mkdir -p data

# 5. Копируем ВСЕ файлы проекта (модули config, database, gemini_client и т.д.)
COPY . .

# 6. Запускаем скрипт бота
CMD ["python", "main.py"]
