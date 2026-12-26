# The invoice agent as a service. Build from the repository root:
#   docker build -f deploy/Dockerfile -t invoice-agent:0.2.2 .
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATA_DIR=/data
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY agent/ agent/
COPY service/ service/

# Run as an ordinary user; the only place it may write is the data volume.
RUN useradd --uid 10001 --no-create-home agent && mkdir /data && chown agent /data
USER 10001
VOLUME /data
EXPOSE 8080
CMD ["uvicorn", "service.app:app", "--host", "0.0.0.0", "--port", "8080", "--log-level", "warning"]
