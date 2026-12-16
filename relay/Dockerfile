FROM python:3.12-slim
# iproute2 e iputils-ping servono a trovare le reti locali e a controllare se il PC e' acceso.
RUN apt-get update \
    && apt-get install -y --no-install-recommends iproute2 iputils-ping \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY wol_relay.py .
# config.json va montato dall'esterno (vedi docker-compose.yml)
CMD ["python3", "wol_relay.py", "--config", "/config/config.json"]
