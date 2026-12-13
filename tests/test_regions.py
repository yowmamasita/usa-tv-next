"""Feed labels from the December 13 harvest. Provider URLs replaced with loopback URLs."""
import asyncio
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from harvester import inject, tester

ROWS = json.loads((Path(__file__).parent / "fixtures/regions-2026-12-13.json").read_text())


def channel(name):
    return {"id": "test", "name": name, "genre": "Latino" if name == "Telemundo" else "TV"}


def replay(root, name, entries, row, legacy=()):
    for folder in ("meta", "stream", "genre"):
        (root / folder).mkdir()
    ch = dict(channel(name), streams=entries)
    (root / "all.json").write_text(json.dumps({"metas": [ch]}))
    (root / "meta/test.json").write_text(json.dumps({"meta": ch}))
    served = root / "stream/test.json"
    served.write_text(json.dumps({"streams": [*entries, *legacy]}))
    results = root / "results.json"
    results.write_text(json.dumps([{"status": "working", **row}]))
    with patch.multiple(inject, CATALOG_PATH=root / "all.json", META_DIR=root / "meta",
                        STREAM_DIR=root / "stream", GENRE_DIR=root / "genre"):
        inject.inject(str(results))
        inject.inject(str(results))
    return json.loads(served.read_text())["streams"]


class Regions(unittest.TestCase):
    def test_harvest_matches(self):
        accepted = {"ESPN (United States) HD (720p)", "ABC 7 Denver CO (KMGH) (720p)",
                    "Tennis Channel (US)", "Telemundo Noticias California", "BBC News",
                    "NBC KNTV (1080p)", "Tennis Channel (1080p)", "ABC WWAY 3 (720p)", "Fox Sports 1 (720p)"}
        for row in ROWS:
            with self.subTest(source=row["channel_name"]):
                ch = channel(row["channel"])
                matches = inject._match_streams([ch], [row], {inject._normalize(ch["name"])})
                self.assertEqual(bool(matches), row["channel_name"] in accepted)

    def test_existing_mismatch_is_removed_from_every_route(self):
        row = next(row for row in ROWS if row["channel"] == "MeTV")
        entry = {"url": "http://127.0.0.1/wrong", "description": "HV:IPTVBD"}
        legacy = {"url": "http://127.0.0.1/legacy", "description": "legacy"}
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            served = replay(root, "MeTV", [entry], dict(row, url=entry["url"]), [legacy])
            for path in ("all.json", "genre/genre=TV.json", "meta/test.json", "stream/test.json"):
                with self.subTest(path=path):
                    self.assertNotIn(entry["url"], (root / path).read_text())
            self.assertEqual([s["url"] for s in served], [legacy["url"]])
            self.assertIn("Unverified", served[0]["description"])

    def test_audio_language_and_multiple_tracks(self):
        samples = json.loads((Path(__file__).parent / "fixtures/audio-2026-12-13.json").read_text())
        spanish = samples["CBS"]["streams"]
        english = samples["ABC"]["streams"]
        for tracks, accepted in [(spanish, False), (english, True), (samples["ESPN"]["streams"], True)]:
            proc = AsyncMock(returncode=0)
            proc.communicate.return_value = (json.dumps({"streams": tracks}).encode(), b"")
            with patch.object(asyncio, "create_subprocess_exec", return_value=proc):
                result = asyncio.run(tester.test_stream("http://127.0.0.1/"))
            row = dict(result.model_dump(), channel_name="CBS")
            with self.subTest(languages=result.codecs):
                self.assertEqual(bool(inject._match_streams([channel("CBS")], [row], {"cbs"})), accepted)
                row["channel_name"] = "Telemundo"
                self.assertTrue(inject._match_streams([channel("Telemundo")], [row], {"telemundo"}))

    def test_us_feed_precedes_unknowns_in_catalog_and_playback(self):
        us = next(r for r in ROWS if r["tvg_id"] == "ESPN.us@HD")
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            legacy = {"url": "http://127.0.0.1/old", "description": "HV:OLD"}
            streams = replay(root, "ESPN", [legacy], dict(us, url="http://127.0.0.1/us"))
            self.assertEqual(streams, json.loads((root / "all.json").read_text())["metas"][0]["streams"])
            self.assertEqual([s["url"] for s in streams], ["http://127.0.0.1/us", legacy["url"]])
            self.assertEqual(streams[1]["description"].count("Unverified"), 1)

    def test_expanded_sports_name_belongs_to_the_specific_channel(self):
        row = next(r for r in ROWS if r["tvg_id"] == "FoxSports1.us@HD")
        channels = [{"name": name, "id": name} for name in ("Fox", "Fox Sports", "FS1")]
        matches = inject._match_streams(channels, [row], {"fox", "foxsports", "fs1"})
        self.assertEqual(list(matches), ["FS1"])

    def test_reviewed_mismatches_are_not_served(self):
        root = Path(__file__).resolve().parents[1]
        observations = json.loads((root / "harvester/mismatches.json").read_text())
        for ch in json.loads(inject.CATALOG_PATH.read_text())["metas"]:
            served = json.loads((inject.STREAM_DIR / (ch["id"] + ".json")).read_text())["streams"]
            digests = {hashlib.sha256(s["url"].encode()).hexdigest() for s in served}
            for reason, wrong in observations.get(ch["name"], {}).items():
                with self.subTest(channel=ch["name"], reason=reason):
                    self.assertTrue(digests.isdisjoint(wrong))

    def test_video_replaces_stale_audio_label(self):
        samples = json.loads((Path(__file__).parent / "fixtures/audio-2026-12-13.json").read_text())
        proc = AsyncMock(returncode=0)
        proc.communicate.return_value = (json.dumps(samples["Tennis Channel"]).encode(), b"")
        with patch.object(asyncio, "create_subprocess_exec", return_value=proc):
            result = asyncio.run(tester.test_stream("http://127.0.0.1/"))
        row = dict(result.model_dump(), channel_name="Tennis Channel")
        entry = {"url": result.url, "description": "HV:CDN-UE1-PROD", "name": "Audio"}
        with tempfile.TemporaryDirectory() as d:
            streams = replay(Path(d), "Tennis Channel", [entry], row)
            self.assertEqual(streams[0]["name"], "SD")

    def test_intermittent_link_is_kept_after_untested_fallback(self):
        us = next(r for r in ROWS if r["tvg_id"] == "ESPN.us@HD")
        failed = {"url": "http://127.0.0.1/timeout", "description": "HV:OLD"}
        fallback = {"url": "http://127.0.0.1/other", "description": "HV:OTHER"}
        result = dict(us, url=failed["url"], status="timeout")
        with tempfile.TemporaryDirectory() as d:
            streams = replay(Path(d), "ESPN", [failed, fallback], result)
            self.assertEqual([s["url"] for s in streams], [fallback["url"], failed["url"]])
            self.assertIn("Unverified", streams[-1]["description"])
