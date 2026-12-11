#!/bin/sh
set -eu
for base in main daily; do
    if ! test -s "/var/lib/clamav/$base.cvd" && ! test -s "/var/lib/clamav/$base.cld"; then
        echo "Official ClamAV main and daily database files are required" >&2
        exit 1
    fi
done
exec clamd --foreground=true --config-file=/etc/clamav/clamd.conf

