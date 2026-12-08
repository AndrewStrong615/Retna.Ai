"""
Optional sound cues for auto-capture, so the screen does not have to be watched while lining up (a parking sensor:
the closer to a lock, the faster the ticks).

    phase (autocapture)     sound
    search / swap           silence
    guide                   a short 1.0 kHz tick; the pause shrinks from ~0.9 s (far off) to ~0.2 s (nearly there)
    hold                    quick 1.4 kHz ticks (every 0.12 s): "hold it"
    fire                    a rising two-note chirp (1.5 -> 2.0 kHz): the photo is being taken

Where the sound goes (`--beep`):
    off      nothing (the default: a quiet bench)
    buzzer   a passive piezo buzzer on a GPIO pin (default GPIO23, physical pin 16, to GND; rig/PI_SETUP.md
             section 11), driven by gpiozero's PWM at the tone's frequency. A passive buzzer, not an active one: an
             active buzzer has its own fixed tone and ignores the frequency.
    audio    the Pi's sound output (3.5 mm jack / USB speaker) via `aplay`, with the tone made here as raw samples.
    record   nothing audible: the tones are only listed (time, Hz, ms); the demo video and the checks use it.

Each tone is played on its own small thread, so the preview never waits for a beep.
"""

import math
import queue
import struct
import subprocess
import threading
import time

TICK_HZ, HOLD_HZ, FIRE_HZ = 1000, 1400, (1500, 2000)
TICK_MS, HOLD_MS, FIRE_MS = 25, 20, (60, 90)
BUZZER_PIN = 23              # BCM; physical pin 16 (free: LCD 25/27/18/SPI0, buttons 5/6, LED 12, aim 13, read-back 26, halo SPI1)
RATE = 22050                 # samples per second for `audio` / `record` (plenty for 1-2 kHz tones)


def interval(closeness):
    """Pause between guide ticks, from 0.9 s (closeness 0) down to 0.2 s (closeness 1)."""
    return 0.9 - 0.7 * max(0.0, min(1.0, closeness))


class Beeper:
    """Turns autocapture states into tones. sink(hz, ms) plays one tone (must not block for long)."""

    def __init__(self, sink):
        self.sink = sink
        self.next_t = 0.0
        self.phase = None

    def update(self, state, now):
        phase = state["phase"]
        if phase != self.phase:                    # a new phase starts its rhythm at once
            self.next_t = now
            if phase == "fire" and state.get("fire"):
                for hz, ms in zip(FIRE_HZ, FIRE_MS):
                    self.sink(hz, ms)
            self.phase = phase
        if phase in ("search", "swap", "fire") or now < self.next_t:
            return
        if phase == "hold" and state.get("cue") != "manual":
            self.sink(HOLD_HZ, HOLD_MS)
            self.next_t = now + 0.12
        else:
            self.sink(TICK_HZ, TICK_MS)
            self.next_t = now + interval(state.get("closeness", 0.0))


class _Player:
    """Plays queued (hz, ms) tones one after another on a background thread."""

    def __init__(self, play):
        self.play, self.q = play, queue.Queue(maxsize=8)
        threading.Thread(target=self._run, daemon=True).start()

    def __call__(self, hz, ms):
        try:
            self.q.put_nowait((hz, ms))
        except queue.Full:                         # never let sound pile up behind the picture
            pass

    def _run(self):
        while True:
            hz, ms = self.q.get()
            try:
                self.play(hz, ms)
            except Exception as e:                 # a missing speaker must never stop the device
                print(f"[beep] {type(e).__name__}: {e}", flush=True)


def buzzer_sink(pin=BUZZER_PIN):
    from gpiozero import PWMOutputDevice
    dev = PWMOutputDevice(pin, frequency=1000, initial_value=0)

    def play(hz, ms):
        dev.frequency = hz
        dev.value = 0.5                            # a square wave: half the time high
        time.sleep(ms / 1000)
        dev.value = 0
    return _Player(play)


def tone_samples(hz, ms, rate=RATE, volume=0.35):
    """One tone as 16-bit samples, with 4 ms fades at both ends (no clicks)."""
    n = int(rate * ms / 1000)
    fade = max(1, int(rate * 0.004))
    out = []
    for i in range(n):
        env = min(1.0, i / fade, (n - 1 - i) / fade)
        out.append(int(32767 * volume * env * math.sin(2 * math.pi * hz * i / rate)))
    return out


def audio_sink():
    def play(hz, ms):
        data = struct.pack(f"<{int(RATE * ms / 1000)}h", *tone_samples(hz, ms))
        subprocess.run(["aplay", "-q", "-f", "S16_LE", "-r", str(RATE), "-c", "1"], input=data, check=False,
                       timeout=2)
    return _Player(play)


class RecordSink:
    """Lists the tones with the time they were asked for: [(t, hz, ms)]."""

    def __init__(self, clock=time.monotonic):
        self.tones, self.clock = [], clock

    def __call__(self, hz, ms):
        self.tones.append((self.clock(), hz, ms))


def make(kind, pin=BUZZER_PIN):
    """'off' -> None; 'buzzer' / 'audio' / 'record' -> a Beeper."""
    if kind in (None, "off"):
        return None
    sink = {"buzzer": lambda: buzzer_sink(pin), "audio": audio_sink, "record": RecordSink}[kind]()
    return Beeper(sink)


def write_wav(path, tones, seconds, t0=0.0, rate=RATE):
    """A WAV file with `tones` [(t, hz, ms)] placed at t - t0 (the demo video's sound track)."""
    import wave
    n = int(seconds * rate)
    buf = [0] * n
    for t, hz, ms in tones:
        start = int((t - t0) * rate)
        for i, v in enumerate(tone_samples(hz, ms, rate)):
            if 0 <= start + i < n:
                buf[start + i] = max(-32767, min(32767, buf[start + i] + v))
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(struct.pack(f"<{n}h", *buf))


def checks():
    results = {}
    rec = RecordSink(clock=lambda: 0.0)
    b = Beeper(rec)
    ticks = []
    for phase, close, cue in (("guide", 0.0, "left"), ("guide", 1.0, "left"), ("hold", 1.0, "hold")):
        b2 = Beeper(RecordSink(clock=lambda: 0.0))
        for k in range(60):                        # 3 s at 20 updates a second
            b2.update({"phase": phase, "closeness": close, "cue": cue}, k / 20)
        ticks.append(len(b2.sink.tones))
    b.update({"phase": "search", "closeness": 0}, 0.0)
    b.update({"phase": "fire", "fire": True, "closeness": 1}, 0.1)
    b.update({"phase": "fire", "fire": False, "closeness": 1}, 0.2)
    results["beeps: silent with no image, ticks speed up nearer a lock, quick ticks while holding, one chirp on fire"] = (
        ticks[0] < ticks[1] < ticks[2] and ticks[0] >= 3 and [hz for _, hz, _ in rec.tones] == list(FIRE_HZ))
    s = tone_samples(1000, 20)
    results["beeps: a tone is the right length and fades in and out (no click)"] = (
        len(s) == int(RATE * 0.02) and abs(s[0]) < 50 and abs(s[-1]) < 300 and max(s) > 10000)
    return results
