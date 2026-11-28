import unittest

from tools.catalog_cuts_probe import verify


class CatalogCutsTest(unittest.TestCase):
    def test_range_and_absence_are_actually_consumable(self):
        verify()
