import io
import unittest
from contextlib import redirect_stdout

from scripts.print_expanded_dataset_download_commands import MonthRange, main, print_polymarket


class PrintExpandedDatasetDownloadCommandsTest(unittest.TestCase):
    def test_polymarket_month_command_ends_on_last_day_of_month(self):
        buffer = io.StringIO()

        with redirect_stdout(buffer):
            print_polymarket(MonthRange(2025, 8, 2025, 8))

        text = buffer.getvalue()
        self.assertIn("--start-date 2025-08-01", text)
        self.assertIn("--end-date 2025-08-31", text)
        self.assertIn("--month-key 2025-08", text)
        self.assertIn("--price-fidelity 1", text)
        self.assertNotIn("--end-date 2025-09-01", text)

    def test_beta_fit_command_uses_v41_analyst_window(self):
        buffer = io.StringIO()

        with redirect_stdout(buffer):
            exit_code = main()

        text = buffer.getvalue()
        self.assertEqual(exit_code, 0)
        self.assertIn("--start 2021-11-01 --end 2025-03-31", text)
        self.assertNotIn("--end 2024-10-31", text)


if __name__ == "__main__":
    unittest.main()
