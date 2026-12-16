GH STUDIO  -  multitrack recording and live mixing for the Allen & Heath CQ-18T
==============================================================================

WHAT IT DOES
- Record & Play tab: records every CQ channel to its own track over USB (up to
  24 tracks: inputs 1-16, then the stereo pairs, the last pair is Main L/R).
  Play back with volume, pan, mute and solo per track, loop a song, and export
  a stereo mix (WAV and MP3) or stems (one WAV per track).
  "Virtual soundcheck" sends each track back to the mixer on its own USB channel
  so you can mix last Sunday's band through the CQ.
- Mixer tab: controls the CQ itself over the network (or USB MIDI), laid out
  like the CQ app: HOME (scene recall, soft keys), FADER (channel faders, mutes
  and pan, outputs, DCAs, mute groups), CHANNEL (one channel's sends to Out 1-6
  and FX 1-4), FX (send and return levels, mutes), CONFIG (setup help). The
  "Sends To" column switches the faders to a monitor mix or FX send. Moving a
  fader on the desk moves it on screen too.
  The FADER page shows faders in two rows of 8 that fit the window with no
  scrolling: inputs 1-8 on top, 9-16 below. The buttons above them switch to
  ST / USB / BT + FX returns, Outputs (Main LR, Out 1-6, FX sends) and DCAs
  (with mute groups), laid out the same way.
  Right-click a fader's name, or press its pencil, to give it your own name and
  colour (e.g. red for mics, green for keys). They're saved on this laptop; the
  CQ's own channel names and colours can't be changed remotely. Drag a fader to
  move it (Shift for fine), scroll to nudge, double-click for 0 dB; a single
  click never makes it jump.
  Not reachable remotely (Allen & Heath's protocol doesn't include them), so set
  these on the CQ: gain, 48V, polarity, input source, HPF, gate, PEQ,
  compressor, effect type and settings, AMM, Bluetooth, USB/SD settings,
  names, meters.
- Icon and shortcuts: the first time GH Studio.exe runs it puts "GH Studio",
  with its fader icon, on the Desktop and in the Start menu. If you delete them,
  the "Shortcuts" button puts them back. Keep the GH Studio folder where it is
  once the shortcuts are made (they point into it).
- Updates: GH Studio checks GitHub once a day for a newer version and offers
  to install it (the "Updates" button checks straight away). Keep the GH Studio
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
- For the Mixer tab over the network: the laptop must be on the same network as the
  CQ. Type the CQ's IP address (CONFIG > CONTROL & NETWORK > Network) on the Mixer tab. The CQ
  allows one of these control connections at a time.

IN GH STUDIO
- Settings: Driver type ASIO, Record from the Allen & Heath device.
  No mixer handy? Choose "Demo" to try everything with test tones.
- R = record this track, M = mute, S = solo. Click a name to rename it
  (Kick, Bass, Pastor mic...). Names also show on the Mixer tab, unless you've
  named that fader on the Mixer tab itself.
- Record: Ctrl+R. Play / pause: Space. Stop: back to where you pressed Play.
- Drag on the timeline to select a song, then Loop or Export just that part.
- Recordings are saved in Documents\GH Studio\<session name>\Audio as WAV files,
  one per track. Recording again on a track keeps the earlier take on disk.

THE .EXE AND NEW VERSIONS
GitHub builds "GH Studio.exe" for every change (Actions tab, GH-Studio-Windows
artifact). To publish a new version for the church PCs: raise __version__ in
ghstudio/__init__.py, then either push a tag with the same number (e.g. v0.2.0)
or, on the repo's Releases page, choose "Draft a new release", type the tag
(e.g. v0.2.0), pick main and press Publish release. GitHub then builds the zip
and attaches it to the release (about 5 minutes), and every GH Studio offers it
on its next update check.
Optional: "Build GH Studio.exe.bat" makes the same standalone folder locally.
