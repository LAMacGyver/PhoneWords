"""Phone number <-> word conversion. No GUI code and no third-party imports."""
from __future__ import annotations

import heapq
import re
import unicodedata
from dataclasses import dataclass
from itertools import islice, product
from pathlib import Path

KEYPAD = {
    "2": "ABC", "3": "DEF", "4": "GHI", "5": "JKL",
    "6": "MNO", "7": "PQRS", "8": "TUV", "9": "WXYZ",
}
LETTER_TO_DIGIT = {c: d for d, letters in KEYPAD.items() for c in letters}
MAX_DIGITS = 15  # E.164 maximum
ADDED_FREQ = 5.0  # words the user adds are treated as this common


class InputError(ValueError):
    """The user's input can't be converted; the message is safe to display."""


def clean_word(text: str) -> str:
    """Upper-case letters and digits only, without accents or punctuation."""
    text = unicodedata.normalize("NFKD", text).upper()
    return "".join(c for c in text if c.isascii() and c.isalnum())


class Dictionary:
    """Word list indexed by keypad digits, e.g. "4663" -> home, good, gone..."""

    def __init__(self) -> None:
        self.words: dict[str, float] = {}  # word -> frequency, 0 (rare) to 8
        self.index: dict[str, list[str]] = {}
        self._partials: tuple[dict[str, list[str]], dict[str, str]] | None = None
        self._before_added: dict[str, float | None] = {}
        self._blocked: frozenset[str] = frozenset()
        self._blocked_starts: tuple[str, ...] = ()

    @classmethod
    def load(cls, path: Path) -> "Dictionary":
        """Read one word per line, with an optional tab-separated frequency."""
        d = cls()
        with open(path, encoding="utf-8") as f:
            for line in f:
                word, _, freq = line.strip().partition("\t")
                d._insert(word.upper(), float(freq or 0))
        return d

    def _insert(self, word: str, freq: float) -> None:
        if word not in self.words:
            self.index.setdefault(to_digits(word), []).append(word)
        self.words[word] = freq

    def set_added(self, words: list[str]) -> int:
        """Replace the user's own words. Returns how many were usable.

        They count as common, so names and brands aren't buried or filtered.
        """
        for word, freq in self._before_added.items():
            if freq is None:
                del self.words[word]
                self.index[to_digits(word)].remove(word)
            else:
                self.words[word] = freq
        self._before_added = {}
        for word in map(clean_word, words):
            if word.isalpha() and word not in self._before_added:
                self._before_added[word] = self.words.get(word)
                self._insert(word, max(ADDED_FREQ, self.words.get(word, 0)))
        self._partials = None
        return len(self._before_added)

    def set_blocked(self, patterns: list[str]) -> None:
        """Words never to suggest. A trailing * blocks every word that starts
        with the letters before it."""
        exact, starts = set(), set()
        for p in patterns:
            word = clean_word(p)
            if word:
                (starts if p.strip().endswith("*") else exact).add(word)
        self._blocked, self._blocked_starts = frozenset(exact), tuple(sorted(starts))
        self._partials = None

    def is_blocked(self, word: str) -> bool:
        return word in self._blocked or (
            bool(self._blocked_starts) and word.startswith(self._blocked_starts))

    def lookup(self, digits: str, min_freq: float = 0.0) -> list[str]:
        """Words that can be suggested for exactly these digits."""
        return [w for w in self.index.get(digits, ())
                if self.words[w] >= min_freq and not self.is_blocked(w)]

    def partials(self) -> tuple[dict[str, list[str]], dict[str, str]]:
        """Beginnings of words that aren't words themselves, such as GREA.

        Returns (keypad digits -> partials, partial -> most common full word).
        Built on first use, since many searches don't need it.
        """
        if self._partials is None:
            full: dict[str, str] = {}
            # Most common first, so the first word to claim a partial wins.
            for word in sorted(self.words, key=lambda w: (-self.words[w], w)):
                if self.is_blocked(word):
                    continue
                for n in range(2, len(word)):
                    if word[:n] not in self.words:
                        full.setdefault(word[:n], word)
            index: dict[str, list[str]] = {}
            for partial in full:
                if not self.is_blocked(partial):
                    index.setdefault(to_digits(partial), []).append(partial)
            self._partials = index, full
        return self._partials

    def __contains__(self, word: str) -> bool:
        return word.upper() in self.words


@dataclass(frozen=True)
class Rules:
    """What counts as a result, and which results come first."""
    max_digits: int | None = None   # most leftover digits (None: any number)
    min_length: int = 3             # shortest whole word
    min_partial: int | None = None  # shortest partial word (None: not allowed)
    min_freq: float = 0.0           # least common word allowed
    longest_first: bool = False     # rank by longest word, not letters used


@dataclass(frozen=True)
class Match:
    text: str      # converted part only, e.g. "FLOWERS"
    dial_as: str   # with any untouched prefix, e.g. "1-800-FLOWERS"
    letters: int
    length: int
    partial_of: str = ""  # full words behind any partial ones, e.g. "GREAT"
    # (-longest word or 0, leftover digits, partial words, words, -frequency);
    # lower is better. Empty when the dictionary is off.
    rank: tuple = ()

    @property
    def word_count(self) -> int | None:
        return self.rank[3] if self.rank else None


@dataclass(frozen=True)
class Matches:
    items: list[Match]
    total: int
    target: str    # the digits that were converted


# ---------------------------------------------------------------- helpers

def to_digits(text: str) -> str:
    """Letters to keypad digits. Digits pass through; punctuation is dropped."""
    out = []
    for c in unicodedata.normalize("NFKD", text).upper():
        if c in LETTER_TO_DIGIT:
            out.append(LETTER_TO_DIGIT[c])
        elif c in "0123456789":
            out.append(c)
        elif c.isalnum():
            raise InputError(f"“{c}” isn't on a phone keypad.")
    return "".join(out)


def parse_number(text: str) -> str:
    if any(c.isalpha() for c in text):
        raise InputError("That contains letters. Use the Words → Number tab.")
    digits = re.sub(r"[^0-9]", "", text)
    if len(digits) > MAX_DIGITS:
        raise InputError(f"Phone numbers have at most {MAX_DIGITS} digits.")
    return digits


def group_digits(digits: str) -> list[str]:
    """Split into North American groups where the length fits."""
    if len(digits) == 11 and digits[0] == "1":
        return ["1", *group_digits(digits[1:])]
    if len(digits) == 10:
        return [digits[:3], digits[3:6], digits[6:]]
    if len(digits) == 7:
        return [digits[:3], digits[3:]]
    return [digits] if digits else []


def split_target(digits: str, last: int | None) -> tuple[list[str], str]:
    """Return (prefix groups left alone, digits to convert).

    A leading country code 1 is never converted, since 1 has no letters.
    """
    if last is not None and len(digits) > last:
        head = digits[:-last]
        if len(digits) == 11 and digits[0] == "1":
            groups = ["1", head[1:4], head[4:]]
        elif len(digits) == 10:
            groups = [head[:3], head[3:]]
        else:
            groups = [head]
        return [g for g in groups if g], digits[-last:]
    if len(digits) == 11 and digits[0] == "1":
        return ["1"], digits[1:]
    return [], digits


def dial_as(digits: str, last: int | None, text: str) -> str:
    """Put the untouched prefix back in front of a converted part."""
    return "-".join([*split_target(digits, last)[0], text])


# --------------------------------------------------------- number -> words

def number_to_words(
    digits: str,
    dictionary: Dictionary,
    *,
    last: int | None = None,
    dictionary_only: bool = True,
    limit: int = 500,
    **rules,
) -> Matches:
    """List readings of `digits`, best first. `rules` are the Rules fields."""
    rules = Rules(**rules)
    _, target = split_target(digits, last)
    if not target:
        return Matches([], 0, target)
    if dictionary_only:
        found, total = _dictionary_search(target, dictionary, rules, limit)
    else:
        found, total = _all_combinations(target, rules.max_digits, limit)
    show_partial = rules.min_partial and dictionary_only
    items = [
        Match(t, dial_as(digits, last, t), sum(c.isalpha() for c in t), len(target),
              _partial_of(t, dictionary) if show_partial else "", rank)
        for rank, t in found
    ]
    return Matches(items, total, target)


def _partial_of(text, dictionary):
    full = dictionary.partials()[1]
    return ", ".join(full[p] for p in text.split("-")
                     if p.isalpha() and p not in dictionary)


def _all_combinations(target, max_digits, limit):
    stuck = sum(d not in KEYPAD for d in target)  # 0 and 1 have no letters
    if stuck == len(target) or (max_digits is not None and stuck > max_digits):
        return [], 0
    choices = [KEYPAD.get(d, d) for d in target]
    total = 1
    for c in choices:
        total *= len(c)
    return [((), "".join(p)) for p in islice(product(*choices), limit)], total


def _dictionary_search(target, dictionary, rules, limit):
    """Exact top-`limit` ways to split `target` into words and leftover digits.

    A reading is (-longest whole word, leftover digits, partial words, words,
    -total frequency, parts), and lower is better. The first field is 0 unless
    rules.longest_first is set.

    The other fields add up segment by segment, so among readings with the same
    first field, keeping only the top `limit` at each position can't lose a
    result that belongs in the final top `limit`. The longest word doesn't add
    up that way, so _keep_best keeps a separate top `limit` for each length.

    A partial word must be followed by a digit or the end of the number, so
    readings that end in one are kept apart: cut[i] holds those, whole[i] the
    rest. The *_n lists count every reading, by number of leftover digits.
    """
    n = len(target)
    # +1 because the all-digits reading is dropped at the end
    whole, cut, whole_n, cut_n = _tables(target, dictionary, rules, limit + 1)
    ranked = heapq.nsmallest(limit + 1, whole[n] + cut[n])
    results = [(r[:5], "-".join(r[5])) for r in ranked if r[3]]
    all_digits = rules.max_digits is None or rules.max_digits >= n
    total = sum(whole_n[n]) + sum(cut_n[n]) - all_digits
    return results[:limit], total


EMPTY = (0, 0, 0, 0, 0.0, ())


def _keep_best(readings, keep, rules):
    if not rules.longest_first:
        return heapq.nsmallest(keep, readings)
    groups = {}
    for r in readings:
        groups.setdefault(r[0], []).append(r)
    return [r for g in groups.values() for r in heapq.nsmallest(keep, g)]


def _tables(target, dictionary, rules, keep):
    """The working tables described in _dictionary_search."""
    n = len(target)
    most = n if rules.max_digits is None else min(rules.max_digits, n)
    partials, full = dictionary.partials() if rules.min_partial else ({}, {})

    whole: list[list[tuple]] = [[EMPTY]] + [[] for _ in range(n)]
    cut: list[list[tuple]] = [[] for _ in range(n + 1)]
    whole_n = [[0] * (most + 1) for _ in range(n + 1)]
    cut_n = [[0] * (most + 1) for _ in range(n + 1)]
    whole_n[0][0] = 1

    for i in range(1, n + 1):
        words_here, cuts_here = [], []
        d = target[i - 1]
        for used in range(1, most + 1):
            whole_n[i][used] += whole_n[i - 1][used - 1] + cut_n[i - 1][used - 1]
        for longest, left, part, words, freq, parts in whole[i - 1] + cut[i - 1]:
            if left == most:
                continue
            if parts and parts[-1][-1].isdigit():
                new = (*parts[:-1], parts[-1] + d)
            else:
                new = (*parts, d)
            words_here.append((longest, left + 1, part, words, freq, new))

        for j in range(i):
            if not whole[j]:
                continue
            key = target[j:i]
            size = i - j
            if size >= rules.min_length:
                rank = -size if rules.longest_first else 0
                for word in dictionary.lookup(key, rules.min_freq):
                    wf = dictionary.words[word]
                    for used in range(most + 1):
                        whole_n[i][used] += whole_n[j][used]
                    words_here.extend(
                        (min(longest, rank), left, part, words + 1, freq - wf,
                         (*parts, word))
                        for longest, left, part, words, freq, parts in whole[j])
            if rules.min_partial and size >= rules.min_partial:
                for word in partials.get(key, ()):
                    wf = dictionary.words[full[word]]
                    if wf < rules.min_freq:
                        continue
                    for used in range(most + 1):
                        cut_n[i][used] += whole_n[j][used]
                    cuts_here.extend(
                        (longest, left, part + 1, words + 1, freq - wf, (*parts, word))
                        for longest, left, part, words, freq, parts in whole[j])
        whole[i] = _keep_best(words_here, keep, rules)
        cut[i] = _keep_best(cuts_here, keep, rules)

    return whole, cut, whole_n, cut_n


# ------------------------------------------------------- comparing numbers

class _Surroundings:
    """Finds the best reading of a target that has a given word at a given spot."""

    def __init__(self, target, dictionary, rules):
        self.target, self.dictionary, self.rules = target, dictionary, rules
        self.before = _tables(target, dictionary, rules, 1)[0]
        self.after = {len(target): [EMPTY]}

    def best(self, start, end, word, freq):
        if end not in self.after:
            whole, cut, *_ = _tables(self.target[end:], self.dictionary, self.rules, 1)
            self.after[end] = whole[-1] + cut[-1]
        cap = self.rules.max_digits
        rank = start - end if self.rules.longest_first else 0
        return min((
            (min(a[0], b[0], rank), a[1] + b[1], a[2] + b[2], a[3] + b[3] + 1,
             a[4] + b[4] - freq, (*a[5], word, *b[5]))
            for a in self.before[start] for b in self.after[end]
            if cap is None or a[1] + b[1] <= cap
        ), default=None)


@dataclass(frozen=True)
class SharedWord:
    word: str
    readings: list[str]  # best reading using the word, per number; "" if none
    count: int           # how many numbers have it


def words_within(target: str, dictionary: Dictionary, **rules) -> dict[str, str]:
    """Every full word that fits somewhere in `target`, with the best reading
    of the whole target that uses it, e.g. {"GREAT": "GREAT-37", ...}."""
    rules = Rules(**rules)
    around = _Surroundings(target, dictionary, rules)
    best: dict[str, tuple] = {}
    for j in range(len(target)):
        for i in range(j + rules.min_length, len(target) + 1):
            for word in dictionary.lookup(target[j:i], rules.min_freq):
                reading = around.best(j, i, word, dictionary.words[word])
                if reading and (word not in best or reading < best[word]):
                    best[word] = reading
    return {w: "-".join(r[5]) for w, r in best.items()}


def find_word(target: str, word: str, dictionary: Dictionary, **rules) -> str:
    """Best reading of `target` that spells `word`, or "" if it doesn't fit.

    The word needn't be in the dictionary, and leftover digits are always
    allowed: the question is whether the number can spell it at all.
    """
    word = clean_word(word)
    key = to_digits(word)
    if not key or key not in target:
        return ""
    around = _Surroundings(target, dictionary, Rules(**{**rules, "max_digits": None}))
    readings = [
        around.best(j, j + len(key), word, dictionary.words.get(word, 0.0))
        for j in range(len(target) - len(key) + 1) if target.startswith(key, j)
    ]
    return "-".join(min(readings)[5])


def shared_words(targets: list[str], dictionary: Dictionary, *,
                 at_least: int = 2, **rules) -> list[SharedWord]:
    """Words found in at least `at_least` of the targets.

    Ordered by most numbers, then longest, then most common.
    """
    found = [words_within(t, dictionary, **rules) for t in targets]
    out = []
    for word in set().union(*found):
        readings = [f.get(word, "") for f in found]
        count = sum(map(bool, readings))
        if count >= at_least:
            out.append(SharedWord(word, readings, count))
    out.sort(key=lambda s: (-s.count, -len(s.word),
                            -dictionary.words[s.word], s.word))
    return out


# --------------------------------------------------------- words -> number

@dataclass(frozen=True)
class Conversion:
    source: str
    number: str = ""
    note: str = ""
    has_digits: bool = False
    in_dictionary: bool = False


def words_to_number(text: str, dictionary: Dictionary) -> Conversion:
    text = text.strip()
    has_digits = any(c.isdigit() for c in text)
    try:
        digits = to_digits(text)
    except InputError as e:
        return Conversion(text, note=str(e), has_digits=has_digits)
    if not digits:
        return Conversion(text, note="Nothing to convert", has_digits=has_digits)
    plain = "".join(
        c for c in unicodedata.normalize("NFKD", text)
        if not unicodedata.combining(c) and c not in "'’"
    )
    words = re.findall(r"[A-Za-z]+", plain)
    unknown = [w for w in words if w not in dictionary]
    if unknown:
        note = "Not in dictionary: " + ", ".join(unknown)
    elif words:
        note = "In dictionary"
    else:
        note = "No words"
    return Conversion(text, "-".join(group_digits(digits)), note,
                      has_digits, bool(words) and not unknown)
