"""Minimal client for the getAir / ImagineOn "Flake" protocol (local TLS, port 9987).

Reverse-engineered from the official app. Reading and push updates were verified
against a real SmartControl Hub 2 (fw 1.1.1); writing uses the same property
encoding the app uses but should be treated as experimental.
"""
from __future__ import annotations

import asyncio
import logging
import socket
import ssl
import struct
import uuid
from typing import Any, Callable, NamedTuple

_LOGGER = logging.getLogger(__name__)

DEFAULT_PORT = 9987
CONNECT_TIMEOUT = 10
REQUEST_TIMEOUT = 6

SYSTEM_UUID = uuid.UUID("abbc9241-4886-407f-8e36-e26d0b64776c")
ZONE_UUID = uuid.UUID("abbc9241-4886-407f-8e36-e26d0b64776d")

MSG_CONNECT = 0x01
MSG_QUERY_OBJECTS = 0x04
MSG_SET_PROPS = 0x07
MSG_GET_PROPS = 0x08
MSG_REGISTER = 0x09
MSG_UPDATE = 0x1F

# Property ids
P_ADDRESS = 2
P_OBJECT_LIST = 13
P_SYSTEM_TYPE = 8192
P_MODEL_VERSION = 8193
P_NUM_ZONES = 8194
P_SYSTEM_ID = 8195
P_NAME = 8196
P_RUN_HOURS = 8197
P_FILTER_HOURS = 8198  # runHoursAtLastFilterChange
P_SPEED = 8209
P_ZONE_NUMBER = 8217
P_MODE = 8224
P_DEADLINE = 8225
P_HUMIDITY = 8256
P_PRESSURE = 8257
P_TEMPERATURE = 8258
P_AQI = 8259
P_AQI_ACCURACY = 8260
# zone: which saved weekly schedule is active (0 = off/manual, 1..NUM_SCHEDULE_SLOTS = slot index).
# Confirmed on a real device: writing this alone switches schedules; it does NOT contain the
# schedule's own program (that lives on the SYSTEM object, see P_SCHEDULE_NAME_BASE below).
P_TIME_PROFILE = 8272
# system: schedule slot name (string) and packed weekly program (BIN), slots 1..10 at pid+0..+9.
# The packed program's byte format is not fully reverse-engineered yet (see scripts/getair_probe.py
# --watch); only *selecting* an existing schedule is implemented so far.
P_SCHEDULE_NAME_BASE = 8273
P_SCHEDULE_DATA_BASE = 8289
NUM_SCHEDULE_SLOTS = 10
P_FIRMWARE = 8449

SYSTEM_TYPES = {
    1: "EasyFan",
    2: "SmartFan",
    3: "ComfortControl",
    4: "SmartControl Hub 2",
}


class FlakeError(Exception):
    """Protocol / communication error."""


class Prop(NamedTuple):
    pid: int
    ptype: int
    flags: int
    value: Any


def crc8(data: bytes | list[int]) -> int:
    """CRC-8 (Dallas/Maxim, poly 0x8C reflected)."""
    crc = 0
    for byte in data:
        for _ in range(8):
            mix = (crc ^ byte) & 1
            crc >>= 1
            if mix:
                crc ^= 0x8C
            byte >>= 1
    return crc


def encode_frame(
    mtype: int, token: int, a1: int, a2: int, result: int | None = None, payload: bytes = b""
) -> bytes:
    b0 = mtype | (0x80 if result is not None else 0) | (0x40 if payload else 0)
    head = [b0, token & 255, (token >> 8) & 255, 0, a1 & 255, (a1 >> 8) & 255, a2 & 255, (a2 >> 8) & 255]
    if result is not None:
        head.append(result & 255)
    if payload:
        head += [len(payload) & 255, (len(payload) >> 8) & 255]
    head[3] = crc8(head)
    return bytes(head) + payload


def frame_len(buf: bytes) -> int | None:
    if len(buf) < 8:
        return None
    n = 8
    if buf[0] & 0x80:
        n += 1
    if buf[0] & 0x40:
        if len(buf) < n + 2:
            return None
        n += 2 + (buf[n] | buf[n + 1] << 8)
    return n


class Frame:
    """A decoded Flake message."""

    def __init__(self, raw: bytes) -> None:
        b0 = raw[0]
        self.rpl = bool(b0 & 0x80)
        self.mtype = b0 & 0x3F
        self.token = raw[1] | raw[2] << 8
        self.a1 = raw[4] | raw[5] << 8
        self.a2 = raw[6] | raw[7] << 8
        i = 8
        self.result: int | None = None
        if b0 & 0x80:
            r = raw[i]
            i += 1
            self.result = r - 256 if r > 127 else r
        self.payload = b""
        if b0 & 0x40:
            n = raw[i] | raw[i + 1] << 8
            i += 2
            self.payload = raw[i : i + n]

    @property
    def ok(self) -> bool:
        return self.result in (0, -6)


_SIZES = {1: 4, 2: 2, 3: 1, 4: 4, 5: 2, 6: 1, 7: 1, 8: 16, 9: 4, 10: 4}


def parse_props(payload: bytes) -> list[Prop]:
    out: list[Prop] = []
    if len(payload) < 2:
        return out
    count = payload[0] | payload[1] << 8
    i = 2
    for _ in range(count):
        if i + 4 > len(payload):
            break
        ptype, flags, pid = payload[i], payload[i + 1], payload[i + 2] | payload[i + 3] << 8
        i += 4
        if flags & 1:  # error flag: one status byte instead of a value
            out.append(Prop(pid, ptype, flags, None))
            i += 1
            continue
        if ptype in (12, 14):
            n = payload[i] | payload[i + 1] << 8
            i += 2
            raw = bytes(payload[i : i + n])
            i += n
            value: Any = raw if ptype == 12 else raw.decode("utf-8", "replace")
        elif ptype in _SIZES:
            raw = payload[i : i + _SIZES[ptype]]
            i += _SIZES[ptype]
            if len(raw) < _SIZES[ptype]:
                break
            value = {
                1: lambda r: struct.unpack("<i", r)[0],
                2: lambda r: struct.unpack("<h", r)[0],
                3: lambda r: struct.unpack("<b", r)[0],
                4: lambda r: struct.unpack("<I", r)[0],
                5: lambda r: struct.unpack("<H", r)[0],
                6: lambda r: r[0],
                7: lambda r: bool(r[0]),
                8: lambda r: uuid.UUID(bytes=bytes(r)),
                9: lambda r: struct.unpack("<f", r)[0],
                10: lambda r: struct.unpack("<I", r)[0],  # unix timestamp
            }[ptype](raw)
        else:
            break
        out.append(Prop(pid, ptype, flags, value))
    return out


def encode_prop(prop: Prop) -> bytes:
    head = bytes([prop.ptype, prop.flags, prop.pid & 255, prop.pid >> 8])
    t, v = prop.ptype, prop.value
    if t == 1:
        body = struct.pack("<i", v)
    elif t == 2:
        body = struct.pack("<h", v)
    elif t == 3:
        body = struct.pack("<b", v)
    elif t in (4, 10):
        body = struct.pack("<I", v)
    elif t == 5:
        body = struct.pack("<H", v)
    elif t == 6:
        body = bytes([v])
    elif t == 7:
        body = bytes([1 if v else 0])
    elif t == 9:
        body = struct.pack("<f", v)
    elif t == 14:
        data = str(v).encode("utf-8")
        body = struct.pack("<H", len(data)) + data
    elif t == 12:
        data = bytes(v)
        body = struct.pack("<H", len(data)) + data
    else:
        raise FlakeError(f"Cannot encode property type {t}")
    return head + body


def _ssl_context() -> ssl.SSLContext:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE  # device uses a generic self-signed certificate
    return ctx


class FlakeClient:
    """Persistent connection to one getAir unit."""

    def __init__(self, host: str, port: int = DEFAULT_PORT) -> None:
        self.host = host
        self.port = port
        self.state: dict[int, dict[int, Prop]] = {}
        self.system_addr: int | None = None
        self.zone_addrs: list[int] = []
        self.connected = False
        self._addr = 0
        self._token = 0
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._task: asyncio.Task | None = None
        self._pending: dict[int, asyncio.Future] = {}
        self._listeners: list[Callable[[], None]] = []
        self._disconnect_listeners: list[Callable[[], None]] = []

    # ---- listeners -------------------------------------------------------
    def add_listener(self, cb: Callable[[], None]) -> None:
        self._listeners.append(cb)

    def add_disconnect_listener(self, cb: Callable[[], None]) -> None:
        self._disconnect_listeners.append(cb)

    def _notify(self, listeners: list[Callable[[], None]]) -> None:
        for cb in list(listeners):
            try:
                cb()
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Listener failed")

    # ---- convenience accessors ------------------------------------------
    def system(self, pid: int, default: Any = None) -> Any:
        prop = self.state.get(self.system_addr or -1, {}).get(pid)
        return default if prop is None else prop.value

    def zone(self, addr: int, pid: int, default: Any = None) -> Any:
        prop = self.state.get(addr, {}).get(pid)
        return default if prop is None else prop.value

    @property
    def system_id(self) -> str:
        raw = self.system(P_SYSTEM_ID)
        return raw.hex() if isinstance(raw, (bytes, bytearray)) and raw else self.host

    @property
    def firmware(self) -> str | None:
        return self.system(P_FIRMWARE)

    @property
    def model(self) -> str:
        return SYSTEM_TYPES.get(self.system(P_SYSTEM_TYPE), "getAir ventilation")

    # ---- connection ------------------------------------------------------
    async def async_connect(self) -> None:
        await self.async_close()
        loop = asyncio.get_running_loop()
        ctx = await loop.run_in_executor(None, _ssl_context)
        try:
            self._reader, self._writer = await asyncio.wait_for(
                asyncio.open_connection(self.host, self.port, ssl=ctx), CONNECT_TIMEOUT
            )
        except (OSError, asyncio.TimeoutError, ssl.SSLError) as err:
            raise FlakeError(f"Cannot connect to {self.host}:{self.port}: {err}") from err
        self._task = asyncio.create_task(self._read_loop())
        try:
            reply = await self._request(MSG_CONNECT, 0xFFFF, 0)
            if not reply.ok:
                raise FlakeError(f"Connect rejected (result {reply.result})")
            for prop in parse_props(reply.payload):
                if prop.pid == P_ADDRESS:
                    self._addr = prop.value
            self.state = {}
            system = await self._query_objects(SYSTEM_UUID)
            zones = await self._query_objects(ZONE_UUID)
            if not system:
                raise FlakeError("Device reported no system object")
            self.system_addr = system[0]
            self.zone_addrs = zones
            for addr in [self.system_addr, *self.zone_addrs]:
                reg = await self._request(MSG_REGISTER, self._addr, addr)
                if not reg.ok:
                    raise FlakeError(f"Register failed for object {addr} (result {reg.result})")
                got = await self._request(MSG_GET_PROPS, self._addr, addr)
                if not got.ok:
                    raise FlakeError(f"Get properties failed for object {addr} (result {got.result})")
                self._merge(addr, parse_props(got.payload))
        except Exception:
            await self.async_close()
            raise
        self.connected = True
        self._notify(self._listeners)

    async def async_close(self) -> None:
        self.connected = False
        task, self._task = self._task, None
        if task and task is not asyncio.current_task():
            task.cancel()
        writer, self._writer = self._writer, None
        if writer:
            try:
                writer.close()
            except Exception:  # noqa: BLE001
                pass
        for fut in self._pending.values():
            if not fut.done():
                fut.set_exception(FlakeError("Connection closed"))
        self._pending.clear()

    # ---- IO ------------------------------------------------------------
    def _send(self, raw: bytes) -> None:
        if self._writer is None:
            raise FlakeError("Not connected")
        self._writer.write(raw)

    async def _request(self, mtype: int, a1: int, a2: int, payload: bytes = b"") -> Frame:
        self._token = self._token % 0x7FFF + 1
        token = self._token
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[token] = fut
        try:
            self._send(encode_frame(mtype, token, a1, a2, None, payload))
            return await asyncio.wait_for(fut, REQUEST_TIMEOUT)
        except asyncio.TimeoutError as err:
            raise FlakeError("Request timed out") from err
        except OSError as err:
            raise FlakeError(f"Send failed: {err}") from err
        finally:
            self._pending.pop(token, None)

    async def _read_loop(self) -> None:
        buf = b""
        try:
            assert self._reader is not None
            while True:
                data = await self._reader.read(4096)
                if not data:
                    break
                buf += data
                while (n := frame_len(buf)) is not None and len(buf) >= n:
                    raw, buf = buf[:n], buf[n:]
                    try:
                        self._dispatch(Frame(raw))
                    except Exception:  # noqa: BLE001
                        _LOGGER.exception("Bad frame %s", raw.hex())
        except (OSError, ssl.SSLError, asyncio.CancelledError):
            pass
        finally:
            was_connected = self.connected
            self.connected = False
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(FlakeError("Connection lost"))
            if was_connected:
                _LOGGER.debug("Connection to %s lost", self.host)
                self._notify(self._disconnect_listeners)

    def _dispatch(self, frame: Frame) -> None:
        if frame.rpl:
            fut = self._pending.get(frame.token)
            if fut and not fut.done():
                fut.set_result(frame)
            return
        # request from the device (ping / update): acknowledge with swapped addresses
        self._send(encode_frame(frame.mtype, frame.token, frame.a2, frame.a1, 0))
        if frame.mtype == MSG_UPDATE and frame.payload:
            self._merge(frame.a1, parse_props(frame.payload))
            self._notify(self._listeners)

    def _merge(self, addr: int, props: list[Prop]) -> None:
        store = self.state.setdefault(addr, {})
        for prop in props:
            store[prop.pid] = prop

    async def _query_objects(self, object_uuid: uuid.UUID) -> list[int]:
        payload = struct.pack("<H", 1) + bytes([8, 0x10, 1, 0]) + object_uuid.bytes
        reply = await self._request(MSG_QUERY_OBJECTS, self._addr, 0, payload)
        if not reply.ok:
            raise FlakeError(f"Object query failed (result {reply.result})")
        addrs: list[int] = []
        for prop in parse_props(reply.payload):
            if prop.pid == P_OBJECT_LIST and isinstance(prop.value, bytes):
                blob, i = prop.value, 0
                while i + 2 <= len(blob):
                    n = blob[i] | blob[i + 1] << 8
                    i += 2
                    addrs += [p.value for p in parse_props(blob[i : i + n]) if p.pid == P_ADDRESS]
                    i += n
        return addrs

    # ---- writing (experimental) -------------------------------------------
    async def async_set(self, addr: int, values: dict[int, Any]) -> None:
        """Write properties of an object using the types/flags last read."""
        known = self.state.get(addr, {})
        props = []
        for pid, value in values.items():
            old = known.get(pid)
            if old is None:
                raise FlakeError(f"Unknown property {pid}")
            props.append(Prop(pid, old.ptype, old.flags, value))
        payload = struct.pack("<H", len(props)) + b"".join(encode_prop(p) for p in props)
        reply = await self._request(MSG_SET_PROPS, self._addr, addr, payload)
        # -10 = value already set (verified on device); treat as success
        if not reply.ok and reply.result != -10:
            raise FlakeError(f"Device rejected write (result {reply.result})")
        self._merge(addr, props)
        self._notify(self._listeners)


async def async_discover(timeout: float = 3.0, port: int = DEFAULT_PORT) -> list[str]:
    """Broadcast the same empty UDP packet the app uses and collect responders.

    Confirmed against the official app's ContinuousRouterScanner (decompiled): bind locally
    on the same port, send an empty datagram to the broadcast address, and treat the source
    IP of any reply as a unit. The app resends every ~2s until it finds one; we do the same
    (bounded by `timeout`) since a single broadcast can easily be dropped.
    """
    found: list[str] = []

    class _Proto(asyncio.DatagramProtocol):
        def datagram_received(self, data: bytes, addr: tuple) -> None:
            if data and addr[0] not in found:
                found.append(addr[0])

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.bind(("", port))
        sock.setblocking(False)
        transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(_Proto, sock=sock)
    except OSError:
        sock.close()
        return found
    try:
        loop = asyncio.get_running_loop()
        end = loop.time() + timeout
        next_send = 0.0
        while loop.time() < end and not found:
            if loop.time() >= next_send:
                transport.sendto(b"", ("255.255.255.255", port))
                next_send = loop.time() + 1.0
            await asyncio.sleep(0.1)
    finally:
        transport.close()
    return found


# ---- ventilation modes (mode byte: high bits = operating mode, low 2 bits = direction) ----
P_DEADLINE_ID = 8225
MODE_OPTIONS = [
    "normal_ventilation",  # 0x00 manual, direction default
    "inverse_ventilation",  # 0x01 manual, reversed
    "heat_recovery",  # 0x02 manual, adaptive
    "night",  # 0x10 until deadline
    "boost",  # 0x20 until deadline, default
    "inverse_boost",  # 0x21
    "boost_heat_recovery",  # 0x22
    "auto",  # 0x30 | direction
]
TIMED_MODES = {"night": 0x10, "boost": 0x20, "inverse_boost": 0x21, "boost_heat_recovery": 0x22}
DEFAULT_TIMED_MINUTES = {"night": 480, "boost": 30, "inverse_boost": 30, "boost_heat_recovery": 30}


def mode_to_option(mode: int) -> str | None:
    kind, direction = mode & 0xF0, mode & 3
    if kind == 0x00:
        return ["normal_ventilation", "inverse_ventilation", "heat_recovery"][direction] if direction < 3 else None
    if kind == 0x10:
        return "night"
    if kind == 0x20:
        return ["boost", "inverse_boost", "boost_heat_recovery"][direction] if direction < 3 else None
    if kind == 0x30:
        return "auto"
    return None


def option_to_mode(option: str, current_mode: int) -> int:
    """Mode byte for an option; auto keeps the current airflow direction."""
    plain = {"normal_ventilation": 0x00, "inverse_ventilation": 0x01, "heat_recovery": 0x02}
    if option in plain:
        return plain[option]
    if option in TIMED_MODES:
        return TIMED_MODES[option]
    if option == "auto":
        direction = current_mode & 3
        return 0x30 | (direction if direction < 3 else 0)
    raise FlakeError(f"Unknown mode {option}")


def manual_mode(current_mode: int) -> int:
    """Manual mode byte that keeps the current airflow direction."""
    direction = current_mode & 3
    return direction if direction < 3 else 0


# ---- weekly schedules ("timeProfile"): confirmed from a real device capture AND from the
# decompiled official app (FlakeVentilationSystemKt.toActionList/toBinary). A zone's P_TIME_PROFILE
# (8272) only *selects* one of up to NUM_SCHEDULE_SLOTS saved schedules (0 = none); the schedule
# itself lives on the SYSTEM object as a name (P_SCHEDULE_NAME_BASE + slot-1, STRING) and a packed
# program (P_SCHEDULE_DATA_BASE + slot-1, BIN): a flat array of 4-byte entries, no header:
#   byte 0-1: u16 LE minutes since Monday 00:00 (0..10079)
#   byte 2:   mode byte - top nibble 0x00 = ventilate (low 2 bits = direction, as in MODE_OPTIONS),
#             0x30 = automatic (direction ignored)
#   byte 3:   round(level * 10) - the ventilate fan stage (0..4.0) or the automatic level (app
#             default observed: 0.5); the exact meaning of "automatic level" beyond that isn't
#             confirmed on a real device yet.
SCHEDULE_ACTION_VENTILATE = "ventilate"
SCHEDULE_ACTION_AUTOMATIC = "automatic"
SCHEDULE_DIRECTIONS = {"normal": 0, "inverse": 1, "heat_recovery": 2}
_SCHEDULE_DIRECTION_NAMES = {v: k for k, v in SCHEDULE_DIRECTIONS.items()}
SCHEDULE_DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


class ScheduleEntry(NamedTuple):
    day: int  # 0 = Monday .. 6 = Sunday
    hour: int
    minute: int
    action: str  # SCHEDULE_ACTION_VENTILATE | SCHEDULE_ACTION_AUTOMATIC
    direction: str  # one of SCHEDULE_DIRECTIONS; only meaningful for "ventilate"
    level: float


def decode_schedule(raw: bytes) -> list[ScheduleEntry]:
    entries = []
    for i in range(0, len(raw) - 3, 4):
        minutes_total = raw[i] | (raw[i + 1] << 8)
        mode_byte = raw[i + 2]
        level = raw[i + 3] / 10.0
        day, minute_of_day = divmod(minutes_total % (7 * 1440), 1440)
        hour, minute = divmod(minute_of_day, 60)
        if (mode_byte & 0xF0) == 0x30:
            entries.append(ScheduleEntry(day, hour, minute, SCHEDULE_ACTION_AUTOMATIC, "normal", level))
        else:
            direction = _SCHEDULE_DIRECTION_NAMES.get(mode_byte & 0x03, "normal")
            entries.append(ScheduleEntry(day, hour, minute, SCHEDULE_ACTION_VENTILATE, direction, level))
    return entries


def encode_schedule(entries: list[ScheduleEntry]) -> bytes:
    out = bytearray()
    for e in entries:
        minutes_total = (e.day % 7) * 1440 + e.hour * 60 + e.minute
        out += struct.pack("<H", minutes_total)
        if e.action == SCHEDULE_ACTION_AUTOMATIC:
            out.append(0x30)
        else:
            out.append(SCHEDULE_DIRECTIONS.get(e.direction, 0))
        out.append(max(0, min(255, round(e.level * 10))))
    return bytes(out)
