FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN groupadd --system --gid 10001 demo && useradd --system --uid 10001 --gid demo demo
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY sentinel_demo ./sentinel_demo
USER demo
EXPOSE 8000
CMD ["python", "-m", "sentinel_demo"]
