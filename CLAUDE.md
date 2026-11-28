# Pattern Manager

Windows GUI app (Python 3.12 + PySide6): a library of song-ready pattern sets that Claude writes on request in the
Music Studio chat, kept in Studio\Patterns and sent to the Deluge (Community Firmware 1.3 pattern files), played live
over USB MIDI, or exported (MIDI file, MPC, OP-XY/OP-Z). The design is the spec PDF in Google Drive: Studio → Software →
Pattern Manager → Pattern_Manager_Spec_vX.Y.pdf. The spec's number matches the app's major.minor (Nigel, 27 Nov 2026):
spec 0.1 goes with app 0.1.x, spec 1.0 with app 1.0. Its build sources are in the claude.ai Music Studio project at
claude/pattern-manager-spec/vX.Y/.

The owner (Nigel) does not code or debug. Keep the code easy for Claude to change:
plain modules, tests for every core behaviour, no clever metaprogramming. The UI follows the Patch Manager and
Sample Manager (repos nigeltx/patch-manager, nigeltx/sample-manager): left pane LIBRARY / SOURCES / TARGETS /
SMART LISTS with no colour; IDs on everything; Help ▾ with the updater.

## Layout
- `pm/model.py` — notes, patterns, sets (.pmset JSON, spec section 5 and Appendix B), pattern IDs ("PC01 DR2"),
  the checker (spec Table 4.2 — the same rules Claude's writer runs before saving a set), content hashes (a pattern's
  identity by its notes, the same for a set's pattern and the Deluge file made from it), and the Deluge pattern file
  read and written (spec Table 7.1; format proven on Nigel's Deluge 23 Nov 2026, findings in the project at
  claude/pattern-manager-bench-test/findings-2026-11-23.md). A note is (t, len, key, vel, prob %, iter code, fill code).
- `pm/library.py` — Studio\Patterns: Claude (sets by genre; Archive folders = older revisions), Imported (Deluge XML
  and MIDI files, IDs IM0001…), User (your own patterns kept from the Deluge, US0001…), _Pattern Manager.
  scan(), signature() for watching, write_feedback() (feedback.json beside each set — Claude reads it before the next
  set in that genre), keep_on_pc().
- `pm/db.py` — SQLite at %LOCALAPPDATA%\PatternManager\library.db: ratings/tags/notes (key = set ID or pattern ID),
  IM/US IDs by content hash (never reused), smart lists, the Deluge as last read.
- `pm/deluge.py` — TARGETS › DELUGE: read every file under PATTERNS over USB (`pm/usb/link.py`, the Community
  Firmware's SysEx file commands, copied from the Sample Manager) or from the card; match() → current / old / yours /
  kept / problem; states_by_pattern() for the grid's dots (old revisions are matched to their cell by file name,
  including M0's names "2 Groove A" / "BASS 2 Groove A").
- `pm/search.py` — search filters and smart lists (spec Table 6.3). `pm/request.py` — Request a set text.
- `pm/midifile.py` — MIDI import (mido). `pm/updater.py` — self-update from GitHub releases (same file as the other apps).
- `pm/ui` — main_window (no file logic), set_grid, step_view (QPainter), dialogs (Settings/first run, Request a set), jobs.
- `pm/selftest.py` — `PatternManager.exe --selftest <folder>`; `pm/data/PC01.pmset` ships with the app for it.
- `tests` — `pytest -q` must pass; `tests/data/bench` = the four files Nigel's Deluge saved, `tests/data/m0` = the
  PC01 files written onto his card in M0, `fake_deluge.py` answers the USB file commands from a folder.
- `packaging` + `.github/workflows/build.yml` — installer built, installed and self-tested on a clean Windows PC, then
  released, on every push to main.

## Rules
- Every Deluge write goes through `pm/send.py` (0.2): a plan made against a fresh read, temp name (~PMnnnn.TMP),
  read-back, byte compare, rename; replaced or undone files go to PM_TRASH/<date time>/<path> at the card root (never
  inside PATTERNS, where the Deluge would list them); nothing is deleted; a file the app didn't write is never
  overwritten (Blocked); files are named by pattern ID (spec 7.5). History: _Pattern Manager/history.json.
  `pm/ui/send_ui.py` is the window side (plan, history, undo), a mixin of MainWindow.
- The library is never written except feedback.json, Keep on PC into User, and making the four top folders.
- Kit patterns load on the Deluge by row position, in the set's layout (model.LAYOUTS): DRUMS-2 for new sets (TRIG on
  row 15, Syntakt map model.SYNTAKT, agreed 28 Nov 2026); DRUMS-1 (TRIG on row 9) for sets without a layout.
- A set's drums play on the Deluge's SYNTAKT kit (was DRUMS) with a Syntakt genre kit pattern selected on the Syntakt
  (model.SYNTAKT_KITS, A01–A06; no program changes): the set's drum_kit field, else the one for its genre
  (model.kit_for). New sets write drum_kit and the drums' clip as SYNTAKT.
- Melodic patterns are written chromatic (scaleType 1) with yNoteOfBottomRow = the part's root.
- Bump `pm/__init__.py` `__version__` and `RELEASE_NOTES.txt` for each release.
- After each release, put the Setup .exe and a source zip (`git archive`, named `Pattern Manager X.Y.Z - source.zip`)
  in Google Drive at Studio → Software → Pattern Manager, and move the previous pair into its Archive subfolder.
- Test the UI offscreen (QT_QPA_PLATFORM=offscreen) and look at screenshots before pushing.
