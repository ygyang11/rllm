FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
RUN apt-get update && apt-get install -y --no-install-recommends \
        git curl ca-certificates build-essential pkg-config cmake \
        libssl-dev zlib1g-dev libffi-dev libbz2-dev liblzma-dev libsqlite3-dev \
        libxml2-dev libxslt1-dev libjpeg-dev libpq-dev \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /uvx /usr/local/bin/
RUN git clone --quiet --filter=blob:none https://github.com/{repo}.git /repo \
    && cd /repo && git checkout --quiet {base} \
    && rm -rf .git && git init --quiet && git add -A \
    && git -c user.name=base -c user.email=base@localhost commit --quiet -m base
WORKDIR /repo
# --- install ---
COPY install.sh /install.sh
RUN bash /install.sh && rm -rf /root/.cache/pip /root/.cache/uv
