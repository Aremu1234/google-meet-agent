FROM python:3.12-slim

WORKDIR /app
COPY app.py agent.py ./
COPY public ./public

RUN mkdir -p /app/data && useradd --system --no-create-home appuser \
    && chown -R appuser /app
USER appuser

ENV HOST=0.0.0.0 PORT=8080 TOKEN_FILE=/app/data/token.json
EXPOSE 8080
VOLUME ["/app/data"]

CMD ["python", "app.py"]
