# USA TV Next

Static Stremio addon for US IPTV channels. GitHub raw URLs serve the JSON;
there is no application server. Follow the parent workspace's Git and testing rules.

## Harvester

Python 3.10+ managed with `uv`; stream verification requires `ffprobe`.
Run tests on zen or kids, with concurrency sized for the host.

```bash
uv run python -m harvester harvest
uv run python -m harvester test --limit 100
uv run python -m harvester report
uv run python -m harvester run
uv run python -m harvester.inject
```

`run` performs harvest, test and report; injection is separate and modifies the
published catalog. `sources.yaml` defines upstreams. `harvester/` owns parsing,
URL deduplication, DNS filtering, ffprobe checks and channel matching.
`data/` contains resumable state/results and remains gitignored.

## Data invariants

- Keep `catalog/tv/all.json`, genre slices, `meta/tv/` and `stream/tv/` consistent
  when adding channels or injecting streams. Inspect the actual files for counts.
- Match normalized channel names exactly or at a word boundary; preserve the
  non-US exclusions and the preference for a more-specific catalog channel.
- The region checks run on new and previously served feeds. Preserve Latino
  programming and multilingual audio. Put uncertain sources last and label
  them Unverified. A US guide ID identifies a source, not the language of ads.
- `harvester/mismatches.json` records wrong stations seen on 2026-12-13 in
  5f1063d, grouped by catalog name and on-screen evidence. Each key in a
  list is the SHA-256 digest of the exact UTF-8 URL. Recheck the picture
  before adding or removing a digest. Avoid blocking a whole host.
- `harvester/web.json` lists public HTTPS feeds tested in Stremio Web on
  Chrome on 2026-12-13 with the streaming service disconnected. Check video
  playback inside the app before changing this list. An HTTP success or an
  ffprobe result alone cannot confirm browser playback. The daily harvest
  retries failures on this list once at low concurrency. Keep the standard
  HLS hints and suppress the Web label on unverified or proxied entries.
- Use `type: stream` in `sources.yaml` for a reviewed station's public
  HLS master URL. `type: direct` reads a directory of channels and would
  treat the renditions inside a master as individual channels. Check the
  station logo and audio before setting a US guide ID. Keep credentials,
  account links and expiring URLs out of this file. To probe just these
  stations, run `uv run python -m harvester harvest --filter-type stream
  --no-resume` followed by `uv run python -m harvester test --no-resume`
  in an isolated worktree. Only inject a complete harvest into the full
  catalog, since missing probe results affect the Unverified labels.
- Stream quality comes from probe results. Excess ffprobe concurrency can create
  false failures; do not increase it without measuring on the test host.
- `manifest.json` identifies the addon; `public/` holds its images.

## Daily job

`deploy/daily.sh` runs on `ben@kids` from `~/usatv` (moved from zen on 2026-12-15: its 50
parallel ffprobes held zen's two cores at full load for hours), from ben's crontab at 06:00
Europe/Berlin (05:00 UTC in winter) under `flock` and `nice`, logging to `~/log/usatv-daily.log`:
prune, `run --no-resume` (a resumed run skips sources already harvested), the tests, then a push
of `main` with the repository's write deploy key `usatv daily job (kids)` (`~/.ssh/usatv_deploy`,
set in the clone's `core.sshCommand` with an SSH remote, commit signing off). `NO_PUSH=1` stops
after the local commit. kids and zen share the home line and its public IP. The router sends all
port-53 DNS to NextDNS, which blocks some stream hosts (`world-iptv.club`, ad-insertion hosts),
and prune counts an unresolvable host as dead. So the script re-runs itself in a private mount
namespace (`unshare --user --mount`, no root) whose `/etc/resolv.conf` is
`$USATV_RESOLV_CONF` (default `deploy/resolv.conf`, `127.0.0.2` for a run on zen; kids' crontab
sets `deploy/resolv-kids.conf`, zen's Tailscale address). Both point at unbound on zen (apt
package, `/etc/unbound/unbound.conf.d/usatv-doh.conf`, listening on `127.0.0.2:53` and
`100.64.196.40:53` for kids only), forwarding over DNS over TLS to 1.1.1.1 and 9.9.9.9; kids
has no sudo for its own. The rest of both hosts keeps NextDNS. Keep its ffprobe on FFmpeg 8 or
older: FFmpeg 9 verifies TLS certificates, even in HLS segments with `-tls_verify 0`, and prunes
streams that play (`tests/test_tester_tls.py` fails there). The previous job (May to 2026-08-24)
lived on a machine nobody recorded and never updated `stream/tv/`.

## Deployment

Pushing catalog/meta/stream changes to `yowmamasita/usa-tv-next` publishes the
files Stremio clients fetch. Validate changed JSON and exercise affected streams
before pushing. Documentation-only changes do not alter addon data.
