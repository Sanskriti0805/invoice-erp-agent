#!/bin/bash
# Put the demo ERP and the agent's queue back to the freshly seeded state, in seconds.
# The first run takes a snapshot of the database; later runs restore it.
#   bash deploy/kind/reset.sh [release-name]
set -euo pipefail
R=${1:-demo}; N=$R-invoice-agent
K="kubectl --context kind-invoice-agent"
sql() { $K exec "$N-db-0" -- psql -U odoo -d postgres -Atc "$1"; }

$K exec "deploy/$N" -- sh -c 'rm -f /data/queue.sqlite3* /data/inbox/*' 2>/dev/null || true
$K scale "deploy/$N" "deploy/$N-odoo" --replicas=0 >/dev/null
$K wait --for=delete pod -l "app.kubernetes.io/instance=$R,app.kubernetes.io/component in (odoo,agent)" --timeout=90s >/dev/null 2>&1 || true
sql "select pg_terminate_backend(pid) from pg_stat_activity where datname in ('invoice_agent','invoice_agent_seeded')" >/dev/null
if [ "$(sql "select 1 from pg_database where datname='invoice_agent_seeded'")" != "1" ]; then
  sql 'create database invoice_agent_seeded template invoice_agent' >/dev/null
  echo "snapshot taken"
else
  sql 'drop database invoice_agent' >/dev/null
  sql 'create database invoice_agent template invoice_agent_seeded' >/dev/null
  echo "restored from snapshot"
fi
$K scale "deploy/$N" "deploy/$N-odoo" --replicas=1 >/dev/null
$K rollout status "deploy/$N-odoo" --timeout=180s >/dev/null
$K rollout status "deploy/$N" --timeout=120s >/dev/null
echo "ready"
