# Copyright (C) 2018-2026 by xcentaurix
# License: GNU General Public License v3.0
#
# Presses keys by writing them into the input device of the remote control, so that enigma2 reads them as it reads those of
# the remote. The helper plugin runs it as a process of its own and writes one line a key to it: the device, the key code and
# 1 for a long press, else 0. Of its own, because a key has to be let go in time whatever enigma2 does meanwhile, and also
# when it crashes while the key is down: the kernel would repeat that key until it is pressed again.


import os
import struct
import sys
import time


INPUT_EVENT = "llHHi"           # struct input_event of the kernel: the time (set by it), type, code, value
EV_SYN, EV_KEY = 0, 1
RELEASED, PRESSED, REPEATED = 0, 1, 2
HOLD = 0.15                     # seconds a key is down: as a short press, less than the kernel waits before it repeats
REPEAT = 0.1                    # seconds between the repeats of a key that is held
LONG_REPEATS = 10               # of a long press: more than enigma2 asks for (config.misc.longkey_threshold)


def press(fd, code, long=False, write=os.write, sleep=time.sleep):
    def send(value):
        write(fd, struct.pack(INPUT_EVENT, 0, 0, EV_KEY, code, value) + struct.pack(INPUT_EVENT, 0, 0, EV_SYN, 0, 0))

    send(PRESSED)
    try:
        if long:
            for _repeat in range(LONG_REPEATS):
                sleep(REPEAT)
                send(REPEATED)
        else:
            sleep(HOLD)
    finally:
        send(RELEASED)


def main(lines):
    for line in lines:      # ends when the helper, or enigma2 with it, is gone
        device, code, long = line.split()
        try:
            fd = os.open(device, os.O_WRONLY)
            try:
                press(fd, int(code), long == "1")
            finally:
                os.close(fd)
        except OSError as e:
            print(f"[RegressionCockpit] key {code} on {device}: {e}", file=sys.stderr, flush=True)


if __name__ == "__main__":
    main(sys.stdin)
