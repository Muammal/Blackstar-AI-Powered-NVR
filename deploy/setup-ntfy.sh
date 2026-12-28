#!/usr/bin/env bash
# Black Star NVR: create the phone-alert accounts on the private ntfy server.
#   guards         - read-only: security staff log in with this in the ntfy app
#   blackstar-nvr  - send-only: the NVR posts alerts with an access token
# You type the passwords when prompted (never shown or stored). The token goes
# straight into .env (never printed), then the NVR and the health watchdog restart with it.
# Safe to re-run.
set -euo pipefail
cd "$(dirname "$0")"
topic="security-alerts"

[ -f .env ] || { echo "Create .env first (cp .env.example .env)"; exit 1; }
user_exists() { docker compose exec -T ntfy ntfy user list 2>&1 | grep -q "user $1 "; }

if user_exists guards; then echo "1/3  Guards' account exists."; else
  echo "1/3  Choose a password for the guards' account (user: guards)."
  docker compose exec ntfy ntfy user add guards
fi
docker compose exec -T ntfy ntfy access guards "$topic" read-only >/dev/null

if user_exists blackstar-nvr; then echo "2/3  NVR sender account exists."; else
  echo "2/3  Choose any long password for the NVR's sender account (not needed again)."
  docker compose exec ntfy ntfy user add blackstar-nvr
fi
docker compose exec -T ntfy ntfy access blackstar-nvr "$topic" write-only >/dev/null

echo "3/3  Creating the NVR's access token ..."
token=$(docker compose exec -T ntfy ntfy token add blackstar-nvr 2>&1 | grep -o 'tk_[A-Za-z0-9]*' | head -1)
[ -n "$token" ] || { echo "Could not create the token. Is the ntfy container running?"; exit 1; }
sed -i "s|^FRIGATE_NTFY_TOKEN=.*|FRIGATE_NTFY_TOKEN=${token}|" .env
echo "     Token saved to .env."

docker compose up -d blackstar-nvr watchdog >/dev/null
echo "Done. Guards: install the ntfy app, add server \$NTFY_BASE_URL, log in as 'guards', subscribe to '$topic'."
