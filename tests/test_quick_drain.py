"""When a quick check stops early (bad archive), age's remaining output is thrown away in chunks, never
loaded into memory at once."""
import io
import unittest
from unittest import mock

from vinezip import quick
from vinezip.extract import CHUNK


class TrackingStream(io.BytesIO):
    def __init__(self, data):
        super().__init__(data)
        self.sizes = []

    def read(self, n=-1):
        self.sizes.append(n)
        return super().read(n)


class Drain(unittest.TestCase):
    def check(self, exit_code):
        proc = mock.Mock()
        proc.stdout = TrackingStream(b"x" * (5 * CHUNK + 123))  # what's left after the archive gave up
        proc.wait.return_value = exit_code
        failed = quick._age_failed(proc)
        self.assertEqual(proc.stdout.read(), b"", "everything was drained")
        self.assertTrue(all(0 < n <= CHUNK for n in proc.stdout.sizes[:-1]), proc.stdout.sizes)
        return failed

    def test_leftover_output_is_drained_in_chunks(self):
        self.assertFalse(self.check(0))

    def test_age_failure_is_still_reported(self):
        self.assertTrue(self.check(1))


if __name__ == "__main__":
    unittest.main()
