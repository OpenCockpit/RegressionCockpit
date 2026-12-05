#!/usr/bin/env python3
# Copyright (C) 2018-2026 by xcentaurix
# License: GNU General Public License v3.0
#
# Runs the regression tests against a box:
#   python regression.py --host 192.168.1.100 --logs X:/home/root/logs
# It takes over the screen of the box: it only starts on live TV, when nothing is recorded or streamed.


import argparse
import html
import os
import random
import re
import shutil
import sys
import time

import scenario
import stress
from box import KEYS, OUT_OF_FILES, Box, BoxError, Logs, findProblems
from scenario import Growing, Playing, describe, onLiveTV, serviceRef
from specs import TESTS, SCENARIOS, SAME, OTHER, MAIN, MOVED, BACK, PLAYING, STOPPED, RECORDING, NOT_RECORDING


SETTLE = 1.0            # seconds after a key before the screen is looked at
STEP_TIMEOUT = 15       # seconds a key may take to lead to the expected screen
EXIT_PRESSES = 8        # EXIT presses at most to get back to live TV

PASS, FAIL, SKIP = "PASS", "FAIL", "SKIP"

RUNNING = "running"     # in the report folder: where a run puts its screenshots until it is finished
FILE_KINDS = 5          # of the open files of enigma2: so many of those that changed most are named with the result


OLD_HELPER = "the helper plugin on the box is too old: copy its new files to the box and restart enigma2"


class Abort(Exception):
    """The run cannot go on: the box is busy, was restarted or does not come back to live TV."""


class Result:

    def __init__(self, name):
        self.name = name
        self.status = PASS
        self.messages = []
        self.shots = []
        self.log = []
        self.trail = []     # what a stress test has done, for the report of a failure

    def fail(self, message):
        self.status = FAIL
        self.messages.append(message)


def needed(spec):
    """The plugins (their folders) a test or scenario needs."""
    return spec.get("needs", [spec["plugin"]])


def mainLists(state, name):
    """The lists a test looks at: the one it names, or all of the screen."""
    lists = state["lists"]
    if name is None:
        return lists
    return {name: lists[name]} if name in lists else {}


def entries(state, name):
    return max((item["count"] for item in mainLists(state, name).values()), default=0)


def positions(state, names):
    return {name: state["lists"].get(name, {}).get("index") for name in names}


def changes(first, last):
    """[(what, how many more than before)] of two counts of the open files, those that changed most first."""
    kinds = set(first["kinds"]) | set(last["kinds"])
    found = [(kind, last["kinds"].get(kind, 0) - first["kinds"].get(kind, 0)) for kind in kinds]
    return sorted((item for item in found if item[1]), key=lambda item: (-item[1], item[0]))


def reportFiles(result, samples, to_the_end):
    """Adds to the result of a test what enigma2 had open before it, at the most and at its end. to_the_end: False when the
    last count is from before the end of the test."""
    if not samples:
        return
    first, last = samples[0], samples[-1]
    most = max(sample["count"] for sample in samples)
    text = f"open files of enigma2: {first['count']} before, {last['count']} {'after' if to_the_end else 'when last counted'}"
    if most > max(first["count"], last["count"]):
        text += f", {most} at most"
    if last.get("limit"):
        text += f", limit {last['limit']}"
    changed = changes(first, last)[:FILE_KINDS]
    if changed:
        text += " (" + ", ".join(f"{count:+} {kind}" for kind, count in changed) + ")"
    result.messages.append(text)
    kinds = sorted(set(first["kinds"]) | set(last["kinds"]), key=lambda kind: (-last["kinds"].get(kind, 0), kind))
    result.log += ["", "open files by kind, before and then:"]
    result.log += [f"{first['kinds'].get(kind, 0):6}{last['kinds'].get(kind, 0):6}  {kind}" for kind in kinds]


class Runner:

    def __init__(self, box, logs, folder, settle=SETTLE, step_timeout=STEP_TIMEOUT, out=print, rounds=stress.ROUNDS, seed=0):
        self.box = box
        self.logs = logs
        self.folder = folder
        self.settle = settle
        self.step_timeout = step_timeout
        self.out = out
        self.rounds = rounds    # of a stress test
        self.seed = seed        # ... and what its keys are chosen by
        self.before = None      # the service that played when the test started
        self.files = []         # the counts of the open files of enigma2 during the test

    def checkIdle(self):
        """The box must not be in use: raises Abort when it records, streams, sleeps or shows something else than live TV."""
        status = self.box.status()
        for key, what in (("isRecording", "the box is recording"), ("isStreaming", "the box is streaming"),
                          ("inStandby", "the box is in standby")):
            if str(status.get(key, "false")).lower() == "true":
                raise Abort(what)
        state = self.box.state()
        if "recordings" not in state:
            raise Abort(OLD_HELPER)
        if not onLiveTV(state):
            raise Abort(f"the box does not show live TV but {describe(state)}")

    def countFiles(self):
        """Counts what enigma2 has open, for the result of the test. None when that cannot be told: the helper is too old,
        the box does not answer, or enigma2 is not the one the test started with."""
        try:
            sample = self.box.files()
        except BoxError:
            return None
        if self.files and sample["pid"] != self.files[0]["pid"]:
            return None
        self.files.append(sample)
        return sample

    def waitFor(self, condition, timeout):
        """(True, state) as soon as condition(state) holds, (False, the last state) after timeout seconds."""
        end = time.monotonic() + timeout
        while True:
            time.sleep(self.settle)
            state = self.box.state()
            if condition(state):
                return True, state
            if time.monotonic() >= end:
                return False, state

    def shot(self, result, label):
        name = f"{result.name}_{len(result.shots):02d}.jpg"
        try:
            self.box.screenshot(os.path.join(self.folder, name))
            result.shots.append((label, name))
        except BoxError as e:
            result.messages.append(f"no screenshot ({label}): {e}")

    def steps(self, spec, result):
        self.before = serviceRef(self.box.state())
        self.box.open(spec["plugin"])
        found, state = self.waitFor(lambda s: s["screen"] == spec["screen"], spec["timeout"])
        if found:
            time.sleep(spec["load"])    # the screen is there before it is drawn and filled
            state = self.box.state()
            found = state["screen"] == spec["screen"]       # a message box may have come up while it loaded
        name, minimum = spec["items"], spec["minimum"]
        if found and entries(state, name) < minimum:     # it may still be loading
            _filled, state = self.waitFor(lambda s: entries(s, name) >= minimum, spec["timeout"])
        self.shot(result, "opened")
        if not found:
            result.fail(f"the screen {spec['screen']} did not appear, the box shows {describe(state)}")
            return
        what = f"the list {name}" if name else "a list"
        if minimum and name and name not in state["lists"]:
            result.fail(f"{what} is not on the screen (lists there: {', '.join(state['lists']) or 'none'})")
            return
        if entries(state, name) < minimum:
            result.fail(f"{what} has {entries(state, name)} entries, expected at least {minimum}")
            return
        self.keys(spec, result, state)

    def keys(self, spec, result, state):
        name = spec["items"]
        depth = len(state["stack"])

        def onMain(s):
            return s["screen"] == spec["screen"] and len(s["stack"]) == depth

        before = {}     # where the lists were that the last MOVED has moved
        for key, expected in spec["steps"]:
            if expected in (PLAYING, STOPPED, RECORDING, NOT_RECORDING):
                self.box.key(key)
                if not self.watch(spec, result, key, expected):
                    return
                continue
            movable = entries(state, name) >= 2
            if expected in (MOVED, BACK) and not movable:
                if expected == MOVED:
                    result.messages.append(f"fewer than two entries: that {key} moves the selection is not checked")
                expected = SAME
            old = positions(state, mainLists(state, name))
            self.box.key(key)
            condition = {
                SAME: onMain,
                MAIN: onMain,
                OTHER: lambda s: len(s["stack"]) > depth,
                MOVED: lambda s, old=old: onMain(s) and positions(s, old) != old,
                BACK: lambda s: onMain(s) and positions(s, before) == before,
            }[expected]
            found, state = self.waitFor(condition, self.step_timeout)
            if expected not in (SAME, BACK):
                self.shot(result, f"after {key}")
            if not found:
                if not onMain(state) and expected != OTHER:
                    result.fail(f"after {key}: expected {spec['screen']}, the box shows {describe(state)}")
                elif expected == OTHER:
                    result.fail(f"after {key}: expected another screen over it, the box shows {describe(state)}")
                elif expected == MOVED:
                    result.fail(f"after {key}: the selection did not move")
                else:
                    result.fail(f"after {key}: the selection is not back where it was ({before} expected, {positions(state, before)} there)")
                return
            if expected == MOVED:
                now = positions(state, old)
                before = {item: index for item, index in old.items() if now[item] != index}

    def watch(self, spec, result, key, expected):
        """Waits for what a key does to playback or recording. False when it does not happen."""
        condition = {
            PLAYING: Playing(self.before),
            STOPPED: lambda s: serviceRef(s) == self.before,
            RECORDING: Growing(),
            NOT_RECORDING: lambda s: not s["recordings"],
        }[expected]
        found, state = self.waitFor(condition, max(self.step_timeout, spec["timeout"]))
        self.shot(result, f"after {key}")
        if found:
            return True
        playing, recordings = state["playing"], state["recordings"]
        if expected == PLAYING:
            if not playing or playing["ref"] == self.before:
                result.fail(f"after {key}: nothing new is played, the box shows {describe(state)}")
            elif playing["position"] is None and playing["picture"]:
                result.messages.append(f"after {key}: no play position: checked only that there is a picture")
                return True
            else:
                result.fail(f"after {key}: the playback does not advance ({playing['ref']})")
        elif expected == STOPPED:
            result.fail(f"after {key}: the service from before the test does not play again, but {serviceRef(state)}")
        elif expected == RECORDING:
            if not recordings:
                result.fail(f"after {key}: nothing is recorded, the box shows {describe(state)}")
            elif all(r["size"] is None for r in recordings):
                result.messages.append(f"after {key}: no file size: checked only that a timer records")
                return True
            else:
                result.fail(f"after {key}: the recording does not grow ({', '.join(r['name'] for r in recordings)})")
        else:
            result.fail(f"after {key}: still recording {', '.join(r['name'] for r in recordings)}")
        return False

    def story(self, spec, result):
        """A scenario: raises Abort when it does not leave the box as it was. Nothing is stopped from here."""
        ctx = scenario.play(self, spec, result)
        self.leave()
        found, state = self.waitFor(lambda s: scenario.leftBehind(ctx, s) is None, self.step_timeout)
        if not found:
            raise Abort(f"after the test {scenario.leftBehind(ctx, state)}")

    def stressTest(self, spec, result):
        """Raises Abort when it leaves the box recording. Nothing is stopped from here."""
        def pending():
            return {f"{job.get('plugin')}: {job.get('name')}" for job in self.box.state().get("jobs", [])}

        before = pending()
        stress.play(self, spec, result)
        self.leave()
        found, state = self.waitFor(lambda s: not s["recordings"], self.step_timeout)
        if not found:
            names = ", ".join(r["name"] for r in state["recordings"])
            raise Abort(f"the box is recording after the test ({names}): stop it on the box")
        left = pending() - before
        if left:
            result.messages.append("note: jobs are pending that were not there before: " + ", ".join(sorted(left)))

    def checkReady(self, spec):
        """Raises Abort when the box must not run this test now."""
        self.checkIdle()
        if "story" in spec or "stress" in spec:
            reason = scenario.notReady(self.box.state())
            if reason:
                raise Abort(reason)

    def checkLeft(self, spec):
        """A test that plays or records has to leave the box as it was: raises Abort otherwise. Nothing is stopped from here."""
        used = {expected for _key, expected in spec["steps"]}
        if used & {PLAYING, STOPPED}:
            found, state = self.waitFor(lambda s: serviceRef(s) == self.before, self.step_timeout)
            if not found:
                raise Abort(f"after the test the box does not play what it played before, but {serviceRef(state)}")
        if used & {RECORDING, NOT_RECORDING}:
            found, state = self.waitFor(lambda s: not s["recordings"], self.step_timeout)
            if not found:
                names = ", ".join(r["name"] for r in state["recordings"])
                raise Abort(f"the box is still recording after the test ({names}): stop it on the box")

    def leave(self):
        """EXIT until live TV is back."""
        state = self.box.state()
        presses = 0
        while not onLiveTV(state):
            if presses == EXIT_PRESSES:
                raise Abort(f"EXIT does not lead back to live TV, the box shows {describe(state)}")
            self.box.key("EXIT")
            presses += 1
            time.sleep(self.settle)
            state = self.box.state()

    def run(self, spec, result):
        """Fills result; raises Abort when no further test may run."""
        try:
            self.checkReady(spec)
        except (Abort, BoxError) as e:
            result.status = SKIP        # not run: nothing is known about the plugin
            result.messages.append(str(e))
            raise
        mark = self.logs.mark()
        abort = None
        self.files = []
        self.countFiles()
        self.box.viaWeb.clear()
        try:
            if "story" in spec:
                self.story(spec, result)
            elif "stress" in spec:
                self.stressTest(spec, result)
            else:
                self.steps(spec, result)
                self.leave()
                self.checkLeft(spec)
        except BoxError as e:
            result.fail(str(e))
            abort = Abort(f"the box does not answer as expected: {e}")
        except Abort as e:
            result.fail(str(e))
            abort = e
        counted = self.countFiles() is not None
        lines, restarted, crashes = self.logs.since(mark)
        tracebacks, errors = findProblems(lines)
        if crashes:
            result.fail("new crash log: " + ", ".join(crashes))
        if restarted:
            result.fail("enigma2 was restarted during the test")
            abort = abort or Abort("enigma2 was restarted")
        if tracebacks:
            result.fail(f"{len(tracebacks)} traceback(s) in the log")
            result.log += [line for block in tracebacks for line in block + [""]]
        exhausted = [line for line in lines if OUT_OF_FILES in line]
        if exhausted:
            result.fail(f"enigma2 ran out of open files: {len(exhausted)} line(s) with \"{OUT_OF_FILES}\" in the log")
            result.log += exhausted + [""]
        if errors:
            result.messages.append(f"{len(errors)} error message(s) in the log (not counted as a failure)")
            result.log += errors
        if result.trail and result.status == FAIL:
            result.log = ["the last actions:"] + result.trail[-stress.TRAIL:] + [""] + result.log
        reportFiles(result, self.files, counted)
        if self.box.viaWeb:
            reasons = {}
            for name, why in self.box.viaWeb.items():
                reasons.setdefault(why, []).append(name)
            result.messages.append("keys sent through the web interface, not as the remote control's: "
                                   + "; ".join(f"{', '.join(sorted(names))} ({why})" for why, names in reasons.items()))
        if abort:
            raise abort

    def runAll(self, tests):
        """(results, None) or (results so far, why the run was aborted)."""
        results = []
        try:
            self.checkIdle()
            installed = set(self.box.plugins())
            for spec in tests:
                result = Result(spec["plugin"])
                results.append(result)
                missing = [name for name in needed(spec) if name not in installed]
                if missing:
                    result.status = SKIP
                    result.messages.append("not in the plugin menu of the box" + (f": {', '.join(missing)}" if "needs" in spec else ""))
                else:
                    self.run(spec, result)
                self.out(f"{result.status}  {result.name}" + "".join(f"\n      {m}" for m in result.messages))
        except (Abort, BoxError) as e:
            if results:
                self.out(f"{results[-1].status}  {results[-1].name}" + "".join(f"\n      {m}" for m in results[-1].messages))
            return results, str(e)
        return results, None


def writeReport(path, results, aborted, host):
    escape = html.escape
    counts = {status: sum(r.status == status for r in results) for status in (PASS, FAIL, SKIP)}
    parts = ["<!DOCTYPE html><meta charset='utf-8'><title>Regression test</title>",
             "<style>body{font-family:sans-serif;margin:2em}img{width:320px;margin:4px;border:1px solid #888}"
             ".PASS{color:#070}.FAIL{color:#b00}.SKIP{color:#777}pre{background:#eee;padding:1em;overflow:auto}"
             "figure{display:inline-block;margin:0}</style>",
             f"<h1>Regression test of {escape(host)}, {time.strftime('%Y-%m-%d %H:%M')}</h1>",
             f"<p>{counts[PASS]} passed, {counts[FAIL]} failed, {counts[SKIP]} skipped</p>"]
    if aborted:
        parts.append(f"<p class='FAIL'><b>Aborted:</b> {escape(aborted)}</p>")
    for result in results:
        parts.append(f"<h2 class='{result.status}'>{result.status} {escape(result.name)}</h2>")
        parts += [f"<p>{escape(message)}</p>" for message in result.messages]
        parts += [f"<figure><a href='{name}'><img src='{name}'></a><figcaption>{escape(label)}</figcaption></figure>"
                  for label, name in result.shots]
        if result.log:
            parts.append(f"<pre>{escape(chr(10).join(result.log))}</pre>")
    with open(path, "w", encoding="utf-8") as report:
        report.write("\n".join(parts))


def removeReport(path):
    """Removes a report and the screenshots it shows, which are beside it."""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as report:
        shown = re.findall(r"<img src='([^'/]+\.jpg)'>", report.read())
    for name in [os.path.join(os.path.dirname(path), name) for name in shown] + [path]:
        if os.path.exists(name):
            os.remove(name)


def saveResults(results, aborted, host, tests, new, reports):
    """Writes the report of each test of a run, <reports>/<plugin>/<test>.html with its screenshots beside it, in the place
    of the one of the run before. A test that did not run keeps that one. new: the folder with the screenshots of the run.
    Returns the paths of the reports written."""
    plugins = {spec["plugin"]: needed(spec)[0] for spec in tests}     # a scenario: the first plugin it needs
    written = []
    for number, result in enumerate(results, 1):
        folder = os.path.join(reports, plugins[result.name])
        path = os.path.join(folder, result.name + ".html")
        if result.status == SKIP and os.path.exists(path):
            continue
        os.makedirs(folder, exist_ok=True)
        removeReport(path)
        for _label, name in result.shots:
            os.replace(os.path.join(new, name), os.path.join(folder, name))
        writeReport(path, [result], aborted if number == len(results) else None, host)
        written.append(path)
    shutil.rmtree(new, ignore_errors=True)
    return written


def check(client, tests, out=print):
    """Only reads from the box: is it ready for a run? Returns the exit code."""
    try:
        status = client.status()
        out(f"web interface: ok (recording: {status.get('isRecording')}, standby: {status.get('inStandby')})")
        try:
            state = client.state()
        except BoxError as e:
            if "HTTP 404" not in str(e):
                raise
            out("not ready: the helper plugin does not answer. Is it installed, and was enigma2 restarted since?")
            return 2
        if "recordings" not in state:
            out(f"not ready: {OLD_HELPER}")
            return 2
        out(f"helper plugin: ok, the box shows {describe(state)}" + ("" if onLiveTV(state) else " - not live TV"))
        if any("story" in t for t in tests) and scenario.helperTooOld(state):
            out(f"not ready: {OLD_HELPER}")
            return 2
        installed = set(client.plugins())
        try:
            files = client.files()
            out(f"open files of enigma2: {files['count']}, limit {files['limit']}")
        except BoxError as e:
            if "HTTP 404" not in str(e):
                raise
            out("open files of enigma2: not counted, the helper plugin on the box is too old for that")
        if client.webkeys:
            out("keys: through the web interface, as asked for")
        else:
            try:
                remote = client.remote(sorted(KEYS))
                out(f"keys: pressed on \"{remote['name']}\""
                    + (f"; through the web interface, as it does not have them: {', '.join(remote['missing'])}" if remote["missing"] else ""))
            except BoxError as e:
                if "HTTP 404" in str(e):
                    out("keys: through the web interface, the helper plugin on the box is too old to press them")
                elif "HTTP 409" in str(e):
                    out(f"keys: through the web interface, {str(e).rsplit('HTTP 409: ', maxsplit=1)[-1]}")
                else:
                    raise
    except BoxError as e:
        out(f"not ready: {e}")
        return 2
    out("tested: " + (", ".join(t["plugin"] for t in tests if installed.issuperset(needed(t))) or "-"))
    out("not in the plugin menu: " + (", ".join(sorted({n for t in tests for n in needed(t)} - installed)) or "-"))
    out("in the plugin menu without a test: " + (", ".join(sorted(installed - {t["plugin"] for t in TESTS})) or "-"))
    return 0


def chooseTests(ask=input, out=print):
    """The start menu: the tests of the number or name the user gives, None when they give nothing."""
    specs = TESTS + SCENARIOS
    out(" 0  all")
    for number, spec in enumerate(specs, 1):
        out(f"{number:2}  {spec['plugin']}" + ("   (scenario)" if "story" in spec else ""))
    out(" s  stress: tries to make plugins and enigma2 fail (not part of all)")
    while True:
        answer = ask("Select by number or name (nothing: leave): ").strip().lower()
        if not answer:
            return None
        if answer in {"0", "all"}:
            return specs
        if answer in {"s", "stress"}:
            return stress.STRESS
        found = [spec for number, spec in enumerate(specs, 1) if answer in (str(number), spec["plugin"].lower())]
        found = found or [spec for spec in stress.STRESS if answer == spec["plugin"].lower()]
        if found:
            return found
        out(f"there is no test {answer}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Regression tests of the Cockpit plugins on a box")
    parser.add_argument("--host", help="name or address of the box (its web interface)")
    parser.add_argument("--logs", help="the log folder of enigma2, e.g. X:/home/root/logs")
    parser.add_argument("--user", help="login of the web interface, if it asks for one")
    parser.add_argument("--password", default=os.environ.get("REGRESSION_PASSWORD"), help="or the variable REGRESSION_PASSWORD")
    parser.add_argument("--only", nargs="+", metavar="NAME", help="run only these tests (plugins) or scenarios")
    parser.add_argument("--scenarios", action="store_true",
                        help="run the scenarios instead of the smoke tests: they record, and take longer")
    parser.add_argument("--stress", action="store_true",
                        help="run the stress tests instead: random keys, closing while loading, zapping")
    parser.add_argument("--rounds", type=int, default=stress.ROUNDS, help="rounds of each stress test")
    parser.add_argument("--seed", type=int, help="the keys of an earlier stress run again")
    parser.add_argument("--reports", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "reports"))
    parser.add_argument("--menu", action="store_true", help="choose the test in a menu, by number or name, or all")
    parser.add_argument("--list", action="store_true", help="show the tests and leave")
    parser.add_argument("--check", action="store_true", help="only look whether the box is ready, press nothing")
    parser.add_argument("--yes", action="store_true", help="do not ask before the first key is pressed")
    parser.add_argument("--webkeys", action="store_true",
                        help="press the keys through the web interface, not on the input device of the remote control")
    args = parser.parse_args(argv)
    if args.menu and (args.only or args.scenarios or args.stress or args.list or args.check):
        parser.error("--menu goes without --only, --scenarios, --stress, --list and --check")

    everything = TESTS + SCENARIOS + stress.STRESS
    tests = stress.STRESS if args.stress else SCENARIOS if args.scenarios else TESTS
    if args.only:
        unknown = set(args.only) - {t["plugin"] for t in everything}
        if unknown:
            parser.error("no test for: " + ", ".join(sorted(unknown)))
        tests = [t for t in everything if t["plugin"] in args.only]
    if args.list:
        for spec in tests if args.scenarios or args.stress or args.only else everything:
            if "stress" in spec:
                print(f"{spec['plugin']:22} stress test")
            elif "story" in spec:
                print(f"{spec['plugin']:22} scenario of regression/{spec['definition']}")
                print("".join(f"{'':23}{number}. {line}\n" for number, (line, _actions) in enumerate(spec["story"], 1)), end="")
            else:
                print(f"{spec['plugin']:22} screen {spec['screen']:20} keys {' '.join(key for key, _expected in spec['steps']) or '-'}")
        return 0
    if args.check:
        if not args.host:
            parser.error("--host is needed")
        return check(Box(args.host, args.user, args.password, webkeys=args.webkeys), tests)
    if not args.host or not args.logs:
        parser.error("--host and --logs are needed")
    if not os.path.isdir(args.logs):
        parser.error(f"no folder {args.logs}")

    logs = Logs(args.logs)
    if not logs.newest():
        parser.error(f"no Enigma2_debug_*.log in {args.logs}: switch the debug log of enigma2 on")
    if args.menu:
        tests = chooseTests()
        if tests is None:
            return 0
    if not args.yes:
        records = " A scenario records or downloads on it and removes that again." if any("story" in t for t in tests) else ""
        # a program for the terminal: asking there is what is wanted
        if any("stress" in t for t in tests):
            records += " A stress test presses random keys and tries to crash enigma2."
        answer = input(f"The tests take over the screen of {args.host} and press keys on it.{records} Start? [y/N] ")  # pylint: disable=bad-builtin
        if answer.strip().lower() not in ("y", "yes"):
            return 2
    folder = os.path.join(args.reports, RUNNING)
    shutil.rmtree(folder, ignore_errors=True)       # of a run that was killed
    os.makedirs(folder)
    seed = random.randrange(100000) if args.seed is None else args.seed
    if any("stress" in t for t in tests):
        print(f"stress seed {seed}, {args.rounds} rounds")
    runner = Runner(Box(args.host, args.user, args.password, webkeys=args.webkeys), logs, folder, rounds=args.rounds, seed=seed)
    results, aborted = runner.runAll(tests)
    written = saveResults(results, aborted, args.host, tests, folder, args.reports)
    if aborted:
        print(f"ABORTED: {aborted}")
    for path in written:
        print(f"report: {path}")
    if len(written) < len(results):
        print(f"{len(results) - len(written)} test(s) did not run: their reports of before are kept")
    if aborted:
        return 2
    return 1 if any(r.status == FAIL for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
