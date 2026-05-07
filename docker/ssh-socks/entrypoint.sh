#!/bin/sh
set -eu
KEY="${SSH_KEY_PATH:-/key/id_rsa}"
if [ ! -r "$KEY" ]; then
  echo "ssh-socks: missing or unreadable key: $KEY"
  echo "Copy private key to config/secrets/bastion_id_rsa (see .env.example)."
  sleep infinity
fi
if [ -z "${BASTION_HOST:-}" ] || [ -z "${BASTION_USER:-}" ]; then
  echo "ssh-socks: set BASTION_HOST and BASTION_USER in .env"
  sleep infinity
fi
# Bind-mount с Windows часто даёт 0777 на ключ — ssh отказывается; копия в /tmp + chmod 600.
TMPKEY=/tmp/bastion_id_rsa
cp "$KEY" "$TMPKEY"
chmod 600 "$TMPKEY"
KEY="$TMPKEY"
PORT="${BASTION_PORT:-22}"
echo "ssh-socks: SOCKS 0.0.0.0:1080 via ${BASTION_USER}@${BASTION_HOST}:${PORT}"
while true; do
  ssh -N -D 0.0.0.0:1080 -p "$PORT" -i "$KEY" \
    -o ExitOnForwardFailure=yes \
    -o ServerAliveInterval=25 \
    -o ServerAliveCountMax=3 \
    -o StrictHostKeyChecking=accept-new \
    -o BatchMode=yes \
    "${BASTION_USER}@${BASTION_HOST}" \
    || { echo "ssh-socks: SSH failed, retry in 8s..."; sleep 8; }
done
