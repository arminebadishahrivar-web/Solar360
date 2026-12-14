#!/usr/bin/env python3
"""Find out what your ShineWiFi datalogger will actually let you do.

Runs four checks in order, each answering whether the next one is worth
attempting. Nothing here changes a setting on the inverter -- the write check
only reports whether a write would be *possible*, it does not perform one.

    python3 tools/probe_datalogger.py --grott-host 192.168.1.50

Why this exists: the ShineWiFi-F Pro is the awkward model. Several people
with this exact datalogger report it accepting a new server address and then
carrying on talking to Growatt anyway. Rather than guess, test it.

If check 2 fails, read the DNS override section at the bottom of the output:
it redirects the datalogger without the datalogger's cooperation.
"""

from __future__ import annotations

import argparse
import json
import socket
import sys
import time
import urllib.error
import urllib.request

OK, FAIL, WARN = "PASS", "FAIL", "WARN"


def result(step: str, status: str, detail: str) -> bool:
    mark = {OK: "  [PASS]", FAIL: "  [FAIL]", WARN: "  [WARN]"}[status]
    print(f"{mark} {step}")
    for line in detail.strip().splitlines():
        print(f"         {line}")
    print()
    return status == OK


def check_port(host: str, port: int, timeout: float = 3.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def get_json(url: str, timeout: float = 8.0):
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read().decode("utf-8", "replace")
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        return body


# --------------------------------------------------------------------- steps
def step1_grott_listening(host: str, port: int) -> bool:
    """Is grott up and accepting datalogger connections?"""
    if check_port(host, port):
        return result("1. grott is listening", OK,
                      f"{host}:{port} accepts connections.")
    return result(
        "1. grott is listening", FAIL,
        f"Nothing accepting connections on {host}:{port}.\n"
        f"Start it:  docker compose --profile grott up -d grott\n"
        f"Then check:  docker compose logs grott")


def step2_data_arriving(host: str, api_port: int, wait_s: int) -> bool:
    """Is the datalogger actually sending to us rather than to Growatt?

    This is the step the F-Pro tends to fail. The datalogger uploads every few
    minutes, so this waits rather than giving up immediately.
    """
    deadline = time.time() + wait_s
    url = f"http://{host}:{api_port}/datalogger?command=list"
    last_err = ""
    while time.time() < deadline:
        try:
            data = get_json(url)
            if data and (not isinstance(data, dict) or data.get("data")):
                return result(
                    "2. Datalogger is reaching grott", OK,
                    f"grott has seen your datalogger.\n{json.dumps(data)[:300]}")
        except (urllib.error.URLError, OSError) as exc:
            last_err = str(exc)
        remaining = int(deadline - time.time())
        print(f"         waiting for an upload... {remaining}s left", end="\r")
        time.sleep(10)
    print(" " * 60, end="\r")
    return result(
        "2. Datalogger is reaching grott", FAIL,
        f"No datalogger seen in {wait_s}s. Last error: {last_err or 'none'}\n"
        f"This is the known ShineWiFi-F Pro failure: it accepts a new server\n"
        f"address in the portal and then ignores it.\n"
        f"Try the DNS override described at the end of this output -- it works\n"
        f"without the datalogger's cooperation.")


def step3_register_read(host: str, api_port: int, inverter: str,
                        register: int) -> bool:
    """Can we read an inverter register through the datalogger?

    Register 17 is battery voltage on the SPF off-grid map. If this returns a
    number near your bank voltage, local reads work.
    """
    url = (f"http://{host}:{api_port}/inverter?command=register"
           f"&register={register}&inverter={inverter}&format=dec")
    try:
        data = get_json(url)
    except (urllib.error.URLError, OSError) as exc:
        return result("3. Register read", FAIL,
                      f"Request failed: {exc}\n"
                      f"grottserver may not be running -- the plain grott proxy\n"
                      f"does not expose this API, only grottserver does.")
    value = data.get("value") if isinstance(data, dict) else data
    if value is None:
        return result("3. Register read", FAIL,
                      f"No value came back: {json.dumps(data)[:200]}")
    try:
        volts = int(value) * 0.01     # register 17 scale on this inverter
    except (TypeError, ValueError):
        return result("3. Register read", WARN,
                      f"Got a non-numeric answer: {value!r}")
    plausible = 40.0 <= volts <= 60.0
    return result(
        "3. Register read", OK if plausible else WARN,
        f"Register {register} = {value}  ->  {volts:.2f} V\n" +
        ("That is a plausible 48 V bank voltage: local reads work.\n"
         "The Settings page can now show real program values."
         if plausible else
         "That is not a plausible 48 V bank voltage. The read worked but the\n"
         "register map may differ on your firmware -- do not trust writes."))


def step4_write_feasible(host: str, api_port: int, inverter: str) -> bool:
    """Report whether writing looks possible. Does NOT write anything.

    Deliberately read-only. A wrong holding-register address does not fail
    cleanly: it sets some other parameter, and on an inverter that can mean
    disabling a protection. Confirming an address means reading it back and
    checking it against the number on the front panel -- by eye, by you.
    """
    url = f"http://{host}:{api_port}/inverter?command=regall&inverter={inverter}"
    try:
        data = get_json(url)
        reachable = bool(data)
    except (urllib.error.URLError, OSError):
        reachable = False

    if not reachable:
        return result("4. Write capability", FAIL,
                      "Could not enumerate holding registers, so writing is\n"
                      "not available through this path.")

    return result(
        "4. Write capability", WARN,
        "grottserver exposes a register write API, so writing is POSSIBLE.\n"
        "It is left disabled, and here is why that is the right default:\n"
        "\n"
        "Program register addresses move between firmware builds. A wrong\n"
        "address does not error -- it writes a valid number into the wrong\n"
        "parameter. On this inverter the neighbouring parameters include the\n"
        "low-voltage cutoff, which is the only thing protecting your batteries\n"
        "during an outage.\n"
        "\n"
        "To enable one write safely:\n"
        "  1. Read the candidate register and compare it with the value shown\n"
        "     on the inverter's front panel. They must match exactly.\n"
        "  2. Repeat at a different setting -- change it on the panel, confirm\n"
        "     the register follows. One match could be coincidence.\n"
        "  3. Only then add that program to SOLAR360_WRITE_ALLOW.\n"
        "\n"
        "Start with P11 (charge current). It is the most forgiving: a wrong\n"
        "value charges too fast or too slow, which you will notice and can\n"
        "undo. Never start with a voltage threshold.")


DNS_HELP = """
--------------------------------------------------------------------------
If step 2 failed: redirect without touching the datalogger
--------------------------------------------------------------------------
Instead of asking the datalogger to use a new server, make the name it
already uses resolve to your Fedora box. The datalogger never knows, so a
unit that ignores the server setting is redirected anyway.

On an OpenWrt router, add to /etc/config/dhcp:

    config dnsmasq
        list address '/server.growatt.com/<FEDORA_SERVER_IP>'

then  /etc/init.d/dnsmasq restart

On any other router, look for "DNS host entries", "local DNS" or
"DNS rewrite" and map server.growatt.com to your server's IP.

Keep grott in proxy mode so it forwards everything on to the real Growatt
servers -- your app and the portal keep working exactly as before, and you
get a local copy on the way past.

To undo: remove the entry and restart the DNS service. Nothing on the
inverter or the datalogger was changed, so there is nothing else to revert.
"""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--grott-host", default="127.0.0.1",
                    help="where grott runs (default: this machine)")
    ap.add_argument("--grott-port", type=int, default=5279,
                    help="port the datalogger connects to")
    ap.add_argument("--api-port", type=int, default=5782,
                    help="grottserver API port")
    ap.add_argument("--inverter", default="",
                    help="inverter serial; blank asks grott to pick")
    ap.add_argument("--register", type=int, default=17,
                    help="register to test-read (17 = battery voltage)")
    ap.add_argument("--wait", type=int, default=420,
                    help="seconds to wait for a datalogger upload")
    args = ap.parse_args()

    print(f"\nProbing grott at {args.grott_host} "
          f"(data :{args.grott_port}, api :{args.api_port})\n")

    if not step1_grott_listening(args.grott_host, args.grott_port):
        print("Stopping: grott is not running, so nothing downstream can work.\n")
        print(DNS_HELP)
        return 1

    if not step2_data_arriving(args.grott_host, args.api_port, args.wait):
        print("Stopping: no data path yet.\n")
        print(DNS_HELP)
        return 1

    if not step3_register_read(args.grott_host, args.api_port,
                               args.inverter, args.register):
        print("Reads are not working, so writes are out of the question.\n")
        return 1

    step4_write_feasible(args.grott_host, args.api_port, args.inverter)

    print("Summary: local data and register reads are working.")
    print("Set SOLAR360_SOURCES=cloud,grott in .env and restart the collector.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
