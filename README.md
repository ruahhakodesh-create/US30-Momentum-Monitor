# US30-Momentum-Monitor
Dow Jones Signals

### Holiday policy (YM)
The shared `dashboard/market-holidays.json` calendar records full-day CME/CBOT
YM closures only, through 2027. The published CME schedule can be revised;
review it before each new calendar year and on exchange schedule changes.
No API traffic is needed to evaluate this calendar. Shortened trading sessions
retain the ordinary hourly schedule; other US equity-market holidays with YM
trading are not whole-day suspensions. All three regular dispatch modes skip
before setup and the paid API window independently blocks inference. The
dashboard reads the same calendar and displays the reason, not a stale signal.

### Large information packets
Exact provider input-token counting precedes final generation. When the packet
cannot be reserved, a bounded Luna source-screening stage reads all records
in packets sized by transport, preserves uncertain and material records, and
records every disposition. All original material is retained in the database.
Sol makes the final decision using full selected source texts whenever the
reservation permits; fallback extracts must be exact source quotations with
complete coverage asserted by screening. Primary/active source documents are
protected, and incomplete extraction keeps the original. No missing-index
response can silently discard data. Screening results are cached by source
content for the current trading session; limits on total cost, time window
and one Sol decision per hour still apply. If the total authorized budget
is insufficient even for the screened packet, no current signal is implied.
