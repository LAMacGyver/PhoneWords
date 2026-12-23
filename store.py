"""Saves settings, word lists and the shortlist as one JSON file."""
import json
import os
from pathlib import Path


class Store:
    def __init__(self, path: Path):
        self.path = path
        self.data: dict = {}
        self.problem = ""

    def load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("unexpected contents")
            self.data = data
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as e:
            # Keep the unreadable file so the next save can't destroy it.
            backup = self.path.with_suffix(".damaged.json")
            try:
                os.replace(self.path, backup)
                self.problem = (f"Saved settings couldn't be read ({e}). Starting "
                                f"fresh. The old file is now {backup}.")
            except OSError:
                self.problem = f"Saved settings couldn't be read: {e}"

    def save(self) -> None:
        """Write to a temporary file first, so a crash can't truncate the real one."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.data, indent=1, ensure_ascii=False),
                        encoding="utf-8")
        os.replace(temp, self.path)

    def words(self, key: str) -> list[str]:
        value = self.data.get(key)
        return [w for w in value if isinstance(w, str)] if isinstance(value, list) else []

    def shortlist(self) -> list[dict]:
        value = self.data.get("shortlist")
        if not isinstance(value, list):
            return []
        fields = ("number", "dial", "note", "added")
        return [
            {f: str(item.get(f, "")) for f in fields}
            for item in value if isinstance(item, dict) and item.get("dial")
        ]
