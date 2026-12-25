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
