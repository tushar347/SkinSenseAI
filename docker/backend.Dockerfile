FROM python:3.12-slim

WORKDIR /app
COPY requirements-app.txt ./
RUN pip install --no-cache-dir -r requirements-app.txt psycopg[binary]
COPY backend ./backend
COPY ai ./ai
COPY config ./config

CMD ["uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000"]