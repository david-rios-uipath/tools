import json
import tempfile
import unittest
from pathlib import Path

from bench.flags import side_flags

PLATFORM = "flow:platform-flags:portal:org:tenant:user"


def run(folder, platform, overrides=None):
    folder.mkdir(parents=True)
    (folder / "flags.json").write_text(json.dumps({
        PLATFORM: [{"key": k, "kind": "Bool", "value": v} for k, v in platform.items()],
        "flow:feature-flags": overrides or {}}))


class FlagsTests(unittest.TestCase):
    def test_rows_compare_sides_and_flag_values_that_change_between_runs(self):
        root = Path(tempfile.mkdtemp())
        run(root / "before-1", {"a": True, "b": False, "c": 1})
        run(root / "before-2", {"a": True, "b": True, "c": 1})
        run(root / "after-1", {"a": False, "b": False, "c": 1}, {"c": 2})
        (root / "after-2").mkdir()  # a run that never saved flags is skipped
        rows = {r["key"]: r for r in side_flags(root)}
        self.assertEqual(rows["a"], {"key": "a", "before": "true", "after": "false", "differs": True})
        self.assertEqual(rows["b"], {"key": "b", "before": "false, true (varies)", "after": "false", "differs": True})
        self.assertEqual(rows["c"], {"key": "c", "before": "1", "after": "2 (local override)", "differs": True})

    def test_no_flags_recorded_gives_no_rows(self):
        self.assertEqual(side_flags(Path(tempfile.mkdtemp())), [])


class OneSideTests(unittest.TestCase):
    def test_a_side_without_recorded_flags_is_not_a_difference(self):
        root = Path(tempfile.mkdtemp())
        run(root / "after-1", {"a": True})
        self.assertEqual(side_flags(root), [{"key": "a", "before": "not recorded", "after": "true", "differs": False}])
