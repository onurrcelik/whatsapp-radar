"""Our own database (outside the repo), filled from a WhatsApp snapshot.

Two tables:
- chats: one row per chat with counts and dates only. Excluded chats are here
  too, so "waiting for a reply" still works for them without their text.
- messages: text of chats that are NOT excluded. Text of an excluded chat is
  never selected from WhatsApp's database, and is deleted here if the chat is
  excluded later.
"""

import json
import sqlite3
import statistics
import time
from contextlib import closing
from datetime import datetime, timedelta

from . import chats as chatlist
from . import calls, reactions
from .paths import data_dir
from .snapshot import APPLE_EPOCH, require_columns, snapshot

# ZMESSAGETYPE values that are something a person sent. Everything else
# (group events, call logs, deleted messages, system notices) is ignored.
PLACEHOLDER = {
    0: "",
    1: "[fotoğraf]",
    2: "[video]",
    3: "[sesli mesaj]",
    4: "[kişi kartı]",
    5: "[konum]",
    7: "",
    8: "[belge]",
    11: "[gif]",
    15: "[çıkartma]",
    46: "[anket]",
}
REAL = ",".join(str(t) for t in PLACEHOLDER)
PLACEHOLDER_EN = {1: "[photo]", 2: "[video]", 3: "[voice message]", 4: "[contact card]", 5: "[location]",
                  8: "[document]", 11: "[gif]", 15: "[sticker]", 46: "[poll]"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS chats (
    jid TEXT PRIMARY KEY, name TEXT, kind TEXT, archived INT, excluded INT, unread INT,
    messages INT, mine INT, last_ts REAL, last_from_me INT,
    last_my_reaction TEXT   -- my emoji on the chat's last message, '' if none
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY, chat_jid TEXT, ts REAL, from_me INT, sender TEXT, type INT, text TEXT
);
CREATE INDEX IF NOT EXISTS messages_chat_ts ON messages (chat_jid, ts);
-- Calls of every chat, excluded ones too: who called and whether it connected, no text.
CREATE TABLE IF NOT EXISTS calls (
    id INTEGER PRIMARY KEY, chat_jid TEXT, ts REAL, from_me INT, connected INT, seconds INT
);
-- Chats I marked as handled by hand. It holds until the chat's next message:
-- last_ts is the chat's last message time when I marked it.
CREATE TABLE IF NOT EXISTS resolved (chat_jid TEXT PRIMARY KEY, last_ts REAL, at REAL);
-- One thing inside a chat (kind: todo, promise or plan) that I marked by hand.
-- 'done' holds until the chat's next message, like `resolved`. 'later' ("I will
-- get back to it") stays, with its text, until I mark it done or undo it.
CREATE TABLE IF NOT EXISTS items (
    chat_jid TEXT, kind TEXT, status TEXT, text TEXT, last_ts REAL, at REAL, PRIMARY KEY (chat_jid, kind)
);
-- A name for someone who is only a number in my contacts, read by Gemma from how
-- we address each other. A guess: shown in brackets after the number.
CREATE TABLE IF NOT EXISTS guessed (chat_jid TEXT PRIMARY KEY, name TEXT);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


WEEKS = 12


def week_of(ts: float):
    """The Monday of the week a moment falls in, as a date."""
    day = datetime.fromtimestamp(ts).date()
    return day - timedelta(days=day.weekday())


def weekly(rows, now: float) -> list[dict]:
    """Numbers per week from (chat, ts, from_me) rows of one-to-one chats, ordered by chat and time.

    Counts and times only, so excluded chats are part of it. A reply time runs
    from the first message they sent after my last one to my next message.
    """
    this = week_of(now)
    weeks = {this - timedelta(weeks=i): {"people": set(), "new": 0, "sent": 0, "recv": 0, "delays": []}
             for i in range(WEEKS)}
    chat, pending = None, None
    for session, ts, from_me in rows:
        week = weeks.get(week_of(ts))
        if session != chat:
            chat, pending = session, None
            if week:
                week["new"] += 1          # the chat's first message ever
        if from_me:
            if week:
                week["sent"] += 1
                week["people"].add(session)
                if pending is not None:
                    week["delays"].append(ts - pending)
            pending = None
        else:
            if week:
                week["recv"] += 1
            if pending is None:
                pending = ts
    return [{"w": f"{day:%d.%m}", "people": len(v["people"]), "new": v["new"], "sent": v["sent"],
             "recv": v["recv"], "reply": round(statistics.median(v["delays"]) / 60) if v["delays"] else None}
            for day, v in sorted(weeks.items())]


def db_path():
    return data_dir() / "radar.db"


def connect() -> sqlite3.Connection:
    path = db_path()
    conn = sqlite3.connect(path)
    path.chmod(0o600)
    # chats is rebuilt on every ingest, so an old layout is simply dropped.
    old = {row[1] for row in conn.execute("PRAGMA table_info('chats')")}
    if old and "last_my_reaction" not in old:
        conn.execute("DROP TABLE chats")
    conn.executescript(SCHEMA)
    have = {row[1] for row in conn.execute("PRAGMA table_info('messages')")}
    for column in ("my_reaction", "reactions"):   # added after the first version
        if column not in have:
            conn.execute(f"ALTER TABLE messages ADD COLUMN {column} TEXT DEFAULT ''")
    return conn


def forget(jids) -> None:
    """Drop everything read from these chats, at once: used when a chat is excluded on the page."""
    with closing(connect()) as db:
        for jid in jids:
            db.execute("UPDATE chats SET excluded = 1 WHERE jid = ?", (jid,))
            for table in ("messages", "analysis", "group_analysis", "items", "guessed", "evidence"):
                try:
                    db.execute(f"DELETE FROM {table} WHERE chat_jid = ?", (jid,))
                except sqlite3.OperationalError:      # a table that was never needed yet
                    pass
        db.commit()


def forget_answers() -> None:
    """Summaries are kept in the language they were written in: another language means asking again."""
    with closing(connect()) as db:
        for table in ("analysis", "group_analysis", "evidence"):
            try:
                db.execute(f"DELETE FROM {table}")
            except sqlite3.OperationalError:
                pass
        db.commit()


def ingest() -> dict:
    """Copy chat stats, and message text of non-excluded chats, into our database."""
    excluded = chatlist.load_exclusions()  # raises until the user confirmed the list
    lang = chatlist.language()
    kinds = ",".join(str(k) for k in chatlist.KIND)

    with snapshot() as wa, closing(connect()) as db:
        require_columns(
            wa,
            {
                "ZWACHATSESSION": {"Z_PK", "ZCONTACTJID", "ZPARTNERNAME", "ZSESSIONTYPE",
                                   "ZARCHIVED", "ZREMOVED", "ZUNREADCOUNT"},
                "ZWAMESSAGE": {"Z_PK", "ZCHATSESSION", "ZMESSAGEDATE", "ZISFROMME", "ZMESSAGETYPE",
                               "ZTEXT", "ZGROUPMEMBER", "ZMEDIAITEM"},
                "ZWAGROUPMEMBER": {"Z_PK", "ZMEMBERJID", "ZFIRSTNAME"},
                "ZWAMEDIAITEM": {"Z_PK", "ZTITLE", "ZMETADATA"},
                "ZWAPROFILEPUSHNAME": {"ZJID", "ZPUSHNAME"},
                "ZWAMESSAGEINFO": {"ZMESSAGE", "ZRECEIPTINFO"},
            },
        )

        # Counts and dates for every chat. No text column is selected here.
        # (With a single max() SQLite takes the other bare columns from that same row.)
        sessions = wa.execute(
            f"""
            SELECT s.Z_PK, s.ZCONTACTJID, s.ZPARTNERNAME, s.ZSESSIONTYPE, s.ZARCHIVED,
                   s.ZUNREADCOUNT, count(m.Z_PK), sum(m.ZISFROMME),
                   max(m.ZMESSAGEDATE), m.ZISFROMME, m.Z_PK
            FROM ZWACHATSESSION s
            JOIN ZWAMESSAGE m ON m.ZCHATSESSION = s.Z_PK AND m.ZMESSAGETYPE IN ({REAL})
            WHERE s.ZSESSIONTYPE IN ({kinds}) AND coalesce(s.ZREMOVED, 0) = 0
              AND s.ZCONTACTJID IS NOT NULL
            GROUP BY s.Z_PK
            """
        ).fetchall()

        # My reaction on each chat's last message. An emoji of mine is not the other
        # person's text, so this is read for excluded chats too.
        last_pks = [row[-1] for row in sessions]
        last_reaction = {}
        for start in range(0, len(last_pks), 500):
            batch = last_pks[start:start + 500]
            for pk, blob in wa.execute(
                f"SELECT ZMESSAGE, ZRECEIPTINFO FROM ZWAMESSAGEINFO WHERE ZRECEIPTINFO IS NOT NULL "
                f"AND ZMESSAGE IN ({','.join('?' * len(batch))})", batch,
            ):
                last_reaction[pk] = reactions.parse(blob)[0]

        labels = chatlist.labels()
        push = dict(wa.execute("SELECT ZJID, ZPUSHNAME FROM ZWAPROFILEPUSHNAME WHERE ZPUSHNAME <> ''"))
        guessed = dict(db.execute("SELECT chat_jid, name FROM guessed"))
        db.execute("DELETE FROM chats")
        db.execute("DELETE FROM calls")
        every = {}
        allowed = {}
        names = {}
        for pk, jid, name, kind, archived, unread, count, mine, last, last_me, last_pk in sessions:
            name = labels.get(jid, {}).get("name") or (name or "").strip() or "(isimsiz)"
            if chatlist.is_number(name):
                # Not in my contacts: add the name we use in the chat, else their own profile name.
                known = guessed.get(jid) or (push.get(jid) or "").strip()
                if known and not chatlist.is_number(known):
                    name = f"{name} ({known[:40]})"
            off = jid in excluded
            db.execute(
                "INSERT OR REPLACE INTO chats VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (jid, name, chatlist.KIND[kind], int(bool(archived)), int(off), max(unread or 0, 0),
                 count, mine or 0, last + APPLE_EPOCH, last_me, last_reaction.get(last_pk, "")),
            )
            every[pk] = jid
            if chatlist.KIND[kind] == "birebir":
                names[jid] = name
            if not off:
                allowed[pk] = jid

        # Excluding a chat later also removes what we had already stored for it.
        db.execute("DELETE FROM messages WHERE chat_jid NOT IN (SELECT jid FROM chats WHERE excluded = 0)")

        stored = 0
        pks = list(allowed)
        for start in range(0, len(pks), 500):
            batch = pks[start:start + 500]
            rows = wa.execute(
                f"""
                SELECT m.Z_PK, m.ZCHATSESSION, m.ZMESSAGEDATE, m.ZISFROMME, m.ZMESSAGETYPE,
                       m.ZTEXT, g.ZMEMBERJID, g.ZFIRSTNAME, i.ZTITLE, r.ZRECEIPTINFO
                FROM ZWAMESSAGE m
                LEFT JOIN ZWAMESSAGEINFO r ON r.ZMESSAGE = m.Z_PK
                LEFT JOIN ZWAGROUPMEMBER g ON g.Z_PK = m.ZGROUPMEMBER
                LEFT JOIN ZWAMEDIAITEM i ON i.Z_PK = m.ZMEDIAITEM
                WHERE m.ZMESSAGETYPE IN ({REAL}) AND m.ZCHATSESSION IN ({",".join("?" * len(batch))})
                """,
                batch,
            )
            for pk, session, ts, from_me, kind, text, member, first_name, title, receipt in rows:
                chat_jid = allowed[session]
                if from_me:
                    sender = "Ben"
                elif member:
                    sender = names.get(member) or (first_name or "").strip() or push.get(member) or "?"
                else:
                    sender = names.get(chat_jid, "?")
                # For media the caption lives in the media item's title.
                body = (text or "").strip() if kind in (0, 7) else (title or text or "").strip()
                label = PLACEHOLDER_EN.get(kind, "") if lang == "en" else PLACEHOLDER[kind]
                full = f"{label} {body}".strip() if label else body
                my_reaction, others = reactions.parse(receipt)
                db.execute(
                    "INSERT OR REPLACE INTO messages VALUES (?,?,?,?,?,?,?,?,?)",
                    (pk, chat_jid, ts + APPLE_EPOCH, from_me, sender, kind, full,
                     my_reaction, "".join(others)),
                )
                stored += 1

        # Calls. For chats that may be read they also become a line in the transcript.
        call_rows = wa.execute(
            f"""
            SELECT m.Z_PK, m.ZCHATSESSION, m.ZMESSAGEDATE, m.ZISFROMME, i.ZMETADATA
            FROM ZWAMESSAGE m LEFT JOIN ZWAMEDIAITEM i ON i.Z_PK = m.ZMEDIAITEM
            WHERE m.ZMESSAGETYPE = {calls.CALL_TYPE}
            """
        ).fetchall()
        for pk, session, ts, from_me, blob in call_rows:
            if session not in every:
                continue
            connected, seconds, video = calls.parse(blob)
            db.execute("INSERT INTO calls VALUES (?,?,?,?,?,?)",
                       (pk, every[session], ts + APPLE_EPOCH, from_me, int(connected), seconds))
            if session in allowed:
                db.execute(
                    "INSERT OR REPLACE INTO messages VALUES (?,?,?,?,?,?,?,?,?)",
                    (pk, allowed[session], ts + APPLE_EPOCH, from_me,
                     "Ben" if from_me else names.get(allowed[session], "?"), calls.CALL_TYPE,
                     calls.describe(bool(from_me), connected, seconds, video, lang), "", ""),
                )

        # Weekly numbers of one-to-one chats: who and when only, no text.
        now = time.time()
        numbers = weekly(wa.execute(
            f"""
            SELECT m.ZCHATSESSION, m.ZMESSAGEDATE + {APPLE_EPOCH}, m.ZISFROMME FROM ZWAMESSAGE m
            JOIN ZWACHATSESSION s ON s.Z_PK = m.ZCHATSESSION
            WHERE s.ZSESSIONTYPE = 0 AND coalesce(s.ZREMOVED, 0) = 0 AND m.ZMESSAGETYPE IN ({REAL})
            ORDER BY m.ZCHATSESSION, m.ZMESSAGEDATE
            """), now)
        db.execute("INSERT OR REPLACE INTO meta VALUES ('weekly', ?)", (json.dumps(numbers),))
        db.execute("INSERT OR REPLACE INTO meta VALUES ('refreshed_at', ?)", (str(now),))

        newest = db.execute("SELECT max(last_ts) FROM chats").fetchone()[0]
        db.execute("INSERT OR REPLACE INTO meta VALUES ('newest_ts', ?)", (str(newest or 0),))
        db.commit()
        total = db.execute("SELECT count(*) FROM messages").fetchone()[0]

    return {
        "chats": len(sessions),
        "excluded": sum(1 for row in sessions if row[1] in excluded),
        "stored": stored,
        "total": total,
        "newest_ts": newest,
    }
