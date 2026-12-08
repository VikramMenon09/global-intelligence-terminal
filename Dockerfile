# UNTESTED: this image has never been built or run (no Docker on the development machine).
# Runtime dependencies only (requirements.lock); pytest lives in requirements-dev.lock.
FROM python:3.13-slim
WORKDIR /srv/gi
COPY requirements.lock ./
RUN pip install --no-cache-dir -r requirements.lock
COPY app ./app
COPY web ./web
ENV GI_DATA_DIR=/srv/gi/data
# The app has NO authentication. Inside a container it has to bind 0.0.0.0 to be reachable, so this image
# opts in explicitly; the app prints a startup warning whenever the host is not loopback. Publish the
# port to loopback only:  docker run -p 127.0.0.1:8104:8104 -v gi-data:/srv/gi/data <image>
ENV GI_HOST=0.0.0.0 GI_ALLOW_NON_LOOPBACK=1
EXPOSE 8104
CMD ["python", "-m", "app.main"]
