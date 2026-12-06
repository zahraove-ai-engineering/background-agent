FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN groupadd --gid 10001 checkout && useradd --uid 10001 --gid checkout --no-create-home checkout && install -d -o checkout -g checkout /data
COPY agent.py app.py mock_service.py test_agent.py ./
USER checkout
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "3001"]
