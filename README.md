# brawlcrate-plugins

BrawlCrate loaders (IronPython, BrawlAPI) by Chris Varanese. Each adds a right-click menu item in BrawlCrate.

- **Rivals Export**: for porting Brawl / Project+ fighters to other games (made for a Rivals of Aether 2 port of P+
  Captain Falcon).
- **Tracklist**: for editing a Project+ build's music.

If these loaders are useful to you, a ⭐ on the repo helps other modders find them.

## Tracklist

| Loader | Right-click on | Menu item (under **Plugins**) | Does |
|---|---|---|---|
| `Loaders/Tracklist/rename_song_and_file.py` | a song in a `.tlst` | **Rename song + file...** | changes the title, renames the `.brstm` in Windows and points every tracklist that uses it at the new name |
| `Loaders/Tracklist/bulk_volume.py` | one or more songs, one or more tracklists, or an opened tracklist folder | **Change volume...** | sets every song to one volume (0-127), raises / lowers them by an amount, or scales them by a percentage |
| `Loaders/Tracklist/shrink_songs.py` (+ `Lib/song_shrinker.cs`) | one or more songs, one or more tracklists, or an opened tracklist folder | **Shrink songs...** | makes the `.brstm` files smaller: shortens loops that contain the same music more than once, converts songs above 32 kHz to 32 kHz |

**Rename song + file**
- The file is named after the title by default, minus the characters Windows doesn't allow; untick the box to give it
  another name. The `_b` pinch version of the song is renamed too.
- P+ shares many songs between stages, so all tracklists in the folders next to `strm` (`sound/tracklist` and
  `sound/netplaylist`) are updated and **saved right away**. If a step fails, everything is put back.
- Other tracklists get the new title only where they used the same old title. The ones left alone are listed.
- Song already renamed in Windows? Untick the box and type the file's new name: the tracklists are pointed at it.
- Songs that are on the Brawl disc have no file to rename, so only their title changes.

**Change volume**
- Nothing is written until you save in BrawlCrate.
- For a whole build, open the `sound/tracklist` folder in BrawlCrate and right-click it. `sound/netplaylist` holds
  separate copies of the same tracklists for netplay: do the same there.
- After changing several tracklists at once, their songs have no audio preview until you reopen the folder (loading
  every song of a build would run BrawlCrate out of memory).

**Shrink songs**
- First lists every song that can get smaller, with its size now and after. Untick the ones to leave alone; nothing is
  changed before you press **Shrink**. `_b` pinch versions are included. File names stay the same, so tracklists keep
  working.
- **Shorten loops** has no loss of quality: the audio that stays is copied as it is. Few songs have such a loop. The
  ones marked "listen to it" repeat almost, but not exactly: check them by ear.
- **Convert to 32 kHz** is what saves most of the space on builds with many 44.1 / 48 kHz songs. It encodes the song
  again and loses the highest treble (above about 15 kHz). Nearly all Project+ songs are 32 kHz.
- The originals are kept in `sound/strm_originals`. Listen to the new songs, then move that folder off your build (it
  takes up space there too). To undo, copy its contents back into `strm`.
- Takes 2 to 3 seconds per converted song: a big build takes 15 to 25 minutes. Cancel stops after the songs being
  worked on; the ones already done stay done, and running it again goes on with the rest.

## Rivals Export

| Loader | Right-click on | Menu item | Writes |
|---|---|---|---|
| `Loaders/Rivals Export/export_to_anim.py` | a BRRES with an `AnmChr(NW4R)` folder (e.g. `FitCaptainMotionEtc.pac`'s motion BRRES) | **Export all to anim...** (asks for the fighter's `.mdl0`) | every CHR0 as Maya `.anim`, three sets: `animations_full/` (as in Brawl), `animations_no_trans/` (TransN bone dropped), `animations_no_x/` (TransN Z translation removed); the `ThrowN` bone is renamed `Grab_M` |
| `Loaders/Rivals Export/export_transn_csv.py` | the same BRRES | **Export TransN to CSV...** | `transn_keyframes.csv`: animation, frame, TransN X / Y / Z on every frame where TransN has a keyframe (the movement baked into the animation) |
| `Loaders/Rivals Export/export_bone_list.py` | an MDL0 | **Extract Bones** | `bones.csv`: bone index, name and parent |

Output goes to BrawlCrate's working folder (`./`), normally the folder `BrawlCrate.exe` is in.

## Requirements

- BrawlCrate v0.42 (tested). The loaders use f-strings, so they need BrawlCrate's IronPython 3.
- For Rivals Export only: markymawk's [BrawlCratePlugins](https://github.com/markymawk/BrawlCratePlugins): the loaders import its
  `Lib/mawwwkLib.py` (`getBones`, `transX` / `transY` / `transZ`). Subscribe to it first (same steps as below).

## Install

1. In BrawlCrate: **Tools > Settings > Updater > Manage Subscriptions**, add
   `https://github.com/CVaranese/brawlcrate-plugins`.
2. BrawlCrate downloads the latest release into `BrawlAPI\Loaders\`. Accept the prompt to enable the
   new loaders (they start disabled otherwise), then restart BrawlCrate: loaders run once at startup.

Manual install: copy the folders in `Loaders/` into `<BrawlCrate folder>\BrawlAPI\Loaders\` and the file in `Lib/` into
`<BrawlCrate folder>\BrawlAPI\Lib\`, then restart.
If you installed older copies by hand (e.g. in `BrawlAPI\Loaders\Animations\`), delete them, or every menu item
shows up twice.

## Update

BrawlCrate follows this repo's **GitHub Releases**, not its commits: it updates when the latest release's tag
changes, and the version it shows is that tag. Each version here is a release (`vX.Y.Z`) listed in
[CHANGELOG.md](CHANGELOG.md).

To hear about new versions without BrawlCrate, star the repo or use **Watch > Custom > Releases** on GitHub.

## History

The loaders started in the author's (private) PM_Character_Exporter repo under `Loaders/Animations/` (committed 2026-10-09, last changed 2026-10-14; written 2026-05 to 2026-06). This repo starts
from those files, unchanged; an older draft of `export_to_anim.py` (from 2026-05-21, built on a copy of mawwwk's
CHR0 Trim Animation script) had nothing the current one lacks and was left out.

## License

GPL-3.0, the same as markymawk's BrawlCratePlugins, whose library these loaders import. See [LICENSE](LICENSE).
