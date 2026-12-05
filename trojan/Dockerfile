FROM ubuntu:24.04 AS trojan-builder

RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        ca-certificates curl cmake g++ make patch libboost-program-options-dev libboost-system-dev libssl-dev

WORKDIR /build/trojan
COPY trojan/established-connections.patch /build/established-connections.patch
RUN curl --fail --silent --show-error --location --retry 3 \
        https://archive.ubuntu.com/ubuntu/pool/universe/t/trojan/trojan_1.16.0.orig.tar.gz -o /build/trojan.tar.gz \
    && echo '86cdb2685bb03a63b62ce06545c41189952f1ec4a0cd9147450312ed70956cbc  /build/trojan.tar.gz' | sha256sum -c \
    && tar -xf /build/trojan.tar.gz --strip-components=1 \
    && patch -p1 < /build/established-connections.patch \
    && cmake -S . -B out -DENABLE_MYSQL=OFF \
    && cmake --build out --parallel 1 \
    && strip out/trojan

FROM ubuntu:24.04

RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        ca-certificates curl nginx openssl python3-aiohttp python3-maxminddb python3-venv trojan \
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
COPY --from=trojan-builder /build/trojan/out/trojan /usr/local/bin/trojan-gateway
COPY trojan/etc/config.json ./server.json
COPY trojan/manager/ ./
COPY nginx/etc/camouflage_site.conf ./nginx.conf
COPY nginx/html/fallback.html ./site/index.html
COPY nginx/login/ ./login/
COPY nginx/admin/ ./admin/

USER 10001:10001
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
CMD ["/usr/bin/python3", "/opt/gateway/server.py"]
