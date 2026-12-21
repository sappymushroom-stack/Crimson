"""Car deal finder: asks what car you want, reads Facebook Marketplace for it, and rates every listing.

  wants.py    the questions (budget, kind of car, years, miles, where, must-haves, deal-breakers) and the search
  market.py   reads Marketplace in Crimson's own Chrome (you sign in to Facebook there once): the search results,
              then each listing's whole page (price, miles, title status, the full description) and its photos
  judge.py    Claude looks at the photos and reads everything, then rates the car 1-10 with what it thinks:
              is the price a deal, red flags, what the photos show, what to ask the seller
  bot.py      runs a search start to finish, writes the report page, watch mode, status for Crimson
  store.py    data/cars/ (gitignored): your wants, every listing seen, each search's results and report

Rules built in:
  - Read-only. It never messages sellers, never makes offers, never posts. You contact the seller yourself.
  - Your own Facebook account, signed in by you, read at a human pace with a cap per search. Facebook doesn't allow
    automated reading, so heavy use could get the account limited: keep searches to a few a day.
  - Seller text goes to Claude with only the Read tool, in a folder that holds just that listing.
  - Prices Claude calls "fair" are its own estimate from what it knows about the market, said as an estimate.

Run by hand:  crimson cars            (see __main__.py)
"""
