# PhoneWords

A desktop app that converts phone numbers to words and words to phone numbers.
It runs offline on macOS, Windows and Linux.

- **Number → Words:** `1-800-356-9377` becomes `1-800-FLOWERS`
- **Words → Number:** `1-800-FLOWERS` becomes `1-800-356-9377`
- **Compare Numbers:** see the best result for each number, the words they
  share, and which ones can spell a word you choose
- **Filters:** dictionary words only, word familiarity, partial words such as
  `GREA-837`, and how many digits a result may keep
- **Shortlist:** save favorites with notes and export them to CSV
- **Word lists:** add names and brands, or block words you don't want

## Run

Needs Python 3.10 or later and PySide6 6.8 or later.

    git clone https://github.com/LAMacGyver/PhoneWords.git
    cd PhoneWords
    pip install -r requirements.txt
    python phonewords.py

## Files

- `phonewords.py`: the window
- `engine.py`: conversion logic, no GUI code
- `store.py`: saves settings, word lists and the shortlist
- `words.txt`: dictionary, one `word<TAB>frequency` per line
- `test_engine.py`, `test_app.py`: tests, run with `python -m unittest`

## Saved data

Filters, theme, window size, added and blocked words, and the shortlist are kept
in `phonewords.json`. Numbers you type aren't saved unless you shortlist a result.

- macOS: `~/Library/Application Support/PhoneWords/`
- Windows: `%APPDATA%\PhoneWords\`
- Linux: `~/.local/share/PhoneWords/`

## License

The code is under the [MIT License](LICENSE).
Copyright © 2026 LAMacGyver - Steve Roloc.

Two parts have their own terms, described in
[THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md):

- `words.txt` is shared under CC BY-SA 4.0. Words come from ENABLE, and word
  frequencies from wordfreq by Robyn Speer.
- PySide6 (Qt for Python) is installed separately under its own license.

---

*Created with the assistance of Claude Opus 5.6 by Anthropic.*
