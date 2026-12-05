FROM ubuntu:24.04

RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        ca-certificates certbot curl nginx openssl python3-aiohttp trojan \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 gateway \
    && useradd --uid 10001 --gid 10001 --no-create-home gateway \
    && install -d -m 0700 -o gateway -g gateway /run/trojan /var/lib/trojan-gateway \
    && install -m 0600 -o gateway -g gateway /dev/null /var/lib/trojan-gateway/.initialized

WORKDIR /opt/gateway
COPY trojan/etc/config.json ./server.json
COPY trojan/manager/ ./
COPY nginx/etc/camouflage_site.conf ./nginx.conf
COPY nginx/html/fallback.html ./site/index.html
COPY nginx/admin/ ./admin/

USER 10001:10001
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
CMD ["/usr/bin/python3", "/opt/gateway/server.py"]
