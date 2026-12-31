#!/usr/bin/env bash
# Daily stream refresh on ben@kids (usatv-daily.timer, 06:00 Europe/Berlin, under flock).
# Prunes dead streams, harvests and injects working ones, gates on the tests and on the size of
# the result, then pushes main with the repository's deploy key.
#   NO_PUSH=1    commit locally only, for a supervised run
#   PUSH_ONLY=1  push a refresh that was committed (so it passed the gates) but never pushed
#   USATV_FORCE_PUBLISH=1  skip the size gate after checking a big drop by hand
# Each step and the outcome go to ~/.local/state/usatv/last.json; deploy/keeper.py watches that file.
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$HOME/.local/bin:$PATH" NO_COLOR=1
CONF="${USATV_RESOLV_CONF:-deploy/resolv.conf}"
keeper() { python3 deploy/keeper.py "$@"; }

# The router sends all port-53 DNS to NextDNS, which blocks some stream hosts, and prune counts an
# unresolvable host as dead. Only these steps run in a private mount namespace whose
# /etc/resolv.conf points at unbound on zen (DNS over TLS, see CLAUDE.md). Git stays outside it, so
# a broken resolver cannot stop a finished refresh from being pushed.
in_ns() {
    CONF="$CONF" unshare --user --map-root-user --mount bash -c \
        'mount --bind "$CONF" /etc/resolv.conf && exec "$@"' ns "$@"
}

STEP=start
step() { STEP=$1; echo "== $(date -Is) $1"; keeper mark running "$1"; }
finish() {
    code=$?
    if [ "$code" -eq 0 ]; then keeper mark ok "$STEP"; else keeper mark failed "$STEP" "$code"; fi
}
trap finish EXIT
trap 'exit 143' TERM INT

if [ "${PUSH_ONLY:-}" != 1 ]; then
    step pull
    git rebase --abort 2>/dev/null || true  # left by a killed run
    if [ -n "$(git status --porcelain -- catalog meta stream)" ]; then
        # Left by a run that failed a gate or was killed. Keep a copy, start from the last commit.
        git diff HEAD -- catalog meta stream | gzip > "${USATV_STATE:-$HOME/.local/state/usatv}/discarded.patch.gz"
        git restore --source=HEAD --staged --worktree -- catalog meta stream
    fi
    git pull -q --rebase origin main || { git rebase --abort 2>/dev/null; exit 1; }
    step sync; uv sync -q
    # unbound keeps lookups that never finish. At 1,000 per client it stops answering kids
    # (2026-12-20 to 12-31), so every run starts with an empty list.
    step resolver; keeper resolver --restart --conf "$CONF"
    step prune; in_ns uv run python -m harvester prune
    step harvest+inject; in_ns uv run python -m harvester run --no-resume
    step resolver-after; keeper resolver --conf "$CONF"
    step tests; in_ns uv run python -m unittest discover -s tests

    if [ -z "$(git status --porcelain -- catalog meta stream)" ]; then
        echo "No stream changes"
    else
        step gate; keeper gate
        step commit
        git add -- catalog meta stream
        git commit -q -m "feat: daily refresh - prune dead and inject working streams"
    fi
fi
if [ "${NO_PUSH:-}" = 1 ]; then echo "At $(git rev-parse --short HEAD), not pushed"; exit 0; fi
step push
git fetch -q origin main
if ! git merge-base --is-ancestor origin/main HEAD; then
    # Code pushed during the run is fine to build on. Data is not: the two were never tested together.
    if ! git diff --quiet HEAD...origin/main -- catalog meta stream; then
        echo "main has other channel data now; a new run is needed"; exit 3
    fi
    git rebase -q origin/main || { git rebase --abort; exit 1; }
fi
git push -q origin HEAD:main
echo "Pushed $(git rev-parse --short HEAD)"
