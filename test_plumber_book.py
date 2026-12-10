import contextlib
import io
import json
import os
import tempfile
import unittest
from unittest import mock

import plumber_book as pb


def run(path, *argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = pb.main(["--file", path] + list(argv))
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "book.json")

    def r(self, *argv):
        return run(self.path, *argv)

    def seed(self):
        self.assertEqual(self.r("add-plumber", "Raju Plumbing", "--phone", "98xx")[0], 0)
        self.assertEqual(self.r("call", "Raju Plumbing", "--on", "2026-12-01", "--at", "21:10",
                                "--issue", "pipe burst", "--promised-minutes", "30",
                                "--quoted", "500")[0], 0)


class Parsing(unittest.TestCase):
    def test_amount_paise(self):
        self.assertEqual(pb.parse_amount("12.5"), 1250)
        self.assertEqual(pb.parse_amount("0"), 0)
        self.assertEqual(pb.fmt_amount(1250), "12.50")

    def test_amount_rejects(self):
        for bad in ("-1", "abc", "1.234", "NaN", "Infinity"):
            with self.assertRaises(pb.BookError):
                pb.parse_amount(bad)

    def test_slug(self):
        self.assertEqual(pb.slug("Raju  Plumbing!"), "raju-plumbing")
        with self.assertRaises(pb.BookError):
            pb.slug("!!!")

    def test_time_and_date(self):
        with self.assertRaises(pb.BookError):
            pb.parse_time("25:00")
        with self.assertRaises(pb.BookError):
            pb.parse_date("2026-13-01")


class Commands(Base):
    def test_duplicate_plumber(self):
        self.r("add-plumber", "A")
        code, _, err = self.r("add-plumber", "A")
        self.assertEqual(code, 2)
        self.assertIn("already exists", err)

    def test_call_needs_plumber(self):
        code, _, err = self.r("call", "Nobody", "--on", "2026-12-01", "--at", "10:00", "--issue", "x")
        self.assertEqual(code, 2)
        self.assertIn("add it first", err)

    def test_arrival_before_call_rejected(self):
        self.seed()
        code, _, err = self.r("arrive", "c1", "--at", "20:00")
        self.assertEqual(code, 2)
        self.assertIn("before the call", err)

    def test_double_arrival_and_double_bill(self):
        self.seed()
        self.assertEqual(self.r("arrive", "c1", "--at", "21:40")[0], 0)
        self.assertEqual(self.r("arrive", "c1", "--at", "21:50")[0], 2)
        self.assertEqual(self.r("bill", "c1", "--total", "500", "--fixed", "yes")[0], 0)
        self.assertEqual(self.r("bill", "c1", "--total", "600", "--fixed", "yes")[0], 2)

    def test_bad_item(self):
        self.seed()
        code, _, err = self.r("bill", "c1", "--total", "500", "--item", "nolabel", "--fixed", "yes")
        self.assertEqual(code, 2)
        self.assertIn("LABEL=AMOUNT", err)

    def test_repeat_of_other_plumber_rejected(self):
        self.seed()
        self.r("add-plumber", "Other")
        code, _, err = self.r("call", "Other", "--on", "2026-12-02", "--at", "10:00",
                              "--issue", "x", "--repeat-of", "c1")
        self.assertEqual(code, 2)
        self.assertIn("different plumber", err)

    def test_corrupt_file(self):
        with open(self.path, "w") as fh:
            fh.write("{not json")
        code, _, err = self.r("report", "--as-of", "2026-12-10")
        self.assertEqual(code, 2)
        self.assertIn("cannot read", err)

    def test_missing_required_arg_exit_2(self):
        code, _, _ = self.r("call", "A")
        self.assertEqual(code, 2)


class Report(Base):
    def test_late_and_over_quote(self):
        self.seed()
        self.r("arrive", "c1", "--at", "21:55")  # 45 min, promised 30
        self.r("bill", "c1", "--total", "800", "--item", "callout=500", "--item", "washer=200",
               "--fixed", "yes", "--warranty-days", "7")
        code, out, _ = self.r("report", "--as-of", "2026-12-10")
        self.assertEqual(code, 0)
        self.assertIn("LATE: arrived 45 min after the call, promised 30", out)
        self.assertIn("OVER QUOTE: billed 800.00, quoted 500.00", out)
        self.assertIn("ITEMS DO NOT ADD UP: total differs from items by 100.00", out)
        self.assertIn("late: 1, over quote: 1, total billed: 800.00", out)

    def test_grace_and_percent(self):
        self.seed()
        self.r("arrive", "c1", "--at", "21:45")  # 35 min
        self.r("bill", "c1", "--total", "540", "--fixed", "yes")
        _, out, _ = self.r("report", "--as-of", "2026-12-10", "--late-grace-minutes", "5",
                           "--over-quote-percent", "10")
        self.assertNotIn("LATE", out)
        self.assertNotIn("OVER QUOTE", out)

    def test_exactly_on_limit_not_flagged(self):
        self.seed()
        self.r("arrive", "c1", "--at", "21:40")  # exactly 30
        self.r("bill", "c1", "--total", "500", "--fixed", "yes")
        _, out, _ = self.r("report", "--as-of", "2026-12-10")
        self.assertNotIn("!", out)

    def test_repeat_inside_warranty(self):
        self.seed()
        self.r("bill", "c1", "--total", "500", "--fixed", "yes", "--warranty-days", "7")
        self.r("call", "Raju Plumbing", "--on", "2026-12-08", "--at", "09:00",
               "--issue", "pipe burst again", "--repeat-of", "c1")
        self.r("bill", "c2", "--total", "300", "--fixed", "yes")
        _, out, _ = self.r("report", "--as-of", "2026-12-10")
        self.assertIn("REPEAT INSIDE WARRANTY: c1 gave 7 warranty days, repeat is on day 7; billed 300.00", out)

    def test_repeat_after_warranty_not_flagged(self):
        self.seed()
        self.r("bill", "c1", "--total", "500", "--fixed", "yes", "--warranty-days", "7")
        self.r("call", "Raju Plumbing", "--on", "2026-12-09", "--at", "09:00",
               "--issue", "again", "--repeat-of", "c1")
        _, out, _ = self.r("report", "--as-of", "2026-12-10")
        self.assertNotIn("REPEAT INSIDE", out)

    def test_as_of_excludes_later_calls(self):
        self.seed()
        _, out, _ = self.r("report", "--as-of", "2026-11-30")
        self.assertIn("calls logged: 0", out)

    def test_report_is_read_only(self):
        self.seed()
        with open(self.path, "rb") as fh:
            before = fh.read()
        self.r("report", "--as-of", "2026-12-10")
        with open(self.path, "rb") as fh:
            self.assertEqual(fh.read(), before)

    def test_unknown_plumber_report(self):
        self.seed()
        code, _, err = self.r("report", "ghost", "--as-of", "2026-12-10")
        self.assertEqual(code, 2)

    def test_empty_book(self):
        code, out, _ = self.r("report", "--as-of", "2026-12-10")
        self.assertEqual(code, 0)
        self.assertIn("no plumbers yet", out)


class Durability(Base):
    def test_failed_write_keeps_old_file(self):
        self.seed()
        with open(self.path, "rb") as fh:
            before = fh.read()
        with mock.patch("os.replace", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                run(self.path, "add-plumber", "New One")
        with open(self.path, "rb") as fh:
            self.assertEqual(fh.read(), before)
        leftovers = [n for n in os.listdir(self.dir.name) if n.startswith(".plumber-book-")]
        self.assertEqual(leftovers, [])

    def test_file_is_valid_json_after_write(self):
        self.seed()
        with open(self.path) as fh:
            data = json.load(fh)
        self.assertEqual(data["calls"][0]["quoted"], 50000)


if __name__ == "__main__":
    unittest.main()
