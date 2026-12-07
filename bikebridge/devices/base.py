"""BaseDevice - extend this to add a new BLE controller."""
from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Callable, Optional


@dataclass(frozen=True)
class ButtonEvent:
    button_id: str
    button_name: str
    pressed: bool = True


class BaseDevice(ABC):
    DEVICE_LABEL: str = ""
    NAME_FILTER: str = ""
    HAS_BATTERY: bool = False
    KEEPALIVE_INTERVAL: float = 5.0

    def __init__(self, address: str):
        self.address = address
        self._client = None
        self._pressed = set()
        self._button_cbs = []
        self._battery_cbs = []

    @classmethod
    @abstractmethod
    def default_button_map(cls) -> dict[str, tuple[str, str]]:
        # button_id -> (label, default key)
        ...

    @abstractmethod
    def _get_characteristics(self) -> tuple[str, str]:
        # (notify_uuid, write_uuid)
        ...

    @abstractmethod
    async def _handshake(self, client) -> None: ...

    @abstractmethod
    def _handle_notification(self, sender, data: bytearray) -> None: ...

    def _keepalive_payload(self) -> Optional[bytes]:
        return None

    def _button_name(self, button_id: str) -> str:
        return self.default_button_map().get(button_id, (button_id, ""))[0]

    @classmethod
    def matches(cls, name: Optional[str]) -> bool:
        return bool(name) and cls.NAME_FILTER in name

    def on_button(self, cb: Callable[[ButtonEvent], None]) -> None:
        self._button_cbs.append(cb)

    def on_battery(self, cb: Callable[[int], None]) -> None:
        self._battery_cbs.append(cb)

    def _emit(self, event: ButtonEvent) -> None:
        for cb in list(self._button_cbs):
            cb(event)

    def _emit_battery(self, level: int) -> None:
        for cb in list(self._battery_cbs):
            cb(level)

    def release_all(self) -> None:
        # Emit a release for every button still held (e.g. after a disconnect).
        for bid in list(self._pressed):
            self._pressed.discard(bid)
            self._emit(ButtonEvent(bid, self._button_name(bid), False))

    @property
    def is_connected(self) -> bool:
        return self._client is not None and self._client.is_connected

    async def connect(self, timeout: float = 15.0) -> None:
        from bleak import BleakClient

        client = BleakClient(self.address)
        await client.connect(timeout=timeout)
        try:
            notify_uuid, _ = self._get_characteristics()
            await client.start_notify(notify_uuid, self._handle_notification)
            await self._handshake(client)
        except Exception:
            try:
                await client.disconnect()
            except Exception:
                pass
            raise
        self._client = client

    async def run_session(self) -> None:
        # Send keep-alives until the connection drops.
        _, write_uuid = self._get_characteristics()
        payload = self._keepalive_payload()
        while self.is_connected:
            if payload:
                await self._client.write_gatt_char(
                    write_uuid, bytearray(payload), response=False
                )
            await asyncio.sleep(self.KEEPALIVE_INTERVAL)

    async def disconnect(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            try:
                await client.disconnect()
            except Exception:
                pass
