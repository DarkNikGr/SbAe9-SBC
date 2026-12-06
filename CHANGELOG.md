# Changelog

Sound Blaster Command for Linux: the UI for the Creative Sound Blaster AE-9
driver ([SbAe9-Drv](https://github.com/3xHelix/SbAe9-Drv)).

## Unreleased

- ZxR: the volume areas (bottom bar and Mixer) expose the driver's
  `Master Playback Switch` as a speaker/mute button: on plays, off mutes,
  and the volume slider keeps working while muted. It is hidden on a driver
  that does not have the control.
- ZxR: Voice Clarity has the driver's 8-band Mic EQ when it exposes it: an
  enable switch, eight gain sliders, and each band's centre frequency and
  width when the driver has those controls. On a driver without them the
  section stays hidden, and the AE-9's preset enum is unchanged.
- ZxR: Speaker Setup has the driver's six per-speaker polarity invert
  switches (Front L/R, Center, Subwoofer, Rear L/R), shown only when the
  driver exposes them. They flip a speaker's phase by 180° and are greyed
  outside the current Speaker Config; the block is off in Direct Mode.
- ZxR: SBX profiles save and apply that state: the Mic EQ enable switch,
  its eight band gains (the driver's 0.1 dB units) and the six polarity
  switches. Older profiles and Creative's stock profiles, whose 2014 XML
  has no such values, leave those controls alone when applied.
- ZxR: the centre-channel position enum is not shown: the driver does not
  expose it, because the Above/Below encoding for `0x96/0x20` is unproven.
- ZxR: Voice Clarity now has the Windows panel's Noise Reduction, Smart
  Volume and Voice Focus effects with their level sliders (Focus is the
  wedge angle in degrees), not just on/off switches.
- ZxR: Creative's five stock game profiles (Adventure and Action, Driving
  Simulation, Fatal1ty, First Person Shooter, Real Time Strategy) are
  built in, with the panel's effect, EQ, CrystalVoice and bass-management
  values. Profiles now save and apply the mic chain and bass management too.
- ZxR: the real Speaker Setup and 5.1 Stream are exposed now that the driver
  has levels, distances, bass redirect, full-range and a 5.1 profile. 5.1
  opens six channels on PCM 0 and AudioMon reports 6 ch.
- ZxR: Automatic rate no longer stays at 192 kHz after Direct Mode; outside
  Direct it is capped to the DSP's 96 kHz, and leaving Direct moves a 5.1
  sink back to stereo and restores 5.1 afterwards.
- ZxR: 600 Ohm is a headphone-load relay, not a gain boost. The control now
  selects Headphones itself and no longer needs Master at -36 dB; a click
  and little level change are normal.
- ZxR: while Direct Mode is on, the Speakers/Headphones radios use the
  driver's new `Direct Output` control, so they switch the analog pin
  without leaving Direct.
- ZxR: leaving Direct Mode returns to the output selected before it, even
  when the 5.1→stereo profile switch resets Output Select to Speakers. The
  pre-Direct output is stored per card, so the panel's `ctl` and app
  restarts keep it too.
- ZxR: the Encoder page now works. AC-3 (or experimental DTS) is encoded on
  the PC and played to the ZxR's PCM 5 passthrough, whose driver marks the
  stream non-audio itself (PCM 4's IEC958 control is left alone). The ZxR's
  What U Hear is stereo, so the encoder sends 2.0; for 5.1 play a pre-encoded
  AC-3/DTS file with `ae9-optical-passthrough`.
- ZxR: Speaker Setup exposes `Full-Range Front` and `Full-Range Rear` (off
  sends that pair's bass to the subwoofer). They are disabled outside an LFE
  layout (2.1/4.1/5.1) and while Direct Mode is on.
- ZxR: 600 Ohm reads the live `ACM 600 Ohm Gain` value on every output,
  profile and Direct change and is disabled unless Headphones is selected.
- ZxR: the DBpro's optical and RCA inputs are named and use PCM 3 and 6;
  they, and the optical-out controls, are hidden when the driver has no DBpro
  (it registers no DBpro PCMs without the daughterboard).
- ZxR: the mic monitor has its driver level slider (`Mic Monitor Playback
  Volume`, 0–100), usable while `Mic Monitor Playback Switch` is on.
- ZxR: Bass Redirect has Creative's `Subwoofer boost` (the driver's
  `Bass Redirect Sub Boost Switch`), shown only for layouts with a sub.
- ZxR: Speaker Setup has the `Speaker EQ` enable/bypass switch. It is not a
  "Fine-tuned for" preset picker: the Windows speaker-type curves are not in
  the extracted data.
- ZxR: the Headphones row shows the read-only `Headphone Jack` state
  (Plugged / Unplugged). It does not switch the output: Output Select is
  still manual, as on a default Windows install.
- ZxR: the Encoder page has a start/stop switch for the `zxr-ddl-bridge`
  user-space DDL/DTS bridge, with its live status. Nothing starts it
  automatically, and the page says so when the script is not installed.

## 0.25.0 (2026-12-04)

Pairs with
[SbAe9-Drv v0.14.0](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.14.0).
For driver 0.14.0: the EQ works with SBX off (AE-9 and AE-7), and the
AE-7 gets speaker setup, optical out, more DSP-mode rates and its
Microphone / Line-In choice. Older drivers work as before.

- **If your EQ is on and SBX is off, you will hear the EQ after updating to
  driver 0.14.** Until then it was silent with SBX off. The built-in Gaming
  and Movie profiles switch the EQ on, and so do profiles you saved with it
  on. Don't want it? Switch the EQ off on the Equalizer page.
- The Equalizer page follows the driver: with SBX off it draws the curve as
  active, with no notice, when the EQ is heard. Where it isn't heard (older
  drivers) the "SBX is off, so the EQ is bypassed" notice stays.
- Equalizer: no more "The EQ is off" notice; the switch at the top shows it.
- SBX Profile: no more "SBX is off" notice at the top. The effects still need
  SBX on.
- Scout Mode with SBX off: the page says that neither Scout's curve nor
  yours is heard.
- What U Hear: its text says the stream is as sent only with SBX **and** the
  EQ off.

AE-7 (experimental), with driver 0.14:

- Speaker Setup: bass redirect, crossover, subwoofer boost, and each
  speaker's level and distance. On the AE-7 the levels only cut (-12 to
  0 dB), and the sliders stop at 0 dB. Not tested on an AE-7 yet: the page
  says so.
- Optical out, its own output ("AE-7 Optical Out", 44.1-96 kHz). With driver
  0.14.0 there's no mirror on the AE-7: optical is quiet unless an app plays
  to it, and the page says so. It's silent while Direct Mode plays 44.1 or
  88.2 kHz, and the page says why. Not tested on an AE-7 yet: the page says
  so. (A mirror switch, when a driver has one, shows as on the AE-9.)
- "Optical out plays: Main output with effects (SBX / EQ)" works on the AE-7
  too, at 44.1 or 48 kHz. Not tested on an AE-7 yet.
- No encoder on the AE-7: Dolby / DTS isn't offered there, though the card
  now has an optical output (the Encoder page was already hidden).
- DSP mode (Direct Mode off) at 44.1, 48, 88.2 and 96 kHz, up from 48 only.
  With driver 0.13.x it stays at 48 kHz, as before.
- Recording: the card's Line-in / Mic-in jack takes a microphone or a line
  source; pick which. It can't switch while something records. Line-In is
  experimental: in the one test with a real source it recorded near-silence,
  and the page says so.
- `tools/fake_ae7.py --0.14` shows these on a fake AE-7.

## 0.24.1 (2026-11-30)

Pairs with
[SbAe9-Drv v0.13.1](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.13.1);
0.24.0 works with it too.

- AE-7: headphone profiles are no longer marked untested: a custom profile
  was loaded and heard on a real AE-7. Making your own (`ae9-hp-profile`) on
  a PC with only an AE-7 needs driver 0.13.1; 0.13.0's tool refuses there.
- Settings > Application > Notices: turn off Playback's "headphones plugged
  in, but it plays on Speakers" notice for good.
- `tools/fake_ae7.py` opens the app on a fake AE-7, to look at its pages
  without the card.

## 0.24.0 (2026-11-25)

The Sound Blaster AE-7, experimental: with driver 0.13.0's opt-in AE-7
support the app manages an AE-7 too, and leaves out what it doesn't have.
On an AE-9 nothing changes. Pairs with
[SbAe9-Drv v0.13.0](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.13.0)
(0.23.0 also works with
[v0.12.17](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.12.17)).
Thanks to [s3boun3t](https://github.com/s3boun3t) for testing on a real AE-7.

### Added
- The AE-7 (experimental), as driver 0.13.0 runs it:
  - its own rates: Direct Mode in stereo at 44.1 to 384 kHz (no 176.4),
    DSP mode at 48 kHz in stereo and 5.1, the mic at 44.1 / 48 / 96 kHz and
    What U Hear at 44.1 / 48 kHz; playback is 32-bit only;
  - a Headphone Gain picker (Low / Normal / High, with the headphone
    impedance ranges Windows gives);
  - plug indicators for its headphone and Line-in / Mic-in jacks;
  - Virtual 7.1 shown on and greyed: the AE-7 keeps it on; for headphones
    without it, turn SBX Surround off or use Direct Mode, as in Creative's
    software;
  - headphone profiles marked as not tested on the AE-7 yet;
  - left out: native DSD, the Encoder page, Line Out Virtualization,
    Speaker Setup (the page says the card has none), the AE-9's DAC filter
    notes and its "6 dB louder" warning.
- An AE-7 the driver doesn't run yet (experimental support off, or enabling
  not finished): the no-card screen says so and gives the command
  (`sudo ae9-ae7-enable`, or `ae9-ae7-enable --status`). An AE-7 parked by
  driver 0.13.0 (support off, card left with no driver because the kernel's
  own driver can hang the PC behind an ASMedia bridge) is shown as parked.
- Sample rate, quantum and encoder picks are kept per card. The AE-9's stay
  where they always were, so an existing settings file needs no change.
- `sbae9-sbc ctl status` gives the card's name and whether it has Direct
  Mode; the panel widget and the GNOME extension show the card's name and
  hide Direct / DSP on a card without it.

### Changed
- Cards are identified by the driver's "Card Model" control (0.13.0+), with
  the ALSA id, card names and PCI ids as the fallback for older drivers.
- The volume's dB scale comes from the card's own range (the AE-7's is
  -90 to 0 dB).
- Shared kit 0.3.13: the AE-7's profile and rates, and its detection when the driver
  doesn't run it (kernel, parked, unbound), worded the same in both apps.

## 0.23.0 (2026-11-21)

Room for more than one card: with two cards on the driver in the machine
(two AE-9s today; the AE-7 once the driver supports it), the card name at
the top left gets a drop-down to pick the one to manage, and pages now ask
the card's profile instead of assuming an AE-9. With one AE-9 nothing looks
different. Pairs with
[SbAe9-Drv v0.12.16](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.12.16),
which needs no app changes (it checks its DAC commands and safely refuses
cards other than the AE-9).

### Added
- Two Creative cards in one machine: the card name at the top left gets a
  drop-down arrow, and its menu picks the card to manage. The pick is
  remembered (by ALSA id, which stays put across boots), the panel widget's
  `sbae9-sbc ctl` follows it, and PipeWire's nodes are matched to that card
  only. With one card there's no arrow and nothing changes.
- A card-profile layer: pages ask the card's profile instead of assuming an
  AE-9. On a card without the AE-9's head unit, the volume, Headphones and
  mic texts drop the head unit wording; optical texts give the card's own
  top rate (96 kHz on the AE-7); a page can need a profile feature (Encoder:
  the plain AE-5 has none). On an AE-9 every text reads as before.

### Changed
- Groundwork for more cards (the AE-7 later): the app finds its card through
  the shared kit's board detection (kit 0.3.10) instead of assuming the ALSA id
  `AE9`. Only cards on the AE driver count, so an AE-5/AE-7 on the in-tree
  driver is left alone. The title, the no-card texts, notifications and the
  app's own PipeWire streams take the detected card's name. Nothing changes
  on an AE-9, or when no card is found.

## 0.22.1 (2026-11-20)

Native DSD switched off stays off after a reboot on driver 0.12.15, which
turns it on by default. If you switched it off with 0.22.0, switch it off
once more. Also GNOME 51 for the panel extension. Pairs with
[SbAe9-Drv v0.12.15](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.12.15).

### Fixed
- Native DSD switched off now stays off after a reboot on driver 0.12.15,
  which turns it on by default: the switch writes `pcm_dsd=0` to
  `/etc/modprobe.d/ae9-dsd.conf` instead of removing the file.

### Changed
- The Native DSD64 switch drops "(experimental)" and says it's on by default
  from driver 0.12.15 (off on 0.12.14).
- The GNOME panel extension supports GNOME 51.
- Tests cover driver 0.12.15's 21 module options.

## 0.22.0 (2026-11-20)

Native DSD64 for players that open the card directly, and Settings → Device
lists only the driver options that are still settings. Pairs with
[SbAe9-Drv v0.12.14](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.12.14)
(the native DSD switch needs it).

### Added
- Native DSD64 (driver 0.12.14+, experimental). Settings → Device has a
  "Native DSD64 (experimental)" switch for the driver's `pcm_dsd` option: it
  asks for your password and sets it now and for the next boot
  (`/etc/modprobe.d/ae9-dsd.conf`; off removes that file). It shows only on
  drivers that have the option.
- While a player such as MPD (`dop "no"`, device `hw:AE9,0`) plays native
  DSD, Playback shows "Running now: DSD64 (native) · 2.8224 MHz · stereo · via
  mpd" instead of an 88.2 kHz PCM stream. The DSD stream's "88200" no longer
  counts as a PCM rate anywhere (rate checks, DSP mode, optical).
- Turning Direct Mode off while native DSD plays asks first: it stops the
  DSD stream. Optical out lists "native DSD" as why it's silent.

### Changed
- A new bit depth waits while another app (an MPD playing DSD) holds the
  card, instead of reopening the PipeWire sink, which can't open it then.
- Settings → Device lists only the driver options that are still settings
  (`pcm_rates`, `pcm_bits`, `surround`). Driver 0.12.14 removes the old
  feature options (`surround_96k`, `surround_192k`, `dsp_96k`, `wuh_96k`,
  `pcm_176k4`, `dac_441`, `hp_live_upload` and more), which have been on for
  good since 0.12.11; the app already goes by the driver version there, so it
  works the same on 0.12.13 and 0.12.14.

## 0.21.4 (2026-11-18)

Sound Blaster Command steps aside while `ae9-reload` reloads the driver, and
What U Hear at 96 kHz goes by the driver version. Pairs with
[SbAe9-Drv v0.12.13](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.12.13).

### Added
- `ae9-reload` can reload a healthy card with Sound Blaster Command open
  (driver 0.12.13+). While its reload notice is up
  (`$XDG_RUNTIME_DIR/ae9-reload`, with a live PID), the app lets go of the
  card, shows "Reloading the AE-9 driver…" instead of an error, and opens the
  card again about a second after it's back. A notice left by a killed reload
  (dead PID) is ignored; an empty one counts for at most 2 minutes. Older
  drivers never write the notice, so nothing changes there.
- Shared kit 0.3.9: the notice rules now come from `sbae9kit.ae9`, the same
  code SbAe9-AudioMon uses.

### Changed
- What U Hear at 96 kHz goes by the driver's version on 0.12.11+, like the
  other rate features, not by its `wuh_96k` option (a later driver drops it).

## 0.21.3 (2026-11-17)

Ready for drivers that drop their old feature options: on driver 0.12.11+
the app goes by the driver's version. Pairs with
[SbAe9-Drv v0.12.12](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.12.12).

### Changed
- On driver 0.12.11+ the app takes 5.1 at 96 and 192 kHz, DSP mode at
  96 kHz, 176.4 kHz, 44.1 / 88.2 kHz and live headphone-profile upload from
  the driver's version instead of its module options (driver 0.12.12 drops
  many options; a later one drops these). Older drivers still read them.
- Settings → Device no longer lists `src_reclock` (gone in driver 0.12.12,
  always on). With no options listed it says "none".

## 0.21.2 (2026-11-16)

DSP mode plays at Direct Mode's level on driver 0.12.11, so the app warns
once to turn the volume down before the first switch; and setting changes
apply faster on 0.12.10+. Pairs with
[SbAe9-Drv v0.12.11](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.12.11).

### Added
- Driver 0.12.11 plays DSP mode (Direct Mode off) at Direct Mode's level;
  older drivers played it 6 dB low. The first switch to DSP mode on 0.12.11+
  asks first: "DSP mode is 6 dB louder than before (driver 0.12.11+), on the
  headphones too: lower the volume before switching." The keyboard shortcut
  can't ask, so its notification says it once. The Direct Mode info button
  notes the matched level.

### Changed
- "Applying changes…" is quicker on driver 0.12.10+: a change that
  rebuilds the card's stream (sample rate, Direct Mode, speakers, stereo /
  5.1, bit depths) waits at least 2 s instead of 4-5 s. One at a time and
  the latest pick per setting, as before. 0.12.10 fixed the stale reads
  behind the card wearing down under rapid switching; older drivers keep the
  longer wait, and the input sample rates (a PipeWire restart) keep theirs.

## 0.21.1 (2026-11-15)

Headphone profiles load while audio plays on driver 0.12.10, and the app
says so. Pairs with
[SbAe9-Drv v0.12.10](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.12.10).

### Changed
- Headphone Profile: with driver 0.12.10 (its hp_live_upload option, on by
  default) a curve loads while audio plays, as on Windows. The tip says so,
  and the "loads only after you switch the encoder off" notes (Playback and
  Encoder pages) go away. Older drivers keep the old wording.

## 0.21.0 (2026-11-14)

The "stopped answering" screen shows the moment the card stops, by
following driver 0.12.9's Card Answering control, and gives the driver's
`ae9-reload` as the one command to run. Pairs with
[SbAe9-Drv v0.12.9](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.12.9).

### Changed
- Driver 0.12.9's "Card Answering": the "stopped answering" screen shows the
  moment the card stops (or drops off the bus), without waiting for a change
  that fails, and also for a card already stopped when the app opens it.
  Older drivers keep the 0.20.0 behaviour (the first failed change).
- The "stopped answering" screen gives driver 0.12.9's `ae9-reload` as the
  one command to run when it's installed (it stops what holds the card,
  reloads the driver and starts everything again); the commands by hand
  stay for older drivers.

## 0.20.0 (2026-11-14)

A "no card" screen like Sound Blaster Command on Windows, for a missing card
and for a card that stopped answering (with a reload that works while the
window is open), and a note when DSP mode waits for a 48 kHz stream. Pairs
with [SbAe9-Drv v0.12.8](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.12.8).

### Changed
- No card, no pages: while the AE-9 is missing, the window shows a "Please
  connect a Sound Blaster AE-9." screen (as Sound Blaster Command on Windows)
  with only My Devices and Settings in the sidebar, and a strip at the bottom
  saying why: the card can't be detected, or the driver isn't loaded. The
  pages come back, on the page you were on, as soon as the card appears.
- A card that stopped answering (driver 0.12.8: every change fails with
  "No such device" until the driver is reloaded) gets the same screen, with
  the full reload sequence (PipeWire and the card's services stopped first,
  or modprobe -r says the driver is in use) and a Copy button. The app lets
  go of the card's devices itself, and opens it again only once the driver
  has gone away and come back (or on "Try again"). `sbae9-sbc ctl` and the
  phantom power switch say the card stopped answering too.
- Direct Mode switched off while a 44.1 kHz (or 88.2, 96 without dsp_96k…)
  stream plays: the driver keeps that stream direct and starts DSP mode with
  the next 48 kHz stream, so the effects seemed not to work. A note now says
  so, with a "Use 48 kHz" button (sets the sample rate to 48 kHz).

## 0.19.0 (2026-11-12)

The card's own mic monitor (no delay) together with Voice Clarity, a monitor
warm-up that works after a Direct Mode switch or driver reload, and +30 dB
Mic Gain when the driver offers it. Pairs with
[SbAe9-Drv v0.12.7](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.12.7).

### Added

- Recording > Microphone and Mixer: Mic Gain offers +30 dB when the driver
  does (0.12.7's opt-in `mic_boost_30`); otherwise 0 / +10 / +20 dB as before.

### Changed

- Recording > Microphone: with driver 0.12.7, which fixes the card's mic
  monitor breaking Voice Clarity recordings, "Monitor" stays the card's own
  monitor (no delay) with Voice Clarity on too, and turning Voice Clarity on
  no longer asks. Older drivers keep the software Listen while Voice Clarity
  is in use, as since 0.17.1.

### Fixed

- Recording > Microphone: the card's Monitor stayed silent until something
  played, after a driver reload, a wake or a Direct Mode switch. Its
  warm-up (4 s of silence to the AE-9) only ran when no DSP-mode playback
  had happened since boot; it now runs unless one has happened since the
  DSP last loaded and Direct Mode was last switched on.
- Playback > Headphones: with the driver built from source (no
  `ae9-hp-profile` command), "Make custom profile…" was greyed out and
  blamed the driver version. It now stays clickable and says how to
  install the command (packages include it; from source:
  `sudo install -m755 scripts/ae9-hp-profile /usr/local/bin/`, or
  `scripts/dkms-install.sh` from driver 0.12.7 on).

## 0.18.0 (2026-11-10)

A hint when headphones are plugged in but the card plays on speakers, and
fixes for PipeWire 1.0 / WirePlumber 0.4 (Ubuntu 24.04, Mint 22). Pairs with
[SbAe9-Drv v0.12.4](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.12.4).

### Added

- Playback: a hint when headphones are plugged into the head unit's 3.5 mm
  jack but the card plays on Speakers ("Use Headphones" / "Not now", which
  lasts until the next plug-in). The Headphones row says "3.5 mm jack:
  plugged in" / "nothing plugged in", since the 1/4" jack doesn't report
  plugs, and its tip says to check Output when the headphones are silent.

### Fixed

- PipeWire 1.0 / WirePlumber 0.4 (Ubuntu 24.04, Mint 22):
  - Encoder (AC-3 / DTS): optical was silent there. The capture now always
    reaches ffmpeg as raw samples (`pw-record --raw` only where it exists).
  - Level meters stayed at the bottom: same `--raw` check.
  - Mic and What U Hear sample rates did nothing on WirePlumber 0.4 (it reads
    only Lua rules): each rule now also gets a Lua twin in
    `~/.config/wireplumber/main.lua.d/`, removed with it on Automatic.
  - "Optical out plays: main output with effects": WirePlumber 0.4 ignores
    node.dont-fallback, so there its streams also never reconnect, and can't
    end up on the mic or the analog output.

## 0.17.2 (2026-11-09)

A quicker way to reset the card's power for Voice Clarity. Pairs with
[SbAe9-Drv v0.12.4](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.12.4).

### Changed

- Recording > Voice Clarity: where the app says the card needs a power-off,
  it also gives the quicker way: a 25 s suspend (`sudo rtcwake -m mem -s 25`)
  cuts the card's power too (driver 0.12.4's tip).

## 0.17.1 (2026-11-09)

Voice Clarity never uses the card's mic monitor. Pairs with
[SbAe9-Drv v0.12.3](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.12.3).

### Changed

- Recording > Microphone: while Voice Clarity is in use (its switch, an
  effect, Mic EQ or a voice on), "Monitor" is the software Listen (through
  PipeWire, with a short delay) and the app never turns the card's own mic
  monitor on. Once the card's monitor has been on since the PC started, a
  Voice Clarity recording comes out broken (one side low, the other empty)
  until the PC is fully powered off. With Voice Clarity off, the card's
  monitor (no delay) as before.
- Turning Voice Clarity on while the card's monitor is on asks first, then
  moves to Listen.

### Added

- Recording > Voice Clarity: a notice when driver 0.12.3's "Mic Monitor
  Used Since Power-up" says the card's monitor was used since the PC
  started, while Voice Clarity is in use. Older drivers don't have it: no
  notice.

## 0.17.0 (2026-11-09)

Voice Clarity and Voice Morph, the card's own mic monitor, headphone
virtualization, your own headphone profiles, and one "Optical out plays"
choice with a new "main output with effects". Pairs with
[SbAe9-Drv v0.12.2](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.12.2);
kit 0.3.8.

### Added

- Playback > Digital: one "Optical out plays" choice instead of the mirror
  switch: its own output, the mirror of the main output (bit-exact, no
  effects), the main output with effects (SBX / EQ), or the encoder. Each
  turns the others off. "With effects" is new: the card's mix (What U Hear)
  looped to AE-9 Optical Out on the PC, as Windows' "Play Stereo Mix to
  Digital Output" does. It runs only while the main output plays, so a
  picked headphone profile still loads once playback stops; in the 5.1
  stream it's a stereo downmix. About 20-45 ms behind the speakers. Needs
  driver 0.12.1's What U Hear and optical output in PipeWire. Also
  `sbae9-sbc ctl optical own|mirror|fx|ac3|dts`.
- Recording > Voice Clarity (driver 0.12.2), in Creative's layout: the
  Voice Clarity switch with Acoustic Echo Cancellation, Noise Reduction,
  Smart Volume and Mic EQ (the driver's presets), and Voice Morph (18
  voices) with a Test button that records 5 s and plays it back.
- Recording > Microphone: with driver 0.12.2 and Direct Mode off, "Monitor"
  is the card's own mic monitor, mixed in the DSP with no delay. The first
  time since boot, the app plays 4 s of silence to the AE-9 to set up the
  DSP's output path it needs. In Direct Mode, "Listen" (through PipeWire)
  as before.
- Playback > Headphones (driver 0.12.2): "Headphone virtualization (Virtual
  7.1)" and "Apply headphone virtualization to Line Out" (asks first: it
  plays at the headphone volume, and mutes the headphone jack). Direct Mode
  off only.
- Headphone Profile: empty custom slots are left out of the list, and a
  profile whose file is missing is greyed ("file missing"). "Make custom
  profile…" builds one from AutoEQ's published measurements with the
  driver's `ae9-hp-profile` (installing asks for your password), and
  reloads it if that slot was already picked.
- Headphone Profile and the Encoder page note that while the encoder runs,
  a new headphone profile loads only once it's switched off.
- Panel widget (KDE): the card icon is drawn by the widget: a chip in DSP
  mode, a bitstream in Direct Mode; green when idle, yellow while playing,
  red while recording. Phantom power on is a red dot (the whole card used
  to turn red). `ctl status` reports "playing" and "recording".

## 0.16.1 (2026-11-08)

Fixes the Encoder from 0.16.0, which sent noise. Pairs with
[SbAe9-Drv v0.12.1](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.12.1);
kit 0.3.8.

### Fixed

- The encoder sent noise: pw-record writes a Sun AU stream to a pipe (a
  header, then big-endian samples), and ffmpeg read it as raw little-endian
  PCM. ffmpeg now reads it as AU. Checked on the card: six tones through
  What U Hear 5.1, AC-3 and S/PDIF framing decode back each in its own
  channel, level-exact; stereo the same.
- Switching the card between the stereo and 5.1 stream while the encoder
  ran left the new profile without "AE-9 Optical Out" (the encoder held
  the optical output while PipeWire built it). The app now pauses the
  encoder for its own switches (Encoder page, Speakers' stream).
- After a switch between the stereo and 5.1 stream, PipeWire could make
  another card the default output (HDMI, say). The app puts the AE-9 back
  when it was the default before.

## 0.16.0 (2026-11-08)

The Encoder page (AC-3, or experimental DTS, to a receiver over optical, in
5.1 from driver 0.12.1's 6-channel What U Hear) and driver 0.12.1's optical
mirror switch on Playback > Digital. Pairs with
[SbAe9-Drv v0.12.1](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.12.1);
kit 0.3.8.

Thanks to Kaiba, DarkNikGr and HandsomeHans, whose reports, dumps, tests and
code shaped the driver's 0.12.1 and this release with it.

### Added

- An Encoder page (left panel, as in Creative's app): No Encoder, an AC-3
  encoder (Dolby Digital compatible, 640 kbps) or a DTS encoder
  (experimental), for surround to a receiver over one optical cable. Like
  Windows, the encoding runs on the PC: the card's own mix (What U Hear) is
  encoded by your installed ffmpeg and played to the optical output with
  the non-audio flag. It runs as the user service `sbae9-sbc-encoder`
  (install.sh installs it), so it keeps going with the app closed and
  starts again at login. Also `sbae9-sbc ctl encoder off|ac3|dts`. Needs
  driver 0.12.0 and ffmpeg. 5.1 comes from driver 0.12.1's 6-channel What U
  Hear, on the card's 5.1 stream with the inputs on (the page has a button
  to switch to it); on a stereo stream it sends 2.0. Switching the card's
  stream while it runs moves the encoder to the new source.
- Playback: the main output shows the desktop's short name when the
  driver's optional naming config gives it one ("AE-9 Analog Out" from
  driver 0.12.1, next to "AE-9 Optical Out"), else "Sound Blaster AE-9".
- Playback > Digital: driver 0.12.1's "Mirror the main output when nothing
  plays to Optical Out" switch (off by default there: optical plays only
  what apps send to AE-9 Optical Out). The page's text follows it.

### Fixed

- The encoder service restarts after a crash: it used to exit as if asked
  to stop, so systemd left it off.
- The What U Hear rate pick names the 6-channel source too (driver
  0.12.1), as the driver's own rules do, rather than by a name prefix.
- The "copy config/ae9-*.conf" hints are for driver 0.10.x only; newer
  drivers add those inputs themselves.
- The level meter, the mic monitor and the encoder name their PipeWire
  streams properly ("AE-9 level meter", "AE-9 mic monitor"): PipeWire
  doesn't take single quotes, so the names came out cut ("'AE-9").

## 0.15.0 (2026-11-08)

The separate optical output on Playback > Digital, and the main output is
never taken for the optical one. Pairs with
[SbAe9-Drv v0.12.0](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.12.0).

### Added

- Playback > Digital: driver 0.12.0's separate optical output, "AE-9 Optical
  Out", with Set Default, what it plays (its own stream, or the mirror of
  the main output), and its passthrough state (AC-3 / DTS, set by the
  driver's `ae9-optical-passthrough`) with a "Back to PCM" button for a
  flag left on. Shown when the driver has the device, whatever its
  version says.

### Fixed

- The main output is never the optical one: with driver 0.12.0's optical
  sink, the app took whichever AE-9 output PipeWire listed first. Kit 0.3.8.

## 0.14.0 (2026-11-08)

The seven DAC filters under Creative's names, optical in / What U Hear /
rear RCA as the driver's own sources with a What U Hear rate picker, and a
level meter for the rear RCA input. Pairs with
[SbAe9-Drv v0.11.0](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.11.0).

### Added

- Recording > Other Input: the head unit rear RCA input has a live level
  meter, the same as the mic's. It runs while that tab is on screen and
  the input is set up in PipeWire.
- DAC Filter lists driver 0.11.0's seven filters under Creative's names
  (Apodizing Fast Roll Off, the Windows default, through Brick Wall), with
  what each one does in its info box. Older drivers keep Default / Fast /
  Slow. Thanks, DarkNikGr (PR #1).

### Changed

- Driver 0.11.0 adds optical in, What U Hear and the rear RCA input itself
  (its card profile). Optical in records silence without a signal there. Other Input stops asking you to copy their configs on 0.11.0,
  and says so when an old copied config makes an input show up twice.
  What U Hear's rate picker works on the driver's own source too: Automatic
  (follows PipeWire) or a fixed 48 / 96 kHz, set by a WirePlumber rule
  (`92-sbae9-sbc-what-u-hear.conf`), as for the mic.
- The Headphone Profile tip: from driver 0.11.0, a curve loads once
  nothing is playing.

## 0.13.0 (2026-11-07)

Panel widgets for KDE Plasma and GNOME with keyboard shortcuts, the head
unit's rear RCA input, and a subwoofer boost switch. Pairs with
[SbAe9-Drv v0.10.1](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.10.1).

### Added

- A KDE Plasma 6 panel widget, "Sound Blaster AE-9" (install.sh installs
  it): Direct Mode / DSP, SBX (two stages, as in the app: DSP first), sample
  rate, bit depth, PipeWire quantum with the latency, and phantom power
  (48V, after a warning). It runs the new `sbae9-sbc ctl`, so it follows
  the app's rules (rate cap per mode, the quantum high rates need).
- The KDE widget's settings: which sample rates and quantum values its
  lists show (any quantum from 8 to 8192), and an optional quick preset
  button (a rate and a quantum at once), as the pw widget has.
- KDE global shortcuts, no keys by default: Toggle Direct Mode / DSP,
  Toggle Speakers / Headphones and Toggle SBX (System Settings > Keyboard >
  Shortcuts > Sound Blaster Command; the widget's settings link there). Each
  shows a short notification. They're also in the app's launcher menu.
- The same as a GNOME Shell extension (GNOME 45-50), "Sound Blaster AE-9"
  in the top bar; install.sh installs it where GNOME is installed. Its
  preferences (Extensions app) have the same rate and quantum lists and
  quick preset, and three keyboard shortcuts (no keys by default) that show
  what changed in GNOME's on-screen popup.
- `sbae9-sbc ctl`: status as JSON and the same changes from the command
  line (`sbae9-sbc ctl --help`), with `toggle` and `--notify` for shortcuts.
- Recording > Other Input: the head unit's rear RCA jacks ("Head unit rear
  RCA", Creative's Aux), driver 0.10.1+. Records alongside the mic as its own
  device, with Set Default; it needs the driver's `config/ae9-rear-rca-in.conf`
  in PipeWire's config folder. No level control yet (the driver doesn't have
  one yet).
- A quantum pick is kept across rate changes, but never below what a high
  rate needs (1024 at 176.4/192 kHz, 2048 at 384 kHz).

### Changed

- Headphone profiles are also found in `/lib/firmware/updates/creative-ae9/hp`
  and `/usr/lib/firmware/updates/...` (Arch installs there, since another
  file clashes with linux-firmware's AE-5/AE-7 one). Thanks, Kaiba.
- The Headphone Profile tip says how driver 0.10.1 loads curves: a moment
  after you stop on one, and if loading fails that profile's EQ stays off.
- Settings written by the widget are read back by an open app.
- The bottom bar's mode switch reads Direct Mode / DSP (Direct on the
  left), the order you switch things on, as in the panel widgets.
- Speaker Setup: Sub Gain is now a "Subwoofer boost" on/off box. It was
  never a dB level: Creative's setting is an on/off subwoofer boost. Uses
  the driver's "Bass Redirect Sub Boost Switch" (0.10.1+); on driver 0.10.0
  it writes the old gain control (0 off, 6 on).

## 0.12.0 (2026-11-07)

Speaker Setup and headphone profiles. Pairs with
[SbAe9-Drv v0.10.0](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.10.0).

### Added

- Playback → Speaker Setup tab (driver 0.10.0+; older drivers show a
  note): Bass Redirect with a Speaker Type
  picker as on Windows (Tower 80 Hz, Desktop 120 Hz, or a custom crossover
  from 50 to 200 Hz) and Sub Gain, and Speaker Calibration: a level
  (-12 to +12 dB) and a distance (0 to 500 cm, a delay of about 0.29 ms
  per 10 cm) for each speaker in the Speaker Config. Works with Direct
  Mode off; in Direct Mode it's greyed out with a button to turn it off.
- Headphone Profile under Headphones (driver 0.10.0+): Creative's EQ
  correction for 32 headphone models, read from the driver. It acts with
  Direct Mode off, on Headphones, at 48 kHz, and says when it's resting.
  Greyed out, with how to install them, when Creative's curves are missing
  (`ae9-get-firmware`).
- A DSP / Direct Mode switch in the bottom bar, next to the
  headphones / speakers one and styled the same.

### Changed

- The stream picker on Playback reads "Stereo Stream" / "5.1 Stream".

## 0.11.2 (2026-11-06)

Voice-chat node fix. Pairs with
[SbAe9-Drv v0.9.8](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.9.8).

### Fixed

- With the driver's optional WebRTC voice config installed, the app took
  its "AE-9 Voice Chat Playback" and "AE-9 Voice (WebRTC)" nodes for the
  card's own output and mic (rates, Set Default, volume and the mic rate
  went to the wrong node). Virtual nodes named after the card are skipped
  now (kit 0.3.5).

## 0.11.1 (2026-11-06)

176.4 kHz. Pairs with
[SbAe9-Drv v0.9.7](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.9.7).

### Added

- 176.4 kHz in the sample-rate picker (driver 0.9.7+, `pcm_176k4=Y`), with
  the same rules as 44.1/88.2: stereo in Direct Mode only. On the 5.1
  stream it plays at 192 kHz, with Direct Mode off at 96 kHz (48 without
  `dsp_96k`), and it comes back in stereo / Direct Mode. It gets the bigger
  buffer 192 kHz uses, and PipeWire's allowed rates list it.
- Settings → Device lists the driver's new `pcm_176k4` and `src_reclock`
  options (and `wuh_96k`) read-only. The playback rates line comes from the
  driver's options now.

## 0.11.0 (2026-11-06)

Phantom power from the app, and What U Hear at 96 kHz. Pairs with
[SbAe9-Drv v0.9.5](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.9.5).
Older drivers still work: phantom power shows as an indicator (or not at
all) and What U Hear stays at 48 kHz.

### Added

- Phantom power (48 V on the head unit's XLR/TRS jack) on Recording →
  Microphone. With a driver that can switch it, a "Phantom Power 48V"
  button that lights red when on; with one that only reports it, its state
  ("On/Off — switched by the head unit's button"); hidden on older drivers.
  It always shows the live state and follows the head unit's own button.
  Needs SbAe9-Drv v0.9.5 ("Head Unit Phantom Power").
- Turning it on asks first: a warning that 48 V can damage some equipment
  (ribbon mics, some line-level sources), Cancel or Turn on. Settings →
  Device can switch that to "Two clicks turn on, one turns off": the first
  click arms the button (blinking red outline, "Click again to turn on",
  3 s), the second turns it on. Turning off is always one click.
- If the card just started and refuses 48 V for a few seconds, or the head
  unit hasn't reported in yet, the app says so under the button.
- What U Hear's sample rate on Recording → Other Input: 48 or 96 kHz (96
  kHz with driver 0.9.5+, `wuh_96k`). It sets `audio.rate` in your copy of
  the driver's `ae9-what-u-hear.conf` and restarts PipeWire (asks first).

### Changed

- The app never turns phantom power on by itself: it isn't saved in
  settings or profiles, and Settings → Device's control table shows it
  greyed out. Read-only driver controls there are greyed out too.

## 0.10.0 (2026-11-06)

Every rate the card plays, CD rates included. Pairs with
[SbAe9-Drv v0.9.4](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.9.4):
44.1 and 88.2 kHz as is, 5.1 at 192 kHz, and 96 kHz with SBX on. Older
drivers still work, with the shorter rate lists they had.

### Added

- 44.1 and 88.2 kHz in the sample-rate picker, for CD-family music played as
  is (driver 0.9.4+, `pcm_rates=2`). Stereo in Direct Mode only: on the 5.1
  stream they're greyed out, and a 44.1/88.2 pick plays at 48/96 kHz there.
- 5.1 at 192 kHz (driver 0.9.4+, `surround_192k=1`). Only 384 kHz is stereo
  only now.
- 96 kHz with Direct Mode off, stereo and 5.1, SBX on or off (driver 0.9.4+,
  `dsp_96k=Y`). Other picks move to 48 or 96 kHz in DSP mode (44.1 -> 48,
  88.2/192/384 -> 96) and come back with Direct Mode on.
- Settings → Device lists the driver's rate options (`pcm_rates`,
  `dac_441`, `surround_192k`, `dsp_96k`, ...) read-only, and the 5.1 and
  DSP-mode rates.

### Changed

- "Follow the file" (Auto) lets PipeWire open the card at 44.1 and 88.2 kHz
  too. A rates file written by an older version is brought up to date at
  start.
- Direct Mode's ⓘ drops the "pause and play" hint on driver 0.9.4+: the
  driver restarts a playing stream itself now.
- README: the head unit's plug indicators, the auto switch and the "Mic
  Gain" name now name their driver,
  [SbAe9-Drv v0.9.3](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.9.3),
  which shipped them with the exact names the app already uses.

## 0.9.1 (2026-11-06)

Easier on the eyes. Captions say what's happening, not where every jack is:
hover for the details. Same drivers as 0.9.0.

### Changed

- Shorter captions, easier on the eyes: they show the state, and the
  details moved into tooltips (hover) and the ⓘ buttons. Headphones just
  says "Plugged In" / "Unplugged"; speakers say "5.1 Surround ·
  6-ch stream" (hover for which of the card's outputs that uses); the
  Recording page says "Microphone", "3.5 mm mic: plugged in" and "Hear the
  mic live". Without the driver's naming config the mic is called "AE-9
  Head Unit Mic / Aux" instead of PipeWire's long "CA0132 Sound Core3D
  [...] Analog Stereo".

## 0.9.0 (2026-11-06)

Under the hood and on the labels. Sound Blaster Command and SbAe9-AudioMon
now stand on one shared base, every jack is called by where it actually is,
and the mic gain gets its real name. Works with
[SbAe9-Drv v0.9.2](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.9.2)
and older; the head unit's plug detection and the "Mic Gain" control name
arrive with the next driver, and until then the app uses what's there.

### Changed

- `install.sh` installs a copy of the app (`~/.local/share/sbae9-sbc`)
  instead of pointing the menu at the project folder, the same way
  SbAe9-AudioMon installs. The menu app is the last build you installed,
  never something half-edited; re-run `./install.sh` to update it.
- Built on **SbAe9-Kit** now, the base it shares with SbAe9-AudioMon: the
  palettes, Glass, UI scale / XWayland handling, frameless window parts,
  AE-9 detection, the ALSA binding and the icon tool live there, vendored
  into `sbae9kit/`. Nothing you'd notice: the screenshots come out
  pixel-identical. The icon tool moved to SbAe9-Kit, and the tests use the
  kit's shared fake AE-9 mixer and snapshots.
- Jacks are named the same way everywhere, after where they are. On the
  head unit: the XLR/TRS jack, the 3.5 mm mic jack, and the 3.5 mm and 1/4"
  headphone jacks. On the card: the RCA out, the 3.5 mm Rear out, the
  3.5 mm C/Sub out, and Optical out and in. So the speaker captions say
  "RCA out, 3.5 mm C/Sub out, 3.5 mm Rear out", Recording shows "Head unit
  3.5 mm mic jack: plugged in" (it's the mic jack, not a line-in), and the
  auto switch says it's the head unit's 3.5 mm headphone jack that reports
  plugs (the 1/4" doesn't).
- **XLR Gain is now "Mic Gain"** (Recording and Mixer): it boosts both of the
  head unit's mic jacks, the XLR/TRS and the 3.5 mm (they share one input;
  tested at +20 dB on both). It follows the driver's new "Mic Gain Capture
  Volume" control, and released drivers' "XLR Gain" control still works.
- The head unit's plug indicators use the driver's new control names
  ("Head Unit 3.5mm Phones Plugged", "Head Unit 3.5mm Mic Plugged"); the
  test builds' old names still work.

### Fixed

- Reopening the app (for a new UI scale or Glass) could close the window
  even when the new copy failed to start; it now stays open in that case.
- Albino: the EQ curve's points had white rings that disappeared on the
  light graph; they're coral there now (dark palettes keep white).

## 0.8.1 (2026-11-06)

GNOME polish. Two small things that only showed up off KDE. Same drivers
as 0.8.0.

### Fixed

- Through XWayland (Glass on, or a UI scale other than 100%) the window now
  calls itself `sbae9-sbc`, so docks match it to the menu entry and show
  the right icon (it said `-c`, which GNOME's dash couldn't place).
- Settings → Device → "Open alsamixer" also finds GNOME's terminals (Ptyxis
  on Fedora 41+, Console) and a few others, and says what to run if there's
  no terminal at all instead of doing nothing.

## 0.8.0 (2026-11-06)

Looks round. A new icon, and Glass: frosted see-through backgrounds on any
palette, with KDE blurring whatever's behind. Plus the app is ready for the
head unit's plug detection, which lands with the next driver. Works with
[SbAe9-Drv v0.9.2](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.9.2)
and older; anything a driver doesn't have stays hidden.

### Added

- **Glass** (Settings → Application): the window's backgrounds go
  see-through on whichever palette you're using, with an Opacity slider
  from 95% down to 30% that works live. Text, dials, sliders and the EQ
  curve stay solid. On KDE what's behind gets properly frosted: with Glass
  on, the app runs through XWayland, where KDE's blur works for it.
  Elsewhere it's clear glass.
  Switching Glass on or off reopens the window (a second).
- **New app icon**: a neon mixer tile in purple and orange, for the menu,
  taskbar and the window itself, in every size from 16 to 512 px. Re-run
  `./install.sh` to pick it up. (`tools/make_icons.py` rebuilds the sizes
  from the artwork.)
- **Auto switch on headphone plug** (Playback, under Headphones): plug
  headphones into the head unit's 3.5 mm jack and the card switches to them,
  unplug and it's back to speakers. Off unless you turn it on. Only the
  3.5 mm jack is reported, so the 6.3 mm one can't do this. Shows up with
  the next driver release (after v0.9.2).
- Plugged-in indicators: Playback shows whether something's in the head
  unit's 3.5 mm headphone jack, Recording whether the 3.5 mm line-in is in
  use. They follow the plugs live. Hidden on drivers that don't report them.

## 0.7.0 (2026-11-06)

More stuff, more tabs. Playback, Recording and Settings now have tabs across
the top like on Windows, so new things have somewhere to live instead of
piling up on one page. The app remembers which tab you were on. Goes with
[SbAe9-Drv v0.9.1](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.9.1):
What U Hear needs v0.9.0 or newer, recording at 96 kHz / 32-bit v0.9.1.
Older drivers still work; the new bits just stay hidden or greyed out.

### Added

- **Playback → Digital**: Optical Out moved here, with what the optical jack
  is getting right now (e.g. "96 kHz · 24-bit · stereo").
- **Recording → Other Input**: Optical In and **What U Hear** (records
  whatever the card plays, for streaming or capturing; needs driver v0.9.0
  or newer and its `ae9-what-u-hear.conf`). Each has its own Set Default,
  or tells you how to set it up.
- **Settings → Application / Device**: looks and start-up on one tab, the
  card's info, reset and every hardware control on the other.
- **Start Sound Blaster Command when you log in** (Settings → Application).
- **Mic sample rate and bit depth** (Recording → Microphone → Quality):
  Automatic, 48 or 96 kHz, plus what it's recording at right now. 96 kHz
  needs driver v0.9.1 or newer; older drivers offer 48 only.
  Changing the rate restarts WirePlumber, so audio on every device drops for
  a moment; the app asks first. Bit depth is 24-bit, or 24 / 32-bit (as
  Windows) with driver 0.9.1 or newer, from the next recording. 32-bit is
  full 32-bit samples from the card's DSP; it sounds the same as 24-bit,
  but it's there if your workflow wants it.
- The Recording page uses the input's desktop name ("AE-9 Mic / Line In"
  with the driver's naming rule), and says the XLR / TRS jack and the head
  unit's 3.5 mm line-in share it.

### Changed

- All three start-up options (start at login, re-apply the SBX profile,
  reload the last sample rate) are off until you turn them on. Out of the
  box the app changes nothing at start; it just shows what's running.
  Already turned one on? It stays on.

### Fixed

- **Dropdowns at a UI scale other than 100%** opened way off to the side of
  their box on Wayland (a Qt bug with scaled popups). A scaled app now runs
  through XWayland, where the lists drop right where they should; at 100%
  it stays native Wayland. A `QT_QPA_PLATFORM` you set yourself still wins.
- The mic level meter kept running while you weren't looking at it; it now
  only runs on the Microphone tab.

## 0.6.0 (2026-11-05)

Optical has entered the chat. Needs
[SbAe9-Drv v0.8.0](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.8.0) or
newer; on older drivers none of this shows up.

### Added

- **Optical Out** (Playback): a switch for the card's optical (S/PDIF)
  output, which plays whatever the main output plays. It's picky: stereo,
  24-bit, up to 192 kHz. Run 32-bit, 384 kHz or 5.1 and it goes quiet, so
  the app tells you so in red instead of leaving you wondering. No SBX or
  EQ on it, and the volume knob doesn't touch it; your receiver does the
  volume.
- **Optical In** (Recording): if PipeWire lists the AE-9's optical input
  (the driver's `ae9-optical-in.conf`), it shows up with its own Set
  Default, and the app tells you how to set it up if it isn't there yet.
  It records alongside the XLR mic, and the app never mixes the two up.

### Fixed

- The test suite could fail now and then: each test's app kept running in
  the background and fiddled with the next test's sample rate. Tests clean
  up after themselves now. (Tests only; the app itself was fine.)

## 0.5.0 (2026-11-05)

Catching up with [SbAe9-Drv v0.7.0](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.7.0),
which slayed the dragons: 5.1 at 96 kHz plays clean now, so the app treats
it like any other rate. Plus a few comfort things: shrink the whole app
down, lose the window frame, and decide whether your last rate comes back
when the app starts. Older drivers still work, same as before.

### Added

- **UI scale** (Settings → Appearance): a slider from 70% to 150% that
  shrinks or grows the whole app, dials, text and all, so it sits nicely in
  a smaller window. Hit Apply and the window pops back up at the new size
  in about a second. `--scale 80` tries a size for one launch without
  saving it.
- **No more window frame.** The app wears its own title bar now: grab the
  AE-9 header to move it, double-click it to maximize, drag any edge to
  resize, and there's a little minimize and close up in the corner (close
  goes red, so you know). Like the frame back? Settings → Appearance, one
  checkbox.
- **"Reload the last sample rate when the app starts"** (Settings → App).
  On (as before): your last pick comes back at launch. Off: the app opens,
  shows whatever PipeWire is running and touches nothing until you pick a
  rate. Your last pick is still remembered for when you turn it back on.
- A test suite (`python3 -m unittest discover -s tests`): ~70 tests, a few
  seconds, no card needed. It runs against a fake AE-9 and a fake PipeWire,
  so it never touches your card, your PipeWire or your settings.
- `tools/screenshots.py` regenerates the README screenshots in any palette.

### Changed

- **5.1 at 96 kHz, for real** (driver v0.7.0 or newer, with its
  `surround_96k` option on, which is the default): the picker offers a plain
  "96 kHz" on a 5.1 stream, it comes back at start like any other pick, and
  a higher pick (192 / 384 kHz) lands on 96 kHz in 5.1 instead of dropping
  to 48. DSP mode still runs at 48 kHz. On older drivers it stays the
  "here be dragons" option it was.
- README screenshots redone in the Helix palette, on a 5.1 setup.

### Fixed

- Playback: a long speaker description (5.1) could push the bit-depth box
  off the edge of the window. It wraps now.
- Recording: the Listen switch had no gap before its text.

## 0.4.1 (2026-11-04)

The driver caught up. [SbAe9-Drv v0.6.8](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.6.8)
is out, and it's the one 0.4.0 was waiting for: 48–384 kHz out of the box,
the "PCM Bit Depth" control (so the 24 / 32-bit picker finally does
something), 5.1 locked to a sane 48 kHz with the `surround_96k` dragons
behind a door, and the EQ presets in a sensible order. Get v0.6.8 or newer
for all of that; older drivers still work, just with less to pick from.

### Changed

- "Applying changes…" gives the card one more second per change: 5 s after
  Direct Mode or a stereo / 5.1 switch, 4 s after speakers, rate or bit
  depth (11 s at most). The card asked nicely.
- EQ presets: the list follows the driver, so with v0.6.8 it's music A-Z
  with the game presets (Project CARS, Racing, Rocket League, RPG) under
  their own "Games" heading at the bottom, like on Windows. Older drivers
  keep their old order. Presets are kept by name, so nothing gets mixed up
  when the order changes.
- README: which features need v0.6.8 (rate picker in full, bit depth,
  preset order).
- README: Helvum gets a mention as a handy companion for seeing where your
  audio actually goes.

## 0.4.0 (2026-11-04)

The "slow down, cowboy" release. Sample rate and bit depth get a proper
picker, and the app now gives the card a moment to breathe between big
changes, because tonight's testing showed it really, really wants one.

Works with [SbAe9-Drv v0.6.7](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.6.7).
The bit-depth picker and the experimental 5.1 at 96 kHz light up with the
next driver release (it adds the "PCM Bit Depth" control and the
`surround_96k` option); until then the depth shows greyed out.

### Added

- **Sample rate + bit depth picker** (Playback → Audio Quality): Automatic,
  48, 96, 192 or 384 kHz, and 24- or 32-bit. Picking a depth reopens the card
  so it kicks in right away. On older drivers the depth shows what the
  driver's `pcm_bits` option is set to, greyed out.
- **"Applying changes…"**, like Creative's own app. Direct Mode, speaker
  layout, stereo / 5.1 stream, sample rate and bit depth now go one at a
  time, each with a few seconds to settle (3-4 s, done early once the card
  is back, never more than 10 s), behind a notice that keeps you from
  clicking the next one too soon. Several at once (say 5.1 plus the rate it
  needs) go in a row inside one notice. Turns out this card doesn't do a 180
  on a dime: fast bursts of changes were behind every stuck-DSP and
  stuttering-stream moment in testing. Effects, sliders and the EQ aren't
  slowed down.
- Shows what the card is actually running right now, e.g. "384 kHz · 32-bit ·
  stereo".

### Changed

- Rates the card can't take right now are greyed out, with the reason:
  DSP mode runs at 48 kHz, and so does 5.1. Switch Direct Mode
  off while forced to 384 kHz and the app drops PipeWire to 48 kHz; switch it
  back on and your 384 kHz comes back. Same for leaving 5.1.
- 5.1 at 96 kHz is in there, but you have to go looking for it: with the
  driver's `surround_96k` option set to 1, the picker offers "96 kHz
  (experimental: here be dragons)" on a 5.1 stream. It stutters more and
  more as it plays, so the app never picks or restores it on its own. Leave
  5.1 or restart the app and you're back at a sensible 48 kHz.
- The app only touches PipeWire's rate when you pick one in it. Set a rate
  or quantum by hand (`pw-metadata`) and it stays put; the picker just shows
  "PipeWire is set to … outside the app". On Automatic the app leaves
  PipeWire completely alone.
- The PipeWire drop-in (`90-sbae9-sbc-rates.conf`) always lists all four
  rates. Caps like DSP mode's 48 kHz only go into the live forced rate, so
  PipeWire never gets stuck opening the card at 48 kHz and resampling.
- 192 and 384 kHz get a bigger PipeWire buffer (quantum 1024 / 2048), so 384
  kHz stops crackling. 48/96 kHz and Automatic leave PipeWire's own buffer
  alone.

## 0.3.0 (2026-11-04)

5.1 has entered the building. Goes hand in hand with
[SbAe9-Drv v0.6.7](https://github.com/3xHelix/SbAe9-Drv/releases/tag/v0.6.7),
which taught the card to do surround. You need that driver with its PipeWire
profile set installed
([setup step 4](https://github.com/3xHelix/SbAe9-Drv#4-pipewire-profiles-stereo-and-51))
for the 5.1 bits; on an older driver the app carries on in stereo like
nothing happened.

### Added

- **5.1 stream switching.** Pick 4.0, 4.1 or 5.1 speakers and the app flips
  PipeWire over to the 5.1 profile; pick 2.0 or 2.1 and it goes back to
  stereo. Your mic input comes along for the ride. A new **Stereo stream /
  5.1 stream** box shows which one you're on, keeps up when you change it in
  KDE's sound settings, and still works in Direct Mode. The app only
  switches when *you* pick something, so it and the driver don't argue. It
  stays hidden without the driver's profile set, and keeps its hands off
  "pro-audio" or "off" if you picked those yourself.
- **Speaker test that talks.** Test now says "Front Left", "Front Center",
  "Rear Right"… out of each speaker in turn, using the voice files from
  alsa-utils (not bundled here). The sub gets a burst of noise, because subs
  don't talk. Click a speaker in the diagram to test just that one. No
  alsa-utils? You get a tone instead.
- The speaker diagram draws 4.0, 4.1 and 5.1 layouts, and the Mixer grows a
  slider for each of the six channels on a 5.1 stream.

### Changed

- "This won't be heard because Direct Mode / SBX / Scout Mode…" notices,
  and the "card not found" bar, are now warning red with a red button. Same
  red in every palette, so a warning always looks like a warning.
- The bottom bar says "SBX | Off" instead of "SBX | SBX off". We heard you
  the first time.

## 0.2.1 (2026-11-04)

Mixer round: independent Left/Right volume, like the desktop's own mixer.
Same driver as before (0.6.x).

### Changed

- **Mixer**: the Left/Right balance slider is replaced by one slider per
  channel (Front Left, Front Right, and more on surround outputs), on the same
  percent scale as the desktop's volume control. **Link channels** moves them
  together; **Equalise** sets them all to the loudest.
- Channel levels are set on the card's output route, the way the desktop
  mixer does it: the card's hardware Master follows the loudest channel and
  only the quieter ones are trimmed in software, so one side can be quiet
  without pulling the whole output down.

## 0.2.0 (2026-11-04)

Colour round: three new palettes to go with the original, and a flag to
pick one from the command line. Same driver as before (0.6.x).

### Added

- **Palettes**, switched under Settings → Appearance (remembered between
  launches):
  - **Helix**: blue-black and violet with coral-orange and amber accents and
    a mint EQ curve.
  - **Albino**: a light theme in off-white, cream, blush and peach with a
    coral accent.
  - **Wololo**: a monk's royal-blue robe and white cloth, sun-gold controls,
    a grass-green EQ curve and a staff-brown touch.
- `--palette NAME` starts the app in a palette for one launch without
  changing the saved one; `--version` and `--help`.

### Changed

- The built-in SBX profiles are labelled "Built-in" instead of
  "The Sound Blaster Team"; they're this app's presets, not Creative's.
- README: screenshots of the main pages.

## 0.1.0 (2026-11-04)

First release. Needs driver 0.6.x (the one with SBX on the card's DSP).

- **SBX Profile:** SBX switch, Surround / Crystalizer / Bass / Smart Volume
  (Night, Normal, Loud) / Dialog+ dials, built-in profiles (Default, Gaming,
  Movie, Music, Night) and your own.
- **Equalizer:** 10 bands + pre-gain on the card's DSP, Creative's 20 presets,
  saved custom curves.
- **Playback:** speakers / headphones, 2.0 / 2.1, Direct Mode, DAC filter,
  sample rate (48-384 kHz via PipeWire), default device, L/R test tone.
- **Recording:** XLR mic level and gain, live input meter, mute, listen to mic.
- **Scout Mode**, **Mixer** (volume, mute, balance) and **Settings** (driver
  info, every ALSA control including inactive ones).
- Follows the head-unit knob, alsamixer and the desktop slider live (ALSA
  control events).
