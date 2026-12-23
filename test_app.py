"""Window tests. Run with: python -m unittest"""
import csv
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton

import engine
import phonewords as p
from store import Store

APP = QApplication.instance() or QApplication([])
D = engine.Dictionary.load(p.WORDS_FILE)
NUMBERS = "310-473-2837\n310-473-2855\n310-356-9377"


def column(table, c):
    return [table.item(r, c).text() for r in range(table.rowCount())]


class AppTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "sub" / "phonewords.json"
        self.w = self.open()
        self.w.numbers.input.setText("310-473-2855")
        self.w.compare.input.setPlainText(NUMBERS)
        self.w.words.input.setPlainText("home\nx9")
        self.w.compare.find.setText("great, flowers")
        for page in self.w.searches.values():
            page.refresh()

    def open(self):
        store = Store(self.path)
        store.load()
        return p.MainWindow(D, store)

    def button(self, text):
        return next(b for b in self.w.tabs.cornerWidget().findChildren(QPushButton)
                    if b.text() == text)

    def test_ranking_and_familiarity(self):
        o = self.w.numbers.options
        o.scope.setCurrentIndex(1)
        self.assertEqual(self.w.numbers.table.item(0, 1).text(), "IRE-BULL")
        o.familiarity.setCurrentIndex(2)
        self.assertNotIn("IRE-BULL", column(self.w.numbers.table, 1))
        o.familiarity.setCurrentIndex(0)
        o.ranking.setCurrentIndex(1)
        self.assertEqual(self.w.numbers.table.item(0, 1).text(), "GREAT-55")

    def test_find(self):
        t = self.w.compare.find_table
        self.assertEqual(
            [(t.item(r, 1).text(), t.item(r, 5).text()) for r in range(3)],
            [("GREAT", "310-GREAT-37"), ("GREAT", "310-GREAT-55"),
             ("FLOWERS", "310-FLOWERS")])
        self.assertEqual(column(t, 4), ["Yes"] * 3 + ["No"] * 3)

    def test_shortlist(self):
        w = self.w
        w.compare.best.selectRow(0)
        w.add_to_shortlist(w.compare.best.picks())
        w.add_to_shortlist(w.compare.best.picks())  # a repeat
        shared = w.compare.shared
        row = column(shared, 1).index("GREAT")
        shared.setCurrentCell(row, 5)
        w.add_to_shortlist(shared.picks())
        shared.setCurrentCell(row, 6)  # a blank cell
        self.assertEqual(shared.picks(), [])
        s = w.shortlist
        self.assertEqual(column(s.table, 2), ["310-GREATER", "310-GREAT-55"])

        # A note must follow its entry even when the table is sorted by note.
        s.table.sortItems(3, Qt.DescendingOrder)
        s.table.item(1, 3).setText("zebra, café")
        s.table.item(1, 3).setText("apple")
        notes = {e["dial"]: e["note"] for e in s.entries}
        self.assertEqual(sorted(notes.values()), ["apple", "zebra, café"])
        self.assertEqual(
            {s.table.item(r, 2).text(): s.table.item(r, 3).text() for r in (0, 1)}, notes)

        out = Path(self.folder.name) / "out.csv"
        s.write_csv(out)
        with open(out, encoding="utf-8-sig", newline="") as f:
            rows = list(csv.reader(f))
        self.assertEqual(rows[0], ["Phone number", "Dial as", "Note", "Added"])
        self.assertEqual({r[1]: r[2] for r in rows[1:]}, notes)

        again = self.open()
        self.assertEqual({e["dial"]: e["note"] for e in again.shortlist.entries}, notes)

        s.table.selectRow(0)
        gone = s.table.item(0, 2).text()
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.No):
            s.remove()
        self.assertEqual(len(s.entries), 2)
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            s.remove()
        self.assertEqual([e["dial"] for e in s.entries], [d for d in notes if d != gone])

    def test_block_and_add(self):
        w = self.w
        w.numbers.options.scope.setCurrentIndex(1)
        w.numbers.table.selectRow(0)
        menu = w.numbers.table.build_menu(w.numbers.table.item(0, 1))
        texts = [a.text() for a in menu.actions()]
        self.assertIn("Block “IRE”", texts)
        menu.actions()[texts.index("Block “IRE”")].trigger()
        self.assertFalse(any("IRE" in t.split("-") for t in column(w.numbers.table, 1)))
        w.set_words("added_words", ["Gpdatll"])
        self.assertEqual(w.numbers.table.item(0, 1).text(), "GPDATLL")
        again = self.open()
        self.assertTrue(D.is_blocked("IRE"))
        self.assertIn("GPDATLL", D)
        again.set_words("added_words", [])
        again.set_words("blocked_words", [])

    def test_filters_are_remembered_and_reset(self):
        for page in self.w.searches.values():
            page.set_filters({k: not v if isinstance(v, bool) else v + 1
                              for k, v in page.filters.defaults.items()})
        saved = {k: v.filters.values() for k, v in self.w.searches.items()}
        self.w.close()
        self.w = self.open()
        self.assertEqual({k: v.filters.values() for k, v in self.w.searches.items()}, saved)
        self.assertEqual(self.w.numbers.input.text(), "")  # numbers aren't saved
        for i, page in enumerate(self.w.searches.values()):
            self.assertNotEqual(page.filters.values(), page.filters.defaults)
            self.w.tabs.setCurrentIndex(i)
            self.button("Reset Filters").click()
            self.assertEqual(page.filters.values(), page.filters.defaults)

    def test_clear(self):
        w = self.w
        w.shortlist.add([p.Pick("1", "2")])
        w.tabs.setCurrentWidget(w.compare)
        self.button("Clear This Tab").click()
        self.assertEqual(w.compare.input.toPlainText() + w.compare.find.text(), "")
        self.assertTrue(w.numbers.input.text())
        w.compare.input.undo()
        self.assertEqual(w.compare.input.toPlainText(), NUMBERS)
        w.tabs.setCurrentWidget(w.shortlist)
        self.assertFalse(self.button("Clear This Tab").isEnabled())
        self.assertFalse(self.button("Reset Filters").isEnabled())
        self.button("Clear All Tabs").click()
        self.assertEqual(w.numbers.input.text() + w.words.input.toPlainText(), "")
        self.assertEqual(len(w.shortlist.entries), 1)

    def test_theme(self):
        w = self.w
        default = APP.style().name()
        other = next(a for a in w.styles.actions() if a.data())
        other.trigger()
        self.assertEqual(APP.style().name().lower(), other.data().lower())
        next(a for a in w.appearances.actions() if a.data() == "dark").trigger()
        again = self.open()
        self.assertEqual(again.styles.checkedAction().data(), other.data())
        self.assertEqual(again.appearances.checkedAction().data(), "dark")
        self.assertEqual(APP.style().name().lower(), other.data().lower())
        again.store.data["style"] = "from another OS"
        again.save()
        again = self.open()
        self.assertEqual(APP.style().name(), default)
        again.appearances.actions()[0].trigger()

    def test_damaged_settings(self):
        self.path.parent.mkdir(exist_ok=True)
        for text in ("{oops", "[]"):
            self.path.write_text(text)
            store = Store(self.path)
            store.load()
            self.assertTrue(store.problem)
            p.MainWindow(D, store)
            self.assertEqual(
                self.path.with_suffix(".damaged.json").read_text(), text)
        self.path.write_text('{"filters": {"numbers": {"scope": 99, "min_length": "x"},'
                             '"compare": 3}, "window": "!!", "shortlist": [1, {"dial": ""}],'
                             '"added_words": 5, "blocked_words": [2]}')
        w = self.open()
        self.assertEqual(w.numbers.filters.values(), w.numbers.filters.defaults)
        self.assertEqual(w.shortlist.entries, [])


if __name__ == "__main__":
    unittest.main()
