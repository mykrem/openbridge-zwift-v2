"""Device events -> keystrokes."""
from __future__ import annotations

import asyncio
import time
from typing import Callable, Optional

from . import keys
from .devices import BaseDevice, ButtonEvent
from .mapper import KeyMapper


class Controller:
    """Connects one or more devices and turns their button events into
key down / key up events (real press-and-hold behaviour)."""

    RECONNECT_DELAY = 2.0

    def __init__(self, devices: list[BaseDevice], mapper: KeyMapper):
        self.devices = devices
        self.mapper = mapper
        self.send_keys = True  # False while the GUI is capturing a new binding
        self._event_cbs = []
        self._status_cbs = []
        self._held = {}  # button_id -> key currently held down
        self._last_down = {}  # button_id -> monotonic time of last press
        self._tasks = []
        self._stopping = False

    def on_event(self, cb: Callable[[ButtonEvent, Optional[str]], None]) -> None:
        self._event_cbs.append(cb)

    def on_status(self, cb: Callable[[str], None]) -> None:
        self._status_cbs.append(cb)

    def _status(self, msg: str) -> None:
        for cb in list(self._status_cbs):
            try:
                cb(msg)
            except Exception:
                pass

    async def start(self) -> None:
        # Connect every device up front so a bad first connection is reported
        # to the caller; after that each device is supervised (auto-reconnect).
        self._stopping = False
        for dev in self.devices:
            dev.on_button(self._on_button)

        self._status("Connecting...")
        results = await asyncio.gather(
            *(d.connect() for d in self.devices), return_exceptions=True
        )
        errors = [r for r in results if isinstance(r, BaseException)]
        if errors:
            await asyncio.gather(*(d.disconnect() for d in self.devices))
            raise ConnectionError(
                f"Could not connect: {errors[0] or type(errors[0]).__name__}"
                "\nMake sure the controller is awake (blue blinking LED) and not "
                "connected to Zwift / Companion / your phone."
            )

        self._status("Connected")
        self._tasks = [asyncio.ensure_future(self._supervise(d)) for d in self.devices]

    async def stop(self) -> None:
        self._stopping = True
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks = []
        self._release_all_keys()
        await asyncio.gather(*(d.disconnect() for d in self.devices))
        self._status("Disconnected")

    async def _supervise(self, dev: BaseDevice) -> None:
        while not self._stopping:
            try:
                if not dev.is_connected:
                    await dev.connect()
                    self._status("Connected")
                await dev.run_session()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self._status(f"Connection error: {e}")
            dev.release_all()
            if self._stopping:
                return
            self._status("Reconnecting...")
            await asyncio.sleep(self.RECONNECT_DELAY)

    def _on_button(self, event: ButtonEvent) -> None:
        key = self.mapper.get_key(event.button_id)
        if event.pressed:
            now = time.monotonic()
            debounced = now - self._last_down.get(event.button_id, 0.0) < self.mapper.debounce_s
            if key and self.send_keys and not debounced:
                self._last_down[event.button_id] = now
                try:
                    keys.key_down(key)
                    self._held[event.button_id] = key
                except Exception as e:
                    self._status(f"Key error: {e}")
        else:
            held = self._held.pop(event.button_id, None)
            if held:
                try:
                    keys.key_up(held)
                except Exception as e:
                    self._status(f"Key error: {e}")
        for cb in list(self._event_cbs):
            cb(event, key)

    def _release_all_keys(self) -> None:
        for bid, key in list(self._held.items()):
            try:
                keys.key_up(key)
            except Exception:
                pass
        self._held.clear()
