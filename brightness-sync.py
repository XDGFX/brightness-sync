#!/usr/bin/python3 -I
"""Mirror the built-in display's brightness to every external display macOS can dim natively.

Usage: brightness-sync.py [--min 0.0] [--max 1.0]   (external range mapped onto the built-in 0..1)
"""
import argparse, ctypes, ctypes.util, time

cg = ctypes.CDLL(ctypes.util.find_library("CoreGraphics"))
ds = ctypes.CDLL("/System/Library/PrivateFrameworks/DisplayServices.framework/DisplayServices")
ds.DisplayServicesCanChangeBrightness.restype = ctypes.c_bool
ds.DisplayServicesSetBrightness.argtypes = [ctypes.c_uint32, ctypes.c_float]
cg.CGSetDisplayTransferByFormula.argtypes = [ctypes.c_uint32] + [ctypes.c_float] * 9

p = argparse.ArgumentParser()
p.add_argument("--min", type=float, default=0.0)
p.add_argument("--max", type=float, default=1.0)
args = p.parse_args()

FRAME = 1 / 60        # step interval while easing
IDLE = 0.1            # poll interval when settled
EASE = 0.15           # fraction of the remaining gap closed per frame (~0.25 s to settle)
RESCAN = 2.0          # seconds between display-list refreshes (hot-plug, lid)
OFF = 0.001           # built-in at or below this has its backlight off

def displays():
    ids = (ctypes.c_uint32 * 16)(); n = ctypes.c_uint32()
    cg.CGGetOnlineDisplayList(16, ids, ctypes.byref(n))
    return list(ids[:n.value])

def blank(ds_):
    # Zero gamma: the picture goes black but windows stay put. macOS undoes it if this process exits.
    for d in ds_:
        cg.CGSetDisplayTransferByFormula(d, 0, 0, 1, 0, 0, 1, 0, 0, 1)

def get(d):
    b = ctypes.c_float(-1)
    return b.value if ds.DisplayServicesGetBrightness(d, ctypes.byref(b)) == 0 else None

builtin, externals, scanned = None, (), 0.0
last_level, target, current = None, None, None
blanked = ()
while True:
    now = time.monotonic()
    if now - scanned > RESCAN:
        ids = displays()
        builtin = next((d for d in ids if cg.CGDisplayIsBuiltin(d)), None)
        new = tuple(d for d in ids if d != builtin and ds.DisplayServicesCanChangeBrightness(d))
        if new != externals:
            externals, last_level = new, None  # force a resync onto the new set
        scanned = now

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
        time.sleep(FRAME)
    else:
        time.sleep(IDLE)
