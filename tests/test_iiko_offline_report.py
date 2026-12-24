"""Offline classification preserves exact matching and does not create a map."""
import csv
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scripts.wokker_iiko_map import HEADS, build

A = "00000000-0000-4000-8000-000000000001"
B = "00000000-0000-4000-8000-000000000002"
C = "00000000-0000-4000-8000-000000000003"
T = "00000000-0000-4000-8000-000000000004"


def employee(i):
    return f"00000000-0000-4000-8000-{i:012d}"


class OfflineReport(unittest.TestCase):
    def setUp(self):
        self.locations = [("a", A, T), ("b", B, T)]
        self.wokker = [
            ("1", "a", "007"), ("2", "a", "008"), ("3", "a", "009"),
            ("4", "a", "010"), ("5", "a", "011"), ("6", "a", "011"),
            ("7", "a", ""), ("8", "a", "012"), ("9", "a", "013"),
        ]
        self.iiko = [
            (A, employee(10), "007", "false"),
            (B, employee(11), "008", "false"),
            (B, employee(12), "010", "true"),
            (A, employee(13), "011", "false"),
            (C, employee(14), "012", "false"),
            (B, employee(15), "013", "false"),
            (B, employee(16), "013", ""),
            (B, employee(17), "099", "false"),
        ]

    def build(self, explain):
        return build(self.wokker, self.iiko, self.locations, "2026-12-24", "2026-12-27", explain=explain)

    def test_partition_and_existing_contract(self):
        old_map, old_stats, old_review = self.build(False)
        new_map, s, new_review = self.build(True)
        self.assertEqual(old_map, new_map)
        self.assertEqual(old_review, new_review)
        self.assertEqual({key: s[key] for key in old_stats}, dict(old_stats))
        self.assertEqual(s["wokker_export_rows"], 9)
        self.assertEqual(s["matched_employees"], 1)
        self.assertEqual(s["wokker_unmatched_unique_other_organization"], 1)
        self.assertEqual(s["wokker_unmatched_code_not_in_export"], 1)
        self.assertEqual(s["wokker_unmatched_unproven"], 3)
        self.assertEqual(s["wokker_ambiguous_rows"], 2)
        self.assertEqual(s["wokker_outside_or_missing"], 1)

    def test_other_org_requires_unique_remote_id_code_and_local_code(self):
        self.wokker = [("1", "a", "007"), ("2", "a", "009"), ("3", "b", "007")]
        self.iiko = [(B, employee(20), "007", "false"),
                     (B, employee(21), "009", "false"), (A, employee(21), "010", "false")]
        _, s, _ = self.build(True)
        self.assertEqual(s["wokker_unmatched_unique_other_organization"], 0)
        # 007 matched at b; the unmatched a row collides on the local code.
        self.assertEqual(s["matched_employees"], 1)
        self.assertEqual(s["wokker_unmatched_unproven"], 2)

    def test_report_only_does_not_create_map_even_with_no_matches(self):
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            tables = {"wokker": [("1","a","001")], "iiko": self.iiko,
                      "restaurants": self.locations}
            args = []
            for name, rows in tables.items():
                filename = directory / (name + ".csv")
                with filename.open("w", encoding="utf-8", newline="") as stream:
                    writer = csv.writer(stream)
                    writer.writerow(HEADS[name])
                    writer.writerows(rows)
                args += ["--" + name, str(filename)]
            command = [sys.executable, "-m", "scripts.wokker_iiko_map", *args,
                       "--valid-from", "2026-12-24", "--valid-until", "2026-12-27", "--report-only"]
            result = subprocess.run(command, capture_output=True, text=True, check=True)
            self.assertEqual({x.name for x in directory.iterdir()}, {"wokker.csv", "iiko.csv", "restaurants.csv"})
            self.assertNotIn(employee(10), result.stdout)
            self.assertNotIn('"001"', result.stdout)
            self.assertIn('"wokker_unmatched_code_not_in_export": 1', result.stdout)
            self.assertIn('"matched_employees": 0', result.stdout)


if __name__ == "__main__":
    unittest.main()
