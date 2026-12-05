FROM ubuntu:24.04

RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        ca-certificates curl nginx openssl python3-aiohttp python3-venv trojan \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 gateway \
    && useradd --uid 10001 --gid 10001 --no-create-home gateway \
    && install -d -m 0700 -o gateway -g gateway /run/trojan /var/lib/trojan-gateway \
    && install -m 0600 -o gateway -g gateway /dev/null /var/lib/trojan-gateway/.initialized

RUN python3 -m venv /opt/certbot \
    && /opt/certbot/bin/pip install --no-cache-dir certbot==5.10.0
RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends python3-qrcode python3-pil \
    && rm -rf /var/lib/apt/lists/* \
    && ln -sf /run/trojan/gai.conf /etc/gai.conf

WORKDIR /opt/gateway
COPY trojan/etc/config.json ./server.json
COPY trojan/manager/ ./
COPY nginx/etc/camouflage_site.conf ./nginx.conf
COPY nginx/html/fallback.html ./site/index.html
COPY nginx/login/ ./login/
COPY nginx/admin/ ./admin/

USER 10001:10001
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
CMD ["/usr/bin/python3", "/opt/gateway/server.py"]
