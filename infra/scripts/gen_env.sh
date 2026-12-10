#!/bin/bash
# Creates .env from .env.example with random local passwords. Does nothing if .env exists.
set -euo pipefail
cd "$(dirname "$0")/../.."
if [ -f .env ]; then echo ".env already exists"; exit 0; fi
cp .env.example .env
for key in POSTGRES_SUPERUSER_PASSWORD APP_OWNER_PASSWORD APP_USER_PASSWORD APP_FULL_PASSWORD AGENT_RO_PASSWORD AGENT_REVIEWS_PASSWORD; do
  pw=$(openssl rand -hex 16)
  sed -i.bak "s/^${key}=.*/${key}=${pw}/" .env
done
for key in JWT_SECRET AUDIT_HASH_KEY; do
  sed -i.bak "s/^${key}=.*/${key}=$(openssl rand -hex 32)/" .env
done
for key in DEMO_ADMIN_PASSWORD DEMO_ANALYST_PASSWORD DEMO_SELLER_PASSWORD DEMO_VIEWER_PASSWORD; do
  sed -i.bak "s/^${key}=.*/${key}=demo-$(openssl rand -hex 8)/" .env
done
rm -f .env.bak
echo "Created .env with generated local passwords"
