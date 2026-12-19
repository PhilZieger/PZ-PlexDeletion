FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    DATA_DIR=/app/data

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN mkdir -p /app/data

EXPOSE 8089

# 1 seul worker : l'état (config, candidats) est stocké dans des fichiers JSON
CMD ["gunicorn", "-w", "1", "--timeout", "600", "-b", "0.0.0.0:8089", "app:app"]
