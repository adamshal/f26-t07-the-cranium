# Shutdown from performance mode

The status strip beneath INFO now contains a touch **SHUT DOWN** button. It
replaces the decorative red dot, clock and duplicate INFO text. The main INFO
navigation button and the left transport readout remain available.

- First tap stays in performance mode and shows **CONFIRM** on a red background.
- A second tap within five seconds opens the embedded shutdown-progress page
  and begins the same safe USB-unmount/shutdown operation used by System settings.
  A third confirmation is not required.
- Waiting five seconds or leaving performance mode disarms the shortcut.
- Playback and recording are checked before confirmation and again in the
  existing shutdown service. Stop them before shutting down. Pending audio setup
  must also finish before the shutdown service can run.
- A failed USB operation stops shutdown, displays the error and restores the
  settings controls. Keep power and the USB connected when removal fails.
- One failure can be confirmed past. A music USB that is still in use after
  five seconds of trying, but is verified write-protected (read-only mount and
  read-only in the kernel), is named in the error; a second confirmed
  SHUT DOWN within 60 seconds powers off and leaves the OS to unmount it.
  See [USB-LIFECYCLE.md](USB-LIFECYCLE.md).

The touch target uses the space beneath INFO, with a slightly taller transport
row for easier touch access. It remains part of the fullscreen application;
there is no desktop window or separate power-command implementation.

The [USB lifecycle protections](USB-LIFECYCLE.md) are included in the same pending
update: kernel/filesystem read-only inputs, verified whole-drive eject, USB
unmount verification before system power-off and guarded boot recovery.
Wait for shutdown to finish and storage activity to stop before pulling power.
Nothing repairs an already damaged music drive.

Software checks exercise first/second taps, timeout, leaving performance mode,
red confirmation rendering, playback/recording refusal, settings progress and
failure recovery. Fullscreen GUI checks disable appliance power actions before
testing the actual second-tap connection; the builder is never powered off by
the test. Physical Pi/touch/USB acceptance follows installation. No SD card or
GitHub update is part of preparing this package.
