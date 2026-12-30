"""The daily report: who is waiting for a reply, and who went quiet.

The lists come from our own database with plain SQL; Gemma then reads the
waiting chats (never the excluded ones) to say what each is about and whether
it really needs a reply. The page itself is in page.py and is drawn from the
database when opened; no report file is written.
"""

import json
import time
from contextlib import closing
from datetime import datetime

from . import analyze, evidence, followup, google, store
from . import chats as chatlist

WAITING_MAX_DAYS = 60      # older than this is "went quiet", not "waiting"
QUIET_AFTER_DAYS = 30
QUIET_MIN_MESSAGES = 30    # a chat this size counts as someone you really talk to
QUIET_MIN_EACH_SIDE = 5
IMPORTANT_MESSAGES = 100
PROMISE_MIN_DAYS = 1       # a promise made today is not late yet
PROMISE_MAX_DAYS = 30
OWED_MIN_DAYS = 2          # give people a couple of days before their promise counts as late
GROUP_MAX_DAYS = 14
DONE_SHOWN_SECONDS = 120   # a thing I ticked stays visible this long, in case it was a slip

def _shorten(text: str, limit: int = 160) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def collect(db, now: float) -> dict:
    """Pick the rows for both lists. Pure reads from our own database."""
    # Per chat: my last call that counts as an answer (I called, or we spoke).
    # Calls I missed are deliberately not tracked: I return those on my own.
    answered = dict(db.execute(
        "SELECT chat_jid, max(ts) FROM calls WHERE from_me = 1 OR connected = 1 GROUP BY chat_jid"
    ))

    waiting = []
    rows = db.execute(
        """
        SELECT jid, name, excluded, unread, messages, last_ts, last_from_me, last_my_reaction FROM chats
        WHERE kind = 'birebir' AND archived = 0 AND mine > 0
        """
    ).fetchall()
    for jid, name, excluded, unread, messages, last_ts, last_me, reacted in rows:
        if last_me or last_ts < now - WAITING_MAX_DAYS * 86400:
            continue                      # the last message is mine, or it is too old
        # Calling them after their last message counts as having answered it,
        # and so does reacting to it.
        called = answered.get(jid, 0) > last_ts
        reacted = reacted or ""
        quote, run = None, None
        if not excluded:
            # Their messages since my last one: how many, and the latest text.
            my_last = db.execute(
                "SELECT max(ts) FROM messages WHERE chat_jid = ? AND from_me = 1", (jid,)
            ).fetchone()[0] or 0
            run, quote = db.execute(
                "SELECT count(*), (SELECT text FROM messages WHERE chat_jid = ?1 AND type <> 59 "
                "ORDER BY ts DESC LIMIT 1) FROM messages WHERE chat_jid = ?1 AND ts > ?2 AND type <> 59",
                (jid, my_last),
            ).fetchone()
        waiting.append({
            "jid": jid, "name": name, "excluded": bool(excluded), "unread": unread, "messages": messages,
            "age": now - last_ts, "quote": quote, "run": run,
            "important": messages >= IMPORTANT_MESSAGES,
            "reacted": reacted, "called": called,
        })
    waiting.sort(key=lambda w: w["age"])

    # Chats where I wrote last: Gemma looks there for promises I made and plans left open.
    mine = [
        {"jid": jid, "name": name, "excluded": False, "messages": messages, "age": now - last_ts,
         "unread": 0, "important": messages >= IMPORTANT_MESSAGES, "reacted": "", "called": False}
        for jid, name, messages, last_ts in db.execute(
            "SELECT jid, name, messages, last_ts FROM chats WHERE kind = 'birebir' AND archived = 0 "
            "AND excluded = 0 AND last_from_me = 1 AND last_ts BETWEEN ? AND ? ORDER BY last_ts DESC",
            (now - PROMISE_MAX_DAYS * 86400, now - PROMISE_MIN_DAYS * 86400))
    ]
    # Groups I write in, where others wrote after me.
    groups = [
        {"jid": jid, "name": name, "excluded": False, "messages": messages, "age": now - last_ts, "unread": unread}
        for jid, name, messages, last_ts, unread in db.execute(
            "SELECT jid, name, messages, last_ts, unread FROM chats WHERE kind = 'grup' AND archived = 0 "
            "AND excluded = 0 AND last_from_me = 0 AND mine > 0 AND last_ts > ? ORDER BY last_ts DESC",
            (now - GROUP_MAX_DAYS * 86400,))
    ]

    quiet = [
        {"jid": jid, "name": name, "excluded": bool(excluded), "messages": messages,
         "age": now - last_ts, "last_from_me": bool(last_me)}
        for jid, name, excluded, messages, last_ts, last_me in db.execute(
            """
            SELECT jid, name, excluded, messages, last_ts, last_from_me FROM chats
            WHERE kind = 'birebir' AND archived = 0 AND messages >= ? AND mine >= ?
              AND messages - mine >= ? AND last_ts < ?
            ORDER BY messages DESC LIMIT 40
            """,
            (QUIET_MIN_MESSAGES, QUIET_MIN_EACH_SIDE, QUIET_MIN_EACH_SIDE,
             now - QUIET_AFTER_DAYS * 86400),
        )
    ]
    newest = float(db.execute("SELECT value FROM meta WHERE key = 'newest_ts'").fetchone()[0])
    excluded_count = db.execute("SELECT count(*) FROM chats WHERE excluded = 1").fetchone()[0]
    weekly = db.execute("SELECT value FROM meta WHERE key = 'weekly'").fetchone()
    refreshed = db.execute("SELECT value FROM meta WHERE key = 'refreshed_at'").fetchone()
    return {"waiting": waiting, "mine": mine, "groups": groups, "quiet": quiet, "newest_ts": newest,
            "lang": chatlist.language(), "excluded": excluded_count, "weekly": json.loads(weekly[0]) if weekly else [],
            "refreshed_at": float(refreshed[0]) if refreshed else newest}


PREVIEW_MESSAGES = 14


def preview(db, jid: str, group: bool = False) -> list[dict]:
    """The chat's last messages, oldest first, for the page to draw as a conversation."""
    rows = db.execute(
        "SELECT ts, from_me, type, text, my_reaction, reactions, sender FROM messages WHERE chat_jid = ? "
        "ORDER BY ts DESC, id DESC LIMIT ?", (jid, PREVIEW_MESSAGES),
    ).fetchall()
    out = []
    for ts, from_me, kind, text, my_reaction, others, sender in reversed(rows):
        when = datetime.fromtimestamp(ts)
        out.append({
            "d": f"{when:%d.%m.%Y}", "t": f"{when:%H:%M}", "me": bool(from_me),
            "call": kind == 59, "x": _shorten(text, 500),
            # A reaction sits on the other side's message: mine on theirs, theirs on mine.
            "r": (others if from_me else my_reaction) or "",
            **({"s": sender} if group and not from_me else {}),
        })
    return out


def apply_items(db, data: dict, now: float) -> None:
    """Put my per-item marks (done / later) on the people of the page.

    A 'later' item of a chat that is no longer listed still gets a row, in
    data["extra"], so that it stays visible until I deal with it.
    """
    listed = {p["jid"]: (p, "what" if p in data["groups"] else None)
              for p in data["waiting"] + data["mine"] + data["groups"]}
    data["extra"] = []
    for jid, kind, status, text, last_ts, at in db.execute(
            "SELECT chat_jid, kind, status, text, last_ts, at FROM items ORDER BY at").fetchall():
        chat = db.execute("SELECT name, messages, last_ts FROM chats WHERE jid = ? AND excluded = 0", (jid,)).fetchone()
        if not chat or (status != "later" and abs(chat[2] - last_ts) >= 1):
            db.execute("DELETE FROM items WHERE chat_jid = ? AND kind = ?", (jid, kind))   # a new message came
            continue
        if jid not in listed:
            if status != "later":
                continue
            person = {"jid": jid, "name": chat[0], "excluded": False, "messages": chat[1], "age": now - chat[2]}
            data["extra"].append(person)
            listed[jid] = (person, None)
        person, group_field = listed[jid]
        field = group_field if group_field and kind == "todo" else kind
        person.setdefault("items", {})[kind] = status
        if status == "done" and now - at > DONE_SHOWN_SECONDS:
            person.setdefault("old_done", []).append(kind)   # ticked a while ago: no longer shown
        if status == "later" and not person.get(field):
            person[field] = text
    db.commit()


def _never(_prompt: str) -> str:
    raise analyze.llm.LLMError("no model in this run")   # cached verdicts still apply


def _gemma():
    """Ask Gemma; the key is read only if something is really asked."""
    key = []

    def ask(prompt: str) -> str:
        if not key:
            key.append(analyze.llm.api_key())
        return analyze.llm.chat(prompt, key[0])
    return ask


def load(db, now: float, use_llm: bool = False, ask=None, fetch=None) -> dict:
    """Everything the page shows. With use_llm, Gemma is asked about chats that changed."""
    data = collect(db, now)
    bots = {jid for jid, label in chatlist.labels().items() if label.get("bot")}
    resolved = dict(db.execute("SELECT chat_jid, last_ts FROM resolved"))
    for w in data["waiting"] + data["mine"] + data["groups"]:
        w["bot"] = w["jid"] in bots
        # Marked handled by hand, and nothing new has arrived since.
        w["resolved"] = abs(resolved.get(w["jid"], -1) - (now - w["age"])) < 1
    data["llm_error"], data["llm_asked"] = None, 0
    if use_llm:
        readable = [(w["jid"], w["name"]) for w in data["waiting"]
                    if not (w["excluded"] or w["reacted"] or w["called"] or w["resolved"])]
        readable += [(m["jid"], m["name"]) for m in data["mine"] if not m["resolved"] and not m["bot"]]
        try:
            result = analyze.analyze_waiting(
                db, readable, now, ask=ask, bots=bots, mine={m["jid"] for m in data["mine"]},
                groups=[(g["jid"], g["name"]) for g in data["groups"] if not g["resolved"]],
                me=chatlist.my_name())
            data["llm_error"], data["llm_asked"] = result["error"], result["asked"]
        except analyze.llm.LLMError as err:
            data["llm_error"] = str(err)
    analyze.prepare(db)
    # Names Gemma just read for unsaved numbers go on the page right away.
    for p in data["waiting"] + data["mine"] + data["quiet"]:
        if chatlist.is_number(p["name"]):
            guess = db.execute("SELECT name FROM guessed WHERE chat_jid = ?", (p["jid"],)).fetchone()
            if guess:
                p["name"] = f"{p['name']} ({guess[0]})"
                db.execute("UPDATE chats SET name = ? WHERE jid = ?", (p["name"], p["jid"]))
    db.commit()
    current = "(SELECT id FROM messages WHERE chat_jid = ? ORDER BY ts DESC, id DESC LIMIT 1)"
    for g in data["groups"]:
        row = db.execute("SELECT asked, who, what, topic FROM group_analysis WHERE chat_jid = ? AND last_id = "
                         + current, (g["jid"], g["jid"])).fetchone()
        g["asked"], g["who"], g["what"], g["topic"] = row or (0, "", "", "")
    data["groups"] = [g for g in data["groups"] if g["asked"]]
    for m in data["mine"]:
        row = db.execute("SELECT topic, promise, plan, owed FROM analysis WHERE chat_jid = ? AND last_id = "
                         + current, (m["jid"], m["jid"])).fetchone()
        m["topic"], m["promise"], m["plan"], m["owed"] = row or ("", "", "", "")
        if m["age"] < OWED_MIN_DAYS * 86400:
            m["owed"] = ""
    data["mine"] = [m for m in data["mine"] if m["promise"] or m["plan"] or m["owed"]]
    for w in data["waiting"]:
        # Only an analysis of the chat's current last message counts.
        row = None if w["excluded"] else db.execute(
            "SELECT state, topic, todo, priority, person, phone, promise, plan, owed FROM analysis "
            "WHERE chat_jid = ? AND last_id = " + current, (w["jid"], w["jid"]),
        ).fetchone()
        if row:
            w["state"], w["topic"], w["todo"], w["priority"], person, phone, w["promise"], w["plan"], owed = row
            w["owed"] = owed if w["age"] >= OWED_MIN_DAYS * 86400 else ""
            w["person"] = person
            # Asked to contact someone else? See whether I since did, in my chat with them.
            if w["state"] != "kapanmis" and (person or phone):
                other = followup.find_chat(db, person, phone, w["jid"])
                if other and followup.contacted_after(db, other[0], now - w["age"]):
                    w["followed_up"] = other[1]
    apply_items(db, data, now)
    # Mail I sent and calendar events can settle a thing too.
    data["google"] = google.connected() if fetch is None else True
    if data["google"]:
        try:
            if use_llm:
                try:
                    evidence.sync(db, now, fetch)
                    db.execute("DELETE FROM meta WHERE key = 'google_error'")
                except google.GoogleError as err:
                    # Kept, so that the page still says so on later loads.
                    db.execute("INSERT OR REPLACE INTO meta VALUES ('google_error', ?)", (str(err),))
                db.commit()
            people = [p for p in data["waiting"] + data["mine"] + data["groups"]
                      if not p["excluded"] and not p.get("resolved")]
            data["llm_asked"] += evidence.check(db, people, now, (ask or _gemma()) if use_llm else _never)
        except (google.GoogleError, analyze.llm.LLMError) as err:
            data["google_error"] = str(err)
        kept = db.execute("SELECT value FROM meta WHERE key = 'google_error'").fetchone()
        if kept:
            data["google_error"] = kept[0]
            data["google_expired"] = kept[0].startswith(google.EXPIRED)
    for person in data["waiting"] + data["quiet"] + data["mine"] + data["extra"]:
        if not person["excluded"]:
            person["preview"] = preview(db, person["jid"])
    for g in data["groups"]:
        g["preview"] = preview(db, g["jid"], group=True)
    return data


def build(now: float | None = None, use_llm: bool = True, ask=None, fetch=None):
    """Refresh the analysis and return (None, data). Nothing is written to disk:
    the page is drawn from the database when it is opened."""
    now = now or time.time()
    with closing(store.connect()) as db:
        data = load(db, now, use_llm, ask, fetch)
    return None, data
