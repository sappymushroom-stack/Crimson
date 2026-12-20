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
The website lands in data/leads/sites/<id>/. `crimson leads open <id>` to look,
then `crimson leads deliver <id>` emails the client. Putting the site online, the contract and payment are yours.

## Video ads (later)
The ad maker is its own part (`crimson/ads/`) and is off, so the bot doesn't offer ads; owners who ask are told they're
coming later, from $50 each, and show up in `crimson ads status`. When there's money for Higgsfield: add
`HIGGSFIELD_KEY=KEY_ID:SECRET` (from console.higgsfield.ai) to `.env`, then `crimson ads on` and `crimson restart`.
