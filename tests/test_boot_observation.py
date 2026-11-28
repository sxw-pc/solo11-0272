import unittest

from tools.boot_observation_probe import verify


class BootObservationTest(unittest.TestCase):
    def test_two_consumer_contracts_and_correlated_counterexample(self):
        verify()
