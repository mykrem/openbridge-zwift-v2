"""Hardware-level key injection.

Backend (same choice as zwift-click-keyboard-mapper):
  * Windows -> pydirectinput (scan codes; works in games / most apps)
  * macOS / Linux -> pynput

Both backends are imported lazily so the rest of the library (and the tests)
work without them installed.
"""
from __future__ import annotations

import platform

IS_WINDOWS = platform.system() == "Windows"

_backend_ready = False
_kb = None
_Key = None

# pydirectinput-style names -> pynput Key attribute names
_PYNPUT_ALIASES = {
    "escape": "esc",
    "return": "enter",
    "pageup": "page_up",
    "pagedown": "page_down",
    "capslock": "caps_lock",
    "del": "delete",
    "ins": "insert",
}


def _init_backend() -> None:
    global _backend_ready, _kb, _Key
    if _backend_ready:
        return
    if IS_WINDOWS:
        try:
            import pydirectinput
        except ImportError as e:
            raise RuntimeError("Missing library. Run: pip install pydirectinput") from e
        pydirectinput.PAUSE = 0
    else:
        try:
            from pynput.keyboard import Controller, Key
        except ImportError as e:
            raise RuntimeError("Missing library. Run: pip install pynput") from e
        _kb = Controller()
        _Key = Key
    _backend_ready = True


def _to_pynput(name: str):
    name = name.lower()
    if len(name) == 1:
        return name
    name = _PYNPUT_ALIASES.get(name, name).replace(" ", "_")
    try:
        return _Key[name]
    except KeyError:
        print(f"Unknown key name: '{name}'")
        return None


def key_down(key: str) -> None:
    _init_backend()
    if IS_WINDOWS:
        import pydirectinput
        pydirectinput.keyDown(key)
        return
    k = _to_pynput(key)
    if k is not None:
        _kb.press(k)


def key_up(key: str) -> None:
    _init_backend()
    if IS_WINDOWS:
        import pydirectinput
        pydirectinput.keyUp(key)
        return
    k = _to_pynput(key)
    if k is not None:
        _kb.release(k)
