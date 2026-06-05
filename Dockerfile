FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

RUN adduser --disabled-password --gecos "" appuser

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY copy_all_buckets_to_do.py .
RUN chmod +x copy_all_buckets_to_do.py && chown -R appuser:appuser /app

USER appuser

CMD ["python", "-u", "copy_all_buckets_to_do.py"]
