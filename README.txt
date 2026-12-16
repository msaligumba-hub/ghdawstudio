GH STUDIO  -  multitrack recording and live mixing for the Allen & Heath CQ-18T
==============================================================================

WHAT IT DOES
The top bar has the five views (Record, Mixer, 2i2, Scenes, Setup, also Ctrl+1-5), the
transport (go to start, play/pause, stop, the round red Record button, loop),
the time, a badge showing whether the CQ is connected (click it to connect),
Export, audio settings (gear) and a menu for sessions, updates and shortcuts.
The bar along the bottom shows whether it's ready to record, the audio device,
and how many hours of recording the disk has room for.

- Record: records every CQ channel to its own track over USB (up to
  24 tracks: inputs 1-16, then the stereo pairs, the last pair is Main L/R).
  Play back with volume, pan, mute and solo per track, loop a song, and export
  a stereo mix (WAV and MP3) or stems (one WAV per track). Tracks 1-16 take the
  colour you gave that input's fader on the Mixer.
  "Virtual soundcheck" sends each track back to the mixer on its own USB channel
  so you can mix last Sunday's band through the CQ.
  Tracks: the Tracks button (above the tracks) adds a track or picks which
  inputs get recorded (for example only inputs 1-16). Right-click a track's
  name for Effects, Rename, Record from input and Remove. A removed track's
  recordings stay in the session's Audio folder. Change tracks while stopped.
  Effects: each track's FX button opens its effects: EQ (high-pass filter,
  low, mid and high with a curve), compressor, reverb, and VST3 plugins
  installed on the laptop. They change playback, virtual soundcheck and
  export only. They don't change the recorded WAV files or the live sound in
  the room (that's the mixer's own EQ and FX). The FX button turns blue when
  an effect is on.
  Edit: cut and change the volume of recordings. Click a track to pick it
  (Ctrl+click for more), or drag across tracks to select a part of them; the
  ruler selects all tracks. Then, from the Edit button or the keys:
  Split at the playhead (S), Delete the selected part (Delete; it leaves
  silence and nothing moves), Keep only the selected part, Change volume
  (Ctrl+G, in dB: the selected part, or the whole recording when nothing is
  selected), Fade in / Fade out over the selected part, Undo (Ctrl+Z) and Redo
  (Ctrl+Y). Double-click a piece to select it. Cuts get a tiny fade so they
  don't click. Edits change playback, virtual soundcheck and export; the WAV
  files stay as recorded, and "Undo all edits" (right-click a track) puts a
  track back. A new take on a track starts without edits. To make the level
  louder while recording, turn up the gain on the CQ.
- Mixer: controls the CQ itself over the network (or USB MIDI). The row under
  the top bar picks Inputs 1-16, ST / USB / BT / FX returns, Outputs (Main LR,
  Out 1-6, FX sends), DCAs (with mute groups), Channel (one channel's sends to
  Out 1-6 and FX 1-4) or FX units: pick FX 1-4 on the left, then each
  channel's send to that effect, the effect's send master and its return to
  Main LR, and a mute per effect. The "Sends to"
  list on the right switches the faders to a monitor mix or FX send. Moving a
  fader on the desk moves it on screen too.
  Faders sit in two rows of 8 that fit the window with no scrolling: inputs 1-8
  on top, 9-16 below. Each card has the channel number, your name and colour,
  a pan knob, the level in dB, the fader, MUTE and SEL (opens the channel).
  Inputs 1-16 have a level meter. The CQ doesn't send meters over its control
  connection, so the meters show the audio arriving over USB: they only move
  while the CQ is plugged into this laptop by USB, and they show the signal
  before the fader.
  Right-click a fader's name, or press its pencil (shown when the pointer is on
  the card), to give it your own name and colour (e.g. red for mics, green for
  keys). They're saved on this laptop; the CQ's own channel names and colours
  can't be changed remotely. Drag a fader to move it (Shift for fine), scroll
  to nudge, double-click for 0 dB; a single click never makes it jump. Drag a
  pan knob up or down, scroll it, or double-click it to centre.
  Not reachable remotely (Allen & Heath's protocol doesn't include them), so set
  these on the CQ: gain, 48V, polarity, input source, HPF, gate, PEQ,
  compressor, effect type and settings, AMM, Bluetooth, USB/SD settings,
  names.
  Soft keys 1-3 sit down the left of every Mixer page and work like the
  ones on the desk. Right-click one to label it (e.g. "Tap tempo").
- 2i2: the Focusrite Scarlett 2i2 (4th Gen). Set each input's gain, start
  Auto Gain, and switch 48V, Air, Air mode, Inst and Clip Safe, plus the
  Direct Monitor mix (level, pan, mute and solo of inputs 1-2 and playback).
  These go through Focusrite Control 2, which must be open:
  1. Install loopMIDI (free, by Tobias Erichsen) and add a port.
  2. Focusrite Control 2 > Preferences > Application > MIDI Control: pick that
     port and All channels.
  3. On the 2i2 page, pick the same port and press Connect.
  Focusrite Control 2 doesn't report the 2i2's settings back, so the page shows
  what GH Studio last sent; "Send all settings to the 2i2" makes them match.
  Direct Monitor on/off and the headphone and speaker volume stay on the 2i2.
  To record from the 2i2, choose Focusrite USB ASIO in the audio settings (the
  gear) and start a new session. GH Studio records one interface at a time.
- Scenes: recall scenes 1-100.
- Setup: connect to the CQ (network IP or USB MIDI), the recording settings to
  make on the mixer, and what can only be set on the mixer.
- Icon and shortcuts: the first time GH Studio.exe runs it puts "GH Studio",
  with its fader icon, on the Desktop and in the Start menu. If you delete them,
  "Add Desktop and Start menu shortcuts" in the menu (top right) puts them back. Keep the GH Studio folder where it is
  once the shortcuts are made (they point into it).
- Updates: GH Studio checks GitHub once a day for a newer version and offers
  to install it ("Check for updates" in the menu checks straight away). Keep the GH Studio
  folder somewhere you can write to, such as Documents, so updates can install.

ONE-TIME SETUP ON THE LAPTOP
1. Install the "CQ USB Audio Driver" (Windows ASIO/WDM, v5.50.0) from Allen &
   Heath's CQ-18T page, under Resources. Restart the laptop.
2. Install Python 3.12 from python.org (if it isn't installed already).
3. Unzip this folder somewhere outside Google Drive, for example C:\GH Studio.
4. Double-click "Run GH Studio.bat". The first time it downloads the parts it
   needs (a few minutes). After that it opens straight away.

ON THE CQ-18T
- CONFIG > USB / SD tab: set Stream Mode to Multitrack, and the sample
  rate (48 kHz or 96 kHz) to match GH Studio's Settings.
- The USB/SD "source point" there sets how much of the channel processing goes
  into the recording.
- Connect the CQ's USB-B port to the laptop.
- For the Mixer over the network: the laptop must be on the same network as the
  CQ. Type the CQ's IP address (CONFIG > CONTROL & NETWORK > Network) on the Setup
  view. The CQ allows one of these control connections at a time.

IN GH STUDIO
- Settings (the gear): Driver type ASIO, Record from the Allen & Heath device.
  No mixer handy? Choose "Demo" to try everything with test tones.
- R = record this track, M = mute, S = solo. Click a name to rename it
  (Kick, Bass, Pastor mic...). Names also show on the Mixer, unless you've
  named that fader on the Mixer itself.
- Record: Ctrl+R. Play / pause: Space. Stop: back to where you pressed Play.
- Drag on the timeline to select a song, then Loop or Export just that part.
- Recordings are saved in Documents\GH Studio\<session name>\Audio as WAV files,
  one per track. Recording again on a track keeps the earlier take on disk.

PHONES AND TABLETS
- Setup > Phones and tablets: tick the box. GH Studio shows an address (like
  http://192.168.1.20:8080) and a 6-digit PIN. Open the address in the browser
  of any phone, tablet or PC on the same Wi-Fi and type the PIN.
- The phone page has record, play, stop and the time, every input fader
  (1-16, ST, USB, BT, FX returns) with mutes, every output fader (Main LR,
  Out 1-6, FX 1-4), and the level of each track.
- Sends to: pick an output (FOH, a monitor, Zoom...) and the input faders
  control what each input sends to it. "Names" lets you name the outputs.
- Quick mute: 3 buttons. "Edit" picks the inputs a button mutes; one press
  mutes them all, the next unmutes the ones it muted. Mutes on the CQ are
  channel mutes, so a muted input is off in every output.
- Staying in step with the CQ: on connecting, GH Studio reads every level,
  mute, pan and send from the desk, then keeps reading them about once a
  second. Changes made here or on a phone reach the desk straight away; changes
  made on the desk show here and on phones within about a second.
- The first time, Windows asks whether GH Studio may use the network: allow it
  on private networks. If phones can't connect, set the church Wi-Fi to Private
  in Windows (Settings > Network > Wi-Fi > the network > Private).
- It works only on the local network. Anyone with the PIN can change the live
  sound; "New PIN" signs every phone out. Untick the box to turn it off.

THE .EXE AND NEW VERSIONS
GitHub builds "GH Studio.exe" for every change (Actions tab, GH-Studio-Windows
artifact). To publish a new version for the church PCs: raise __version__ in
ghstudio/__init__.py, then either push a tag with the same number (e.g. v0.2.0)
or, on the repo's Releases page, choose "Draft a new release", type the tag
(e.g. v0.2.0), pick main and press Publish release. GitHub then builds the zip
and attaches it to the release (about 5 minutes), and every GH Studio offers it
on its next update check.
Optional: "Build GH Studio.exe.bat" makes the same standalone folder locally.
