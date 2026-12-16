#!/bin/sh
set -eu
# The MX renews its certificate in-place. Copy the pair only after both files match.
source_digest=$(sha256sum /mx-tls/fullchain.pem)
live_digest=$(sha256sum /run/submission/cert.pem)
if [ "${source_digest%% *}" != "${live_digest%% *}" ]; then
    sh /opt/start.sh reload
fi
# Logs stay in tmpfs. Keep a single bounded segment of each normal diagnostic log.
for name in mainlog rejectlog; do
    log=/var/log/exim4/$name
    if [ -f "$log" ] && [ "$(stat -c %s "$log")" -gt 4194304 ]; then
        mv -fT "$log" "$log.previous"
    fi
done
if [ -s /var/log/exim4/paniclog ]; then
    echo "Submission reported an internal error" >&2
    exit 1
fi
echo QUIT | openssl s_client -connect 127.0.0.1:587 -starttls smtp \
    -verify_return_error -verify_hostname "$UKRYTIE_MX_HOST" -brief >/dev/null 2>&1
