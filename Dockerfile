FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml README.md ./
COPY mediafusion ./mediafusion
COPY frontend ./frontend
RUN pip install --no-cache-dir . && useradd --create-home --uid 10001 app && mkdir -p /app/data && chown -R app:app /app
USER app
EXPOSE 8000
CMD ["uvicorn","mediafusion.main:app","--host","0.0.0.0","--port","8000"]
