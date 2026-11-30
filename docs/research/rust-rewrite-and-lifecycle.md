# Rust/Swift rewrite and daemon lifecycle

Date: 2026-12-01. Machine: M4 Pro, macOS 26.6.1 (25G76), Command Line Tools 26.6, no Xcode.
Question: would a native rewrite make the daemon materially cheaper, and should it stay resident
under launchd or be launched on demand?

## Summary

- The cost of idle polling is the wakeup plus the `DisplayServicesGetBrightness` IPC, not Python.
  A Swift loop doing the same 10 calls/s used 0.16 s CPU per 120 s against Python's 0.19 s. Both
  amount to about 0.15% of one core and an Energy Impact of 0.1.
- Once the daemon waits on notifications, any language idles at zero CPU. What a rewrite still saves
  is memory: about 9 MB physical footprint (Python ~11–12 MB, native ~2.3–2.8 MB).
- There is no launchd event for a brightness change, so the process has to stay resident. Keep
  `KeepAlive`.
- Recommendation: don't rewrite. Finish the notification change and leave the lifecycle alone.
  `ProcessType` can stay `Interactive`; `Standard` would also do, but not `Background`.

## 1. Would a native rewrite reduce CPU, energy or memory?

### Method

Test programs (kept out of the repo, in the session scratchpad) each find the built-in display and
then loop on `usleep(100 ms)` / `time.sleep(0.1)`, mirroring today's idle path:

- `poll.py`: Python via ctypes, as the daemon does it, run with `/usr/bin/python3 -I` (3.9.6).
- `poll.swift`: Swift, `swiftc -O`, function pointer from `dlopen`/`dlsym`.
- `poll.c`: C, `clang -O2`, as a stand-in for Rust. Rust isn't installed here (`cargo`/`rustc` not
  found), but a Rust binary making the same FFI call would compile to the same native loop. The C
  version also called `CGGetOnlineDisplayList` on every tick, so its numbers run slightly high.
- Each program also ran with an argument that skips the DisplayServices call, leaving the bare
  wakeup.

All six ran at once for 120 s. The source data is `ps -o cputime=` before and after, `top -l 13 -s 10
-stats pid,cpu,idlew,power,time,mem` (first sample discarded) and `footprint -p`. A separate burst
test timed 5,000 back-to-back calls with `getrusage`, and recorded `corebrightnessd`'s CPU time
before and after.

### Results: polling at 10 Hz (today's design)

| Program | CPU over 120 s | Mean `%CPU` | Mean `POWER` | Physical footprint |
|---|---|---|---|---|
| Python, with call | 0.19 s | 0.11 | 0.12 | 11 MB |
| Python, sleep only | 0.02 s | 0.00 | 0.00 | 12 MB |
| Swift, with call | 0.16 s | 0.09 | 0.10 | 2.8 MB |
| Swift, sleep only | 0.01 s | 0.00 | 0.00 | 2.3 MB |
| C, with call (+ display list) | 0.19 s | 0.11 | 0.12 | 2.8 MB |
| C, display list only | 0.05 s | 0.00 | 0.01 | 2.3 MB |
| Installed daemon (for reference) | 0.22 s in ~70 s | 0.24 | 0.29 | 15 MB (`top` MEM) |

Burst test, per `DisplayServicesGetBrightness` call with warm caches:

| | Client CPU | Wall time | `corebrightnessd` CPU |
|---|---|---|---|
| Swift | 15.9 µs | 40.5 µs | ~24 µs (0.12 s / 5,000) |
| Python ctypes | 16.7 µs | 41.2 µs | ~26 µs (0.13 s / 5,000) |
| Python ctypes, trivial call (`CGMainDisplayID`) | 3.9 µs | | |

### What the numbers say

- **Interpreter overhead per wakeup is small.** Python's sleep-only loop cost ~17 µs per wakeup
  (0.02 s / 1,200) and Swift's ~8 µs. Python adds roughly 1 µs per ctypes call on top of the call
  itself.
- **Most of the cost is the call.** With cold caches after a 100 ms sleep, one iteration with the
  call costs ~130–160 µs of client CPU in either language (0.16–0.19 s / 1,200), against ~16 µs when
  warm. On top of that, `corebrightnessd` spends ~25 µs per call serving the IPC (DisplayServices
  weak-links `CoreBrightness`, and `corebrightnessd` is a thin host around CoreBrightness's
  `BrightnessSystem`, per `dyld_info -linked_dylibs` / `-imports`). The server-side half is the same
  whatever language the client is written in.
- **Swift versus Python while polling** comes to about 0.03 s per 120 s, or 0.02% of a core.
  `top`'s `POWER` reads 0.10 against 0.12, which is within noise.
- **The installed daemon costs about twice the test loop** (0.24% against 0.11%). The difference is
  its 2-second rescan, which calls `CGGetOnlineDisplayList` and `DisplayServicesCanChangeBrightness`
  for each external display. It is a property of the design, not of the language, and the
  notification change will remove the rescan or slow it right down.
- `top`'s `IDLEW` column counts only wakeups out of package idle, and it read just 2–3 per 10 s for
  every test program. It can't tell the test programs apart, so `ps` CPU time is the useful
  measure.

### After the switch to notifications

`idle.c` and `idle.py` both make one `DisplayServicesGetBrightness` call to start the CoreBrightness
client, then block in `CFRunLoopRun()`. Measured over 60 s:

| Program | CPU over 60 s | `%CPU` / `IDLEW` / `POWER` | Physical footprint | Threads |
|---|---|---|---|---|
| C in `CFRunLoopRun` | 0.00 s | 0.0 / 0 / 0.0 | 2.4 MB | 2 |
| Python in `CFRunLoopRun` | 0.00 s (0.08 s total, all start-up) | 0.0 / 0 / 0.0 | 13 MB | 2 |

Both idle at effectively zero CPU and zero wakeups, so the only difference left is memory: about
9 MB of physical footprint, out of the machine's tens of GB, with no effect on energy.

(`DisplayServicesRegisterForBrightnessChangeNotifications` itself isn't exercised here, because
that work is happening elsewhere. Its delivery path is in-process: DisplayServices imports
`CFNotificationCenterGetLocalCenter` / `CFNotificationCenterPostNotification` from CoreFoundation,
and `dyld_info -imports` shows nothing else that would deliver it. A brightness change then costs one
callback, and an ease of ~25 frames at 60 Hz. Python's overhead on that is a few hundred µs per
change.)

## 2. Lifecycle

### What happens today

`~/Library/LaunchAgents/local.brightness-sync.plist` (written by `install.sh`) sets `RunAtLoad`,
`KeepAlive` = true and `ProcessType` = `Interactive`. `launchctl print gui/501/local.brightness-sync`
reports `state = running`, `runs = 1`, `last exit code = (never exited)`, `properties = keepalive |
runatload`, `spawn type = interactive (4)`.

So it is already "left running". launchd starts it once, when the agent is bootstrapped at login, and
it stays resident until logout. launchd only starts it again if it exits. Per `man launchd.plist`,
`KeepAlive` true means "unconditionally keep the job alive", and the man page says it "implicitly
implies RunAtLoad", so `RunAtLoad` is redundant but harmless. Nothing is paid per brightness change
for process start-up.

### Could it launch on demand instead?

Apple prefers on-demand launch: "It is recommended that you design your daemon to be launched
on-demand" (Daemons and Services Programming Guide, *Creating a launchd Property List File*,
KeepAlive row). The man page also warns that speculative `RunAtLoad` launches "have an adverse effect
on system-boot and user-login scenarios". These are the triggers launchd offers:

- **`LaunchEvents`.** `man xpc_events`: "`com.apple.iokit.matching` and `com.apple.notifyd.matching`
  … These are currently the only two supported event streams."
  - *notifyd.* No Darwin notification is posted for a brightness change that a job could match on.
    CoreBrightness imports `notify_register_*` / `notify_get_state` and
    `CFNotificationCenterGetDarwinNotifyCenter` + `AddObserver`, but no `notify_post`. Neither
    DisplayServices nor `corebrightnessd` imports `notify_post` either. Brightness changes reach
    clients over CoreBrightness's own connection, which needs a process already running. This is
    static evidence from imports, but it holds for all three binaries involved.
  - *IOKit matching* fires "when a node matching the given matching dictionary appears in the
    IORegistry". That could catch an external display being plugged in, but not a brightness change,
    which is a property update on an existing node and not a node appearing.
- **`WatchPaths` / `KeepAlive.PathState`.** Brightness isn't written to a file the job could watch,
  and the man page calls both "highly discouraged" because they are "race-prone".
- **`StartInterval` / `StartCalendarInterval`.** These would just be polling with process start-up
  added on top: much worse.

Two more constraints rule out exiting when idle even if a trigger existed:

1. The blackout (zeroed gamma) lasts only while the process is alive. The script's own comment says
   "macOS undoes it if this process exits", and the README says the picture returns when "the script
   stops". While the built-in display is at its minimum, the process has to stay up.
2. The only workable on-demand shape is "launch when an external display appears, exit when the last
   one goes", using IOKit matching on a display node. That saves ~11 MB only while no monitor is
   attached. It needs an `xpc_set_event_stream_handler` consumer, which ctypes can't do cleanly
   (it takes a block), plus fiddly matching dictionaries that tend to change between Apple silicon
   generations. Not worth it.

Conclusion: keep `KeepAlive`. Once it waits on notifications, a resident process blocked in a run
loop costs only its memory.

### ProcessType

`man launchd.plist`:

- *Interactive*: "the same resource limitations as apps, that is to say, none … should only be used
  if an app's ability to be responsive depends on it, and cannot be made Adaptive."
- *Standard* (or unset): "light resource limits … throttling its CPU usage and I/O bandwidth."
- *Background*: limits "intended to prevent them from disrupting the user experience" (darwin-bg
  throttling of CPU and I/O).
- *Adaptive*: moves between Background and Interactive "based on activity over XPC connections". It
  only works for a job that serves XPC (`xpc_transaction_begin`). This daemon serves none, so it
  would sit at Background.

At idle, `ProcessType` makes no difference to energy because the process isn't running. It matters
during the ~0.4 s fade, which needs 60 Hz `DisplayServicesSetBrightness` calls on time. Under
Background throttling the fade could stutter. `Interactive` fits the man page's own test (the fade
is user-visible responsiveness), and `Standard` would probably do as well. Avoid `Background` and
`Adaptive`.

## 3. Trade-offs beyond performance

| | Python (today) | Swift | Rust |
|---|---|---|---|
| Toolchain present | `/usr/bin/python3` → CLT Python 3.9.6 | `swiftc` in CLT | Not installed (needs rustup) |
| Build step | None | `swiftc -O` | `cargo build`, plus a crate or hand-written FFI for CG/CF |
| Private API binding | ctypes, ~5 lines | `dlopen`/`dlsym` + `@convention(c)` or a bridging header | `extern "C"` + `#[link]`, or `dlopen` |
| Run loop / notifications | ctypes `CFUNCTYPE` callback, workable | Native | Needs `core-foundation` crate or hand-written FFI |

- **No build step today isn't quite "no dependency".** `/usr/bin/python3` is the Command Line Tools
  shim (`xcode-select -p` → `/Library/Developer/CommandLineTools`). Python needs the CLT installed,
  and so does `swiftc`/`clang`, so Swift adds no new prerequisite. Rust does.
- **The build is fragile here.** The default SDK (`xcrun --show-sdk-path` → `MacOSX27.0.sdk`) doesn't
  match the installed compiler. `swiftc` refused it ("this SDK is not supported by the compiler …
  built with Swift 6.4 … this compiler is Swift 6.3.3"), and `clang` failed to link against its
  `CoreGraphics.tbd`. Both built only with `-sdk`/`-isysroot` pinned to `MacOSX26.5.sdk`. An
  `install.sh` that compiles would have to handle this, and it can break again with each CLT
  update. The Python script has no such exposure.
- **Code signing and Gatekeeper are no obstacle for a locally built binary.** The arm64 linker
  ad-hoc signs it (`codesign -dv` → `flags=0x20002(adhoc,linker-signed)`). `spctl --assess` says
  `rejected`, but the binary runs, because Gatekeeper only intervenes on quarantined files and a
  local build carries `com.apple.provenance`, not `com.apple.quarantine`. The catch is distributing
  a prebuilt binary: a downloaded copy would be quarantined, and then it needs a Developer ID
  signature and notarisation, or the user has to clear the quarantine by hand.
- **Maintainability.** The script is ~90 lines, readable, and editable in place, with a
  `launchctl kickstart -k` to reload (README *Tuning*). A Swift version would be about the same
  length and type-checked, but every tweak needs a rebuild. Rust would be longer because of the
  CoreFoundation FFI, and it brings a Cargo project into a single-file repo.

## Recommendation

Don't rewrite. With polling, Swift (and by extension Rust) saves ~0.02% of a core and ~9 MB. With
notifications, it saves only the ~9 MB. Neither shows in energy figures. The rewrite would bring a
build step, an SDK/compiler mismatch this machine already has, and (for Rust) a new toolchain.

Do the notification change, which removes nearly all the idle cost in any language, and drop or
slow the 2-second rescan (`CGDisplayRegisterReconfigurationCallback` on the same run loop would
replace it). Keep the LaunchAgent resident with `KeepAlive`, since no launchd event exists for
brightness and the blackout needs a live process. `RunAtLoad` can go as redundant. Leave
`ProcessType` at `Interactive`.

Swift is the right choice if memory ever matters or the project grows past a single script. Rust
gains nothing over it here.
