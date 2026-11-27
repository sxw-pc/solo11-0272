import json
import unittest

from tools.board_witness import FIXTURE, exercise


class BoardTests(unittest.TestCase):
    def test_reads_real_contacts_before_native_boot_measurement(self):
        report = exercise(**json.loads(FIXTURE.read_text()))
        for name in ('plant-crossed','depot-direct'):
            self.assertEqual({'decision':'attested'}, report[name]['verdict'])
            self.assertTrue(report[name]['replay']['verified'])
        self.assertEqual([17,23,37,31], report['plant-crossed']['bytes'])
        self.assertEqual([17,23,31,37], report['depot-direct']['bytes'])
        self.assertEqual('physical wire mismatch', report['plant-local-ordinary']['reason'])
        self.assertEqual({'decision':'quarantined'}, report['plant-other-isomorphism']['verdict'])
        self.assertTrue(report['plant-other-isomorphism']['replay']['verified'])
