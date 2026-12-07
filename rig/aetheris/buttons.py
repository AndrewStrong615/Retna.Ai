"""
Where button presses come from. Every source has poll() -> list of presses since the last call, and close().
A press is one of "trigger", "focus", "focus_long" (focus held ~1 s) or "quit".

    GpioButtons      the handheld's two buttons on the Pi's GPIO pins (gpiozero)
    TerminalButtons  typed lines in the terminal (Enter = trigger, f = focus, m = menu, q = quit): for trying the LCD
                     over Raspberry Pi Connect's shell before the buttons are wired
    ScriptedButtons  a fixed list of presses, one per poll (the CPU check)
    Inputs           several sources at once (e.g. GPIO buttons + the terminal)
"""

import queue
import sys
import threading

TRIGGER_PIN = 5        # BCM 5 = physical pin 29 (free: the LCD, camera and LED use none of these)
FOCUS_PIN = 6          # BCM 6 = physical pin 31
HOLD_SECONDS = 1.0     # focus held this long = "focus_long" (the menu)


class GpioButtons:
    """
    Two momentary switches, each between its GPIO pin and GND (the Pi's internal pull-up keeps the pin high
    until the switch closes it to ground: no resistor needed). The trigger is the case's lever microswitch (use its
    COM and NO legs), the focus button the 12 mm panel button.
    A short focus press is reported when it is RELEASED (so a long hold does not also count as a short press).
    """

    def __init__(self, trigger_pin=TRIGGER_PIN, focus_pin=FOCUS_PIN, hold_seconds=HOLD_SECONDS):
        from gpiozero import Button
        self.q = queue.Queue()
        self.trigger = Button(trigger_pin, pull_up=True, bounce_time=0.03)
        self.focus = Button(focus_pin, pull_up=True, bounce_time=0.03, hold_time=hold_seconds)
        self._held = False
        self.trigger.when_pressed = lambda: self.q.put("trigger")
        self.focus.when_held = self._on_held
        self.focus.when_released = self._on_released

    def _on_held(self):
        self._held = True
        self.q.put("focus_long")

    def _on_released(self):
        if not self._held:
            self.q.put("focus")
        self._held = False

    def poll(self):
        out = []
        while not self.q.empty():
            out.append(self.q.get())
        return out

    def close(self):
        self.trigger.close()
        self.focus.close()


class TerminalButtons:
    """Lines typed in the terminal: '' (Enter) = trigger, 'f' = focus, 'm' = menu, 'q' = quit."""

    MAP = {"": "trigger", "t": "trigger", "f": "focus", "m": "focus_long", "q": "quit"}

    def __init__(self):
        self.q = queue.Queue()
        print("Keys: Enter = TRIGGER, f = FOCUS, m = menu (FOCUS held), q = quit (each followed by Enter)")
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in sys.stdin:
            b = self.MAP.get(line.strip().lower())
            if b:
                self.q.put(b)
        self.q.put("quit")                         # end of input (Ctrl-D)

    def poll(self):
        out = []
        while not self.q.empty():
            out.append(self.q.get())
        return out

    def close(self):
        pass


class ScriptedButtons:
    """Presses from a list; None = no press on that poll. For the check."""

    def __init__(self, presses):
        self.presses = list(presses)

    def poll(self):
        if not self.presses:
            return []
        b = self.presses.pop(0)
        return [b] if b else []

    def close(self):
        pass


class Inputs:
    def __init__(self, *sources):
        self.sources = [s for s in sources if s is not None]

    def poll(self):
        out = []
        for s in self.sources:
            out += s.poll()
        return out

    def close(self):
        for s in self.sources:
            if hasattr(s, "close") and not hasattr(s, "show"):   # a display closes itself
                s.close()
