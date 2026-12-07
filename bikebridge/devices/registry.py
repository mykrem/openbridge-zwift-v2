"""Matches discovered BLE devices to a driver."""
from __future__ import annotations

from typing import Optional

from .base import BaseDevice
from .zwift_click_v2 import ZwiftClickV2


class DeviceRegistry:
    _drivers: list[type[BaseDevice]] = [ZwiftClickV2]

    @classmethod
    def register(cls, driver: type[BaseDevice]) -> None:
        if driver not in cls._drivers:
            cls._drivers.append(driver)

    @classmethod
    def drivers(cls) -> list[type[BaseDevice]]:
        return list(cls._drivers)

    @classmethod
    def identify(cls, dev) -> Optional[type[BaseDevice]]:
        for driver in cls._drivers:
            if driver.matches(getattr(dev, "name", None)):
                return driver
        return None
