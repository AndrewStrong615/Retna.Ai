"""
The rig's answers, live in a web browser on the home network: Alejandro's results page (src/screenings.html) served
from the Pi, fed by the screener after every photo. Python's own http.server only: nothing to install.

    phone / laptop browser  --GET every second-->  latest.json   (the screen the page should show)
                            --GET-->               photos/<frame>.jpg   (the processed photo, as the model saw it)
                            --POST {"eye": ...}--> eye           (left / right picked on the page's Ready screen)

Who writes latest.json:
    rig/pi_screen.py live --web            (terminal: type a print id, Enter = shoot)
    rig/aetheris_ui.py run --web           (the handheld's screen and buttons)
    rig/aetheris_ui.py demo --web          (made-up answers: try the page before the camera is wired)
Then open  http://<the Pi's address>:8080/  on any device on the same Wi-Fi (e.g. http://192.168.50.139:8080/ or
http://aetherisv1.local:8080/). `python rig/results_web.py serve --folder <session>/web` serves a finished session's
last answer again; `python rig/results_web.py check` = CPU checks (also in selftest.py).

What latest.json holds (the page's own format, see its header comment):
    {"state": "idle", "print_id": "S018", "eye": "left", "seq": 7}                         before a shot
    {"state": "scanning", "print_id": "S018", "image": "photos/S018_1.jpg", "seq": 8}       model running
    {"answer": "refer", "reason": "", "print_id": "S018", "frame": "S018_1", "score": 1.87,
     "views_agree": "8/8", "eye": "left", "image": "photos/S018_1.jpg", "seconds": 1.8, "seq": 9}
`seq` counts up, so the page redraws even when two answers in a row are the same.

The eye picked on the page is kept in memory and in eye.json (so a restart remembers it), written into the next
answers.csv row (column `eye`) and echoed in latest.json. It stays picked until changed on the page.

Home network only: no password, no encryption. It serves only the page, latest.json and the session's processed
photos (never the raw frames, never another folder). Bench demo on prints in a model eye: not a diagnosis.
"""

import argparse
import datetime
import http.server
import json
import os
import re
import socket
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PAGE = os.path.join(ROOT, "src", "screenings.html")
DEFAULT_PORT = 8080
EYES = {"left": "OS", "right": "OD"}                 # same codes as the page (OS = left, OD = right)
SAFE_PHOTO = re.compile(r"^[A-Za-z0-9_.\-]+\.jpg$")   # photos/<frame>.jpg: no folders, no "..", nothing else


def views_text(views_agree, views_same_side=""):
    """What the page shows under "Views agree": "8/8" (views on the same side of the cutoff) if known, else
    "Yes" / "No"; empty for a 1-view bundle (nothing to agree)."""
    if views_same_side and not str(views_same_side).endswith("/1"):
        return str(views_same_side)
    if views_same_side:
        return ""
    if isinstance(views_agree, str):
        views_agree = views_agree.strip().lower() == "true"
    return "Yes" if views_agree else "No"


class ResultsWeb:
    """
    Writes latest.json (+ the photo it shows) into `folder` and, after start(), serves it with the page.
    Every method is safe to call from the screener's thread while the server answers on its own threads.
    """

    views_text = staticmethod(views_text)         # so callers holding a ResultsWeb need no import

    def __init__(self, folder, port=DEFAULT_PORT, host="0.0.0.0", page=PAGE):
        self.folder, self.port, self.host, self.page = os.path.abspath(folder), port, host, page
        self.photos = os.path.join(self.folder, "photos")
        os.makedirs(self.photos, exist_ok=True)
        self.lock = threading.Lock()
        self.seq = 0
        self.server = None
        self.eye = ""
        try:                                          # the eye picked before a restart
            with open(os.path.join(self.folder, "eye.json")) as f:
                self.eye = json.load(f).get("eye", "")
        except (OSError, ValueError, AttributeError):
            pass
        if self.eye not in EYES:
            self.eye = ""

    # ---- what the page should show -------------------------------------------------------------------
    def _write(self, data):
        with self.lock:
            self.seq += 1
            data = dict(data, seq=self.seq, time=datetime.datetime.now().isoformat(timespec="seconds"))
            if self.eye and not data.get("eye"):
                data["eye"] = self.eye
            tmp = os.path.join(self.folder, "latest.json.tmp")
            with open(tmp, "w") as f:
                json.dump(data, f)
            os.replace(tmp, os.path.join(self.folder, "latest.json"))   # atomic: the page never reads half a file
        return data

    def _photo(self, frame, photo):
        """Save the photo (PIL image, or the path of a JPEG) as photos/<frame>.jpg; returns its URL path."""
        if photo is None or not frame:
            return ""
        name = re.sub(r"[^A-Za-z0-9_.\-]", "_", str(frame)) + ".jpg"
        dst = os.path.join(self.photos, name)
        if isinstance(photo, (str, os.PathLike)):
            with open(photo, "rb") as src, open(dst, "wb") as out:
                out.write(src.read())
        else:
            photo.convert("RGB").save(dst, format="JPEG", quality=90)
        return "photos/" + name

    def idle(self, print_id=""):
        """Ready for the next print (the page asks which eye)."""
        return self._write({"state": "idle", "print_id": print_id or ""})

    def scanning(self, print_id, photo=None, frame=""):
        """A shot is being read; with `photo` the page shows it while the model works."""
        data = {"state": "scanning", "print_id": print_id or ""}
        image = self._photo(frame, photo)
        if image:
            data["image"] = image
        return self._write(data)

    def result(self, answer, print_id, frame="", reason="", score=None, views="", eye="", photo=None, seconds=None):
        """A finished photo: the page's showResult() fields."""
        data = {"answer": answer, "reason": reason or "", "print_id": print_id or "", "frame": frame or "",
                "eye": eye or self.eye}
        if answer != "retake" and score not in (None, ""):
            data["score"] = round(float(score), 3)
        if views:
            data["views_agree"] = views
        if seconds not in (None, ""):
            data["seconds"] = round(float(seconds), 2)
        image = self._photo(frame, photo)
        if image:
            data["image"] = image
        return self._write(data)

    def result_row(self, row, photo=None):
        """result() from one rig/pi_screen.py answers row (answer_rows' dict)."""
        return self.result(row["answer"], row["print_id"], row["frame"], row.get("reason", ""), row.get("score"),
                           views_text(row.get("views_agree"), row.get("views_same_side", "")), row.get("eye", ""),
                           photo, row.get("seconds"))

    def set_eye(self, eye):
        eye = str(eye or "").strip().lower()
        eye = {"os": "left", "l": "left", "od": "right", "r": "right"}.get(eye, eye)
        if eye not in EYES:
            raise ValueError(f"eye must be left or right, not {eye!r}")
        with self.lock:
            self.eye = eye
            with open(os.path.join(self.folder, "eye.json"), "w") as f:
                json.dump({"eye": eye, "code": EYES[eye],
                           "time": datetime.datetime.now().isoformat(timespec="seconds")}, f)
        return eye

    # ---- the web server ------------------------------------------------------------------------------
    def start(self, quiet=False):
        """Serve in a background thread (daemon: it stops with the screener). Port 0 = any free port."""
        web = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):          # one line per photo is plenty: no log per poll
                pass

            def _send(self, code, body=b"", ctype="text/plain; charset=utf-8", extra=None):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                for k, v in (extra or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

            def _file(self, path, ctype):
                try:
                    with open(path, "rb") as f:
                        self._send(200, f.read(), ctype)
                except OSError:
                    self._send(404, b"not found")

            def do_GET(self):
                path = self.path.split("?", 1)[0].split("#", 1)[0]
                if path == "/":                          # the page, polling this server, reporting the eye here
                    self._send(302, b"", extra={"Location": "/screenings.html?poll=latest.json&report=eye"})
                elif path == "/screenings.html":
                    self._file(web.page, "text/html; charset=utf-8")
                elif path == "/latest.json":
                    self._file(os.path.join(web.folder, "latest.json"), "application/json")
                elif path == "/eye":
                    self._send(200, json.dumps({"eye": web.eye}).encode(), "application/json")
                elif path.startswith("/photos/") and SAFE_PHOTO.match(path[len("/photos/"):]):
                    self._file(os.path.join(web.photos, path[len("/photos/"):]), "image/jpeg")
                else:
                    self._send(404, b"not found")

            do_HEAD = do_GET

            def do_POST(self):
                if self.path.split("?", 1)[0] != "/eye":
                    return self._send(404, b"not found")
                try:
                    n = min(int(self.headers.get("Content-Length") or 0), 1000)
                    eye = web.set_eye(json.loads(self.rfile.read(n) or b"{}").get("eye"))
                except (ValueError, AttributeError) as e:
                    return self._send(400, str(e).encode())
                if not quiet:
                    print(f"  [web] eye set to {eye} ({EYES[eye]})", flush=True)
                self._send(200, json.dumps({"eye": eye}).encode(), "application/json")

        self.server = http.server.ThreadingHTTPServer((self.host, self.port), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        if not quiet:
            print("Results page: " + "  ".join(self.urls()), flush=True)
        return self

    def urls(self):
        """Addresses to type on a phone on the same network (the Pi's own name and its local IP)."""
        out = []
        try:
            out.append(f"http://{socket.gethostname().lower()}.local:{self.port}/")
        except OSError:
            pass
        try:                                             # the IP the Pi uses to reach the network (nothing is sent)
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("192.168.0.1", 9))
            out.append(f"http://{s.getsockname()[0]}:{self.port}/")
            s.close()
        except OSError:
            out.append(f"http://localhost:{self.port}/")
        return out

    def close(self):
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.server = None


# ---------------------------------------------------------------------------------------------------------
# Checks (no Pi, no model): a real server on a free port, spoken to with urllib
# ---------------------------------------------------------------------------------------------------------

def checks():
    import tempfile
    import urllib.error
    import urllib.request

    from PIL import Image

    results = {}
    with tempfile.TemporaryDirectory() as tmp:
        web = ResultsWeb(os.path.join(tmp, "web"), port=0, host="127.0.0.1").start(quiet=True)
        base = f"http://127.0.0.1:{web.port}"

        def get(path):
            with urllib.request.urlopen(base + path, timeout=5) as r:
                return r.status, r.read(), r.headers.get("Content-Type", "")

        def post(path, body):
            req = urllib.request.Request(base + path, data=json.dumps(body).encode(), method="POST",
                                         headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=5) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                return e.code, None

        try:
            status, body, ctype = get("/")
            results["/ opens the results page (polling latest.json, reporting the eye)"] = (
                status == 200 and b"AETHERIS" in body and "html" in ctype)
            web.idle("S001")
            first = json.loads(get("/latest.json?t=1")[1])
            results["idle state written and served"] = first["state"] == "idle" and first["print_id"] == "S001"
            code, ans = post("/eye", {"eye": "left", "code": "OS"})
            bad, _ = post("/eye", {"eye": "middle"})
            with open(os.path.join(tmp, "web", "eye.json")) as f:
                saved = json.load(f)
            results["POST /eye saves the eye (eye.json); anything but left/right refused"] = (
                code == 200 and ans["eye"] == "left" and web.eye == "left" and saved["code"] == "OS" and bad == 400)
            photo = Image.new("RGB", (64, 64), (200, 90, 40))
            web.scanning("S001", photo, "S001_1")
            row = {"answer": "retake", "print_id": "S001", "frame": "S001_1", "reason": "unusual_eye_area",
                   "score": 0.4, "views_agree": False, "views_same_side": "5/8", "eye": "left", "seconds": 1.83}
            res = json.loads(json.dumps(web.result_row(row, photo)))
            served = json.loads(get("/latest.json")[1])
            st, jpg, ct = get("/" + served["image"])
            results["result: page fields, photo served, no score on a retake, seq counts up"] = (
                served == res and served["answer"] == "retake" and served["reason"] == "unusual_eye_area"
                and "score" not in served and served["eye"] == "left" and served["seq"] == first["seq"] + 2
                and st == 200 and ct == "image/jpeg" and jpg[:2] == b"\xff\xd8")
            results["views agree as the page shows it: 8/8, Yes / No, nothing for 1 view"] = (
                views_text(True, "8/8") == "8/8" and views_text(False, "5/8") == "5/8"
                and views_text(True, "1/1") == "" and views_text("True") == "Yes" and views_text(False) == "No")
            refused = []
            for p in ("/photos/../latest.json", "/photos/%2e%2e%2fx.jpg", "/eye.json", "/latest.json.tmp",
                      "/photos/a/b.jpg", "/../rig/results_web.py"):
                try:
                    get(p)
                    refused.append(False)
                except urllib.error.HTTPError as e:
                    refused.append(e.code == 404)
            results["serves only the page, latest.json, /eye and photos/<name>.jpg"] = all(refused)
            again = ResultsWeb(os.path.join(tmp, "web"), port=0)
            results["the picked eye survives a restart"] = again.eye == "left"
        finally:
            web.close()
    return results


def cmd_check(args):
    res = checks()
    for name, ok in res.items():
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
    if not all(res.values()):
        sys.exit(1)


def cmd_serve(args):
    """Serve a folder that already holds latest.json (e.g. a finished session's web folder) until Ctrl-C."""
    web = ResultsWeb(args.folder, port=args.port).start()
    if not os.path.exists(os.path.join(web.folder, "latest.json")):
        web.idle()
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        web.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="serve a session's web folder (latest.json + photos)")
    s.add_argument("--folder", required=True)
    s.add_argument("--port", type=int, default=DEFAULT_PORT)
    sub.add_parser("check", help="CPU checks with a real server on a free port")
    args = ap.parse_args()
    {"serve": cmd_serve, "check": cmd_check}[args.cmd](args)


if __name__ == "__main__":
    main()
