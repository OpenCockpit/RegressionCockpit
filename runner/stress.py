# Copyright (C) 2018-2026 by xcentaurix
# License: GNU General Public License v3.0
#
# Stress tests: they try to make a plugin or enigma2 fail, with random keys at an uneven pace. They expect nothing of a
# screen: a test fails on what the runner looks for anyway, a traceback in the log, a crash log, a restart of enigma2, no
# open files left, a box that does not answer, or no way back to live TV.
#
# What is pressed is limited, so that nothing is deleted, saved or confirmed. Never the colour keys, the number keys, REC or
# STOP. OK only on the main screen of a plugin where it opens or plays, never on what has been opened over it (a menu, a
# question), and on no other main screen: MediathekCockpit, for one, downloads over the file of the movie and removes it
# again. LEFT and RIGHT never on a setup screen, where they change values.
#
# The same seed gives the same keys again. The box does not answer at the same pace every time, so a failure may take
# more than one run to come back.


import random
import time

from box import BoxError
from scenario import onLiveTV, sameService, serviceRef, zapBack
from specs import TESTS


ROUNDS = 10             # of each test
TRAIL = 40              # the actions before a failure that go into the report

MOVE = ["UP", "DOWN", "CHANNELUP", "CHANNELDOWN"]
SIDEWAYS = ["LEFT", "RIGHT"]
BURST = MOVE + ["MENU", "INFO", "EXIT"]         # on any screen: none of these saves, deletes or confirms
ELSEWHERE = ["UP", "DOWN", "EXIT"]              # on a screen that has been opened over the plugin
# the plugins on whose main screen OK may be pressed: it only opens or plays there
OK_OPENS = ("MovieCockpit", "MediaCockpit", "PlutoTVCockpit", "RakutenTVCockpit", "SamsungTVCockpit", "TVMagazineCockpit", "TMDBCockpit")
OK_WEIGHT = 3           # OK is chosen this many times as often as one of the other keys
LOADING = 3             # seconds at most until a plugin is closed again while it still loads
AFTER_CRASH = 10        # seconds enigma2 gets to write its logs when it does not answer any more


def target(kind, name, needs, **more):
    return {"plugin": name + "Stress", "needs": needs, "stress": kind, **more}


def pluginTarget(test):
    """The stress test of a plugin that has a smoke test."""
    name = test["plugin"]
    setup = test["items"] == "config"
    keys = MOVE + ["MENU", "EXIT"] if setup else BURST + SIDEWAYS
    return target("plugin", name, [name], screen=test["screen"], timeout=test["timeout"], keys=keys, ok=name in OK_OPENS and not setup)


STRESS = [pluginTarget(test) for test in TESTS] + [
    target("zapping", "Zapping", ["StreamProxyCockpit"]),       # through the channels of all bouquets, the internet ones too
    target("timeshift", "Timeshift", ["TimeshiftCockpit"]),
]


class Stress:

    def __init__(self, runner, spec, result):
        self.runner = runner
        self.box = runner.box
        self.spec = spec
        self.result = result
        self.rounds = runner.rounds
        self.rng = random.Random(f"{runner.seed} {spec['plugin']}")
        self.keys = 0

    def note(self, what):
        self.result.trail.append(f"{time.strftime('%H:%M:%S')} {what}")

    def press(self, name):
        self.note(name)
        self.box.key(name)
        self.keys += 1

    def countFiles(self):
        """The open files of enigma2 in the trail: what a test that ends in a crash has seen of them last."""
        sample = self.runner.countFiles()
        if sample:
            self.note(f"open files: {sample['count']}")

    def sleep(self, low, high):
        # in the measure of the time a screen gets after a key, which the tests of the runner make short
        time.sleep(self.rng.uniform(low, high) * self.runner.settle)

    def back(self):
        """Back to live TV, and the box still answers."""
        self.runner.leave()
        self.box.state()
        self.countFiles()

    # ---- a plugin

    def isMain(self, state, depth):
        return state["screen"] == self.spec["screen"] and len(state["stack"]) == depth

    def open(self):
        """Opens the plugin and waits for it: how deep its screen is, None when it does not come."""
        self.note(f"open {self.spec['needs'][0]}")
        self.box.open(self.spec["needs"][0])
        found, state = self.runner.waitFor(lambda s: s["screen"] == self.spec["screen"], self.spec["timeout"])
        if found:
            return len(state["stack"])
        self.result.fail(f"the screen {self.spec['screen']} did not appear, the box shows {state['screen']}")
        return None

    def closeWhileLoading(self):
        """close while it loads"""
        self.note(f"open {self.spec['needs'][0]}")
        self.box.open(self.spec["needs"][0])
        self.sleep(0, LOADING)
        self.press("EXIT")
        self.sleep(1, 2)        # a screen that comes late is closed on the way back

    def keyStorm(self):
        """keys in quick succession"""
        if self.open() is None:
            return
        allowed = [key for key in BURST if key in self.spec["keys"]]
        for _press in range(self.rng.randint(10, 30)):
            self.press(self.rng.choice(allowed))
            self.sleep(0.05, 0.3)

    def walk(self):
        """walk through it"""
        depth = self.open()
        if depth is None:
            return
        onMain = self.spec["keys"] + ["OK"] * (OK_WEIGHT if self.spec["ok"] else 0)
        for _press in range(self.rng.randint(8, 20)):
            state = self.box.state()
            if onLiveTV(state):
                return
            key = self.rng.choice(onMain if self.isMain(state, depth) else ELSEWHERE)
            if key == "OK":
                time.sleep(self.runner.settle)      # a question may just be coming up: OK would answer it
                if not self.isMain(self.box.state(), depth):
                    continue
            self.press(key)
            self.sleep(0.1, 2)

    def plugin(self):
        patterns = [self.closeWhileLoading, self.keyStorm, self.walk]
        for number in range(self.rounds):
            pattern = patterns[number % len(patterns)]
            self.note(f"round {number + 1}: {pattern.__doc__}")
            pattern()
            self.back()
            if self.result.status != "PASS":
                return

    # ---- live TV

    def channels(self):
        """The references of the channels of each bouquet that has some."""
        found = []
        for bouquet in self.box.services():
            references = [ref for ref in self.box.services(bouquet) if not int(ref.split(":")[1]) & 0x47]     # no folders, markers
            if references:
                found.append(references)
        return found

    def zapping(self):
        before = serviceRef(self.box.state())
        bouquets = self.channels()
        for number in range(self.rounds):
            self.note(f"round {number + 1}: zapping")
            for _zap in range(self.rng.randint(3, 8)):
                if bouquets and self.rng.random() < 0.7:
                    reference = self.rng.choice(self.rng.choice(bouquets))
                    self.note(f"zap {reference}")
                    self.box.zap(reference)
                else:
                    self.press(self.rng.choice(["CHANNELUP", "CHANNELDOWN"]))
                self.sleep(0.1, 3)
                self.countFiles()
            self.back()
        zapBack(self.box, before)
        found, _state = self.runner.waitFor(lambda s: sameService(serviceRef(s), before), self.runner.step_timeout)
        if not found:
            self.result.messages.append(f"note: the channel from before does not play again: {before}")

    def timeshift(self):
        before = serviceRef(self.box.state())
        for number in range(self.rounds):
            self.note(f"round {number + 1}: timeshift")
            self.press("PAUSE")
            self.sleep(0.2, 4)
            for _press in range(self.rng.randint(1, 6)):
                self.press(self.rng.choice(["PLAY", "PAUSE"]))
                self.sleep(0.05, 2)
            self.press("EXIT")
            self.sleep(1, 2)
            self.back()
        if serviceRef(self.box.state()) != before:
            self.result.messages.append("note: another channel plays than before")


def play(runner, spec, result):
    """Carries out a stress test; fills result."""
    stress = Stress(runner, spec, result)
    try:
        getattr(stress, spec["stress"])()
    except BoxError:
        time.sleep(AFTER_CRASH * runner.settle)
        raise
    finally:
        result.messages.append(f"seed {runner.seed}, {runner.rounds} rounds, {stress.keys} keys pressed")
        runner.shot(result, "at the end")
