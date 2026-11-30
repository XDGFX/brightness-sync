#!/usr/bin/python3 -I
"""Mirror the built-in display's brightness to every external display macOS can dim natively.

Usage: brightness-sync.py [--min 0.0] [--max 1.0]   (external range mapped onto the built-in 0..1)
"""
import argparse, ctypes, ctypes.util, time

cf = ctypes.CDLL(ctypes.util.find_library("CoreFoundation"))
cg = ctypes.CDLL(ctypes.util.find_library("CoreGraphics"))
ds = ctypes.CDLL("/System/Library/PrivateFrameworks/DisplayServices.framework/DisplayServices")
ds.DisplayServicesCanChangeBrightness.restype = ctypes.c_bool
ds.DisplayServicesSetBrightness.argtypes = [ctypes.c_uint32, ctypes.c_float]
cg.CGSetDisplayTransferByFormula.argtypes = [ctypes.c_uint32] + [ctypes.c_float] * 9
cf.CFRunLoopRunInMode.argtypes = [ctypes.c_void_p, ctypes.c_double, ctypes.c_bool]

# A CFNotificationCallback; DisplayServices calls it on this thread's run loop.
BrightnessCallback = ctypes.CFUNCTYPE(None, *[ctypes.c_void_p] * 5)
ds.DisplayServicesRegisterForBrightnessChangeNotifications.argtypes = [
    ctypes.c_uint32, ctypes.c_uint32, BrightnessCallback]
ds.DisplayServicesUnregisterForBrightnessChangeNotifications.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
ReconfigCallback = ctypes.CFUNCTYPE(None, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p)
cg.CGDisplayRegisterReconfigurationCallback.argtypes = [ReconfigCallback, ctypes.c_void_p]
cf.CFRunLoopGetCurrent.restype = ctypes.c_void_p
cf.CFRunLoopStop.argtypes = [ctypes.c_void_p]
DEFAULT_MODE = ctypes.c_void_p.in_dll(cf, "kCFRunLoopDefaultMode")

p = argparse.ArgumentParser()
p.add_argument("--min", type=float, default=0.0)
p.add_argument("--max", type=float, default=1.0)
args = p.parse_args()

FRAME = 1 / 60        # step interval while easing
IDLE = 10.0           # safety re-check when no notification arrives
EASE = 0.15           # fraction of the remaining gap closed per frame (~0.25 s to settle)
OFF = 0.001           # built-in at or below this has its backlight off

def displays():
    ids = (ctypes.c_uint32 * 16)(); n = ctypes.c_uint32()
    cg.CGGetOnlineDisplayList(16, ids, ctypes.byref(n))
    return list(ids[:n.value])

def blank(ds_):
    # Zero gamma: the picture goes black but windows stay put. macOS undoes it if this process exits.
    for d in ds_:
        cg.CGSetDisplayTransferByFormula(d, 0, 0, 1, 0, 0, 1, 0, 0, 1)

def wait(seconds, wake_early):
    # Run the run loop so callbacks fire. An empty run loop returns at once (kCFRunLoopRunFinished).
    if cf.CFRunLoopRunInMode(DEFAULT_MODE, seconds, wake_early) == 1:
        time.sleep(seconds)

def get(d):
    b = ctypes.c_float(-1)
    return b.value if ds.DisplayServicesGetBrightness(d, ctypes.byref(b)) == 0 else None

# The callbacks only flag what changed and stop the run loop; the loop below does the work.
# They can arrive on another thread, so stop this thread's run loop by reference.
dirty = {"displays": True}
main_loop = cf.CFRunLoopGetCurrent()
def wake():
    cf.CFRunLoopStop(main_loop)
def reconfigured(*_):
    dirty["displays"] = True
    wake()
on_brightness = BrightnessCallback(lambda *_: wake())
on_reconfig = ReconfigCallback(reconfigured)
cg.CGDisplayRegisterReconfigurationCallback(on_reconfig, None)

builtin, externals = None, ()
last_level, target, current = None, None, None
blanked = ()
while True:
    if dirty["displays"]:
        dirty["displays"] = False
        ids = displays()
        new_builtin = next((d for d in ids if cg.CGDisplayIsBuiltin(d)), None)
        if new_builtin != builtin:
            if builtin is not None:
                ds.DisplayServicesUnregisterForBrightnessChangeNotifications(builtin, builtin)
            if new_builtin is not None:
                ds.DisplayServicesRegisterForBrightnessChangeNotifications(new_builtin, new_builtin, on_brightness)
            builtin = new_builtin
        new = tuple(d for d in ids if d != builtin and ds.DisplayServicesCanChangeBrightness(d))
        if new != externals:
            externals, last_level = new, None  # force a resync onto the new set

    level = get(builtin) if builtin is not None else None  # lid closed: nothing to follow
    # Only follow changes to the built-in, so manual tweaks to the external stick until then.
    if level is not None and externals and (last_level is None or abs(level - last_level) > 0.001):
        if current is None or current == target:  # starting from rest: pick up any manual change
            current = get(externals[0])
        target = args.min + level * (args.max - args.min)
        last_level = level

    # Built-in backlight off: black out the externals once the fade down finishes; restore at once.
    settled = current == target
    dark = level is not None and level <= OFF and externals
    if dark and settled and blanked != externals:
        blank(externals)
        blanked = externals
    elif not dark and blanked:
        cg.CGDisplayRestoreColorSyncSettings()
        blanked = ()

    if target is not None and current is not None and not settled:
        gap = target - current
        current = target if abs(gap) < 0.003 else current + gap * EASE
        for d in externals:
            ds.DisplayServicesSetBrightness(d, current)
        wait(FRAME, False)
    else:
        wait(IDLE, True)  # until a notification arrives, or the safety re-check
