"""GPS through gpsd. gpsd owns every receiver (USB, Grove UART, cap GNSS)."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import replace
from datetime import datetime
from typing import Callable, ClassVar
from urllib.parse import urlparse

from ..model import Device, Fix, Kind
from .base import Source, SourceContext, SysInfo
from .registry import register

log = logging.getLogger("pfadfinder.gps")

FIX_MAX_AGE_S = 5.0
HOLD_BUDGET_M = 150.0    # a lost fix is held while speed x age stays under this
HOLD_MAX_S = 300.0       # and never longer: the speed is as old as the fix
HOLD_ASSUMED_MPS = 5.0   # for a fix without a speed, which gives 30 s
WATCH = b'?WATCH={"enable":true,"json":true};\n'


def _time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def parse_tpv(msg: dict) -> Fix | None:
    if msg.get("class") != "TPV" or (msg.get("mode") or 0) < 2:
        return None
    if msg.get("lat") is None or msg.get("lon") is None or not msg.get("time"):
        return None
    alt = msg.get("altHAE", msg.get("alt"))
    if msg.get("eph") is not None:
        acc = float(msg["eph"])
    elif msg.get("epx") is not None or msg.get("epy") is not None:
        acc = float(max(msg.get("epx") or 0.0, msg.get("epy") or 0.0))
    else:
        acc = 0.0
    speed = msg.get("speed")
    return Fix(float(msg["lat"]), float(msg["lon"]), None if alt is None else float(alt), acc,
               None if speed is None else float(speed), _time(msg["time"]), int(msg["mode"]))


class FixSelector:
    """Keeps the latest fix per receiver; best() picks 3D over 2D, then accuracy.

    Freshness is measured from when a fix arrived (monotonic clock), not from
    GPS time against the system clock, which may be off until synced.

    Without a fresh fix the last one is held for as long as the receiver cannot
    have moved far from it: a short dropout does not stop the logging. A held fix
    has held_s set and its accuracy grown by the distance that may lie in between.
    """

    def __init__(self, mono: Callable[[], float] = time.monotonic) -> None:
        self._mono = mono
        self._fixes: dict[str, tuple[Fix, float]] = {}

    def update(self, device: str, fix: Fix) -> None:
        self._fixes[device] = (fix, self._mono())

    def best(self) -> Fix | None:
        now = self._mono()
        fixes = [f for f, at in self._fixes.values() if now - at <= FIX_MAX_AGE_S]
        if not fixes:
            for f, at in self._fixes.values():
                age = now - at
                drift = (HOLD_ASSUMED_MPS if f.speed_mps is None else f.speed_mps) * age
                if age <= HOLD_MAX_S and drift <= HOLD_BUDGET_M:
                    fixes.append(replace(f, accuracy_m=f.accuracy_m + drift, held_s=age))
        if not fixes:
            return None
        return min(fixes, key=lambda f: (-f.mode, f.accuracy_m))


def _gpsd_label(sys: SysInfo | None) -> str:
    """What gpsd reads, from /etc/default/gpsd: e.g. "gpsd: /dev/serial0, USB auto"."""
    if sys is None:
        return "gpsd"
    try:
        text = (sys.root / "etc/default/gpsd").read_text()
    except OSError:
        return "gpsd"
    values = dict(re.findall(r'^([A-Z_]+)="?([^"\n]*)"?', text, re.M))
    parts = values.get("DEVICES", "").split()
    if values.get("USBAUTO", "").lower() == "true":
        parts.append("USB auto")
    return "gpsd: " + ", ".join(parts) if parts else "gpsd"


@register
class GpsSource(Source):
    name: ClassVar[str] = "gps"
    kinds: ClassVar[frozenset[Kind]] = frozenset()
    power_w: ClassVar[float] = 0.15
    missing_hint: ClassVar[str] = "gpsd not available"
    reconnect_delay = 5.0
    silence_s = 30.0  # gpsd reports every second, also without a fix; quiet this long means a dead watch

    @classmethod
    def detect(cls, sys: SysInfo | None) -> list[Device]:
        return [Device("gps", "gpsd://127.0.0.1:2947", _gpsd_label(sys), True, ())]

    async def run(self, ctx: SourceContext) -> None:
        url = urlparse(self.device.path)
        host, port = url.hostname or "127.0.0.1", url.port or 2947
        outage_reported = silence_reported = False
        while True:
            try:
                reader, writer = await asyncio.open_connection(host, port)
            except OSError as e:
                if not outage_reported:
                    ctx.report_error("gps", f"gpsd not reachable: {e}")
                    outage_reported = True
                await asyncio.sleep(self.reconnect_delay)
                continue
            outage_reported = False
            sats: dict[str, int] = {}
            seen: dict[str, int] = {}
            silent = False
            try:
                writer.write(WATCH)
                await writer.drain()
                while True:
                    try:
                        line = await asyncio.wait_for(reader.readline(), self.silence_s)
                    except asyncio.TimeoutError:
                        silent = True
                        break
                    if not line:
                        break
                    try:
                        msg = json.loads(line)
                    except ValueError:
                        continue
                    device = msg.get("device", "?")
                    if msg.get("class") in ("SKY", "TPV"):
                        silence_reported = False  # a receiver reports again
                    if msg.get("class") == "SKY":
                        if msg.get("uSat") is not None:
                            sats[device] = int(msg["uSat"])
                        if msg.get("nSat") is not None:
                            seen[device] = int(msg["nSat"])
                        elif msg.get("satellites") is not None:  # gpsd before nSat
                            seen[device] = len(msg["satellites"])
                        if seen:
                            ctx.update_sky(max(seen.values()))
                    fix = parse_tpv(msg)
                    if fix is not None:
                        ctx.update_fix(device, replace(fix, sats=sats.get(device)))
            finally:
                writer.close()
                ctx.update_sky(None)
            if not silent:
                ctx.report_error("gps", "gpsd connection lost")
                outage_reported = True
            elif not silence_reported:  # once: without a receiver gpsd is silent for good
                ctx.report_error("gps", "gpsd silent, reconnecting")
                silence_reported = True
            await asyncio.sleep(self.reconnect_delay)
