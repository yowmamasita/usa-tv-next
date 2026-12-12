"""A probe that times out must kill its ffprobe: streams that never end kept theirs running, and
the first Windows run of the daily job held 600 of them (22 GB) after 38 minutes.

    python3 -m unittest discover -s tests
"""
import asyncio
import sys
import unittest
from unittest.mock import patch

import harvester.tester as tester
from harvester.models import StreamStatus


class TimedOutProbe(unittest.TestCase):
    def test_timeout_with_full_output_pipe(self):
        # The Nov 29 refresh stopped with no children and two unread pipes.
        # Have ffprobe generate enough data to pause the reader before timeout.
        real_exec = asyncio.create_subprocess_exec
        spawned = []

        async def verbose_ffprobe(*_args, **kwargs):
            proc = await real_exec(
                "ffprobe", "-v", "quiet", "-f", "lavfi", "-i", "testsrc",
                "-show_packets", "-print_format", "json", limit=1024, **kwargs,
            )
            spawned.append(proc)
            # Wait until flow control has actually stopped reading the pipe.
            while proc.stdout._transport.is_reading():
                self.assertIsNone(proc.returncode)
                await asyncio.sleep(0.01)
            return proc

        async def probe():
            with patch.object(asyncio, "create_subprocess_exec", verbose_ffprobe):
                try:
                    result = await asyncio.wait_for(tester.test_stream("testsrc", timeout=-5), 10)
                    self.assertEqual(result.status, StreamStatus.TIMEOUT)
                    self.assertIsNotNone(spawned[0].returncode)
                    self.assertTrue(spawned[0].stdout.at_eof())
                finally:
                    if spawned:
                        if spawned[0].returncode is None:
                            spawned[0].kill()
                        await spawned[0].communicate()

        asyncio.run(probe())

    def test_is_killed(self):
        spawned = []
        real_exec = asyncio.create_subprocess_exec

        async def endless_ffprobe(*_args, **kwargs):
            proc = await real_exec(sys.executable, "-c", "import time; time.sleep(120)", **kwargs)
            spawned.append(proc)
            return proc

        async def probe():
            tester.asyncio.create_subprocess_exec = endless_ffprobe
            try:
                result = await tester.test_stream("http://never-ends/", timeout=-4.5)
            finally:
                tester.asyncio.create_subprocess_exec = real_exec
            await asyncio.sleep(0.5)
            return result, spawned[0].returncode

        status, returncode = asyncio.run(probe())
        self.assertEqual(status.status, StreamStatus.TIMEOUT)
        self.assertIsNotNone(returncode, "ffprobe still running after its probe timed out")


if __name__ == "__main__":
    unittest.main()
