# Copyright (C) 2018-2026 by xcentaurix
# License: GNU General Public License v3.0
#
# Scenarios: longer tests that start on live TV and go through several plugins, as written down in the folder "regression".
# A story is a list of (line of the definition, actions). An action presses keys or waits for what the box has to show; it
# raises Failed when that does not happen, and the story ends there. Also here: what the runner and the actions both ask
# about a state of the box.


import re
import time


LIVE_TV = "InfoBar"
TIMESHIFT_FILE = "Timeshift.ts"     # the end of the name of a timeshift file
TIMESHIFT_JOBS = "TSC"              # the job manager of TimeshiftCockpit
DOWNLOAD_JOBS = "MTC"               # ... of the downloads of MediathekCockpit
STREAM_JOBS = "TMP"                 # ... of the download that runs while MediathekCockpit plays
STORY_JOBS = (TIMESHIFT_JOBS, DOWNLOAD_JOBS, STREAM_JOBS)       # no story starts or ends with one of these pending
HELPER_API = 2                      # the helper plugin on the box has to tell at least this much
STILL = 0.1                         # seconds the position of a paused service may differ
MOVIE_SEARCH = 30                   # entries of a video on demand list to look through for the first movie


class Failed(Exception):
    """The box did not do what the step expects."""


def onLiveTV(state):
    return state["screen"] == LIVE_TV and not state["stack"] and not state["standby"]


def serviceRef(state):
    return state["playing"]["ref"] if state["playing"] else None


def describe(state):
    text = state["screen"] or "no screen"
    detail = state["texts"].get("text") if "MessageBox" in text else state.get("title")
    return f"{text} ({detail})" if detail else text


class Playing:
    """Holds once another service than `before` plays and its position has advanced twice in a row (a single step may be the jump
    to where playback was left the last time)."""

    def __init__(self, before):
        self.before = before
        self.last = None        # (ref, position) of the look before
        self.advances = 0

    def __call__(self, state):
        playing = state["playing"]
        if not playing or playing["ref"] == self.before or playing["position"] is None:
            self.last, self.advances = None, 0
            return False
        moved = self.last is not None and self.last[0] == playing["ref"] and playing["position"] > self.last[1]
        self.advances = self.advances + 1 if moved else 0
        self.last = (playing["ref"], playing["position"])
        return self.advances >= 2


class Growing:
    """Holds once the file of a running recording is bigger than at an earlier look."""

    def __init__(self):
        self.sizes = {}

    def __call__(self, state):
        grows = False
        for recording in state["recordings"]:
            name, size = recording["name"], recording["size"]
            if size is not None:
                grows = grows or size > self.sizes.setdefault(name, size)
        return grows


def isTimeshift(state):
    ref = serviceRef(state)
    return bool(ref) and TIMESHIFT_FILE in ref


class Still:
    """Holds once a timeshift has been at the same position for three looks in a row."""

    def __init__(self):
        self.positions = []

    def __call__(self, state):
        if not isTimeshift(state) or state["playing"]["position"] is None:
            self.positions = []
            return False
        position = state["playing"]["position"]
        if self.positions and abs(position - self.positions[0]) > STILL:
            self.positions = []
        self.positions.append(position)
        return len(self.positions) >= 3


def current(state, name):
    """The texts of the selected entry of a list."""
    return state["lists"].get(name, {}).get("current", [])


def count(state, name):
    return state["lists"].get(name, {}).get("count", 0)


class Context:
    """What the actions of a story work with and what they remember."""

    def __init__(self, runner, result, timeout):
        self.runner = runner
        self.result = result
        self.timeout = timeout
        self.before = None      # the service that played when the story started
        self.event = None       # the title of the event that is recorded
        self.job = None         # {"plugin", "name", "target"} of the job the story has started
        self.seen = None        # when the message that closes by itself was seen
        self.channel = None     # the reference of the channel the story zaps to
        self.live = None        # what plays when the story starts a movie
        self.recording = None   # the file of the recording the story has started

    def state(self):
        return self.runner.box.state()

    def press(self, name):
        self.runner.box.key(name)

    def sleep(self, seconds):
        time.sleep(seconds)

    def wait(self, condition, what):
        """The state as soon as condition(state) holds; Failed with `what` otherwise."""
        found, state = self.runner.waitFor(condition, max(self.runner.step_timeout, self.timeout))
        if not found:
            raise Failed(f"{what}; the box shows {describe(state)}")
        return state


# The actions: each function returns one, which is called with the context

def key(name):
    return lambda ctx: ctx.press(name)


def screen(*names, filled=None):
    """One of these screens is on top; filled: and its list of that name has entries."""
    def action(ctx):
        what = f"the screen {names[0]} did not appear" + (f" with entries in the list {filled}" if filled else "")
        ctx.wait(lambda s: s["screen"] in names and (not filled or count(s, filled) > 0), what)
    return action


def liveTV():
    return lambda ctx: ctx.wait(onLiveTV, "live TV did not come back")


def leaveToLiveTV():
    """EXIT until live TV is back: what the definition does not spell out."""
    return lambda ctx: ctx.runner.leave()


def originalService():
    return lambda ctx: ctx.wait(lambda s: serviceRef(s) == ctx.before, "the service from before the test does not play again")


def timeshiftPaused(settle):
    """The timeshift is played and stands still. settle: seconds first, in which the player opens its file and could start to play."""
    def action(ctx):
        ctx.sleep(settle)
        ctx.wait(Still(), "the timeshift is not paused")
    return action


def timeshiftPlays():
    def action(ctx):
        advances = Playing(ctx.before)
        ctx.wait(lambda s: advances(s) and isTimeshift(s), "the timeshift does not play")
    return action


def message(texts):
    """A message box with one of these texts is on top."""
    def action(ctx):
        ctx.wait(lambda s: s["screen"] == "MessageBox" and any(t in s["texts"].get("text", "") for t in texts),
                 f"no message '{texts[0]}'")
        ctx.runner.shot(ctx.result, "message")
    return action


def rememberEvent():
    """The title of the selected entry "HH:MM - title" of the event selection."""
    def action(ctx):
        texts = current(ctx.state(), "list")
        titles = [text.split(" - ", 1)[1] for text in texts if re.match(r"\d\d:\d\d - ", text)]
        if not titles:
            raise Failed(f"no event is selected (selected: {texts})")
        ctx.event = titles[0]
    return action


def lowerList():
    """The cockpit menu may have the cursor in its upper list (the bouquets): CHANNELDOWN gives it to the functions."""
    def action(ctx):
        if ctx.state()["screen"] == "CockpitMenu":
            ctx.press("CHANNELDOWN")
    return action


def moveTo(ctx, name, wanted, forward, back, what):
    """Presses `forward` (and `back`, where the list ends) until wanted(state) holds for the selection of the list `name`."""
    state = ctx.wait(lambda s: count(s, name) > 0, f"the list {name} has no entries")
    entries, direction = count(state, name), forward
    for _press in range(2 * entries):
        if wanted(state):
            return
        old = state["lists"][name]["index"]
        ctx.press(direction)
        ctx.sleep(ctx.runner.settle)
        state = ctx.state()
        if name not in state["lists"]:
            raise Failed(f"{what}: the list is gone, the box shows {describe(state)}")
        if state["lists"][name]["index"] == old:
            direction = back if direction == forward else forward
    if not wanted(state):
        raise Failed(f"{what}; the box shows {describe(state)}")


def select(name, text):
    """Selects the entry of a grid that has this text (a key of a menu entry, the folder of a plugin)."""
    return lambda ctx: moveTo(ctx, name, lambda s: text in current(s, name), "RIGHT", "LEFT", f"no entry {text} to select")


def jobSelected(ctx):
    return lambda s: any(isOwnJob(ctx, job) and job["selected"] for job in s["jobs"] or [])


def isOwnJob(ctx, job):
    return job["plugin"] == ctx.job["plugin"] and job["target"] == ctx.job["target"]


def pendingOf(state, *plugins):
    """The pending jobs of these job managers."""
    return [job for job in state["jobs"] or [] if job["plugin"] in plugins]


def recordingJobListed():
    """The job that records the remembered event is pending and can be selected in the list of JobCockpit."""
    def action(ctx):
        def pending(state):
            return next((job for job in pendingOf(state, TIMESHIFT_JOBS) if job["name"].endswith(f" - {ctx.event}")), None)
        what = f"no timeshift recording job for '{ctx.event}' is pending (an event that is about to end is recorded at once)"
        job = pending(ctx.wait(pending, what))
        ctx.job = {"plugin": job["plugin"], "name": job["name"], "target": job["target"]}
        moveTo(ctx, "list", jobSelected(ctx), "DOWN", "UP", f"the job '{job['name']}' is not in the list")
    return action


def selectOwnJob():
    """The red key acts on the selection: the story goes on only with its own job selected."""
    return lambda ctx: moveTo(ctx, "list", jobSelected(ctx), "DOWN", "UP", f"cannot select the job '{ctx.job['name']}'")


def jobCancelled():
    def action(ctx):
        ctx.wait(lambda s: s["jobs"] is not None and not any(isOwnJob(ctx, job) for job in s["jobs"]),
                 f"the job '{ctx.job['name']}' is still pending")
    return action


def noRecordingListed(load):
    """MovieCockpit marks no entry of its list as being recorded. load: seconds to wait for the list first."""
    def action(ctx):
        ctx.sleep(load)
        state = ctx.state()
        listed = state.get("movies")
        if listed is None:
            raise Failed(f"cannot tell what MovieCockpit lists; the box shows {describe(state)}")
        if listed["recording"]:
            raise Failed("MovieCockpit still shows a recording: " + ", ".join(listed["recording"]))
        target = ctx.job["target"]
        if target in listed["files"]:
            ctx.result.messages.append(f"note: the file of the cancelled recording is still in the list: {target}")
        else:
            ctx.result.messages.append(f"note: the cancelled recording is not in the list MovieCockpit shows: {target}")
    return action


def selectChoice(value):
    """Selects the entry of a choice box that stands for this answer."""
    return lambda ctx: moveTo(ctx, "list", lambda s: value in current(s, "list"), "DOWN", "UP", f"no choice '{value}' to select")


def recordingStarted():
    """A timer records and its file grows: that file is the recording of the story."""
    def action(ctx):
        grows = Growing()
        state = ctx.wait(lambda s: grows(s) and len(s["recordings"]) == 1 and s["recordings"][0]["path"], "no recording runs")
        ctx.recording = state["recordings"][0]["path"]
    return action


def movies(state):
    """What MovieCockpit lists, an empty dict while it is not on top."""
    return state.get("movies") or {}


def recordingListed():
    def action(ctx):
        state = ctx.wait(lambda s: ctx.recording in movies(s).get("files", ()), f"the recording is not listed: {ctx.recording}")
        if ctx.recording not in state["movies"]["recording"]:
            ctx.result.messages.append("note: MovieCockpit does not mark the running recording as being recorded")
    return action


def selectRecording():
    return lambda ctx: moveTo(ctx, "list", lambda s: movies(s).get("selected") == ctx.recording, "DOWN", "UP",
                              f"cannot select the recording {ctx.recording}")


def recordingPlays():
    def action(ctx):
        advances = Playing(ctx.before)
        ctx.wait(lambda s: advances(s) and ctx.recording in serviceRef(s), "the recording does not play")
    return action


def redOnRecording(load):
    """The red key deletes: it is pressed only with the recording of the story selected and nothing else marked. load: seconds
    for the list to be there again first."""
    def action(ctx):
        ctx.sleep(load)
        state = ctx.wait(lambda s: movies(s).get("files"), "the list of MovieCockpit is not there")
        if state["movies"]["selected"] != ctx.recording:
            ctx.result.messages.append("note: the recording was not selected any more after the player")
            selectRecording()(ctx)
            state = ctx.state()
        found = movies(state)
        others = [path for path in found.get("marked", ()) if path != ctx.recording]
        if found.get("selected") != ctx.recording or others:
            raise Failed(f"red is not pressed: it would not delete only the recording (selected: {found.get('selected')}, marked: {others})")
        ctx.press("RED")
    return action


def confirmDeletion():
    """OK on the question, which has to name the recording of the story and to have "yes" selected."""
    def action(ctx):
        name = ctx.recording.rsplit("/", 1)[-1][:60]        # the helper cuts long texts
        ctx.wait(lambda s: s["screen"] == "MessageBox" and name in s["texts"].get("text", "")
                 and s["lists"].get("list", {}).get("index") == 0, f"no question about '{name}' with yes selected")
        ctx.press("OK")
    return action


def recordingGone():
    def action(ctx):
        ctx.wait(lambda s: s["screen"] == "MovieCockpit" and movies(s) and ctx.recording not in movies(s)["files"]
                 and all(r["path"] != ctx.recording for r in s["recordings"]),
                 f"the recording is still listed or still recorded: {ctx.recording}")
    return action


def firstSelected(name):
    """The list has entries and its first one is selected."""
    return lambda ctx: ctx.wait(lambda s: count(s, name) > 0 and s["lists"][name]["index"] == 0,
                                f"the first entry of the list {name} is not selected")


def streamPlays():
    def action(ctx):
        advances = Playing(ctx.before)
        ctx.wait(advances, "the movie does not play")
    return action


def streamJobEnded():
    """The download that ran for the playback is not pending any more."""
    return lambda ctx: ctx.wait(lambda s: s["jobs"] is not None and not pendingOf(s, STREAM_JOBS),
                                "the download of the playback is still pending")


def downloadAdded(texts):
    """The message that the download has been added, and its job, which is the one of the story from here on."""
    def action(ctx):
        state = ctx.wait(lambda s: s["screen"] == "MessageBox" and any(t in s["texts"].get("text", "") for t in texts),
                         f"no message '{texts[0]}'")
        ctx.seen = time.monotonic()
        jobs = pendingOf(state, DOWNLOAD_JOBS)
        if len(jobs) != 1:
            raise Failed(f"expected one pending download job, there are {len(jobs)}")
        ctx.job = {"plugin": jobs[0]["plugin"], "name": jobs[0]["name"], "target": jobs[0]["target"]}
    return action


def confirmMessage(closes, under):
    """OK on the message seen before. It closes by itself after `closes` seconds, and OK on the screen `under` it would start
    a playback: OK is only pressed while the message is certainly still there. It may be up to `settle` older than seen."""
    def action(ctx):
        state = ctx.state()
        if state["screen"] == "MessageBox" and time.monotonic() - ctx.seen < closes - ctx.runner.settle - 0.5:
            ctx.press("OK")
        else:
            ctx.result.messages.append("note: OK was not pressed: the message closes by itself, and was about to or had done so")
        ctx.wait(lambda s: s["screen"] == under, "the message does not close")
    return action


def downloadListed():
    """The download of the story is still pending and can be selected in the list of JobCockpit."""
    def action(ctx):
        if not any(isOwnJob(ctx, job) for job in ctx.state()["jobs"] or []):
            raise Failed(f"'{ctx.job['name']}' is not pending any more; if it has finished before it could be cancelled, its "
                         f"file stays: {ctx.job['target']}")
        selectOwnJob()(ctx)
    return action


def cleanedUp():
    """JobCockpit lists only jobs that are pending: no finished or failed one is left."""
    def action(ctx):
        ctx.wait(lambda s: s["screen"] == "JobCockpit" and s["jobs"] is not None and count(s, "list") == len(s["jobs"])
                 and not any(isOwnJob(ctx, job) for job in s["jobs"]),
                 "finished or failed jobs are still listed after the cleanup")
    return action


def sameService(played, reference):
    """Whether the played reference is that service. The address in it may be another one: a service of an internet plugin is
    played with the address it resolves to."""
    return bool(played and reference) and played.split(":")[:10] == reference.split(":")[:10]


def zapBack(box, played):
    """Zaps through the web interface to what has been played. A service of an internet plugin is played with the address it
    resolves to: no bouquet has that, and the web interface cannot zap to it. So the entry of the bouquet is looked up."""
    references = [ref for bouquet in box.services() for ref in box.services(bouquet)]
    box.zap(played if played in references else next((ref for ref in references if sameService(played, ref)), played))


def cockpitList(button, titles):
    """The key that gives the cursor to a list of the cockpit menu, whose title then says so."""
    def action(ctx):
        ctx.press(button)
        ctx.wait(lambda s: s["screen"] == "CockpitMenu" and s["title"] in titles, f"the cockpit menu is not on '{titles[0]}'")
    return action


def zapFirstChannel(bouquet):
    """In the channel list: its top, OK. The list does not tell what is selected: what plays then is checked."""
    def action(ctx):
        channels = [ref for ref in ctx.runner.box.services(bouquet) if not int(ref.split(":")[1]) & 0x47]   # no folders or markers
        if not channels:
            raise Failed(f"the bouquet has no channels: {bouquet}")
        ctx.channel = channels[0]
        ctx.press("HOME")
        ctx.sleep(ctx.runner.settle)
        ctx.press("OK")
    return action


def channelPlays(seconds):
    """After these seconds: live TV shows the channel, and it advances (or, without a position, has a picture)."""
    def action(ctx):
        ctx.sleep(seconds)
        advances = Playing(None)

        def plays(state):
            moves = advances(state)
            playing = state["playing"]
            still = bool(playing) and playing["position"] is None and playing["picture"]
            return onLiveTV(state) and sameService(serviceRef(state), ctx.channel) and (moves or still)

        ctx.wait(plays, f"the first channel does not play ({ctx.channel})")
    return action


def selectFirstMovie():
    """The first movie of the list of titles: from its top downwards. A list of categories is opened first, on its first one."""
    def action(ctx):
        def top():
            ctx.press("HOME")
            ctx.wait(lambda s: s["lists"].get("feedlist", {}).get("index") == 0, "cannot move to the top of the list")

        top()
        if "menu" in current(ctx.state(), "feedlist"):
            ctx.press("OK")
            ctx.sleep(ctx.runner.settle)
            top()
        for _entry in range(MOVIE_SEARCH):
            state = ctx.state()
            if "movie" in current(state, "feedlist"):
                ctx.live = serviceRef(state)
                return
            ctx.press("DOWN")
            ctx.sleep(ctx.runner.settle)
        raise Failed(f"there is no movie among the first {MOVIE_SEARCH} entries")
    return action


def moviePlays(screens, seconds):
    """After these seconds: a player is on top, and something else than before advances."""
    def action(ctx):
        ctx.sleep(seconds)
        advances = Playing(ctx.live)
        ctx.wait(lambda s: advances(s) and s["screen"] in screens, "the movie does not play")
    return action


def channelBack():
    return lambda ctx: ctx.wait(lambda s: sameService(serviceRef(s), ctx.channel), "the channel from before the movie does not play again")


def closePlugin(name, under):
    """EXIT, twice if the first one only goes back a level in the lists of the plugin."""
    def action(ctx):
        ctx.press("EXIT")
        ctx.sleep(ctx.runner.settle)
        if ctx.state()["screen"] == name:
            ctx.press("EXIT")
        ctx.wait(lambda s: s["screen"] in under, f"the screen {name} does not close")
    return action


def restoreService():
    """Back to what played before the story: with the key that goes back in the zap history, which brings its bouquet back as
    well; if that does not lead there, by the web interface."""
    def action(ctx):

        def back(s):
            return onLiveTV(s) and serviceRef(s) == ctx.before

        if back(ctx.state()):
            return
        ctx.press("PREVIOUS")
        ctx.sleep(ctx.runner.settle)
        if ctx.state()["screen"] != LIVE_TV:        # the history is shown as a menu, with the previous channel selected
            ctx.press("OK")
        found, _state = ctx.runner.waitFor(back, ctx.runner.step_timeout)
        if not found:
            ctx.runner.leave()
            zapBack(ctx.runner.box, ctx.before)
            ctx.result.messages.append("note: the zap history did not lead back to the channel from before, it was zapped to "
                                       "through the web interface: the channel list may still be on another bouquet")
            ctx.wait(back, "the channel from before the test does not play again")
    return action


def helperTooOld(state):
    return state.get("jobs") is None or state.get("api", 0) < HELPER_API


def notReady(state):
    """Why a story must not start, None when it may."""
    if state.get("api", 0) < HELPER_API:
        return "the helper plugin on the box is too old"
    if state.get("jobs") is None:
        return "the helper plugin cannot tell what jobs run"
    jobs = [job["name"] for job in pendingOf(state, *STORY_JOBS)]
    if jobs:
        return f"a timeshift recording or download job is pending on the box ({', '.join(jobs)})"
    if not state["playing"]:
        return "nothing is played"
    return None


def play(runner, spec, result):
    """Runs the story of a scenario up to its first failing line. Returns the context."""
    ctx = Context(runner, result, spec["timeout"])
    ctx.before = serviceRef(ctx.state())
    for number, (line, actions) in enumerate(spec["story"], 1):
        try:
            for action in actions:
                action(ctx)
        except Failed as e:
            runner.shot(result, f"{number}. {line}")
            result.fail(f"step {number} ({line}): {e}")
            break
        if actions:
            runner.shot(result, f"{number}. {line}")
    return ctx


def leftBehind(ctx, state):
    """What the box still does after a story that it did not do before, None when nothing."""
    jobs = [job["name"] for job in pendingOf(state, *STORY_JOBS)]
    if jobs:
        return f"a job of the test is still pending ({', '.join(jobs)}): cancel it in JobCockpit"
    if state["recordings"]:
        return f"the box is still recording ({', '.join(r['name'] for r in state['recordings'])}): stop it on the box"
    if serviceRef(state) != ctx.before:
        return f"the box does not play what it played before, but {serviceRef(state)}"
    return None
