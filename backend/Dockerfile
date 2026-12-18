# Image for the FastAPI back end.

FROM python:3.15-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Install the packages listed in pyproject.toml before copying the code.
# Docker caches this step, so a code change doesn't reinstall every package.
COPY pyproject.toml ./
RUN python -c "import tomllib; print('\n'.join(tomllib.load(open('pyproject.toml', 'rb'))['project']['dependencies']))" > requirements.txt \
    && pip install -r requirements.txt \
    && rm requirements.txt

COPY alembic.ini ./
COPY migrations ./migrations
COPY app ./app

# Run as a normal user, not root, so a bug in the app can't take over the container.
# By number, so Kubernetes can check it isn't root (runAsNonRoot).
RUN useradd --system --uid 10001 --no-create-home appuser
USER 10001

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
