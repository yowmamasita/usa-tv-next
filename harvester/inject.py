"""Inject working harvested streams into existing Stremio addon catalogs."""
from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import urlparse

from harvester.regions import incompatible, us_source

CATALOG_PATH = Path(__file__).resolve().parent.parent / "catalog" / "tv" / "all.json"
META_DIR = Path(__file__).resolve().parent.parent / "meta" / "tv"
GENRE_DIR = Path(__file__).resolve().parent.parent / "catalog" / "tv" / "all"
STREAM_DIR = Path(__file__).resolve().parent.parent / "stream" / "tv"

_NON_US_SUFFIXES = [
    "international", "italia", "indonesia", "finland", "arabic", "uk ",
    "canada", "brasil", "brazil", "india", "japan", "korea", "turkish",
    "turkey", "europe", "asia", "africa", "españa", "france", "french",
    "german", "deutsch", "portugal", "chinese", "russian", "australia",
    "philippines", "pakistan", "middle east", "baltia", "baltic",
    "français", "pусский", "español", " sub", " ava",
]

_NON_US_URL_PATTERNS = ["qvcuk", "tvkaista.net"]


def _normalize(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _quality_label(result: dict) -> str:
    res = (result.get("codecs") or {}).get("resolution", "")
    if not res:
        codec = (result.get("codecs") or {}).get("video", "")
        if not codec:
            return "Audio"
        return "SD"
    w = int(res.split("x")[0]) if "x" in res else 0
    if w >= 1920:
        return "FHD"
    if w >= 1280:
        return "HD"
    if w >= 720:
        return "SD"
    return "SD"


def _source_tag(url: str) -> str:
    host = urlparse(url).hostname or ""
    parts = host.replace("www.", "").split(".")
    if len(parts) >= 2:
        return parts[0][:12].upper()
    return "HV"


def _make_stream_entry(result: dict) -> dict:
    quality = _quality_label(result)
    tag = _source_tag(result["url"])
    return {
        "url": result["url"],
        "behaviorHints": {"notWebReady": True},
        "name": quality,
        "description": f"HV:{tag}",
    }


def _match_streams(channels: list[dict], working: list[dict], catalog_norms: set[str]) -> dict[str, list[dict]]:
    """Match working streams to catalog channels. Returns {channel_id: [results]}."""
    matches: dict[str, list[dict]] = {}

    for ch in channels:
        ch_name = ch["name"]
        ch_norm = _normalize(ch_name)
        ch_lower = ch_name.lower().strip()
        ch_id = ch["id"]

        # A catalog TVG ID pins a regional feed. Even exact names can
        # describe different countries or a separately programmed channel.
        required_id = ch.get("tvgId")
        for r in working:
            if required_id and r.get("tvg_id") != required_id:
                continue
            stream_name = (r.get("channel_name") or "").strip()
            if not stream_name:
                continue
            s_norm = _normalize(stream_name)
            s_lower = stream_name.lower().strip()

            # US guide IDs disambiguate FS1 from Salzburg's unrelated FS1.
            if ch_norm in {"fs1", "fs2"} and s_norm.startswith("foxsports" + ch_norm[-1]):
                guide = (r.get("tvg_id") or "").lower().partition("@")[0]
                if guide == f"foxsports{ch_norm[-1]}.us":
                    s_norm = ch_norm
            if not s_norm.startswith(ch_norm) or incompatible(ch, r):
                continue
            url_lower = r.get("url", "").lower()
            if any(pat in url_lower for pat in _NON_US_URL_PATTERNS):
                continue
            if s_norm == ch_norm:
                matches.setdefault(ch_id, []).append(r)
                continue

            if len(ch_norm) < 3:
                continue
            if not s_lower.startswith(ch_lower):
                continue
            if len(s_lower) > len(ch_lower) and s_lower[len(ch_lower)] not in " ([-/":
                continue

            suffix = stream_name[len(ch_name):].lower()
            if any(ind in suffix for ind in _NON_US_SUFFIXES):
                continue

            more_specific = any(
                other != ch_norm and other.startswith(ch_norm) and s_norm.startswith(other)
                for other in catalog_norms
            )
            if more_specific:
                continue

            matches.setdefault(ch_id, []).append(r)

    return matches


DEAD_HOSTS = ("tvpass.org",)  # NXDOMAIN since tvpass.org shut down (GitHub #3 #4 #5 #6)


def merged_streams(served: list[dict], catalog: list[dict]) -> list[dict]:
    """A stream file's streams with the catalog's added, minus any on a dead host."""
    urls = {s.get("url") for s in served}
    merged = served + [s for s in catalog if s.get("url") not in urls]
    return [s for s in merged if not any(host in s.get("url", "") for host in DEAD_HOSTS)]


_UNVERIFIED = " · Unverified"


# Direct playback in Stremio Web was checked separately from ffprobe.
WEB_FEEDS = json.loads(Path(__file__).with_name("web.json").read_text())
_WEB_PREFIX = "Web · "


def _web_playback(channel: dict, entry: dict) -> dict:
    description = entry.get("description", "").removeprefix(_WEB_PREFIX)
    if (entry["url"] in WEB_FEEDS.get(channel["name"], ())
            and entry["url"].startswith("https://")
            and not (entry.get("behaviorHints") or {}).get("proxyHeaders")
            and "Unverified" not in description):
        description = _WEB_PREFIX + description
    return dict(entry, description=description)


def _prepare(channel: dict, streams: list[dict], by_url: dict[str, dict]) -> list[dict]:
    """Apply the same checks to catalog and playback, including old and restored URLs."""
    ranked = []
    for entry in streams:
        row = by_url.get(entry["url"], entry)
        if incompatible(channel, row):
            continue
        # A previous probe may only have seen the audio rendition of an HLS feed.
        if entry.get("name") == "Audio" and (row.get("codecs") or {}).get("video"):
            entry = dict(entry, name=_quality_label(row))
        description = entry.get("description", "").removesuffix(_UNVERIFIED)
        if description == "Unverified":
            description = ""
        failed = row.get("status") in {"dead", "timeout"}
        if not failed and us_source(row):
            guide_name = (row.get("tvg_id") or "").split(".")[0]
            rank = 0 if _normalize(guide_name) == _normalize(channel["name"]) else 1
        else:
            languages = (row.get("codecs") or {}).get("audio_languages", [])
            rank = 2 if {"en", "eng"}.intersection(languages) else 3
            if failed:
                rank = 4
            description = description + _UNVERIFIED if description else "Unverified"
        ranked.append((rank, _web_playback(channel, dict(entry, description=description))))
    return [entry for _, entry in sorted(ranked, key=lambda pair: pair[0])]


def _write(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, separators=(",", ":")))


def inject(test_results_path: str = "data/test_results.json") -> dict:
    results_path = Path(__file__).resolve().parent.parent / test_results_path
    results = json.loads(results_path.read_text())
    working = [r for r in results if r["status"] == "working"]
    by_url = {r["url"]: r for r in results}

    catalog = json.loads(CATALOG_PATH.read_text())
    channels = catalog["metas"]
    catalog_norms = {_normalize(ch["name"]) for ch in channels}
    channel_matches = _match_streams(channels, working, catalog_norms)
    stats = {"channels_updated": 0, "streams_added": 0}
    genre_channels: dict[str, list] = {}
    for ch in channels:
        streams = list(ch.get("streams", []))
        existing_urls = {s["url"] for s in streams}
        for row in channel_matches.get(ch["id"], []):
            if row["url"] not in existing_urls:
                streams.append(_make_stream_entry(row))
                existing_urls.add(row["url"])
                stats["streams_added"] += 1

        prepared = _prepare(ch, streams, by_url)
        if prepared != ch.get("streams", []):
            stats["channels_updated"] += 1
        ch["streams"] = prepared
        genre = ch.get("genre", "")
        if genre:
            genre_channels.setdefault(genre, []).append(ch)

        filename = f"{ch['id']}.json"
        _write(META_DIR / filename, {"meta": ch})
        stream_file = STREAM_DIR / filename
        served = json.loads(stream_file.read_text())["streams"] if stream_file.exists() else []
        # Some live URLs exist only in the stream resource (GitHub #6).
        merged = merged_streams(served, prepared)
        _write(stream_file, {"streams": _prepare(ch, merged, by_url)})

    _write(CATALOG_PATH, catalog)
    GENRE_DIR.mkdir(parents=True, exist_ok=True)
    for genre, chs in genre_channels.items():
        _write(GENRE_DIR / f"genre={genre}.json", {"metas": chs})

    return stats


if __name__ == "__main__":
    stats = inject()
    print(f"Channels updated: {stats['channels_updated']}")
    print(f"Streams added: {stats['streams_added']}")
