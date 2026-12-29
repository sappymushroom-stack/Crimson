"""The mailbox the bot writes from. Set these in .env (see SETUP.md), then run: crimson leads check

  LEADS_EMAIL  LEADS_EMAIL_PASSWORD  LEADS_SMTP_HOST  LEADS_IMAP_HOST  LEADS_FROM_NAME  LEADS_POSTAL_ADDRESS
  LEADS_MEETING_LINK (his video room, see meet.py)
  optional: LEADS_SMTP_PORT (465), LEADS_BUSINESS_NAME
"""
import email
import email.policy
import imaplib
import mimetypes
import re
import smtplib
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid, parseaddr
from pathlib import Path

from bs4 import BeautifulSoup

from crimson import config

from . import store

NEEDED = ["LEADS_EMAIL", "LEADS_EMAIL_PASSWORD", "LEADS_SMTP_HOST", "LEADS_IMAP_HOST", "LEADS_FROM_NAME", "LEADS_POSTAL_ADDRESS",
          "LEADS_MEETING_LINK"]   # his video room: every email offers a meeting there
# Free personal mailboxes forbid cold sales email and close accounts for it.
PERSONAL = {"gmail.com", "googlemail.com", "yahoo.com", "outlook.com", "hotmail.com", "live.com", "icloud.com", "me.com", "aol.com"}
OPT_OUT = re.compile(r"^\W*(please )?(stop|remove|unsubscribe|no more)( please| thanks| thank you)?\W*$"
                     r"|\bunsubscribe\b|\bremove (me|us)\b|\btake (me|us) off\b|\bopt(ing)?[ -]?out\b"
                     r"|\b(stop|quit) (e-?mail|contact|messag|send)ing\b|\bdo(n'?t| not) (e-?mail|contact|message) (me|us)\b", re.I | re.M)


def missing():
    """What still has to be set before anything can be sent (empty list: ready)."""
    out = [k for k in NEEDED if not config.has(k)]
    if store.domain(config.get("LEADS_EMAIL")) in PERSONAL:
        out.append("LEADS_EMAIL on your own domain (personal mailboxes like Gmail ban cold sales email)")
    return out


def _smtp():
    host, port = config.get("LEADS_SMTP_HOST"), int(config.get("LEADS_SMTP_PORT", "465"))
    if port == 465:
        s = smtplib.SMTP_SSL(host, port, timeout=40)
    else:
        s = smtplib.SMTP(host, port, timeout=40)
        s.starttls()
    s.login(config.get("LEADS_EMAIL"), config.get("LEADS_EMAIL_PASSWORD"))
    return s


def _imap():
    m = imaplib.IMAP4_SSL(config.get("LEADS_IMAP_HOST"), timeout=40)
    m.login(config.get("LEADS_EMAIL"), config.get("LEADS_EMAIL_PASSWORD"))
    return m


def check():
    """Sign in to both servers, send nothing."""
    if missing():
        return "Still missing in .env: " + ", ".join(missing())
    _smtp().quit()
    _imap().logout()
    return "The mailbox works, both sending and reading."


def footer():
    name, biz = config.get("LEADS_FROM_NAME"), config.get("LEADS_BUSINESS_NAME")
    return (f"{name}" + (f"\n{biz}" if biz else "") + f"\n{config.get('LEADS_POSTAL_ADDRESS')}\n\n"
            "This is a business offer. If you'd rather not hear from me, reply \"stop\" and I won't email again.")


def build(x, draft):
    me = config.get("LEADS_EMAIL")
    msg = EmailMessage()
    msg["From"] = formataddr((config.get("LEADS_FROM_NAME"), me))
    msg["To"] = x.get("reply_to") or x["email"]
    msg["Subject"] = " ".join(draft["subject"].split())
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=store.domain(me))
    msg["List-Unsubscribe"] = f"<mailto:{me}?subject=unsubscribe>"
    ids = [h["message_id"] for h in x["history"] if h.get("message_id")]
    if ids:
        msg["In-Reply-To"], msg["References"] = ids[-1], " ".join(ids[-10:])
    msg.set_content(draft["body"].strip() + "\n\n" + footer())
    for f in draft.get("files", []):
        kind = (mimetypes.guess_type(f)[0] or "application/octet-stream").split("/")
        msg.add_attachment(Path(f).read_bytes(), maintype=kind[0], subtype=kind[1], filename=Path(f).name)
    return msg


def send(lead_id):
    """Send a lead's waiting draft. The draft is marked 'sending' first, so a crash can never send it twice.
    Returns True if it went out."""
    if missing():
        raise RuntimeError("The mailbox isn't set up: " + ", ".join(missing()))
    x = store.get(lead_id)
    if not x or not x.get("draft"):
        return False
    if x["status"] in ("optout", "bounced") or store.is_blocked(x):
        store.update(lead_id, draft=None, status=x["status"] if x["status"] in ("optout", "bounced") else "optout")
        return False
    draft, msg = x["draft"], build(x, x["draft"])
    server = _smtp()   # sign in first: if this fails the draft simply stays waiting
    try:
        store.update(lead_id, draft=None, sending=draft)
        try:
            server.send_message(msg)
        except smtplib.SMTPRecipientsRefused as e:
            code = next(iter(e.recipients.values()), (0,))[0]
            if code >= 550:   # this address doesn't exist
                store.bounced(lead_id, "The email address doesn't exist.")
            else:             # "try later"
                store.update(lead_id, sending=None, draft=draft)
            return False
        except smtplib.SMTPResponseException as e:   # the server said no (limit, spam filter): stop and tell him
            store.update(lead_id, sending=None, draft=draft)
            raise RuntimeError(f"The mail server refused: {e.smtp_code} {str(e.smtp_error)[:150]}") from None
        except (OSError, smtplib.SMTPException) as e:   # dropped mid-send: it may have gone out, so don't repeat it
            store.update(lead_id, sending=None, status="failed", note=f"Connection dropped while sending; not retried. {e}")
            return False
    finally:
        try:
            server.quit()
        except (OSError, smtplib.SMTPException):
            pass
    with store.locked() as all_leads:
        for y in all_leads:
            if y["id"] == lead_id:
                y["history"].append({"at": store.now(), "who": "us", "kind": draft["kind"], "subject": msg["Subject"],
                                     "text": draft["body"], "message_id": msg["Message-ID"]})
                y["sending"] = None
                if y["status"] == "new":
                    y["status"] = "sent"
                if draft["kind"] == "delivery":
                    y["delivered"] = store.now()
                if draft["kind"] == "first" and store.settings()["build_ahead"]:   # their draft site gets built next
                    y["job"] = {"website": "todo", **(y.get("job") or {})}
    store.log("sent", id=lead_id, name=x["name"], kind=draft["kind"])
    return True


# ---------------------------------------------------------------- reading replies
def _text(msg):
    part = msg.get_body(preferencelist=("plain", "html"))
    if not part:
        return ""
    try:
        t = part.get_content()
    except (LookupError, ValueError):
        t = part.get_payload(decode=True).decode("utf-8", "replace")
    return BeautifulSoup(t, "html.parser").get_text("\n") if part.get_content_type() == "text/html" else t


def new_words(text):
    """Only what they wrote, without our quoted email under it."""
    out = []
    for line in text.replace("\r", "").split("\n"):
        if re.match(r"\s*(On .{5,200}wrote:|-{2,} ?Original Message|From: .+@|_{10,})", line) or \
                re.match(r"\s*On .*\d{4}.*$", line) and "@" in line:
            break
        if not line.lstrip().startswith(">"):
            out.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()[:6000]


def read_replies():
    """Match new mail to leads. Only headers are read for other mail; nothing is marked read or moved.
    Opt-outs and bounces are handled right here, in code; real replies are left for writer.read()."""
    seen = set(store.read(store.SEEN, []))
    by_id, by_addr = {}, {}
    for x in store.leads():
        if any(h["who"] == "us" for h in x["history"]):
            by_id.update({h["message_id"]: x["id"] for h in x["history"] if h["who"] == "us"})
            by_addr.update({a.lower(): x["id"] for a in (x.get("email"), x.get("reply_to")) if a})
    if not by_id:
        return 0
    import time
    since = time.strftime("%d-%b-%Y", time.localtime(time.time() - 21 * 86400))
    count, m = 0, _imap()
    try:
        boxes = ["INBOX"] + [b for b in ("Junk", "Spam", "INBOX.Junk", "INBOX.Spam") if m.select(b, readonly=True)[0] == "OK"]
        for box in boxes:
            m.select(box, readonly=True)
            for uid in (m.uid("search", None, "SINCE", since)[1][0] or b"").split():
                got = m.uid("fetch", uid, "(BODY.PEEK[HEADER])")[1]
                if not got or not isinstance(got[0], tuple):
                    continue
                head = email.message_from_bytes(got[0][1], policy=email.policy.default)
                mid = str(head.get("Message-ID") or f"{box}-{uid.decode()}").strip()
                if mid in seen:
                    continue
                sender = parseaddr(str(head.get("From", "")))[1].lower()
                refs = re.findall(r"<[^>]+>", f"{head.get('In-Reply-To', '')} {head.get('References', '')}")
                lead_id = next((by_id[r] for r in refs if r in by_id), None) or by_addr.get(sender)
                bounce = bool(re.match(r"(mailer-daemon|postmaster)@", sender))
                if lead_id or bounce:
                    raw = m.uid("fetch", uid, "(BODY.PEEK[])")[1][0][1]
                    if bounce:
                        lead_id = next((i for k, i in by_id.items() if k.encode() in raw), None)
                    if lead_id:
                        msg = email.message_from_bytes(raw, policy=email.policy.default)
                        count += _take(lead_id, msg, mid, sender, bounce, raw)
                seen.add(mid)
                store.write(store.SEEN, sorted(seen))
    finally:
        try:
            m.logout()
        except (OSError, imaplib.IMAP4.error):
            pass
    return count


def _photos(x, msg):
    """Pictures attached to an owner's email go into their site's photos/ folder (at most 10 a message, 20 MB each)."""
    import tempfile
    from . import maker
    names = []
    for part in msg.iter_attachments():
        kind, fname = part.get_content_type(), str(part.get_filename() or "")
        if len(names) >= 10 or not (kind.startswith("image/") or re.search(r"\.(jpe?g|png|heic|heif|webp)$", fname, re.I)):
            continue
        data = part.get_payload(decode=True) or b""
        if not 2_000 < len(data) < 20_000_000:
            continue
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / ("in" + (Path(fname).suffix[:6] or ".jpg"))
            src.write_bytes(data)
            try:
                names.append(maker.add_photo(x, src))
            except RuntimeError:
                pass
    return names


def _take(lead_id, msg, mid, sender, bounce, raw):
    x = store.get(lead_id)
    if bounce:
        if re.search(rb"Status:\s*4\.|Action:\s*delayed", raw, re.I):   # only delayed, not dead
            return 0
        store.bounced(lead_id, "The email bounced.")
        return 0
    if str(msg.get("Auto-Submitted", "no")).lower() != "no":   # out of office
        store.update(lead_id, note="Got an automatic reply.")
        return 0
    text = new_words(_text(msg))
    got = [] if store.is_blocked(x) else _photos(x, msg)
    if got:
        text += f"\n[They attached {len(got)} photo(s), saved for the website: {', '.join(got)}]"
    subject = str(msg.get("Subject", ""))
    out = bool(OPT_OUT.search(text) or re.match(r"\s*(re:\s*)?(unsubscribe|stop)\s*$", subject, re.I))
    if out:
        store.block({**x, "reply_to": sender}, "asked to stop")
    with store.locked() as all_leads:
        for y in all_leads:
            if y["id"] == lead_id:
                y["history"].append({"at": store.now(), "who": "them", "from": sender, "subject": subject, "text": text,
                                     "message_id": mid})
                y["reply_to"], y["draft"] = sender, None   # whatever was waiting is out of date now
                if out:
                    y.update(status="optout", unread=False)
                else:
                    y["unread"] = True
                    if y["status"] in ("new", "sent"):
                        y["status"] = "replied"
    store.log("optout" if out else "reply", id=lead_id, name=x["name"])
    return 1
