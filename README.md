# RegressionCockpit

Regression tests of the Cockpit plugins on a real box: a runner on the PC presses keys as the remote control would, and
looks at what the box does.

## Parts

| Folder | Runs on | What it is |
|---|---|---|
| `src` | the box | The helper plugin. It has no screen: it adds `/regression/state`, `/regression/plugins`, `/regression/files`, `/regression/open`, `/regression/key` and `/regression/remote` to the web interface (OpenWebif), with the same port and login |
| `runner` | the PC | The test runner (plain Python 3, no packages) |
| `regression` | - | The definitions of the scenarios, in plain words, one step a line |
| `test` | the PC | Tests of the two parts above, without a box: `python test_probe.py`, `python test_runner.py` |

## What a test does

For every plugin with a screen of its own (`runner/specs.py`):

1. Opens the plugin, waits for its screen and gives it time to be drawn and, for the internet plugins, to load.
2. Checks that the list of the screen has entries.
3. Presses a few keys that change nothing (the arrows, MENU, EXIT) and checks that the selection moves and comes back, and
   which screen follows.
4. Leaves with EXIT until live TV is back.

A test can also check playback (another service plays and its position advances; later the one from before plays again)
and recording (a timer records and its file grows; later nothing is recorded). The smoke tests do neither.

It **fails** when a screen does not appear or does not close, a list is empty, the selection does not move, when the debug log has a Python traceback or says
"Too many open files", or when there is a new crash log. Error messages of the plugins' loggers are listed but do not fail a test.

## Keys

The helper writes the keys into the Linux input device of the remote control, so that enigma2 reads them as it reads those
of the remote: under the same name, through the same handling, held for 0.15 s, and a long press with its repeats. A
process of its own does that (`src/keysender.py`), so that a key is let go in time also while enigma2 is busy or when it
crashes.

A key the input device does not have, and every key with a helper that is too old for this, goes through the web interface
instead, and the result of the test names it. That is not the same: the web interface hands press and release to enigma2 in
one go. `--webkeys` presses all keys that way, to compare. `--check` names the device and the keys it does not have.

The key codes (`KEYS` in `runner/box.py`) are those the remote of a dm920 sends. Its play/pause button is one key that
toggles, so `PLAY` and `PAUSE` press the same. It has no `HOME`: that one always goes through the web interface.

## Open files

Every result says how many files enigma2 had open before the test and after it, the limit, and what there is more of
afterwards; the report lists them by kind. A kind is `socket`, `pipe`, a device, `anon_inode:...` or `dmabuf` (graphics
memory is among those), and for a file the folder it is in. The stress tests also count while they run and put the number
into the list of their last actions, so that a crash for want of them shows how it came to it. A number that is higher
after a test is not a failure: caches fill the first time. It points to a leak when it keeps rising over runs of the same
test. This needs the helper plugin of this version on the box; with an older one nothing is counted.

A line "Too many open files" in the debug log fails the test it appears in, also when enigma2 survives it. The test is not
necessarily the cause: what has been open before counts as well.

## Scenarios

Longer tests that go through several plugins and change things on the box. Each is written down in `regression/*.txt` and
carried out line by line (`runner/specs.py`, `runner/scenario.py`). A failure names the line, and the report has a
screenshot after every line. They run only when asked for (`--scenarios`, or `--only NAME`).

| Scenario | Definition | Needs on the box |
|---|---|---|
| `TimeshiftRecording` | `timeshiftcockpit.txt` | Live TV on a channel with programme information; TimeshiftCockpit, JobCockpit, MovieCockpit; no pending timeshift recording job |
| `MovieRecording` | `moviecockpit.txt` | Live TV on a channel with programme information; MovieCockpit |
| `MediathekDownload` | `mediathekcockpit.txt` | Live TV; internet; MediathekCockpit with "Stop movie behaviour" left at "Do nothing", JobCockpit; no pending download |
| `PlutoTVPlayback` | `plutotvcockpit.txt` | Live TV; internet; PlutoTVCockpit; the cockpit menu of MaterialSkinCockpit with the bouquet "Pluto TV Cockpit (Deutschland)" and PlutoTVCockpit in it |
| `RakutenTVPlayback` | `rakutentvcockpit.txt` | Live TV; internet; RakutenTVCockpit; the cockpit menu of MaterialSkinCockpit with the bouquet "Rakuten TV Cockpit (Deutschland)" |
| `SamsungTVPlayback` | `samsungtvcockpit.txt` | Live TV; internet; SamsungTVCockpit; the cockpit menu of MaterialSkinCockpit with the bouquet "Samsung TV Cockpit (Deutschland)" |

`TimeshiftRecording` pauses live TV, plays the timeshift, has the current event recorded, cancels that job in JobCockpit and
looks in MovieCockpit that nothing is recorded any more. Whether the file of the cancelled job is still listed there is
noted in the report, it does not fail the test.

What it leaves on the box: whatever TimeshiftCockpit keeps of a cancelled recording, in its recording folder, and the
cockpit menu opens on "Plugins" the next time. When it stops between starting and cancelling the recording, the job stays:
the runner says so and aborts, cancel it in JobCockpit.

`MovieRecording` has the current event recorded with the record key, finds that recording in MovieCockpit, plays it, and
stops and deletes it there with the red key. The red key is only pressed with that recording selected and nothing else
marked, and the question it asks is only answered when it names the recording.

What it leaves on the box: the deleted recording in MovieCockpit's trash. When it stops before the deletion, the recording
goes on: the runner says so and aborts, stop it on the box.

`MediathekDownload` plays the first movie of MediathekCockpit, then starts its download, finds the job in JobCockpit,
cancels it and cleans up. The message "Download added" closes by itself after 4 seconds, and OK in the list would start a
playback: when the message may be gone by then, OK is not pressed and the report says so.

What to know before a run: blue removes the finished and failed jobs of all plugins, not only its own. Playing and
downloading go to the file name of the movie, and are deleted again, so a download of that movie from before is lost. A
short movie may be downloaded before the story gets to cancel it: the test fails, and the report names the file that stays.

`PlutoTVPlayback` zaps from the cockpit menu to the first channel of the Pluto TV bouquet for Germany, then plays the first
movie of PlutoTVCockpit. The channel list does not tell what is selected in it, so the test checks which channel plays. At
"done" it goes back to the channel from before with the zap history key, which brings back its bouquet as well; if that
does not lead there, it zaps through the web interface and the report says so.

What it leaves on the box: the Pluto TV channel in the zap history, a resume point for the movie, and the selection in
PlutoTVCockpit and the cockpit menu is where the test left it. When it stops after the zap, the box stays on the Pluto TV
channel: the runner says so and aborts.

`RakutenTVPlayback` and `SamsungTVPlayback` are the channel part of that: they zap to the first channel of the bouquet for
Germany, check that it plays and go back in the same way. They leave that channel in the zap history.

## Stress tests

They try to make a plugin or enigma2 fail, and expect nothing of a screen: a test fails on a traceback in the log, a crash
log, a restart of enigma2, no open files left, a box that does not answer, or no way back to live TV. They are not part of "all": run them with
`--stress`, or `s` in the menu of `run.cmd`. With the 10 rounds of each, count on half an hour for all.

| Test | What it does, round by round |
|---|---|
| `<plugin>Stress`, one for every plugin with a smoke test | In turn: closes the plugin while it still loads; a storm of keys in quick succession; a walk through its screens |
| `ZappingStress` | Zaps at an uneven pace through the channels of all bouquets, the internet ones too, and with the channel keys |
| `TimeshiftStress` | Pauses live TV, plays and pauses in quick succession, leaves again |

Nothing is to be deleted, saved or confirmed: never the colour keys, number keys, REC or STOP; OK only on the main screen of
a plugin where it opens or plays (not in MediathekCockpit, which downloads over the file of the movie and removes it), never
on a menu or a question over it; LEFT and RIGHT not on setup screens. What it does leave: resume points of movies that were
played, entries in the zap history, selections elsewhere.

The report of a failure lists the last actions with their times, to be compared with the debug log. The run prints its seed:
`--seed N` presses the same keys again (the box does not answer at the same pace every time, so a failure may need more than
one go). `--rounds N` makes a run longer or shorter. A crash ends the run; go on with `--only` and the tests left.

    python regression.py --host BOX --logs LOGFOLDER --stress
    python regression.py --host BOX --logs LOGFOLDER --only MovieCockpitStress --rounds 30 --seed 1234

## Before a run

- Use a test box. The tests take over the screen.
- Install the helper plugin and OpenWebif, switch the debug log of enigma2 on, and restart the GUI.
- The box must show live TV. The runner does not start, and stops between tests, when the box records, streams, is in
  standby or shows anything else.

## Running

On Windows, double-click `runner/run.cmd`: it shows a menu of all tests and scenarios, to choose one by number or name,
or all of them (the smoke tests, then the scenarios, which record and download). The name of the box and its log folder
are set at the top of that file. The runner asks before it presses the first key. By hand:

    cd runner
    python regression.py --list                                      the tests
    python regression.py --host BOX --logs LOGFOLDER --menu          the menu of run.cmd
    python regression.py --host BOX --check                          is the box ready? presses nothing
    python regression.py --host BOX --logs LOGFOLDER                 all smoke tests (asks before it starts)
    python regression.py --host BOX --logs LOGFOLDER --scenarios     all scenarios
    python regression.py --host BOX --logs LOGFOLDER --only MediaCockpit PiconCockpit

`BOX` is the name or address of the box, `LOGFOLDER` the log folder of enigma2 as the PC sees it (a share of the box).
With a login on the web interface add `--user NAME` and set the variable `REGRESSION_PASSWORD`.

Every test has a report of its own, in the folder of its plugin: `runner/reports/<plugin>/<test>.html`, for example
`reports/MovieCockpit/MovieCockpit.html` (the smoke test) and `reports/MovieCockpit/MovieRecording.html` (a scenario is
in the folder of the first plugin it needs). Only the last result is kept: a run replaces the reports of the tests it
runs, and leaves the others. A report has the result of the test, screenshots, and the lines of the log
that belong to a failure. The exit code is 0 when all passed, 1 when a test failed, 2 when the run was not possible or was
aborted (the box is busy, enigma2 was restarted, or EXIT did not lead back to live TV).

## Adding a scenario

Put the definition into `regression`, one step a line, and add a `scenario(...)` to `runner/specs.py` with the same lines,
each with its actions (`runner/scenario.py`). `test_runner.py` checks that the lines still match.

## Adding a test

Add a line to `runner/specs.py`: the folder of the plugin, the class name of its screen, the steps and the name of its
list (`/regression/state` shows the lists of the screen on top). The expectations of a step, with those for playback and
recording, are described at the top of that file. A test that plays or records has to stop it again: the runner stops
nothing itself and aborts the run. Only keys that change nothing belong into the smoke tests: no OK and no colour keys, and no LEFT or RIGHT on setup screens.

## Limitations
- Tested on OpenViX and OpenATV with DM900.

## Installation
The plugin will be installed as a dependency, no explicit installation required.

## Wiki
- https://github.com/OpenCockpit/RegressionCockpit/wiki
