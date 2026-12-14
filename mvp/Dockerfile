# AI SDLC MVP: ADK in Linux (avoids Windows Smart App Control blocking ADK's packages).
# Add language toolchains here when the agents target other repos (e.g. a JDK for Java),
# and Python test dependencies to target-requirements.txt.

# The console's frontend (console/web, React + Vite), built once here. The project is
# mounted at /app at run time, which would hide anything built under it, so the result
# is copied to /opt/console-web, where console/server.py serves it.
FROM node:22-slim AS console-web
WORKDIR /web
COPY console/web/package.json console/web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY console/web/ ./
RUN npm run build

FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/* \
    && git config --global --add safe.directory '*'
WORKDIR /app/mvp
COPY requirements.txt target-requirements.txt ./
# requirements.txt is the team itself; target-requirements.txt is what the target repos'
# test commands need, since run_tests runs them in this container.
RUN pip install --no-cache-dir --root-user-action=ignore \
    -r requirements.txt -r target-requirements.txt
COPY --from=console-web /web/dist /opt/console-web
ENV CONSOLE_WEB_DIR=/opt/console-web
EXPOSE 8000 8090
# adk web serves both the chat UI and the REST API (/run, /apps/...) on port 8000.
# The console service in docker-compose.yml runs uvicorn console.server:app on 8090 instead.
# It serves /opt/agents, where docker-compose.yml mounts dev_team alone: ADK scans its
# agents folder recursively, and /app/mvp holds node_modules and workspace clones.
ENV PYTHONPATH=/app/mvp AUDIT_DIR=/app/mvp/runs
CMD ["adk", "web", "--host", "0.0.0.0", "--port", "8000", "/opt/agents"]
