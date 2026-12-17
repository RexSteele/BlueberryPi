"""Bluetooth discovery through bleak / BlueZ.

On Linux, BlueZ is asked for "auto" transport discovery so both classic (BR/EDR) and
Bluetooth Low Energy devices are reported. Everything bleak-specific stays in this module;
the rest of BlueberryPi only sees :class:`~blueberrypi.models.Observation` objects.
"""
from __future__ import annotations

import asyncio
import time
from typing import Any, Callable, Dict, Optional

from blueberrypi.models import Observation

ObservationCallback = Callable[[Observation], None]
ScannerFactory = Callable[[Callable[[Any, Any], None], Optional[str]], Any]


class ScannerError(RuntimeError):
    """Raised when Bluetooth scanning cannot start or fails."""


def _bluez_props(device: Any) -> Dict[str, Any]:
    """BlueZ's raw device properties, if bleak exposes them (Linux only)."""
    details = getattr(device, "details", None)
    if isinstance(details, dict):
        props = details.get("props")
        if isinstance(props, dict):
            return props
    return {}


# bleak reports -127 when BlueZ has no RSSI for the device.
NO_RSSI = -127


def _rssi(value: Any) -> Optional[int]:
    return None if value is None or value == NO_RSSI else int(value)


def _first_not_none(*values):
    for value in values:
        if value is not None:
            return value
    return None


def observation_from_bleak(device: Any, adv: Any, timestamp: float) -> Observation:
    """Convert a bleak (BLEDevice, AdvertisementData) pair into an Observation."""
    props = _bluez_props(device)

    manufacturer_data = getattr(adv, "manufacturer_data", None) or props.get("ManufacturerData") or {}
    service_data = getattr(adv, "service_data", None) or props.get("ServiceData") or {}
    uuids = getattr(adv, "service_uuids", None) or props.get("UUIDs") or []

    return Observation(
        address=str(device.address).upper(),
        timestamp=timestamp,
        name=_first_not_none(getattr(adv, "local_name", None), props.get("Name"), getattr(device, "name", None)),
        rssi=_rssi(_first_not_none(_rssi(getattr(adv, "rssi", None)), props.get("RSSI"))),
        tx_power=_first_not_none(getattr(adv, "tx_power", None), props.get("TxPower")),
        address_type=props.get("AddressType"),
        device_class=props.get("Class"),
        appearance=props.get("Appearance"),
        icon=props.get("Icon"),
        paired=props.get("Paired"),
        connected=props.get("Connected"),
        service_uuids=tuple(str(u).lower() for u in uuids),
        manufacturer_data={int(k): bytes(v) for k, v in dict(manufacturer_data).items()},
        service_data={str(k).lower(): bytes(v) for k, v in dict(service_data).items()},
    )


def bleak_scanner_factory(callback: Callable[[Any, Any], None], adapter: Optional[str]) -> Any:
    """Create a BleakScanner that reports both classic and LE devices on BlueZ."""
    try:
        from bleak import BleakScanner
    except ImportError as exc:  # pragma: no cover - depends on environment
        raise ScannerError("bleak is not installed: pip install bleak") from exc

    # BlueZ only (ignored on other platforms): "auto" interleaves BR/EDR inquiry with LE
    # scanning so classic devices are found too; bleak's default is LE only.
    bluez: Dict[str, Any] = {"filters": {"Transport": "auto"}}
    if adapter:
        bluez["adapter"] = adapter
    return BleakScanner(detection_callback=callback, scanning_mode="active", bluez=bluez)


async def _wait(duration: Optional[float], stop_event: asyncio.Event) -> None:
    if duration is None:
        await stop_event.wait()
        return
    try:
        await asyncio.wait_for(stop_event.wait(), timeout=duration)
    except asyncio.TimeoutError:
        pass


async def scan(
    on_observation: ObservationCallback,
    duration: Optional[float] = None,
    adapter: Optional[str] = None,
    stop_event: Optional[asyncio.Event] = None,
    scanner_factory: ScannerFactory = bleak_scanner_factory,
    clock: Callable[[], float] = time.time,
) -> None:
    """Scan until ``duration`` seconds pass (None = forever) or ``stop_event`` is set.

    ``on_observation`` is called for every advertisement / property update received.
    """
    stop_event = stop_event or asyncio.Event()

    def callback(device: Any, adv: Any) -> None:
        on_observation(observation_from_bleak(device, adv, clock()))

    scanner = scanner_factory(callback, adapter)
    try:
        await scanner.start()
    except ScannerError:
        raise
    except Exception as exc:  # bleak raises BleakError, D-Bus errors, OSError...
        raise ScannerError(f"could not start Bluetooth scan: {exc}") from exc

    try:
        await _wait(duration, stop_event)
    finally:
        try:
            await scanner.stop()
        except Exception:  # stopping a failed/removed adapter should not hide the real result
            pass
