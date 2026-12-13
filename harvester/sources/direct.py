from __future__ import annotations

import aiohttp

from harvester.models import ParsedStream, SourceType
from harvester.parser import parse_m3u
from harvester.sources.base import BaseSource


class DirectSource(BaseSource):
    async def fetch(self, session: aiohttp.ClientSession) -> list[ParsedStream]:
        if self.config.type == SourceType.STREAM:
            # The master is the playable URL. Its children are renditions,
            # not separate channels. Keep the playlist credential filter.
            rows = parse_m3u(self.config.url, source_id=self.config.source_id())
            for row in rows:
                row.channel_name = self.config.name
                row.tvg_id = self.config.tvg_id
            return rows

        content = await self.fetch_url(session, self.config.url)
        if not content:
            return []
        return parse_m3u(content, source_url=self.config.url, source_id=self.config.source_id())
