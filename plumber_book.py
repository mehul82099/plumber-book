#!/usr/bin/env python3
"""plumber-book: an offline record of emergency plumber calls.

Log who you called, what they promised, when they arrived, what they quoted
and what they billed. The report shows, per plumber, only what you wrote down.
Zero dependencies, Python 3.9+. Data is one JSON file, replaced atomically.
"""
import argparse
import json
import os
import re
import sys
import tempfile
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

DEFAULT_FILE = "plumber-book.json"


class BookError(Exception):
    pass


def parse_date(text):
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        raise BookError("bad date %r, use YYYY-MM-DD" % text)


def parse_time(text):
    try:
        return datetime.strptime(text, "%H:%M").time()
    except ValueError:
        raise BookError("bad time %r, use HH:MM (24-hour)" % text)


def parse_amount(text):
    """Rupee amount to integer paise. Rejects negatives and >2 decimals."""
    try:
        value = Decimal(text)
    except InvalidOperation:
        raise BookError("bad amount %r" % text)
    if not value.is_finite() or value < 0:
        raise BookError("amount must be zero or more: %r" % text)
    paise = value * 100
    if paise != paise.to_integral_value():
        raise BookError("amount has more than 2 decimals: %r" % text)
    return int(paise)


def fmt_amount(paise):
    sign = "-" if paise < 0 else ""
    paise = abs(paise)
    return "%s%d.%02d" % (sign, paise // 100, paise % 100)


def slug(name):
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if not s:
        raise BookError("name needs letters or digits")
    return s


def load(path):
    if not os.path.exists(path):
        return {"plumbers": {}, "calls": []}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        raise BookError("cannot read %s: %s" % (path, exc))
    if not isinstance(data, dict) or "plumbers" not in data or "calls" not in data:
        raise BookError("%s is not a plumber-book file" % path)
    return data


def save(path, data):
    directory = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(prefix=".plumber-book-", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, sort_keys=True)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def find_call(data, call_id):
    for call in data["calls"]:
        if call["id"] == call_id:
            return call
    raise BookError("no call %r" % call_id)


def find_plumber(data, name):
    key = slug(name)
    if key not in data["plumbers"]:
        raise BookError("no plumber %r, add it first" % name)
    return key


def cmd_add_plumber(data, args):
    key = slug(args.name)
    if key in data["plumbers"]:
        raise BookError("plumber %r already exists" % key)
    data["plumbers"][key] = {
        "name": args.name,
        "phone": args.phone or "",
        "area": args.area or "",
        "note": args.note or "",
    }
    print("added plumber %s" % key)


def cmd_call(data, args):
    key = find_plumber(data, args.plumber)
    on = parse_date(args.on)
    at = parse_time(args.at)
    promised = None
    if args.promised_minutes is not None:
        if args.promised_minutes < 0:
            raise BookError("promised minutes must be zero or more")
        promised = args.promised_minutes
    quoted = parse_amount(args.quoted) if args.quoted is not None else None
    if args.repeat_of:
        orig = find_call(data, args.repeat_of)
        if orig["plumber"] != key:
            raise BookError("repeat-of call %s was a different plumber" % args.repeat_of)
    call_id = "c%d" % (len(data["calls"]) + 1)
    data["calls"].append({
        "id": call_id,
        "plumber": key,
        "date": on.isoformat(),
        "called_at": at.strftime("%H:%M"),
        "issue": args.issue,
        "promised_minutes": promised,
        "quoted": quoted,
        "repeat_of": args.repeat_of or None,
        "arrived_at": None,
        "bill": None,
    })
    print("logged call %s" % call_id)


def cmd_arrive(data, args):
    call = find_call(data, args.call)
    at = parse_time(args.at)
    if call["arrived_at"] is not None:
        raise BookError("call %s already has an arrival time" % call["id"])
    called = parse_time(call["called_at"])
    if (at.hour, at.minute) < (called.hour, called.minute):
        raise BookError("arrival %s is before the call at %s (same-day arrivals only)"
                        % (args.at, call["called_at"]))
    call["arrived_at"] = at.strftime("%H:%M")
    print("recorded arrival for %s" % call["id"])


def parse_item(text):
    if "=" not in text:
        raise BookError("item %r needs LABEL=AMOUNT" % text)
    label, amount = text.rsplit("=", 1)
    label = label.strip()
    if not label:
        raise BookError("item %r has no label" % text)
    return {"label": label, "amount": parse_amount(amount.strip())}


def cmd_bill(data, args):
    call = find_call(data, args.call)
    if call["bill"] is not None:
        raise BookError("call %s already has a bill" % call["id"])
    if args.warranty_days is not None and args.warranty_days < 0:
        raise BookError("warranty days must be zero or more")
    call["bill"] = {
        "total": parse_amount(args.total),
        "items": [parse_item(t) for t in (args.item or [])],
        "fixed": args.fixed == "yes",
        "warranty_days": args.warranty_days,
    }
    print("recorded bill for %s" % call["id"])


def minutes_between(start, end):
    s = parse_time(start)
    e = parse_time(end)
    return (e.hour * 60 + e.minute) - (s.hour * 60 + s.minute)


def call_flags(data, call, args):
    flags = []
    if call["arrived_at"] is not None and call["promised_minutes"] is not None:
        delay = minutes_between(call["called_at"], call["arrived_at"])
        if delay > call["promised_minutes"] + args.late_grace_minutes:
            flags.append("LATE: arrived %d min after the call, promised %d"
                         % (delay, call["promised_minutes"]))
    bill = call["bill"]
    if bill is not None:
        if call["quoted"] is not None:
            limit = Decimal(call["quoted"]) * (Decimal(100) + Decimal(args.over_quote_percent)) / 100
            if Decimal(bill["total"]) > limit:
                flags.append("OVER QUOTE: billed %s, quoted %s"
                             % (fmt_amount(bill["total"]), fmt_amount(call["quoted"])))
        if bill["items"]:
            diff = bill["total"] - sum(i["amount"] for i in bill["items"])
            if diff != 0:
                flags.append("ITEMS DO NOT ADD UP: total differs from items by %s" % fmt_amount(diff))
    if call["repeat_of"]:
        orig = find_call(data, call["repeat_of"])
        ob = orig["bill"]
        if ob is not None and ob["warranty_days"] is not None:
            limit_day = parse_date(orig["date"]) + timedelta(days=ob["warranty_days"])
            if parse_date(call["date"]) <= limit_day:
                msg = "REPEAT INSIDE WARRANTY: %s gave %d warranty days, repeat is on day %d" % (
                    orig["id"], ob["warranty_days"],
                    (parse_date(call["date"]) - parse_date(orig["date"])).days)
                if bill is not None and bill["total"] > 0:
                    msg += "; billed %s" % fmt_amount(bill["total"])
                flags.append(msg)
    return flags


def cmd_report(data, args):
    as_of = parse_date(args.as_of)
    keys = sorted(data["plumbers"])
    if args.plumber:
        keys = [find_plumber(data, args.plumber)]
    print("plumber-book report as of %s" % as_of.isoformat())
    print("Only what you logged is counted. This is your own record, not a check of who is licensed.")
    if not keys:
        print("no plumbers yet")
        return
    for key in keys:
        info = data["plumbers"][key]
        calls = [c for c in data["calls"] if c["plumber"] == key and parse_date(c["date"]) <= as_of]
        print("")
        print("%s (%s)%s" % (info["name"], key,
                              " phone %s" % info["phone"] if info["phone"] else ""))
        if info["area"] or info["note"]:
            print("  area: %s | note: %s" % (info["area"] or "-", info["note"] or "-"))
        print("  calls logged: %d" % len(calls))
        late = 0
        over = 0
        delays = []
        billed = 0
        for call in calls:
            flags = call_flags(data, call, args)
            late += sum(1 for f in flags if f.startswith("LATE"))
            over += sum(1 for f in flags if f.startswith("OVER QUOTE"))
            if call["arrived_at"] is not None:
                delays.append(minutes_between(call["called_at"], call["arrived_at"]))
            if call["bill"] is not None:
                billed += call["bill"]["total"]
            status = []
            status.append("arrived %s" % call["arrived_at"] if call["arrived_at"] else "no arrival logged")
            if call["bill"] is not None:
                status.append("billed %s" % fmt_amount(call["bill"]["total"]))
                status.append("fixed" if call["bill"]["fixed"] else "not fixed")
            else:
                status.append("no bill logged")
            print("  %s %s %s: %s | %s" % (call["id"], call["date"], call["called_at"],
                                           call["issue"], ", ".join(status)))
            for flag in flags:
                print("    ! %s" % flag)
        if delays:
            print("  arrivals logged: %d, average wait %d min" % (len(delays), sum(delays) // len(delays)))
        print("  late: %d, over quote: %d, total billed: %s" % (late, over, fmt_amount(billed)))

"""plumber-book: an offline record of emergency plumber calls.

Log who you called, what they promised, when they arrived, what they quoted
and what they billed. The report shows, per plumber, only what you wrote down.
Zero dependencies, Python 3.9+. Data is one JSON file, replaced atomically.
"""
import argparse
import json
import os
import re
import sys
import tempfile
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

DEFAULT_FILE = "plumber-book.json"


class BookError(Exception):
    pass


def parse_date(text):
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        raise BookError("bad date %r, use YYYY-MM-DD" % text)


def parse_time(text):
    try:
        return datetime.strptime(text, "%H:%M").time()
    except ValueError:
        raise BookError("bad time %r, use HH:MM (24-hour)" % text)


def parse_amount(text):
    """Rupee amount to integer paise. Rejects negatives and >2 decimals."""
    try:
        value = Decimal(text)
    except InvalidOperation:
        raise BookError("bad amount %r" % text)
    if not value.is_finite() or value < 0:
        raise BookError("amount must be zero or more: %r" % text)
    paise = value * 100
    if paise != paise.to_integral_value():
        raise BookError("amount has more than 2 decimals: %r" % text)
    return int(paise)


def fmt_amount(paise):
    sign = "-" if paise < 0 else ""
    paise = abs(paise)
    return "%s%d.%02d" % (sign, paise // 100, paise % 100)


def slug(name):
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if not s:
        raise BookError("name needs letters or digits")
    return s


def load(path):
    if not os.path.exists(path):
        return {"plumbers": {}, "calls": []}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        raise BookError("cannot read %s: %s" % (path, exc))
    if not isinstance(data, dict) or "plumbers" not in data or "calls" not in data:
        raise BookError("%s is not a plumber-book file" % path)
    return data


def save(path, data):
    directory = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(prefix=".plumber-book-", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, sort_keys=True)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def find_call(data, call_id):
    for call in data["calls"]:
        if call["id"] == call_id:
            return call
    raise BookError("no call %r" % call_id)


def find_plumber(data, name):
    key = slug(name)
    if key not in data["plumbers"]:
        raise BookError("no plumber %r, add it first" % name)
    return key


def cmd_add_plumber(data, args):
    key = slug(args.name)
    if key in data["plumbers"]:
        raise BookError("plumber %r already exists" % key)
    data["plumbers"][key] = {
        "name": args.name,
        "phone": args.phone or "",
        "area": args.area or "",
        "note": args.note or "",
    }
    print("added plumber %s" % key)


def cmd_call(data, args):
    key = find_plumber(data, args.plumber)
    on = parse_date(args.on)
    at = parse_time(args.at)
    promised = None
    if args.promised_minutes is not None:
        if args.promised_minutes < 0:
            raise BookError("promised minutes must be zero or more")
        promised = args.promised_minutes
    quoted = parse_amount(args.quoted) if args.quoted is not None else None
    if args.repeat_of:
        orig = find_call(data, args.repeat_of)
        if orig["plumber"] != key:
            raise BookError("repeat-of call %s was a different plumber" % args.repeat_of)
    call_id = "c%d" % (len(data["calls"]) + 1)
    data["calls"].append({
        "id": call_id,
        "plumber": key,
        "date": on.isoformat(),
        "called_at": at.strftime("%H:%M"),
        "issue": args.issue,
        "promised_minutes": promised,
        "quoted": quoted,
        "repeat_of": args.repeat_of or None,
        "arrived_at": None,
        "bill": None,
    })
    print("logged call %s" % call_id)


def cmd_arrive(data, args):
    call = find_call(data, args.call)
    at = parse_time(args.at)
    if call["arrived_at"] is not None:
        raise BookError("call %s already has an arrival time" % call["id"])
    called = parse_time(call["called_at"])
    if (at.hour, at.minute) < (called.hour, called.minute):
        raise BookError("arrival %s is before the call at %s (same-day arrivals only)"
                        % (args.at, call["called_at"]))
    call["arrived_at"] = at.strftime("%H:%M")
    print("recorded arrival for %s" % call["id"])


def parse_item(text):
    if "=" not in text:
        raise BookError("item %r needs LABEL=AMOUNT" % text)
    label, amount = text.rsplit("=", 1)
    label = label.strip()
    if not label:
        raise BookError("item %r has no label" % text)
    return {"label": label, "amount": parse_amount(amount.strip())}


def cmd_bill(data, args):
    call = find_call(data, args.call)
    if call["bill"] is not None:
        raise BookError("call %s already has a bill" % call["id"])
    if args.warranty_days is not None and args.warranty_days < 0:
        raise BookError("warranty days must be zero or more")
    call["bill"] = {
        "total": parse_amount(args.total),
        "items": [parse_item(t) for t in (args.item or [])],
        "fixed": args.fixed == "yes",
        "warranty_days": args.warranty_days,
    }
    print("recorded bill for %s" % call["id"])


def minutes_between(start, end):
    s = parse_time(start)
    e = parse_time(end)
    return (e.hour * 60 + e.minute) - (s.hour * 60 + s.minute)


def call_flags(data, call, args):
    flags = []
    if call["arrived_at"] is not None and call["promised_minutes"] is not None:
        delay = minutes_between(call["called_at"], call["arrived_at"])
        if delay > call["promised_minutes"] + args.late_grace_minutes:
            flags.append("LATE: arrived %d min after the call, promised %d"
                         % (delay, call["promised_minutes"]))
    bill = call["bill"]
    if bill is not None:
        if call["quoted"] is not None:
            limit = Decimal(call["quoted"]) * (Decimal(100) + Decimal(args.over_quote_percent)) / 100
            if Decimal(bill["total"]) > limit:
                flags.append("OVER QUOTE: billed %s, quoted %s"
                             % (fmt_amount(bill["total"]), fmt_amount(call["quoted"])))
        if bill["items"]:
            diff = bill["total"] - sum(i["amount"] for i in bill["items"])
            if diff != 0:
                flags.append("ITEMS DO NOT ADD UP: total differs from items by %s" % fmt_amount(diff))
    if call["repeat_of"]:
        orig = find_call(data, call["repeat_of"])
        ob = orig["bill"]
        if ob is not None and ob["warranty_days"] is not None:
            limit_day = parse_date(orig["date"]) + timedelta(days=ob["warranty_days"])
            if parse_date(call["date"]) <= limit_day:
                msg = "REPEAT INSIDE WARRANTY: %s gave %d warranty days, repeat is on day %d" % (
                    orig["id"], ob["warranty_days"],
                    (parse_date(call["date"]) - parse_date(orig["date"])).days)
                if bill is not None and bill["total"] > 0:
                    msg += "; billed %s" % fmt_amount(bill["total"])
                flags.append(msg)
    return flags


def cmd_report(data, args):
    as_of = parse_date(args.as_of)
    keys = sorted(data["plumbers"])
    if args.plumber:
        keys = [find_plumber(data, args.plumber)]
    print("plumber-book report as of %s" % as_of.isoformat())
    print("Only what you logged is counted. This is your own record, not a check of who is licensed.")
    if not keys:
        print("no plumbers yet")
        return
    for key in keys:
        info = data["plumbers"][key]
        calls = [c for c in data["calls"] if c["plumber"] == key and parse_date(c["date"]) <= as_of]
        print("")
        print("%s (%s)%s" % (info["name"], key,
                              " phone %s" % info["phone"] if info["phone"] else ""))
        if info["area"] or info["note"]:
            print("  area: %s | note: %s" % (info["area"] or "-", info["note"] or "-"))
        print("  calls logged: %d" % len(calls))
        late = 0
        over = 0
        delays = []
        billed = 0
        for call in calls:
            flags = call_flags(data, call, args)
            late += sum(1 for f in flags if f.startswith("LATE"))
            over += sum(1 for f in flags if f.startswith("OVER QUOTE"))
            if call["arrived_at"] is not None:
                delays.append(minutes_between(call["called_at"], call["arrived_at"]))
            if call["bill"] is not None:
                billed += call["bill"]["total"]
            status = []
            status.append("arrived %s" % call["arrived_at"] if call["arrived_at"] else "no arrival logged")
            if call["bill"] is not None:
                status.append("billed %s" % fmt_amount(call["bill"]["total"]))
                status.append("fixed" if call["bill"]["fixed"] else "not fixed")
            else:
                status.append("no bill logged")
            print("  %s %s %s: %s | %s" % (call["id"], call["date"], call["called_at"],
                                           call["issue"], ", ".join(status)))
            for flag in flags:
                print("    ! %s" % flag)
        if delays:
            print("  arrivals logged: %d, average wait %d min" % (len(delays), sum(delays) // len(delays)))
        print("  late: %d, over quote: %d, total billed: %s" % (late, over, fmt_amount(billed)))


def build_parser():
    p = argparse.ArgumentParser(prog="plumber_book.py",
                                description="Offline record of emergency plumber calls.")
    p.add_argument("--file", default=DEFAULT_FILE, help="data file (default %s)" % DEFAULT_FILE)
    sub = p.add_subparsers(dest="command", required=True)

    a = sub.add_parser("add-plumber", help="add a plumber to your shortlist")
    a.add_argument("name")
    a.add_argument("--phone")
    a.add_argument("--area")
    a.add_argument("--note")

    c = sub.add_parser("call", help="log an emergency call")
    c.add_argument("plumber")
    c.add_argument("--on", required=True, help="date YYYY-MM-DD")
    c.add_argument("--at", required=True, help="time of the call HH:MM")
    c.add_argument("--issue", required=True)
    c.add_argument("--promised-minutes", type=int, help="arrival time the plumber promised, in minutes")
    c.add_argument("--quoted", help="amount quoted on the phone")
    c.add_argument("--repeat-of", help="earlier call id for the same problem")

    r = sub.add_parser("arrive", help="record when the plumber arrived (same day)")
    r.add_argument("call")
    r.add_argument("--at", required=True, help="HH:MM")

    b = sub.add_parser("bill", help="record the final bill")
    b.add_argument("call")
    b.add_argument("--total", required=True)
    b.add_argument("--item", action="append", help="LABEL=AMOUNT, repeatable")
    b.add_argument("--fixed", choices=["yes", "no"], required=True)
    b.add_argument("--warranty-days", type=int, help="days of warranty the plumber gave on the work")

    rp = sub.add_parser("report", help="print the record and flags")
    rp.add_argument("plumber", nargs="?")
    rp.add_argument("--as-of", required=True, help="date YYYY-MM-DD, calls after it are left out")
    rp.add_argument("--late-grace-minutes", type=int, default=0)
    rp.add_argument("--over-quote-percent", type=int, default=0)
    return p


HANDLERS = {
    "add-plumber": cmd_add_plumber,
    "call": cmd_call,
    "arrive": cmd_arrive,
    "bill": cmd_bill,
    "report": cmd_report,
}


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        data = load(args.file)
        HANDLERS[args.command](data, args)
        if args.command != "report":
            save(args.file, data)
    except BookError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
