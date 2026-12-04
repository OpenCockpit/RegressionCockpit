# Copyright (C) 2018-2026 by xcentaurix
# License: GNU General Public License v3.0
#
# The helper of the regression tests: it has no screen of its own. It adds the pages /regression/... to the web interface
# (OpenWebif: same port, same login), see Probe.py.


from Plugins.Plugin import PluginDescriptor
from .Probe import ProbeResource
from .Version import VERSION


PROBE = ProbeResource()


def autoStart(reason, **__):
    # before the web interface starts its server: it takes the external pages that are registered by then
    if reason == 0:
        try:
            from Plugins.Extensions.WebInterface.WebChilds.Toplevel import addExternalChild
            addExternalChild(("regression", PROBE, "RegressionCockpit", VERSION))
            print(f"[RegressionCockpit] {VERSION}: /regression added to the web interface")
        except ImportError as e:
            print(f"[RegressionCockpit] OpenWebif is not available: {e}")


def sessionStart(reason, session=None, **__):
    if reason == 0:
        PROBE.session = session


def Plugins(**__):
    return [
        PluginDescriptor(where=PluginDescriptor.WHERE_AUTOSTART, fnc=autoStart, needsRestart=True),
        PluginDescriptor(where=PluginDescriptor.WHERE_SESSIONSTART, fnc=sessionStart, needsRestart=True),
    ]
