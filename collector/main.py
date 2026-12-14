"""Solar360 collector entrypoint.

Runs one or more sources concurrently, feeds every sample through the live
detectors, and batches writes into the database. Also keeps the daily rollup current.
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import sys

from .config import Config
from .detectors import AlertDetector, OutageDetector, ResistanceDetector
from .rollup import run_forever as run_rollup
from .sources.base import Sample, Source
from .store import Store

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(name)s  %(message)s",
    datefmt="%H:%M:%S")
log = logging.getLogger("solar360")


def build_sources(cfg: Config) -> list[Source]:
    out: list[Source] = []
    for name in cfg.sources:
        if name == "cloud":
            from .sources.cloud import CloudSource
            out.append(CloudSource(
                cfg.growatt_user, cfg.growatt_pass, cfg.plant_id,
                cfg.storage_sn, cfg.cloud_interval_s, tz=cfg.timezone))
        elif name == "modbus":
            from .sources.modbus import ModbusSource
            out.append(ModbusSource(
                transport=cfg.modbus_transport, host=cfg.modbus_host,
                port=cfg.modbus_port, device=cfg.modbus_device,
                baudrate=cfg.modbus_baud, unit=cfg.modbus_unit,
                interval_s=cfg.modbus_interval_s))
        elif name == "grott":
            from .sources.grott_mqtt import GrottSource
            out.append(GrottSource(
                cfg.mqtt_host, cfg.mqtt_port, cfg.mqtt_topic,
                cfg.mqtt_user, cfg.mqtt_pass))
        else:
            log.warning("unknown source %r -- skipping", name)
    if not out:
        raise SystemExit("no usable sources configured; set SOLAR360_SOURCES")
    return out


async def run_source(src: Source, store: Store, detectors: list) -> None:
    try:
        await src.start()
    except Exception as exc:
        log.error("%s: could not start (%s). Continuing without it.", src.name, exc)
        return

    log.info("%s: streaming", src.name)
    try:
        async for sample in src.stream():
            for d in detectors:
                try:
                    await d.feed(sample)
                except Exception as exc:
                    log.warning("%s detector error: %s", type(d).__name__, exc)
            await store.add(sample)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        log.error("%s: stream ended (%s)", src.name, exc)
    finally:
        await src.stop()


async def poll_settings(sources: list[Source], store: Store,
                        every_s: int = 900) -> None:
    """Snapshot the inverter's program values, where a source can read them."""
    while True:
        for src in sources:
            try:
                values = await src.read_settings()
                if values:
                    await store.record_settings(values)
            except Exception:
                pass
        await asyncio.sleep(every_s)


async def amain() -> int:
    cfg = Config()
    store = Store(cfg.dsn)
    await store.connect()

    detectors = [
        ResistanceDetector(store),
        OutageDetector(store),
        AlertDetector(store, cells_series=cfg.cells_series),
    ]
    sources = build_sources(cfg)
    log.info("sources: %s", ", ".join(s.name for s in sources))

    tasks = [asyncio.create_task(run_source(s, store, detectors)) for s in sources]
    tasks.append(asyncio.create_task(poll_settings(sources, store)))
    # Keeps the Trends page current. Without it the daily table only holds
    # whatever the backfill tool last wrote, so some pages stay live while
    # others silently freeze.
    tasks.append(asyncio.create_task(
        run_rollup(store, latitude=float(os.environ.get("SOLAR360_LAT", "35.7")),
                   array_wp=cfg.array_wp)))

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            pass

    await stop.wait()
    log.info("shutting down")
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    await store.close()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(amain()))
    except KeyboardInterrupt:
        sys.exit(0)
