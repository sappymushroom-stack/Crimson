# Leads bot setup

It already finds businesses, writes emails and makes your call list. To let it send, it needs these.

## 1. A mailbox on your own domain
Don't use your Gmail: Google bans unsolicited sales email and can close the account. Buy a domain, then a mailbox with a
host whose terms allow cold business email (ask them first). Turn on SPF, DKIM and DMARC in the host's settings, or
emails land in spam. Let the mailbox sit a couple of weeks with normal use before sending.

## 2. Fill in `.env`
Open `~/Crimson/.env` and add (never paste these in a chat):

    LEADS_EMAIL=you@yourdomain.com
    LEADS_EMAIL_PASSWORD=
    LEADS_SMTP_HOST=        (your email host lists these two)
    LEADS_IMAP_HOST=
    LEADS_FROM_NAME=Your Name
    LEADS_BUSINESS_NAME=    (optional)
    LEADS_POSTAL_ADDRESS=   (required by law in every sales email; a PO box is fine)

## 3. Turn it on
    crimson leads set price "websites start at $500"     (already set to this)
    crimson leads areas "Your City, ST" "Next City, ST"  (optional)
    crimson leads check      signs in, sends nothing
    crimson leads drafts     read what it would send
    crimson leads on
    crimson restart

It sends 10 new emails a day at first and grows to 25. Stop any time: `crimson leads off`.

## After a yes
1. The bot builds the website (data/leads/sites/<id>/) and tells you. Look: `crimson leads open <id>`
2. `crimson leads deliver <id>` emails the client pictures of it (computer and phone).
3. Changes: when the client emails changes, details or photos, the bot makes them and tells you to look and deliver
   again (3 rounds on its own; after that it asks you). Changes from a phone call: `crimson leads change <id> "words"`.
   Photos you got another way: `crimson leads photo <id> file.jpg`. Don't like a change: `crimson leads undo <id>`.
4. When they're happy, the bot tells you. Sort out payment, then `crimson leads publish <id>` puts it online
   (it won't while [blanks] are left, unless you add --anyway). Publish again after any change to update it.
5. Their own domain: `crimson leads domain <id> theirsite.com` prints the two settings to add where the domain was bought.
   Take a site down (say they don't pay): `crimson leads unpublish <id>`.

## Publishing (Netlify)
Make a free account at netlify.com, then User settings > Applications > Personal access tokens > New token.
Put it in `.env` as `NETLIFY_TOKEN=...`, then check with `crimson leads netlify`. The free plan gives 300 credits a month;
each publish uses 15, so about 20 publishes a month across all clients. Contracts and payment are still yours.

## Video ads (later)
The ad maker is its own part (`crimson/ads/`) and is off, so the bot doesn't offer ads; owners who ask are told they're
coming later, from $50 each, and show up in `crimson ads status`. When there's money for Higgsfield: add
`HIGGSFIELD_KEY=KEY_ID:SECRET` (from console.higgsfield.ai) to `.env`, then `crimson ads on` and `crimson restart`.
