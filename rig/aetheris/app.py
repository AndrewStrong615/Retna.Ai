"""
The Aetheris UI's state machine: which screen is up and what the two buttons do there.

Buttons (the handheld has two: the TRIGGER under the index finger and the FOCUS button under the thumb):

    screen      TRIGGER                       FOCUS (short)            FOCUS held ~1 s
    boot        -                             -                        -
    aim         take the photo                aiming light off / on    menu
    ready       take the photo                session summary          menu
    analysing   - (busy)                      -                        -
    result      next print (RETAKE: shoot     retake this print        menu (also: Heat map on/off)
                the same print again)
    menu        choose                        next item                close
    summary     back                          back                     menu
    message     the hint on the screen        back                     menu

Web results page (optional, `web` = a rig/results_web.ResultsWeb): the app tells it each step (ready -> idle,
shooting -> scanning, the photo once prepared, the answer), and takes the eye picked on the page for each shot. A
problem with the page never stops the device: it is printed and ignored.

Threads: the engine's slow work (loading the model, taking and scoring a photo, ~1.8 s on the Pi 4) runs on a
worker thread, so the screen keeps animating. The worker never touches the app's state: it puts messages on a
queue, and update() (main thread) applies them. All screen changes therefore happen on one thread.

Aiming (aim.py): with an engine that can aim, "aim" replaces "ready": the live camera picture with a ring to line the
print up in, under a dimmed light. Leaving the screen (shot, menu) switches the light off; coming back switches it on.
After `aim_timeout` seconds without a button press the light goes off by itself and the screen shows PAUSED (FOCUS =
aim again). The session summary is in the menu (hold FOCUS).

Auto-capture (autocapture.py, `auto=True`): on the aim screen the device guides (one cue at a time, arrow, optional
beeps) and takes the photo ITSELF once the image is lined up, sharp and still for a moment: the same shot as TRIGGER
(analysing -> result), marked "auto". TRIGGER still shoots by hand at any time. Someone lining up (an image in view)
counts as activity, so the aiming light does not time out under their hands. After an answer, the next print's
auto-capture waits until the old print is taken out (the picture goes dark), so it is never photographed twice; a
RETAKE answer instead goes back to aiming the SAME print, armed (TRIGGER), and auto-capture retakes it once lined up.
The menu switches auto-capture off and on (then the guidance stays, and TRIGGER shoots).
"""

import queue
import re
import subprocess
import threading
import time

from . import screens
from .aim import AIM_TIMEOUT
from .autocapture import AutoCapture
from .engines import EngineError

BUTTONS = ("trigger", "focus", "focus_long", "quit")


def next_print_id(pid):
    """S017 -> S018, P009 -> P010, U1 -> U2; an id without a number at the end gets _2 (A -> A_2)."""
    m = re.match(r"^(.*?)(\d+)$", pid)
    if not m:
        return pid + "_2"
    head, num = m.groups()
    return f"{head}{int(num) + 1:0{len(num)}d}"


class App:
    def __init__(self, engine, first_id="P001", names=None, allow_shutdown=False, mode="", web=None, aim=True,
                 aim_timeout=AIM_TIMEOUT, auto=False, beeper=None):
        self.engine = engine
        self.can_aim = aim and getattr(engine, "can_aim", False)
        # point-and-shoot (autocapture.py): only with the live preview; beeper = beeper.Beeper or None
        self.auto = AutoCapture(beeper=beeper) if auto and self.can_aim else None
        self._arm = True                    # auto-capture of the next aiming: True at once / False after a swap
        self.aim_timeout = aim_timeout
        self.aiming = False                 # the aiming light and preview are on
        self.last_press = time.monotonic()
        self.web = web                      # rig/results_web.ResultsWeb or None
        self.names = list(names or [])
        self.pid = self.names.pop(0) if self.names else first_id
        self.allow_shutdown, self.mode = allow_shutdown, mode
        self.inbox = queue.Queue()          # worker thread -> main thread
        self.results = []                   # this session's Results
        self.show_heat = True               # result screen: the photo with the heat map (menu: Heat map on/off)
        self.show_marks = True              # ... or with lesion rings, when the engine gives them (`--marks`)
        self.done = False
        self.retake = False                 # the next shot is the same print again
        self.busy = False                   # the worker is loading or shooting
        self.started = False
        self.shutdown = False               # set when the user chose "Shut down" in the menu
        self.version = 0                    # bumped on every change: the runner redraws static screens only then
        self.t0 = time.monotonic()
        self._set("boot", {"status": "Starting"})
        self._work(self._start_engine)

    # ---- what the screen shows -------------------------------------------------------------------------
    def _set(self, screen, data, back=None):
        self.screen, self.data = screen, dict(data)
        self.data.setdefault("count", len(self.results))
        self.data.setdefault("mode", self.mode)
        if back is not None:
            self.back = back
        self.version += 1
        self._sync_aim()

    def _sync_aim(self):
        """Aiming light + preview on exactly while the aim screen is up and not paused (engine.aim never blocks)."""
        want = self.screen == "aim" and self.data.get("live", False)
        if want != self.aiming:
            self.aiming = want
            if want and hasattr(self.engine, "set_subject"):
                self.engine.set_subject(self.pid)       # the aiming light counts against this print's light budget
            if want and self.auto is not None:
                self.engine.aim(True, arm=self._arm)     # None = keep (the light was only off for a moment)
                self._arm = None
            else:
                self.engine.aim(want)
            if want:
                self.last_press = time.monotonic()      # a fresh timeout every time aiming starts

    def view(self, now):
        """(screen name, data, animating) for the runner. Animated screens are redrawn every frame."""
        if self.screen == "analysing":
            self.data["elapsed"] = now - self.shot_started
        if self.screen == "aim" and self.aiming:
            if now - self.last_press > self.aim_timeout:     # nobody pressed anything: light off by itself
                self.data["live"] = False
                self.version += 1
                self._sync_aim()
            else:
                self.data.update(self.engine.aim_view())
                a = self.data.get("auto")
                if a and a["phase"] in ("guide", "hold"):    # someone is lining up: keep the light on
                    self.last_press = now
                self.data["left_s"] = self.aim_timeout - (now - self.last_press)
                if self.data.get("error"):                    # the camera failed while aiming: stop, say so
                    self.data["live"] = False
                    self.version += 1
                    self._sync_aim()
                elif a and a["phase"] == "fire" and not self.busy:
                    self._shoot_now(auto=True, t_lock=a.get("t"))   # lined up, sharp, still: the device shoots
        animating = self.screen in ("boot", "ready", "analysing") or (self.screen == "aim" and self.aiming)
        return self.screen, self.data, animating

    def render(self, now):
        name, data, _ = self.view(now)
        return screens.render(name, data, now - self.t0)

    def expected_seconds(self):
        secs = [r.seconds for r in self.results[-10:]]
        return sum(secs) / len(secs) if secs else 1.8

    def _tell_web(self, method, *args, **kw):
        """Pass one step to the web results page; never let the page stop the device."""
        if self.web is None:
            return
        try:
            getattr(self.web, method)(*args, **kw)
        except Exception as e:
            print(f"[web] {method} failed: {type(e).__name__}: {e}", flush=True)

    def _ready(self):
        """Waiting for the next shot: the live aiming screen if the engine can aim, else the plain ready screen."""
        self._tell_web("idle", self.pid)
        last = self.results[-1] if self.results else None
        data = {"print_id": self.pid, "retake": self.retake,
                "last": {"print_id": last.print_id, "answer": last.answer} if last else None}
        if self.can_aim:
            self._set("aim", dict(data, live=True))
        else:
            self._set("ready", data)

    # ---- the worker thread -----------------------------------------------------------------------------
    def _work(self, fn, *args):
        self.busy = True

        def run():
            try:
                fn(*args)
            except EngineError as e:
                self.inbox.put(("error", e.title, e.message))
            except Exception as e:                      # anything else: show it rather than freeze
                self.inbox.put(("error", type(e).__name__, str(e)))
            finally:
                self.inbox.put(("idle",))
        threading.Thread(target=run, daemon=True).start()

    def _start_engine(self):
        self.engine.start(lambda text: self.inbox.put(("status", text)))
        self.inbox.put(("started",))

    def _shoot(self, pid, eye="", auto=False, t_lock=None):
        stage = lambda stage, photo=None: self.inbox.put(("stage", stage, photo))   # noqa: E731
        if auto or self.auto is not None:             # engines that know auto-capture (both built-in ones)
            res = self.engine.shoot(pid, stage, eye=eye, auto=auto, t_lock=t_lock)
        else:
            res = self.engine.shoot(pid, stage, eye=eye)
        self.inbox.put(("result", res))

    def update(self):
        """Apply what the worker reported since the last call (main thread)."""
        while True:
            try:
                msg = self.inbox.get_nowait()
            except queue.Empty:
                return
            kind = msg[0]
            if kind == "status" and self.screen == "boot":
                self._set("boot", {"status": msg[1]})
            elif kind == "started":
                self.started = True
                if self.auto is not None and hasattr(self.engine, "use_auto"):
                    self.engine.use_auto(self.auto)
                self._ready()
            elif kind == "stage" and self.screen == "analysing":
                self.data["stage"] = msg[1]
                if msg[2] is not None:
                    self.data["photo"] = msg[2]
                    self._tell_web("scanning", self.data["print_id"], msg[2], f"{self.data['print_id']}_preview")
                self.version += 1
            elif kind == "result":
                res = msg[1]
                self.results.append(res)
                self.retake = res.answer == "retake"   # a retake keeps the same print id
                self._set("result", {"result": res.as_view(), "show_heat": self.show_heat,
                                     "show_marks": self.show_marks})
                if self.web is not None:
                    self._tell_web("result", res.answer, res.print_id, res.frame, res.reason, res.score,
                                   self.web.views_text(res.views_agree, res.views_same_side), res.eye, res.photo,
                                   res.seconds)
            elif kind == "error":
                hint = ("TRIGGER", "back") if self.started else ("TRIGGER", "try again")
                self._set("message", {"tone": "error", "title": msg[1], "lines": [msg[2]], "hint": hint})
            elif kind == "idle":
                self.busy = False

    # ---- buttons -----------------------------------------------------------------------------------------
    def handle(self, button):
        self.last_press = time.monotonic()                 # any press keeps the aiming light on
        if button == "quit":
            self.done = True
            return
        if self.busy or self.screen in ("boot", "analysing"):
            return                                         # busy: presses are ignored, not queued
        if button == "focus_long":
            if self.screen == "menu":
                self._close_menu()
            else:
                self._open_menu()
            return
        getattr(self, f"_on_{self.screen}")(button)

    def _shoot_now(self, auto=False, t_lock=None):
        self.shot_started = time.monotonic()
        self._set("analysing", {"print_id": self.pid, "stage": "capture", "photo": None, "elapsed": 0.0,
                                "expected": self.expected_seconds(), "auto_shot": auto})
        eye = self.web.eye if self.web is not None else ""     # the eye picked on the page, for this shot
        self._tell_web("scanning", self.pid)
        self._work(self._shoot, self.pid, eye, auto, t_lock)

    def _advance(self):
        """The next print: the next name from --names, else the id counted up."""
        self.pid = self.names.pop(0) if self.names else next_print_id(self.pid)
        self.retake = False
        self._arm = False                                  # auto-capture: wait until the old print is taken out

    def _on_ready(self, button):
        if button == "trigger":
            self._shoot_now()
        elif button == "focus":
            self._show_summary()

    def _on_aim(self, button):
        if button == "trigger":
            self._shoot_now()                              # _set("analysing") switches the aiming light off
        elif button == "focus":                            # aiming light off / on (after a camera error: try again)
            self.data["live"] = not self.data.get("live", False)
            if self.data["live"]:
                for k in ("error", "m", "fps"):
                    self.data.pop(k, None)
            self.version += 1
            self._sync_aim()

    def _on_result(self, button):
        ans = self.results[-1].answer
        if button == "trigger":
            if ans == "retake" and self.auto is not None and self.auto.enabled and self.can_aim:
                self._arm = True                           # back to aiming the same print; auto retakes it
                self._ready()
            elif ans == "retake":
                self._shoot_now()                          # same print, straight away (it is still in place)
            else:
                self._advance()
                self._ready()
        elif button == "focus" and ans != "retake":       # retake this print on purpose
            self.retake = True
            self._arm = True
            self._ready()

    def _show_summary(self):
        counts = {}
        for r in self.results:
            counts[r.answer] = counts.get(r.answer, 0) + 1
        secs = [r.seconds for r in self.results]
        self._set("summary", {"counts": counts, "avg_seconds": sum(secs) / len(secs) if secs else None,
                              "session": getattr(self.engine, "session_name", "")})

    def _on_summary(self, button):
        self._ready()

    # ---- menu ---------------------------------------------------------------------------------------------
    def _menu_items(self):
        items = []
        if self.started:
            items += ["Session summary", "Skip to next print"]
        if getattr(self.engine, "heat_available", False):
            items.append(f"Heat map: {'on' if self.show_heat else 'off'}")   # where the model looked
        if getattr(self.engine, "marks_available", False):
            items.append(f"Lesion marks: {'on' if self.show_marks else 'off'}")   # what it found (rings per kind)
        if self.auto is not None:
            items.append(f"Auto-capture: {'on' if self.auto.enabled else 'off'}")
        items.append("Shut down" if self.allow_shutdown else "Quit")
        return items + ["Close menu"]

    def _open_menu(self):
        self.menu_from = (self.screen, self.data)
        self._set("menu", {"items": self._menu_items(), "selected": 0})

    def _close_menu(self):
        screen, data = self.menu_from
        self._set(screen, data)

    def _on_menu(self, button):
        items, sel = self.data["items"], self.data["selected"]
        if button == "focus":
            self.data["selected"] = (sel + 1) % len(items)
            self.version += 1
            return
        choice = items[sel]
        if choice == "Session summary":
            self._show_summary()
        elif choice == "Skip to next print":
            self._advance()
            self._ready()
        elif choice.startswith("Auto-capture"):
            self.auto.enabled = not self.auto.enabled
            self._close_menu()
        elif choice.startswith(("Heat map", "Lesion marks")):
            if choice.startswith("Heat map"):
                self.show_heat = not self.show_heat
            else:
                self.show_marks = not self.show_marks
            screen, data = self.menu_from
            if screen == "result":
                data = dict(data, show_heat=self.show_heat, show_marks=self.show_marks)
            self.menu_from = (screen, data)
            self._close_menu()
        elif choice in ("Shut down", "Quit"):
            verb = "Shut down" if choice == "Shut down" else "Quit"
            self._set("message", {"tone": "warn", "title": f"{verb}?",
                                  "lines": ["Answers are already saved. Wait for the screen to go dark "
                                            "before unplugging." if self.allow_shutdown else
                                            "Answers are already saved."],
                                  "hint": ("TRIGGER", verb.lower()), "confirm": choice})
        else:
            self._close_menu()

    def _on_message(self, button):
        confirm = self.data.get("confirm")
        if confirm and button == "trigger":
            self._set("message", {"title": "Shutting down" if confirm == "Shut down" else "Goodbye",
                                  "lines": ["Wait for the green light on the Pi to stop blinking before "
                                            "unplugging."] if confirm == "Shut down" else []})
            self.shutdown = confirm == "Shut down"
            self.done = True
            return
        if confirm:                                         # FOCUS = no: back to where the menu was opened
            self._close_menu()
            return
        if self.started:
            self._ready()
        elif button == "trigger":                           # start-up failed: try again
            self._set("boot", {"status": "Trying again"})
            self._work(self._start_engine)


def run(app, display, inputs, fps=20, idle_fps=5, max_frames=None, halo=None, redraw_always=False, aim_fps=15):
    """
    The main loop, the same for every display: read buttons, apply the worker's news, redraw when something
    changed (static screens) or every frame (animated ones), push the picture to the display.
    halo (halo.Halo, optional): told the current screen every loop; it lights the ring on its own thread.
    redraw_always: redraw every frame even on static screens (the halo preview beside the screen animates).
    Returns why it stopped ("quit" / "shutdown" / "frames").

    While aiming the screen redraws at `aim_fps`, and a display that can update part of itself (the LCD: `partial`)
    gets only the camera square, unless the text and bars beside it changed (aim.chrome_version()): less than half the
    bytes over SPI per frame.
    """
    from . import aim
    last_version, frames = None, 0
    last_shown, last_chrome = None, None             # what the display holds now (screen name, aim text version)
    try:
        while not app.done:
            t_frame = time.monotonic()
            for b in inputs.poll():
                app.handle(b)
                if halo is not None:                       # TRIGGER: dark before the worker starts the shot
                    halo.set_view(app.screen, app.data)
            app.update()
            name, data, animating = app.view(t_frame)
            if halo is not None:
                halo.set_view(name, data)
            animating = animating or redraw_always
            if animating or app.version != last_version:
                last_version = app.version
                img = screens.render(name, data, t_frame - app.t0)
                if (name == "aim" and getattr(display, "partial", False) and last_shown == "aim"
                        and last_chrome == aim.chrome_version()):
                    display.show(img, box=aim.VIEW_BOX)    # only the camera square changed
                else:
                    display.show(img)
                last_shown, last_chrome = name, aim.chrome_version()
                frames += 1
            if display.pump() == "quit":
                app.done = True
            if max_frames and frames >= max_frames:
                return "frames"
            # Slower redraws while the worker scores: the Pi's 4 cores are busy with the model then.
            rate = (aim_fps if name == "aim" else fps if not app.busy else max(4, fps // 2)) if animating else idle_fps
            time.sleep(max(0.0, 1.0 / rate - (time.monotonic() - t_frame)))
        # draw the last screen ("Shutting down" / "Goodbye") once
        name, data, _ = app.view(time.monotonic())
        if halo is not None:
            halo.set_view(name, data)                      # "Shutting down" / "Goodbye": the ring fades out
        display.show(screens.render(name, data, time.monotonic() - app.t0))
        display.pump()
        return "shutdown" if getattr(app, "shutdown", False) else "quit"
    finally:
        try:
            app.engine.stop()
        finally:
            if halo is not None:
                halo.close()
            inputs.close()
            display.close()


def power_off():
    """Shut the Pi down cleanly (only with --allow-shutdown; the user `andrew` may run sudo without a password on
    Raspberry Pi OS). Pulling the power without this can corrupt the SD card."""
    subprocess.run(["sudo", "shutdown", "-h", "now"], check=False)
