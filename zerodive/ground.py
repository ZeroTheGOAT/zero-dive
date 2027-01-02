"""Ties the user's words to what is really on the screen, whatever model is used.

Speech writes "six shot" for "Sixshot", and a model can pick the right button in the wrong row. Both can be checked here, on this PC, before
a click. Nothing in here clicks: it only finds candidates and doubts."""
from __future__ import annotations

import re
from difflib import SequenceMatcher

from .eyes import ACTIONABLE, Control, Scene, labels
from .instructions import POLITE
from .verification import unmarked

SURE = 0.86             # so alike that only the spelling differs: "motion shots" and "Motionshot"
CLEAR = 0.08            # and by so much better than the next one
SOUNDS = 0.6            # "brain" and "Brave": enough to ask about, never to act on

_KIND = r"(?:button|link|tab|tile|icon|option|checkbox|check box|menu|item|field|box)"
_CLICK = re.compile(r"^(?:left[- ]?)?(?:click|tap)(?: on)?(?: the)? (.+?)$", re.I)
_TAIL = re.compile(r"(?:[\s,]+(?:please|for me|now|right now))+$", re.I)
# Words that point at a thing without naming it: a model has to look at the screen for these.
_POINTS = re.compile(r"\b(?:it|this|that|these|those|here|there|one|ones|first|second|third|last|next to|left|right|top|bottom|above|below|under|beside|"
                     r"times?|twice|until|every|all|both|each|and|or|then|if|when)\b", re.I)
_COMMON = {"the", "and", "for", "with", "from", "this", "that", "into", "onto", "open", "click", "press", "show", "make", "please", "can", "you", "want", "need",
           "add", "put", "set", "get", "give", "tell", "what", "which", "where", "when", "how", "does", "are", "was", "has", "have", "one", "some", "all", "about", "its",
           "button", "link", "file", "page", "item", "list", "app", "window", "cart", "details", "share", "delete", "save", "play", "start", "choose", "select", "take", "find",
           "their", "there", "your", "mine", "now", "just", "only"}


def fold(text: str) -> str:
    """Only the letters and digits: "Six-shot" is "sixshot"."""
    return "".join(ch for ch in text.casefold() if ch.isalnum())


def alike(a: str, b: str) -> float:
    a, b = fold(a), fold(b)
    if not a or not b:
        return 0.0
    if re.findall(r"\d+", a) != re.findall(r"\d+", b):      # Level 1 and Level 2 are never the same thing
        return 0.0
    return 1.0 if a == b else SequenceMatcher(None, a, b).ratio()


def named(task: str) -> str:
    """What a request for one click names: "Click on the six shot button" names "six shot button". Empty for all other requests."""
    text = _TAIL.sub("", POLITE.sub("", task.strip().rstrip(".!? "))).strip()
    m = _CLICK.match(text)
    return "" if not m or re.search(r"[.,;!?]\s", m[1]) else m[1].strip(' "')


def _things(scene: Scene) -> list[Control]:
    return [c for c in scene.controls if c.role in ACTIONABLE and c.role != "document" and c.name]


def spelled(said: str, scene: Scene) -> Control | None:
    """The one control that has this name, give or take how speech is written. None when there is any doubt."""
    from .runner import Runner
    words = {said, re.sub(rf"\s+{_KIND}$", "", said, flags=re.I)}
    if len(fold(said)) < 3:
        return None
    ranked = sorted(((max(alike(w, c.name) for w in words), c) for c in _things(scene)), key=lambda x: -x[0])
    if not ranked or ranked[0][0] < SURE:
        return None
    best, name = ranked[0][0], fold(ranked[0][1].name)
    if best < 1 and _POINTS.search(said):        # "the first shot" is not a spelling of "First shots"
        return None
    if any(score > best - CLEAR and fold(c.name) != name and not (best == 1 and score < 1) for score, c in ranked[1:]):
        return None
    same = Runner._collapse([c for _, c in ranked if fold(c.name) == name])
    return same[0] if len(same) == 1 and same[0].enabled else None


def _words(text: str) -> set[str]:
    """Words that tell things apart, without their endings."""
    return {re.sub(r"(?:'s|s)$", "", w) for w in re.findall(r"[^\W_]{3,}|\d+", text.casefold()) if w not in _COMMON}


def likely(task: str, scene: Scene, most: int = 4) -> list[Control]:
    """The controls whose own name, or the words beside them, have words of the task. Best first."""
    beside, wanted = labels(scene.controls), _words(task)
    everything = {re.sub(r"s$", "", w) for w in re.findall(r"[^\W_]{3,}", task.casefold())}
    joined = fold(task)
    ranked = []
    for c in _things(scene):
        own = {re.sub(r"s$", "", w) for w in re.findall(r"[^\W_]{3,}", c.name.casefold())}
        row = _words(beside.get(c.id, ""))
        score = 2 * len(own & everything) / (len(own) or 1) + 2 * len(row & wanted)
        if len(fold(c.name)) > 4 and fold(c.name) in joined:         # "grid shot" has Gridshot
            score += 2
        if score:
            ranked.append((-score, c.id, c))
    return [c for score, _, c in sorted(ranked)[:most] if score <= 0.5 * min(ranked)[0]]


# Words that join others or tell a time. Beside them a word is no part of a name.
_LINKS = _COMMON | set("""are was were has have had will shall not but nor then than when while once soon before after until its his her their our your all any each every only just
also too now later again already about today tomorrow tonight yesterday monday tuesday wednesday thursday friday saturday sunday""".split())


# "The latest order" describes an entry, "the travel photos" names one
_DESCRIBES = re.compile(r"\w+(?:est|ed)|(?:fir|la|be|wor|mo|lea)st|next|previous|second|third|new|old|big|large|small|long|short|whole|entire|other|same|only|own|single|right|wrong|current|open|"
                        r"good|bad|free|full|empty|extra|main|few|two|three|four|five", re.I)
_ARTICLE = re.compile(r"\b(?:the|my|his|her|their|our|your|this|that|these|those|\w+['\u2019]s)\s+$", re.I)


def other_name(task: str, names: list[str]) -> tuple[str, str] | None:
    """The request says "travel photos", and this entry is called "Travel tips": ("travel photos", "Travel tips"). Entries that begin alike are
    easily mixed up, above all while the right one is not there yet. None when nothing speaks against the entry."""
    same = lambda a, b: a.removesuffix("s") == b.removesuffix("s")
    pairs = lambda text: [p for p in re.findall(r"(?=(?<![\w'\u2019-])([^\W\d_][\w-]{2,}) ([^\W\d_][\w-]{2,}))", unmarked(text)) if not {w.lower() for w in p} & _LINKS]
    there = [w.lower() for name in names for w in re.findall(r"[\w-]+", unmarked(name))]
    for one, two in pairs(task):
        if any(same(w, two.lower()) for w in there):
            named = one[0].isupper() and two[0].isupper() or not _DESCRIBES.fullmatch(one) and any(
                _ARTICLE.search(task[:m.start()]) for m in re.finditer(rf"(?<!\w){re.escape(one)} {re.escape(two)}(?!\w)", task))
            if not named or any(same(w, one.lower()) for w in there):
                continue                         # "Runah Lind" is not "Runa Lind", but "order" in "cancel order" can have any word before it
            hit = next((n for n in names for a, b in pairs(n) if same(b.lower(), two.lower())), "")
        else:
            hit = next((n for n in names for a, b in pairs(n) if same(a.lower(), one.lower())), "")
        if hit:
            return f"{one} {two}", hit
    return None


def names_it(what: str, name: str) -> bool:
    """All words of what was asked for are in this name."""
    words = lambda text: set(re.findall(r"\w+", text.lower()))
    return words(what) <= words(name)


_CODE = re.compile(r"(?<![\w.,:/-])([A-Za-z]{0,4})[-#]?(\d{1,7})(?![\w:/%]|[.,]\d)")


def other_code(task: str, names: list[str]) -> tuple[str, str] | None:
    """The request says "B12 Long hall", and this stands by "B14 · Long hall": ("B12 Long hall", "B14 · Long hall"). Same kind of number, same words, another entry."""
    def codes(text: str) -> list[tuple[str, str, str, str]]:
        out = []
        for m in _CODE.finditer(text):
            before = re.search(r"([^\W\d_]+)[\s#]*$", text[:m.start()])
            out.append((m[1].lower(), m[2].lstrip("0"), before[1].lower() if before else "", m[0]))
        return out
    wanted = codes(task := unmarked(task))
    names = [unmarked(n) for n in names]
    if not wanted or {c[:2] for c in wanted} & {c[:2] for n in names for c in codes(n)}:
        return None
    for name in names:
        for kind, _, before, _ in codes(name):
            for want in wanted:
                if want[0] != kind:
                    continue
                if not kind:                         # "room 12" and "Room 14", but not "2 seats" and "4 seats left"
                    if before and before == want[2] and before not in _LINKS:
                        return f"{before} {want[3]}", name
                    continue
                after = re.findall(r"[^\W_]+", task[task.index(want[3]) + len(want[3]):])[:4]
                if same := [w for w in after if _words(w) & _words(name)]:
                    return " ".join([want[3], *same]), name
    return None


def twin(task: str, scene: Scene, chosen: Control) -> Control | None:
    """The same button in the row that the task names, when the chosen one stands in a row that has nothing to do with it."""
    beside, wanted = labels(scene.controls), _words(task) - _words(chosen.name)
    if chosen.id not in beside or not wanted:
        return None
    fits = {c.id: len(wanted & _words(beside[c.id])) for c in scene.controls if c.id in beside and (c.role, c.name) == (chosen.role, chosen.name)}
    if fits.get(chosen.id) or not fits:
        return None
    best = max(fits.values())
    found = [n for n, score in fits.items() if score == best]
    return scene.by_id(found[0]) if best and len(found) == 1 else None


def unrelated(said: str, scene: Scene, chosen: Control) -> bool:
    """Neither the name of this control nor the words beside it have anything of what the user called it."""
    around = f"{chosen.name} {chosen.value} {labels(scene.controls).get(chosen.id, '')}"
    if alike(said, chosen.name) >= SOUNDS:
        return False
    return not any(alike(a, b) >= 0.75 for a in _words(said) or {said} for b in _words(around) or {around})


def sounds_like(said: str, names: list[str]) -> str:
    """The one name that may have been misheard as this, only to ask about it."""
    # Speech seldom gets the first sound wrong: "brain" is Brave sooner than Paint, although both share three letters with it.
    ranked = sorted(((alike(said, n) >= SOUNDS, alike(said, n) + 0.1 * (fold(n)[:1] == fold(said)[:1]), n)
                     for n in {fold(n): n for n in reversed(names) if n}.values()), reverse=True)
    ranked = [(score, n) for enough, score, n in ranked if enough]
    if not ranked or len(ranked) > 1 and ranked[1][0] == ranked[0][0]:
        return ""
    return ranked[0][1]


def close_names(said: str, names: list[str], most: int = 3) -> list[str]:
    """Names that are somewhat like it, or that are one of its words, best first: for "Word Sam", Word."""
    words = {fold(w) for w in said.split()}
    ranked = sorted(((max(alike(said, n), 0.9 if fold(n) in words else 0), n) for n in names), key=lambda x: (-x[0], x[1]))
    return [n for score, n in ranked if score >= SOUNDS][:most]
