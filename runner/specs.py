# Copyright (C) 2018-2026 by xcentaurix
# License: GNU General Public License v3.0
#
# The smoke tests: one for every plugin with a screen of its own. A test opens the plugin, waits for its screen, presses the
# keys of "steps" and leaves with EXIT until live TV is back.
#
# A test also looks at the content: the list of the screen ("list": its name on the screen) must have entries.
#
# A step is (key, what is expected after it):
#   SAME   the same screen is still on top
#   MOVED  ... and the selection of the list has moved (not checked when the list has fewer than two entries)
#   BACK   ... and the selection is again where it was before the last MOVED
#   OTHER  another screen has been opened over it (a menu, the setup)
#   MAIN   the screen of the plugin is on top again
#
# These look at the box, whatever screen is on top. They wait up to the timeout of the test:
#   PLAYING        another service than before the test plays, and its position advances
#   STOPPED        the service from before the test plays again
#   RECORDING      a timer records, and its file grows
#   NOT_RECORDING  nothing is recorded
# A test with such steps has to end with the box as it was: the run is aborted when it still plays or records.
#
# Only keys that change nothing belong into the smoke tests below: no OK and no colour keys (they play, delete or save), and no LEFT/RIGHT on
# setup screens (they change settings).
#
# The SCENARIOS below are other tests: they start on live TV, go through several plugins and change things (and put them
# back). Each follows a definition in the folder "regression", line by line (see scenario.py). They run only when asked for.


from scenario import (key, screen, liveTV, leaveToLiveTV, originalService, timeshiftPaused, timeshiftPlays, message,
                      rememberEvent, lowerList, select, recordingJobListed, selectOwnJob, jobCancelled,
                      noRecordingListed, selectChoice, recordingStarted, recordingListed, selectRecording, recordingPlays,
                      redOnRecording, confirmDeletion, recordingGone, firstSelected, streamPlays, streamJobEnded,
                      downloadAdded, confirmMessage, downloadListed, cleanedUp, cockpitList, zapFirstChannel, channelPlays,
                      selectFirstMovie, moviePlays, channelBack, closePlugin, restoreService)


SAME, OTHER, MAIN, MOVED, BACK = "same", "other", "main", "moved", "back"
PLAYING, STOPPED, RECORDING, NOT_RECORDING = "playing", "stopped", "recording", "not recording"

DRAW = 2        # seconds a screen gets to be drawn before the first screenshot and key
NET = 8         # ... and one that first loads its content from the net

BROWSE = [("DOWN", MOVED), ("UP", BACK)]
SIDEWAYS = [("RIGHT", MOVED), ("LEFT", BACK)]        # tiles: DOWN goes by a row, which there may be only one of
MENU = [("MENU", OTHER), ("EXIT", MAIN)]


def test(plugin, screen_name, steps, timeout=30, load=DRAW, items="list", minimum=1):
    """plugin: the folder of the plugin on the box; screen_name: the class of its screen; timeout: seconds until it must be there;
    load: seconds to wait once it is there, before it is looked at; items: the name of its list; minimum: entries it must have."""
    return {"plugin": plugin, "screen": screen_name, "steps": steps, "timeout": timeout, "load": load, "items": items, "minimum": minimum}


TESTS = [
    test("MovieCockpit", "MovieCockpit", BROWSE + MENU),
    test("MediaCockpit", "MediaCockpit", SIDEWAYS + MENU, items="files"),
    test("MediathekCockpit", "MediathekCockpit", BROWSE + MENU, load=NET),
    test("PlutoTVCockpit", "PlutoTVCockpit", BROWSE + MENU, 90, NET, "feedlist"),      # may check the feed and load from the net first
    test("RakutenTVCockpit", "RakutenTVCockpit", BROWSE + MENU, 90, NET, "feedlist"),
    test("SamsungTVCockpit", "SamsungTVCockpit", BROWSE + MENU, 90, NET, "feedlist"),
    test("TVMagazineCockpit", "TVMagazineCockpit", BROWSE + MENU, 60, NET, "events"),    # the selected channel column
    test("TMDBCockpit", "ScreenMain", BROWSE + MENU, 60, NET),
    test("PiconCockpit", "PiconCockpit", BROWSE + MENU, 60),
    test("JobCockpit", "JobCockpit", BROWSE, minimum=0),            # empty when no job waits
    test("TimeshiftCockpit", "SetupScreen", BROWSE, items="config"),
    test("StreamProxyCockpit", "SetupScreen", BROWSE, items="config"),
    test("MaterialSkinCockpit", "MaterialSkinSetup", BROWSE, items="config"),
    test("TestCockpit", "TestCockpit", BROWSE + MENU),
]


def scenario(name, definition, needs, story, timeout=30):
    """definition: the file in the folder "regression"; needs: the plugins (their folders) it goes through; story: (line of the
    definition, actions) pairs; timeout: seconds an action may wait."""
    return {"plugin": name, "definition": definition, "needs": needs, "story": story, "timeout": timeout}


# the message after a timeshift event has been chosen for recording, in the languages the box is used in
RECORDING_STARTED = ("Timeshift-Sendung wird aufgenommen", "Recording timeshift event now")
# ... and after the yellow key in MediathekCockpit; that message closes itself after these seconds
DOWNLOAD_ADDED = ("Download hinzugefügt", "Download added")
DOWNLOAD_MESSAGE_TIME = 4


# the titles of the cockpit menu with the cursor on its upper and its lower list, in the languages the box is used in
COCKPIT_CHANNELS = ("Cockpit - Favoriten - Kanäle", "Cockpit - Favorites - Channels")
COCKPIT_MENU = ("Cockpit - Favoriten - Menü", "Cockpit - Favorites - Menu")
PLUTO_PLAYERS = ("VodPlayer", "PRSCockpitPlayer")       # the recorded file, or the stream if it can't be recorded


def openFromMenu(plugin):
    """From live TV: menu, plugins, the plugin of this folder."""
    return [key("MENU"), screen("CockpitMenu", "Menu"), lowerList(), select("menu", "plugin_selection"), key("OK"),
            screen("PluginBrowser"), select("list", plugin), key("OK"), screen(plugin)]


# what is left when a plugin that was opened from the menu is closed
UNDER_PLUGIN = ("PluginBrowser", "CockpitMenu", "Menu", "InfoBar")


def firstChannel(provider, plugin):
    """The lines the stories of the internet TV plugins share: from the cockpit menu to the first channel of the bouquet for
    Germany, which has to play."""
    name = f"{provider} TV Cockpit (Deutschland)"
    bouquet = f'1:7:1:0:0:0:0:0:0:0:FROM BOUQUET "userbouquet.{plugin.lower()}_de.tv" ORDER BY bouquet'
    return [
        ("start: tv playback, no menu open", []),
        ("press menu", [key("MENU"), screen("CockpitMenu")]),
        ("press bouquet up to go to the channels selection", [cockpitList("CHANNELUP", COCKPIT_CHANNELS)]),
        (f"select {provider.lower()} tv cockpit (deutschland)", [select("bouquets", name), key("OK"), screen("ChannelSelection")]),
        ("select the first channel of the list and press ok", [zapFirstChannel(bouquet)]),
        ("wait a couple of seconds and then check if iptv channel playback started", [channelPlays(seconds=5)]),
    ]


SCENARIOS = [
    # needs live TV on a channel with programme information
    scenario("TimeshiftRecording", "timeshiftcockpit.txt", ["TimeshiftCockpit", "JobCockpit", "MovieCockpit"], [
        ("start: live tv, no menu active, nothing is recorded, no recording or download job is pending", []),     # the runner starts only like this
        ("press pause: the timeshift player opens", [key("PAUSE"), screen("CockpitPlayer")]),
        ("check that the timeshift is paused", [timeshiftPaused(settle=3)]),
        ("press play: the timeshift plays", [key("PLAY"), timeshiftPlays()]),
        ("press menu: the event selection opens", [key("MENU"), screen("ChoiceBox", filled="list")]),
        ("press ok on the preselected event: back in the timeshift player", [key("OK"), screen("CockpitPlayer")]),
        ("check that the timeshift plays", [timeshiftPlays()]),
        ("press record: the event selection opens", [key("REC"), screen("ChoiceBox", filled="list")]),
        ("press ok on the preselected event, and remember its title", [rememberEvent(), key("OK")]),
        ("check that the message that the recording has started appears and closes", [message(RECORDING_STARTED), screen("CockpitPlayer")]),
        ("press exit: live tv, the channel from before plays", [key("EXIT"), liveTV(), originalService()]),
        ("press menu, select plugins, select jobcockpit: jobcockpit opens", openFromMenu("JobCockpit")),
        ("check that the recording job of the remembered event is pending, and move to it", [recordingJobListed()]),
        ("make sure that this job is selected, as red acts on the selected one", [selectOwnJob()]),
        ("press red: the job is no longer pending", [key("RED"), jobCancelled()]),
        ("press exit until live tv, then pvr: moviecockpit opens", [leaveToLiveTV(), key("PVR"), screen("MovieCockpit")]),
        ("check that moviecockpit shows nothing as being recorded (a file left by the job is only noted)", [noRecordingListed(load=3)]),
        ("press exit: live tv", [key("EXIT"), liveTV()]),
        ("done: nothing of the test is recorded or pending, the channel from before plays", []),
    ]),
    # needs live TV on a channel with programme information
    scenario("MovieRecording", "moviecockpit.txt", ["MovieCockpit"], [
        ("start: live tv, no menu active, nothing is recorded, no recording or download job is pending", []),
        ("press record, choose add recording (current event): a recording runs and its file grows",
         [key("REC"), screen("ChoiceBox", filled="list"), selectChoice("event"), key("OK"), recordingStarted(), liveTV()]),
        ("press pvr: moviecockpit opens", [key("PVR"), screen("MovieCockpit")]),
        ("check that the new recording is listed", [recordingListed()]),
        ("move to the new recording", [selectRecording()]),
        ("press ok: the player opens and the recording plays", [key("OK"), screen("MoviePlayer"), recordingPlays()]),
        ("press exit: back in moviecockpit", [key("EXIT"), screen("MovieCockpit")]),
        ("press red, only with this recording selected and nothing else marked: a question appears", [redOnRecording(load=3), screen("MessageBox")]),
        ("check that the question names the recording and has yes selected, then press ok", [confirmDeletion()]),
        ("check that the recording is no longer listed and no longer recorded", [recordingGone()]),
        ("press exit: live tv, the channel from before plays", [key("EXIT"), liveTV(), originalService()]),
        ("done: nothing of the test is recorded or pending, the channel from before plays", []),
    ], timeout=40),
    # needs live TV; downloads from the internet
    scenario("MediathekDownload", "mediathekcockpit.txt", ["MediathekCockpit", "JobCockpit"], [
        ("start: live tv, no menu active, nothing is recorded, no recording or download job is pending", []),
        ("press menu, select plugins, select mediathekcockpit: mediathekcockpit opens", openFromMenu("MediathekCockpit")),
        ("check that the movie list is loaded and the first movie is selected",
         [screen("MediathekCockpit", filled="list"), firstSelected("list")]),
        ("press ok: the player opens and the movie plays", [key("OK"), screen("MediathekPlayer"), streamPlays()]),
        ("press exit: back in mediathekcockpit, the channel from before plays, the download for the playback has ended",
         [key("EXIT"), screen("MediathekCockpit"), originalService(), streamJobEnded()]),
        ("press yellow: the message download added appears and one download job is pending", [key("YELLOW"), downloadAdded(DOWNLOAD_ADDED)]),
        ("press ok on the message, unless it is about to close by itself: back in the movie list", [confirmMessage(DOWNLOAD_MESSAGE_TIME, "MediathekCockpit")]),
        ("press exit: mediathekcockpit closes", [key("EXIT"), screen(*UNDER_PLUGIN)]),
        ("press exit until live tv, then menu, plugins, jobcockpit: jobcockpit opens", [leaveToLiveTV()] + openFromMenu("JobCockpit")),
        ("check that the download job is still pending, and move to it", [downloadListed()]),
        ("press red on this job: it is no longer pending", [selectOwnJob(), key("RED"), jobCancelled()]),
        ("press blue (cleans up the jobs of all plugins): only pending jobs are listed", [key("BLUE"), cleanedUp()]),
        ("press exit until live tv: the channel from before plays",
         [key("EXIT"), screen(*UNDER_PLUGIN), leaveToLiveTV(), originalService()]),
        ("done: nothing of the test is recorded or pending, the channel from before plays", []),
    ], timeout=60),
    # needs live TV, internet, the Pluto TV bouquet for Germany in the upper list of the cockpit menu
    scenario("PlutoTVPlayback", "plutotvcockpit.txt", ["PlutoTVCockpit", "MaterialSkinCockpit"], firstChannel("Pluto", "PlutoTVCockpit") + [
        ("press menu", [key("MENU"), screen("CockpitMenu")]),
        ("press bouquet down to go to the plutotvcockpit plugin and press ok",
         [cockpitList("CHANNELDOWN", COCKPIT_MENU), select("menu", "PlutoTVCockpit"), key("OK"), screen("PlutoTVCockpit")]),
        ("select the first vod movie of the list and press ok",
         [screen("PlutoTVCockpit", filled="feedlist"), selectFirstMovie(), key("OK"), screen(*PLUTO_PLAYERS)]),
        ("wait a couple of seconds and check if playback started", [moviePlays(PLUTO_PLAYERS, seconds=5)]),
        ("press exit to exit player and exit to exit plugin",
         [key("EXIT"), screen("PlutoTVCockpit"), channelBack(), closePlugin("PlutoTVCockpit", UNDER_PLUGIN)]),
        ("done", [leaveToLiveTV(), restoreService()]),
    ], timeout=90),
    # the same up to the channel, for the two other internet TV plugins
    scenario("RakutenTVPlayback", "rakutentvcockpit.txt", ["RakutenTVCockpit", "MaterialSkinCockpit"],
             firstChannel("Rakuten", "RakutenTVCockpit") + [("done", [leaveToLiveTV(), restoreService()])], timeout=90),
    scenario("SamsungTVPlayback", "samsungtvcockpit.txt", ["SamsungTVCockpit", "MaterialSkinCockpit"],
             firstChannel("Samsung", "SamsungTVCockpit") + [("done", [leaveToLiveTV(), restoreService()])], timeout=90),
]
