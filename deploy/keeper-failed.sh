#!/bin/bash
# usatv-keeper-failed.service: the keeper itself broke, so nobody watches the refresh. Plain shell on
# purpose. At most one message a day.
set -euo pipefail
stamp="$HOME/.local/state/usatv/keeper-failed"
mkdir -p "${stamp%/*}"
[ -z "$(find "$stamp" -mmin -1440 2>/dev/null)" ] || exit 0
curl -fsS -m 20 -H 'Content-Type: application/json' \
    -d '{"content": "❌ kids: `usatv-keeper` failed, nobody is watching the USA TV Next refresh. See `journalctl --user -u usatv-keeper`"}' \
    "$(cat "$HOME/.platform-alerts-webhook")"
touch "$stamp"
