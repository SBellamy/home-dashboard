#!/usr/bin/env bash
# One-time setup for compose.metrics.yaml. Safe to run again: it keeps existing data and passwords.
set -euo pipefail
cd "$(dirname "$0")/.."
# Create the folders first, or Docker creates them as root and nothing can write to them.
mkdir -p data/metrics/{prometheus,grafana,disk-probe}
chmod 700 data/metrics/{prometheus,grafana}
grafana=data/metrics/grafana-admin-password
prometheus=data/metrics/prometheus-password
web=data/metrics/prometheus-web.yml
for file in "$grafana" "$prometheus" "$web"; do
  if [[ -e $file && ! -f $file ]]; then
    echo "$file is a folder, probably made by Docker. Remove it, then run this again." >&2
    exit 1
  fi
done

# Each file is written elsewhere and moved into place when finished, so a failure never leaves an
# empty one: with an empty password file, Grafana falls back to admin / admin.
umask 077
new=$(mktemp data/metrics/new.XXXXXX)
trap 'rm -f "$new"' EXIT
new_password() {
  if [[ ! -s $1 ]]; then
    openssl rand -base64 24 | tr -d '\n' > "$new"
    [[ -s $new ]]
    mv "$new" "$1"
  fi
}
new_password "$grafana"
new_password "$prometheus"

# Prometheus only accepts a bcrypt hash of its password. Caddy can make one, and is already used here.
if [[ ! -s $web || $prometheus -nt $web ]]; then
  hash=$(docker run --rm -i --network none caddy:2-alpine@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0 \
    caddy hash-password --algorithm bcrypt --bcrypt-cost 10 < "$prometheus")
  [[ $hash == '$2'* ]]
  printf 'basic_auth_users:\n  grafana: "%s"\n' "$hash" > "$new"
  mv "$new" "$web"
fi
echo "Ready. Sign in to Grafana as admin with the password in $grafana"
