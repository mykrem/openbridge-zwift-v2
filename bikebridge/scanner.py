"""BLE scanning."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional


@dataclass
class DiscoveredDevice:
    name: str
    address: str
    rssi: Optional[int] = None


class Scanner:
    """Thin wrapper around bleak's BleakScanner."""

    async def scan_with_callback(
        self, callback: Callable[[DiscoveredDevice], None], timeout: float = 10.0
    ) -> None:
        import asyncio
        from bleak import BleakScanner

        seen = set()

        def on_detect(device, adv):
            name = device.name or getattr(adv, "local_name", None)
            # Only named devices, each reported once.
            if not name or device.address in seen:
                return
            seen.add(device.address)
            callback(DiscoveredDevice(name=name, address=device.address,
                                      rssi=getattr(adv, "rssi", None)))

        async with BleakScanner(detection_callback=on_detect):
            await asyncio.sleep(timeout)

    async def scan(self, timeout: float = 10.0) -> list[DiscoveredDevice]:
        found = []
        await self.scan_with_callback(found.append, timeout)
        return found
