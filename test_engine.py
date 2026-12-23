"""Run with: python -m unittest"""
import re
import unittest
from itertools import product
from pathlib import Path

import engine as e

D = e.Dictionary.load(Path(__file__).with_name("words.txt"))
PREFIXES = {w[:n] for w in D.words for n in range(1, len(w))}


def brute(target, min_length, min_partial):
    """Every reading, found the slow way, to check the search against."""
    if not target:
        return {()}
    out = {(target[0], *r) for r in brute(target[1:], min_length, min_partial)}
    for n in range(1, len(target) + 1):
        rest = brute(target[n:], min_length, min_partial)
        for w in map("".join, product(*[e.KEYPAD.get(c, "") for c in target[:n]])):
            if w in D:
                if n >= min_length:
                    out |= {(w, *r) for r in rest}
            elif min_partial and n >= min_partial and w in PREFIXES:
                out |= {(w, *r) for r in rest if not r or r[0].isdigit()}
    return out


class Tests(unittest.TestCase):
    def test_flowers(self):
        r = e.number_to_words("18003569377", D, last=7, max_digits=0)
        self.assertEqual(r.items[0].dial_as, "1-800-FLOWERS")

    def test_matches_brute_force(self):
        for target in ("4663", "4732837", "2255463", "7204663"):
            for m, mp in ((3, None), (2, 2), (3, 4)):
                everything = brute(target, m, mp)
                for cap in (None, 0, 1, 3):
                    want = {r for r in everything if any(p.isalpha() for p in r)
                            and (cap is None or sum(p.isdigit() for p in r) <= cap)}
                    args = dict(max_digits=cap, min_length=m, min_partial=mp)
                    got = e.number_to_words(target, D, limit=10**6, **args)
                    joined = {re.sub(r"(?<=\d)-(?=\d)", "", "-".join(r)) for r in want}
                    self.assertEqual(got.total, len(want))
                    self.assertEqual(len(got.items), len(want))
                    self.assertEqual({i.text for i in got.items}, joined)
                    top = e.number_to_words(target, D, limit=5, **args)
                    self.assertEqual(top.items, got.items[:5])

    def test_words_within_matches_brute_force(self):
        for target in ("4732837", "7204663", "2255463"):
            for m, mp in ((3, None), (2, 4)):
                for cap in (None, 0, 2):
                    # The full listing is ranked, so the first reading that
                    # uses a word is the best one.
                    want = {}
                    for i in e.number_to_words(target, D, limit=10**6, max_digits=cap,
                                               min_length=m, min_partial=mp).items:
                        for w in i.text.split("-"):
                            if w in D:
                                want.setdefault(w, i.rank[1:4])
                    got = e.words_within(target, D, max_digits=cap,
                                         min_length=m, min_partial=mp)
                    self.assertEqual(set(got), set(want))
                    for w, text in got.items():
                        parts = text.split("-")
                        self.assertIn(w, parts)
                        self.assertEqual(e.to_digits(text), target)
                        words = [p for p in parts if p.isalpha()]
                        self.assertEqual(
                            (sum(c.isdigit() for c in text),
                             sum(p not in D for p in words), len(words)), want[w])

    def test_shared_words(self):
        r = e.shared_words(["4732837", "4732855", "3569377"], D)
        self.assertEqual((r[0].word, r[0].count), ("GREAT", 2))
        self.assertEqual(r[0].readings, ["GREAT-37", "GREAT-55", ""])
        self.assertEqual(e.shared_words([], D), [])

    def test_longest_first_matches_full_sort(self):
        def key(item):
            words = [w for w in item.text.split("-") if w in D]
            return (-max(map(len, words), default=0), *item.rank[1:])
        for target in ("4732855", "2255463742"):
            args = dict(min_partial=4, min_length=2)
            everything = e.number_to_words(target, D, limit=10**6, **args).items
            want = sorted(map(key, everything))
            for limit in (1, 7, 60):
                got = e.number_to_words(target, D, limit=limit, longest_first=True, **args)
                self.assertEqual([i.rank[:4] for i in got.items],
                                 [w[:4] for w in want[:limit]])
        top = e.number_to_words("4732855", D, longest_first=True).items[0]
        self.assertEqual(top.text, "GREAT-55")

    def test_familiarity(self):
        r = e.number_to_words("4732855", D, min_freq=3.5, min_partial=4)
        self.assertTrue(r.items)
        for item in r.items:
            for w in item.text.split("-") + item.partial_of.split(", "):
                if w in D:
                    self.assertGreaterEqual(D.words[w], 3.5)

    def test_blocked_and_added(self):
        d = e.Dictionary.load(Path(__file__).with_name("words.txt"))
        before = dict(d.words)
        texts = lambda **k: {m.text for m in e.number_to_words("4732837", d, **k).items}
        d.set_blocked(["greater", "SEA*"])
        got = texts(min_partial=4)
        self.assertNotIn("GREATER", got)
        self.assertFalse(any("SEA" in t for t in got))
        self.assertIn("GREAVES", got)
        self.assertNotIn("SEAT", e.words_within("4732837", d))
        d.set_blocked([])
        self.assertIn("GREATER", texts())

        self.assertEqual(d.set_added(["Gsecure", "ire", "it's", "b2b", "", "Hpdatds"]), 4)
        self.assertIn("HPDATDS", d)
        self.assertGreaterEqual(d.words["IRE"], 5)
        d.set_added([])
        self.assertEqual(d.words, before)
        self.assertNotIn("HPDATDS", texts())

    def test_find_word(self):
        find = lambda t, w, **k: e.find_word(t, w, D, **k)
        self.assertEqual(find("4732855", "great", max_digits=0), "GREAT-55")
        self.assertEqual(find("3569377", "great"), "")
        self.assertEqual(find("4732837", "Hpda"), "HPDA-837")
        self.assertEqual(find("4663", ""), "")
        self.assertEqual(find("4663", "привет"), "")

    def test_partial(self):
        r = e.number_to_words("18004732837", D, last=7, max_digits=3, min_partial=4)
        hit = {m.text: m for m in r.items}["GREA-837"]
        self.assertEqual((hit.dial_as, hit.partial_of), ("1-800-GREA-837", "GREAT"))
        self.assertNotIn("GREA-TER", {m.text for m in r.items})

    def test_round_trip_and_filters(self):
        for dict_only in (True, False):
            for last in (None, 7, 4):
                for hide in (True, False):
                    r = e.number_to_words("13105552368", D, last=last,
                                          dictionary_only=dict_only, max_digits=0 if hide else None)
                    for m in r.items:
                        self.assertEqual(e.to_digits(m.dial_as), "13105552368")
                        if hide:
                            self.assertFalse(any(c.isdigit() for c in m.text))

    def test_zero_and_one(self):
        self.assertEqual(e.number_to_words("4603", D, max_digits=0).total, 0)
        self.assertEqual(e.number_to_words("1010", D, dictionary_only=False).total, 0)

    def test_words_to_number(self):
        c = e.words_to_number("1-800-Flowers", D)
        self.assertEqual((c.number, c.in_dictionary, c.has_digits),
                         ("1-800-356-9377", True, True))
        self.assertEqual(e.words_to_number("café", D).number, "2233")
        self.assertTrue(e.words_to_number("don't", D).in_dictionary)
        self.assertFalse(e.words_to_number("xqzt", D).in_dictionary)
        self.assertEqual(e.words_to_number("привет", D).number, "")

    def test_bad_number(self):
        for bad in ("1-800-FLOWERS", "1" * 16):
            with self.assertRaises(e.InputError):
                e.parse_number(bad)


if __name__ == "__main__":
    unittest.main()
