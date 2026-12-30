"""The report page: one screen, no page scroll.

Left: who is waiting. Middle: details of whoever the pointer is on, with the
last messages drawn as a chat. Right: quiet chats, the things I said I would
come back to, and the things others owe me. A second view
shows the numbers of the last weeks. Click pins a person; arrow keys move. All text is inserted with
textContent, so nothing from a chat can run as markup.
"""

import json
from datetime import datetime

PRIORITY = {"yuksek": 0, "orta": 1, "dusuk": 2}


def age(seconds: float) -> str:
    if seconds < 3600:
        return f"{max(int(seconds // 60), 1)} dk"
    if seconds < 86400:
        return f"{int(seconds // 3600)} sa"
    return f"{int(seconds // 86400)} gün"


def is_closed(w: dict) -> bool:
    """Nothing left for me to do: I reacted, I called, or Gemma says it ended."""
    return bool(w["reacted"] or w["called"] or w.get("followed_up") or w.get("resolved")) \
        or w.get("state") == "kapanmis"


def _mark(p: dict, kind: str) -> str:
    """My mark on one thing of a chat: 'done', 'later' or ''.

    Without a mark of mine, proof found in mail or calendar counts as done;
    my own 'open' ("no, still open") overrides that proof.
    """
    mine = (p.get("items") or {}).get(kind, "")
    if mine:
        return "" if mine == "open" else mine
    return "done" if kind in (p.get("auto") or {}) else ""


def _open(p: dict, *fields: str) -> bool:
    """Is any of these things there and not yet marked by me?"""
    return any(p.get(f) and not _mark(p, "todo" if f == "what" else f) for f in fields)


def _later(p: dict) -> bool:
    return "later" in (p.get("items") or {}).values()


def people(data: dict) -> list[dict]:
    """Everyone on the page, each with the group they are listed under."""
    out = []
    for w in data["waiting"]:
        closed = is_closed(w)
        if w["excluded"]:
            if closed and not w.get("resolved"):
                continue
            group = "closed" if closed else "hidden"
        elif not closed and not _mark(w, "todo"):
            group = "open"
        elif not w.get("resolved") and _open(w, "promise", "plan"):
            group = "open"         # nothing to answer, but my promise or a plan is still open
        elif not w.get("resolved") and _open(w, "owed"):
            group = "owed"         # they owe me something: listed under "Bana dönecekler"
        elif not w.get("resolved") and _later(w):
            group = "later"        # only on the strip at the top
        else:
            group = "closed"
        tags = []
        if w.get("promise"):
            tags.append(["söz verdin", ""])
        if w.get("owed"):
            tags.append(["sana söz verildi", ""])
        if w.get("plan"):
            tags.append(["plan havada", ""])
        if group == "open" and w.get("priority") == "yuksek":
            tags.append(["öncelikli", "alert"])
        if w.get("resolved"):
            tags.append(["elle kapattın", "ok"])
        if w.get("bot"):
            tags.append(["otomatik hesap", ""])
        if w.get("followed_up"):
            tags.append([f"sonrasında {w['followed_up']} ile yazıştın", "ok"])
        if w["called"]:
            tags.append(["sonrasında aradın", ""])
        if w["reacted"]:
            tags.append([f"{w['reacted']} tepki verdin", ""])
        if w["unread"]:
            tags.append([f"{w['unread']} okunmamış", ""])
        if w["important"]:
            tags.append(["sık yazıştığın", ""])
        out.append({
            "id": w.get("id", ""), "resolved": bool(w.get("resolved")),
            "group": group, "name": w["name"], "age": age(w["age"]), "sort": w["age"],
            "level": PRIORITY.get(w.get("priority"), 1),
            "tags": tags, "topic": w.get("topic") or "", "todo": w.get("todo") or "",
            "excluded": w["excluded"], "preview": w.get("preview") or [],
            "sub": f"{w['messages']} mesaj", "promise": w.get("promise") or "", "plan": w.get("plan") or "",
            "owed": w.get("owed") or "",
            "old": w.get("old_done") or [], "items": w.get("items") or {}, "auto": w.get("auto") or {},
        })
    for x in data.get("extra", []):
        out.append({
            "id": x.get("id", ""), "resolved": False, "group": "later", "name": x["name"], "age": age(x["age"]),
            "sort": x["age"], "level": 1, "tags": [], "topic": "", "todo": x.get("todo") or "",
            "excluded": False, "preview": x.get("preview") or [], "sub": f"{x['messages']} mesaj",
            "promise": x.get("promise") or "", "plan": x.get("plan") or "", "owed": x.get("owed") or "",
            "items": x.get("items") or {},
        })
    for m in data.get("mine", []):
        tags = [["elle kapattın", "ok"]] if m.get("resolved") else []
        tags += [[label, ""] for key, label in (("promise", "söz verdin"), ("plan", "plan havada"), ("owed", "sana söz verildi")) if m.get(key)]
        out.append({
            "id": m.get("id", ""), "resolved": bool(m.get("resolved")),
            "group": "closed" if m.get("resolved") else "open" if _open(m, "promise", "plan")
                     else "owed" if _open(m, "owed")
                     else "later" if _later(m) else "closed",
            "old": m.get("old_done") or [], "items": m.get("items") or {}, "auto": m.get("auto") or {}, "name": m["name"], "age": age(m["age"]),
            "sort": m["age"], "level": 1, "tags": tags + [["son yazan sen", ""]], "topic": m.get("topic") or "",
            "todo": "", "excluded": False, "preview": m.get("preview") or [], "sub": f"{m['messages']} mesaj",
            "promise": m.get("promise") or "", "plan": m.get("plan") or "", "owed": m.get("owed") or "",
        })
    for g in data.get("groups", []):
        tags = [["grup", ""]] + ([["elle kapattın", "ok"]] if g.get("resolved") else [])
        if g.get("who"):
            tags.append([f"soran: {g['who']}", ""])
        if g.get("unread"):
            tags.append([f"{g['unread']} okunmamış", ""])
        out.append({
            "id": g.get("id", ""), "resolved": bool(g.get("resolved")),
            "group": "closed" if g.get("resolved") else "open" if _open(g, "what")
                     else "later" if _later(g) else "closed",
            "old": g.get("old_done") or [], "items": g.get("items") or {}, "auto": g.get("auto") or {}, "name": g["name"], "age": age(g["age"]),
            "sort": g["age"], "level": 1, "is_group": True, "tags": tags, "topic": g.get("topic") or "", "todo": g.get("what") or "",
            "excluded": False, "preview": g.get("preview") or [], "sub": f"grup · {g['messages']} mesaj",
        })
    for q in data["quiet"]:
        out.append({
            "group": "quiet", "name": q["name"], "age": age(q["age"]), "sort": -q["messages"],
            "level": 1, "tags": [["son yazan sen" if q["last_from_me"] else "son yazan o", ""]],
            "topic": "", "todo": "", "excluded": q.get("excluded", False),
            "preview": q.get("preview") or [], "sub": f"{q['messages']} mesaj",
        })
    # Things I ticked a while ago are done with: their line and tag go away.
    gone = {"promise": "söz verdin", "plan": "plan havada", "owed": "sana söz verildi"}
    for p in out:
        for kind in p.pop("old", []):
            p[kind] = ""
            p["tags"] = [t for t in p["tags"] if t[0] != gone.get(kind)]
    open_first = {"open": 0, "quiet": 3, "closed": 4, "hidden": 5, "later": 6, "owed": 6}
    out.sort(key=lambda p: (open_first[p["group"]], p["level"] if p["group"] == "open" else 0, p["sort"]))
    return out


def render(data: dict, now: float, live: bool = False) -> str:
    """The page. `live` (served by server.py) turns on the buttons that need a server."""
    lag = now - data["newest_ts"]
    payload = {
        "people": people(data),
        "title": f"{datetime.fromtimestamp(now):%d.%m.%Y %H:%M}",
        "fresh": f"Veri {age(lag)} öncesine kadar güncel",
        "newest": age(lag),
        "stale": lag > 6 * 3600,
        "excluded": data["excluded"],
        "llm_error": data.get("llm_error") or "",
        "google_error": data.get("google_error") or "",
        "google_expired": bool(data.get("google_expired")),
        "live": live,
        "weekly": data.get("weekly") or [],
        "refreshed_ago": int(now - data.get("refreshed_at", now)),
    }
    # "<" is escaped so no chat text can close the <script> block.
    blob = json.dumps(payload, ensure_ascii=False).replace("<", "\\u003c")
    return TEMPLATE.replace("__DATA__", blob)


TEMPLATE = r"""<!doctype html>
<html lang="tr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>WhatsApp radar</title>
<style>
  :root { color-scheme: light dark;
    --bg:#f3f3f0; --card:#fff; --text:#1b1b19; --dim:#72726c; --line:#e3e3dd; --hover:#f0efe9;
    --active:#1b1b19; --active-text:#fff; --alert:#c2410c; --alert-bg:#fff1e6;
    --ok:#15803d; --mine:#dcf5d0; --theirs:#fff; --chat:#ece7df; --bar:#2a78d6; }
  @media (prefers-color-scheme: dark) { :root {
    --bg:#131312; --card:#1c1c1a; --text:#ecece7; --dim:#96968f; --line:#2f2f2b; --hover:#262623;
    --active:#ecece7; --active-text:#131312; --alert:#fb923c; --alert-bg:#3a2413;
    --ok:#4ade80; --mine:#1f4d3a; --theirs:#2a2a27; --chat:#161614; --bar:#3987e5; } }
  * { box-sizing:border-box; }
  html, body { height:100%; }
  body { margin:0; background:var(--bg); color:var(--text); overflow:hidden;
         font:14px/1.35 -apple-system, BlinkMacSystemFont, "Helvetica Neue", sans-serif;
         display:flex; flex-direction:column; }
  body > * { flex:none; } body > main { flex:1; }
  #banner { display:flex; align-items:center; gap:12px; margin:0 18px 8px; padding:8px 14px; border-radius:10px;
            background:var(--alert-bg); color:var(--alert); font-weight:600; }
  #banner[hidden] { display:none; }
  #banner span { flex:1; min-width:0; }
  .stack { min-height:0; min-width:0; display:grid; gap:12px; grid-template-rows:minmax(0, 1.3fr) minmax(0, 1fr) minmax(0, 1fr); }
  .stack.shut { grid-template-rows:auto minmax(0, 1fr) minmax(0, 1fr); }
  .stack.shut #other { display:none; } .stack.shut #fold { border-bottom:0; }
  #fold { width:100%; font:inherit; text-align:left; background:none; border-width:0 0 1px; cursor:pointer; color:inherit; }
  #fold::after { content:"▾"; margin-left:auto; color:var(--dim); font-size:15px; line-height:1; }
  .stack.shut #fold::after { content:"▸"; }
  #fold:hover h2 { color:var(--text); }
  .item { display:flex; align-items:flex-start; gap:8px; margin:1px 0 8px; } .item:last-child { margin-bottom:0; }
  .item .v { flex:1; min-width:0; margin:0; }
  .item.done .v { text-decoration:line-through; opacity:.55; font-weight:400; }
  .item .state { font-size:11px; font-weight:700; color:var(--alert); text-transform:uppercase; letter-spacing:.04em; }
  .mini { font:inherit; font-size:12px; font-weight:600; flex:none; border:1px solid var(--line); background:var(--card);
          color:var(--text); border-radius:7px; padding:2px 8px; cursor:pointer; white-space:nowrap; }
  .mini.ok { color:var(--ok); }
  .proof { font-size:12px; color:var(--ok); margin:-5px 0 8px; }
  header { display:grid; grid-template-columns:minmax(0, 1fr) auto minmax(0, 1fr); align-items:center; gap:14px;
           padding:10px 18px 8px; min-width:0; }
  .when { color:var(--dim); min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; padding-left:4px; }
  .stale { color:var(--alert); font-weight:600; }
  .tools { display:flex; justify-content:flex-end; align-items:center; gap:4px; min-width:0; }
  .stats { display:flex; gap:8px; flex:none; white-space:nowrap; margin-right:4px; }
  .seg { position:relative; display:grid; grid-auto-flow:column; grid-auto-columns:1fr; padding:3px;
         border:1px solid var(--line); border-radius:11px; background:var(--card); }
  .seg::before { content:""; position:absolute; top:3px; bottom:3px; left:3px; border-radius:8px; background:var(--hover);
                 width:calc((100% - 6px) / var(--n, 2)); transform:translateX(calc(var(--at, 0) * 100%));
                 transition:transform .24s cubic-bezier(.2, .7, .2, 1); }
  .seg button { position:relative; font:inherit; font-weight:600; border:0; background:none; color:var(--dim);
                padding:5px 16px; border-radius:8px; cursor:pointer; white-space:nowrap; transition:color .15s; }
  .seg button[aria-selected=true] { color:var(--text); }
  .icon { display:grid; place-items:center; width:32px; height:32px; padding:0; border:0; border-radius:9px;
          background:none; color:var(--dim); cursor:pointer; transition:background .15s, color .15s; }
  .icon:hover { background:var(--hover); color:var(--text); }
  .icon svg, .act svg { width:17px; height:17px; fill:none; stroke:currentColor; stroke-width:1.8;
                        stroke-linecap:round; stroke-linejoin:round; flex:none; }
  #refresh { display:inline-flex; align-items:center; gap:7px; margin-left:4px; }
  .icon[hidden], #refresh[hidden] { display:none; }
  .act, .mini, .tick { transition:transform .12s, background .15s, opacity .15s; }
  .act:active:not(:disabled), .mini:active, .tick:active, .icon:active { transform:scale(.96); }
  dialog { border:1px solid var(--line); border-radius:16px; background:var(--card); color:var(--text); padding:0;
           width:min(620px, calc(100vw - 32px)); max-height:min(780px, calc(100vh - 48px));
           box-shadow:0 24px 60px rgba(0, 0, 0, .35); overflow:hidden; }
  dialog[open] { display:flex; flex-direction:column; }
  dialog::backdrop { background:rgba(0, 0, 0, .45); backdrop-filter:blur(3px); }
  .dlg-head { padding:18px 56px 12px 20px; position:relative; flex:none; }
  .dlg-head h2 { margin:0; font-size:19px; }
  .dlg-head p { color:var(--dim); margin:6px 0 0; line-height:1.45; }
  .dlg-head .icon { position:absolute; top:12px; right:12px; }
  .dlg-body { padding:0 20px 8px; overflow:auto; min-height:0; flex:1; }
  .dlg-foot { display:flex; align-items:center; gap:10px; padding:12px 20px; border-top:1px solid var(--line); flex:none; }
  .dlg-foot .sum { flex:1; color:var(--dim); min-width:0; }
  .set { display:flex; align-items:center; gap:14px; padding:14px 0; border-top:1px solid var(--line); }
  .set:first-child { border-top:0; }
  .set .what { flex:1; min-width:0; } .set .what b { display:block; }
  .set .what span { color:var(--dim); font-size:12.5px; line-height:1.4; }
  .field { font:inherit; padding:7px 10px; border-radius:9px; border:1px solid var(--line); background:var(--bg);
           color:var(--text); min-width:0; }
  .field:focus-visible { outline:2px solid var(--ok); outline-offset:1px; }
  .led { width:8px; height:8px; border-radius:50%; background:var(--ok); display:inline-block; margin-right:7px; }
  .led.bad { background:var(--alert); } .led.none { background:var(--dim); opacity:.6; }
  .pickbar { display:flex; gap:8px; align-items:center; padding:0 20px 10px; flex:none; }
  .pickbar .field { flex:1; }
  .plist { overflow:auto; min-height:0; flex:1; padding:0 12px 8px; height:460px; }
  .prow { display:flex; align-items:center; gap:12px; padding:7px 8px; border-radius:10px; cursor:pointer; user-select:none; }
  .prow:hover { background:var(--hover); }
  .prow:focus-visible { outline:2px solid var(--ok); outline-offset:-2px; }
  .prow .who { flex:1; min-width:0; }
  .prow .name { display:block; font-weight:600; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; transition:color .18s; }
  .prow .meta { font-size:12px; color:var(--dim); }
  .prow .st { font-size:12px; color:var(--dim); flex:none; }
  .prow.off .name { color:var(--dim); }
  .sw { flex:none; width:34px; height:20px; border-radius:99px; background:var(--ok); position:relative; transition:background .18s; }
  .sw::after { content:""; position:absolute; top:2px; left:2px; width:16px; height:16px; border-radius:50%; background:#fff;
               transform:translateX(14px); transition:transform .18s cubic-bezier(.2, .7, .2, 1); box-shadow:0 1px 2px rgba(0, 0, 0, .3); }
  .prow.off .sw { background:var(--line); } .prow.off .sw::after { transform:none; }
  @media (prefers-reduced-motion: no-preference) {
    @keyframes rise { from { opacity:0; transform:translateY(8px); } }
    @keyframes fade { from { opacity:0; } }
    @keyframes pop { from { opacity:0; transform:translateY(10px) scale(.98); } }
    @keyframes spin { to { transform:rotate(360deg); } }
    body.intro section { animation:rise .45s cubic-bezier(.2, .7, .2, 1) both; animation-delay:calc(var(--s, 0) * 60ms); }
    body.intro .row { animation:rise .4s cubic-bezier(.2, .7, .2, 1) both; animation-delay:calc(120ms + var(--i, 0) * 22ms); }
    body.intro header { animation:fade .5s both; }
    #detail > * { animation:fade .16s both; }
    main.swap { animation:rise .28s cubic-bezier(.2, .7, .2, 1) both; }
    dialog[open] { animation:pop .22s cubic-bezier(.2, .7, .2, 1) both; }
    dialog[open]::backdrop { animation:fade .22s both; }
    .busy svg { animation:spin .8s linear infinite; }
    .bar i { transition:height .5s cubic-bezier(.2, .7, .2, 1); }
  }
  .stat { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:5px 12px;
          display:flex; align-items:baseline; gap:6px; }
  .stat b { font-size:17px; font-variant-numeric:tabular-nums; }
  .stat span { color:var(--dim); font-size:12px; }
  .stat.alert b { color:var(--alert); }
  main { min-height:0; display:grid; gap:12px; padding:4px 18px 16px;
         grid-template-columns:minmax(250px, 1fr) minmax(340px, 1.4fr) minmax(300px, 1.2fr); }
  section { min-height:0; background:var(--card); border:1px solid var(--line); border-radius:14px;
            display:flex; flex-direction:column; overflow:hidden; }
  .head { display:flex; align-items:center; gap:8px; padding:10px 12px 8px; border-bottom:1px solid var(--line); }
  .head h2 { font-size:13px; margin:0; text-transform:uppercase; letter-spacing:.04em; color:var(--dim); }
  .count { font-weight:700; color:var(--text); }
  .pill { margin-right:6px; padding:1px 6px; border-radius:99px; font-size:10.5px; font-weight:600;
          border:1px solid currentColor; opacity:.7; vertical-align:1px; }
  .list { min-height:0; overflow:auto; padding:6px; flex:1; }
  .list.two { display:grid; grid-template-columns:minmax(0, 1fr) minmax(0, 1fr); gap:0 6px; align-content:start; }
  .row { display:flex; align-items:center; gap:8px; height:30px; padding:0 8px; border-radius:8px;
         cursor:default; white-space:nowrap; min-width:0; }
  .row.tall { height:46px; }
  .row .who { flex:1; min-width:0; }
  .row .who .name, .row .who .line { display:block; overflow:hidden; text-overflow:ellipsis; }
  .row .line { font-size:12px; opacity:.65; }
  .row:hover { background:var(--hover); }
  .row.on { background:var(--active); color:var(--active-text); }
  .row.pinned::after { content:"●"; font-size:8px; opacity:.7; }
  .dot { width:8px; height:8px; border-radius:50%; flex:none; background:var(--line); }
  .dot.l0 { background:var(--alert); } .dot.l1 { background:var(--dim); opacity:.6; }
  .row .name { flex:1; min-width:0; overflow:hidden; text-overflow:ellipsis; font-weight:500; }
  .row .mark { flex:none; font-size:12px; }
  .row .age { flex:none; font-size:12px; opacity:.65; font-variant-numeric:tabular-nums; }
  .empty { color:var(--dim); padding:18px 10px; grid-column:1 / -1; }
  #detail { padding:0; }
  .dhead { padding:14px 16px 10px; border-bottom:1px solid var(--line); position:relative; }
  .act { font:inherit; font-weight:600; border-radius:9px; padding:7px 13px; cursor:pointer;
         border:1px solid var(--line); background:var(--card); color:var(--text); }
  .act.main { background:var(--ok); border-color:transparent; color:#fff; }
  .dhead .act { position:absolute; top:14px; right:14px; }
  .dhead .dname { padding-right:130px; }
  .act:disabled { opacity:.5; cursor:default; }
  .row .tick { flex:none; border:1px solid var(--line); background:var(--card); color:var(--ok);
               border-radius:7px; width:26px; height:24px; cursor:pointer; font-weight:700;
               visibility:hidden; padding:0; }
  .row:hover .tick, .row.on .tick { visibility:visible; }
  .b .from { display:block; font-size:11.5px; font-weight:600; color:var(--dim); margin-bottom:1px; }
  #weekly { display:grid; grid-template-columns:repeat(3, minmax(0, 1fr)); grid-auto-rows:minmax(0, 1fr); }
  #weekly[hidden], main[hidden] { display:none; }
  .card { padding:14px 16px 10px; }
  .card h3 { margin:0; font-size:13px; text-transform:uppercase; letter-spacing:.04em; color:var(--dim); }
  .card .big { font-size:30px; font-weight:700; font-variant-numeric:tabular-nums; margin-top:4px; }
  .card .cap { color:var(--dim); font-size:12.5px; min-height:18px; }
  .bars { flex:1; min-height:60px; display:flex; align-items:flex-end; gap:2px; margin-top:10px;
          border-bottom:1px solid var(--line); }
  .bar { flex:1; height:100%; display:flex; align-items:flex-end; }
  .bar i { display:block; width:100%; max-width:24px; margin:0 auto; background:var(--bar);
           border-radius:4px 4px 0 0; min-height:1px; }
  .bar.now i { opacity:.45; }
  .bar:hover i { background:var(--text); opacity:1; }
  .axis { display:flex; gap:2px; font-size:10.5px; color:var(--dim); margin-top:3px; }
  .axis span { flex:1; text-align:center; overflow:hidden; white-space:nowrap; }
  .notes { color:var(--dim); font-size:13px; line-height:1.5; }
  .notes b { color:var(--text); }
  .dname { font-size:18px; font-weight:700; overflow-wrap:anywhere; }
  .dsub { color:var(--dim); font-size:12.5px; margin-top:2px; }
  .tags { display:flex; flex-wrap:wrap; gap:5px; margin-top:8px; }
  .tag { font-size:12px; border:1px solid var(--line); border-radius:999px; padding:2px 9px; }
  .tag.ok { color:var(--ok); border-color:currentColor; font-weight:600; }
  .tag.alert { background:var(--alert-bg); border-color:transparent; color:var(--alert); font-weight:600; }
  .brief { padding:10px 16px; border-bottom:1px solid var(--line); }
  .brief .k { font-size:11px; text-transform:uppercase; letter-spacing:.05em; color:var(--dim); }
  .brief .v { margin:1px 0 8px; overflow-wrap:anywhere; } .brief .v:last-child { margin-bottom:0; }
  .brief .v.todo { font-weight:600; }
  .chat { flex:1; min-height:0; overflow:auto; background:var(--chat); padding:12px;
          display:flex; flex-direction:column; gap:5px; }
  .day { align-self:center; font-size:11px; color:var(--dim); background:var(--card);
         border-radius:8px; padding:2px 8px; margin:4px 0; }
  .b { max-width:82%; padding:6px 9px 5px; border-radius:10px; background:var(--theirs);
       align-self:flex-start; overflow-wrap:anywhere; white-space:pre-wrap;
       box-shadow:0 1px 0 rgba(0,0,0,.06); position:relative; }
  .b.me { background:var(--mine); align-self:flex-end; }
  .b.call { align-self:center; background:var(--card); color:var(--dim); font-size:12.5px; }
  .b time { font-size:10.5px; color:var(--dim); margin-left:8px; float:right; margin-top:4px; }
  .b .re { position:absolute; bottom:-9px; right:6px; font-size:12px; background:var(--card);
           border:1px solid var(--line); border-radius:999px; padding:0 4px; }
  .b.has-re { margin-bottom:8px; }
  .hint { color:var(--dim); padding:26px 18px; text-align:center; margin:auto; }
  @media (max-width: 900px) {
    html, body { height:auto; } body { display:block; overflow:auto; }
    header { display:flex; flex-wrap:wrap; } .stats { flex-wrap:wrap; } .tools { margin-left:auto; }
    main { display:flex; flex-direction:column; } .stack { display:flex; flex-direction:column; }
    #weekly { display:flex; flex-direction:column; } .card { min-height:220px; }
    .list { max-height:46vh; } #detail { height:80vh; } }
</style></head><body>
<header>
  <span class="when" id="when"></span>
  <div class="seg" id="views" role="tablist" aria-label="Görünüm">
    <button role="tab" data-view="board" aria-selected="true">Pano</button>
    <button role="tab" data-view="weekly" aria-selected="false">Haftalık</button>
  </div>
  <div class="tools">
    <div class="stats" id="stats"></div>
    <button class="icon" id="pick" title="Okunmayacak sohbetler" aria-label="Okunmayacak sohbetler" hidden>
      <svg viewBox="0 0 24 24"><path d="M3 3l18 18"/><path d="M10.6 5.2A9.8 9.8 0 0 1 12 5c5 0 8.5 4.2 9.5 7-.4 1.1-1.2 2.4-2.3 3.6M6.5 6.6C4.4 8 3 10.2 2.5 12c1 2.8 4.5 7 9.5 7 1.6 0 3-.4 4.3-1.1"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/></svg></button>
    <button class="icon" id="settings" title="Ayarlar" aria-label="Ayarlar" hidden>
      <svg viewBox="0 0 24 24"><path d="M4 7h8M18 7h2M4 17h2M12 17h8"/><circle cx="15" cy="7" r="2.5"/><circle cx="9" cy="17" r="2.5"/></svg></button>
    <button class="act" id="refresh" hidden>
      <svg viewBox="0 0 24 24"><path d="M20 11a8 8 0 1 0-2.3 6.3"/><path d="M20 4v7h-7"/></svg><span>Yenile</span></button>
  </div>
</header>
<dialog id="picker" aria-labelledby="picker-title">
  <div class="dlg-head"><h2 id="picker-title">Okunmayacak sohbetler</h2>
    <p>Kapattığın sohbetin mesajları hiç okunmaz, saklanmaz ve modele gönderilmez. Açık olanların son mesajları özet için Gemma'ya gider.</p>
    <button class="icon" data-close title="Kapat" aria-label="Kapat"><svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg></button></div>
  <div class="pickbar">
    <input class="field" id="pq" type="search" placeholder="Sohbet ara…" aria-label="Sohbet ara">
    <div class="seg" id="ptabs" style="--n:3" role="tablist" aria-label="Tür">
      <button role="tab" data-tab="people" aria-selected="true">Kişiler</button>
      <button role="tab" data-tab="groups" aria-selected="false">Gruplar</button>
      <button role="tab" data-tab="off" aria-selected="false">Okunmayanlar</button>
    </div>
  </div>
  <div class="plist" id="plist"></div>
  <div class="dlg-foot"><span class="sum" id="psum"></span>
    <button class="act" data-close>Vazgeç</button><button class="act main" id="psave" disabled>Kaydet</button></div>
</dialog>
<dialog id="prefs" aria-labelledby="prefs-title">
  <div class="dlg-head"><h2 id="prefs-title">Ayarlar</h2>
    <button class="icon" data-close title="Kapat" aria-label="Kapat"><svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg></button></div>
  <div class="dlg-body" id="prefs-body"></div>
</dialog>
<div id="banner" hidden><span>Google izninin süresi doldu: gönderdiğin mailler ve takvimin şu an dikkate alınmıyor.</span>
  <button class="act" id="google">Google iznini yenile</button></div>
<main id="weekly" hidden></main>
<main id="board">
  <section>
    <div class="head"><h2>Cevap bekleyenler</h2><span class="count" id="n-open"></span></div>
    <div class="list" id="open"></div>
  </section>
  <section id="detail"></section>
  <div class="stack">
    <section>
      <button class="head" id="fold" aria-expanded="false" aria-controls="other"><h2>Sessiz</h2><span class="count" id="n-quiet"></span></button>
      <div class="list two" id="other"></div>
    </section>
    <section>
      <div class="head"><h2>Döneceklerim</h2><span class="count" id="n-later"></span></div>
      <div class="list" id="later"></div>
    </section>
    <section>
      <div class="head"><h2>Bana dönecekler</h2><span class="count" id="n-owed"></span></div>
      <div class="list" id="owed"></div>
    </section>
  </div>
</main>
<script>
const D = __DATA__;
const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls;
                                 if (text != null) n.textContent = text; return n; };
const by = g => D.people.filter(p => p.group === g);
const WIDE = { open: 1 };   // rows that carry a second line
let current = null, pinned = false;

document.getElementById("when").textContent = "Son mesaj " + D.newest + " önce";
document.getElementById("when").title = D.title + " · " + D.fresh;
// The entrance plays when the page is opened, not when it redraws itself after a tick.
const INTRO = !sessionStorage.getItem("radar-sel");
if (INTRO) { document.body.classList.add("intro"); setTimeout(() => document.body.classList.remove("intro"), 1600); }
document.querySelectorAll("#board section").forEach((s, i) => s.style.setProperty("--s", i));
const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
function count(node, n) {   // a number that runs up to its value once
  if (!INTRO || calm || node.dataset.n === String(n) || n < 2) { node.textContent = n; node.dataset.n = n; return; }
  node.dataset.n = n; const t0 = performance.now();
  const step = t => { const k = Math.min(1, (t - t0) / 600); node.textContent = Math.round(n * (1 - Math.pow(1 - k, 3)));
                      if (k < 1 && node.dataset.n === String(n)) requestAnimationFrame(step); };
  requestAnimationFrame(step);
}
function pick(seg, button) {   // move a segmented control to one of its buttons
  [...seg.children].forEach((b, i) => { b.setAttribute("aria-selected", String(b === button)); if (b === button) seg.style.setProperty("--at", i); });
}
if (D.stale) document.getElementById("when").classList.add("stale");
function drawStats() {
  const stats = document.getElementById("stats"); stats.replaceChildren();
  // Only problems are shown here; the counts are on the lists themselves.
  if (D.llm_error) stats.prepend(el("div", "stat alert", "Gemma'ya ulaşılamadı"));
  if (D.google_error && !D.google_expired) { const g = el("div", "stat alert", "Google'a ulaşılamadı"); g.title = D.google_error; stats.prepend(g); }
}
const send = (action, body) => fetch(action, { method: "POST",
    headers: { "Content-Type": "application/json", "X-Radar": "1" }, body: JSON.stringify(body || {}) });
// Mark a chat handled by hand (or undo): it moves between the lists at once.
function resolve(p, on) {
  send("resolve", { id: p.id, on }).then(r => {
    if (!r.ok) { alert("Kaydedilemedi."); return; }
    p.resolved = on;
    if (on) { p.was = p.group; p.group = "closed"; p.tags = [["elle kapattın", "ok"], ...p.tags]; }
    else { p.group = p.was || (p.excluded ? "hidden" : "open"); p.was = null; p.tags = p.tags.filter(t => t[0] !== "elle kapattın"); }
    // Closed chats are not listed anywhere, so the one just closed stays in view
    // with its "Geri al" button until something else is picked.
    pinned = false; drawAll(); show(p);
  }).catch(() => alert("Sunucuya ulaşılamadı. Sayfayı yeniden aç."));
}
const canResolve = p => D.live && p.id && ["open", "hidden", "later", "owed"].includes(p.group);
// One thing inside a chat: done, "I will get back to it", or back to unmarked.
// The page is drawn again from the server, keeping who was selected.
function setItem(p, kind, status, text) {
  send("item", { id: p.id, kind, status, text }).then(r => {
    if (!r.ok) { alert("Kaydedilemedi."); return; }
    sessionStorage.setItem("radar-sel", p.id); location.reload();
  }).catch(() => alert("Sunucuya ulaşılamadı. Sayfayı yeniden aç."));
}
const ITEMS = [["todo", "Senden beklenen"], ["promise", "Verdiğin söz"], ["plan", "Havada kalan plan"], ["owed", "Sana verilen söz"]];
// The two fixed lists on the right: one row per thing, whatever list its chat is in.
function drawThings(id, wanted, emptyText) {
  const rows = [];
  D.people.forEach(p => ITEMS.forEach(([kind]) => {
    if (!p[kind] || !wanted(kind, (p.items || {})[kind] || "", p)) return;
    const r = el("div", "row tall"); r.tabIndex = 0; r.person = p;
    const who = el("span", "who"); who.append(el("span", "name", p.name), el("span", "line", p[kind]));
    r.append(who, el("span", "age", p.age));
    r.addEventListener("mouseenter", () => { if (!pinned) show(p); });
    r.addEventListener("click", () => { pinned = !(pinned && current === p); show(p); });
    rows.push(r);
  }));
  rows.forEach((r, i) => r.style.setProperty("--i", Math.min(i, 14) + 4));
  count(document.getElementById("n-" + id), rows.length);
  document.getElementById(id).replaceChildren(...(rows.length ? rows : [el("div", "empty", emptyText)]));
}
function drawLater() {
  drawThings("later", (kind, mark) => mark === "later", "Bir maddede \"Döneceğim\" dediğinde burada durur.");
  // What others said they would do and have not done; ticked ones leave the list.
  drawThings("owed", (kind, mark, p) => kind === "owed" && !mark && !p.resolved, "Sana söz verip dönmeyen kimse yok.");
}

function row(p) {
  const r = el("div", "row"); r.tabIndex = 0; r.person = p;
  if (p.group === "open") r.append(el("span", "dot l" + p.level));
  if (WIDE[p.group]) {
    r.classList.add("tall");
    const who = el("span", "who"), name = el("span", "name", p.name);
    if (p.is_group) name.prepend(el("span", "pill", "grup"));   // in front, so a long name cannot push it out
    who.append(name);
    who.append(el("span", "line", p.todo || p.promise || p.owed || p.plan || p.topic || ""));
    r.append(who);
  } else r.append(el("span", "name", p.name));
  r.append(el("span", "age", p.age));
  if (canResolve(p)) {
    const t = el("button", "tick", "✓"); t.title = "Hallettim";
    t.addEventListener("click", e => { e.stopPropagation(); resolve(p, true); });
    r.append(t);
  }
  r.addEventListener("mouseenter", () => { if (!pinned) show(p); });
  r.addEventListener("focus", () => { if (!pinned) show(p); });
  r.addEventListener("click", () => { pinned = !(pinned && current === p); show(p); });
  return r;
}
function fill(node, list, emptyText) {
  node.replaceChildren(...(list.length ? list.map((p, i) => { const r = row(p); r.style.setProperty("--i", Math.min(i, 18)); return r; })
                                       : [el("div", "empty", emptyText)]));
}
function drawTabs() {   // the quiet list, top of the right column
  const quiet = by("quiet");
  count(document.getElementById("n-quiet"), quiet.length);
  fill(document.getElementById("other"), quiet, "Sessizleşen kimse yok.");
}
// The quiet list stays folded until I ask for it; the choice survives a refresh of the page.
function fold(open) {
  document.querySelector(".stack").classList.toggle("shut", !open);
  document.getElementById("fold").setAttribute("aria-expanded", String(open));
  sessionStorage.setItem("radar-quiet", open ? "1" : "");
}
document.getElementById("fold").addEventListener("click", () => fold(document.querySelector(".stack").classList.contains("shut")));
fold(sessionStorage.getItem("radar-quiet") === "1");
function mark() {
  document.querySelectorAll(".row").forEach(r => {
    r.classList.toggle("on", r.person === current);
    r.classList.toggle("pinned", pinned && r.person === current);
  });
}
function show(p) {
  current = p; mark();
  const d = document.getElementById("detail"); d.replaceChildren();
  const head = el("div", "dhead");
  head.append(el("div", "dname", p.name));
  if (canResolve(p) || (D.live && p.resolved)) {
    const b = el("button", "act" + (p.resolved ? "" : " main"), p.resolved ? "Geri al" : "✓ Hallettim");
    b.addEventListener("click", () => resolve(p, !p.resolved));
    head.append(b);
  }
  head.append(el("div", "dsub", p.sub + " · " + (p.group === "quiet" ? "son yazışma " : "son hareket ") + p.age + " önce"));
  if (p.tags.length) { const t = el("div", "tags"); p.tags.forEach(([x, c]) => t.append(el("span", "tag " + c, x))); head.append(t); }
  d.append(head);
  if (p.topic || p.todo || p.promise || p.plan || p.owed) {
    const b = el("div", "brief");
    if (p.topic) b.append(el("div", "k", "Konu"), el("div", "v", p.topic));
    ITEMS.forEach(([kind, label]) => {
      const text = p[kind]; if (!text) return;
      const mine = (p.items || {})[kind] || "", proof = (p.auto || {})[kind] || "";
      const state = mine === "open" ? "" : mine || (proof ? "done" : "");
      const k = el("div", "k", label + " "); if (state === "later") k.append(el("span", "state", "· döneceğim"));
      const line = el("div", "item" + (state === "done" ? " done" : "")); line.append(el("div", "v todo", text));
      if (D.live && p.id && !p.excluded) {
        const btn = (label, cls, status) => { const x = el("button", "mini " + cls, label);
          x.addEventListener("click", () => setItem(p, kind, status, text)); line.append(x); };
        if (state !== "done") btn("✓ Hallettim", "ok", "done");
        if (!state) btn("↩ Döneceğim", "", "later");
        if (state) btn("Geri al", "", proof && !mine ? "open" : "");
      }
      b.append(k, line);
      if (proof && state === "done" && !mine) b.append(el("div", "proof", "Mail / takvimde bulundu: " + proof));
    });
    d.append(b);
  }
  if (p.excluded) { d.append(el("div", "hint", "Bu sohbet hariç listende; içeriği okunmuyor.")); return; }
  if (!p.preview.length) { d.append(el("div", "hint", "Gösterilecek mesaj yok.")); return; }
  const chat = el("div", "chat"); let day = "";
  p.preview.forEach(m => {
    if (m.d !== day) { day = m.d; chat.append(el("div", "day", m.d)); }
    const b = el("div", "b" + (m.call ? " call" : m.me ? " me" : "") + (m.r ? " has-re" : ""));
    if (m.s) b.append(el("span", "from", m.s));
    b.append(m.x);
    if (!m.call) b.append(el("time", "", m.t));
    if (m.r) b.append(el("span", "re", m.r));
    chat.append(b);
  });
  d.append(chat); chat.scrollTop = chat.scrollHeight;
}
function drawAll() {
  fill(document.getElementById("open"), by("open"), "Cevap bekleyen kimse yok. 🎉");
  count(document.getElementById("n-open"), by("open").length);
  drawTabs(); drawStats(); drawLater(); mark();
}
drawAll();
// Weekly view: one small chart per number, the running week drawn lighter.
const minutes = m => m == null ? "–" : m < 60 ? m + " dk" : m < 1440 ? (m / 60).toFixed(1).replace(".", ",") + " sa" : Math.round(m / 1440) + " gün";
function drawWeekly() {
  const root = document.getElementById("weekly"); root.replaceChildren();
  const W = D.weekly; if (!W.length) { root.append(el("div", "hint", "Henüz haftalık veri yok.")); return; }
  const done = W.slice(0, -1), last4 = done.slice(-4);
  const avg = key => { const v = last4.map(w => w[key]).filter(x => x != null); return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null; };
  [["people", "Yazdığın kişi", String], ["new", "Yeni kişi", String], ["sent", "Gönderdiğin mesaj", String],
   ["recv", "Aldığın mesaj", String], ["reply", "Ortanca cevap süren", minutes]].forEach(([key, title, fmt]) => {
    const card = el("section", "card"); card.append(el("h3", "", title));
    const big = el("div", "big"), cap = el("div", "cap"); card.append(big, cap);
    const rest = () => { const w = done[done.length - 1] || W[W.length - 1]; big.textContent = fmt(w[key]); cap.textContent = w.w + " haftası (son tamamlanan)"; };
    const max = Math.max(1, ...W.map(w => w[key] || 0));
    const bars = el("div", "bars"), axis = el("div", "axis");
    W.forEach((w, i) => {
      const bar = el("div", "bar" + (i === W.length - 1 ? " now" : "")), fill = el("i");
      fill.style.height = (100 * (w[key] || 0) / max) + "%"; bar.append(fill);
      bar.addEventListener("mouseenter", () => { big.textContent = fmt(w[key]); cap.textContent = w.w + " haftası" + (i === W.length - 1 ? " (sürüyor)" : ""); });
      bars.append(bar); axis.append(el("span", "", i % 2 ? "" : w.w));
    });
    bars.addEventListener("mouseleave", rest); rest();
    card.append(bars, axis); root.append(card);
  });
  const note = el("section", "card notes"); note.append(el("h3", "", "Okuma notu"));
  const p = el("p"), a = avg("people"), r = avg("reply"), lastDone = done[done.length - 1];
  if (lastDone && a != null) {
    p.append("Son tamamlanan haftada ", el("b", "", lastDone.people + " kişiye"), " yazdın; önceki dört haftanın ortalaması ",
             el("b", "", String(Math.round(a))), ". Ortanca cevap süren ", el("b", "", minutes(lastDone.reply)),
             r != null ? ", dört haftalık ortalama " + minutes(Math.round(r)) + "." : ".");
  }
  note.append(p, el("p", "", "Yalnızca birebir sohbetler sayılır; hariç listendekiler de dahildir (içerik değil, sayı ve saat). " +
    "Haftalar pazartesi başlar. Cevap süresi: karşı tarafın ilk mesajından senin sonraki mesajına kadar geçen süre. Açık renkli sütun süren hafta."));
  root.append(note);
}
drawWeekly();
const views = document.getElementById("views");
views.addEventListener("click", e => {
  const b = e.target.closest("button"); if (!b || b.getAttribute("aria-selected") === "true") return;
  pick(views, b);
  const weekly = document.getElementById("weekly"), board = document.getElementById("board"), on = b.dataset.view === "weekly";
  weekly.hidden = !on; board.hidden = on;
  const shown = on ? weekly : board; shown.classList.remove("swap"); void shown.offsetWidth; shown.classList.add("swap");
});
function renewGoogle(g) {
  const tab = window.open("about:blank");            // opened in the click, so it is not blocked
  send("google-login").then(r => r.ok ? r.json() : r.text().then(t => { throw new Error(t); })).then(j => {
    tab.location = j.url; g.disabled = true; g.textContent = "Google'da izin ver…";
    const poll = setInterval(() => send("google-state").then(r => r.json()).then(s => {
      if (!s.expired) { clearInterval(poll); location.reload(); } }).catch(() => {}), 3000);
  }).catch(e => { tab.close(); alert("Başlatılamadı: " + e.message); });
}
if (D.live && D.google_expired) {
  document.getElementById("banner").hidden = false;
  const g = document.getElementById("google");
  g.addEventListener("click", () => renewGoogle(g));
}
function refresh(quiet) {
  const btn = document.getElementById("refresh"), label = btn.querySelector("span");
  btn.disabled = true; btn.classList.add("busy"); label.textContent = "Yenileniyor…";
  send("refresh").then(r => r.ok ? location.reload() : r.text().then(t => { throw new Error(t); }))
    .catch(e => { btn.disabled = false; btn.classList.remove("busy"); label.textContent = "Yenile";
                  if (!quiet) alert("Yenilenemedi: " + e.message);
                  else document.getElementById("when").textContent += " · yenilenemedi"; });
}
// The "never read" list, chosen on the page. Nothing is saved until "Kaydet".
const PICK = { rows: [], tab: "people", q: "", dirty: false };
const plain = s => s.toLocaleLowerCase("tr-TR").normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/ı/g, "i");
const nf = new Intl.NumberFormat("tr-TR");
function pickSummary() {
  const off = PICK.rows.filter(c => c.off).length;
  document.getElementById("psum").textContent = off + " okunmuyor · " + (PICK.rows.length - off) + " okunabilir";
  document.getElementById("psave").disabled = !PICK.dirty;
}
function drawPicker() {
  const q = plain(PICK.q.trim()), list = document.getElementById("plist");
  const shown = PICK.rows.filter(c => (PICK.tab === "off" ? c.off : c.group === (PICK.tab === "groups")) && (!q || c.key.includes(q)));
  list.replaceChildren(...(shown.length ? shown.map(c => {
    const r = el("div", "prow" + (c.off ? " off" : "")); r.tabIndex = 0;
    r.setAttribute("role", "switch"); r.setAttribute("aria-checked", String(!c.off));
    const who = el("span", "who"), st = el("span", "st", c.off ? "Okunmaz" : "Okunabilir");
    who.append(el("span", "name", c.name), el("span", "meta", nf.format(c.messages) + " mesaj · son " + c.last + (c.archived ? " · arşivli" : "")));
    r.append(who, st, el("span", "sw"));
    const toggle = () => { c.off = !c.off; PICK.dirty = true; r.classList.toggle("off", c.off);
                           r.setAttribute("aria-checked", String(!c.off)); st.textContent = c.off ? "Okunmaz" : "Okunabilir"; pickSummary(); };
    r.addEventListener("click", toggle);
    r.addEventListener("keydown", e => { if (e.key === " " || e.key === "Enter") { e.preventDefault(); toggle(); } });
    return r;
  }) : [el("div", "empty", PICK.rows.length ? "Eşleşen sohbet yok." : "Sohbetler okunuyor…")]));
  list.scrollTop = 0; pickSummary();
}
function openPicker() {
  PICK.rows = []; PICK.dirty = false; PICK.q = ""; document.getElementById("pq").value = "";
  drawPicker(); document.getElementById("picker").showModal();
  fetch("chats").then(r => r.ok ? r.json() : r.text().then(t => { throw new Error(t); })).then(rows => {
    rows.forEach(c => c.key = plain(c.name)); PICK.rows = rows; drawPicker();
  }).catch(e => document.getElementById("plist").replaceChildren(el("div", "empty", "Sohbet listesi okunamadı. " + (e.message || ""))));
}
document.getElementById("pq").addEventListener("input", e => { PICK.q = e.target.value; drawPicker(); });
document.getElementById("ptabs").addEventListener("click", e => {
  const b = e.target.closest("button"); if (!b) return;
  pick(document.getElementById("ptabs"), b); PICK.tab = b.dataset.tab; drawPicker();
});
document.getElementById("psave").addEventListener("click", e => {
  e.target.disabled = true; e.target.textContent = "Kaydediliyor…";
  send("chats", { off: PICK.rows.filter(c => c.off).map(c => c.id) }).then(r => { if (!r.ok) throw new Error(); })
    .then(() => { document.getElementById("picker").close(); refresh(false); })   // read again with the new list
    .catch(() => { e.target.disabled = false; e.target.textContent = "Kaydet"; alert("Kaydedilemedi. Tekrar dene."); });
});
function openPrefs() {
  const body = document.getElementById("prefs-body"); body.replaceChildren(el("div", "empty", "Yükleniyor…"));
  document.getElementById("prefs").showModal();
  fetch("settings").then(r => r.ok ? r.json() : Promise.reject()).then(S => {
    const line = (title, text, ...right) => { const s = el("div", "set"), w = el("div", "what");
      w.append(el("b", "", title), text instanceof Node ? text : el("span", "", text)); s.append(w, ...right); return s; };
    const state = (cls, text) => { const s = el("span"); s.append(el("i", "led " + cls), text); return s; };
    const name = el("input", "field"); name.value = S.name; name.placeholder = "Adın"; name.maxLength = 60; name.style.width = "150px";
    const save = el("button", "act", "Kaydet");
    save.addEventListener("click", () => send("settings", { name: name.value }).then(r => { save.textContent = r.ok ? "Kaydedildi" : "Olmadı"; })
      .catch(() => { save.textContent = "Olmadı"; }));
    name.addEventListener("input", () => { save.textContent = "Kaydet"; });
    const choose = el("button", "act", "Sohbetleri seç");
    choose.addEventListener("click", () => { document.getElementById("prefs").close(); openPicker(); });
    const rows = [
      line("Özetleri kim yazıyor", state(S.key ? "" : "bad", "Gemma (" + S.model + ") · Amazon Bedrock " + S.region +
           (S.key ? " · anahtar Anahtar Zinciri'nde" : " · anahtar bulunamadı"))),
      line("Adın", "Gruplarda sana sorulan soruları bulmak için kullanılır.", name, save),
      line("Okunmayacak sohbetler", S.off + " sohbetin mesajları hiç okunmuyor.", choose),
    ];
    if (S.google === "expired") { const g = el("button", "act", "İzni yenile"); g.addEventListener("click", () => renewGoogle(g));
      rows.push(line("Gmail ve Takvim", state("bad", "İznin süresi doldu; mailler ve takvim şu an dikkate alınmıyor."), g)); }
    else rows.push(line("Gmail ve Takvim", S.google === "on" ? state("", "Bağlı, yalnızca okuma izniyle.")
                                                              : state("none", "Bağlı değil. Kurulum adımları README'de.")));
    rows.push(line("Otomatik yenileme", "Her sabah " + String(S.daily).padStart(2, "0") + ":00'da ve panoyu açtığında."));
    body.replaceChildren(...rows);
  }).catch(() => body.replaceChildren(el("div", "empty", "Ayarlar okunamadı.")));
}
document.querySelectorAll("dialog").forEach(d => {
  d.addEventListener("click", e => { if (e.target === d || e.target.closest("[data-close]")) d.close(); });   // outside, or a close button
});
if (D.live) {
  const btn = document.getElementById("refresh"); btn.hidden = false;
  btn.addEventListener("click", () => refresh(false));
  const p = document.getElementById("pick"), s = document.getElementById("settings");
  p.hidden = s.hidden = false; p.addEventListener("click", openPicker); s.addEventListener("click", openPrefs);
  // Opened with data older than a few minutes: refresh by itself, once.
  if (D.refreshed_ago > 180) refresh(true);
}
const kept = D.people.find(p => p.id && p.id === sessionStorage.getItem("radar-sel"));
sessionStorage.removeItem("radar-sel");
const first = kept || by("open")[0] || by("owed")[0] || D.people.find(p => p.group !== "quiet");
if (kept) { pinned = true; if (kept.group === "quiet") fold(true); }
if (first) show(first);
else document.getElementById("detail").append(el("div", "hint", "Bugün gösterilecek bir şey yok."));

document.addEventListener("keydown", e => {
  if (document.querySelector("dialog[open]")) return;   // keys belong to the open window
  if (e.key === "Escape") { pinned = false; mark(); return; }
  if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
  const rows = [...document.querySelectorAll(".row")]; if (!rows.length) return;
  let i = rows.findIndex(r => r.person === current);
  i = Math.max(0, Math.min(rows.length - 1, i + (e.key === "ArrowDown" ? 1 : -1)));
  e.preventDefault(); pinned = true; show(rows[i].person); rows[i].scrollIntoView({ block: "nearest" });
});
</script></body></html>
"""
