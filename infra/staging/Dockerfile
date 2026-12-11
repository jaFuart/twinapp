FROM debian:bookworm-slim AS base
ENV DEBIAN_FRONTEND=noninteractive

FROM base AS mx
RUN apt-get update && apt-get install -y --no-install-recommends postfix postfix-pgsql \
    && rm -rf /var/lib/apt/lists/*
COPY postfix/main.cf /etc/postfix/main.cf
COPY postfix/recipients.cf /etc/postfix/recipients.cf
RUN chmod 640 /etc/postfix/recipients.cf && chgrp postfix /etc/postfix/recipients.cf \
    && postconf -F 'smtp/inet/chroot=n' 'smtp/unix/chroot=n' 'relay/unix/chroot=n' \
    && postconf -M 'postlog/unix-dgram=postlog unix-dgram n - n - 1 postlogd'
CMD ["postfix", "start-fg"]

FROM base AS scanner
RUN apt-get update && apt-get install -y --no-install-recommends rspamd \
    && rm -rf /var/lib/apt/lists/*
COPY rspamd/ /etc/rspamd/local.d/
CMD ["rspamd", "-f", "-u", "_rspamd", "-g", "_rspamd"]

FROM base AS antivirus
RUN apt-get update && apt-get install -y --no-install-recommends clamav-daemon \
    && rm -rf /var/lib/apt/lists/*
COPY clamd.conf /etc/clamav/clamd.conf
# A harmless local signature makes this offline fixture deterministic.
COPY ukrytie-staging.ndb /var/lib/clamav/ukrytie-staging.ndb
CMD ["clamd", "--foreground=true", "--config-file=/etc/clamav/clamd.conf"]
