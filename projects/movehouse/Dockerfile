FROM python:3.12-slim
WORKDIR /app
COPY backend/requirements*.txt ./
RUN pip install --no-cache-dir -r requirements-dev.txt
COPY backend/ ./
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
CMD ["sh", "-c", "python -m alembic upgrade head && python demo_data.py && python -m uvicorn app.main:app --host 0.0.0.0 --port 8000"]
