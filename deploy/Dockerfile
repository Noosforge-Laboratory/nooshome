FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends iproute2 iputils-ping openssl && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY nooshome nooshome
COPY web web
ENV PYTHONDONTWRITEBYTECODE=1 NOOSHOME_DATA=/data
RUN mkdir /data && chown 1000:1000 /data
USER 1000
CMD ["python", "-m", "nooshome", "serve"]
