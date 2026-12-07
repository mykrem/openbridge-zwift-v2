"""Zwift Click v2 driver.

BLE protocol and button decoding taken from
https://github.com/nrbz467bct-dot/zwift-click-keyboard-mapper (MIT), which in turn
builds on the reverse-engineering work in andriuz29/Zwift-Click-V2-Universal-PC-Controller.
"""
from __future__ import annotations

from .base import BaseDevice, ButtonEvent

NOTIFY_CHAR = "00000002-19ca-4651-86e5-fa29dcdd09d1"
WRITE_CHAR = "00000003-19ca-4651-86e5-fa29dcdd09d1"

# "RideOn" + 0x02 0x03, then two config messages.
HANDSHAKE = ["526964654f6e0203", "000800", "000810"]
KEEPALIVE = "000810"

# (byte index in the mask, bit) -> button id. The mask is active-low:
# a CLEARED bit means "pressed" (all bits set = nothing pressed).
BIT_NAMES = {
    (0, 0): "left",
    (0, 1): "up",
    (0, 2): "right",
    (0, 3): "down",
    (0, 4): "a",
    (0, 5): "b",
    (0, 6): "y",
    (1, 0): "z",
    (1, 1): "minus",
    (1, 5): "plus",
}


def decode_buttons(hx: str) -> set[str]:
    # Decode a 7-byte '2308...' notification into the set of pressed buttons.
    mask = bytes.fromhex(hx[4:12])
    pressed = set()
    for i, byte in enumerate(mask):
        for bit in range(8):
            if not byte & (1 << bit):
                pressed.add(BIT_NAMES.get((i, bit), f"btn{i}_{bit}"))
    return pressed


class ZwiftClickV2(BaseDevice):
    DEVICE_LABEL = "Zwift Click v2"
    NAME_FILTER = "Zwift Click"
    HAS_BATTERY = False

    @classmethod
    def default_button_map(cls) -> dict[str, tuple[str, str]]:
        return {
            "plus": ("Plus (+)", "k"),
            "minus": ("Minus (-)", "i"),
            "up": ("Up", "u"),
            "down": ("Down", "down"),
            "left": ("Left", "left"),
            "right": ("Right", "right"),
            "a": ("A", "x"),
            "b": ("B", "z"),
            "y": ("Y", "v"),
            "z": ("Z", "c"),
        }

    def _get_characteristics(self) -> tuple[str, str]:
        return NOTIFY_CHAR, WRITE_CHAR

    async def _handshake(self, client) -> None:
        import asyncio

        for msg in HANDSHAKE:
            await client.write_gatt_char(WRITE_CHAR, bytearray.fromhex(msg), response=False)
            await asyncio.sleep(0.1)

    def _keepalive_payload(self) -> bytes:
        return bytes.fromhex(KEEPALIVE)

    def _handle_notification(self, _sender, data: bytearray) -> None:
        hx = data.hex().upper()
        if not hx.startswith("2308") or len(hx) != 14:
            return
        now_pressed = decode_buttons(hx)
        for bid in sorted(now_pressed - self._pressed):
            self._emit(ButtonEvent(bid, self._button_name(bid), True))
        for bid in sorted(self._pressed - now_pressed):
            self._emit(ButtonEvent(bid, self._button_name(bid), False))
        self._pressed = now_pressed
