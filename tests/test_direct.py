"""Public iptv-org US playlist on 2026-12-13."""
import unittest
from pathlib import Path

from harvester import inject, parser

FIXTURES = Path(__file__).parent / "fixtures"
LISTING = (FIXTURES / "metv-toons-2026-12-13.m3u").read_text()


class DirectPlayback(unittest.TestCase):
    def test_public_cdn_numeric_prefix_matches_toons_only(self):
        rows = [s.model_dump() for s in parser.parse_m3u(LISTING)]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["tvg_id"], "MeTVToons.us@SD")
        channels = [{"name": n, "id": n} for n in ("MeTV", "MeTV Toons")]
        matches = inject._match_streams(channels, rows, {"metv", "metvtoons"})
        self.assertEqual(matches, {"MeTV Toons": rows})

    def test_private_paths_stay_excluded(self):
        base = LISTING.splitlines()[-1]
        for url in (base.replace("out/v1", "account/password"),
                    base.replace("akamaized.net", "akamaized.net.example.org"),
                    base + "?username=user&password=password",
                    "https://example.org/user/password/1234.ts",
                    "https://example.org/get.php?username=user&password=password"):
            with self.subTest(url=url):
                self.assertEqual(parser.parse_m3u(url), [])
