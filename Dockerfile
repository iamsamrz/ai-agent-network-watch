FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2

LABEL org.opencontainers.image.source="https://github.com/iamsamrz/ai-agent-network-watch" \
      org.opencontainers.image.description="Local AI audit dashboard and four fictional language examples"

RUN apt-get update \
    && apt-get install -y --no-install-recommends default-jdk-headless gcc g++ flex libc6-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build
COPY pyproject.toml README.md ai_agent_network_watch.py network_watch_adapter.py ./
COPY network_watch_dashboard ./network_watch_dashboard
RUN python -m pip install --no-cache-dir --no-deps . \
    && install -d -o 10001 -g 10001 /data

ENV HOME=/data \
    PYTHONUNBUFFERED=1
WORKDIR /data
USER 10001:10001
EXPOSE 8765
ENTRYPOINT ["ai-agent-network-watch"]
CMD ["dashboard", "--container-network"]
