"""Region and audio evidence for USA TV Next's harvested feeds."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

# Some playlists provide only a generic name and untagged audio. These
# exact URL/channel pairs were checked on screen on 2026-12-13.
_MISMATCHES = {
    name: {digest for group in observations.values() for digest in group}
    for name, observations in json.loads(Path(__file__).with_name("mismatches.json").read_text()).items()
}

# An IPTV guide ID can put a foreign edition under .us (ESPNLatinAmerica.us@Colombia).
_COUNTRY = re.compile(r"\.([a-z]{2})(?:@|$)", re.I)
_FOREIGN = re.compile(
    r"\b(?:latin(?:\s*america)?|latam|espa[nñæ]ol|spanish|noticias|novelas|universo|"
    r"bangladesh|polska|poland|romania|bulgaria|czech republic|brasil|brazil|"
    r"colombia|argentina|mexico|portuguese|deutsch|germany|france|italy|"
    r"sweden|austria|australia|canada|india|arabic|pashto|prima news|news\s*18)\b|"
    r"عربي|[\[(](?:AT|AU|BR|CA|CH|CZ|DE|DK|ES|FR|IN|IT|MX|PL|PT|RO|RU|SE|TR)[\])]",
    re.I,
)
_US = re.compile(r"\b(?:US|USA(?! Network)|United States)\b|🇺🇸", re.I)


def foreign_audio(channel: dict, languages: list[str]) -> bool:
    # Empty means the provider didn't identify the audio tracks.
    return (channel.get("genre") != "Latino" and bool(languages)
            and not {"en", "eng"}.intersection(languages))


def incompatible(channel: dict, result: dict) -> bool:
    """Reject explicit conflicts, including on an exact normalized name."""
    blocked = _MISMATCHES.get(channel["name"])
    if blocked and hashlib.sha256(result.get("url", "").encode()).hexdigest() in blocked:
        return True
    name = result.get("channel_name") or ""
    tvg = (result.get("tvg_id") or "").lower()
    if tvg.startswith("mjh-radio-") or result.get("group") == "境外广播":
        return True
    if channel.get("genre") == "Latino":
        return False

    audio = (result.get("codecs") or {}).get("audio_languages", [])
    if foreign_audio(channel, audio):
        return True

    country = _COUNTRY.search(tvg)
    if country and country[1] != "us":
        # The BBC's North American service uses BBCNews.uk@NorthAmerica.
        if not (channel["name"] == "BBC News" and tvg in {"bbcnews.uk", "bbcnews.uk@northamerica"}):
            return True

    variant = tvg.partition("@")[2]
    if variant in {"br", "ca", "de", "fr", "mx", "uk"} or _FOREIGN.search(variant):
        return True
    if "latinamerica" in tvg or "enespanol" in tvg or "latam" in tvg:
        return True
    group = result.get("group") or ""
    if _FOREIGN.search(name) or _FOREIGN.search(group) or group.lower() == "au":
        return True
    # Normalizing strips non-Latin letters, turning unrelated names into
    # apparent exact matches. Other services share a network's prefix.
    if channel["name"] in {"TNT", "TBS", "ESPN", "HBO"}:
        if name and not name.lower().startswith(channel["name"].lower()):
            return True
        if re.match(r"(?:TNT (?:music|sports?|series)|HBO (?:boxing|plus|pop|xtreme|mundi)|"
                    r"(?:ESPN|HBO) (?:premium|\d+(?:hd|sd)?))\b", " ".join(name.split()), re.I):
            return True
    if channel["name"] == "Fox Sports" and tvg.partition("@")[0] in {"foxsports1.us", "foxsports2.us"}:
        return True
    return False


def us_source(result: dict) -> bool:
    tvg = result.get("tvg_id") or ""
    country = _COUNTRY.search(tvg)
    return bool((country and country[1].lower() == "us")
                or tvg.lower() == "bbcnews.uk@northamerica"
                or _US.search(result.get("channel_name") or "")
                or _US.search(result.get("group") or ""))
