FROM python:3.12-slim AS pam-build

RUN apt-get update && \
    apt-get install -y --no-install-recommends gcc libpam0g-dev && \
    rm -rf /var/lib/apt/lists/*

COPY websrv/pam/photo_auth.c /tmp/photo_auth.c
COPY websrv/pam/photo_account.c /tmp/photo_account.c
RUN gcc -O2 -Wall -Wextra -Werror -fstack-protector-strong \
    /tmp/photo_auth.c -lpam -o /photo-auth && \
    gcc -O2 -Wall -Wextra -Werror -fstack-protector-strong \
    -D_FORTIFY_SOURCE=2 -fPIE -pie /tmp/photo_account.c -o /photo-account-helper

FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        libpam-modules \
        passwd \
        util-linux && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install runtime dependencies first (image-layer caching): the Photo Tools
# package and Flask, nothing else.
COPY pyproject.toml ./
COPY src/ ./src/
RUN pip install --upgrade pip && pip install . && pip install gunicorn

RUN groupadd --system --gid 10001 photo && \
    groupadd --system --gid 10002 photo-admin && \
    useradd --system --uid 10001 --gid photo --home /var/lib/photo-tools --shell /usr/sbin/nologin photo && \
    mkdir -p /var/lib/photo-tools/accounts \
             /var/lib/photo-tools/profiles \
             /var/lib/photo-tools/collections \
             /var/lib/photo-tools/home \
             /home && \
    chmod 0700 /var/lib/photo-tools/accounts && \
    chown photo:photo /var/lib/photo-tools/profiles /var/lib/photo-tools/collections /var/lib/photo-tools/home && \
    chmod 0700 /var/lib/photo-tools/profiles /var/lib/photo-tools/collections /var/lib/photo-tools/home && \
    chmod 0755 /home
COPY websrv/photo-tools.pam /etc/pam.d/photo-tools
COPY --from=pam-build --chown=root:photo /photo-auth /usr/local/bin/photo-auth
COPY --from=pam-build --chown=root:photo /photo-account-helper /usr/local/bin/photo-account-helper
RUN chmod 4750 /usr/local/bin/photo-auth /usr/local/bin/photo-account-helper


EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=3s --retries=3 \
    CMD ["setpriv", "--reuid=10001", "--regid=10001", "--clear-groups", "--", "python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2)"]

ENTRYPOINT ["python", "-m", "websrv.container_runtime"]
CMD ["serve"]
