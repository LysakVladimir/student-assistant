FROM python:3.12-slim
WORKDIR /app
COPY bot/requirements.txt .
RUN apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 \
    && pip install --no-cache-dir -r requirements.txt \
    && rm -rf /var/lib/apt/lists/*
COPY bot/*.py ./
COPY campus_catalog.py route_service.py food_places.py ./
CMD ["python", "main.py"]
