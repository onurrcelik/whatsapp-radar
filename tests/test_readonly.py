"""Runs against a synthetic database: never touches the real WhatsApp files."""

import hashlib
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path


def groups(data: dict) -> dict:
    """How many people the page lists under each heading."""
    from collections import Counter
    from radar import page
    return dict(Counter(person["group"] for person in page.people(data)))


def digest(folder: Path) -> dict:
    return {
        p.name: (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
        for p in sorted(folder.iterdir())
    }


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.src = root / "source"
        self.data = root / "data"
        self.src.mkdir()
        os.environ["WA_RADAR_SOURCE"] = str(self.src)
        os.environ["WA_RADAR_DATA"] = str(self.data)

        self.alice = "900000001" + "@s.whatsapp.net"
        self.group = "900000002-1" + "@g.us"
        # Keep a second connection open so the -wal file survives, as with the live app.
        self.writer = sqlite3.connect(self.src / "ChatStorage.sqlite")
        self.writer.executescript(
            """
            PRAGMA journal_mode = WAL;
            CREATE TABLE ZWACHATSESSION (Z_PK INTEGER PRIMARY KEY, ZCONTACTJID TEXT,
                ZPARTNERNAME TEXT, ZSESSIONTYPE INT, ZARCHIVED INT, ZREMOVED INT,
                ZUNREADCOUNT INT DEFAULT 0);
            CREATE TABLE ZWAMESSAGE (Z_PK INTEGER PRIMARY KEY, ZCHATSESSION INT,
                ZMESSAGEDATE REAL, ZTEXT TEXT, ZISFROMME INT DEFAULT 0, ZMESSAGETYPE INT DEFAULT 0,
                ZGROUPMEMBER INT, ZMEDIAITEM INT);
            CREATE TABLE ZWAGROUPMEMBER (Z_PK INTEGER PRIMARY KEY, ZMEMBERJID TEXT, ZFIRSTNAME TEXT);
            CREATE TABLE ZWAMEDIAITEM (Z_PK INTEGER PRIMARY KEY, ZTITLE TEXT, ZMETADATA BLOB);
            CREATE TABLE ZWAPROFILEPUSHNAME (ZJID TEXT, ZPUSHNAME TEXT);
            CREATE TABLE ZWAMESSAGEINFO (Z_PK INTEGER PRIMARY KEY, ZMESSAGE INT, ZRECEIPTINFO BLOB);
            """
        )
        self.writer.executemany(
            "INSERT INTO ZWACHATSESSION VALUES (?,?,?,?,?,?,?)",
            [
                (1, self.alice, "Alice", 0, 0, 0, 0),
                (2, self.group, "Team `core`", 1, 1, 0, 0),
                (3, "status@broadcast", "Status", 3, 0, 0, 0),
                (4, "900000003" + "@s.whatsapp.net", "Empty", 0, 0, 0, 0),
            ],
        )
        self.writer.executemany(
            "INSERT INTO ZWAMESSAGE (ZCHATSESSION, ZMESSAGEDATE, ZTEXT) VALUES (?,?,?)",
            [(1, 700000000.0, "secret one"), (2, 800000000.0, "secret two"),
             (2, 800000001.0, "secret three"), (3, 1.0, "s")],
        )
        self.writer.commit()

    def tearDown(self):
        self.writer.close()
        self.tmp.cleanup()


class ReadOnlyTest(Fixture):
    def test_listing_leaves_source_untouched_and_no_copy_behind(self):
        from radar import chats

        before = digest(self.src)
        found = chats.list_chats()
        chats.write_chat_list(found)

        self.assertEqual(before, digest(self.src))
        self.assertEqual([c.jid for c in found], [self.group, self.alice])
        leftovers = [p.name for p in self.data.iterdir() if p.name.startswith("snap-")]
        self.assertEqual(leftovers, [])
        text = (self.data / "chats.md").read_text(encoding="utf-8")
        self.assertNotIn("secret", text)
        self.assertEqual(oct(self.data.stat().st_mode & 0o777), "0o700")

    def test_connection_rejects_writes(self):
        from radar.snapshot import snapshot

        with snapshot() as conn:
            with self.assertRaises(sqlite3.OperationalError):
                conn.execute("DELETE FROM ZWAMESSAGE")

    def test_ticks_survive_refresh_and_gate_needs_confirmation(self):
        from radar import chats

        chats.write_chat_list(chats.list_chats())
        with self.assertRaises(chats.NotConfirmed):
            chats.load_exclusions()

        path = self.data / "chats.md"
        lines = path.read_text(encoding="utf-8").splitlines()
        lines = [l.replace("- [ ]", "- [x]") if self.alice in l else l for l in lines]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")

        chats.write_chat_list(chats.list_chats())
        self.assertEqual(chats.marked_jids(), {self.alice})
        self.assertEqual(chats.confirm(), 1)
        self.assertEqual(chats.load_exclusions(), {self.alice})

    def test_schema_change_is_reported(self):
        from radar import chats
        from radar.snapshot import SourceError

        self.writer.execute("ALTER TABLE ZWACHATSESSION RENAME COLUMN ZPARTNERNAME TO ZNEWNAME")
        self.writer.commit()
        with self.assertRaises(SourceError):
            chats.list_chats()


class ReportFixture(Fixture):
    """Bob wrote last and waits; Carol went quiet; Alice is excluded."""

    def setUp(self):
        super().setUp()
        import time
        from radar.snapshot import APPLE_EPOCH
        self.now = time.time()
        self.bob = "900000004" + "@s.whatsapp.net"
        self.carol = "900000005" + "@s.whatsapp.net"
        day = 86400
        apple = self.now - APPLE_EPOCH
        w = self.writer
        w.execute("INSERT INTO ZWACHATSESSION VALUES (5,?,?,0,0,0,2)", (self.bob, "Bob <b>"))
        w.execute("INSERT INTO ZWACHATSESSION VALUES (6,?,?,0,0,0,0)", (self.carol, "Carol"))
        w.execute("INSERT INTO ZWAGROUPMEMBER VALUES (1,?,?)", (self.bob, "Bobby"))
        w.execute("INSERT INTO ZWAMEDIAITEM VALUES (1,'the caption',NULL)")
        rows = [
            # Alice (excluded): I wrote, she answered an hour ago.
            (1, apple - 2 * day, "hush mine", 1, 0, None, None),
            (1, apple - 3600, "hush hers", 0, 0, None, None),
            # Bob: I wrote, he sent two, the last a photo with a caption. A group event is ignored.
            (5, apple - 5 * day, "ping", 1, 0, None, None),
            (5, apple - 4 * day, "are you there", 0, 0, None, None),
            (5, apple - 3 * day, None, 0, 1, None, 1),
            (5, apple - 1 * day, "event", 1, 6, None, None),
            # Group message from Bob: sender resolved through the member row.
            (2, apple - 2 * day, "group hello", 0, 0, 1, None),
        ]
        # Carol: 40 messages both ways, last one 50 days ago, from me.
        rows += [(6, apple - (90 - i) * day, f"c{i}", i % 2, 0, None, None) for i in range(40)]
        w.executemany(
            "INSERT INTO ZWAMESSAGE (ZCHATSESSION, ZMESSAGEDATE, ZTEXT, ZISFROMME, ZMESSAGETYPE,"
            " ZGROUPMEMBER, ZMEDIAITEM) VALUES (?,?,?,?,?,?,?)", rows)
        w.commit()

    def _exclude_alice(self):
        from radar import chats
        chats.write_chat_list(chats.list_chats(), marked={self.alice})
        chats.confirm()


class ReportTest(ReportFixture):
    def test_ingest_refuses_before_confirmation(self):
        from radar import chats, store
        with self.assertRaises(chats.NotConfirmed):
            store.ingest()
        self.assertFalse((self.data / "radar.db").exists())

    def test_excluded_text_is_never_stored_and_report_is_right(self):
        from radar import report, store
        self._exclude_alice()
        before = digest(self.src)
        stats = store.ingest()
        self.assertEqual(before, digest(self.src))
        self.assertEqual(stats["excluded"], 1)

        raw = (self.data / "radar.db").read_bytes()
        self.assertNotIn(b"hush", raw)
        self.assertIn(b"are you there", raw)

        db = store.connect()
        self.assertEqual(db.execute("SELECT count(*) FROM messages WHERE chat_jid=?", (self.alice,)).fetchone()[0], 0)
        self.assertEqual(db.execute("SELECT sender FROM messages WHERE text='group hello'").fetchone()[0], "Bob <b>")
        self.assertEqual(db.execute("SELECT count(*) FROM messages WHERE type=6").fetchone()[0], 0)
        db.close()

        prompts = []
        def fake(prompt):
            prompts.append(prompt)
            return 'Tabii: {"durum": "cevap_bekliyor", "konu": "Buluşma <i>", "beklenen": "Cevap yaz", "oncelik": "yuksek"}'
        path, data = report.build(self.now, ask=fake)
        self.assertEqual(len(prompts), 1)                 # only Bob: Alice is excluded
        self.assertIn("are you there", prompts[0])
        self.assertNotIn("hush", prompts[0])
        self.assertEqual(report.build(self.now, ask=fake)[1]["llm_asked"], 0)   # cached
        waiting = {w["name"]: w for w in data["waiting"]}
        self.assertEqual(set(waiting), {"Alice", "Bob <b>"})
        self.assertTrue(waiting["Alice"]["excluded"])
        self.assertIsNone(waiting["Alice"]["quote"])
        self.assertEqual(waiting["Bob <b>"]["run"], 2)
        self.assertEqual(waiting["Bob <b>"]["quote"], "[fotoğraf] the caption")
        self.assertEqual(waiting["Bob <b>"]["unread"], 2)
        self.assertEqual([q["name"] for q in data["quiet"]], ["Carol"])
        self.assertTrue(data["quiet"][0]["last_from_me"])

        self.assertEqual(waiting["Bob <b>"]["state"], "cevap_bekliyor")
        from radar import page
        listed = {person["name"]: person for person in page.people(data)}
        self.assertEqual(listed["Bob <b>"]["group"], "open")
        self.assertEqual(listed["Bob <b>"]["topic"], "Buluşma <i>")
        self.assertIn(["öncelikli", "alert"], listed["Bob <b>"]["tags"])
        self.assertEqual([m["x"] for m in listed["Bob <b>"]["preview"]][-2:], ["are you there", "[fotoğraf] the caption"])
        self.assertEqual(listed["Alice"]["group"], "hidden")
        self.assertEqual(listed["Alice"]["preview"], [])
        self.assertEqual(listed["Carol"]["group"], "quiet")
        from radar import page
        html = page.render(data, self.now)
        self.assertIsNone(path)                                  # nothing is written to disk
        self.assertFalse((self.data / "reports").exists())
        self.assertNotIn("hush", html)
        self.assertIn("Bob \\u003cb>", html)       # chat text cannot open a tag or close the script
        self.assertNotIn("<b>", html)
        self.assertNotIn("<i>", html)

    def test_excluding_later_deletes_stored_text(self):
        from radar import chats, store
        chats.write_chat_list(chats.list_chats(), marked=set())
        chats.confirm()
        store.ingest()
        db = store.connect()
        self.assertEqual(db.execute("SELECT count(*) FROM messages WHERE chat_jid=?", (self.alice,)).fetchone()[0], 3)
        db.close()
        chats.write_chat_list(chats.list_chats(), marked={self.alice})
        store.ingest()
        db = store.connect()
        self.assertEqual(db.execute("SELECT count(*) FROM messages WHERE chat_jid=?", (self.alice,)).fetchone()[0], 0)
        db.close()


    def test_report_survives_model_failure(self):
        from radar import llm, report, store
        self._exclude_alice()
        store.ingest()
        def broken(_prompt):
            raise llm.LLMError("yok")
        path, data = report.build(self.now, ask=broken)
        self.assertEqual(data["llm_error"], "yok")
        self.assertIn('"llm_error": "yok"', __import__("radar.page").page.render(data, self.now))
        self.assertEqual(groups(data)["open"], 1)          # Bob is still listed, unjudged


def field(number: int, payload: bytes) -> bytes:
    """One length-delimited protobuf field (payloads here are under 128 bytes)."""
    return bytes([number << 3 | 2, len(payload)]) + payload


class ReactionTest(ReportFixture):
    def test_parse_forms(self):
        from radar import reactions
        heart = "❤️".encode()
        theirs = field(1, field(1, b"id") + field(2, b"someone") + field(3, heart))
        mine = field(1, field(1, b"id") + field(3, "👍".encode()))
        removed = field(1, field(1, b"id") + field(2, b"someone") + field(3, b""))
        mine_alt = field(2, field(1, b"id") + field(2, "🙏".encode()))
        self.assertEqual(reactions.parse(field(7, theirs + mine + removed)), ("👍", ["❤️"]))
        self.assertEqual(reactions.parse(field(7, mine_alt)), ("🙏", []))
        self.assertEqual(reactions.parse(field(2, b"\x08\x01")), ("", []))
        self.assertEqual(reactions.parse(b"\xff\xff\xff"), ("", []))
        self.assertEqual(reactions.parse(None), ("", []))

    def test_my_reaction_on_last_message_closes_the_chat(self):
        from radar import report, store
        thumbs = field(7, field(1, field(1, b"id") + field(3, "👍".encode())))
        for chat in (1, 5):   # Alice (excluded) and Bob: react to each one's last real message
            pk = self.writer.execute(
                "SELECT Z_PK FROM ZWAMESSAGE WHERE ZCHATSESSION=? AND ZMESSAGETYPE IN (0,1) "
                "ORDER BY ZMESSAGEDATE DESC LIMIT 1", (chat,)).fetchone()[0]
            self.writer.execute("INSERT INTO ZWAMESSAGEINFO (ZMESSAGE, ZRECEIPTINFO) VALUES (?,?)", (pk, thumbs))
        self.writer.commit()
        self._exclude_alice()
        store.ingest()
        prompts = []
        path, data = report.build(self.now, ask=lambda p: prompts.append(p) or "{}")
        self.assertEqual(prompts, [])                      # nobody left to ask about
        self.assertEqual({w["name"]: w["reacted"] for w in data["waiting"]}, {"Alice": "👍", "Bob <b>": "👍"})
        self.assertEqual(groups(data), {"closed": 1, "quiet": 1})   # Bob closed, Alice not listed
        self.assertIn("👍 tepki verdin", __import__("radar.page").page.render(data, self.now))


class ServerTest(ReportFixture):
    def setUp(self):
        super().setUp()
        import threading
        from radar import report, server, store
        self._exclude_alice()
        store.ingest()
        report.build(self.now, ask=lambda _p: '{"durum": "cevap_bekliyor", "konu": "x"}')
        self.httpd, self.url = server.make_server(port=0, use_llm=False)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        super().tearDown()

    def _post(self, action, body, header=True, host=None):
        import json, urllib.error, urllib.request
        req = urllib.request.Request(self.url + action, data=json.dumps(body).encode())
        if header:
            req.add_header("X-Radar", "1")
        if host:
            req.add_header("Host", host)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status
        except urllib.error.HTTPError as err:
            return err.code

    def _groups(self):
        import json, re, urllib.request
        html = urllib.request.urlopen(self.url, timeout=10).read().decode()
        self.assertNotIn("@s.whatsapp.net", html)            # ids are hashes, not numbers
        payload = json.loads(re.search(r"const D = (.*);\n", html).group(1))
        self.assertTrue(payload["live"])
        return {p["name"]: p for p in payload["people"]}

    def test_resolve_undo_and_new_message_reopens(self):
        from radar import server, store
        from radar.snapshot import APPLE_EPOCH
        people = self._groups()
        self.assertEqual(people["Bob <b>"]["group"], "open")
        bob, alice = people["Bob <b>"]["id"], people["Alice"]["id"]

        self.assertEqual(self._post("resolve", {"id": bob, "on": True}, header=False), 404)
        self.assertEqual(self._post("resolve", {"id": bob, "on": True}, host="evil.example"), 404)
        self.assertEqual(self._post("resolve", {"id": "nope", "on": True}), 404)
        self.assertEqual(self._groups()["Bob <b>"]["group"], "open")

        self.assertEqual(self._post("resolve", {"id": bob, "on": True}), 200)
        self.assertEqual(self._post("resolve", {"id": alice, "on": True}), 200)   # excluded chats too
        people = self._groups()
        self.assertEqual((people["Bob <b>"]["group"], people["Bob <b>"]["resolved"]), ("closed", True))
        self.assertEqual(people["Alice"]["group"], "closed")
        self.assertIn(["elle kapattın", "ok"], people["Bob <b>"]["tags"])

        self.assertEqual(self._post("resolve", {"id": alice, "on": False}), 200)
        self.assertEqual(self._groups()["Alice"]["group"], "hidden")

        # Bob writes again: the mark was for his earlier message, so he is back.
        self.writer.execute("INSERT INTO ZWAMESSAGE (ZCHATSESSION, ZMESSAGEDATE, ZTEXT, ZISFROMME) VALUES (5,?,?,0)",
                            (self.now - APPLE_EPOCH - 60, "one more thing"))
        self.writer.commit()
        self.assertEqual(self._post("refresh", {}), 200)
        self.assertEqual(self._groups()["Bob <b>"]["group"], "open")


    def _get(self, action):
        import json, urllib.request
        with urllib.request.urlopen(self.url + action, timeout=10) as r:
            return json.loads(r.read().decode())

    def test_choosing_chats_on_the_page_forgets_their_text_at_once(self):
        from radar import chats, store
        rows = self._get("chats")
        self.assertNotIn("whatsapp.net", str(rows))          # ids are hashes here too
        by_name = {r["name"]: r for r in rows}
        self.assertTrue(by_name["Alice"]["off"])
        self.assertFalse(by_name["Bob <b>"]["off"])
        bob_jid = next(c.jid for c in chats.list_chats() if c.name == "Bob <b>")
        with __import__("contextlib").closing(store.connect()) as db:
            self.assertGreater(db.execute("SELECT count(*) FROM messages WHERE chat_jid=?", (bob_jid,)).fetchone()[0], 0)

        off = [by_name["Alice"]["id"], by_name["Bob <b>"]["id"], "not-a-chat"]
        self.assertEqual(self._post("chats", {"off": off}, header=False), 404)
        self.assertEqual(self._post("chats", {"off": "all"}), 400)
        self.assertEqual(chats.load_exclusions(), {self.alice})
        self.assertEqual(self._post("chats", {"off": off}), 200)
        self.assertEqual(chats.load_exclusions(), {self.alice, bob_jid})
        with __import__("contextlib").closing(store.connect()) as db:     # gone before any refresh
            for table in ("messages", "analysis", "items"):
                self.assertEqual(db.execute(f"SELECT count(*) FROM {table} WHERE chat_jid=?", (bob_jid,)).fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT excluded FROM chats WHERE jid=?", (bob_jid,)).fetchone()[0], 1)
        self.assertEqual(self._groups()["Bob <b>"]["preview"], [])

    def test_settings_show_no_secret_and_keep_my_name(self):
        from radar import chats
        os.environ["AWS_BEARER_TOKEN_BEDROCK"] = "test-only-not-a-key"
        self.addCleanup(os.environ.pop, "AWS_BEARER_TOKEN_BEDROCK", None)
        found = self._get("settings")
        self.assertTrue(found["key"])
        self.assertNotIn("test-only", str(found))
        self.assertEqual(found["off"], 1)
        self.assertEqual(self._post("settings", {"name": " Deniz "}), 200)
        self.assertEqual(chats.my_name(), "Deniz")
        self.assertEqual(self._get("settings")["name"], "Deniz")

    def test_another_model_is_used_only_when_it_is_set_up(self):
        from unittest import mock
        from radar import chats, llm
        self.assertEqual(chats.ENGINES, llm.ENGINES)
        for name in ("AWS_BEARER_TOKEN_BEDROCK", "ANTHROPIC_API_KEY", "RADAR_ENGINE"):
            self.addCleanup(os.environ.pop, name, None)
        os.environ.pop("ANTHROPIC_API_KEY", None)
        missing = mock.Mock(returncode=1, stdout="")
        with mock.patch("radar.llm.subprocess.run", return_value=missing), mock.patch("radar.llm.claude_binary", side_effect=llm.LLMError("no")):
            found = self._get("settings")
            self.assertEqual(found["engine"], "gemma")
            self.assertEqual([e["ready"] for e in found["engines"]], [False, False, False, False])
            self.assertEqual(self._post("settings", {"engine": "claude"}), 409)      # no key: stays on Gemma
            self.assertEqual(chats.engine(), "gemma")
            os.environ["ANTHROPIC_API_KEY"] = "test-only-not-a-key"
            self.assertEqual(self._post("settings", {"engine": "nope"}), 200)       # unknown: ignored
            self.assertEqual(self._post("settings", {"engine": "claude"}), 200)
            found = self._get("settings")
        self.assertEqual((chats.engine(), found["engine"]), ("claude", "claude"))
        self.assertNotIn("test-only", str(found))
        sent = []
        def post(url, headers, body, read, who):
            sent.append((url, sorted(headers), body["model"]))
            return read({"content": [{"type": "text", "text": '{"durum": "kapanmis"}'}]})
        with mock.patch("radar.llm._post", side_effect=post):
            self.assertEqual(llm.asker(chats.engine())("merhaba"), '{"durum": "kapanmis"}')
        self.assertEqual(sent, [("https://api.anthropic.com/v1/messages", ["anthropic-version", "x-api-key"], llm.CLAUDE_MODEL)])

    def test_any_openai_compatible_service_can_write_the_summaries(self):
        from unittest import mock
        from radar import chats, llm
        self.addCleanup(os.environ.pop, "RADAR_LLM_KEY", None)
        os.environ["RADAR_LLM_KEY"] = "test-only-not-a-key"
        for bad in ("http://example.com/v1", "ftp://example.com", "https://user:pw@example.com/v1", "example.com"):
            self.assertEqual(self._post("settings", {"model": {"engine": "custom", "name": "m", "url": bad}}), 400, bad)
        self.assertEqual(self._post("settings", {"model": {"engine": "custom", "name": "bad name!", "url": "https://example.com/v1"}}), 400)
        self.assertEqual(self._post("settings", {"engine": "custom"}), 409)                   # nothing entered yet
        self.assertEqual(self._post("settings", {"model": {"engine": "custom", "name": "gpt-x", "url": "https://example.com/v1/"}}), 200)
        self.assertEqual(self._post("settings", {"engine": "custom"}), 200)
        found = self._get("settings")
        own = found["engines"][-1]
        self.assertEqual((found["engine"], own["model"], own["to"], own["local"], own["ready"]), ("custom", "gpt-x", "example.com", False, True))
        self.assertNotIn("test-only", str(found))
        sent = []
        def post(url, headers, body, read, who):
            sent.append((url, headers, body))
            return read({"choices": [{"message": {"content": "{}"}}]})
        with mock.patch("radar.llm._post", side_effect=post):
            llm.asker(chats.engine(), chats.models(), chats.custom_url())("merhaba")
        self.assertEqual(sent, [("https://example.com/v1/chat/completions", {"Authorization": "Bearer test-only-not-a-key"},
                                 {"model": "gpt-x", "messages": [{"role": "user", "content": "merhaba"}]})])
        # A model on this Mac: plain http is fine there, and it is marked as local.
        self.assertEqual(self._post("settings", {"model": {"engine": "custom", "name": "llama3", "url": "http://localhost:11434/v1"}}), 200)
        self.assertTrue(self._get("settings")["engines"][-1]["local"])
        # Another model name for a built-in service; '' goes back to the default. Emptying the one in use falls back to Gemma.
        self.assertEqual(self._post("settings", {"model": {"engine": "claude", "name": "claude-x"}}), 200)
        self.assertEqual(self._get("settings")["engines"][1]["model"], "claude-x")
        self.assertEqual(self._post("settings", {"model": {"engine": "claude", "name": ""}}), 200)
        self.assertEqual(self._get("settings")["engines"][1]["model"], llm.CLAUDE_MODEL)
        self.assertEqual(self._post("settings", {"model": {"engine": "custom", "name": "", "url": ""}}), 200)
        self.assertEqual(chats.engine(), "gemma")

    def test_claude_code_is_asked_without_tools_or_settings(self):
        import json
        from unittest import mock
        from radar import llm
        done = mock.Mock(returncode=0, stdout=json.dumps({"is_error": False, "result": '{"durum": "belirsiz"}'}))
        with mock.patch("radar.llm.subprocess.run", return_value=done) as run:
            self.assertEqual(llm.claude_code("x", "/bin/claude"), '{"durum": "belirsiz"}')
        args, kwargs = run.call_args
        command = args[0]
        self.assertEqual(command[command.index("--tools") + 1], "")
        self.assertEqual(command[command.index("--setting-sources") + 1], "")
        self.assertIn("--strict-mcp-config", command)
        self.assertIn("--no-session-persistence", command)
        self.assertNotIn("x", command)                         # the chat text goes in on stdin, not on the command line
        self.assertEqual(kwargs["input"], "x")
        self.assertNotIn("ANTHROPIC_API_KEY", kwargs["env"])
        failed = mock.Mock(returncode=1, stdout=json.dumps({"is_error": True, "result": "Not logged in"}))
        with mock.patch("radar.llm.subprocess.run", return_value=failed), self.assertRaises(llm.LLMError):
            llm.claude_code("x", "/bin/claude")


    def test_language_changes_the_page_and_asks_the_summaries_again(self):
        import json, re, urllib.request
        from radar import analyze, chats, report, store
        self.assertEqual(self._get("settings")["lang"], "tr")
        self.assertIn(["2 okunmamış", ""], self._groups()["Bob <b>"]["tags"])
        self.assertEqual(self._post("settings", {"lang": "xx"}), 200)          # unknown: ignored
        self.assertEqual(chats.language(), "tr")
        self.assertEqual(self._post("settings", {"lang": "en"}), 200)
        self.assertEqual((chats.language(), chats.my_name()), ("en", ""))
        with __import__("contextlib").closing(store.connect()) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM analysis").fetchone()[0], 0)
        seen = []
        def ask(prompt):
            seen.append(prompt)
            return '{"durum": "cevap_bekliyor", "konu": "x"}'
        report.build(self.now, ask=ask)
        self.assertTrue(seen and all(p.endswith(chats.ENGLISH_NOTE) for p in seen))
        html = urllib.request.urlopen(self.url, timeout=10).read().decode()
        payload = json.loads(re.search(r"const D = (.*);\n", html).group(1))
        self.assertEqual(payload["lang"], "en")
        bob = next(p for p in payload["people"] if p["name"] == "Bob <b>")
        self.assertIn(["2 unread", ""], bob["tags"])
        self.assertTrue(bob["age"].endswith("d"))


class ExtrasTest(ReportFixture):
    """Promises, plans, groups and the weekly numbers."""

    def test_weekly_counts_and_reply_time(self):
        from radar import store
        now = 1_800_000_000.0                      # a fixed moment
        day = 86400
        rows = [(1, now - 9 * day, 0), (1, now - 9 * day + 600, 1),      # asked, answered in 10 min
                (1, now - 9 * day + 700, 1),
                (2, now - 200 * day, 1),                                 # old chat, outside the window
                (2, now - 8 * day, 0), (2, now - 8 * day + 60, 0), (2, now - 8 * day + 1800, 1)]
        weeks = store.weekly(rows, now)
        self.assertEqual(len(weeks), store.WEEKS)
        self.assertEqual(sum(w["sent"] for w in weeks), 3)
        self.assertEqual(sum(w["recv"] for w in weeks), 3)
        self.assertEqual(sum(w["new"] for w in weeks), 1)                # chat 2 began long ago
        busy = max(weeks, key=lambda w: w["sent"])
        if busy["sent"] == 3:                                            # both days fell in one week
            self.assertEqual((busy["people"], busy["reply"]), (2, 20))   # median of 10 and 30 minutes

    def test_promise_plan_and_group_question(self):
        import json
        from radar import page, report, store
        from radar.snapshot import APPLE_EPOCH
        t = self.now - APPLE_EPOCH
        w = self.writer
        w.execute("INSERT INTO ZWACHATSESSION (Z_PK, ZCONTACTJID, ZPARTNERNAME, ZSESSIONTYPE) VALUES (20,?,?,0)",
                  ("5550020" + "@s.whatsapp" + ".net", "Paula"))
        w.execute("INSERT INTO ZWACHATSESSION (Z_PK, ZCONTACTJID, ZPARTNERNAME, ZSESSIONTYPE) VALUES (21,?,?,1)",
                  ("12036320" + "@g" + ".us", "Team"))
        w.executemany("INSERT INTO ZWAMESSAGE (ZCHATSESSION, ZMESSAGEDATE, ZTEXT, ZISFROMME) VALUES (?,?,?,?)", [
            (20, t - 5 * 86400, "can you send the deck?", 0), (20, t - 4 * 86400, "I will send it tomorrow", 1),
            (21, t - 3 * 86400, "hello team", 1), (21, t - 3600, "Onur, are you coming on Friday?", 0)])
        w.commit()
        self._exclude_alice()
        store.ingest()
        prompts = []

        def ask(prompt):
            prompts.append(prompt)
            if "grubunun" in prompt:
                return json.dumps({"bana_soruldu": "evet", "kim": "Dana", "ne": "Cuma gelip gelmeyeceğin", "konu": "Cuma"})
            if "Son mesajı ben yazdım" in prompt:
                return json.dumps({"durum": "kapanmis", "konu": "sunum", "soz": "Sunumu göndereceğini söyledin"})
            return json.dumps({"durum": "kapanmis", "konu": "x"})

        _path, data = report.build(self.now, ask=ask)
        self.assertEqual([m["name"] for m in data["mine"]], ["Paula"])
        self.assertEqual([g["name"] for g in data["groups"]], ["Team"])
        self.assertTrue(any("I will send it tomorrow" in p and "Son mesajı ben yazdım" in p for p in prompts))
        people = {p["name"]: p for p in page.people(data)}
        self.assertEqual((people["Paula"]["group"], people["Paula"]["promise"]), ("open", "Sunumu göndereceğini söyledin"))
        self.assertEqual((people["Team"]["group"], people["Team"]["todo"]), ("open", "Cuma gelip gelmeyeceğin"))
        self.assertIn(["grup", ""], people["Team"]["tags"])
        self.assertEqual(people["Team"]["preview"][-1].get("s"), "?")     # group lines carry the sender

        # Asked once: a second run sends nothing.
        prompts.clear()
        report.build(self.now, ask=ask)
        self.assertEqual(prompts, [])

        # Mail I sent settles Paula's promise; an unrelated mail is not even shown to the model.
        def fetch(_start):
            return ([{"id": "m1", "ts": self.now - 86400, "to": "Paula Smith <paula@example.com>",
                      "subject": "The deck", "snippet": "Attached."},
                     {"id": "m2", "ts": self.now - 86400, "to": "bob@example.com", "subject": "Lunch", "snippet": "ok"}],
                    [{"id": "e1", "ts": self.now + 86400, "created": self.now - 3600, "title": "Friday dinner",
                      "people": "Dana"}])

        def judge(prompt):
            prompts.append(prompt)
            return json.dumps({"halledildi": "evet", "kanit": "The deck e-postası"})

        prompts.clear()
        _path, data = report.build(self.now, ask=judge, fetch=fetch)
        self.assertEqual(len(prompts), 1)
        self.assertIn("paula@example.com", prompts[0])
        self.assertNotIn("Lunch", prompts[0])
        people = {p["name"]: p for p in page.people(data)}
        self.assertEqual((people["Paula"]["group"], people["Paula"]["auto"]), ("closed", {"promise": "The deck e-postası"}))
        prompts.clear()
        report.build(self.now, ask=judge, fetch=fetch)                   # the verdict is cached
        self.assertEqual(prompts, [])
        # An expired permission is remembered, so the page keeps warning until it is renewed.
        from radar import google

        def expired(_start):
            raise google.GoogleError(google.EXPIRED + "; yenile")
        _path, data = report.build(self.now, ask=judge, fetch=expired)
        self.assertTrue(data["google_expired"])
        self.assertIn('"google_expired": true', page.render(data, self.now, live=True))
        _path, data = report.build(self.now, ask=judge, fetch=fetch)     # a good run clears it
        self.assertFalse(data.get("google_expired"))

        # "No, still open" beats the proof.
        from contextlib import closing
        from radar import server
        with closing(store.connect()) as db:
            jids = {name: jid for jid, name in db.execute("SELECT jid, name FROM chats")}
        self.assertTrue(server.set_item(server.chat_id(jids["Paula"]), "promise", "open", ""))
        _path, data = report.build(self.now, ask=judge, fetch=fetch)
        self.assertEqual({p["name"]: p for p in page.people(data)}["Paula"]["group"], "open")
        self.assertTrue(server.set_item(server.chat_id(jids["Paula"]), "promise", "", ""))
        with closing(store.connect()) as db:
            db.execute("DELETE FROM mail"); db.execute("DELETE FROM evidence"); db.commit()

        # Marks on single things: "later" takes Paula off the list but keeps her on the strip.
        pid, tid = server.chat_id(jids["Paula"]), server.chat_id(jids["Team"])
        self.assertFalse(server.set_item(pid, "nope", "later", "x"))
        self.assertTrue(server.set_item(pid, "promise", "later", "Sunumu göndereceğini söyledin"))
        self.assertTrue(server.set_item(tid, "todo", "done", "Cuma"))
        _path, data = report.build(self.now, ask=ask)
        people = {p["name"]: p for p in page.people(data)}
        self.assertEqual((people["Paula"]["group"], people["Paula"]["items"]), ("later", {"promise": "later"}))
        self.assertEqual(people["Team"]["group"], "closed")
        self.assertEqual(people["Team"]["todo"], "Cuma gelip gelmeyeceğin")       # just ticked: still shown
        _path, later = report.build(self.now + 300, ask=ask)
        self.assertEqual({p["name"]: p for p in page.people(later)}["Team"]["todo"], "")   # minutes later: gone
        # Undo brings her back; a new group message drops the "done" mark.
        self.assertTrue(server.set_item(pid, "promise", "", ""))
        w.execute("INSERT INTO ZWAMESSAGE (ZCHATSESSION, ZMESSAGEDATE, ZTEXT, ZISFROMME) VALUES (21,?,?,0)",
                  (t - 60, "Onur?"))
        w.commit()
        store.ingest()
        _path, data = report.build(self.now, ask=ask)
        people = {p["name"]: p for p in page.people(data)}
        self.assertEqual((people["Paula"]["group"], people["Team"]["group"]), ("open", "open"))


class UnsavedNumberTest(ReportFixture):
    def test_number_gets_the_name_used_in_the_chat(self):
        import json
        from radar import page, report, store
        from radar.snapshot import APPLE_EPOCH
        t = self.now - APPLE_EPOCH
        self.writer.execute(
            "INSERT INTO ZWACHATSESSION (Z_PK, ZCONTACTJID, ZPARTNERNAME, ZSESSIONTYPE) VALUES (30,?,?,0)",
            ("905550000030" + "@s.whatsapp" + ".net", "+90 555 000 00 30"))
        self.writer.executemany(
            "INSERT INTO ZWAMESSAGE (ZCHATSESSION, ZMESSAGEDATE, ZTEXT, ZISFROMME) VALUES (30,?,?,?)",
            [(t - 7200, "Selam Ahmet", 1), (t - 3600, "Selam, yarın müsait misin?", 0)])
        self.writer.commit()
        self._exclude_alice()
        store.ingest()
        ask = lambda _p: json.dumps({"durum": "cevap_bekliyor", "konu": "x", "isim": "Ahmet"})  # noqa: E731
        _path, data = report.build(self.now, ask=ask)
        names = [p["name"] for p in page.people(data)]
        self.assertIn("+90 555 000 00 30 (Ahmet)", names)
        self.assertNotIn("Bob <b> (Ahmet)", names)                       # saved contacts keep their name
        store.ingest()                                                   # and it survives the next read
        _path, data = report.build(self.now, ask=ask)
        self.assertIn("+90 555 000 00 30 (Ahmet)", [p["name"] for p in page.people(data)])


class OwedTest(ReportFixture):
    def test_their_unkept_promise_is_listed_after_two_days(self):
        import json
        from radar import page, report, store
        from radar.snapshot import APPLE_EPOCH
        t = self.now - APPLE_EPOCH
        add = "INSERT INTO ZWACHATSESSION (Z_PK, ZCONTACTJID, ZPARTNERNAME, ZSESSIONTYPE) VALUES (?,?,?,0)"
        self.writer.execute(add, (40, "5550040" + "@s.whatsapp" + ".net", "Late Larry"))
        self.writer.execute(add, (41, "5550041" + "@s.whatsapp" + ".net", "Fresh Fran"))
        self.writer.executemany(
            "INSERT INTO ZWAMESSAGE (ZCHATSESSION, ZMESSAGEDATE, ZTEXT, ZISFROMME) VALUES (?,?,?,?)",
            [(40, t - 6 * 86400, "can you send the contract?", 1), (40, t - 5 * 86400, "sure, I will send it", 0),
             (41, t - 7200, "can you send the photos?", 1), (41, t - 3600, "will do tonight", 0)])
        self.writer.commit()
        self._exclude_alice()
        store.ingest()
        ask = lambda _p: json.dumps({"durum": "kapanmis", "konu": "x", "onlarin_sozu": "Göndereceğini söyledi"})  # noqa: E731
        _none, data = report.build(self.now, ask=ask)
        people = {p["name"]: p for p in page.people(data)}
        self.assertEqual((people["Late Larry"]["group"], people["Late Larry"]["owed"]), ("owed", "Göndereceğini söyledi"))
        self.assertIn(["sana söz verildi", ""], people["Late Larry"]["tags"])
        self.assertEqual((people["Fresh Fran"]["group"], people["Fresh Fran"]["owed"]), ("closed", ""))   # too early


class NameTest(ReportFixture):
    def test_my_name_is_kept_with_the_other_settings(self):
        from radar import chats
        self._exclude_alice()
        chats.set_my_name(" Deniz ")
        self.assertEqual(chats.my_name(), "Deniz")
        self.assertTrue(chats.is_confirmed())          # nothing else in the settings is lost


class LabelTest(ReportFixture):
    def test_label_renames_the_chat_and_tells_the_model_it_is_a_bot(self):
        from radar import chats, page, report, store
        chats.set_label(self.bob, name="Exposure botu", bot=True)
        self._exclude_alice()                      # confirming must not lose the label
        store.ingest()
        prompts = []
        _path, data = report.build(self.now, ask=lambda p: prompts.append(p) or '{"durum": "belirsiz"}')
        self.assertIn("otomatik bir bot hesabı", prompts[0])
        self.assertIn("Exposure botu", prompts[0])
        bot = [p for p in page.people(data) if p["name"] == "Exposure botu"][0]
        self.assertIn(["otomatik hesap", ""], bot["tags"])


class FollowUpTest(ReportFixture):
    """Bob's chat asks me to reach out to Carol Danvers; my chat with her is 'Carol'."""

    def _run(self, carol_name: str, wrote_days_ago: float | None, answer: str):
        from radar import report, store
        from radar.snapshot import APPLE_EPOCH
        self.writer.execute("UPDATE ZWACHATSESSION SET ZPARTNERNAME=? WHERE Z_PK=6", (carol_name,))
        if wrote_days_ago is not None:
            self.writer.execute(
                "INSERT INTO ZWAMESSAGE (ZCHATSESSION, ZMESSAGEDATE, ZTEXT, ZISFROMME) VALUES (6,?,?,1)",
                (self.now - APPLE_EPOCH - wrote_days_ago * 86400, "hi carol"))
        self.writer.commit()
        self._exclude_alice()
        store.ingest()
        _path, data = report.build(self.now, ask=lambda _p: answer)
        return {w["name"]: w for w in data["waiting"]}["Bob <b>"], data

    ASK = '{"durum": "cevap_bekliyor", "konu": "Eşleşme", "beklenen": "Carol ile iletişime geç", "ilgili_kisi": "Carol Danvers"}'

    def test_names(self):
        from radar import followup
        self.assertTrue(followup.same_person("Ali Kemal Demirci", "ali kemal demirci 🚀"))
        self.assertTrue(followup.same_person("Ali Kemal Demirci", "Ali Demirci"))
        self.assertTrue(followup.same_person("Işıl Güneş", "ISIL GUNES (Exposure)"))
        self.assertFalse(followup.same_person("Ali Kemal Demirci", "Ali"))
        self.assertFalse(followup.same_person("Ali Kemal Demirci", "Ali Kemal Yıldız"))
        self.assertFalse(followup.same_person("", "Ali Demirci"))

    def test_writing_to_that_person_afterwards_closes_the_request(self):
        bob, data = self._run("Carol Danvers ✨", 1, self.ASK)     # Bob asked 3 days ago; I wrote 1 day ago
        self.assertEqual(bob["followed_up"], "Carol Danvers ✨")
        self.assertEqual(groups(data).get("open"), None)
        from radar import page
        tags = [t for p in page.people(data) if p["name"] == "Bob <b>" for t in p["tags"]]
        self.assertIn(["sonrasında Carol Danvers ✨ ile yazıştın", "ok"], tags)

    def test_no_contact_since_keeps_it_open(self):
        bob, data = self._run("Carol Danvers", None, self.ASK)     # last wrote to her 50 days ago
        self.assertNotIn("followed_up", bob)
        self.assertEqual(groups(data)["open"], 1)

    def test_first_name_alone_is_not_enough(self):
        bob, _data = self._run("Carol", 1, self.ASK)
        self.assertNotIn("followed_up", bob)

    def test_find_chat_by_phone_and_refuses_to_guess(self):
        from radar import followup, store
        db = store.connect()
        number = "481112223" + "34"
        rows = [(number + "@s.whatsapp.net", "Nickname Only"), ("a@lid", "Ali Veli"), ("b@lid", "Ali Veli Jr")]
        for jid, name in rows:
            db.execute("INSERT INTO chats (jid, name, kind, last_ts) VALUES (?,?,'birebir',0)", (jid, name))
        self.assertEqual(followup.find_chat(db, "Someone Else", "+48 111 222 334", "x"), (rows[0][0], "Nickname Only"))
        self.assertIsNone(followup.find_chat(db, "Someone Else", "12345", "x"))        # too short to trust
        self.assertIsNone(followup.find_chat(db, "Ali Veli", "", "x"))                 # two candidates
        self.assertIsNone(followup.find_chat(db, "Nickname Only", "", rows[0][0]))     # never the asking chat
        db.close()


def varint_field(number: int, value: int) -> bytes:
    return bytes([number << 3, value])      # values under 128 only


def call_blob(outcome: int, seconds: int = 0) -> bytes:
    info = varint_field(1, 0) + varint_field(2, outcome) + varint_field(3, seconds)
    inner = field(1, info)
    return bytes([0xBA, 0x05, len(inner)]) + inner      # field 87, length-delimited


class CallTest(ReportFixture):
    def _add_call(self, chat: int, days_ago: float, from_me: int, outcome: int, seconds: int = 0):
        from radar.snapshot import APPLE_EPOCH
        w = self.writer
        media = w.execute("INSERT INTO ZWAMEDIAITEM (ZTITLE, ZMETADATA) VALUES (NULL, ?)",
                          (call_blob(outcome, seconds),)).lastrowid
        w.execute("INSERT INTO ZWAMESSAGE (ZCHATSESSION, ZMESSAGEDATE, ZISFROMME, ZMESSAGETYPE, ZMEDIAITEM)"
                  " VALUES (?,?,?,59,?)", (chat, self.now - APPLE_EPOCH - days_ago * 86400, from_me, media))
        w.commit()

    def _report(self):
        from radar import report, store
        self._exclude_alice()
        store.ingest()
        self.prompts = []
        _path, data = report.build(self.now, ask=lambda p: self.prompts.append(p) or '{"durum": "kapanmis"}')
        return {w["name"]: w for w in data["waiting"]}, groups(data)

    def test_parse(self):
        from radar import calls
        self.assertEqual(calls.parse(call_blob(0, 100)), (True, 100, False))
        self.assertEqual(calls.parse(call_blob(1)), (False, 0, False))
        self.assertEqual(calls.parse(call_blob(4)), (True, 0, False))     # picked up on the phone
        self.assertEqual(calls.parse(b"\x01\x02"), (False, 0, False))
        self.assertEqual(calls.parse(None), (False, 0, False))

    def test_calling_back_after_their_message_closes_the_chat(self):
        self._add_call(5, 2, from_me=1, outcome=0, seconds=120)    # Bob wrote 3 days ago; I called
        self._add_call(1, 0.01, from_me=1, outcome=1)              # Alice (excluded): I called, no answer
        waiting, listed = self._report()
        self.assertTrue(waiting["Bob <b>"]["called"])
        self.assertTrue(waiting["Alice"]["called"])
        self.assertEqual(self.prompts, [])                         # Gemma is not asked about them
        self.assertEqual(listed, {"closed": 1, "quiet": 1})

    def test_a_call_before_their_message_does_not_count(self):
        self._add_call(5, 4.5, from_me=1, outcome=0, seconds=60)   # before Bob's messages
        waiting, _listed = self._report()
        self.assertFalse(waiting["Bob <b>"]["called"])
        self.assertEqual(len(self.prompts), 1)
        self.assertIn("[sesli arama: ben aradım, konuştuk, 1 dk]", self.prompts[0])

    def test_missed_calls_are_ignored(self):
        self._add_call(6, 1, from_me=0, outcome=1)                 # Carol: I wrote last, then she rang
        self._add_call(5, 1, from_me=0, outcome=1)                 # Bob rang after his messages
        self._add_call(1, 0.01, from_me=0, outcome=1)              # Alice (excluded) rang too
        waiting, listed = self._report()
        self.assertNotIn("Carol", waiting)                         # a missed call alone lists nobody
        self.assertFalse(waiting["Bob <b>"]["called"])             # and does not close a chat either
        self.assertEqual(len(self.prompts), 1)
        self.assertEqual(listed, {"closed": 1, "hidden": 1, "quiet": 1})   # Bob per the fake model

    def test_excluded_chat_keeps_call_facts_but_no_text(self):
        from radar import store
        self._add_call(1, 0.01, from_me=0, outcome=1)
        self._exclude_alice()
        store.ingest()
        db = store.connect()
        self.assertEqual(db.execute("SELECT count(*) FROM calls WHERE chat_jid=?", (self.alice,)).fetchone()[0], 1)
        self.assertEqual(db.execute("SELECT count(*) FROM messages WHERE chat_jid=?", (self.alice,)).fetchone()[0], 0)
        db.close()


class PickerTest(Fixture):
    def _call(self, url, body=None, host=None):
        import json, urllib.error, urllib.request
        req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None)
        if host:
            req.add_header("Host", host)
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as err:
            return err.code, ""

    def test_picker_saves_confirms_and_rejects_strangers(self):
        import io, re, threading, time
        from contextlib import redirect_stdout
        from radar import chats, picker

        out = io.StringIO()
        def run():
            with redirect_stdout(out):
                picker.serve(open_browser=False)
        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        for _ in range(100):
            found = re.search(r"http://\S+", out.getvalue())
            if found:
                break
            time.sleep(0.05)
        url = found.group(0)
        base = url.rsplit("/", 2)[0]

        status, page = self._call(url)
        self.assertEqual(status, 200)
        self.assertIn("Alice", page)
        self.assertNotIn("secret", page)
        self.assertEqual(self._call(base + "/wrong-token/")[0], 404)
        self.assertEqual(self._call(url, host="evil.example")[0], 404)

        unknown = "111" + "@s.whatsapp.net"
        self.assertEqual(self._call(url + "save", {"excluded": [self.alice, unknown]})[0], 200)
        self.assertEqual(chats.marked_jids(), {self.alice})
        self.assertFalse(chats.is_confirmed())
        self.assertEqual(self._call(url + "confirm", {"excluded": [self.group]})[0], 200)
        thread.join(timeout=5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(chats.load_exclusions(), {self.group})


if __name__ == "__main__":
    unittest.main()
