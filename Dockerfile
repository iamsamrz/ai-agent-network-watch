FROM python:3.15-slim-bookworm@sha256:d774b04182cb28e408cc2857045ca7de23fcd4e813e901ea7c7038c0f43c8017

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
