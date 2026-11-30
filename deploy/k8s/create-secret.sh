#!/usr/bin/env bash
# Create Secret mckenna-env (run by the operator; values are random and never printed).
#   deploy/k8s/create-secret.sh [namespace]
# Refuses to overwrite an existing secret (rotating POSTGRES_PASSWORD would lock the DB out).
set -euo pipefail
NS="${1:-mckenna}"
if kubectl -n "$NS" get secret mckenna-env >/dev/null 2>&1; then
  echo "secret $NS/mckenna-env already exists — not changed." >&2; exit 2
fi
kubectl get ns "$NS" >/dev/null 2>&1 || kubectl create ns "$NS" >/dev/null
umask 077
TMP="$(mktemp)"; trap 'rm -f "$TMP"' EXIT
python3 - "$TMP" <<'PY'
import secrets, sys
pg = secrets.token_hex(24)
open(sys.argv[1], "w").write("\n".join([
    f"POSTGRES_PASSWORD={pg}",
    f"DATABASE_URL=postgresql+psycopg://makenna:{pg}@postgres:5432/makenna",
    f"MAKENNA_SESSION_SECRET={secrets.token_hex(32)}",
    f"MAIL_UNSUBSCRIBE_SECRET={secrets.token_hex(32)}",
]) + "\n")
PY
kubectl -n "$NS" create secret generic mckenna-env --from-env-file="$TMP" >/dev/null
echo "created secret $NS/mckenna-env (keys: POSTGRES_PASSWORD, DATABASE_URL, MAKENNA_SESSION_SECRET, MAIL_UNSUBSCRIBE_SECRET; values not shown)"
