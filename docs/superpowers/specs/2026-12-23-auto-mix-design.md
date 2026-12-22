# Auto mix (Record tab), approved 2026-12-23

## Intent
A usable mix of a recorded service without balancing 16 tracks by hand. The user tries it and judges by ear.

## Goals
- "Auto mix" button on the Record toolbar, covering vocals, instruments and speech.
- Free, offline, rule based. Audio files are never changed.
- Every setting it writes stays editable afterwards, and the whole mix can be undone.

## Non-goals
No AI service, no listening model, no tonal analysis, no automation over time.

## Approaches
1. Built-in rules from measured levels (picked): free, offline, predictable; follows rules, not taste.
2. Claude API: needs a paid key and internet, works from the same numbers.
3. Online service or plugin that listens: uploads or a purchase, untested.

## Behaviour
A dialog lists each track with a role guessed from its name; the user corrects it, then presses Mix.
Roles: Lead, Backup, Drums, Bass, Guitar, Keys, Speech, Mute. Main 1 / Main 2 are Lead.
Each track's level is measured only while it is sounding (Speech included), then its fader is set so
that level lands on the role's target. Silent or unrecorded tracks are left alone unless silent, then muted.
Pan: leads, drums, bass, speech centred; backups and guitars alternate left and right; keys slightly right.
Effects: vocals and speech get low cut and compression (reverb for singers); drums light compression;
bass compression; guitars low cut and compression; keys low cut and light reverb. VST3 plugins stay.
Master is set so the mix peaks at -1 dBFS, within the slider's range.
Undo: the settings from before the first auto mix are kept in the session folder.

## Left to the builder
Exact targets, effect values, and code layout.
