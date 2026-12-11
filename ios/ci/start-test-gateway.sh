#!/usr/bin/env bash
set -euo pipefail
umask 077

# Only the simulator on this runner needs to reach the disposable backend.
root="$(cd "$(dirname "$0")/../.." && pwd)"
state="$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/ukrytie-gateway.XXXXXX")"
ip=192.168.233.19
port=18443
sudo ifconfig lo0 alias "$ip" 255.255.255.255
export UKRYTIE_DATA_DIR="$state/data"
export UKRYTIE_DATABASE_URL="sqlite:///$state/test.sqlite3"
export UKRYTIE_PUBLIC_URL="https://$ip:$port"
export UKRYTIE_ENV=development
export PYTHONPATH="$root/server:$root/infra/wifi"
python3 -m venv "$state/venv"
python="$state/venv/bin/python"
"$python" -m pip -q install -r "$root/server/requirements.txt"
"$python" -m alembic -c "$root/server/alembic.ini" upgrade head
"$python" "$root/ios/ci/seed-test-gateway.py" "$state" "$ip"
nohup "$python" -m uvicorn app.main:app --host "$ip" --port "$port" --no-access-log \
    --ssl-certfile "$state/server.crt" --ssl-keyfile "$state/server.pem" \
    >"$state/server.log" 2>&1 </dev/null &
for attempt in {1..25}; do
    if curl --noproxy '*' --silent --fail --cacert "$state/server.crt" \
        "$UKRYTIE_PUBLIC_URL/api/v1/health/ready" >/dev/null; then
        echo "Disposable HTTPS backend is ready."
        exit 0
    fi
    sleep 1
done
cat "$state/server.log" >&2
exit 1
