import unittest

from tools.rail_probe import exercise, verify


class RailScopeTest(unittest.TestCase):
    def test_bench_replay(self):
        verify(exercise())
