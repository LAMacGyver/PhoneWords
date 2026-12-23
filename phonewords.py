#!/usr/bin/env python3
"""PhoneWords: convert phone numbers to words and words to phone numbers."""
import csv
import re
import sys
from datetime import date
from pathlib import Path
from typing import NamedTuple

from PySide6.QtCore import QByteArray, QStandardPaths, Qt, QTimer, Signal
from PySide6.QtGui import QActionGroup, QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog,
    QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
    QSpinBox, QStyleFactory, QTableWidget, QTableWidgetItem, QTabWidget,
    QVBoxLayout, QWidget,
)

import engine
from store import Store

WORDS_FILE = Path(__file__).resolve().parent / "words.txt"
LIMIT = 2000             # results listed for one number
COMPARE_LIMIT = 200      # results listed per number when comparing
MAX_COMPARE = 25
APPEARANCES = {
    "system": ("Match &System", Qt.ColorScheme.Unknown),
    "light": ("&Light", Qt.ColorScheme.Light),
    "dark": ("&Dark", Qt.ColorScheme.Dark),
}


class Pick(NamedTuple):
    """A result the user can shortlist."""
    number: str
    dial: str


class Value(NamedTuple):
    """A table value that needs more than its plain text."""
    text: str
    key: object = None         # sort key, if not the text
    pick: Pick | None = None   # what this cell stands for, if not the row's pick


class Cell(QTableWidgetItem):
    """Sorts by `key` rather than by text. Blanks go last in either direction."""

    def __init__(self, value):
        if isinstance(value, int):
            value = Value(f"{value:,}", value)
        elif not isinstance(value, Value):
            value = Value("" if value is None else str(value))
        super().__init__(value.text)
        self.key = value.text.casefold() if value.key is None else value.key
        self.pick = value.pick

    def __lt__(self, other):
        blank, other_blank = self.key == "", other.key == ""
        if blank or other_blank:
            header = self.tableWidget().horizontalHeader()
            descending = header.sortIndicatorOrder() == Qt.DescendingOrder
            return blank != other_blank and blank == descending
        return self.key < other.key


class ResultTable(QTableWidget):
    """Read-only sortable table. Column 0 is "#", the original order.

    Ctrl+C or a double-click copies `copy_column` of the selected rows, or the
    selected cells themselves if `copy_column` is None. `host` is the main
    window, which handles copying messages, the shortlist and blocking.
    """

    def __init__(self, headers, copy_column, host):
        super().__init__()
        self.copy_column, self.host = copy_column, host
        self.headers = None
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        if copy_column is not None:
            self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setAlternatingRowColors(True)
        self.setShowGrid(copy_column is None)
        self.verticalHeader().hide()
        self.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.horizontalHeader().setHighlightSections(False)
        self.set_headers(headers)
        shortcut = QShortcut(QKeySequence.Copy, self)
        shortcut.setContext(Qt.WidgetShortcut)
        shortcut.activated.connect(self.copy)
        self.cellDoubleClicked.connect(self.double_clicked)

    def set_headers(self, headers):
        if headers == self.headers:
            return
        self.headers = headers
        self.setSortingEnabled(False)
        self.setRowCount(0)
        self.setColumnCount(len(headers))
        self.setHorizontalHeaderLabels(headers)
        header = self.horizontalHeader()
        fit = QHeaderView.ResizeToContents
        header.setSectionResizeMode(fit if self.copy_column is None else QHeaderView.Stretch)
        header.setSectionResizeMode(0, fit)
        header.setSortIndicator(0, Qt.AscendingOrder)

    def fill(self, rows, picks=None):
        """Show rows of text, numbers or Values. `picks` has one Pick per row."""
        self.setSortingEnabled(False)
        self.clearSelection()
        self.setRowCount(len(rows))
        for r, row in enumerate(rows):
            pick = picks[r] if picks else None
            self.setItem(r, 0, Cell(Value(str(r + 1), r, pick)))
            for c, value in enumerate(row, 1):
                self.setItem(r, c, Cell(value))
        self.setSortingEnabled(True)  # re-applies the column the user chose
        self.scrollToTop()

    def double_clicked(self, row, column):
        self.copy()

    def selected(self):
        return sorted((i.row(), i.column()) for i in self.selectedIndexes())

    def copy(self):
        cells = self.selected()
        if self.copy_column is not None:
            cells = [(r, self.copy_column) for r in sorted({r for r, _ in cells})]
        texts = [self.item(r, c).text() for r, c in cells]
        texts = [t for t in texts if t]
        if texts:
            QApplication.clipboard().setText("\n".join(texts))
        self.host.copied(texts)

    def picks(self):
        """The selected results, without repeats."""
        found = []
        for r, c in self.selected():
            pick = self.item(r, c).pick or self.item(r, 0).pick
            if pick and pick.dial and pick not in found:
                found.append(pick)
        return found

    def contextMenuEvent(self, event):
        if self.itemAt(event.pos()):
            self.build_menu(self.currentItem()).exec(event.globalPos())

    def build_menu(self, item):
        menu = QMenu(self)
        menu.addAction("Copy", self.copy)
        add = menu.addAction("Add to Shortlist",
                             lambda: self.host.add_to_shortlist(self.picks()))
        add.setEnabled(bool(self.picks()))
        pick = item.pick or self.item(item.row(), 0).pick
        words = re.findall("[A-Z]+", pick.dial.upper()) if pick else []
        if words:
            menu.addSeparator()
        for word in dict.fromkeys(words):
            menu.addAction(f"Block “{word}”", lambda w=word: self.host.block_word(w))
        return menu


def result_footer(status, table):
    """Status text plus buttons that act on `table()`."""
    add = QPushButton("Add to Shortlist")
    add.clicked.connect(lambda: table().host.add_to_shortlist(table().picks()))
    copy = QPushButton("Copy Selected")
    copy.clicked.connect(lambda: table().copy())
    row = QHBoxLayout()
    row.addWidget(status, 1)
    row.addWidget(add)
    row.addWidget(copy)
    return row


class Filters:
    """Reads, restores and resets a named group of filter widgets."""

    def __init__(self, **widgets):
        self.widgets = widgets
        self.defaults = self.values()

    def values(self):
        return {
            name: w.isChecked() if isinstance(w, QCheckBox)
            else w.currentIndex() if isinstance(w, QComboBox) else w.value()
            for name, w in self.widgets.items()
        }

    def apply(self, values):
        """Set the widgets without a refresh for each one. Bad values are ignored."""
        for name, w in self.widgets.items():
            value = values.get(name)
            if type(value) is not type(self.defaults[name]):
                continue
            w.blockSignals(True)
            if isinstance(w, QCheckBox):
                w.setChecked(value)
            elif not isinstance(w, QComboBox):
                w.setValue(value)
            elif 0 <= value < w.count():
                w.setCurrentIndex(value)
            w.blockSignals(False)


def big_font(widget):
    font = QFont(widget.font())
    font.setPointSizeF(font.pointSizeF() * 1.4)
    widget.setFont(font)


def plural(n, noun):
    return f"{n:,} {noun}{'' if n == 1 else 's'}"


class Options(QWidget):
    """Search settings, used by the Number and Compare tabs."""

    changed = Signal()

    def __init__(self, allow_no_dictionary):
        super().__init__()
        self.scope = QComboBox()
        self.scope.addItem("Whole number", None)
        self.scope.addItem("Last 7 digits", 7)
        self.scope.addItem("Last 4 digits", 4)

        self.ranking = QComboBox()
        self.ranking.addItem("Most letters used", False)
        self.ranking.addItem("Longest word", True)

        self.familiarity = QComboBox()
        self.familiarity.addItem("Any word", 0.0)
        self.familiarity.addItem("Familiar or better", 3.0)
        self.familiarity.addItem("Common or better", 3.5)
        self.familiarity.addItem("Everyday only", 4.0)
        self.familiarity.setToolTip(
            "Hides words that are rarer in everyday English. Words you add "
            "yourself always count as everyday words.")

        self.min_length = QSpinBox()
        self.min_length.setRange(1, 7)
        self.min_length.setValue(3)
        self.min_length.setSuffix(" letters")

        self.dict_only = QCheckBox("Only use words in the English dictionary")
        self.dict_only.setChecked(True)

        self.partial = QCheckBox("Include partial words, such as GREA-837")
        self.min_partial = QSpinBox()
        self.min_partial.setRange(2, 9)
        self.min_partial.setValue(4)
        self.min_partial.setSuffix(" letters")

        self.hide_digits = QCheckBox("Ignore results that contain numbers")
        self.max_digits = QSpinBox()
        self.max_digits.setRange(0, 9)
        self.max_digits.setSpecialValueText("none")

        self.form = QFormLayout(self)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.form.addRow("&Convert", self.scope)
        self.form.addRow("&Rank by", self.ranking)
        self.form.addRow("&Word familiarity", self.familiarity)
        self.form.addRow("&Shortest word", self.min_length)
        if allow_no_dictionary:
            self.form.addRow("", self.dict_only)
        self.form.addRow("", self.row(self.partial, "at &least", self.min_partial))
        self.form.addRow("", self.row(self.hide_digits, "digits still &allowed",
                                      self.max_digits))

        for combo in (self.scope, self.ranking, self.familiarity):
            combo.currentIndexChanged.connect(self.update_state)
        for spin in (self.min_length, self.min_partial, self.max_digits):
            spin.valueChanged.connect(self.update_state)
        for box in (self.dict_only, self.partial, self.hide_digits):
            box.toggled.connect(self.update_state)
        self.update_state()

    @staticmethod
    def row(checkbox, text, spin):
        label = QLabel(text)
        label.setBuddy(spin)
        row = QHBoxLayout()
        row.addWidget(checkbox, 1)
        row.addWidget(label)
        row.addWidget(spin)
        return row

    def update_state(self, *_):
        in_dictionary = self.dict_only.isChecked()
        for widget in (self.min_length, self.ranking, self.familiarity):
            widget.setEnabled(in_dictionary)
        self.partial.setEnabled(in_dictionary)
        self.min_partial.setEnabled(in_dictionary and self.partial.isChecked())
        self.max_digits.setEnabled(self.hide_digits.isChecked())
        self.changed.emit()

    def widgets(self):
        names = ("scope", "ranking", "familiarity", "min_length", "dict_only",
                 "partial", "min_partial", "hide_digits", "max_digits")
        return {name: getattr(self, name) for name in names}

    def last(self):
        return self.scope.currentData()

    def digit_cap(self):
        return self.max_digits.value() if self.hide_digits.isChecked() else None

    def search(self):
        """Settings shared by every engine search."""
        return dict(
            max_digits=self.digit_cap(),
            min_length=self.min_length.value(),
            min_partial=self.min_partial.value() if self.partial.isChecked() else None,
            min_freq=self.familiarity.currentData(),
            longest_first=self.ranking.currentData(),
        )


class NumberTab(QWidget):
    def __init__(self, dictionary, host):
        super().__init__()
        self.dictionary = dictionary
        self.input = QLineEdit()
        self.input.setPlaceholderText("e.g. 1-800-356-9377")
        self.input.setClearButtonEnabled(True)
        big_font(self.input)
        self.options = Options(allow_no_dictionary=True)
        self.options.form.insertRow(0, "Phone &number", self.input)

        self.status = QLabel()
        self.status.setWordWrap(True)
        self.table = ResultTable(
            ["#", "Words", "Dial as", "Letters used", "Word count", "Partial of"],
            2, host)
        footer = result_footer(self.status, lambda: self.table)

        layout = QVBoxLayout(self)
        layout.addWidget(self.options)
        layout.addWidget(self.table, 1)
        layout.addLayout(footer)

        # Wait for a pause in typing before searching.
        self.timer = QTimer(self, singleShot=True, interval=150)
        self.timer.timeout.connect(self.refresh)
        self.input.textChanged.connect(self.timer.start)
        self.options.changed.connect(self.refresh)
        self.filters = Filters(**self.options.widgets())
        self.refresh()

    def set_filters(self, values):
        self.filters.apply(values)
        self.options.update_state()  # also refreshes

    def refresh(self, *_):
        self.timer.stop()
        try:
            digits = engine.parse_number(self.input.text())
        except engine.InputError as e:
            self.table.fill([])
            self.status.setText(str(e))
            return
        if not digits:
            self.table.fill([])
            self.status.setText("Enter a phone number.")
            return
        found = engine.number_to_words(
            digits, self.dictionary, last=self.options.last(), limit=LIMIT,
            dictionary_only=self.options.dict_only.isChecked(),
            **self.options.search())
        self.table.fill([
            (m.text, m.dial_as, letters_used(m), m.word_count, m.partial_of)
            for m in found.items
        ], [Pick(display_number(digits), m.dial_as) for m in found.items])
        self.status.setText(self.describe(found))

    def describe(self, found):
        o = self.options
        cap = o.digit_cap()
        if not found.total:
            stuck = sum(d in "01" for d in found.target)
            if cap is not None and stuck > cap:
                return ("No results: 0 and 1 have no letters, so every result would "
                        f"contain at least {plural(stuck, 'digit')}. "
                        "Allow more digits or convert fewer.")
            return ("No matches. Try allowing more digits, partial words, shorter "
                    "words or less familiar ones.")
        if found.total > len(found.items):
            which = "best" if o.dict_only.isChecked() else "first"
            text = (f"Showing the {which} {len(found.items):,} of {found.total:,} "
                    "results. Sorting covers only those shown.")
        else:
            text = plural(found.total, "result") + "."
        if o.partial.isEnabled() and o.partial.isChecked() and cap == 0:
            text += " To see results like GREA-837, raise the digits still allowed."
        return text


def letters_used(match):
    return Value(f"{match.letters} of {match.length}", match.letters)


def display_number(digits):
    return "-".join(engine.group_digits(digits))


class CompareTab(QWidget):
    """Several numbers at once, in four views."""

    def __init__(self, dictionary, host):
        super().__init__()
        self.dictionary = dictionary
        self.input = QPlainTextEdit()
        self.input.setPlaceholderText("One phone number per line")
        self.input.setTabChangesFocus(True)
        label = QLabel("Phone &numbers, one per line")
        label.setBuddy(self.input)
        left = QVBoxLayout()
        left.addWidget(label)
        left.addWidget(self.input)

        self.options = Options(allow_no_dictionary=False)
        self.options.scope.setCurrentIndex(1)
        self.at_least = QSpinBox()
        self.at_least.setRange(1, MAX_COMPARE)
        self.at_least.setValue(2)
        self.at_least.setSuffix(" numbers")
        self.options.form.addRow("Shared by at l&east", self.at_least)
        top = QHBoxLayout()
        top.addLayout(left, 2)
        top.addWidget(self.options, 3)

        self.best = ResultTable(
            ["#", "Phone number", "Best result", "Letters used", "Word count", "Results"],
            2, host)
        self.shared = ResultTable(["#", "Word", "Letters", "Found in"], None, host)
        self.everything = ResultTable(
            ["#", "Phone number", "Words", "Dial as", "Letters used", "Word count"],
            3, host)

        self.find = QLineEdit()
        self.find.setPlaceholderText("Words to look for, e.g. great, pizza")
        self.find.setClearButtonEnabled(True)
        self.find_table = ResultTable(
            ["#", "Word", "Digits", "Phone number", "Fits", "Dial as"], 5, host)
        find_page = QWidget()
        find_layout = QVBoxLayout(find_page)
        find_layout.setContentsMargins(0, 6, 0, 0)
        find_layout.addWidget(self.find)
        find_layout.addWidget(self.find_table)

        self.views = QTabWidget()
        self.views.addTab(self.best, "Best per number")
        self.views.addTab(self.shared, "Shared words")
        self.views.addTab(self.everything, "All results")
        self.views.addTab(find_page, "Find a word")

        self.status = QLabel()
        self.status.setWordWrap(True)
        footer = result_footer(self.status, self.current_table)

        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.views, 1)
        layout.addLayout(footer)

        self.timer = QTimer(self, singleShot=True, interval=300)
        self.timer.timeout.connect(self.refresh)
        self.input.textChanged.connect(self.timer.start)
        self.find.textChanged.connect(self.timer.start)
        self.options.changed.connect(self.refresh)
        self.at_least.valueChanged.connect(self.refresh)
        self.filters = Filters(**self.options.widgets(), at_least=self.at_least)
        self.refresh()

    def set_filters(self, values):
        self.filters.apply(values)
        self.options.update_state()  # also refreshes

    def current_table(self):
        page = self.views.currentWidget()
        return page if isinstance(page, ResultTable) else self.find_table

    def read_numbers(self):
        """Return (unique digit strings, problems to report)."""
        numbers, problems = [], []
        for line in self.input.toPlainText().splitlines():
            if not line.strip():
                continue
            try:
                digits = engine.parse_number(line)
            except engine.InputError:
                digits = ""
            if not digits:
                problems.append(f"Skipped “{line.strip()[:30]}”: not a phone number.")
            elif digits not in numbers:
                numbers.append(digits)
        if len(numbers) > MAX_COMPARE:
            problems.append(f"Comparing the first {MAX_COMPARE} of {len(numbers)} numbers.")
        return numbers[:MAX_COMPARE], problems

    def refresh(self, *_):
        self.timer.stop()
        numbers, problems = self.read_numbers()
        labels = [display_number(n) for n in numbers]
        search = self.options.search()
        last = self.options.last()
        results = [
            engine.number_to_words(n, self.dictionary, last=last,
                                   limit=COMPARE_LIMIT, **search)
            for n in numbers
        ]

        # Numbers with no result have no rank, so they go last.
        order = sorted(range(len(numbers)), key=lambda i: (
            not results[i].items, results[i].items[0].rank if results[i].items else ()))
        rows, picks = [], []
        for i in order:
            picks.append(Pick(labels[i], results[i].items[0].dial_as if results[i].items else ""))
            if results[i].items:
                m = results[i].items[0]
                rows.append((labels[i], m.dial_as, letters_used(m), m.word_count,
                             results[i].total))
            else:
                rows.append((labels[i], "", "", "", 0))
        self.best.fill(rows, picks)

        shared = engine.shared_words(
            [r.target for r in results], self.dictionary,
            at_least=self.at_least.value(), **search)
        self.shared.set_headers(["#", "Word", "Letters", "Found in", *labels])
        self.shared.fill([
            (s.word, len(s.word), Value(f"{s.count} of {len(numbers)}", s.count), *(
                Value(text, None, Pick(label, engine.dial_as(n, last, text))) if text else ""
                for n, label, text in zip(numbers, labels, s.readings)))
            for s in shared
        ])
        self.views.setTabText(1, f"Shared words ({len(shared):,})")

        merged = sorted(((m.rank, i, m) for i, r in enumerate(results) for m in r.items),
                        key=lambda x: x[:2])
        self.everything.fill([
            (labels[i], m.text, m.dial_as, letters_used(m), m.word_count)
            for _, i, m in merged
        ], [Pick(labels[i], m.dial_as) for _, i, m in merged])
        self.fill_find(numbers, labels, results, search, last)

        if not numbers:
            text = "Enter two or more phone numbers."
        else:
            text = f"{plural(len(numbers), 'number')} compared."
            if any(r.total > len(r.items) for r in results):
                text += f" All results lists the best {COMPARE_LIMIT} per number."
        self.status.setText(" ".join([text, *problems]))

    def fill_find(self, numbers, labels, results, search, last):
        words = dict.fromkeys(filter(None, (
            engine.clean_word(w) for w in re.split(r"[,;\s]+", self.find.text()))))
        found = []
        for word in words:
            for n, label, r in zip(numbers, labels, results):
                text = engine.find_word(r.target, word, self.dictionary, **search)
                found.append((not text, word, label,
                              engine.dial_as(n, last, text) if text else ""))
        found.sort(key=lambda f: f[0])  # the ones that fit go first
        self.find_table.fill(
            [(word, engine.to_digits(word), label, "Yes" if dial else "No", dial)
             for _, word, label, dial in found],
            [Pick(label, dial) for *_, label, dial in found])
        fits = sum(bool(f[3]) for f in found)
        self.views.setTabText(3, f"Find a word ({fits:,})" if words else "Find a word")


class WordsTab(QWidget):
    def __init__(self, dictionary, host):
        super().__init__()
        self.dictionary = dictionary

        self.input = QPlainTextEdit()
        self.input.setPlaceholderText("One word or phrase per line, e.g. 1-800-FLOWERS")
        self.input.setTabChangesFocus(True)
        self.input.setMaximumHeight(130)
        big_font(self.input)
        label = QLabel("&Words or phrases, one per line")
        label.setBuddy(self.input)

        self.dict_only = QCheckBox("Only show entries in the English dictionary")
        self.hide_digits = QCheckBox("Ignore entries that contain numbers")

        self.table = ResultTable(["#", "Entry", "Phone number", "Dictionary"], 2, host)
        self.status = QLabel()
        footer = result_footer(self.status, lambda: self.table)

        layout = QVBoxLayout(self)
        for w in (label, self.input, self.dict_only, self.hide_digits):
            layout.addWidget(w)
        layout.addWidget(self.table, 1)
        layout.addLayout(footer)

        self.timer = QTimer(self, singleShot=True, interval=150)
        self.timer.timeout.connect(self.refresh)
        self.input.textChanged.connect(self.timer.start)
        self.dict_only.toggled.connect(self.refresh)
        self.hide_digits.toggled.connect(self.refresh)
        self.filters = Filters(dict_only=self.dict_only, hide_digits=self.hide_digits)
        self.refresh()

    def set_filters(self, values):
        self.filters.apply(values)
        self.refresh()

    def refresh(self, *_):
        self.timer.stop()
        lines = [s for s in self.input.toPlainText().splitlines() if s.strip()]
        entries = [engine.words_to_number(s, self.dictionary) for s in lines]
        shown = [
            e for e in entries
            if not (self.hide_digits.isChecked() and e.has_digits)
            and not (self.dict_only.isChecked() and not e.in_dictionary)
        ]
        self.table.fill([(e.source, e.number, e.note) for e in shown],
                        [Pick(e.number, e.source if e.number else "") for e in shown])
        if not entries:
            self.status.setText("Enter a word or phrase.")
        else:
            hidden = len(entries) - len(shown)
            text = f"{len(shown):,} shown"
            self.status.setText(text + (f", {hidden:,} filtered out." if hidden else "."))


class ShortlistTable(ResultTable):
    """The shortlist, with an editable Note column."""

    NOTE = 3
    note_changed = Signal(int, str)  # entry index, new note

    def __init__(self, host):
        super().__init__(["#", "Phone number", "Dial as", "Note", "Added"], 2, host)
        self.setEditTriggers(QAbstractItemView.DoubleClicked
                             | QAbstractItemView.EditKeyPressed)
        self.itemChanged.connect(self.edited)

    def show_entries(self, entries):
        self.blockSignals(True)
        self.fill([(e["number"], e["dial"], e["note"], e["added"]) for e in entries],
                  [Pick(e["number"], e["dial"]) for e in entries])
        for r in range(self.rowCount()):
            for c in range(self.columnCount()):
                if c != self.NOTE:
                    item = self.item(r, c)
                    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
        self.blockSignals(False)

    def double_clicked(self, row, column):
        if column != self.NOTE:
            self.copy()

    def edited(self, item):
        if item.column() == self.NOTE:
            item.key = item.text().casefold()
            # The "#" cell's sort key is the entry's index.
            self.note_changed.emit(self.item(item.row(), 0).key, item.text())


class ShortlistTab(QWidget):
    changed = Signal()

    def __init__(self, entries, host):
        super().__init__()
        self.entries = entries
        self.table = ShortlistTable(host)
        self.table.note_changed.connect(self.set_note)
        self.status = QLabel()
        remove = QPushButton("Remove Selected")
        remove.clicked.connect(self.remove)
        export = QPushButton("Export CSV…")
        export.clicked.connect(self.export)
        copy = QPushButton("Copy Selected")
        copy.clicked.connect(self.table.copy)
        footer = QHBoxLayout()
        footer.addWidget(self.status, 1)
        for button in (remove, export, copy):
            footer.addWidget(button)
        layout = QVBoxLayout(self)
        layout.addWidget(self.table, 1)
        layout.addLayout(footer)
        self.refresh()

    def refresh(self):
        self.table.show_entries(self.entries)
        self.status.setText(
            f"{plural(len(self.entries), 'favorite')}. Double-click a note to edit it."
            if self.entries else
            "Select results in another tab, then choose Add to Shortlist.")

    def add(self, picks):
        """Add picks that aren't already listed. Returns how many were new."""
        have = {(e["number"], e["dial"]) for e in self.entries}
        new = [p for p in picks if (p.number, p.dial) not in have]
        today = date.today().isoformat()
        self.entries += [
            {"number": p.number, "dial": p.dial, "note": "", "added": today} for p in new]
        if new:
            self.refresh()
            self.changed.emit()
        return len(new)

    def set_note(self, index, note):
        self.entries[index]["note"] = note
        self.changed.emit()

    def remove(self):
        chosen = {self.table.item(r, 0).key for r, _ in self.table.selected()}
        if not chosen:
            self.status.setText("Select the favorites to remove.")
            return
        if len(chosen) > 1 or any(self.entries[i]["note"] for i in chosen):
            question = (f"Remove {plural(len(chosen), 'favorite')} and any notes? "
                        "This can't be undone.")
            if QMessageBox.question(self, "Remove from shortlist", question) \
                    != QMessageBox.Yes:
                return
        self.entries[:] = [e for i, e in enumerate(self.entries) if i not in chosen]
        self.refresh()
        self.changed.emit()

    def export(self):
        if not self.entries:
            self.status.setText("The shortlist is empty, so there's nothing to export.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export shortlist", "phonewords-shortlist.csv", "CSV files (*.csv)")
        if path:
            try:
                self.write_csv(path)
            except OSError as e:
                QMessageBox.warning(self, "Couldn't export", str(e))
            else:
                self.status.setText(
                    f"Exported {plural(len(self.entries), 'favorite')} to {Path(path).name}.")

    def write_csv(self, path):
        """Write the rows in the order shown."""
        # The -sig encoding makes Excel read accents correctly.
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(self.table.headers[1:])
            for r in range(self.table.rowCount()):
                writer.writerow([self.table.item(r, c).text()
                                 for c in range(1, self.table.columnCount())])


class WordListDialog(QDialog):
    def __init__(self, parent, title, help_text, words, allow_import=False):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(420, 420)
        label = QLabel(help_text)
        label.setWordWrap(True)
        self.edit = QPlainTextEdit("\n".join(words))
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        if allow_import:
            button = buttons.addButton("Import File…", QDialogButtonBox.ActionRole)
            button.clicked.connect(self.import_file)
        layout = QVBoxLayout(self)
        layout.addWidget(label)
        layout.addWidget(self.edit, 1)
        layout.addWidget(buttons)

    def words(self):
        lines = (line.strip() for line in self.edit.toPlainText().splitlines())
        return list(dict.fromkeys(filter(None, lines)))

    def import_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Import words, one per line", "", "Text files (*.txt);;All files (*)")
        if path:
            try:
                text = Path(path).read_text(encoding="utf-8-sig")
            except (OSError, UnicodeDecodeError) as e:
                QMessageBox.warning(self, "Couldn't import words", str(e))
                return
            self.edit.appendPlainText(text)


class MainWindow(QMainWindow):
    def __init__(self, dictionary, store):
        super().__init__()
        self.dictionary, self.store = dictionary, store
        self.save_failed = False
        dictionary.set_added(store.words("added_words"))
        dictionary.set_blocked(store.words("blocked_words"))

        self.setWindowTitle("PhoneWords")
        self.resize(920, 780)
        self.numbers = NumberTab(dictionary, self)
        self.compare = CompareTab(dictionary, self)
        self.words = WordsTab(dictionary, self)
        self.searches = {"numbers": self.numbers, "compare": self.compare,
                         "words": self.words}
        self.shortlist = ShortlistTab(store.shortlist(), self)
        self.shortlist.changed.connect(self.shortlist_changed)

        self.tabs = QTabWidget()
        self.tabs.addTab(self.numbers, "Number → Words")
        self.tabs.addTab(self.compare, "Compare Numbers")
        self.tabs.addTab(self.words, "Words → Number")
        self.tabs.addTab(self.shortlist, "Shortlist")
        self.setCentralWidget(self.tabs)
        self.add_corner_buttons()

        menu = self.menuBar().addMenu("&File")
        menu.addAction("&Export Shortlist…", self.shortlist.export)
        menu.addSeparator()
        menu.addAction("&Quit", QKeySequence.Quit, self.close)
        menu = self.menuBar().addMenu("&Words")
        menu.addAction("&Added Words…", self.edit_added)
        menu.addAction("&Blocked Words…", self.edit_blocked)

        self.add_view_menu()

        self.count = QLabel()
        self.statusBar().addPermanentWidget(self.count)
        self.restore()
        self.update_count()
        self.update_shortlist_title()
        self.numbers.input.setFocus()

    def add_corner_buttons(self):
        reset = QPushButton("Reset Filters")
        reset.setToolTip("Return this tab's filters to their defaults. "
                         "What you typed stays.")
        reset.clicked.connect(self.reset_filters)
        clear_tab = QPushButton("Clear This Tab")
        clear_tab.setToolTip("Clear what you typed in this tab. Filters stay as they are.")
        clear_tab.clicked.connect(lambda: self.clear([self.tabs.currentWidget()]))
        clear_all = QPushButton("Clear All Tabs")
        clear_all.setToolTip("Clear what you typed in every tab. Filters and the "
                             "shortlist stay as they are.")
        clear_all.clicked.connect(lambda: self.clear(self.searches.values()))
        corner = QWidget()
        row = QHBoxLayout(corner)
        row.setContentsMargins(0, 0, 0, 4)
        for button in (reset, clear_tab, clear_all):
            row.addWidget(button)
        self.tabs.setCornerWidget(corner, Qt.TopRightCorner)

        def tab_changed(*_):
            searching = self.tabs.currentWidget() is not self.shortlist
            reset.setEnabled(searching)
            clear_tab.setEnabled(searching)
        self.tabs.currentChanged.connect(tab_changed)

    # ---- theme

    def add_view_menu(self):
        """Offer light or dark, and whichever Qt styles this computer has."""
        app = QApplication.instance()
        if app.property("default_style") is None:
            app.setProperty("default_style", app.style().name())
        native = app.property("default_style")
        view = self.menuBar().addMenu("&View")

        appearance = view.addMenu("&Appearance")
        self.appearances = QActionGroup(self)
        for key, (label, _) in APPEARANCES.items():
            self.add_choice(appearance, self.appearances, label, key)
        styles = view.addMenu("&Theme")
        self.styles = QActionGroup(self)
        self.add_choice(styles, self.styles, f"Default ({native})", "")
        for name in QStyleFactory.keys():
            if name.lower() != native.lower():
                self.add_choice(styles, self.styles, name, name)

        self.apply_theme(self.store.data.get("appearance"), self.store.data.get("style"))
        for group in (self.appearances, self.styles):
            group.triggered.connect(self.theme_chosen)

    @staticmethod
    def add_choice(menu, group, label, key):
        action = menu.addAction(label)
        action.setCheckable(True)
        action.setData(key)
        group.addAction(action)

    def apply_theme(self, appearance, style):
        """Unknown names, such as a style from another OS, mean the default."""
        for group, wanted in ((self.appearances, appearance), (self.styles, style)):
            actions = group.actions()
            next((a for a in actions if a.data() == wanted), actions[0]).setChecked(True)
        app = QApplication.instance()
        style = self.styles.checkedAction().data() or app.property("default_style")
        if app.style().name().lower() != style.lower():
            app.setStyle(style)
        app.styleHints().setColorScheme(
            APPEARANCES[self.appearances.checkedAction().data()][1])

    def theme_chosen(self, *_):
        appearance = self.appearances.checkedAction().data()
        style = self.styles.checkedAction().data()
        self.apply_theme(appearance, style)
        self.store.data.update(appearance=appearance, style=style)
        self.save()

    # ---- clearing and filters

    def reset_filters(self):
        page = self.tabs.currentWidget()
        page.set_filters(page.filters.defaults)

    def clear(self, pages):
        for page in pages:
            fields = [page.input]
            if page is self.compare:
                fields.append(page.find)
            for field in fields:
                # Deleting the selection, unlike clear(), can be undone with Ctrl+Z.
                field.selectAll()
                if isinstance(field, QLineEdit):
                    field.del_()
                else:
                    field.textCursor().removeSelectedText()
            page.refresh()
        if self.tabs.currentWidget() is not self.shortlist:
            self.tabs.currentWidget().input.setFocus()

    # ---- saved state

    def restore(self):
        filters = self.store.data.get("filters")
        for name, page in self.searches.items():
            saved = filters.get(name) if isinstance(filters, dict) else None
            if isinstance(saved, dict):
                page.set_filters(saved)
        geometry = self.store.data.get("window")
        if isinstance(geometry, str):
            self.restoreGeometry(QByteArray.fromBase64(geometry.encode("ascii", "ignore")))

    def save(self):
        self.store.data["filters"] = {
            name: page.filters.values() for name, page in self.searches.items()}
        self.store.data["window"] = self.saveGeometry().toBase64().data().decode()
        self.store.data["shortlist"] = self.shortlist.entries
        try:
            self.store.save()
            self.save_failed = False
        except OSError as e:
            if not self.save_failed:  # say so once, not after every change
                QMessageBox.warning(self, "Couldn't save",
                                    f"Your changes will be lost when you quit.\n\n{e}")
            self.save_failed = True

    def closeEvent(self, event):
        self.save()
        super().closeEvent(event)

    # ---- shortlist

    def add_to_shortlist(self, picks):
        if not picks:
            message = "Select a result to add."
        else:
            new = self.shortlist.add(picks)
            message = (f"Added {plural(new, 'result')} to the shortlist"
                       if new else "Already on the shortlist")
        self.statusBar().showMessage(message, 3000)

    def shortlist_changed(self):
        self.update_shortlist_title()
        self.save()

    def update_shortlist_title(self):
        n = len(self.shortlist.entries)
        self.tabs.setTabText(self.tabs.indexOf(self.shortlist),
                             f"Shortlist ({n:,})" if n else "Shortlist")

    # ---- word lists

    def edit_added(self):
        dialog = WordListDialog(
            self, "Added Words",
            "One word per line, letters only. Names and brands work well here. Added "
            "words count as everyday words.",
            self.store.words("added_words"), allow_import=True)
        if dialog.exec():
            self.set_words("added_words", dialog.words())

    def edit_blocked(self):
        dialog = WordListDialog(
            self, "Blocked Words",
            "One word per line. These are never suggested. End with * to block every "
            "word that starts that way, such as crud*.",
            self.store.words("blocked_words"))
        if dialog.exec():
            self.set_words("blocked_words", dialog.words())

    def block_word(self, word):
        blocked = self.store.words("blocked_words")
        if word not in blocked:
            self.set_words("blocked_words", [*blocked, word])
        self.statusBar().showMessage(
            f"Blocked {word}. To undo, choose Words > Blocked Words.", 5000)

    def set_words(self, key, words):
        self.store.data[key] = words
        if key == "added_words":
            self.dictionary.set_added(words)
        else:
            self.dictionary.set_blocked(words)
        self.update_count()
        for page in self.searches.values():
            page.refresh()
        self.save()

    def update_count(self):
        self.count.setText(f"{len(self.dictionary.words):,} words in dictionary")

    def copied(self, texts):
        if not texts:
            message = "Select something to copy."
        elif len(texts) == 1:
            message = f"Copied {texts[0]}"
        else:
            message = f"Copied {len(texts)} rows"
        self.statusBar().showMessage(message, 3000)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("PhoneWords")
    try:
        dictionary = engine.Dictionary.load(WORDS_FILE)
    except OSError as e:
        QMessageBox.critical(None, "PhoneWords", f"Couldn't load the dictionary.\n\n{e}")
        return 1
    folder = QStandardPaths.writableLocation(QStandardPaths.AppDataLocation)
    store = Store(Path(folder) / "phonewords.json")
    store.load()
    window = MainWindow(dictionary, store)
    window.show()
    if store.problem:
        QMessageBox.warning(window, "PhoneWords", store.problem)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
