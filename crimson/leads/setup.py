"""crimson leads setup: asks for the mailbox details one by one, saves them in .env, signs in, and offers a test email.
Nothing typed here is shown back or logged; the password doesn't appear while typing."""
import getpass
import os
import re
from datetime import date, timedelta

from crimson import config

from . import mail, store

ASK = [("LEADS_FROM_NAME", "Your name, as owners will see it"),
       ("LEADS_BUSINESS_NAME", "Your business name (or just press Return)"),
       ("LEADS_POSTAL_ADDRESS", "Mailing address, on one line. It's in every email, so a PO box is better than your home"),
       ("LEADS_MEETING_LINK", "Your video meeting link (meet.google.com > New meeting > Create a meeting for later)"),
       ("LEADS_EMAIL", "The mailbox's email address, on your own domain"),
       ("LEADS_SMTP_HOST", "SMTP host (in your mailbox company's CSV file or settings page)"),
       ("LEADS_IMAP_HOST", "IMAP host (same place)"),
       ("LEADS_EMAIL_PASSWORD", "The mailbox's password (it stays invisible while you type or paste)")]
OPTIONAL = {"LEADS_BUSINESS_NAME"}


def save(values):
    """Set these lines in .env and leave every other line exactly as it is."""
    old = config.ENV_FILE.read_text(encoding="utf-8") if config.ENV_FILE.exists() else ""
    keep = [ln for ln in old.splitlines() if ln.split("=", 1)[0].strip() not in values]
    tmp = config.ENV_FILE.with_name(".env.new")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(keep + [f"{k}={v}" for k, v in values.items()]) + "\n")
    os.replace(tmp, config.ENV_FILE)
    config._FILE.update(values)


def _wrong(key, v):
    if key == "LEADS_EMAIL":
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}", v):
            return "That doesn't look like an email address."
        if store.domain(v) in mail.PERSONAL:
            return "That's a personal mailbox. Those ban sales email, so use one on your own domain."
    if key.endswith("_HOST") and not re.fullmatch(r"[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+", v):
        return "That should look like mail.example.com (no https, no port)."
    if key == "LEADS_MEETING_LINK" and not re.fullmatch(r"https://[A-Za-z0-9.-]+\.[a-z]{2,}/\S+", v):
        return "That should be the whole link, starting with https://"
    if key == "LEADS_POSTAL_ADDRESS" and (len(v) < 12 or not re.search(r"\d", v)):
        return "That needs to be a full address, like PO Box 123, Boise, ID 83701."
    return ""


def run():
    print("Answer each one and press Return. Press Return by itself to keep what's already saved.\n")
    values = {}
    for key, question in ASK:
        secret, have = key.endswith("PASSWORD"), config.has(key)
        while True:
            v = (getpass.getpass if secret else input)(f"{question}{' [saved]' if have else ''}: ").strip()
            if not v and (have or key in OPTIONAL):
                break
            problem = _wrong(key, v) if v else "This one is needed."
            if not problem:
                values[key] = v
                break
            print("  " + problem)
    if values:
        save(values)
    print("\nSaved. Signing in...")
    try:
        print(mail.check())
    except Exception as e:
        print(f"It couldn't sign in: {str(e)[:200]}\nCheck the hosts and password, then run this again.")
        return
    to = input("\nWhere should I send you a test email? (your own address, or Return to skip): ").strip()
    if to:
        test(to)
    new = input("\nIs this mailbox brand new? New ones need two weeks to warm up or the emails land in spam. (y/n): ").strip().lower()
    start = date.today() + timedelta(days=0 if new.startswith("n") else 14)
    store.set_setting(send_from=start.isoformat(), enabled=True, send_fails=0)
    print(f"\nAll set. It starts emailing by itself on {start.strftime('%A, %B')} {start.day}, on weekdays. You don't need to do anything."
          "\nStart sooner: crimson leads on    Call it off: crimson leads off"
          "\nOne last thing, so Crimson picks up the mailbox: crimson restart")


def test(to):
    """Send yourself one of the waiting emails, exactly as an owner would get it."""
    if mail.missing():
        raise RuntimeError("The mailbox isn't set up yet. Run: crimson leads setup")
    x = next((x for x in store.leads("new") if x.get("draft")), None)
    draft = x["draft"] if x else {"subject": "Test from Crimson", "body": "This is what your emails will look like."}
    server = mail._smtp()
    try:
        server.send_message(mail.build({"email": to, "history": []}, draft))
    finally:
        server.quit()
    print(f"Sent to {to}. Check it isn't in the spam folder.")
