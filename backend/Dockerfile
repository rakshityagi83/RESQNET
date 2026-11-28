# Deployable backend image only. A trusted HTTPS reverse proxy and a managed
# PostgreSQL database are required before this image can serve real users.
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Installing pinned dependencies separately improves Docker layer reuse.
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt \
    && groupadd --system --gid 10001 resqnet \
    && useradd --system --uid 10001 --gid 10001 --no-create-home resqnet

# .dockerignore is an allowlist: local secrets, databases, virtualenvs,
# test data and Git metadata must not enter the build context.
COPY --chown=10001:10001 . ./

USER 10001:10001
EXPOSE 8000

# PostgreSQL is an essential readiness dependency. No credentials or URLs
# are passed via Dockerfile ARG/ENV instructions.
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/ready', timeout=3).close()" || exit 1

# Do not emit Uvicorn's default access logs containing raw URL paths.
# Do not enable --proxy-headers without a vetted trusted-proxy config.
CMD ["uvicorn", "production_auth_app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
