#!/bin/bash
# Runs once per install, inside the Odoo image: build the database, seed it, hand over the API key.
# Safe to run again: it does nothing that is already done.
set -euo pipefail
DB_ARGS=(--db_host "$DB_HOST" --db_user odoo --db_password "$PGPASSWORD")
q() { psql -h "$DB_HOST" -U odoo -d "$1" -Atc "$2" 2>/dev/null || true; }

until pg_isready -h "$DB_HOST" -U odoo >/dev/null 2>&1; do echo "waiting for the database"; sleep 3; done

if [ "$(q postgres "select 1 from pg_database where datname='$DB_NAME'")" != "1" ] \
   || [ "$(q "$DB_NAME" "select 1 from ir_module_module where name='purchase' and state='installed'")" != "1" ]; then
  echo "installing Odoo modules (a few minutes)"
  odoo "${DB_ARGS[@]}" -d "$DB_NAME" -i purchase,account,l10n_ch --stop-after-init --no-http
fi

if [ "$(q "$DB_NAME" "select 1 from res_users where login='ap-agent'")" != "1" ]; then
  echo "seeding suppliers, products and purchase orders"
  odoo shell "${DB_ARGS[@]}" -d "$DB_NAME" --no-http < /seed/seed.py > /tmp/seed.out 2>&1 || { tail -40 /tmp/seed.out; exit 1; }
  grep -v '^APIKEY=' /tmp/seed.out | grep -E "^(purchase|chart)" || true
  KEY=$(grep '^APIKEY=' /tmp/seed.out | tail -1 | cut -d= -f2)
  [ -n "$KEY" ] || { echo "seeding produced no API key"; tail -40 /tmp/seed.out; exit 1; }
  python3 /seed/put_secret.py "$KEY"
  echo "done: database seeded, API key stored in secret $API_KEY_SECRET"
else
  echo "database already seeded; nothing to do"
fi
