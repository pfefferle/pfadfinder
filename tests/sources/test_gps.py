import asyncio
import json
from datetime import timedelta
from pathlib import Path

from pfadfinder.sources.gps import FixSelector, GpsSource, parse_tpv
from pfadfinder.sources.registry import all_sources
from tests.conftest import make_fix

STREAM = [json.loads(l) for l in (Path(__file__).parent.parent / "fixtures/gpsd_stream.jsonl").read_text().splitlines()]
TPV3D = STREAM[4]


def test_parse_tpv_3d():
    fix = parse_tpv(TPV3D)
    assert (fix.lat, fix.lon, fix.alt_m, fix.accuracy_m, fix.speed_mps, fix.mode) == (52.52, 13.405, 34.2, 4.5, 13.4, 3)
    assert fix.time.isoformat() == "2026-11-19T12:00:05+00:00"


def test_parse_tpv_no_fix_none():
    assert parse_tpv(STREAM[5]) is None
    assert parse_tpv(STREAM[3]) is None


def test_parse_tpv_accuracy_fallbacks():
    msg = {k: v for k, v in TPV3D.items() if k not in ("eph", "altHAE")}
    fix = parse_tpv(msg)
    assert fix.accuracy_m == 4.0 and fix.alt_m == 31.0
    bare = {k: v for k, v in msg.items() if k not in ("epx", "epy")}
    assert parse_tpv(bare).accuracy_m == 0.0


class Mono:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_selector_prefers_3d_then_accuracy():
    sel = FixSelector(Mono())
    sel.update("usb", make_fix(mode=2, accuracy_m=1.0))
    sel.update("uart", make_fix(mode=3, accuracy_m=9.0))
    sel.update("other", make_fix(mode=3, accuracy_m=3.0, lat=1.0))
    assert sel.best().lat == 1.0


def test_selector_holds_lost_fix_within_distance_budget():
    mono = Mono()
    sel = FixSelector(mono)
    sel.update("usb", make_fix(speed_mps=10.0))
    mono.t += 4
    assert sel.best().held_s is None and sel.best().accuracy_m == 4.5
    mono.t += 6  # 10 s at 10 m/s: 100 m
    held = sel.best()
    assert (held.held_s, held.accuracy_m, held.lat) == (10.0, 104.5, 52.52)
    mono.t += 6  # 160 m
    assert sel.best() is None


def test_selector_hold_ends_after_five_minutes():
    mono = Mono()
    sel = FixSelector(mono)
    sel.update("usb", make_fix(speed_mps=0.0))
    mono.t += 300
    assert (sel.best().held_s, sel.best().accuracy_m) == (300.0, 4.5)
    mono.t += 1
    assert sel.best() is None


def test_selector_holds_fix_without_speed_for_30s():
    mono = Mono()
    sel = FixSelector(mono)
    sel.update("usb", make_fix(speed_mps=None))
    mono.t += 30
    assert sel.best().accuracy_m == 154.5
    mono.t += 1
    assert sel.best() is None


def test_selector_fast_fix_is_not_held():
    mono = Mono()
    sel = FixSelector(mono)
    sel.update("usb", make_fix(speed_mps=33.0))  # 150 m in 4.5 s, inside the fresh window
    mono.t += 5
    assert sel.best().held_s is None
    mono.t += 1
    assert sel.best() is None


def test_selector_prefers_fresh_over_held():
    mono = Mono()
    sel = FixSelector(mono)
    sel.update("usb", make_fix(mode=3, accuracy_m=1.0))
    mono.t += 10
    sel.update("uart", make_fix(mode=2, accuracy_m=9.0, lat=1.0))
    assert (sel.best().lat, sel.best().held_s) == (1.0, None)


def test_selector_ignores_system_clock_offset():
    # GPS time far from the system clock must not make a fresh fix stale (or a stale one fresh)
    mono = Mono()
    sel = FixSelector(mono)
    sel.update("usb", make_fix(time=make_fix().time - timedelta(hours=3)))
    assert sel.best() is not None


def test_registered():
    assert all_sources()["gps"] is GpsSource


class Ctx:
    def __init__(self):
        self.fixes, self.errors, self.sky = [], [], []

    def update_fix(self, device, fix):
        self.fixes.append((device, fix))

    def update_sky(self, sats):
        self.sky.append(sats)

    def report_error(self, source, message):
        self.errors.append((source, message))


async def test_run_reconnects():
    connections = 0

    async def handle(reader, writer):
        nonlocal connections
        connections += 1
        await reader.readline()  # ?WATCH
        tpvs = 2 if connections == 1 else 1
        for _ in range(tpvs):
            writer.write((json.dumps(TPV3D) + "\n").encode())
        await writer.drain()
        if connections == 1:
            writer.close()
        else:
            await reader.read()  # until the client disconnects

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    src = GpsSource(GpsSource.detect(None)[0])
    src.device = src.device.__class__(**{**src.device.__dict__, "path": f"gpsd://127.0.0.1:{port}"})
    src.reconnect_delay = 0.05
    ctx = Ctx()
    task = asyncio.create_task(src.run(ctx))
    for _ in range(100):
        if len(ctx.fixes) >= 3:
            break
        await asyncio.sleep(0.02)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    server.close()
    await server.wait_closed()
    assert len(ctx.fixes) == 3 and ctx.fixes[0][0] == "/dev/ttyACM0"
    assert len(ctx.errors) == 1 and ctx.errors[0][0] == "gps"


async def test_sats_from_sky():
    async def handle(reader, writer):
        await reader.readline()
        writer.write((json.dumps(STREAM[3]) + "\n" + json.dumps(TPV3D) + "\n").encode())
        await writer.drain()
        await reader.read()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    src = GpsSource(GpsSource.detect(None)[0])
    src.device = src.device.__class__(**{**src.device.__dict__, "path": f"gpsd://127.0.0.1:{port}"})
    ctx = Ctx()
    task = asyncio.create_task(src.run(ctx))
    for _ in range(100):
        if ctx.fixes:
            break
        await asyncio.sleep(0.02)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    server.close()
    await server.wait_closed()
    assert ctx.fixes[0][1].sats == 9


async def run_against(handle, done, silence_s=0.1):
    """Run a GpsSource against a fake gpsd until done(ctx) holds; returns the ctx."""
    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    src = GpsSource(GpsSource.detect(None)[0])
    src.device = src.device.__class__(**{**src.device.__dict__, "path": f"gpsd://127.0.0.1:{port}"})
    src.reconnect_delay, src.silence_s = 0.02, silence_s
    ctx = Ctx()
    task = asyncio.create_task(src.run(ctx))
    for _ in range(150):
        if done(ctx):
            break
        await asyncio.sleep(0.02)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    server.close()
    await server.wait_closed()
    return ctx


async def test_run_reconnects_when_gpsd_stays_silent():
    connections = 0

    async def handle(reader, writer):
        nonlocal connections
        connections += 1
        await reader.readline()  # ?WATCH
        lines = STREAM[:3] if connections < 3 else STREAM[:5]  # greeting only, then a fix
        writer.write("".join(json.dumps(m) + "\n" for m in lines).encode())
        await writer.drain()
        await reader.read()

    ctx = await run_against(handle, lambda ctx: ctx.fixes)
    assert connections == 3 and len(ctx.fixes) == 1
    assert ctx.errors == [("gps", "gpsd silent, reconnecting")]  # once, not per reconnect


async def test_run_keeps_connection_while_receiver_searches():
    connections = 0

    async def handle(reader, writer):
        nonlocal connections
        connections += 1
        await reader.readline()
        for _ in range(12):  # no fix yet, but the receiver reports
            writer.write((json.dumps(STREAM[5]) + "\n").encode())
            await writer.drain()
            await asyncio.sleep(0.03)
        writer.write((json.dumps(TPV3D) + "\n").encode())
        await writer.drain()
        await reader.read()

    ctx = await run_against(handle, lambda ctx: ctx.fixes)
    assert connections == 1 and len(ctx.fixes) == 1 and ctx.errors == []


async def test_sats_seen_reported_before_fix_and_cleared_on_disconnect():
    async def handle(reader, writer):
        await reader.readline()
        old = {"class": "SKY", "device": "/dev/ttyACM0", "satellites": [{"PRN": 1}, {"PRN": 2}]}  # before nSat
        dops = {"class": "SKY", "device": "/dev/ttyACM0", "hdop": 1.2}  # no satellite list: keeps the count
        writer.write("".join(json.dumps(m) + "\n" for m in (STREAM[3], old, dops)).encode())
        await writer.drain()
        await reader.read()

    ctx = await run_against(handle, lambda ctx: len(ctx.sky) >= 3, silence_s=5)
    assert ctx.sky == [14, 2, 2, None] and ctx.fixes == []


def test_detect_label_shows_what_gpsd_reads(tmp_path):
    from pfadfinder.sources.base import SysInfo
    (tmp_path / "etc/default").mkdir(parents=True)
    (tmp_path / "etc/default/gpsd").write_text('DEVICES="/dev/serial0"\nGPSD_OPTIONS="-s 115200"\nUSBAUTO="true"\n')
    assert GpsSource.detect(SysInfo(tmp_path))[0].label == "gpsd: /dev/serial0, USB auto"


def test_detect_label_usb_only_and_missing_file(tmp_path):
    from pfadfinder.sources.base import SysInfo
    assert GpsSource.detect(SysInfo(tmp_path))[0].label == "gpsd"
    (tmp_path / "etc/default").mkdir(parents=True)
    (tmp_path / "etc/default/gpsd").write_text('DEVICES=""\nUSBAUTO="true"\n')
    assert GpsSource.detect(SysInfo(tmp_path))[0].label == "gpsd: USB auto"
