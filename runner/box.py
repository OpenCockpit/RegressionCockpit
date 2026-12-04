# Copyright (C) 2018-2026 by xcentaurix
# License: GNU General Public License v3.0
#
# The box under test, as seen from the test runner: the web interface (keys, status, screenshots and the pages of the
# RegressionCockpit plugin) and the log folder of enigma2. Plain Python, no packages needed.


import base64
import glob
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request


# Linux input codes, as the remote control sends them
KEYS = {
    "UP": 103, "DOWN": 108, "LEFT": 105, "RIGHT": 106, "OK": 352, "EXIT": 174, "MENU": 139, "INFO": 358,
    "RED": 398, "GREEN": 399, "YELLOW": 400, "BLUE": 401, "PLAY": 207, "STOP": 128, "TEXT": 388, "REC": 167,
    "CHANNELUP": 402, "CHANNELDOWN": 403, "PAUSE": 119, "PVR": 366,
    "HOME": 102,        # the top of a list
    "PREVIOUS": 412,    # on live TV: back in the zap history
    "1": 2, "2": 3, "3": 4, "4": 5, "5": 6, "6": 7, "7": 8, "8": 9, "9": 10, "0": 11,
}


class BoxError(Exception):
    """The box did not answer, or said no."""


class Box:

    def __init__(self, host, user=None, password=None, timeout=15):
        self.base = host if "://" in host else f"http://{host}"
        self.headers = {}
        if user:
            token = base64.b64encode(f"{user}:{password or ''}".encode()).decode()
            self.headers["Authorization"] = f"Basic {token}"
        self.timeout = timeout

    def get(self, path, **params):
        url = f"{self.base}/{path}"
        if params:
            url += "?" + urllib.parse.urlencode(params)
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=self.headers), timeout=self.timeout) as response:
                return response.read()
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")
            try:
                body = json.loads(body).get("message", body)
            except (ValueError, AttributeError):
                body = body[:200]
            raise BoxError(f"{path}: HTTP {e.code}: {body}") from e
        except OSError as e:
            raise BoxError(f"{path}: {e}") from e

    def json(self, path, **params):
        data = self.get(path, **params)
        try:
            return json.loads(data)
        except ValueError as e:
            raise BoxError(f"{path}: the answer is not JSON") from e

    def key(self, name):
        answer = self.json("api/remotecontrol", command=KEYS[name])
        if not answer.get("result", False):
            raise BoxError(f"key {name}: {answer.get('message', 'refused')}")

    def status(self):
        return self.json("api/statusinfo")

    def state(self):
        return self.json("regression/state")

    def plugins(self):
        return self.json("regression/plugins")["plugins"]

    def open(self, plugin):
        self.json("regression/open", plugin=plugin)

    def services(self, bouquet=None):
        """The references of the services of a bouquet, in its order; without one, those of the bouquets."""
        answer = self.json("api/getservices", **({"sRef": bouquet} if bouquet else {}))
        return [service["servicereference"] for service in answer.get("services", [])]

    def zap(self, reference):
        answer = self.json("api/zap", sRef=reference)
        if not answer.get("result", False):
            raise BoxError(f"zap: {answer.get('message', 'refused')}")

    def screenshot(self, path):
        data = self.get("grab", format="jpg", mode="all", r=960)
        with open(path, "wb") as picture:
            picture.write(data)


class Logs:
    """The log folder of enigma2 (on the PC: the share of the box). mark() notes where the logs end, since() gives what was
    added: the new lines, whether enigma2 was restarted, and the new crash logs."""

    def __init__(self, folder):
        self.folder = folder

    def newest(self):
        names = glob.glob(os.path.join(self.folder, "Enigma2_debug_*.log"))
        return max(names, key=os.path.basename) if names else None     # the names carry date and time

    def crashLogs(self):
        return {os.path.basename(p) for p in glob.glob(os.path.join(self.folder, "*[Cc]rash*.log"))}

    def mark(self):
        log = self.newest()
        return {"log": log, "size": os.path.getsize(log) if log else 0, "crashes": self.crashLogs()}

    def since(self, mark):
        log = self.newest()
        restarted = log != mark["log"]
        lines = []
        for name, start in ((mark["log"], mark["size"]),) + (((log, 0),) if restarted else ()):
            if name and os.path.exists(name):
                with open(name, "rb") as logfile:
                    logfile.seek(start)
                    lines += logfile.read().decode("utf-8", "replace").splitlines()
        return lines, restarted, sorted(self.crashLogs() - mark["crashes"])


TRACEBACK_LINES = 40
PLUGIN_ERROR = re.compile(r"\b[A-Z]{2,5}: ERROR: ")      # the loggers of the Cockpit plugins


def findProblems(lines):
    """(tracebacks, error messages) in lines of a debug log. A traceback is given as the lines from its first one on."""
    tracebacks, errors = [], []
    skip_until = 0
    for number, line in enumerate(lines):
        if number >= skip_until and "Traceback (most recent call last)" in line:
            block = [line]
            for following in lines[number + 1:number + TRACEBACK_LINES]:
                block.append(following)
                # the last line of a traceback: "SomeError: what" with no indent behind the time of the log
                if re.match(r"^(\d\d:\d\d:\d\d\.\d+ )?[A-Za-z_][\w.]*(Error|Exception|Warning|Exit|Interrupt)\b", following):
                    break
            tracebacks.append(block)
            skip_until = number + len(block)
        elif PLUGIN_ERROR.search(line):
            errors.append(line)
    return tracebacks, errors
