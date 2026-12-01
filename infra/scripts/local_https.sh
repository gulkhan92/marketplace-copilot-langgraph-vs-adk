#!/bin/bash
# Local HTTPS with mkcert and Caddy. Requires: brew install mkcert caddy
# Usage: infra/scripts/local_https.sh [cert|run]
set -euo pipefail
cd "$(dirname "$0")/../.."
case "${1:-run}" in
  cert)
    command -v mkcert >/dev/null || { echo "Install mkcert first: brew install mkcert" >&2; exit 1; }
    mkdir -p infra/certs
    mkcert -install
    mkcert -cert-file infra/certs/localhost.pem -key-file infra/certs/localhost-key.pem localhost 127.0.0.1 ::1
    ;;
  run)
    command -v caddy >/dev/null || { echo "Install Caddy first: brew install caddy" >&2; exit 1; }
    [ -f infra/certs/localhost.pem ] || "$0" cert
    caddy run --config infra/Caddyfile --adapter caddyfile
    ;;
esac
