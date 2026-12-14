GH STUDIO  -  multitrack recording and live mixing for the Allen & Heath CQ-18T
==============================================================================

WHAT IT DOES
- Record & Play tab: records every CQ channel to its own track over USB (up to
  24 tracks: inputs 1-16, then the stereo pairs, the last pair is Main L/R).
  Play back with volume, pan, mute and solo per track, loop a song, and export
  a stereo mix (WAV and MP3) or stems (one WAV per track).
  "Virtual soundcheck" sends each track back to the mixer on its own USB channel
  so you can mix last Sunday's band through the CQ.
- Live Mix tab: controls the CQ itself over the network (or USB MIDI): channel
  faders, mutes and pan, the monitor mixes (Out 1-6) and FX sends, DCAs, mute
  groups and scene recall. Moving a fader on the desk moves it on screen too.

ONE-TIME SETUP ON THE LAPTOP
1. Install the "CQ USB Audio Driver" (Windows ASIO/WDM, v5.50.0) from Allen &
   Heath's CQ-18T page, under Resources. Restart the laptop.
2. Install Python 3.12 from python.org (if it isn't installed already).
3. Unzip this folder somewhere outside Google Drive, for example C:\GH Studio.
4. Double-click "Run GH Studio.bat". The first time it downloads the parts it
   needs (a few minutes). After that it opens straight away.

ON THE CQ-18T
- CONFIG > DIGITAL AUDIO > USB/SD: set Stream Mode to Multitrack, and the sample
  rate (48 kHz or 96 kHz) to match GH Studio's Settings.
- The USB/SD "source point" there sets how much of the channel processing goes
  into the recording.
- Connect the CQ's USB-B port to the laptop.
- For Live Mix over the network: the laptop must be on the same network as the
  CQ. Type the CQ's IP address (CONFIG > NETWORK) on the Live Mix tab. The CQ
  allows one of these control connections at a time.

IN GH STUDIO
- Settings: Driver type ASIO, Record from the Allen & Heath device.
  No mixer handy? Choose "Demo" to try everything with test tones.
- R = record this track, M = mute, S = solo. Click a name to rename it
  (Kick, Bass, Pastor mic...). Names also show on the Live Mix tab.
- Record: Ctrl+R. Play / pause: Space. Stop: back to where you pressed Play.
- Drag on the timeline to select a song, then Loop or Export just that part.
- Recordings are saved in Documents\GH Studio\<session name>\Audio as WAV files,
  one per track. Recording again on a track keeps the earlier take on disk.

Optional: "Build GH Studio.exe.bat" makes a standalone GH Studio.exe folder.
