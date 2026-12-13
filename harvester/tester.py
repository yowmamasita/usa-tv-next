from __future__ import annotations

import asyncio
import ipaddress
import json
import socket
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import urlparse

from rich.progress import Progress, SpinnerColumn, BarColumn, TextColumn, MofNCompleteColumn

from harvester.models import CodecInfo, ParsedStream, StreamStatus, StreamTestResult

DNS_CONCURRENCY = 200


async def _resolve_host(host: str, pool: ThreadPoolExecutor, timeout: float = 3.0) -> str:
    """Why host does not resolve, or "" when it does.

    The clock starts here, so pool must have a thread free for the lookup: on zen's 6-thread
    default executor most lookups timed out still queued, IP literals and jmp2.uk among them.
    """
    try:
        ipaddress.ip_address(host)
        return ""  # an IP literal needs no lookup
    except ValueError:
        pass
    lookup = asyncio.get_running_loop().run_in_executor(pool, socket.getaddrinfo, host, None)
    try:
        await asyncio.wait_for(asyncio.shield(lookup), timeout)
        return ""
    except asyncio.TimeoutError:
        await asyncio.gather(lookup, return_exceptions=True)  # keep the caller's slot until the thread is free
        return f"DNS lookup timed out after {timeout:g}s"
    except Exception as e:  # gaierror, or UnicodeError for a label IDNA cannot encode
        return f"DNS lookup failed: {e}"


async def test_stream(url: str, timeout: float = 8.0) -> StreamTestResult:
    start = time.monotonic()
    proc = None
    try:
        proc = await asyncio.create_subprocess_exec(
            "ffprobe",
            "-v", "quiet",
            "-print_format", "json",
            "-show_streams",
            "-show_format",
            "-analyzeduration", "2000000",
            "-probesize", "500000",
            "-timeout", str(int(timeout * 1_000_000)),
            "-i", url,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout + 5)
        elapsed_ms = int((time.monotonic() - start) * 1000)

        if proc.returncode != 0:
            return StreamTestResult(
                url=url,
                status=StreamStatus.DEAD,
                response_time_ms=elapsed_ms,
                tested_at=datetime.now(timezone.utc).isoformat(),
            )

        codecs = CodecInfo()
        try:
            data = json.loads(stdout)
            for stream in data.get("streams", []):
                if stream.get("codec_type") == "video" and not codecs.video:
                    codecs.video = stream.get("codec_name", "")
                    w = stream.get("width", 0)
                    h = stream.get("height", 0)
                    if w and h:
                        codecs.resolution = f"{w}x{h}"
                elif stream.get("codec_type") == "audio":
                    codecs.audio = codecs.audio or stream.get("codec_name", "")
                    language = (stream.get("tags", {}).get("language") or "").lower().split("-")[0]
                    if language not in {"", "und", "mul", "zxx"} and language not in codecs.audio_languages:
                        codecs.audio_languages.append(language)
            fmt = data.get("format", {})
            if fmt.get("bit_rate"):
                codecs.bitrate = fmt["bit_rate"]
        except (json.JSONDecodeError, KeyError):
            pass

        return StreamTestResult(
            url=url,
            status=StreamStatus.WORKING,
            response_time_ms=elapsed_ms,
            codecs=codecs,
            tested_at=datetime.now(timezone.utc).isoformat(),
        )

    except asyncio.TimeoutError:
        if proc is not None:
            if proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass  # ffprobe exited as the timer fired
            # wait_for cancelled the pipe readers. A full, paused pipe can
            # keep wait() pending even after ffprobe exits. Drain both to EOF.
            await proc.communicate()
        elapsed_ms = int((time.monotonic() - start) * 1000)
        return StreamTestResult(
            url=url,
            status=StreamStatus.TIMEOUT,
            response_time_ms=elapsed_ms,
            tested_at=datetime.now(timezone.utc).isoformat(),
        )
    except OSError as e:
        return StreamTestResult(
            url=url,
            status=StreamStatus.DEAD,
            response_time_ms=0,
            tested_at=datetime.now(timezone.utc).isoformat(),
            error=str(e),
        )


async def test_streams(
    streams: list[ParsedStream],
    timeout: float = 8.0,
    concurrency: int = 50,
    tested_urls: dict[str, str] | None = None,
    on_result: callable = None,
) -> list[StreamTestResult]:
    tested = tested_urls or {}
    results: list[StreamTestResult] = []

    urls_to_test = [s for s in streams if s.url not in tested]

    with Progress(
        SpinnerColumn(),
        TextColumn("[bold blue]{task.description}"),
        BarColumn(),
        MofNCompleteColumn(),
        TextColumn("[green]{task.fields[working]}W[/] [red]{task.fields[dead]}D[/] [yellow]{task.fields[timeout]}T[/]"),
    ) as progress:

        # Phase 1: DNS pre-filter — resolve unique hosts to kill dead domains in bulk
        hosts_by_stream: dict[str, str] = {}
        unique_hosts: set[str] = set()
        for s in urls_to_test:
            try:
                host = urlparse(s.url).hostname or ""
            except Exception:
                host = ""
            hosts_by_stream[s.url] = host
            if host:
                unique_hosts.add(host)

        dns_task = progress.add_task("DNS resolve", total=len(unique_hosts), working=0, dead=0, timeout=0)
        dns_sem = asyncio.Semaphore(DNS_CONCURRENCY)
        dead_host_count = 0

        async def resolve_one(host: str) -> tuple[str, str]:
            nonlocal dead_host_count
            async with dns_sem:
                error = await _resolve_host(host, dns_pool)
                if error:
                    dead_host_count += 1
                progress.update(dns_task, advance=1, dead=dead_host_count, working=0, timeout=0)
                return host, error

        with ThreadPoolExecutor(DNS_CONCURRENCY) as dns_pool:  # a thread for every slot
            dns_errors = dict(await asyncio.gather(*[resolve_one(h) for h in unique_hosts]))
        live_hosts = {host for host, error in dns_errors.items() if not error}

        alive_streams = []
        for s in urls_to_test:
            host = hosts_by_stream[s.url]
            if host in live_hosts:
                alive_streams.append(s)
            else:
                r = StreamTestResult(
                    url=s.url,
                    status=StreamStatus.DEAD,
                    channel_name=s.channel_name,
                    tvg_id=s.tvg_id,
                    group=s.group,
                    sources=s.source_id.split(",") if s.source_id else [],
                    tested_at=datetime.now(timezone.utc).isoformat(),
                    error=dns_errors.get(host, "no host in URL"),
                )
                results.append(r)
                if on_result:
                    on_result(r)

        progress.update(dns_task, description=(
            f"DNS done — {len(live_hosts)} hosts alive, {dead_host_count} dead, "
            f"{len(alive_streams)} streams to probe"
        ))

        # Phase 2: ffprobe
        probe_sem = asyncio.Semaphore(concurrency)
        probe_task = progress.add_task("ffprobe testing", total=len(alive_streams), working=0, dead=0, timeout=0)
        counts = {"working": 0, "dead": 0, "timeout": 0}

        async def probe_one(stream: ParsedStream) -> StreamTestResult:
            async with probe_sem:
                result = await test_stream(stream.url, timeout=timeout)
                result.channel_name = stream.channel_name
                result.tvg_id = stream.tvg_id
                result.group = stream.group
                result.sources = stream.source_id.split(",") if stream.source_id else []
                counts[result.status.value] += 1
                progress.update(probe_task, advance=1, **counts)
                if on_result:
                    on_result(result)
                return result

        probe_results = await asyncio.gather(*[probe_one(s) for s in alive_streams])
        results.extend(probe_results)

    return [r for r in results if r is not None]
