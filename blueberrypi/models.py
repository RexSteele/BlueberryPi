"""Data model: a single observation of a device, and the running record built from many."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

CLASSIC = "classic"
LE = "le"
DUAL = "dual"
UNKNOWN = "unknown"


@dataclass
class Observation:
    """One sighting of a device, as reported by the scanner."""

    address: str
    timestamp: float
    name: Optional[str] = None
    rssi: Optional[int] = None
    tx_power: Optional[int] = None
    address_type: Optional[str] = None  # BlueZ AddressType: "public" or "random"
    device_class: Optional[int] = None  # Classic Bluetooth Class of Device (24-bit)
    appearance: Optional[int] = None  # BLE GAP Appearance value
    icon: Optional[str] = None  # BlueZ's device type hint, e.g. "phone", "audio-headset"
    paired: Optional[bool] = None
    connected: Optional[bool] = None
    service_uuids: Tuple[str, ...] = ()
    manufacturer_data: Dict[int, bytes] = field(default_factory=dict)  # company id -> payload
    service_data: Dict[str, bytes] = field(default_factory=dict)  # service uuid -> payload


# Per-device limits on advertisement data. Real devices advertise a handful of each; the
# limits stop one spoofing device from growing its record (and every log write) without bound.
MAX_SERVICE_UUIDS = 64
MAX_MANUFACTURER_IDS = 16
MAX_SERVICE_DATA = 16
MAX_PAYLOAD_BYTES = 255  # largest extended-advertising data field


def _bounded_update(target: Dict[Any, bytes], new: Dict[Any, bytes], max_keys: int) -> None:
    """Merge ``new`` into ``target``: existing keys are refreshed, new keys only while under
    ``max_keys``, and payloads are truncated to ``MAX_PAYLOAD_BYTES``."""
    for key, payload in new.items():
        if key in target or len(target) < max_keys:
            target[key] = bytes(payload[:MAX_PAYLOAD_BYTES])


def _is_locally_administered(address: str) -> bool:
    """True if the MAC's locally-administered bit is set (so its OUI means nothing)."""
    try:
        first_octet = int(address.split(":")[0], 16)
    except (ValueError, IndexError):
        return False
    return bool(first_octet & 0x02)


@dataclass
class DeviceRecord:
    """Everything learned about one device address during a session."""

    address: str
    first_seen: float
    last_seen: float
    seen_count: int = 0
    name: Optional[str] = None
    rssi_last: Optional[int] = None
    rssi_min: Optional[int] = None
    rssi_max: Optional[int] = None
    rssi_total: int = 0
    rssi_samples: int = 0
    tx_power: Optional[int] = None
    address_type: Optional[str] = None
    device_class: Optional[int] = None
    appearance: Optional[int] = None
    icon: Optional[str] = None
    paired: Optional[bool] = None
    connected: Optional[bool] = None
    service_uuids: Set[str] = field(default_factory=set)
    manufacturer_data: Dict[int, bytes] = field(default_factory=dict)
    service_data: Dict[str, bytes] = field(default_factory=dict)

    @classmethod
    def from_observation(cls, obs: Observation) -> "DeviceRecord":
        record = cls(address=obs.address.upper(), first_seen=obs.timestamp, last_seen=obs.timestamp)
        record.update(obs)
        return record

    def update(self, obs: Observation) -> None:
        """Merge a new observation into this record."""
        if obs.address.upper() != self.address:
            raise ValueError(f"observation for {obs.address} merged into record for {self.address}")

        self.seen_count += 1
        self.first_seen = min(self.first_seen, obs.timestamp)
        self.last_seen = max(self.last_seen, obs.timestamp)

        if obs.rssi is not None:
            self.rssi_last = obs.rssi
            self.rssi_min = obs.rssi if self.rssi_min is None else min(self.rssi_min, obs.rssi)
            self.rssi_max = obs.rssi if self.rssi_max is None else max(self.rssi_max, obs.rssi)
            self.rssi_total += obs.rssi
            self.rssi_samples += 1

        # Keep the latest known value; never forget a value just because one sighting lacked it.
        for attr in ("name", "tx_power", "address_type", "device_class", "appearance", "icon",
                     "paired", "connected"):
            value = getattr(obs, attr)
            if value is not None and value != "":
                setattr(self, attr, value)

        # Advertisement contents are attacker-controlled: cap how much one device can store.
        for uuid in obs.service_uuids:
            if len(self.service_uuids) >= MAX_SERVICE_UUIDS:
                break
            self.service_uuids.add(uuid.lower())
        _bounded_update(self.manufacturer_data, obs.manufacturer_data, MAX_MANUFACTURER_IDS)
        _bounded_update(self.service_data, {k.lower(): v for k, v in obs.service_data.items()},
                        MAX_SERVICE_DATA)

    @property
    def rssi_avg(self) -> Optional[float]:
        if not self.rssi_samples:
            return None
        return self.rssi_total / self.rssi_samples

    @property
    def is_private_address(self) -> bool:
        """True if the address is random/locally administered, so an OUI lookup is meaningless."""
        return self.address_type == "random" or _is_locally_administered(self.address)

    @property
    def address_type_unknown_maybe_random(self) -> bool:
        """True when the OS didn't say whether an LE address is public or random, and its
        top two bits match a random address (01 = resolvable private, 11 = static random).

        BlueZ reports the address type; Windows and macOS don't. Without it, a random
        address can't be told apart from a public one, so an OUI match may be pure chance.
        """
        if self.address_type is not None or self.device_class is not None:
            return False
        try:
            top_bits = int(self.address.split(":")[0], 16) >> 6
        except (ValueError, IndexError):
            return False
        return top_bits in (0b01, 0b11)

    @property
    def transport(self) -> str:
        """Best guess of how the device was heard: classic (BR/EDR), LE, or both."""
        classic = self.device_class is not None
        le = bool(
            self.address_type == "random"
            or self.appearance is not None
            or self.manufacturer_data
            or self.service_data
            or self.tx_power is not None
        )
        if classic and le:
            return DUAL
        if classic:
            return CLASSIC
        if le:
            return LE
        return UNKNOWN

    def sorted_uuids(self) -> List[str]:
        return sorted(self.service_uuids)
