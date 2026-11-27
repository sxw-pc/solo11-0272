from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools.workorder import execute


class WorkOrderProbe(unittest.TestCase):
    def test_native_decisions_and_replay(self):
        cases = {'fixed': {'primary-full-25': 'placement_allowed'}, 'rolling': {'warm-bridge-21': 'placement_allowed'}, 'naive': {'warm-right-21': 'placement_denied', 'warm-right-22': 'placement_allowed'}, 'reboot': {'warm-bridge-21': 'placement_denied', 'primary-bridge-23': 'placement_denied'}}
        with TemporaryDirectory() as folder:
            for case, decisions in cases.items():
                with self.subTest(case=case):
                    fixture = Path(__file__).parents[1] / "fixtures" / f"placement-{case}.json"
                    output = execute(Path(folder) / f"{case}.sqlite", fixture)
                    self.assertTrue(output["replay"]["verified"])
                    actual = {row["event"]:row["decision"] for row in output["decisions"]}
                    self.assertEqual({name:actual.get(name) for name in decisions}, decisions)
