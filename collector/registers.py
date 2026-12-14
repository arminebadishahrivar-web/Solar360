"""Modbus register map for the Growatt SPF 6000 ES Plus (off-grid series).

The off-grid SPF/SPH families use a different map from the grid-tied
MIN/MAC/MAX inverters, which is why most Growatt Modbus tutorials produce
nonsense on this unit. These addresses come from Growatt's
"OffGrid-Modbus-RS485RS232-RTU-Protocol V0.14" and match a working
field configuration for this exact model.

Bus: 9600 baud, 8 data bits, no parity, 1 stop bit, slave id 1.
Wiring: RJ45 on the RS485 expansion port (port 17 on the bottom panel,
separate from the WiFi/GPRS dongle port) -- pin 1 = RS485B, pin 2 = RS485A.

Power and energy values are 32-bit and span two consecutive registers.
Reading only the first register of a pair is the classic failure here and
gives plausible-looking but wrong numbers.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Reg:
    name: str
    addr: int
    kind: str      # "input" or "holding"
    dtype: str     # int16 | uint16 | int32 | uint32
    scale: float
    unit: str

    @property
    def words(self) -> int:
        return 2 if self.dtype in ("int32", "uint32") else 1


# --------------------------------------------------------------- input block
# Addresses 0..40 are contiguous enough to fetch in one read.
INPUT: tuple[Reg, ...] = (
    Reg("status",      0,  "input", "int16",  1.0,   ""),
    Reg("pv1_v",       1,  "input", "int16",  0.1,   "V"),
    Reg("pv2_v",       2,  "input", "int16",  0.1,   "V"),
    Reg("pv1_w",       3,  "input", "uint32", 0.1,   "W"),
    Reg("pv2_w",       5,  "input", "uint32", 0.1,   "W"),
    Reg("buck1_a",     7,  "input", "int16",  0.1,   "A"),
    Reg("buck2_a",     8,  "input", "int16",  0.1,   "A"),
    Reg("load_w",      9,  "input", "uint32", 0.1,   "W"),
    Reg("load_va",     11, "input", "uint32", 0.1,   "VA"),
    Reg("ac_chg_w",    13, "input", "uint32", 0.1,   "W"),
    Reg("ac_chg_va",   15, "input", "uint32", 0.1,   "VA"),
    Reg("bat_v",       17, "input", "int16",  0.01,  "V"),
    Reg("soc",         18, "input", "int16",  0.1,   "%"),
    Reg("grid_v",      20, "input", "int16",  0.1,   "V"),
    Reg("line_hz",     21, "input", "int16",  0.01,  "Hz"),
    Reg("out_v",       22, "input", "int16",  0.1,   "V"),
    Reg("out_hz",      23, "input", "int16",  0.01,  "Hz"),
    Reg("inv_temp",    25, "input", "int16",  0.1,   "C"),
    Reg("dcdc_temp",   26, "input", "int16",  0.1,   "C"),
    Reg("load_pct",    27, "input", "int16",  0.1,   "%"),
    Reg("buck1_ntc",   32, "input", "int16",  0.1,   "C"),
    Reg("buck2_ntc",   33, "input", "int16",  0.1,   "C"),
    Reg("out_a",       34, "input", "int16",  0.1,   "A"),
    Reg("inv_a",       35, "input", "int16",  0.1,   "A"),
    # Grid power, signed and measured. The cloud API has no equivalent -- it
    # has to be reconstructed from load - pv - battery, which carries the
    # conversion losses as error.
    Reg("grid_w",      36, "input", "int32",  0.1,   "W"),
    Reg("grid_va",     38, "input", "uint32", 0.1,   "VA"),
)

# Second block: battery power and current, and the energy counters.
INPUT_HIGH: tuple[Reg, ...] = (
    Reg("epv_today",     48, "input", "uint32", 0.1, "kWh"),
    Reg("epv_total",     50, "input", "uint32", 0.1, "kWh"),
    Reg("eac_chg_today", 56, "input", "uint32", 0.1, "kWh"),
    Reg("eac_chg_total", 58, "input", "uint32", 0.1, "kWh"),
    Reg("ebat_dis_today", 60, "input", "uint32", 0.1, "kWh"),
    Reg("ebat_dis_total", 62, "input", "uint32", 0.1, "kWh"),
    Reg("eac_dis_today", 64, "input", "uint32", 0.1, "kWh"),
    Reg("eac_dis_total", 66, "input", "uint32", 0.1, "kWh"),
    # Signed battery power: positive = discharge.
    Reg("bat_w",         77, "input", "int32",  0.1, "W"),
    # Battery current at 0.1 A resolution. This pair is what makes automatic
    # internal-resistance extraction possible at 1 Hz.
    Reg("bat_chg_a",     83, "input", "int16",  0.1, "A"),
    Reg("bat_dis_a",     84, "input", "int16",  0.1, "A"),
    Reg("eop_dis_today", 85, "input", "uint32", 0.1, "kWh"),
    Reg("eop_dis_total", 87, "input", "uint32", 0.1, "kWh"),
)

# Lithium BMS block -- empty on a flooded lead-acid bank, kept for later.
INPUT_BMS: tuple[Reg, ...] = (
    Reg("bms_soc",   203, "input", "int16", 1.0,  "%"),
    Reg("bms_bat_v", 204, "input", "int16", 0.01, "V"),
    Reg("bms_bat_a", 205, "input", "int16", 0.1,  "A"),
    Reg("bms_temp",  206, "input", "int16", 0.1,  "C"),
)

# ------------------------------------------------------------- holding block
# The inverter's program settings, readable so the dashboard can show what the
# unit actually has set rather than what anyone remembers setting.
#
# Writing these is gated behind SOLAR360_ALLOW_WRITE and a per-program
# allowlist. Addresses for the program registers vary across firmware builds;
# the collector verifies a read-back matches the front panel before any write
# is permitted. See tools/probe_write.py.
HOLDING: tuple[Reg, ...] = (
    Reg("standby",     0,  "holding", "uint16", 1.0,  ""),
)

# Program registers: treated as unverified until probe_write.py confirms each
# one reads back the value shown on the inverter's front panel.
PROGRAM_CANDIDATES: dict[str, Reg] = {
    "P01_mode":        Reg("P01_mode",        1,  "holding", "uint16", 1.0,  ""),
    "P11_max_ac_chg":  Reg("P11_max_ac_chg",  37, "holding", "uint16", 1.0,  "A"),
    "P12_back_to_grid": Reg("P12_back_to_grid", 38, "holding", "uint16", 0.1, "V"),
    "P13_back_to_bat": Reg("P13_back_to_bat", 39, "holding", "uint16", 0.1,  "V"),
    "P14_chg_source":  Reg("P14_chg_source",  40, "holding", "uint16", 1.0,  ""),
}

# Inverter system-status codes (register 0, input).
STATUS_TEXT: dict[int, str] = {
    0: "Standby",
    1: "Fault",
    2: "Discharge",
    3: "Fault",
    4: "Flash",
    5: "PV charging",
    6: "AC charging",
    7: "PV and AC charging",
    8: "Battery test",
    9: "PV charging and discharging",
}


def decode(words: list[int], reg: Reg) -> float | None:
    """Turn raw Modbus words into a scaled value.

    `words` is the slice belonging to this register: one word for 16-bit,
    two for 32-bit (big-endian, high word first).
    """
    if not words or any(w is None for w in words):
        return None
    if reg.dtype in ("int32", "uint32"):
        if len(words) < 2:
            return None
        raw = (words[0] << 16) | words[1]
        if reg.dtype == "int32" and raw >= 0x8000_0000:
            raw -= 0x1_0000_0000
    else:
        raw = words[0]
        if reg.dtype == "int16" and raw >= 0x8000:
            raw -= 0x1_0000
    return raw * reg.scale
