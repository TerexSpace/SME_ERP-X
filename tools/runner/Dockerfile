FROM python:3.11-slim

WORKDIR /runner

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

ENV PYTHONUNBUFFERED=1
WORKDIR /workspace

CMD ["python"]
