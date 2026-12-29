# Quick start

Copy .env.example to .env, then run docker compose up -d --build. API docs: http://localhost:18090/docs. Health: /health.

For local development: create a Python 3.11+ virtual environment, run pip install -e '.[dev]', then uvicorn mediafusion.main:app --reload.

Create a source with POST /api/v1/sources and JSON {"name":"Example","base_url":"https://example.org/api.php"}. Then call POST /api/v1/sources/{id}/collect?pages=2.

This milestone supports common JSON VOD endpoints using ac=list&pg=N. JavaScript/JAR Spider sources are not supported yet.
