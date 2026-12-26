"""
Light safety for the bench rig and the Aetheris handheld: an exposure ESTIMATE against the ophthalmic light-hazard
standards, a per-eye light BUDGET enforced in software, a light LOG, and a SELF-TEST of the hardware flash timer.

MODEL EYE ONLY. Nothing here clears the rig for a human eye. The numbers below are design estimates from catalogue
values and stated worst-case assumptions; they are not measurements, and the limit values come from secondary sources
(the standards themselves are paywalled). Before any person looks into the rig, a qualified lab must measure it to
ISO 15004-2 / ANSI Z80.36 (spectroradiometer, radiance and irradiance at the eye position), an adult mentor and an
approved study protocol (IRB) must be in place. rig/PI_SETUP.md section 10 has the wiring, the parts and what to measure.

Why the eye needs this
----------------------
Light that reaches the retina can hurt it in two ways:
  * photochemical ("blue light") damage: adds up over time, like a sunburn. What counts is the DOSE: irradiance on the
    retina x seconds, weighted by A(lambda) (blue and violet count most). The standards give a ceiling per exam.
  * thermal damage: the retina heats up. What counts is the irradiance (power per area), weighted by R(lambda).
The rig's white LED is shone through the 30 D lens into the pupil, so most of its light that enters the eye lands on
the retina. That is what an indirect ophthalmoscope does too; such instruments are "Group 2" (a potential hazard, so
the maker states a maximum exposure time). A white aiming light does NOT make you blink in time, and with a dilated
pupil nothing stops it, so the light must be limited by the device itself.

How the limit is kept, layer by layer (each layer works even if the ones after it fail)
--------------------------------------------------------------------------------------
  1. Current limit (hardware). A two-transistor constant-current sink holds the flash LED at ~9 mA (Vbe / 68 Ohm)
     whatever the supply does, and series resistors cap it at ~20 mA (the LED's rating) even with every transistor
     shorted. The aiming light has its own path through 10 kOhm: ~0.25 mA (~1/20 of the flash's light), so a stuck
     aiming light can never be bright.
  2. Time limit (hardware). A dual 555 timer: timer A lets the flash be on for at most ~1.1 s after GPIO12 rises, then
     cuts it even if the GPIO stays high (the Pi hung); timer B then locks the flash out for ~2.0 s, so even a
     runaway program toggling the pin can light the flash at most ~45 % of the time.
  3. Software budget (this file, SafeLights): every second of light is counted per eye (per print on the bench), as
     estimated retinal dose; a flash or aiming period that would go over the budget is refused; the flash is switched
     off by a watchdog after 0.7 s (below the hardware's 1.1 s), aiming after 60 s; every period of light is logged.
  4. Self-test (this file, `hwtest`): at start-up the Pi checks that timer A really cuts the flash and timer B really
     locks it out, by reading the timer's output back on GPIO26, and refuses the flash until the test has passed.

Commands
--------
  python rig/light_safety.py estimate [--board safe|v1] [--measured-luminance CD_M2 --at-ma MA]
                                      [--measured-power-mw P --spot-mm D --at-ma MA] [--json out.json]
      the exposure estimate as a table (what each light does to the retina, against each limit, and the budget)
  python rig/light_safety.py hwtest [--flash-pin 12 --sense-pin 26]
      on the Pi with the light-safety board: measure timer A (max on-time) and timer B (lock-out); writes
      ~/.aetheris/light_selftest.json. Point the device at a wall (the LED flashes for ~1 s).
  python rig/light_safety.py ledger [--subject S001]
      the light each eye/print got in the last 24 h (from ~/.aetheris/light_ledger.csv)
  python rig/light_safety.py check
      CPU checks with pretend lights and a pretend clock (also in selftest.py)

Used by: rig/capture.py (with_hardware wraps the lights in SafeLights), rig/pi_screen.py live, rig/aetheris (engines).
"""

import argparse
import csv
import json
import math
import os
import sys
import threading
import time

import numpy as np

# ---------------------------------------------------------------------------------------------------------
# 1. The LED and the circuit (catalogue values; MEASURE the starred ones on the real board)
# ---------------------------------------------------------------------------------------------------------

LED = {
    "part": "Adafruit #754 Super Bright White 5 mm LED (25 pack)",
    "vf_typ_v": 3.0,                # forward voltage at 20 mA (Adafruit / DigiKey listing)
    "test_ma": 20.0,                # the current the catalogue values are given at
    "max_ma": 20.0,                 # maximum continuous current
    "iv_min_mcd": 15000,            # MINIMUM luminous intensity at 20 mA
    "half_angle_deg": 12.0,         # viewing angle +-12 degrees (half intensity)
    "source": "Adafruit product page 754 and DigiKey listing; no manufacturer datasheet was found",
}

# Worst-case design assumptions where the catalogue says nothing. Each one makes the estimate HIGHER than likely:
DESIGN = {
    "iv_worst_factor": 2.0,         # catalogue gives a minimum only: assume up to 2x (30 cd)
    "emitter_mm2": 0.09,            # brightest possible source: all light from a 0.3 x 0.3 mm die. A real phosphor
                                    # LED glows over its whole ~0.8 mm cup (~0.5 mm2), ~5x dimmer per area
    "current_exponent": 0.85,       # light ~ current^0.85: small LEDs are a bit more efficient at low current
    "pupil_mm": 7.0,                # a fully dilated pupil (the standards' worst case)
    "eye_focal_mm": 17.0,           # the eye's effective focal length (ICNIRP / ISO convention)
    "ocular_transmission": 0.9,     # share of light reaching the retina
    "polarizer": 1.0,               # the crossed polarizer on the LED passes ~0.4; NOT counted (it could fall off)
    "corneal_spot_mm": 2.0,         # the LED's image near the pupil (30 D lens): smaller = more corneal irradiance
}

# The light-safety board (rig/PI_SETUP.md section 10) and the v1 wiring (section 1). Currents at their WORST case:
V_SUPPLY_MAX = 5.25                 # the Pi's 5 V rail, upper end
VF_MIN = 2.8                        # an LED's lowest forward voltage at low current (worst case: more current)
VBE_MAX = 0.70                      # the limiter's turn-on voltage, upper end (0.55-0.70 V over temperature)
R_SENSE = 68.0                      # sets the flash current: Vbe / R_sense = 0.62 / 68 = 9.1 mA (8.1-10.3 mA)
R_BACKSTOP = 47.0                   # in series with the LED: caps the current if every transistor shorts
R_AIM = 10000.0                     # the aiming path: ~0.25 mA (~1/20 of the flash's light)
R_V1 = 220.0                        # v1 wiring: one 220 Ohm resistor, PWM-dimmed to 5 % for aiming (was 25 %)
TIMER_ON_S = 1.1 * 100e3 * 10e-6    # timer A: 1.1 R C = 1.1 s (+-20 % with an electrolytic capacitor)
TIMER_OFF_S = 1.1 * 180e3 * 10e-6   # timer B: 2.0 s lock-out
TIMER_TOLERANCE = 0.2

BOARDS = {
    # flash_ma: worst-case flash current; aim_ma: worst-case aiming current; aim_duty: share of time the aiming
    # current flows (PWM on v1); fault_ma: current with every transistor shorted (resistors only).
    "safe": {"flash_ma": VBE_MAX / R_SENSE * 1000,
             "aim_ma": (V_SUPPLY_MAX - 2.6) / (R_AIM + R_BACKSTOP) * 1000, "aim_duty": 1.0,
             "fault_ma": (V_SUPPLY_MAX - VF_MIN - 0.1) / (R_BACKSTOP + R_SENSE) * 1000,
             "hardware_timer": True},
    "v1": {"flash_ma": (V_SUPPLY_MAX - VF_MIN - 0.1) / R_V1 * 1000,
           "aim_ma": (V_SUPPLY_MAX - VF_MIN - 0.1) / R_V1 * 1000, "aim_duty": 0.05,   # capture.AIM_LIGHT
           "fault_ma": (V_SUPPLY_MAX - VF_MIN - 0.1) / R_V1 * 1000,
           "hardware_timer": False},
}

# ---------------------------------------------------------------------------------------------------------
# 2. The limits. Values as quoted by secondary sources (the standards are paywalled): CHECK against a purchased copy.
#    Where sources differ, the LOWER (safer) value is used.
# ---------------------------------------------------------------------------------------------------------

LIMITS = {
    "g1_photochem_W_cm2": (220e-6, "Group 1 (no hazard, continuous): A(lambda)-weighted retinal irradiance, "
                                   "ISO 15004-2:2007 as quoted; a 2024-edition draft is quoted at 440 uW/cm2"),
    "g1_thermal_W_cm2": (0.7, "Group 1: R(lambda)-weighted retinal irradiance (ISO 15004-2 / ANSI Z80.36-2021)"),
    "g1_anterior_W_cm2": (4.0, "Group 1: unweighted visible + IR irradiance on cornea and lens (ISO 15004-2)"),
    "photochem_dose_J_cm2": (2.2, "Group 2 retinal photochemical dose ceiling, A(lambda)-weighted, per exam: ANSI "
                                  "Z80.36-2021 Table 3 as quoted (ISO 15004-2 is quoted at 10 J/cm2)"),
    "thermal_dose_coeff": (5.0, "Group 2 retinal thermal: H <= 5.0 t^0.75 J/cm2 for 0.25-2500 s, i.e. "
                                "E <= 5.0 t^-0.25 W/cm2 (ISO 15004-2:2024 as quoted; ANSI Z80.36-2021: 6 t^0.75)"),
}

BUDGET_FRACTION = 0.2               # default per-eye budget: 20 % of the dose ceiling in 24 h
BUDGET_FRACTION_MAX = 0.5           # the software never allows more than half the ceiling, whatever is asked
BUDGET_WINDOW_H = 24.0
MAX_FLASH_S = 0.7                   # software watchdog for the flash (hardware timer A: 1.1 s, at least 0.88 s)
MIN_GAP_S = 2.5                     # wait between flashes on the safety board (hardware lock-out: 2.0 s, <= 2.4 s)
MAX_AIM_S = 60.0                    # one aiming period, at most (the screen also turns it off after 30 s idle)
RESERVE_FLASHES = 3                 # aiming may not use the budget kept for this many photos
STATE_DIR = os.path.expanduser(os.environ.get("AETHERIS_STATE", "~/.aetheris"))
LEDGER = os.path.join(STATE_DIR, "light_ledger.csv")
SELFTEST = os.path.join(STATE_DIR, "light_selftest.json")
SELFTEST_MAX_AGE_H = 24.0

# ---------------------------------------------------------------------------------------------------------
# 3. Weighting functions and the LED's spectrum
# ---------------------------------------------------------------------------------------------------------

# CIE 1924 photopic luminosity V(lambda), 10 nm steps from 380 nm (to turn candela into watts).
_V = [0.00004, 0.00012, 0.0004, 0.0012, 0.0040, 0.0116, 0.023, 0.038, 0.060, 0.091, 0.139, 0.208, 0.323, 0.503,
      0.710, 0.862, 0.954, 0.995, 0.995, 0.952, 0.870, 0.757, 0.631, 0.503, 0.381, 0.265, 0.175, 0.107, 0.061, 0.032,
      0.017, 0.0082, 0.0041, 0.0021, 0.00105, 0.00052, 0.00025, 0.00012, 0.00006, 0.00003, 0.000015]
_V_NM = [380 + 10 * k for k in range(len(_V))]
_V_NM_FULL = _V_NM[:18] + [555] + _V_NM[18:]        # add the peak, 1.0 at 555 nm
_V_FULL = _V[:18] + [1.0] + _V[18:]

# Blue-light hazard B(lambda) (ICNIRP), 5 nm steps 380-495 nm; then 10^((450 - l) / 50) to 600 nm, 0.001 to 700 nm.
_B = [0.006, 0.012, 0.025, 0.05, 0.10, 0.20, 0.40, 0.80, 0.90, 0.95, 0.98, 1.00, 1.00, 0.97, 0.94, 0.90, 0.80, 0.70,
      0.62, 0.55, 0.45, 0.40, 0.22, 0.16]
# Aphakic hazard A(lambda) (ICNIRP; ISO 15004-2 Annex A has the same shape): above B in the violet, equal from 440 nm.
_A_VIOLET = {380: 3.19, 385: 2.31, 390: 1.88, 395: 1.58, 400: 1.43, 405: 1.30, 410: 1.25, 415: 1.20, 420: 1.15,
             425: 1.11, 430: 1.07, 435: 1.03}
# Thermal hazard R(lambda) (ICNIRP 2013): 10 x B in the blue, 1.0 from 500 to 700 nm, falling in the near infrared.
_R_BLUE = [0.1, 0.13, 0.25, 0.5, 1.0, 2.0, 4.0, 8.0, 9.0, 9.5, 9.8, 10.0, 10.0, 9.7, 9.4, 9.0, 8.0, 7.0, 6.2, 5.5,
           4.5, 4.0, 2.2, 1.6]


def b_weight(nm):
    if nm < 380:
        return 0.01
    if nm < 500:
        return float(np.interp(nm, np.arange(380, 500, 5), _B))
    if nm <= 600:
        return 10 ** ((450 - nm) / 50)
    return 0.001 if nm <= 700 else 0.0


def a_weight(nm):
    if nm < 440:
        keys = sorted(_A_VIOLET)
        return float(np.interp(nm, keys + [440], [_A_VIOLET[k] for k in keys] + [1.0]))
    return b_weight(nm)


def r_weight(nm):
    if nm < 500:
        return float(np.interp(nm, np.arange(380, 500, 5), _R_BLUE))
    if nm <= 700:
        return 1.0
    return 10 ** ((700 - nm) / 500) if nm <= 1400 else 0.0


def led_spectrum(blue_nm=452.0, blue_fwhm=20.0, phosphor_nm=555.0, phosphor_fwhm=110.0, phosphor_height=0.45):
    """
    A model of a cool-white phosphor LED: a narrow blue peak (the chip) plus a broad yellow hump (the phosphor that
    turns part of the blue into yellow). Returns (nm, share of the radiant power per nm), summing to 1. A real
    spectrum (spectrometer) replaces this: the weighted shares below change by maybe +-20 %.
    """
    nm = np.arange(380.0, 781.0, 1.0)

    def peak(c, fwhm):
        return np.exp(-0.5 * ((nm - c) / (fwhm / 2.3548)) ** 2)

    s = peak(blue_nm, blue_fwhm) + phosphor_height * peak(phosphor_nm, phosphor_fwhm)
    return nm, s / s.sum()


def spectrum_numbers(nm=None, s=None):
    """Luminous efficacy (lm per optical W) and the A-, B- and R-weighted shares of the radiant power."""
    if nm is None:
        nm, s = led_spectrum()
    v = np.interp(nm, _V_NM_FULL, _V_FULL)
    return {"lm_per_W": float(683.0 * (v * s).sum()),
            "A_share": float(sum(a_weight(x) * y for x, y in zip(nm, s))),
            "B_share": float(sum(b_weight(x) * y for x, y in zip(nm, s))),
            "R_share": float(sum(r_weight(x) * y for x, y in zip(nm, s)))}


# ---------------------------------------------------------------------------------------------------------
# 4. The estimate
# ---------------------------------------------------------------------------------------------------------

def worst_case_luminance():
    """
    The brightest the LED's surface can be at 20 mA, from catalogue values. Luminous flux of a beam with half-angle
    h (Gaussian profile, sigma = h / 1.1774): flux = I0 x 2 pi sigma^2. Spread over the smallest emitting area as a
    Lambertian surface: luminance L = flux / (pi x area). Optics (the LED's own dome, the 30 D lens) can never make a
    source look brighter than this (radiance is conserved), which is what makes the bound below hold for any optics.
    """
    i0 = LED["iv_min_mcd"] / 1000 * DESIGN["iv_worst_factor"]
    sigma = math.radians(LED["half_angle_deg"]) / 1.1774
    flux_lm = i0 * 2 * math.pi * sigma ** 2
    return flux_lm / (math.pi * DESIGN["emitter_mm2"] * 1e-6), flux_lm


def estimate(board="safe", luminance_cd_m2=None, at_ma=None, power_mw=None, spot_mm=None, power_at_ma=None):
    """
    Retinal exposure of each light against each limit. Two ways to the retinal irradiance:
      (a) radiance bound, always: E_retina <= tau x L x pi (d / 2)^2 / f^2 (the pupil filled with light of the LED's
          radiance L; any real optics give less). L from the catalogue worst case, or measured (--measured-luminance).
      (b) measured power, if given: E = tau x P / (lit spot area on the model-eye print) x 2 (peak-to-mean guess).
    The larger is used. Everything is scaled to each light's worst-case current with current^0.85.
    """
    b = BOARDS[board]
    spec = spectrum_numbers()
    lum20, flux20 = worst_case_luminance()
    lum_note = "catalogue worst case"
    if luminance_cd_m2:
        lum20 = luminance_cd_m2 / scale(at_ma or LED["test_ma"])
        lum_note = f"measured {luminance_cd_m2:.3g} cd/m2 at {at_ma or LED['test_ma']} mA"
    geom = (DESIGN["pupil_mm"] / 2 / DESIGN["eye_focal_mm"]) ** 2 * math.pi

    def retinal(ma):
        """Unweighted retinal irradiance (W/cm2) at this current, upper bound."""
        radiance = lum20 * scale(ma) / spec["lm_per_W"] / 1e4          # W / (cm2 sr)
        e = DESIGN["ocular_transmission"] * radiance * geom * DESIGN["polarizer"]
        if power_mw and spot_mm:
            area = math.pi * (spot_mm / 20) ** 2                       # cm2
            e_meas = DESIGN["ocular_transmission"] * power_mw / 1000 / area * 2.0
            e = max(e, e_meas * scale(ma) / scale(power_at_ma or ma))
        return e

    def corneal(ma):
        """All the LED's light through a small spot near the pupil: irradiance on cornea and lens (W/cm2)."""
        watts = flux20 * scale(ma) / spec["lm_per_W"]
        return watts / (math.pi * (DESIGN["corneal_spot_mm"] / 20) ** 2)

    ceiling = LIMITS["photochem_dose_J_cm2"][0]
    out = {"board": board, "luminance_cd_m2_at_20ma": lum20, "luminance_source": lum_note, "spectrum": spec,
           "lights": {}}
    for name, ma, duty in (("flash", b["flash_ma"], 1.0), ("aim", b["aim_ma"], b["aim_duty"]),
                           ("fault: every transistor shorted", b["fault_ma"], 1.0)):
        e = retinal(ma)
        e_a, e_r = e * spec["A_share"], e * spec["R_share"]
        rate = e_a * duty                                  # dose per second (PWM averages the dose)
        out["lights"][name] = {
            "current_ma": ma, "duty": duty,
            "retinal_W_cm2": e, "retinal_A_W_cm2": e_a, "retinal_R_W_cm2": e_r, "dose_rate_A_W_cm2": rate,
            "corneal_W_cm2": corneal(ma),
            "x_g1_photochem": rate / LIMITS["g1_photochem_W_cm2"][0],
            "x_g1_thermal": e_r / LIMITS["g1_thermal_W_cm2"][0],                   # peak (PWM does not help heat)
            "x_thermal_at_1s": e_r / (LIMITS["thermal_dose_coeff"][0] * 1.0 ** -0.25),
            "x_g1_anterior": corneal(ma) / LIMITS["g1_anterior_W_cm2"][0],
            "seconds_to_ceiling": ceiling / rate,
        }
    out["budget_J_cm2"] = BUDGET_FRACTION * ceiling
    out["budget_flash_s"] = out["budget_J_cm2"] / out["lights"]["flash"]["dose_rate_A_W_cm2"]
    out["budget_aim_s"] = out["budget_J_cm2"] / out["lights"]["aim"]["dose_rate_A_W_cm2"]
    if b["hardware_timer"]:
        lo_off = TIMER_OFF_S * (1 - TIMER_TOLERANCE)
        hi_on = TIMER_ON_S * (1 + TIMER_TOLERANCE)
        out["hardware_max_duty"] = hi_on / (hi_on + lo_off)
        out["runaway_seconds_to_ceiling"] = ceiling / (out["lights"]["flash"]["dose_rate_A_W_cm2"]
                                                       * out["hardware_max_duty"])
    return out


def scale(ma):
    """Light output relative to the catalogue's 20 mA."""
    return (max(ma, 0.0) / LED["test_ma"]) ** DESIGN["current_exponent"]


def rates(board="safe", profile=None):
    """Dose per second (A-weighted retinal, J/cm2/s) for SafeLights: flash, and aiming at full level."""
    if profile and os.path.exists(profile):
        with open(profile) as f:
            p = json.load(f)
        est = estimate(board, p.get("luminance_cd_m2"), p.get("at_ma"), p.get("power_mw"), p.get("spot_mm"),
                       p.get("power_at_ma"))
    else:
        est = estimate(board)
    lights = est["lights"]
    return {"flash": lights["flash"]["retinal_A_W_cm2"], "aim": lights["aim"]["retinal_A_W_cm2"]}


def table(est):
    """The estimate as Markdown, for the terminal and PI_SETUP.md."""
    s = est["spectrum"]
    rows = [f"Board: {est['board']}. LED luminance at 20 mA: {est['luminance_cd_m2_at_20ma']:.3g} cd/m2 "
            f"({est['luminance_source']}). Spectrum model: {s['lm_per_W']:.0f} lm/W, A-weighted share "
            f"{s['A_share']:.3f}, R-weighted {s['R_share']:.2f}.", "",
            "| Light | Current | Retinal A-weighted (dose rate) | x Group 1 photochem | Retinal R-weighted "
            "| x Group 1 thermal | x Group 2 thermal at 1 s | Cornea x Group 1 | Seconds to the 2.2 J/cm2 ceiling |",
            "|---|---|---|---|---|---|---|---|---|"]
    for name, x in est["lights"].items():
        duty = f" x {x['duty']:.0%} PWM" if x["duty"] < 1 else ""
        rows.append(f"| {name} | {x['current_ma']:.2g} mA{duty} | {1000 * x['dose_rate_A_W_cm2']:.1f} mW/cm2 | "
                    f"{x['x_g1_photochem']:.0f} | {x['retinal_R_W_cm2']:.2f} W/cm2 | {x['x_g1_thermal']:.2f} | "
                    f"{x['x_thermal_at_1s']:.2f} | {x['x_g1_anterior']:.3f} | {x['seconds_to_ceiling']:.0f} |")
    rows += ["", f"Per-eye budget ({BUDGET_FRACTION:.0%} of the ceiling, {est['budget_J_cm2']:.2f} J/cm2 in "
                 f"{BUDGET_WINDOW_H:.0f} h): {est['budget_flash_s']:.1f} s of flash (~{est['budget_flash_s'] / 0.5:.0f} "
                 f"photos of 0.5 s) or {est['budget_aim_s']:.0f} s of aiming."]
    if "hardware_max_duty" in est:
        rows.append(f"Hardware timer: flash on at most {est['hardware_max_duty']:.0%} of the time even if the "
                    f"software runs away: the ceiling is then reached after {est['runaway_seconds_to_ceiling']:.0f} s "
                    "at the earliest (the software budget stops it long before).")
    return "\n".join(rows)


# ---------------------------------------------------------------------------------------------------------
# 5. Software limits: the per-eye budget, watchdogs and the log
# ---------------------------------------------------------------------------------------------------------

class LightRefused(RuntimeError):
    """A light was not switched on because it would break a limit (budget, self-test). The light stays off."""


LOG_COLUMNS = ["time", "epoch", "subject", "channel", "level", "seconds", "dose_J_cm2", "subject_total_J_cm2",
               "budget_J_cm2", "budget_used_pct", "note"]


class SafeLights:
    """
    Wraps capture.py's Lights (or the pretend ones) with the same methods: only(which), dim(level), close(), and
    .state / .history. Every period of light is timed, turned into an estimated retinal dose (A-weighted J/cm2: the
    rate from estimate() x seconds x level), added to the current subject's total (the eye; on the bench, the print)
    and written to the log. Refuses (LightRefused, light stays off) a flash that could push the subject over the budget,
    and cuts the flash after max_flash_s and aiming when its share of the budget is used, on a timer thread, even if
    the caller forgets to switch the light off.

    rates: {"flash": W/cm2 at full current, "aim": W/cm2 at full aiming level}. pwm_aim=True (v1 wiring): aiming dose
    scales with the PWM level; False (safety board): the aiming current is fixed by its resistor, level is ignored.
    min_gap_s: wait this long after a flash before the next one (the hardware lock-out; 0 on v1 and pretend lights).
    clock/wall/sleep/timer: injectable for the checks.
    """

    def __init__(self, inner, rates_, log_path=None, ledger_path=None, budget_fraction=BUDGET_FRACTION,
                 max_flash_s=MAX_FLASH_S, max_aim_s=MAX_AIM_S, min_gap_s=0.0, reserve_flashes=RESERVE_FLASHES,
                 pwm_aim=True, window_h=BUDGET_WINDOW_H, clock=time.monotonic, wall=time.time, sleep=time.sleep,
                 timer=None, quiet=False):
        self.inner, self.rates = inner, dict(rates_)
        self.budget = min(budget_fraction, BUDGET_FRACTION_MAX) * LIMITS["photochem_dose_J_cm2"][0]
        self.max_flash_s, self.max_aim_s, self.min_gap_s = max_flash_s, max_aim_s, min_gap_s
        self.reserve = reserve_flashes * self.rates["flash"] * max_flash_s
        self.pwm_aim, self.window_h = pwm_aim, window_h
        self.log_path, self.ledger_path = log_path, ledger_path
        self.clock, self.wall, self.sleep, self.quiet = clock, wall, sleep, quiet
        self.timer = timer or _thread_timer
        self.lock = threading.RLock()
        self.subject = "unassigned"
        self.unbudgeted = set()             # bench calibration on the model eye: logged, timed, not budgeted
        self.on = None                      # (channel, level, start, cancel function, token)
        self.last_flash_end = None
        self.token = 0
        self.totals = self._read_ledger()

    # The wrapped lights' state, so callers and checks see the same thing as before.
    @property
    def state(self):
        return self.inner.state if hasattr(self.inner, "state") else None

    @property
    def history(self):
        return self.inner.history

    def set_subject(self, subject, budgeted=True):
        """
        The eye (on the bench: the print id) the next light goes to. Ends a running light first.
        budgeted=False only for rig/capture.py's `focus` and `settings`, bench steps on the MODEL EYE (they need a
        print in place), and rig/device_test.py (a wall or a print, two flashes): their light is still timed, cut by the watchdogs and logged, but not counted against a budget.
        """
        with self.lock:
            if subject and subject != self.subject:
                self._end("subject changed")
                self.subject = str(subject)
            if not budgeted:
                self.unbudgeted.add(self.subject)

    def used(self, subject=None):
        return self.totals.get(subject or self.subject, 0.0)

    def remaining(self, subject=None):
        return self.budget - self.used(subject)

    def only(self, which):
        """which = "white" (the flash), None (all off) or "ir" (refused: no IR model, and IR does not cause a blink)."""
        with self.lock:
            self._end()
            if which is None:
                self.inner.only(None)
                return
            if which != "white":
                self.inner.only(None)
                self._log(which, 0, 0.0, 0.0, "refused: no exposure model for this light")
                raise LightRefused(f"light '{which}' has no exposure model in light_safety.py: refused")
            self._start_flash()

    def dim(self, level):
        """Aiming light at `level` (0..1); 0 = off. Returns False if refused (the light stays off)."""
        with self.lock:
            self._end()
            level = max(0.0, min(1.0, float(level)))
            if level <= 0:
                self.inner.dim(0)
                return True
            rate = self.rates["aim"] * (level if self.pwm_aim else 1.0)
            allowed = self.max_aim_s if self.subject in self.unbudgeted else min(
                self.max_aim_s, (self.remaining() - self.reserve) / rate)
            if allowed <= 0:
                self.inner.dim(0)
                self._log("aim", level, 0.0, 0.0, "refused: aiming share of the budget used (photos keep theirs)")
                self._say(f"aiming light refused for {self.subject}: its share of the light budget is used")
                return False
            self.inner.dim(level)
            self._begin("aim", level, allowed, "cut: aiming time limit or budget")
            return True

    def close(self):
        with self.lock:
            self._end()
            self.inner.close()

    # --- internals -------------------------------------------------------------------------------------------

    def _start_flash(self):
        if self.min_gap_s and self.last_flash_end is not None:
            wait = self.min_gap_s - (self.clock() - self.last_flash_end)
            if wait > 0:                    # the hardware locks the flash out after each one: wait it out
                self.sleep(wait)
        need = self.rates["flash"] * self.max_flash_s
        if self.subject not in self.unbudgeted and self.used() + need > self.budget:
            self.inner.only(None)
            self._log("flash", 1.0, 0.0, 0.0, "refused: budget")
            raise LightRefused(f"light budget for {self.subject} used: {self.used():.3f} of {self.budget:.3f} J/cm2 "
                               f"in {self.window_h:.0f} h (a flash may need {need:.3f}). No more light for this eye.")
        self.inner.only("white")
        self._begin("flash", 1.0, self.max_flash_s, "cut: software watchdog (flash longer than allowed)")

    def _begin(self, channel, level, limit_s, cut_note):
        self.token += 1
        token = self.token
        cancel = self.timer(limit_s, lambda: self._cut(token, cut_note))
        self.on = (channel, level, self.clock(), cancel, token)

    def _cut(self, token, note):
        """Timer thread: the light is still on past its limit. Switch it off and log why."""
        with self.lock:
            if self.on is None or self.on[4] != token:
                return
            self._end(note)
            self.inner.only(None)
            self._say(f"light switched off by the safety watchdog ({note})")

    def _end(self, note=""):
        if self.on is None:
            return
        channel, level, start, cancel, _ = self.on
        self.on = None
        cancel()
        seconds = max(0.0, self.clock() - start)
        rate = self.rates[channel] * (level if (channel == "flash" or self.pwm_aim) else 1.0)
        dose = rate * seconds
        self.totals[self.subject] = self.used() + dose
        if channel == "flash":
            self.last_flash_end = self.clock()
        if self.subject in self.unbudgeted:
            note = "; ".join(x for x in (note, "model-eye calibration: not budgeted") if x)
        self._log(channel, level, seconds, dose, note)

    def _log(self, channel, level, seconds, dose, note):
        now = self.wall()
        row = {"time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)), "epoch": f"{now:.3f}",
               "subject": self.subject, "channel": channel, "level": f"{level:.2f}", "seconds": f"{seconds:.3f}",
               "dose_J_cm2": f"{dose:.5f}", "subject_total_J_cm2": f"{self.used():.5f}",
               "budget_J_cm2": f"{self.budget:.4f}", "budget_used_pct": f"{100 * self.used() / self.budget:.1f}",
               "note": note}
        for path in (self.log_path, self.ledger_path):
            if path:
                _append(path, row)

    def _read_ledger(self):
        """Totals per subject over the last window_h hours, so a restart does not reset an eye's budget."""
        totals = {}
        if not self.ledger_path or not os.path.exists(self.ledger_path):
            return totals
        since = self.wall() - 3600 * self.window_h
        with open(self.ledger_path, newline="") as f:
            for r in csv.DictReader(f):
                try:
                    if float(r["epoch"]) >= since:
                        totals[r["subject"]] = totals.get(r["subject"], 0.0) + float(r["dose_J_cm2"])
                except (KeyError, ValueError):
                    continue
        return totals

    def _say(self, text):
        if not self.quiet:
            print(f"  [light safety] {text}", flush=True)


def _append(path, row):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    new = not os.path.exists(path)
    with open(path, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=LOG_COLUMNS)
        if new:
            w.writeheader()
        w.writerow(row)


def _thread_timer(seconds, fn):
    t = threading.Timer(max(0.0, seconds), fn)
    t.daemon = True
    t.start()
    return t.cancel


def protect(lights, board="v1", log_path=None, hardware=True, profile=None, budget_fraction=BUDGET_FRACTION,
            require_selftest=None):
    """
    The one call capture.py makes: wrap `lights` in SafeLights with the board's rates. hardware=False (pretend lights):
    no persistent ledger and no waiting between flashes. On the safety board with real hardware the flash also needs a
    passing `hwtest` from the last 24 h (require_selftest defaults to that).
    """
    if require_selftest is None:
        require_selftest = hardware and board == "safe"
    if require_selftest:
        ok, why = selftest_ok()
        if not ok:
            raise LightRefused(f"the light-safety board has not passed its self-test: {why}. Run "
                               "`python rig/light_safety.py hwtest` first (rig/PI_SETUP.md section 10).")
    return SafeLights(lights, rates(board, profile), log_path=log_path, ledger_path=LEDGER if hardware else None,
                      budget_fraction=budget_fraction, min_gap_s=MIN_GAP_S if (hardware and board == "safe") else 0.0,
                      pwm_aim=(board == "v1"))


# ---------------------------------------------------------------------------------------------------------
# 6. Hardware self-test (on the Pi, with the light-safety board)
# ---------------------------------------------------------------------------------------------------------

def measure_timers(out, sense, clock=time.monotonic, sleep=time.sleep, poll_s=0.001, retry_s=0.05):
    """
    out: the flash pin (on()/off()); sense: timer A's output read back (.value 0/1). Returns a dict with:
      on_s     how long timer A kept the flash on with the pin held HIGH the whole time (the cut-off)
      locked   True if a new rising edge right after the cut did NOT light it (timer B's lock-out works)
      off_s    how long after the cut a rising edge lights it again (the lock-out length)
    The LED is lit for on_s (~1 s) plus a few milliseconds at the end.
    """
    res = {"idle_low": None, "fires": False, "on_s": None, "locked": None, "off_s": None}
    out.off()
    sleep(TIMER_OFF_S * (1 + TIMER_TOLERANCE) + 0.3)         # any earlier lock-out is over
    res["idle_low"] = sense.value == 0
    t0 = clock()
    out.on()
    while sense.value == 0 and clock() - t0 < 0.05:          # timer A should start within a few ms
        sleep(poll_s)
    res["fires"] = sense.value == 1
    if not res["fires"]:
        out.off()
        return res
    while sense.value == 1 and clock() - t0 < 3.0:           # pin stays HIGH: only the timer can end it
        sleep(poll_s)
    t_cut = clock()
    res["on_s"] = t_cut - t0 if sense.value == 0 else None
    out.off()
    sleep(0.01)
    out.on()                                                 # a new edge at once: must be locked out
    sleep(0.02)
    res["locked"] = sense.value == 0
    while sense.value == 0 and clock() - t_cut < 5.0:        # keep offering edges until the lock-out ends
        out.off()
        sleep(retry_s / 2)
        out.on()
        sleep(retry_s / 2)
    res["off_s"] = clock() - t_cut if sense.value == 1 else None
    out.off()
    return res


def judge_timers(res):
    lo_on, hi_on = TIMER_ON_S * (1 - TIMER_TOLERANCE), TIMER_ON_S * (1 + TIMER_TOLERANCE)
    lo_off, hi_off = TIMER_OFF_S * (1 - TIMER_TOLERANCE), TIMER_OFF_S * (1 + TIMER_TOLERANCE) + 0.1
    checks = {
        "timer A's output low while idle": bool(res["idle_low"]),
        "a rising edge on the flash pin starts timer A": bool(res["fires"]),
        f"timer A cuts the flash with the pin still high, after {lo_on:.1f}-{hi_on:.1f} s":
            res["on_s"] is not None and lo_on <= res["on_s"] <= hi_on,
        "timer B locks the flash out right after the cut": bool(res["locked"]),
        f"the lock-out lasts {lo_off:.1f}-{hi_off:.1f} s (software waits {MIN_GAP_S} s)":
            res["off_s"] is not None and lo_off <= res["off_s"] <= hi_off,
        f"software flash limit {MAX_FLASH_S} s is below timer A": res["on_s"] is not None and MAX_FLASH_S < res["on_s"],
    }
    return checks


def selftest_ok(path=SELFTEST, max_age_h=SELFTEST_MAX_AGE_H, wall=time.time):
    if not os.path.exists(path):
        return False, "no self-test result"
    with open(path) as f:
        r = json.load(f)
    if not r.get("passed"):
        return False, "the last self-test FAILED"
    if wall() - r.get("epoch", 0) > 3600 * max_age_h:
        return False, f"the last self-test is older than {max_age_h:.0f} h"
    return True, "ok"


def cmd_hwtest(args):
    from gpiozero import DigitalInputDevice, DigitalOutputDevice
    print("Light-safety self-test. Point the device at a wall, away from any eye: the LED flashes for ~1 s.")
    out = DigitalOutputDevice(args.flash_pin, initial_value=False)
    sense = DigitalInputDevice(args.sense_pin, pull_up=False)
    try:
        res = measure_timers(out, sense)
    finally:
        out.off()
        out.close()
        sense.close()
    checks = judge_timers(res)
    for name, ok in checks.items():
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
    print(f"measured: timer A {res['on_s'] if res['on_s'] is None else round(res['on_s'], 3)} s, "
          f"lock-out {res['off_s'] if res['off_s'] is None else round(res['off_s'], 3)} s")
    passed = all(checks.values())
    record = dict(res, passed=passed, checks=checks, epoch=time.time(),
                  time=time.strftime("%Y-%m-%d %H:%M:%S"), flash_pin=args.flash_pin, sense_pin=args.sense_pin)
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w") as f:
        json.dump(record, f, indent=2)
    _append(LEDGER, {"time": record["time"], "epoch": f"{record['epoch']:.3f}", "subject": "self-test (no eye)",
                     "channel": "flash", "level": "1.00", "seconds": f"{res['on_s'] or 0:.3f}", "dose_J_cm2": "0",
                     "subject_total_J_cm2": "0", "budget_J_cm2": "0", "budget_used_pct": "0",
                     "note": "hwtest " + ("PASSED" if passed else "FAILED")})
    print(f"{'PASSED' if passed else 'FAILED'}: saved {args.out}")
    if not passed:
        print("Do not use the flash. Check the 556 wiring, the 100k/180k resistors and 10 uF capacitors "
              "(rig/PI_SETUP.md section 10).")
        sys.exit(1)


# ---------------------------------------------------------------------------------------------------------
# 7. Checks (no Pi needed)
# ---------------------------------------------------------------------------------------------------------

class _Clock:
    """A pretend clock for the checks: sleep() moves it on and fires the timers that fall due."""

    def __init__(self):
        self.t, self.timers = 1000.0, []

    def __call__(self):
        return self.t

    def sleep(self, s):
        """Moves the clock on, firing each timer at its own due time on the way (as a timer thread would)."""
        end = self.t + s
        while True:
            due = [e for e in self.timers if e[2] and e[0] <= end]
            if not due:
                break
            entry = min(due, key=lambda e: e[0])
            self.t = max(self.t, entry[0])
            entry[2] = False
            entry[1]()
        self.t = end

    def timer(self, seconds, fn):
        entry = [self.t + seconds, fn, True]
        self.timers.append(entry)

        def cancel():
            entry[2] = False
        return cancel


class _PretendTimerBoard:
    """The dual-555 board as a model: out = the flash pin, value = timer A's output (what GPIO26 reads)."""

    def __init__(self, clock, on_s=1.08, off_s=1.97, broken=None):
        self.clock, self.on_s, self.off_s, self.broken = clock, on_s, off_s, broken
        self.pin, self.a_until, self.lock_until = False, None, -1.0

    def on(self):
        if not self.pin and self.clock() >= self.lock_until and self.broken != "never_fires":
            self.a_until = self.clock() + self.on_s           # rising edge, not locked out: timer A fires
        self.pin = True

    def off(self):
        if self.a_until is not None and self.clock() < self.a_until:
            self._end_a(self.clock())                        # pin low resets timer A: lock-out starts now
        self.pin = False

    def _end_a(self, t):
        self.a_until = None
        if self.broken != "no_lockout":
            self.lock_until = t + self.off_s

    @property
    def value(self):
        if self.a_until is not None and self.clock() >= self.a_until:
            if self.broken == "stuck_high":
                return 1
            self._end_a(self.a_until)
        return 1 if (self.a_until is not None and self.pin) else 0


def _checks():
    """Returns {check name: passed}. Run by `python rig/light_safety.py check` and selftest.py."""
    import tempfile
    from contextlib import redirect_stdout
    from io import StringIO
    results = {}

    # (a) Weighting functions and spectrum: known values, and a white LED's shares in a sane range.
    results["weights: B(440)=1, B(500)=0.1, A=B from 440 nm, A(400)=1.43 > B(400), R(440)=10, R(600)=1"] = (
        abs(b_weight(440) - 1) < 1e-9 and abs(b_weight(500) - 0.1) < 1e-9 and abs(a_weight(470) - b_weight(470)) < 1e-9
        and abs(a_weight(400) - 1.43) < 1e-9 and a_weight(400) > b_weight(400) and abs(r_weight(440) - 10) < 1e-9
        and r_weight(600) == 1.0)
    sp = spectrum_numbers()
    results["spectrum model: cool-white LED 250-350 lm/W, A share 0.1-0.4, R share 1.5-4"] = (
        250 < sp["lm_per_W"] < 350 and 0.1 < sp["A_share"] < 0.4 and 1.5 < sp["R_share"] < 4)
    nm = np.arange(380.0, 781.0, 1.0)
    green = np.exp(-0.5 * ((nm - 555) / 2.0) ** 2)
    g = spectrum_numbers(nm, green / green.sum())
    results["spectrum math: a pure 555 nm line gives 683 lm/W"] = abs(g["lm_per_W"] - 683) < 3

    # (b) The estimate: the bound follows the formula, scales with current, and the boards come out as designed.
    est = estimate("safe")
    lum20, _ = worst_case_luminance()
    e_hand = (0.9 * (lum20 * scale(est["lights"]["flash"]["current_ma"]) / sp["lm_per_W"] / 1e4)
              * math.pi * (3.5 / 17) ** 2)
    v1 = estimate("v1")
    results["estimate: radiance bound = tau L pi (d/2f)^2 by hand; flash ~9-10 mA, aim ~0.25 mA, fault <= 21 mA"] = (
        abs(est["lights"]["flash"]["retinal_W_cm2"] - e_hand) < 1e-9
        and 9 < est["lights"]["flash"]["current_ma"] < 10.5 and 0.2 < est["lights"]["aim"]["current_ma"] < 0.3
        and est["lights"]["fault: every transistor shorted"]["current_ma"] <= 21)
    old_aim = v1["lights"]["flash"]["dose_rate_A_W_cm2"] * 0.25          # the v1 aiming light before 2026-12-08
    results["estimate: aiming dose rate ~5x lower than the old 25 % PWM (board ~0.26 mA path, v1 at 5 % PWM)"] = (
        old_aim > 4 * est["lights"]["aim"]["dose_rate_A_W_cm2"] and old_aim > 4 * v1["lights"]["aim"]["dose_rate_A_W_cm2"])
    meas = estimate("safe", luminance_cd_m2=lum20 * scale(10) / 5, at_ma=10)
    results["estimate: a measured luminance 5x below the worst case gives a 5x lower bound"] = (
        abs(meas["lights"]["flash"]["retinal_W_cm2"] * 5 - est["lights"]["flash"]["retinal_W_cm2"]) < 1e-9)
    big = estimate("safe", power_mw=50.0, spot_mm=1.0, power_at_ma=10)
    results["estimate: a measured power that is higher than the bound wins (larger value used)"] = (
        big["lights"]["flash"]["retinal_W_cm2"] > est["lights"]["flash"]["retinal_W_cm2"])

    # (c) SafeLights with pretend lights and a pretend clock.
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from capture import PretendLights
    with tempfile.TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
        clk = _Clock()
        log = os.path.join(tmp, "light_log.csv")
        ledger = os.path.join(tmp, "ledger.csv")
        r = {"flash": 0.10, "aim": 0.01}                  # J/cm2 per second, round numbers for the checks
        def make(**kw):
            return SafeLights(PretendLights(), r, log_path=log, ledger_path=ledger, clock=clk, wall=clk,
                              sleep=clk.sleep, timer=clk.timer, quiet=True, **kw)
        sl = make(min_gap_s=2.5)                          # budget 0.2 x 2.2 = 0.44; reserve 3 x 0.1 x 0.7 = 0.21
        sl.set_subject("S001")
        sl.only("white"); clk.sleep(0.5); sl.only(None)
        dose1 = sl.used()
        results["SafeLights: a 0.5 s flash is logged as 0.05 J/cm2 for its subject; the light is off after"] = (
            abs(dose1 - 0.05) < 1e-9 and sl.state is None and sl.history[-2:] == ["white", None])
        t_before = clk.t
        sl.only("white")
        waited = clk.t - t_before
        clk.sleep(5.0)                                    # caller "hangs" with the light on
        results["SafeLights: waits out the hardware lock-out, and the watchdog cuts a stuck flash at 0.7 s"] = (
            abs(waited - 2.5) < 1e-9 and sl.state is None and abs(sl.used() - dose1 - 0.07) < 1e-9)
        ok_aim = sl.dim(0.25)                             # 0.01 x 0.25 = 0.0025 J/cm2/s; may use 0.44 - 0.12 - 0.21
        clk.sleep(50.0)
        aim_dose = sl.used() - dose1 - 0.07
        results["SafeLights: aiming at 25 % PWM counts 25 % of the aiming rate; cut when its share is used"] = (
            ok_aim and abs(aim_dose - (0.44 - 0.12 - 0.21)) < 1e-6 and sl.state is None)
        refused = False
        try:
            while True:
                sl.only("white"); clk.sleep(0.6); sl.only(None)
        except LightRefused:
            refused = sl.state is None and sl.used() > sl.budget - 0.07
        results["SafeLights: refuses the flash once the budget could be passed; never over the budget"] = (
            refused and sl.used() <= sl.budget + 1e-9)
        results["SafeLights: aiming refused when only the photos' reserve is left"] = sl.dim(0.25) is False
        sl.set_subject("S002")
        sl.only("white"); clk.sleep(0.3); sl.only(None)
        results["SafeLights: each eye (print) has its own budget"] = abs(sl.used("S002") - 0.03) < 1e-9
        try:
            sl.only("ir")
            ir_refused = False
        except LightRefused:
            ir_refused = sl.state is None
        results["SafeLights: an IR light (no exposure model; no blink reflex) is refused"] = ir_refused
        again = make()                                    # a restart reads the ledger: budgets are not reset
        results["SafeLights: after a restart the ledger keeps each eye's total (24 h window)"] = (
            abs(again.used("S001") - sl.used("S001")) < 1e-4 and abs(again.used("S002") - 0.03) < 1e-4)
        clk.sleep(25 * 3600)
        later = make()
        results["SafeLights: the budget frees up after 24 h"] = later.used("S001") == 0.0
        fixed = make(pwm_aim=False)
        fixed.set_subject("S003")
        fixed.dim(0.25); clk.sleep(4.0); fixed.dim(0)
        results["SafeLights: on the safety board the aiming dose is fixed (level ignored)"] = (
            abs(fixed.used() - 0.04) < 1e-9)
        cal = make()
        cal.set_subject("model eye (calibration)", budgeted=False)
        cal.totals[cal.subject] = 10.0                    # far over any budget
        cal.dim(0.25); clk.sleep(100.0)
        flash_ok = True
        try:
            cal.only("white"); clk.sleep(0.2); cal.only(None)
        except LightRefused:
            flash_ok = False
        results["SafeLights: model-eye calibration is not budgeted, but aiming is still cut at 60 s and logged"] = (
            flash_ok and abs(cal.used() - 10.0 - 60 * 0.0025 - 0.02) < 1e-9)
        big_ask = make(budget_fraction=0.9)
        results["SafeLights: never more than half the ceiling, whatever budget is asked"] = (
            abs(big_ask.budget - BUDGET_FRACTION_MAX * 2.2) < 1e-9)
        with open(log) as f:
            rows = list(csv.DictReader(f))
        results["log: one row per light period, with refusals and watchdog cuts named"] = (
            set(LOG_COLUMNS) == set(rows[0]) and any("watchdog" in x["note"] for x in rows)
            and any(x["note"] == "refused: budget" for x in rows) and any(x["note"].startswith("cut:") for x in rows))

        # (d) The self-test against a model of the dual-555 board, also broken ones.
        def run(**kw):
            c = _Clock()
            board = _PretendTimerBoard(c, **kw)
            return judge_timers(measure_timers(board, board, clock=c, sleep=c.sleep))
        good = run()
        results["hwtest: a working board passes (on ~1.1 s, locked out ~2.0 s)"] = all(good.values())
        results["hwtest: a timer whose output sticks high fails"] = not all(run(broken="stuck_high").values())
        results["hwtest: a board without lock-out fails"] = not all(run(broken="no_lockout").values())
        results["hwtest: a timer that never fires fails"] = not all(run(broken="never_fires").values())
        results["hwtest: a timer far too long (3x the capacitor) fails"] = not all(run(on_s=3.0).values())
        st = os.path.join(tmp, "st.json")
        with open(st, "w") as f:
            json.dump({"passed": True, "epoch": 100.0}, f)
        results["self-test gate: needs a passing result from the last 24 h"] = (
            selftest_ok(st, wall=lambda: 100.0 + 3600)[0] and not selftest_ok(st, wall=lambda: 100.0 + 90000)[0]
            and not selftest_ok(os.path.join(tmp, "none.json"))[0])
    return results


def cmd_check(args):
    results = _checks()
    for name, ok in results.items():
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
    if not all(results.values()):
        sys.exit(1)


def cmd_estimate(args):
    est = estimate(args.board, args.measured_luminance, args.at_ma, args.measured_power_mw, args.spot_mm,
                   args.at_ma)
    print(table(est))
    print("\nESTIMATE ONLY, model eye only: not a measurement and not a clearance for human use "
          "(rig/PI_SETUP.md section 10).")
    if args.json:
        with open(args.json, "w") as f:
            json.dump(est, f, indent=2)
        print(f"Saved {args.json}")


def cmd_ledger(args):
    if not os.path.exists(LEDGER):
        sys.exit(f"no ledger yet ({LEDGER})")
    sl = SafeLights(type("Off", (), {"history": [], "state": None})(), {"flash": 1, "aim": 1}, ledger_path=LEDGER)
    for subject, total in sorted(sl.totals.items()):
        if args.subject and subject != args.subject:
            continue
        print(f"{subject:24s} {total:.4f} J/cm2  ({100 * total / sl.budget:.0f} % of the {sl.budget:.2f} J/cm2 budget)")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("estimate", help="retinal exposure of each light against the limits (design estimate)")
    e.add_argument("--board", choices=list(BOARDS), default="safe")
    e.add_argument("--measured-luminance", type=float, default=None, help="LED luminance in cd/m2 (meter)")
    e.add_argument("--measured-power-mw", type=float, default=None,
                   help="optical power through a 7 mm hole at the eye position (power meter), mW")
    e.add_argument("--spot-mm", type=float, default=None, help="diameter of the lit area on the model-eye print")
    e.add_argument("--at-ma", type=float, default=None, help="LED current during the measurement (multimeter)")
    e.add_argument("--json", default=None)
    h = sub.add_parser("hwtest", help="on the Pi: test the hardware flash timer and lock-out")
    h.add_argument("--flash-pin", type=int, default=12)
    h.add_argument("--sense-pin", type=int, default=26, help="timer A's output through the 10k/18k divider")
    h.add_argument("--out", default=SELFTEST)
    lg = sub.add_parser("ledger", help="light per eye/print in the last 24 h")
    lg.add_argument("--subject", default=None)
    sub.add_parser("check", help="CPU checks with pretend lights and a pretend timer board")
    args = p.parse_args()
    {"estimate": cmd_estimate, "hwtest": cmd_hwtest, "ledger": cmd_ledger, "check": cmd_check}[args.cmd](args)


if __name__ == "__main__":
    main()
