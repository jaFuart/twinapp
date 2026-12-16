#!/bin/sh
set -eu
umask 077
domain="$UKRYTIE_ALIAS_DOMAIN"
host="$UKRYTIE_MX_HOST"
validate() {
    case "$1" in ''|*[!a-z0-9.-]*|.*|*..*|*.) exit 1 ;; esac
    test "${#1}" -le 253
    printf '%s\n' "$1" | grep -Eq '^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]+$'
}
validate "$domain"
validate "$host"
case "$host" in *."$domain") ;; *) exit 1 ;; esac

# Keep all generated private files in a tmpfs inside the sender.
install -d -o root -g Debian-exim -m 0750 /run/submission
stage=$(mktemp -d /run/submission/tmp.XXXXXXXX)
trap 'rm -f "$stage"/cert.pem "$stage"/key.pem "$stage"/exim.conf; rmdir "$stage"' EXIT
install -m 0440 -g Debian-exim /mx-tls/fullchain.pem "$stage/cert.pem"
install -m 0440 -g Debian-exim /mx-tls/privkey.pem "$stage/key.pem"
openssl x509 -in "$stage/cert.pem" -checkend 0 -noout >/dev/null
openssl x509 -in "$stage/cert.pem" -checkhost "$host" -noout | grep -q 'does match certificate'
pub=$(openssl x509 -in "$stage/cert.pem" -pubkey -noout)
test "$pub" = "$(openssl pkey -in "$stage/key.pem" -pubout)"
mv "$stage/key.pem" /run/submission/key.pem
mv "$stage/cert.pem" /run/submission/cert.pem
if [ "${1:-}" = reload ]; then
    kill -HUP "$(cat /run/submission/exim.pid)"
    exit 0
fi

user=$(cat /run/secrets/smtp_username)
password=$(cat /run/secrets/smtp_password)
case "$user:$password" in *[!a-z0-9:-]*) exit 1 ;; esac
printf '%s\n' "$user" | grep -Eq '^worker-[0-9a-f]{24}$'
printf '%s\n' "$password" | grep -Eq '^[0-9a-f]{64}$'
digest=$(printf '%s' "$password" | sha256sum | cut -d' ' -f1)
unset password
openssl rsa -in /run/secrets/submission_dkim -check -noout >/dev/null
install -m 0440 -g Debian-exim /run/secrets/submission_dkim /run/submission/dkim.pem
install -d -o Debian-exim -g Debian-exim -m 0750 /var/spool/exim4 /var/log/exim4
sed -e "s/@MXHOST@/$host/g" -e "s/@DOMAIN@/$domain/g" \
    -e "s/@USERNAME@/$user/g" -e "s/@DIGEST@/$digest/g" \
    /opt/exim.conf.template > "$stage/exim.conf"
install -m 0640 -g Debian-exim "$stage/exim.conf" /etc/exim4/exim4.conf
rm "$stage/exim.conf"
rmdir "$stage"
trap - EXIT
exim4 -bV >/dev/null
exec exim4 -bdf -q1m
