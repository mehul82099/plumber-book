# plumber-book

A household's own record of emergency plumber calls. When a pipe bursts you
call someone, they say "30 minutes" and "about 500 rupees". This keeps what
was said and what happened, so the next time you can look at it. For each
call you log the time you called, the arrival time the plumber promised, the
price quoted on the phone, when the plumber actually arrived and the final
bill with its items. `report` prints your record per plumber and flags late
arrivals, bills above the phone quote, bill items that do not add up to the
total, and a repeat visit for the same problem inside the warranty days the
plumber gave.

Zero dependencies. Python 3.9+. Single file. Data lives in one JSON store
written with atomic replace.

## The itch

Razorpay's [Fix My Itch](https://razorpay.com/m/fix-my-itch/) initiative
lists (Home Services category, itch score 83, verified on the live page on
2026-12-10):

> Why can't customers find verified plumbers for emergencies?

That list is AI-curated from crowdsourced problems; inclusion is not proof of
market demand. This repo is one small take on one entry. It does not verify
anyone. It cannot tell you who is licensed or trained. What it gives a
household is a written, dated record of how each plumber they have called
actually behaved, so a shortlist is built from their own experience instead
of memory.

## What exists already

A dated look at the landscape (2026-12-10): a web search that day for
plumbing call logs and software surfaced mostly business-side job management
products for plumbing companies, for example OneBookPlus, Workhand, Bidmio,
HelixDash, ClockHQ, Servato, Falcon Bill and PlumbBizIQ. By their titles,
these are for the plumber's side: scheduling, quotes, invoices and dispatch.
A search for booking plumbers in India surfaced Urban Company, which by its
listing titles is a booking service for home services including plumbers.
None of these were installed or tested for this note, so this repo does not
compare features. It makes no uniqueness claim. It differs only in scope, as
far as their descriptions go: free, offline, one file, no account, used by
the customer, and focused on promised versus actual arrival, quote versus
bill, and warranty on repeat visits.

## Install

Python 3.9 or newer. No dependencies, nothing to install:

```
curl -O https://raw.githubusercontent.com/mehul82099/plumber-book/main/plumber_book.py
python3 plumber_book.py --help
```

## Commands

Use `--file PATH` before the command to pick the store (default
`plumber-book.json` in the current folder). The store is created by the first
command that writes.

| Command | What it does |
|---|---|
| `add-plumber NAME [--phone P] [--area A] [--note T]` | add a plumber to your shortlist; the id is the name in lowercase with dashes |
| `call PLUMBER --on D --at HH:MM --issue T [--promised-minutes N] [--quoted AMT] [--repeat-of CALL]` | log a call; prints `c1`, `c2`, and so on |
| `arrive CALL --at HH:MM` | record the arrival time |
| `bill CALL --total AMT --fixed yes\|no [--item LABEL=AMT ...] [--warranty-days N]` | record the final bill |
| `report [PLUMBER] --as-of D [--late-grace-minutes N] [--over-quote-percent N]` | print the record and flags; read-only |

Rules, all explicit:

- LATE: the minutes from the call to the arrival are more than the promised
  minutes plus the grace (default 0). Exactly on the limit is not late. A call
  with no promised time is never flagged late.
- OVER QUOTE: the total is more than the phone quote plus the percent
  (default 0). Exactly on the limit is not flagged. A call with no quote is
  never flagged.
- ITEMS DO NOT ADD UP: only when items were given and their sum differs from
  the total. Items are optional.
- REPEAT INSIDE WARRANTY: a call logged with `--repeat-of` an earlier call of
  the same plumber, where that earlier bill had warranty days and the repeat
  date is within them (day 0 is the date of the first visit). If the repeat
  was billed for more than zero, the amount is shown.
- An arrival must be on the same day and not before the call time. A call
  can have one arrival and one bill. Calls dated after `--as-of` are left out.
- Amounts are rupees with at most 2 decimals, kept as integer paise. Every
  date is passed in explicitly; the tool never reads the clock.

## A run

Quoted arguments are shown as typed in a shell; the output is verbatim from a
real run (error text goes to stderr and is shown after the command).

```
$ python3 plumber_book.py add-plumber "Raju Plumbing" --phone 98xxxxxx10 --area Andheri --note "number from a neighbour"
added plumber raju-plumbing
$ python3 plumber_book.py add-plumber "Sai Pipe Works" --area Andheri
added plumber sai-pipe-works
$ python3 plumber_book.py call "Raju Plumbing" --on 2026-12-01 --at 21:10 --issue "kitchen pipe burst" --promised-minutes 30 --quoted 500
logged call c1
$ python3 plumber_book.py arrive c1 --at 21:55
recorded arrival for c1
$ python3 plumber_book.py bill c1 --total 800 --item callout=500 --item washer=200 --fixed yes --warranty-days 7
recorded bill for c1
$ python3 plumber_book.py call "Raju Plumbing" --on 2026-12-06 --at 08:30 --issue "same pipe leaking again" --repeat-of c1
logged call c2
$ python3 plumber_book.py arrive c2 --at 09:00
recorded arrival for c2
$ python3 plumber_book.py bill c2 --total 300 --fixed yes
recorded bill for c2
$ python3 plumber_book.py call "Sai Pipe Works" --on 2026-12-04 --at 19:00 --issue "toilet flush stuck" --promised-minutes 45 --quoted 600
logged call c3
$ python3 plumber_book.py arrive c3 --at 19:40
recorded arrival for c3
$ python3 plumber_book.py bill c3 --total 600 --item "callout and repair=600" --fixed yes --warranty-days 30
recorded bill for c3
$ python3 plumber_book.py report --as-of 2026-12-10
plumber-book report as of 2026-12-10
Only what you logged is counted. This is your own record, not a check of who is licensed.

Raju Plumbing (raju-plumbing) phone 98xxxxxx10
  area: Andheri | note: number from a neighbour
  calls logged: 2
  c1 2026-12-01 21:10: kitchen pipe burst | arrived 21:55, billed 800.00, fixed
    ! LATE: arrived 45 min after the call, promised 30
    ! OVER QUOTE: billed 800.00, quoted 500.00
    ! ITEMS DO NOT ADD UP: total differs from items by 100.00
  c2 2026-12-06 08:30: same pipe leaking again | arrived 09:00, billed 300.00, fixed
    ! REPEAT INSIDE WARRANTY: c1 gave 7 warranty days, repeat is on day 5; billed 300.00
  arrivals logged: 2, average wait 37 min
  late: 1, over quote: 1, total billed: 1100.00

Sai Pipe Works (sai-pipe-works)
  area: Andheri | note: -
  calls logged: 1
  c3 2026-12-04 19:00: toilet flush stuck | arrived 19:40, billed 600.00, fixed
  arrivals logged: 1, average wait 40 min
  late: 0, over quote: 0, total billed: 600.00
$ python3 plumber_book.py arrive c3 --at 18:00
error: call c3 already has an arrival time
```

The last command exits with code 2.

## Limits

- It records what you type. It does not verify a plumber, check a licence,
  measure work quality or know what a repair should cost.
- A flag is a comparison of two numbers you typed. It does not say anyone
  acted in bad faith, and a quote given on the phone may legitimately differ
  from the final bill.
- The warranty days are what you wrote down. It is not a legal warranty term
  and gives no legal advice.
- It does not contact plumbers or book anyone.
- Arrival must be the same day as the call. Overnight waits are not supported.
- Amounts are in rupees, kept as integer paise. No GST, no receipts.
- It does not store photos. Notes are plain text.
- Single user, one local file. No sync, no backups, no encryption. Names,
  phone numbers and notes are stored in plain text in the JSON file.
- Durability is limited to this: the store is written to a temp file and
  swapped in with an atomic replace, so a failed write leaves the old store
  in place. This is tested. Nothing more is claimed.

## Tests

```
python -m unittest -v
```

23 tests, standard library only, no clock or timezone dependence. CI runs on
ubuntu-24.04 and windows-latest with Python 3.9 and 3.13.

## License

MIT. See LICENSE.
