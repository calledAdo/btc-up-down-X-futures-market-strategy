import csv
import json
import tempfile
import unittest
from pathlib import Path

from scripts.convert_polymarket_prices_to_csv import convert_tree


class ConvertPolymarketPricesToCsvTest(unittest.TestCase):
    def test_converts_history_wrappers_to_adjacent_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "prices" / "2025-05" / "m1-up.json"
            source.parent.mkdir(parents=True)
            source.write_text(
                json.dumps({"history": [{"t": 1748534405, "p": 0.505}]}),
                encoding="utf-8",
            )

            summary = convert_tree(root / "prices")

            self.assertEqual(summary.converted, 1)
            output = root / "prices" / "2025-05" / "m1-up.csv"
            with output.open(newline="", encoding="utf-8") as fp:
                rows = list(csv.DictReader(fp))
            self.assertEqual(
                rows,
                [
                    {
                        "timestamp_utc": "2025-05-29T16:00:05+00:00",
                        "timestamp_epoch": "1748534405",
                        "price": "0.505",
                    }
                ],
            )

    def test_empty_history_writes_header_only_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "prices" / "2025-07" / "m1-down.json"
            source.parent.mkdir(parents=True)
            source.write_text(json.dumps({"history": []}), encoding="utf-8")

            convert_tree(root / "prices")

            self.assertEqual(
                (root / "prices" / "2025-07" / "m1-down.csv").read_text(encoding="utf-8"),
                "timestamp_utc,timestamp_epoch,price\n",
            )

    def test_output_dir_preserves_relative_month_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "json" / "2025-06" / "m2-up.json"
            source.parent.mkdir(parents=True)
            source.write_text(json.dumps([{"t": 1749168000, "p": "0.42"}]), encoding="utf-8")

            convert_tree(root / "json", output_dir=root / "csv")

            self.assertTrue((root / "csv" / "2025-06" / "m2-up.csv").exists())

    def test_existing_csv_is_skipped_unless_force_is_set(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "prices" / "m3-up.json"
            source.parent.mkdir(parents=True)
            source.write_text(json.dumps({"history": [{"t": 1, "p": 0.1}]}), encoding="utf-8")
            output = root / "prices" / "m3-up.csv"
            output.write_text("sentinel\n", encoding="utf-8")

            skipped = convert_tree(root / "prices")
            forced = convert_tree(root / "prices", force=True)

            self.assertEqual(skipped.skipped, 1)
            self.assertEqual(forced.converted, 1)
            self.assertNotEqual(output.read_text(encoding="utf-8"), "sentinel\n")


if __name__ == "__main__":
    unittest.main()
