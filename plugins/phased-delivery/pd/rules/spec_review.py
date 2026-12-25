import re
from collections import Counter

from pd.rules.citations import norm, section_text
from pd.rules.stage_checks import quote_messages

WORDS = "The user's words"
SECTION_ID_LETTERS = {"Outcomes": "O", "Decisions": "D"}
BULLET_AND_CONTINUATION = re.compile(r"^[-*+](?!\S).*(?:\n(?:[ \t].*)?)*", re.MULTILINE)
NON_BLANK_LINE = re.compile(r"^.*\S.*", re.MULTILINE)
MARK = r"\b( \((?:user|session), \d{4}-\d\d-\d\d\)\.)?"
DISPUTE = re.compile(r"^[ \t]+Dispute:(.*)$", re.MULTILINE)
QUOTED = re.compile(r'["“](.+)["”]')
QUOTE_FORM = "words copied exactly, 8 or more characters,"


def spec_items(text: str, rules: list[str]) -> tuple[list[dict], list[str]]:
    """(the spec's outcomes and decisions, one message per format fault); rules are the rule files' texts."""
    words = section_text(text, WORDS) or ""
    items = []
    faults = [] if words.strip() else [f"section `{WORDS}` is missing or empty"]
    for section in SECTION_ID_LETTERS:
        body = section_text(text, section)
        found, wrong = _section_items(section, body or "", [words, *rules])
        if body is None:
            faults.append(f"section `{section}` is missing")
        elif section == "Outcomes" and not found and not wrong:
            faults.append(f"section `{section}` has no item")
        items += found
        faults += wrong
        faults += [f"section `{section}` holds only items, each a top-level bullet with its further lines indented; "
                   f"{line[:60]!r} is neither"
                   for line in NON_BLANK_LINE.findall(BULLET_AND_CONTINUATION.sub("", body or ""))]
    ids = Counter(x["id"] for x in items)
    return items, faults + [f"{i}: {n} items have this id; give each its own" for i, n in ids.items() if n > 1]


def _section_items(section, body, sources):
    letter = SECTION_ID_LETTERS[section]
    items, faults = [], []
    for bullet in BULLET_AND_CONTINUATION.findall(body):
        item, dispute = _without_dispute(bullet)
        opening = re.match(rf"({letter}\d+){MARK}", item)
        label = opening[1] if opening else repr(item[:60])
        if not opening or not opening[2]:
            faults.append(f"{label}: an item of `{section}` opens with its id and its mark, `user` or `session` with the "
                          f"date, as in `- {letter}1 (user, 2026-12-25).`")
        if dispute is not None and not _is_quoted(dispute, sources):
            faults.append(f"{label}: its `Dispute:` line needs, in double quotes on that line, {QUOTE_FORM} from the "
                          f"section `{WORDS}` or a rule file")
        if opening:
            items.append({"id": label, "item": item, "dispute": dispute or ""})
    return items, faults


def _without_dispute(bullet):
    """(the item's text, the words its Dispute line quotes: None without the line, empty when it quotes none)."""
    line = DISPUTE.search(bullet)
    text = bullet[:line.start()] + bullet[line.end():] if line else bullet
    item = " ".join(text[1:].split())
    if not line:
        return item, None
    quoted = QUOTED.search(line[1])
    return item, quoted[1] if quoted else ""


def _is_quoted(quote, texts):
    return any(not quote_messages({"doc": "text", "quote": quote}, {"text": norm(t)}) for t in texts)


def _is_kept(item, entries):
    return any(e["verdict"] == "keep" and (e["id"], e["item"]) == (item["id"], item["item"]) for e in entries)


def _unsettled(items, entries):
    """Each item with no keep on its present text, with the entries of its id since that id's last keep."""
    found = []
    for item in items:
        if _is_kept(item, entries):
            continue
        own = [e for e in entries if e["id"] == item["id"]]
        start = max((i for i, e in enumerate(own, 1) if e["verdict"] == "keep"), default=0)
        found.append((item, own[start:]))
    return found


def items_to_judge(items: list[dict], entries: list[dict]) -> tuple[list[dict], list[dict]]:
    """(the items to send to the reviewer, each with its earlier verdict, the items the user settled)."""
    unsettled = _unsettled(items, entries)
    asked = [{**item, "earlier": {k: since[0][k] for k in ("verdict", "smaller", "reason")} if since else None}
             for item, since in unsettled if len(since) < 2]
    return asked, [item for item, since in unsettled if len(since) >= 2]


def verdict_problems(answer: list[dict], asked: list[dict], text: str, rules: list[str]) -> list[dict]:
    ids = [x["id"] for x in asked]
    counts = Counter(v["id"] for v in answer)
    sources = {"user_words": [section_text(text, WORDS) or ""], "rule": rules, "none": []}
    faults = ([(i, f"needs exactly one verdict, got {counts[i]}") for i in ids if counts[i] != 1]
              + [(i, "is not a listed item; give it no verdict") for i in counts if i not in ids]
              + [(v["id"], (f"a `keep` needs `source` `user_words` or `rule` and as `quote` {QUOTE_FORM} from that source; "
                            f"{v['quote']!r} was not found with source `{v['source']}`"))
                 for v in answer if v["verdict"] == "keep" and not _is_quoted(v["quote"], sources[v["source"]])]
              + [(v["id"], "a `smaller` needs the simpler version in `smaller`")
                 for v in answer if v["verdict"] == "smaller" and not v["smaller"].strip()])
    return [{"id": i, "msg": msg} for i, msg in faults]


def unsettled_detail(items: list[dict], entries: list[dict]) -> str | None:
    """The halt detail; None when every item is settled."""
    session, user = [], []
    for item, since in _unsettled(items, entries):
        last = since[-1]
        simpler = f": {last['smaller']}" if last["verdict"] == "smaller" else ""
        side = user if len(since) > 1 or last["verdict"] == "ask" else session
        side.append(f"- {item['id']} {last['verdict']}{simpler} (reason: {last['reason']})")
    lines = [*(["For the session:", *session] if session else []), *(["For the user:", *user] if user else [])]
    return "\n".join(lines) or None


def trimmed_items(entries: list[dict]) -> list[dict]:
    """The cut and smaller entries whose same item text got no later keep, oldest first."""
    return [e for i, e in enumerate(entries, 1) if e["verdict"] in ("cut", "smaller") and not _is_kept(e, entries[i:])]
