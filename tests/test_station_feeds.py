"""Public listings and live master playlists recorded for #4 and #10."""
import asyncio
import json
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from harvester import cli, inject
from harvester.config import SOURCES_FILE
from harvester.dedup import deduplicate
from harvester.models import ParsedStream, SourceConfig, StreamTestResult
from harvester.sources.direct import DirectSource

FEEDS = json.loads((Path(__file__).parent / "fixtures/metv-tbs-2026-12-13.json").read_text())


def url(name):
    return FEEDS[name]["listing"].splitlines()[-1].split(",")[-1]


class StationFeeds(unittest.TestCase):
    def test_daily_sources_include_the_missed_feeds(self):
        configured = cli._load_sources(SOURCES_FILE, filter_type="stream")
        for name in FEEDS:
            with self.subTest(channel=name):
                self.assertIn(url(name), [src.url for src in configured])

    def test_master_is_one_stream_and_matches_only_its_station(self):
        channels = [{"name": n, "id": n} for n in ("MeTV", "MeTV Toons", "TBS", "TNT")]
        norms = {inject._normalize(c["name"]) for c in channels}
        configured = {s.url: s for s in cli._load_sources(SOURCES_FILE)}
        for name in FEEDS:
            with self.subTest(channel=name):
                src = configured.get(url(name), SourceConfig(type="direct", name=name, url=url(name)))
                scraper = cli._get_scraper(src)
                with patch.object(DirectSource, "fetch_url", AsyncMock(return_value=FEEDS[name]["manifest"])):
                    rows = asyncio.run(scraper.fetch(None))
                self.assertEqual([r.url for r in rows], [url(name)])
                entry = rows[0]
                self.assertEqual(entry.channel_name, name)
                other = ParsedStream(url=entry.url, channel_name="Another playlist label")
                for pair in ([entry, other], [other, entry]):
                    self.assertEqual(deduplicate(list(pair))[0].channel_name, name)
                result = dict(entry.model_dump(), status="working")
                self.assertEqual(inject._match_streams(channels, [result], norms), {name: [result]})
                item = inject._make_stream_entry(result)
                prepared = inject._prepare({"name": name}, [item], {entry.url: result})
                self.assertNotIn("Unverified", prepared[0]["description"])
                self.assertTrue(prepared[0]["behaviorHints"]["notWebReady"])

    def test_existing_playlist_filter_applies_to_station_urls(self):
        src = SourceConfig(type="stream", name="Test", url="https://example.org/user/password/1234.ts")
        self.assertEqual(asyncio.run(cli._get_scraper(src).fetch(None)), [])

    def test_retry_reviewed_stream_once_and_keep_failure_if_still_offline(self):
        source = ParsedStream(channel_name="MeTV", url=url("MeTV"), source_id="stream:MeTV")
        first = StreamTestResult(url=source.url, status="timeout", sources=["other", source.source_id])
        final = StreamTestResult(url=source.url, status="dead", sources=first.sources)
        probes = AsyncMock(side_effect=[[first], [final]])
        with patch.object(cli, "test_streams", probes), patch.object(cli, "save_test_state"), \
                patch.object(cli, "save_results") as save:
            results = asyncio.run(cli._test([source], 8, 50, False))
        self.assertEqual(probes.await_count, 2)
        self.assertEqual(results, [final])
        save.assert_called_once_with([final])
