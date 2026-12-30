"""Small public/validation split checks. No model or user log required."""
from collections import Counter
from datetime import datetime, timedelta, timezone

from general.modern import additions, clauses
from general.typing_test import samples
from general.validation import groups, snapshot


def check_public():
    assert list(clauses(["你好吗？我很好。", "加群号码是", "示例12345", "你好GitHub世界"])) == [
        "你好吗", "我很好"]
    table = {"ni": "你", "hc": "好", "ui": "是事", "ma": "吗"}
    items = [
        ("a", None, "你好"), ("b", None, "你好"), ("a", "uima", "是吗"),
        ("b", "uima", "事吗"), ("a", None, "好事"), ("b", None, "好吗"),
        ("b", None, "你在"), ("b", "ni", "你事"),
    ]
    counts = Counter()
    rows = list(additions(items, table, {"hcui"}, {"好吗"}, counts))
    assert rows == [("a", "nihc", "你好"), ("a", "uima", "是吗"), ("b", "uima", "事吗")]
    assert counts == {"a": 2, "b": 1}


def check_choices():
    since = datetime(2026, 1, 1, tzinfo=timezone.utc)

    def event(uid, signal, text, offset=0, query="wom"):
        pick = dict(keys="wom", query=query, text=text, left="今天", rank=2, top=["我们", "我妈"])
        return dict(id=uid, time=(since+timedelta(seconds=offset)).isoformat(), model="fixture",
                    action="space", signal=signal, picks=[pick])

    events = [event(0, "default", "我们", -1), event(1, "explicit", "我妈", -1),
              event(2, "explicit", "我妹"), event(2, "explicit", "我妹"),
              event(3, "segmented", "我妈"), event(4, "default", "我们"),
              event(5, "explicit", "我妹"), event(6, "explicit", "我妈", query="woma"),
              event(7, "explicit", "我妈", 1), dict(id=5, action="backspace")]
    rows = list(snapshot(samples(events), since, since))
    assert [r["id"] for r in rows] == [1, 2, 3, 4, 5, 6]
    assert not groups(rows)
    assert all("target" not in r for r in rows[3:])
    rows[0]["kind"] = "personal"
    rows[1]["kind"] = rows[2]["kind"] = "common"
    assert groups(rows) == {("daily", "common", "今天", "wom"): {"我妹", "我妈"}}


if __name__ == "__main__":
    check_public()
    check_choices()
    print("PASS public additions, held-out codes, active signals, periods, edits and multiple answers")
