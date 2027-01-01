FROM python:3.12-slim AS code
WORKDIR /src
COPY bot.py miniappdaruv.py daruv_*.py Daruv-*.mp4 ./
COPY web/ web/
COPY tools/build.py tools/bundle_loader.txt tools/
RUN python tools/build.py

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DARUV_AUTO_INSTALL=0 \
    DARUV_DATA_DIR=/app/data HOST=0.0.0.0 PORT=3000
WORKDIR /app
COPY requirements.txt ./
RUN --mount=type=secret,id=pip_ca if [ -f /run/secrets/pip_ca ]; then export PIP_CERT=/run/secrets/pip_ca; fi \
    && python -m pip install --disable-pip-version-check --no-cache-dir -r requirements.txt \
    && python -m pip check \
    && groupadd -g 10001 daruv && useradd --uid 10001 --gid 10001 --create-home daruv \
    && install -d -m 700 -o daruv -g daruv /app/data
COPY --from=code --chown=10001:10001 /src/dist/ ./
COPY --from=code --chown=10001:10001 /src/web/Manrope-OFL.txt ./
USER 10001:10001
EXPOSE 3000
HEALTHCHECK --interval=30s --timeout=6s --start-period=45s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.getenv('PORT','3000')+'/healthz',timeout=4).close()"]
CMD ["python", "bot.py"]
