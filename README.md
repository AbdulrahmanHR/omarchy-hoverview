# Hoverview for Omarchy

An [Omarchy](https://omarchy.org) 4.5 bar widget that replaces the
workspace numbers. Hover a number to get a live, to-scale picture of that
workspace without switching to it.

<p align="center"><img src="preview.png" alt="Hoverview's hover card for workspace 3: a to-scale live preview of its two windows and the window list, with the last-used window highlighted" width="586"></p>

## What it does

- **Per-monitor workspaces.** Follows Omarchy 4.5's per-monitor workspaces:
  each monitor's bar shows its own 1–10 (Hyprland numbers them in blocks of
  ten per monitor: 1–10, 11–20, …), plus workspaces visiting from an
  unplugged monitor after a gap. Shows the occupied ones plus the shown one,
  and optionally 1 to N always. The shown workspace gets an accent pill,
  solid on the screen that has focus and faded on the others, so you can
  see which screen Super + number will act on.
- **Layout shapes.** The active workspace's number sits on its layout
  shape: a square (tiling), circle (scrolling) or triangle (floating).
  Optionally every workspace's number sits on a faint shape of its own.
  Click the active one to cycle the layout like Super + L; the hover card
  names the layout.
- **Scroll to switch.** The mouse wheel or touchpad scrolls through
  workspaces without wrapping.
- **Live hover preview.** Each window is drawn where it really sits on the
  monitor, with a live capture of its contents, its icon and its title.
  Turn captures off and it draws icons and names instead.
- **Tab-aware.** For a Hyprland window group (tabs), the preview shows the
  tab that is actually on screen, not a random member of the group.
- **Window list.** The workspace's windows are listed under the preview, up
  to a limit you can set. Click a tile or a row to jump straight to that
  window.
- **Full-screen peek.** Rest the pointer on the mini screen to briefly switch
  to that workspace (when it's on the monitor you're using). Move away and
  you're back where you were; click to stay.
- **Keyboard overview.** A hotkey opens the same card on the focused
  monitor, with keyboard focus, so you can look around and switch without the
  mouse. See [Keyboard overview](#keyboard-overview).
- **Multi-monitor.** On every non-primary monitor's bar the shown workspace
  is marked in its own color instead of the accent (theme magenta, cyan,
  yellow, … by default, or one you pick per monitor), so you can tell
  screens apart at a glance.

Each of these can be tuned or turned off. See [Settings](#settings).

## Install

```bash
omarchy plugin add https://github.com/AbdulrahmanHR/omarchy-hoverview --enable
```

Omarchy asks before cloning, then asks where on the bar the widget goes (the
center by default). Plugins run as unsandboxed code inside the Omarchy shell,
so read the code before you enable it.

The widget replaces Omarchy's workspace numbers. While those are still on
the bar, right-click any Hoverview number: the top of the settings panel
shows the commands that swap them, with a **Copy** button. Run them in a
terminal:

```bash
omarchy plugin enable io.github.abdulrahmanhr.hoverview --before omarchy.workspaces && omarchy plugin disable omarchy.workspaces
```

Hoverview takes their place and they come off the bar (if you had them on
the bar more than once, run the `disable` part again). Hoverview does not
make this change itself: Omarchy saves `shell.json` from the shell's
in-memory copy, with no way to tie the change to what is on disk, so an edit
made from a plugin could overwrite a save made elsewhere at the same moment.
Omarchy's own commands work the same way; running them yourself keeps the
layout change in your hands.

### Updating

```bash
omarchy plugin update io.github.abdulrahmanhr.hoverview
omarchy restart shell
```

The shell reloads a changed plugin on its own, but it can keep pieces of the
old version in memory, and then the widget fails to load or runs old code.
Restarting the shell after an update clears that.

If you added the plugin without enabling it:

```bash
omarchy plugin enable io.github.abdulrahmanhr.hoverview
```

## Keyboard overview

Hoverview registers its own shortcut with Hyprland at run time, so there is
nothing to add to `bindings.lua`. The default is `SUPER + ALT + grave`. It
toggles the card on the focused monitor's bar.

To change it, right-click a workspace number, open the settings panel and
activate **Overview shortcut** (click it, or press Enter). Press the new
combination (it needs Super, Ctrl or Alt), Esc to cancel or Backspace to turn
the shortcut off. If another bind already uses the combination the panel says
so. Combinations Hyprland already binds run their action instead of being
recorded, so pick a free one. The value is stored as `overviewShortcut` in
Hyprland syntax, e.g. `SUPER + ALT + grave` or `SUPER + CTRL + code:21`.

The shortcut is only registered while `hyprctl configerrors` reports none,
because registering clears Hyprland's error list. Switching it off (turning
the shortcut off, changing it, or removing the widget) always runs, even when
the config has errors or the check fails, so a removed widget never leaves
the key chord taken.

If you would rather bind it yourself, turn the shortcut off and point your own
bind at the same toggle, which keeps working:

```lua
o.bind("SUPER + ALT + grave", "Workspace overview", "omarchy-shell shell toggle io.github.abdulrahmanhr.hoverview")
```

The card opens on the workspace you're on and takes keyboard focus until you
close it. It works even if the hover preview is turned off, and it never peeks.

| Key | Action |
| --- | --- |
| Left / Right, `h` / `l` | Previous / next workspace (stops at the ends) |
| Up / Down, `j` / `k` | Highlight a window in the list (Up from the first row goes back to the workspace) |
| `1`–`9`, `0` | Jump to that number on this monitor |
| Enter, Space | Focus the highlighted window, or switch to the workspace |
| Esc, the hotkey again, click outside | Close without switching |

## Settings

### Settings panel

Right-click any workspace number to open the settings panel. It writes
Hoverview's own settings file, described below, and every Hoverview bar
applies the change right away.

If you put the settings button somewhere else, another bar widget can embed
`SettingsPanel.qml`: load it, set its `bar` and `anchorItem` properties, and
call `open()`, `close()` or `toggle()` (it also exposes `opened`).

### settings.json

Settings live in `~/.config/hoverview/settings.json` (under
`$XDG_CONFIG_HOME` if set), a file only Hoverview writes. The widget
watches it, so a change made in an editor applies right away. No restart
needed. It looks like this:

```json
{
  "previewWidth": 520,
  "peekOnHover": false,
  "overviewShortcut": "SUPER + CTRL + o",
  "monitorColors": "{\"DP-2\":\"#89b4fa\"}"
}
```

Each save from the settings panel is made by `save-settings.py` (run with
`python3`). It merges the changed keys into what is on disk at that moment and
replaces the file in one atomic step: the new file is staged next to it with
the same owner, mode, xattrs and ACL, flushed, then swapped in with
`renameat2(RENAME_EXCHANGE)`. The file it displaced is checked to be exactly
the one that was read (same inode, same hash). If it is not, because an
editor saved meanwhile, the swap is undone, your change is kept and the
panel says "settings.json changed meanwhile, try again". A saved-over file is not
deleted: the file a save replaces is kept as `settings.json.previous` (one
generation), so an editor that still has it open and writes into it does
not lose that edit. Its inode, size, modification time and sha256 are
recorded in `.settings.previous.meta` (written to a temporary file, flushed,
renamed). When the next save replaces `.previous`, the older copy is deleted
only if both hold: the kernel confirms nothing has it open or mapped (a
write lease on the file is refused while any process holds it), and, with
that lease held, the file still matches the record exactly. A missing or
unreadable record, a changed file, or a refused lease means it may hold edits
made after it was replaced, so it is kept as
`settings.json.displaced-<time>` and the panel says so. On a filesystem
without lease support (some network filesystems) nothing is ever deleted
that way: every older copy is kept. Hoverview does not scan `/proc`. Any other
file Hoverview removes is one it just created, deleted only after checking
it is exactly the expected one (inode and hash), by first renaming it to a
private name; anything unexpected, such as a file another writer saved
during the undo, is kept as `settings.json.displaced-<time>`. If a save is
interrupted (the process is killed between the swap and its check), the
staged file it leaves can hold the only copy of a concurrent save, so the
next save never deletes it: it is renamed to
`settings.json.recovered-<time>` and the panel says so. Hoverview never
deletes any `settings.json.displaced-*` or `settings.json.recovered-*` file;
look at them and remove them yourself.

Every file the saver reads (settings.json, the staged file, the previous
copies) is opened without following links, must be a regular file, and is
read at most 1 MiB; a larger one is refused with "settings.json is larger
than 1 MiB" and left alone. (The real file is a few hundred bytes.) The shell
reads `settings.json` to show it through the same kind of capped read (see
"What it reads" below): at most 1 MiB, and a larger file is not shown; the
last settings that were read stay in use.

A file that does not exist yet is created with `RENAME_NOREPLACE`. If the
system or the filesystem cannot do that exchange, nothing is written and the
panel says so. Left uncovered: an editor that kept the old file open and
writes into it in place after the swap loses that edit from `settings.json`
(it is not merged in); the edit stays in `settings.json.previous`. Two Hoverview bars never save at the same time (a lock
in `$XDG_RUNTIME_DIR`, or inside `~/.config/hoverview/` if that is not set;
never in `/tmp`; it must be a regular file you own).

**Links are not followed for writing.** If `settings.json`, its
`hoverview` folder or the config folder is a symlink (for example a
dotfiles manager linking the file), the panel refuses to save with
"settings.json is a link; Hoverview won't write through it". Hoverview still
reads through a link, so you can keep a linked file and edit it by hand;
use a real file to save from the panel.

The panel never writes `shell.json`.

### shell.json and the CLI (older setup)

Before 1.2.14, settings were extra keys on the widget's entry in `bar.layout`
of `~/.config/omarchy/shell.json`. Those keys still work, but a key in
`settings.json` wins over the same key there. On its first start after the
update, Hoverview copies the entry's settings into a new `settings.json`
(reading `shell.json`, never writing it). After that, change settings in
the panel or in `settings.json`: setting a key with `omarchy bar set` only
has an effect while `settings.json` doesn't have that key.

The CLI form, for reference. Add `--json` for numbers and booleans so
they're stored as real values, not strings:

```bash
omarchy bar set io.github.abdulrahmanhr.hoverview previewWidth 520 --json
omarchy bar set io.github.abdulrahmanhr.hoverview peekOnHover false --json
omarchy bar set io.github.abdulrahmanhr.hoverview overviewShortcut 'SUPER + CTRL + o'
omarchy bar set io.github.abdulrahmanhr.hoverview monitorColors '{"DP-2":"#89b4fa","HDMI-A-1":"#a6e3a1"}'
```

Every setting is optional. Missing keys use the defaults below. Numbers
outside the range are clamped, and invalid values fall back to the default.

| Setting | Default | What it does |
|---|---|---|
| `persistentWorkspaces` | `0` | Always show this monitor's workspaces 1 to N, even when empty. `0` shows only workspaces with windows plus the one you're on. Whole number, 0–10. |
| `labelVerticalOffset` | `0` | Nudges the workspace labels up (negative) or down (positive) for fonts that sit off-center. -10 to 10, in steps of 0.5. |
| `showLayoutShape` | `true` | Draw the active workspace's number on its layout shape (square tiling, circle scrolling, triangle floating) instead of the plain accent pill. |
| `alwaysShowLayoutShapes` | `false` | Draw every workspace's number on a faint layout shape, not only the active one. |
| `cycleLayoutOnClick` | `true` | Click the already-active workspace to cycle its layout (tiling, scrolling, floating), like Super + L. |
| `colorSecondaryMonitor` | `true` | Master switch: mark the shown workspace on every non-primary monitor's bar (Hyprland monitor id above 0) in that monitor's color instead of the accent. |
| `monitorColors` | `""` | Per-monitor colors as a JSON object in a string, monitor name to `#RRGGBB` or `#AARRGGBB`, e.g. `{"DP-2":"#89b4fa"}`. A missing or empty entry uses the default below. The settings panel shows one swatch row per connected non-primary monitor; colors of unplugged monitors are kept. |
| `secondaryMonitorColor` | `""` | Older single color for every non-primary monitor without its own entry in `monitorColors`. Empty gives each monitor a distinct theme color by order (by monitor id): magenta, cyan, yellow, green, blue, orange, red, skipping colors the theme lacks. |
| `overviewShortcut` | `SUPER + ALT + grave` | Hyprland key combination that toggles the keyboard overview. Letters, digits, `_`, `:`, `+` and spaces only. Empty turns the shortcut off. |
| `preview` | `true` | Show the hover card. Off turns the widget into plain workspace numbers. |
| `hoverDelayMs` | `220` | How long to hover before the card opens. Milliseconds, 0–2000. |
| `previewWidth` | `420` | Width of the preview, before UI scaling. Pixels, 240–800. |
| `livePreview` | `true` | Live captures of window contents. Off draws app icons and names instead, which is lighter on the GPU. |
| `showWindowList` | `true` | Show the list of windows under the preview. |
| `maxListedWindows` | `6` | How many windows the list shows before "+ N more windows". 1–20. |
| `highlightLastFocused` | `true` | Highlight the window you used last on the hovered workspace. Off highlights only the window that has focus right now. |
| `peekOnHover` | `true` | Rest the pointer on the preview to briefly switch to that workspace. |
| `peekDelayMs` | `180` | How long to rest on the preview before peeking. Milliseconds, 0–2000. |

## Requirements

- Omarchy 4.5 or newer (per-monitor workspaces,
  `omarchy-hyprland-workspace-layout-current` / `-toggle`)
- Hyprland 0.56 or newer (uses the Lua dispatcher syntax and the `visible`
  field of `hyprctl clients` to find the shown tab of a group)

Saving settings needs `python3` (3.8 or newer, with glibc 2.28+ for
`renameat2`). There are no other dependencies. The widget reads window data with
`hyprctl -j clients` when you hover, and reads theme colors from
`~/.local/state/omarchy/current/theme/colors.toml`. It also reads
`~/.local/state/omarchy/monitor-workspaces` (monitor to block) and runs
`omarchy-hyprland-workspace-layout-current` for each shown workspace. The only file
it writes is its own `~/.config/hoverview/settings.json`, from the settings
panel (and once, to copy older settings out of `shell.json`). It reads
`shell.json` through the shell and never changes it.

### What it reads, and the limits

Every command whose output Hoverview keeps, and every file it reads, goes
through `bounded-run.sh` (with `bash`, `timeout` and `head`): the command runs
under a time limit (TERM, then KILL a second later), at most the cap plus one
byte of its output is ever read, and the output reaches the shell only if it
is complete. A command that times out, writes more than the cap or fails
leaves the previous state in place (the window list, the theme colors, the
settings) instead of being partly parsed. Watched files are only watched by
the shell; their content is read the same capped way.

| Read | Cap | Time limit |
| --- | --- | --- |
| `hyprctl -j clients` (hover card, occupancy) | 2 MiB | 3 s |
| `hyprctl binds -j` (shortcut conflict check) | 2 MiB | 3 s |
| `hyprctl configerrors`, `hyprctl eval` (overview shortcut) | 64 KiB | 3 s |
| `omarchy-shell shell listShellConfig` (`shell.json`) | 1 MiB | 5 s |
| `omarchy-hyprland-workspace-layout-current` | 256 bytes | 5 s |
| `~/.config/hoverview/settings.json` | 1 MiB | 3 s |
| `theme/colors.toml` | 256 KiB | 3 s |
| `monitor-workspaces` | 64 KiB | 3 s |
| `save-settings.py` messages | 64 KiB | 30 s |

A typical `hyprctl -j clients` answer is about 1 KiB per window, so 2 MiB is
about 2000 windows. Window-list reads are merged: a hover or Hyprland event
waits 40 ms for others, one read runs at a time, and requests made during it
lead to one more read after it. Hyprland data the shell itself keeps
(Quickshell's workspace and monitor lists) is read by Quickshell, not by
Hoverview, and is not covered by these caps.

## Remove

```bash
omarchy plugin remove io.github.abdulrahmanhr.hoverview
```

Then put Omarchy's own workspace numbers back on the bar if you want them:

```bash
omarchy bar put omarchy.workspaces --section center
```

Its settings stay in `~/.config/hoverview/`; delete that folder to remove them too.

## License

[MIT](LICENSE)
