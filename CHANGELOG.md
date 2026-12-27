# Changelog

Each version is a GitHub Release with the same tag; BrawlCrate subscribers update when a new release is published.

## v1.2.0 (2026-12-27)

- New: `Shrink songs...` on songs, tracklists or a whole tracklist folder. Lists what can be saved per song, then
  shortens loops that contain the same music more than once and converts songs above 32 kHz to 32 kHz. Keeps the
  originals in `sound/strm_originals`.

## v1.1.0 (2026-12-27)

- New: `Rename song + file...` on a song in a tracklist. Changes the title, renames the `.brstm` (and its `_b` pinch
  version) in Windows and updates every tracklist that uses it.
- New: `Change volume...` on songs, tracklists or a whole tracklist folder. Set, raise / lower or scale the volume of
  all of them at once.

## v1.0.1 (2026-10-31)

- Extract Bones: stops after "No bones found." instead of raising an error.
- Export all to anim / Export TransN to CSV: read only a folder named exactly `AnmChr(NW4R)` (it used to accept any
  folder whose name was part of that string).

## v1.0.0 (2026-10-31)

- First release: `Export all to anim...`, `Export TransN to CSV...` and `Extract Bones` in `Loaders/Rivals Export/`,
  unchanged from the copies used for the P+ Captain Falcon port since 2026-06 (tested in BrawlCrate v0.42 there).
