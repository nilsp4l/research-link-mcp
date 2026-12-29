FROM docker.io/library/python:3.14-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --root-user-action=ignore --only-binary :all: -r requirements.txt
COPY pyproject.toml .
COPY src src
RUN pip install --root-user-action=ignore --no-deps --no-build-isolation . \
 && python -m compileall -q /usr/local/lib/python3.14/site-packages/research_link

# /data: the database, in a named volume. SQLite's locks are not reliable on a mounted Windows folder.
# /library: PDFs, sources and backups, in a normal folder of the user.
# The process is root only inside: Podman runs rootless, so on the host it is the user, who owns both.
ENV RESEARCH_STATE=/data RESEARCH_LIBRARY=/library RESEARCH_HOST=0.0.0.0 RESEARCH_PORT=8765
VOLUME /data
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/health', timeout=4)"]
CMD ["research-link", "serve"]
