"""The chat list and the exclusion list.

`chats.md` (outside the repo) lists every chat by name only. The user ticks the
chats that must not be read. Until the user confirms the list, no message text
may be read at all: `load_exclusions` refuses.
"""

import json
import os
import re
from dataclasses import dataclass
from datetime import datetime

from .paths import chat_list_path, settings_path
from .snapshot import APPLE_EPOCH, require_columns, snapshot

# ZSESSIONTYPE values worth listing. Status, broadcast lists and channels are skipped.
KIND = {0: "birebir", 1: "grup", 4: "grup"}

LINE = re.compile(r"^- \[( |x|X)\] .*`([^`]+)`\s*$")


@dataclass
class Chat:
    jid: str
    name: str
    kind: str
    archived: bool
    messages: int
    last: datetime | None


class NotConfirmed(RuntimeError):
    """The user has not confirmed the exclusion list yet."""


def list_chats() -> list[Chat]:
    """Names, counts and dates only. No message text is selected."""
    with snapshot() as conn:
        require_columns(
            conn,
            {
                "ZWACHATSESSION": {
                    "Z_PK", "ZCONTACTJID", "ZPARTNERNAME", "ZSESSIONTYPE", "ZARCHIVED", "ZREMOVED",
                },
                "ZWAMESSAGE": {"Z_PK", "ZCHATSESSION", "ZMESSAGEDATE"},
            },
        )
        rows = conn.execute(
            f"""
            SELECT s.ZCONTACTJID, s.ZPARTNERNAME, s.ZSESSIONTYPE, s.ZARCHIVED,
                   count(m.Z_PK), max(m.ZMESSAGEDATE)
            FROM ZWACHATSESSION s
            JOIN ZWAMESSAGE m ON m.ZCHATSESSION = s.Z_PK
            WHERE s.ZSESSIONTYPE IN ({",".join(str(k) for k in KIND)})
              AND coalesce(s.ZREMOVED, 0) = 0
              AND s.ZCONTACTJID IS NOT NULL
            GROUP BY s.Z_PK
            """
        ).fetchall()
    chats = [
        Chat(
            jid=jid,
            name=(name or "").replace("`", "'").replace("\n", " ").strip() or "(isimsiz)",
            kind=KIND[kind],
            archived=bool(archived),
            messages=count,
            last=datetime.fromtimestamp(last + APPLE_EPOCH) if last is not None else None,
        )
        for jid, name, kind, archived, count, last in rows
    ]
    chats.sort(key=lambda c: c.messages, reverse=True)
    return chats


def marked_jids() -> set[str]:
    """JIDs ticked in chats.md, whether or not the list is confirmed."""
    path = chat_list_path()
    if not path.exists():
        return set()
    marked = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        match = LINE.match(line)
        if match and match.group(1) != " ":
            marked.add(match.group(2))
    return marked


def write_chat_list(chats: list[Chat], marked: set[str] | None = None) -> None:
    """(Re)write chats.md. Keeps the ticks already in the file unless `marked` is given."""
    if marked is None:
        marked = marked_jids()
    out = [
        "# Sohbet listesi",
        "",
        "Okunmasını İSTEMEDİĞİN sohbetlerin kutusunu işaretle: `[ ]` yerine `[x]` yaz.",
        "İşaretlediklerinin mesaj metni hiç okunmaz ve hiçbir modele gönderilmez.",
        "İşaretlemediklerin okunur. Kolay yol: `python3 -m radar pick` (tarayıcıda seçim ekranı).",
        "",
        f"Güncellendi: {datetime.now():%Y-%m-%d %H:%M} · En çok yazışılan en üstte.",
    ]
    for kind, title in (("birebir", "Birebir sohbetler"), ("grup", "Gruplar")):
        group = [c for c in chats if c.kind == kind]
        out += ["", f"## {title} ({len(group)})", ""]
        for c in group:
            tick = "x" if c.jid in marked else " "
            last = f"{c.last:%Y-%m-%d}" if c.last else "?"
            extra = ", arşivli" if c.archived else ""
            out.append(f"- [{tick}] {c.name} · {c.messages} mesaj, son {last}{extra} · `{c.jid}`")
    path = chat_list_path()
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    path.chmod(0o600)


def _settings() -> dict:
    path = settings_path()
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def labels() -> dict[str, dict]:
    """My own notes about accounts, from settings.json: {jid: {"name": ..., "bot": true}}.

    "name" replaces the name WhatsApp shows (useful for unsaved numbers); "bot"
    marks an automated account, whose messages never need a reply in that chat.
    """
    return _settings().get("labels", {})


def set_label(jid: str, name: str | None = None, bot: bool | None = None) -> None:
    settings = _settings()
    label = settings.setdefault("labels", {}).setdefault(jid, {})
    if name is not None:
        label["name"] = name
    if bot is not None:
        label["bot"] = bot
    path = settings_path()
    path.write_text(json.dumps(settings, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    path.chmod(0o600)


def confirm() -> int:
    """Record that the user reviewed the list. Returns how many chats are excluded."""
    if not chat_list_path().exists():
        raise NotConfirmed("Önce sohbet listesini oluştur: python3 -m radar chats")
    settings = _settings()
    settings["exclusions_confirmed_at"] = datetime.now().isoformat(timespec="seconds")
    path = settings_path()
    path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    path.chmod(0o600)
    return len(marked_jids())


def is_confirmed() -> bool:
    return bool(_settings().get("exclusions_confirmed_at"))


def load_exclusions() -> set[str]:
    """The only gate to message text: every reader must call this first."""
    if not is_confirmed():
        raise NotConfirmed(
            "Hariç listesi henüz onaylanmadı; mesaj metni okunmaz. "
            "Listeyi gözden geçirip `python3 -m radar confirm` çalıştır."
        )
    return marked_jids()


def is_number(name: str) -> bool:
    """A chat shown by its phone number: someone not saved in my contacts."""
    # WhatsApp wraps numbers in invisible direction marks and odd spaces, so count instead of matching.
    name = name or ""
    return sum(c.isdigit() for c in name) >= 7 and not any(c.isalpha() for c in name)


LANGUAGES = ("tr", "en")
ENGINES = ("gemma", "claude", "claude-code", "custom")
MODEL_NAME = re.compile(r"[\w.:/@+-]{1,120}")

# Added to every prompt when summaries are wanted in English; Turkish needs no note.
ENGLISH_NOTE = ("\n\nIMPORTANT: write every free-text value of the JSON in English, whatever language the chat is in. "
                "Keep the JSON keys and the fixed values (cevap_bekliyor, kapanmis, belirsiz, yuksek, orta, dusuk, evet, hayir) "
                "exactly as given. Keep names as they are and address me as \"you\".")


def language() -> str:
    """The language of the page and of the summaries (settings.json "lang"): "tr" unless set to "en"."""
    lang = _settings().get("lang")
    return lang if lang in LANGUAGES else "tr"


def set_language(lang: str) -> None:
    if lang not in LANGUAGES:
        raise ValueError(lang)
    settings = _settings()
    settings["lang"] = lang
    path = settings_path()
    path.write_text(json.dumps(settings, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    path.chmod(0o600)


def engine() -> str:
    """Which model writes the summaries (settings.json "engine"): Gemma unless another one is chosen."""
    chosen = os.environ.get("RADAR_ENGINE") or _settings().get("engine")
    return chosen if chosen in ENGINES else "gemma"


def set_engine(name: str) -> None:
    if name not in ENGINES:
        raise ValueError(name)
    settings = _settings()
    settings["engine"] = name
    path = settings_path()
    path.write_text(json.dumps(settings, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    path.chmod(0o600)


def _put(key: str, value) -> None:
    settings = _settings()
    settings[key] = value
    path = settings_path()
    path.write_text(json.dumps(settings, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    path.chmod(0o600)


def models() -> dict[str, str]:
    """Model names I set on the board (settings.json "models"), by engine; the rest use their defaults."""
    found = _settings().get("models")
    return {k: str(v) for k, v in found.items() if k in ENGINES and v} if isinstance(found, dict) else {}


def set_model(engine: str, name: str) -> None:
    """Set an engine's model name; '' goes back to the default."""
    name = name.strip()
    if engine not in ENGINES or (name and not MODEL_NAME.fullmatch(name)):
        raise ValueError(name)
    chosen = models()
    chosen.pop(engine, None)
    if name:
        chosen[engine] = name
    _put("models", chosen)


def custom_url() -> str:
    """The address of the OpenAI-compatible service for the "custom" engine, '' if not set."""
    return str(_settings().get("model_url") or "")


def set_custom_url(url: str) -> None:
    _put("model_url", url)


def language_note() -> str:
    return ENGLISH_NOTE if language() == "en" else ""


def my_name() -> str:
    """How I am called in group chats (settings.json "me"), '' if not set."""
    return str(_settings().get("me") or "")


def set_my_name(name: str) -> None:
    settings = _settings()
    settings["me"] = name.strip()
    path = settings_path()
    path.write_text(json.dumps(settings, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    path.chmod(0o600)
