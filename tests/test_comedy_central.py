"""Names and TVG IDs from the Dec 12 harvest, without the provider URLs."""
import asyncio
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from harvester import inject, tester
from harvester.models import ParsedStream, StreamStatus, StreamTestResult

ROWS = json.loads((Path(__file__).parent / "fixtures/comedy-central-2026-12-12.json").read_text())
EAST = "ComedyCentral.us@East"


class ComedyCentral(unittest.TestCase):
    def test_only_us_east_is_added_even_when_other_feeds_play(self):
        async def working(url, **kwargs):
            return StreamTestResult(url=url, status=StreamStatus.WORKING)

        streams = [ParsedStream(url=f"http://127.0.0.1/{i}", **row) for i, row in enumerate(ROWS)]
        with patch.object(tester, "test_stream", working):
            results = asyncio.run(tester.test_streams(streams))
        channel = {"name": "Comedy Central", "id": "test", "tvgId": EAST}
        matches = inject._match_streams([channel], [r.model_dump() for r in results], {"comedycentral"})
        self.assertCountEqual(
            [r["channel_name"] for r in matches.get("test", [])],
            [row["channel_name"] for row in ROWS if row["tvg_id"] == EAST],
        )

    def test_channel_in_both_catalogs_and_playback(self):
        rows = json.loads(inject.CATALOG_PATH.read_text())["metas"]
        matches = [c for c in rows if c["name"] == "Comedy Central"]
        self.assertEqual(len(matches), 1)
        channel = matches[0]
        self.assertEqual(channel["tvgId"], EAST)
        self.assertEqual(channel["genre"], "Entertainment")
        genre = json.loads((inject.GENRE_DIR / "genre=Entertainment.json").read_text())["metas"]
        self.assertEqual([c for c in genre if c["id"] == channel["id"]], matches)
        filename = channel["id"] + ".json"
        self.assertEqual(json.loads((inject.META_DIR / filename).read_text())["meta"], channel)
        served = json.loads((inject.STREAM_DIR / filename).read_text())["streams"]
        self.assertEqual(inject.merged_streams(served, channel["streams"]), served)
