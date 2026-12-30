# Leads bot setup

It already finds businesses, writes emails and makes your call list. To let it send, it needs these.

## 1. A mailbox on your own domain
Not Gmail or Google Workspace, and not Namecheap: their rules ban unsolicited sales email. Mailforge (mailforge.ai) allows
it for businesses if every email has an opt-out and says who you are, which these do (its terms, section 3.4, checked
Dec 27 2026). It sells domains too, at least 10 mailbox slots, around $30 a month plus about $14 a year for the domain.
Use a separate domain for this, not one you care about. In Mailforge: Mailboxes > Export > CSV gives the email,
password, SMTP host and IMAP host. New mailboxes should sit about two weeks (warm-up) before sending.

## 2. Connect it
    crimson leads setup

You also need a video room for showing owners their site: at meet.google.com choose New meeting > Create a meeting for
later, and copy the link. The same link works for every meeting.

It asks for that link, your name, mailing address (required by law in every sales email; a PO box is fine), and the four things from
the CSV, saves them in `.env`, signs in, and sends you a test. Never paste the password in a chat.

## 3. Restart, and that's it
    crimson restart

Setup asks if the mailbox is new. If it is, emailing starts by itself two weeks later; if not, right away. Read what's
waiting with `crimson leads drafts`; start sooner with `crimson leads on`. It sends 10 new emails a day at first and grows to 25. Stop any time: `crimson leads off`.

## What it does on its own
- Builds a free preview website for a business, then emails to say it's ready: free to look at, $500 to keep.
- Emails businesses on weekdays, one follow-up after 4 days, and answers replies (5 per owner, then it asks you).
- Builds previews for the day's call list too, a few every 5 minutes. They stay on this Mac; `crimson leads preview <id>` makes
  a link you can text an owner who wants to see it. Build faster: `crimson leads previews 10`.
- Offers a 20-minute video meeting. When the owner picks an open time it confirms with your link and an invite, puts it on
  your calendar, and reminds you 20 minutes before. You share your screen with `crimson leads open <id>`.
  Your hours: `crimson leads set meeting_hours 14-20` (weekdays) and `set weekend_hours 10-17`. It can't see other things on your calendar.
- After a yes it emails pictures of the site, once Claude has checked nothing looks broken.
Yours: the meetings, phone calls, payment, and `crimson leads publish <id>`.
Switches: `crimson leads set build_ahead off` (build only after they answer), `crimson leads set auto_deliver off` (you send pictures).

## After a yes
1. The website is in data/leads/sites/<id>/. Look: `crimson leads open <id>`
2. The bot emails the client pictures of it (computer and phone); `crimson leads deliver <id>` sends them by hand.
3. Changes: when the client emails changes, details or photos, the bot makes them and sends
   new pictures (3 rounds on its own; after that it asks you). Changes from a phone call: `crimson leads change <id> "words"`.
   Photos you got another way: `crimson leads photo <id> file.jpg`. Don't like a change: `crimson leads undo <id>`.
4. When they're happy, the bot tells you. Sort out payment, then `crimson leads publish <id>` puts it online
   (it won't while [blanks] are left, unless you add --anyway). Publish again after any change to update it.
5. Their own domain: `crimson leads domain <id> theirsite.com` prints the two settings to add where the domain was bought.
   Take a site down (say they don't pay): `crimson leads unpublish <id>`.

## Selling by phone (works before the mailbox does)
1. `crimson leads page` opens the outreach page: call, message and log each business with buttons. `crimson leads report` lists the same calls as text.
2. They said yes: `crimson leads called <id> yes "open Mon-Sat 9-6, wants it dark green, does fades and beards"`. The bot
   builds the site from that and tells you when it's ready.
3. `crimson leads open <id>` to look, `crimson leads change <id> "words"` to fix things.
4. `crimson leads preview <id>` gives you a link to text them (hidden from Google). Run it again after changes.
5. If they gave you an email: `crimson leads email <id> them@example.com`, then `deliver` works too (once sending is on).
6. They're happy and have paid: `crimson leads publish <id>`.

## Publishing (Netlify)
Make a free account at netlify.com, then User settings > Applications > Personal access tokens > New token.
Put it in `.env` as `NETLIFY_TOKEN=...`, then check with `crimson leads netlify`. The free plan gives 300 credits a month;
each publish uses 15, so about 20 publishes a month across all clients. Netlify starts new sites private;
`preview` and `publish` open that one site to visitors and check it from outside before saying it's live. Contracts and payment are still yours.

## Video ads (later)
The ad maker is its own part (`crimson/ads/`) and is off, so the bot doesn't offer ads; owners who ask are told they're
coming later, from $50 each, and show up in `crimson ads status`. When there's money for Higgsfield: add
`HIGGSFIELD_KEY=KEY_ID:SECRET` (from console.higgsfield.ai) to `.env`, then `crimson ads on` and `crimson restart`.
