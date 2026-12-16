#!/bin/sh
set -eu
case "$UKRYTIE_ALIAS_DOMAIN:$UKRYTIE_MX_HOST" in
    *[!a-z0-9.:-]*|:*|*:) echo "Invalid MX or alias hostname" >&2; exit 1 ;;
esac
lookup_secret="$(tr -d '\r\n' </run/secrets/db_lookup)"
case "$lookup_secret" in ''|*[!0-9a-f]*) echo "Invalid lookup credential" >&2; exit 1 ;; esac
umask 027
domains="$UKRYTIE_ALIAS_DOMAIN notify.$UKRYTIE_ALIAS_DOMAIN"
return_query=""
if [ "${UKRYTIE_DIRECT_MAIL:-0}" = "1" ]; then
    domains="$domains bounce.$UKRYTIE_ALIAS_DOMAIN"
    return_query=" OR EXISTS (SELECT 1 FROM mx_active_returns WHERE return_hash = encode(sha256(convert_to(lower('%s'), 'UTF8')), 'hex'))"
    printf 'bounce.%s dsn_only\n' "$UKRYTIE_ALIAS_DOMAIN" > /etc/postfix/return-domains
    printf '<> OK\n' > /etc/postfix/return-senders
    chgrp postfix /etc/postfix/return-domains /etc/postfix/return-senders
    postconf -e "smtpd_restriction_classes = dsn_only" \
        "dsn_only = check_sender_access texthash:/etc/postfix/return-senders, reject" \
        "smtpd_recipient_restrictions = reject_unlisted_recipient, check_recipient_access texthash:/etc/postfix/return-domains"
fi
cat > /etc/postfix/recipients.cf <<EOF
hosts = db
dbname = ukrytie
user = mail_lookup
password = $lookup_secret
query = SELECT 1 WHERE lower('%s') = 'reply-help@notify.$UKRYTIE_ALIAS_DOMAIN' OR EXISTS (SELECT 1 FROM mx_active_aliases WHERE address = lower('%s'))$return_query
EOF
chown root:postfix /etc/postfix/recipients.cf
chmod 640 /etc/postfix/recipients.cf
postconf -e "myhostname = $UKRYTIE_MX_HOST" "mydomain = $UKRYTIE_ALIAS_DOMAIN" \
    "relay_domains = $domains" \
    "inet_protocols = all" "smtpd_tls_security_level = may" \
    "smtpd_tls_cert_file = /mx-tls/fullchain.pem" "smtpd_tls_key_file = /mx-tls/privkey.pem" \
    "smtpd_client_connection_count_limit = 20" "smtpd_client_message_rate_limit = 100" \
    "smtpd_client_recipient_rate_limit = 150" "anvil_rate_time_unit = 60s"
test -s /mx-tls/fullchain.pem && test -s /mx-tls/privkey.pem
exec postfix start-fg
