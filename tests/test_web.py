"""ABC stream served to Stremio Web by 280f6b0 on 2026-12-13."""
import asyncio
import json
import unittest
from pathlib import Path

from unittest.mock import AsyncMock, patch

from harvester import cli, inject
from harvester.models import ParsedStream, StreamTestResult

FIXTURES = Path(__file__).parent / "fixtures"
ABC = json.loads((FIXTURES / "abc-web-280f6b0.json").read_text())


class WebPlayback(unittest.TestCase):
    def test_only_tested_web_feeds_get_a_label(self):
        ch = {"name": "ABC"}
        row = dict(ABC, tvg_id="ABC.us", status="working")
        by_url = {ABC["url"]: row}
        prepared = inject._prepare(ch, [ABC], by_url)
        self.assertEqual(prepared[0]["behaviorHints"], ABC["behaviorHints"])
        self.assertIn("Web", prepared[0]["description"])
        self.assertEqual(inject._prepare(ch, prepared, by_url), prepared)
        for other in (dict(ABC, url=ABC["url"] + "?variant=2"),
                      dict(ABC, behaviorHints={"notWebReady": True, "proxyHeaders": {"request": {"X-Test": "1"}}})):
            result = inject._prepare(ch, [other], by_url)[0]
            self.assertEqual(result["behaviorHints"], other["behaviorHints"])
            self.assertNotIn("Web", result["description"])

    def test_failed_probe_revokes_web_label_and_keeps_other_hints(self):
        ch = {"name": "ABC"}
        row = dict(ABC, tvg_id="ABC.us", status="working")
        entry = dict(ABC, behaviorHints={"notWebReady": True, "countryWhitelist": ["US"]})
        prepared = inject._prepare(ch, [entry], {ABC["url"]: row})
        self.assertIn("Web", prepared[0]["description"])
        self.assertEqual(prepared[0]["behaviorHints"], entry["behaviorHints"])
        row["status"] = "timeout"
        result = inject._prepare(ch, prepared, {ABC["url"]: row})[0]
        self.assertEqual(result["behaviorHints"], entry["behaviorHints"])
        self.assertEqual(result["description"], ABC["description"] + " · Unverified")

    def test_bulk_timeout_gets_a_small_retry_before_injection(self):
        rows = json.loads((FIXTURES / "abc-probes-2026-12-13.json").read_text())
        timeout, recovered = [StreamTestResult(**r) for r in rows]
        stream = ParsedStream(**rows[0])
        other = ParsedStream(url="https://example.org/other")
        failed = StreamTestResult(url=other.url, status="dead")
        probe = AsyncMock(side_effect=[[timeout, failed], [recovered]])
        with patch.object(cli, "test_streams", probe), patch.object(cli, "save_test_state"), \
                patch.object(cli, "save_results") as save:
            results = asyncio.run(cli._test([stream, other], 8, 50, False))
        self.assertEqual(results, [recovered, failed])
        save.assert_called_once_with(results)
        self.assertEqual(probe.call_args.args[0], [stream])
        self.assertLessEqual(probe.call_args.kwargs["concurrency"], 3)
