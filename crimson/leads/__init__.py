"""Leads bot: finds small businesses, emails the owners about a website, builds a draft site for
each one it contacted, talks to the ones who answer, books video meetings to show it, and emails pictures after a yes. Video ads are a separate part, crimson/ads/, off for now.

  finder.py    finds businesses: OpenStreetMap listings, web search (Claude), then each business's own website
  look.py      Claude looks at a picture of their website first: writes only if something's really wrong with it
  setup.py     asks for the mailbox details and saves them in .env
  mail.py      the mailbox: send (SMTP), read replies (IMAP). Opt-outs and bounces are permanent.
  writer.py    Claude: first email, follow-up, reading replies and answering them
  meet.py      video meetings: open times in the owner's time zone, confirmation, invite, the Mac's calendar
  maker.py     the website builder (one HTML file + pictures of it), then the client's changes and photos
  publish.py   puts a finished site online (Netlify), only when he runs `crimson leads publish ID`
  store.py     leads, settings, do-not-contact list (data/leads/, gitignored)
  bot.py       tick(): the scheduler the server runs; the daily report and the call list

Rules built in (don't remove them, they keep this legal and the mailbox alive):
  - Email only, never automated texts: cold automated texts need consent first (TCPA, $500-1,500 each).
    No email address -> the business goes on the call list with its phone number.
  - Facebook/Instagram/LinkedIn/TikTok are never scraped or auto-messaged (they ban accounts for it). Links that
    show up in normal search results are saved so he can message by hand.
  - Every email has his real name, postal address and a way to opt out (CAN-SPAM). US businesses only.
  - Only addresses the business publishes itself; never guessed; never from a site that says no solicitation.

Run by hand:  crimson leads            (see __main__.py)
"""
