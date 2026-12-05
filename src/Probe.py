# Copyright (C) 2018-2026 by xcentaurix
# License: GNU General Public License v3.0
#
# What the test runner cannot get from the web interface itself:
#   /regression/state            the screen on top, the screens under it, the texts and the lists of the top screen, what
#                                the box plays and what it records, the jobs that are pending, the files MovieCockpit lists
#   /regression/plugins          the plugins of the plugin menu
#   /regression/files            the files enigma2 has open, counted by what they are
#   /regression/open?plugin=DIR  opens the plugin of the folder DIR, only over live TV
#   /regression/key?code=N       presses a key as the remote control does, see keysender.py (long=1: a long press)
#   /regression/remote?codes=N,N the input device the keys go to, and which of those keys it does not have
# Everything else (screenshots, whether the box is busy) the runner takes from the web interface.
# The pages are served on the main loop of enigma2, so the session can be used directly.


from json import dumps
from os import getpid, listdir, readlink
from os.path import basename, getsize, join, normpath
from posixpath import dirname
from struct import calcsize
from subprocess import PIPE, Popen
from traceback import print_exc
from twisted.internet import reactor
from twisted.web import resource
from enigma import iServiceInformation
import Screens.Standby
from Components.PluginComponent import plugins
from Plugins.Plugin import PluginDescriptor
from . import keysender


LIVE_TV = "InfoBar"
API = 2             # of the state: the runner asks for at least the one its scenarios need
OPEN_DELAY = 0.2    # seconds: the answer is sent before the plugin starts
MAX_TEXTS = 60
MAX_TEXT_LENGTH = 200
MAX_ENTRY_STRINGS = 12
PTS_PER_SECOND = 90000
PROC = "/proc/self"     # of enigma2: the helper runs in it
# the names of the input devices of a remote control, the one that comes with the box first
REMOTES = ("dreambox advanced remote control (native)", "dreambox remote control (native)")
INPUT_DEVICES = "/proc/bus/input/devices"
WORD_BITS = 8 * calcsize("l")     # of the words the kernel lists the keys of a device in
PYTHON = "/usr/bin/python3"       # not sys.executable: enigma2 is none


def toStr(value):
    return value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value)


def screenTexts(dialog):
    """The texts of the widgets and sources of a screen, by their names."""
    texts = {}
    for name, element in list(dialog.items()):
        try:
            getter = getattr(element, "getText", None)
            text = getter() if callable(getter) else getattr(element, "text", None)
        except Exception:  # noqa: BLE001 - a widget that cannot say its text is left out
            continue
        if isinstance(text, str) and text:
            texts[toStr(name)] = text[:MAX_TEXT_LENGTH]
            if len(texts) >= MAX_TEXTS:
                break
    return texts


def pluginDir(descriptor):
    return basename(normpath(descriptor.path)) if descriptor.path else ""


def entryStrings(entry):
    """What tells the entry of a list from the others: its texts (a menu entry has its key among them), and of a plugin
    its folder and name."""
    found = []

    def add(value, depth):
        if isinstance(value, str):
            if value:
                found.append(value[:MAX_TEXT_LENGTH])
        elif isinstance(value, PluginDescriptor):
            found.extend(text for text in (pluginDir(value), value.name) if text)
        elif isinstance(value, (list, tuple)) and depth < 2:
            for item in value:
                add(item, depth + 1)

    add(entry, 0)
    return found[:MAX_ENTRY_STRINGS]


def listState(element):
    """{"count": entries, "index": the selected one, "current": the texts of that one, if it has any} of a list widget or
    list source, None of anything else."""
    items = getattr(element, "list", None)
    if not isinstance(items, (list, tuple)):
        return None
    index = getattr(element, "index", None)         # a list source; not a method of the same name
    if not isinstance(index, int):
        for name in ("getCurrentIndex", "getSelectedIndex", "getSelectionIndex"):    # config list, menu list
            method = getattr(element, name, None)
            if callable(method):
                index = method()
                break
    if not isinstance(index, int):
        return None
    state = {"count": len(items), "index": index}
    if 0 <= index < len(items):
        strings = entryStrings(items[index])
        if strings:
            state["current"] = strings
    return state


def eventColumn(dialog):
    """{"count", "index"} of the selected channel column of a programme grid (TVMagazineCockpit), None of anything else. Its list
    widgets hold only the rows that are shown, so their selection stays in place while the programmes scroll under it."""
    columns, indices = getattr(dialog, "list_columns", None), getattr(dialog, "list_indices", None)
    current = getattr(getattr(dialog, "navigation", None), "list_index", None)
    if not (isinstance(columns, list) and isinstance(indices, list) and isinstance(current, int)):
        return None
    if not 0 <= current < min(len(columns), len(indices)):
        return None         # not filled yet
    return {"count": len(columns[current]), "index": indices[current]}


def screenLists(dialog):
    """The lists of a screen by their names. A screen that paints its entries itself (tiles) keeps them in file_list and
    file_index: reported under the name "files". The column of a programme grid is reported as "events"."""
    lists = {}
    for name, element in list(dialog.items()):
        try:
            state = listState(element)
        except Exception:  # noqa: BLE001 - a list that cannot say where it is is left out
            continue
        if state is not None:
            lists[toStr(name)] = state
    files, index = getattr(dialog, "file_list", None), getattr(dialog, "file_index", None)
    if isinstance(files, list) and isinstance(index, int):
        lists["files"] = {"count": len(files), "index": index}
    column = eventColumn(dialog)
    if column is not None:
        lists["events"] = column
    return lists


def playback(navigation):
    """{"ref": the service, "position": seconds played or None, "picture": whether video is decoded}, None when nothing plays.
    Live TV without timeshift and some streams have no position."""
    ref = navigation.getCurrentlyPlayingServiceReference()
    if ref is None:
        return None
    playing = {"ref": ref.toString(), "position": None, "picture": False}
    try:    # nothing is printed: the runner takes a traceback in the log for a failure, and asks every second
        service = navigation.getCurrentService()
        info = service and service.info()
        playing["picture"] = bool(info) and info.getInfo(iServiceInformation.sVideoWidth) > 0
        seek = service and service.seek()
        if seek:
            error, pts = seek.getPlayPosition()
            if not error:
                playing["position"] = pts / PTS_PER_SECOND
    except Exception:  # noqa: BLE001 - a service that cannot say: no position, no picture
        pass
    return playing


def recordings(navigation):
    """The timers that record now: [{"name", "path": the recorded file or None, "size": its bytes or None}]."""
    found = []
    for timer in list(navigation.RecordTimer.timer_list):
        if timer.state != timer.StateRunning or timer.justplay:     # justplay: a timer that only zaps
            continue
        path = size = None
        try:
            path = toStr(timer.Filename + timer.record_service.getFilenameExtension())
            size = getsize(path)
        except (AttributeError, OSError, TypeError):
            pass
        found.append({"name": toStr(timer.name), "path": path, "size": size})
    return found


def pendingJobs(dialog):
    """The jobs that run or wait: [{"plugin": its job manager, "name", "target": the file it writes or None, "selected": whether
    it is the selected entry of the list of the screen on top (JobCockpit)}]. None when the box cannot say."""
    try:
        from Plugins.SystemPlugins.JobCockpit.JobSupervisor import JobSupervisor  # pylint: disable=import-outside-toplevel
        pending = JobSupervisor.getInstance().getPendingJobs(as_tuples=True)
    except Exception:  # noqa: BLE001 - nothing is printed: the runner takes a traceback in the log for a failure
        return None
    selected = ()
    try:
        element = dialog["list"]
        entry = element.list[listState(element)["index"]]
        if isinstance(entry, (list, tuple)):
            selected = entry
    except Exception:  # noqa: BLE001 - no list on this screen
        pass
    return [{"plugin": toStr(plugin), "name": toStr(job.name), "target": getattr(job, "target_path", None),
             "selected": any(item is job for item in selected)} for plugin, job in pending]


def movieFiles(dialog):
    """{"files": the paths in the list, "recording": those that are being recorded, "selected": the one of the cursor or None,
    "marked": those that are marked for a function} of MovieCockpit, None of any other screen."""
    movie_list = getattr(dialog, "movie_list", None)
    files = getattr(movie_list, "file_list", None)
    if not isinstance(files, list):
        return None
    try:
        from Plugins.Extensions.MovieCockpit.FileManagerUtils import FILE_IDX_PATH  # pylint: disable=import-outside-toplevel
        from Plugins.Extensions.MovieCockpit.RecordingUtils import getActiveRecordingPaths  # pylint: disable=import-outside-toplevel
        paths = [toStr(afile[FILE_IDX_PATH]) for afile in files if afile]
        recording = set(getActiveRecordingPaths())
        current = movie_list.getCurrentSelection()
        selected = toStr(current[FILE_IDX_PATH]) if current else None
        marked = [toStr(path) for path in movie_list.selection_list]
    except Exception:  # noqa: BLE001 - see pendingJobs
        return None
    return {"files": paths, "recording": [path for path in paths if path in recording], "selected": selected, "marked": marked}


def fileKind(target):
    """What an open file is, from where its link in /proc leads: "socket", "pipe", a device, "anon_inode:..." (graphics
    memory is among those), or for a file the folder it is in."""
    kind, bracket, number = target.partition(":[")
    if bracket and number.rstrip("]").isdigit():    # socket:[1234], pipe:[1234]
        return kind
    if target.startswith("/dmabuf"):
        return "dmabuf"
    if target.startswith("/dev/") or not target.startswith("/"):
        return target
    deleted = " (deleted)" if target.endswith(" (deleted)") else ""
    return dirname(target).rstrip("/") + "/*" + deleted


def openFileLimit():
    """How many files enigma2 may have open at the same time, None when the box cannot say."""
    try:
        with open(PROC + "/limits", "r", encoding="utf-8") as limits:
            for line in limits:
                if line.startswith("Max open files"):
                    return int(line.split()[3])
    except (OSError, ValueError, IndexError):
        pass
    return None


def openFiles():
    """{"pid", "count", "limit", "kinds": {what: how many}} of the files enigma2 has open."""
    kinds = {}
    for name in listdir(PROC + "/fd"):
        try:
            kind = fileKind(readlink(f"{PROC}/fd/{name}"))
        except OSError:     # closed in the meantime, as the one the folder has just been read with
            continue
        kinds[kind] = kinds.get(kind, 0) + 1
    return {"result": True, "pid": getpid(), "count": sum(kinds.values()), "limit": openFileLimit(), "kinds": kinds}


def inputDevices():
    """[(name, event node, the keys it has as bits of a number)] of the input devices."""
    with open(INPUT_DEVICES, "r", encoding="utf-8", errors="replace") as devices:
        blocks = devices.read().split("\n\n")
    found = []
    for block in blocks:
        name = node = None
        keys = 0
        for line in block.splitlines():
            if line.startswith('N: Name="'):
                name = line[len('N: Name="'):].rstrip('"')
            elif line.startswith("H: Handlers="):
                node = next((handler for handler in line.split("=", 1)[1].split() if handler.startswith("event")), None)
            elif line.startswith("B: KEY="):
                for word in line.split("=", 1)[1].split():     # the highest keys first
                    keys = (keys << WORD_BITS) | int(word, 16)
        if name and node:
            found.append((name, node, keys))
    return found


def remoteControl():
    """(name, device file, keys) of the input device of the remote control, None when there is none."""
    devices = inputDevices()
    for wanted in REMOTES:
        for name, node, keys in devices:
            if name == wanted:
                return name, join("/dev/input", node), keys
    return None


class KeySender:
    """The process that presses the keys (keysender.py), started with the first one and again when it has ended."""

    def __init__(self):
        self.process = None

    def send(self, device, code, long):
        if self.process is None or self.process.poll() is not None:
            # the file this module has been loaded from: also right where only compiled files are installed
            self.process = Popen([PYTHON, "-u", keysender.__file__], stdin=PIPE, start_new_session=True)     # pylint: disable=consider-using-with  # it stays
        self.process.stdin.write(f"{device} {code} {int(long)}\n".encode())
        self.process.stdin.flush()


KEY_SENDER = KeySender()


class ProbeResource(resource.Resource):
    isLeaf = True

    def __init__(self):
        resource.Resource.__init__(self)
        self.session = None

    def render_GET(self, request):
        action = "/".join(toStr(part) for part in request.postpath if part)
        args = {toStr(key): toStr(values[0]) for key, values in request.args.items() if values}
        try:
            code, answer = self.answer(action, args)
        except Exception as e:  # noqa: BLE001 - the runner has to get an answer
            print_exc()
            code, answer = 500, {"result": False, "message": str(e)}
        request.setResponseCode(code)
        request.setHeader(b"content-type", b"application/json")
        return dumps(answer).encode("utf-8")

    def answer(self, action, args):
        if self.session is None:
            return 503, {"result": False, "message": "enigma2 is still starting"}
        if action == "state":
            return 200, self.state()
        if action == "plugins":
            return 200, {"result": True, "plugins": sorted({pluginDir(p) for p in self.menuPlugins()} - {""})}
        if action == "files":
            return 200, openFiles()
        if action == "remote":
            return self.remote(args.get("codes", ""))
        if action == "key":
            return self.key(args.get("code", ""), args.get("long") == "1")
        if action == "open":
            return self.open(args.get("plugin", ""))
        return 404, {"result": False, "message": f"unknown request: {action}"}

    def state(self):
        dialog = self.session.current_dialog
        title = ""
        texts = {}
        lists = {}
        if dialog is not None:
            try:
                title = toStr(dialog.getTitle() or "")
            except Exception:  # noqa: BLE001
                pass
            texts = screenTexts(dialog)
            lists = screenLists(dialog)
        return {
            "result": True,
            "api": API,
            "screen": dialog.__class__.__name__ if dialog is not None else "",
            "stack": [entry[0].__class__.__name__ for entry in self.session.dialog_stack],
            "title": title,
            "texts": texts,
            "lists": lists,
            "playing": playback(self.session.nav),
            "recordings": recordings(self.session.nav),
            "jobs": pendingJobs(dialog),
            "movies": movieFiles(dialog),
            "standby": Screens.Standby.inStandby is not None,
        }

    def remote(self, codes):
        remote = remoteControl()
        if remote is None:
            return 409, {"result": False, "message": "no input device of a remote control"}
        name, device, keys = remote
        missing = [int(code) for code in codes.split(",") if code and not (keys >> int(code)) & 1]
        return 200, {"result": True, "name": name, "device": device, "missing": missing}

    def key(self, code, long):
        remote = remoteControl()
        if remote is None:
            return 409, {"result": False, "message": "no input device of a remote control"}
        name, device, keys = remote
        if not code.isdigit() or not (keys >> int(code)) & 1:     # the kernel drops a key a device does not have
            return 409, {"result": False, "message": f"{name} has no key {code}"}
        KEY_SENDER.send(device, int(code), long)
        # the key is not down yet: the runner waits that long before it goes on
        return 200, {"result": True, "hold": keysender.LONG_REPEATS * keysender.REPEAT if long else keysender.HOLD}

    def menuPlugins(self):
        return plugins.getPlugins(PluginDescriptor.WHERE_PLUGINMENU)

    def open(self, name):
        state = self.state()
        if state["standby"] or state["screen"] != LIVE_TV or state["stack"]:
            return 409, {"result": False, "message": f"not on live TV, the screen is {state['screen']}"}
        for descriptor in self.menuPlugins():
            if pluginDir(descriptor) == name:
                reactor.callLater(OPEN_DELAY, self.start, name, descriptor)
                return 200, {"result": True}
        return 404, {"result": False, "message": f"no plugin in the plugin menu from the folder {name}"}

    def start(self, name, descriptor):
        print(f"[RegressionCockpit] opening {name}")
        try:
            descriptor(session=self.session)
        except Exception:  # noqa: BLE001 - the traceback in the log is what the runner reports
            print(f"[RegressionCockpit] opening {name} failed")
            print_exc()
