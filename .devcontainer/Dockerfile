FROM ghcr.io/astral-sh/uv:0.13.14 AS uv
FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends git iputils-ping libcap2-bin \
    && if [ -n "$(getcap /usr/bin/ping)" ]; then setcap -r /usr/bin/ping; fi \
    && apt-get purge -y libcap2-bin \
    && apt-get autoremove -y \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 1000 --create-home --shell /bin/bash vscode \
    && mkdir -p /workspace/.venv \
    && chown -R vscode:vscode /workspace
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_LINK_MODE=copy UV_CACHE_DIR=/tmp/uv-cache
WORKDIR /workspace
USER vscode
CMD ["sleep", "infinity"]
