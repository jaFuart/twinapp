FROM debian:trixie-slim
RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    exim4-daemon-light ca-certificates openssl \
 && exim4 -bV | grep -qw DKIM \
 && rm -rf /var/lib/apt/lists/*
COPY exim.conf.template /opt/exim.conf.template
COPY start.sh health.sh /opt/
ENTRYPOINT ["sh", "/opt/start.sh"]
