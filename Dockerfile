FROM python:3.12-slim
WORKDIR /app
COPY bot/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY bot/*.py ./
COPY campus_catalog.py route_service.py food_places.py ./
CMD ["python", "main.py"]
