FROM python:3.15-slim-trixie AS builder
# This stage installs gcc to compile all python modules that requires it.
# We don't need gcc in final stage

WORKDIR /app

RUN apt-get update && \
    apt-get install -y --no-install-recommends build-essential

RUN pip install --no-cache-dir poetry==2.5.3
RUN python -m venv /venv

COPY pyproject.toml poetry.lock ./
# With /venv active, Poetry installs into it. Only runtime dependencies,
# exactly as locked in poetry.lock.
RUN . /venv/bin/activate && poetry install --only main --no-root --no-interaction

FROM python:3.15-slim-trixie
# this stage contains the final code

WORKDIR /app

RUN addgroup --gid 1001 --system app && \
    adduser --no-create-home --shell /bin/false --disabled-password --uid 1001 --system --group app

USER app

COPY --from=builder --chown=app:app /venv /venv
ENV PATH="/venv/bin/:${PATH}"

COPY . /app/

EXPOSE 80

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "80"]
