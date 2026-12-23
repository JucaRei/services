FROM debian:bookworm-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 ffmpeg tini ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY bliss-scan /usr/local/bin/bliss-scan
COPY server.py /usr/local/bin/server.py
COPY entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod 0755 /usr/local/bin/bliss-scan /usr/local/bin/server.py /usr/local/bin/entrypoint.sh

EXPOSE 8110
ENTRYPOINT ["/usr/bin/tini", "--", "/usr/local/bin/entrypoint.sh"]
