"""WhatsApp calls, which sit in a chat as messages of type 59.

Who called is the message's ZISFROMME. The rest is in the media item's
ZMETADATA, an undocumented protobuf. Observed (WhatsApp 26.49) under field 87,
sub-field 1: 1 = video call, 2 = outcome (0 connected, 1 not answered,
4 answered on another device, others = declined/failed), 3 = seconds.
The fields were checked against CallHistory.sqlite for the month it covers.
"""

from .reactions import _fields

CALL_TYPE = 59
ANSWERED_ELSEWHERE = 4


def parse(blob) -> tuple[bool, int, bool]:
    """(connected, seconds, video) for one call. Unreadable data counts as not connected."""
    if not blob:
        return False, 0, False
    try:
        outer = dict(_fields(bytes(blob)))[87]
        info = dict(_fields(dict(_fields(outer))[1]))
    except (KeyError, ValueError, IndexError, TypeError):
        return False, 0, False
    seconds = info.get(3) if isinstance(info.get(3), int) else 0
    connected = seconds > 0 or info.get(2) == ANSWERED_ELSEWHERE
    return connected, seconds, bool(info.get(1))


def describe(from_me: bool, connected: bool, seconds: int, video: bool, lang: str = "tr") -> str:
    """The line that stands for a call in a chat's transcript."""
    if lang == "en":
        kind = "video call" if video else "voice call"
        if connected:
            length = f", {max(round(seconds / 60), 1)} min" if seconds else ""
            return f"[{kind}: {'I called' if from_me else 'they called'}, we spoke{length}]"
        return f"[{kind}: I called, no answer]" if from_me else f"[missed {kind}: they called, I did not answer]"
    kind = "görüntülü arama" if video else "sesli arama"
    if connected:
        length = f", {max(round(seconds / 60), 1)} dk" if seconds else ""
        who = "ben aradım" if from_me else "o aradı"
        return f"[{kind}: {who}, konuştuk{length}]"
    return f"[{kind}: ben aradım, açmadı]" if from_me else f"[cevapsız {kind}: o aradı, açmadım]"
