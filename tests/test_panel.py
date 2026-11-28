import unittest

from tools.panel_probe import verify


class PanelTest(unittest.TestCase):
    def test_physical_gates_and_attestations(self):
        verify()
