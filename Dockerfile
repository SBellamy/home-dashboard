FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app app
COPY config.example.json .
RUN useradd --uid 1000 --create-home dashboard
USER dashboard
CMD ["python", "-m", "app"]
