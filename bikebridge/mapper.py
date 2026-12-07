"""Button -> key mapping with JSON persistence.

The file format is the same as zwift-click-keyboard-mapper's config.json, so
it can still be edited by hand:

    {
      "device_name_filter": "Zwift Click",
      "bindings": { "plus": "k", "minus": "i", ... },
      "debounce_ms": 60
    }
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Optional

if getattr(sys, "frozen", False):
    PROJECT_ROOT = Path(sys.executable).resolve().parent
else:
    PROJECT_ROOT = Path(__file__).resolve().parent.parent


class KeyMapper:
    def __init__(self, mapping: Optional[dict[str, str]] = None, extra: Optional[dict] = None):
        self.mapping = dict(mapping or {})
        self.extra = dict(extra or {})  # every other top-level key of config.json

    @staticmethod
    def default_config_path() -> Path:
        return PROJECT_ROOT / "config.json"

    @classmethod
    def load(cls, path: Optional[Path] = None) -> "KeyMapper":
        path = Path(path or cls.default_config_path())
        if not path.exists():
            return cls()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as e:
            print(f"config.json has an error ({e}). Starting with an empty mapping.")
            return cls()
        bindings = data.pop("bindings", {})
        return cls({k: v for k, v in bindings.items() if isinstance(v, str) and v}, data)

    def save(self, path: Optional[Path] = None) -> None:
        path = Path(path or self.default_config_path())
        data = dict(self.extra)
        data["bindings"] = self.mapping
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def get_key(self, button_id: str) -> Optional[str]:
        return self.mapping.get(button_id) or None

    def set(self, button_id: str, key: str, label: Optional[str] = None) -> None:
        self.mapping[button_id] = key

    def remove(self, button_id: str) -> None:
        self.mapping.pop(button_id, None)

    @property
    def debounce_s(self) -> float:
        return float(self.extra.get("debounce_ms", 60)) / 1000.0
