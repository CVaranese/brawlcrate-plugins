__author__ = "Chris Varanese"
__version__ = "1.0"

# Right-click a song in a tracklist (.tlst) > Plugins > "Rename song + file..."
#
# Changes the song's title, renames its .brstm in Windows (and its "_b" pinch version, if there is one), and points
# every tracklist that uses the file at the new name. "Every tracklist" = all .tlst files in the folders next to
# strm (P+: sound/tracklist and sound/netplaylist), because P+ shares many song files between stages.
# Files on disk and tracklists have to stay in step, so the tracklists are saved right away. If any step fails,
# everything already done is put back.

import clr
import struct
import unicodedata

clr.AddReference("System.Drawing")

from BrawlCrate.API import *
from BrawlCrate.NodeWrappers import *
from BrawlLib.SSBB.ResourceNodes import *
from BrawlLib.SSBB.ResourceNodes.ProjectPlus import *
from System.Drawing import Point, Size
from System.IO import Directory, File, Path
from System.Windows.Forms import (Button, CheckBox, DialogResult, Form, FormBorderStyle, FormStartPosition, Label,
                                  TextBox, ToolStripMenuItem)

SCRIPT_NAME = "Rename song + file"
FIRST_CUSTOM_ID = 0xF000   # P+: IDs below this are Brawl's own songs, whose file names are fixed
BAD_CHARS = '\\/:*?"<>|'


class RenameError(Exception):
    pass


## Start helper functions

def song_ref(song_id, file_name, title):
    # The song file an entry plays, relative to strm and without .brstm. "" for Brawl's own songs.
    # A custom song without a file name plays the file named like its title (P+ CSE.asm).
    ref = file_name or (title if song_id >= FIRST_CUSTOM_ID and title != "<null>" else "")
    return (ref or "").replace("\\", "/")


def entry_ref(entry):
    return song_ref(entry.SongID, entry.SongFileName, entry.Name)


def brstm_path(strm_dir, ref):
    return Path.GetFullPath(Path.Combine(strm_dir, ref.replace("/", "\\")) + ".brstm")


def same_path(a, b):
    return a.lower() == b.lower()


def file_name_from_title(title):
    # Windows does not allow some characters, and no song file in P+ has accents in its name
    name = title.replace(": ", " - ")
    name = unicodedata.normalize("NFKD", name)
    return "".join(c for c in name if c not in BAD_CHARS and 32 <= ord(c) < 127).strip().rstrip(".").strip()


def songs_on_disk(path):
    # (song ID, ref, title) of every entry, read from the file itself: BrawlCrate would load every song too
    with open(path, "rb") as f:
        data = f.read()
    if data[:4] != b"TLST":
        return []
    count, size, names = struct.unpack(">IHH", data[4:12])

    def text(offset):
        if offset == 0xFFFF:
            return None
        start = names + offset
        return data[start:data.index(b"\0", start)].decode("utf-8", "replace")

    songs = []
    for i in range(count):
        song_id = struct.unpack(">I", data[12 + 16 * i:16 + 16 * i])[0]
        file_offset, title_offset = struct.unpack(">HH", data[20 + 16 * i:24 + 16 * i])
        title = text(title_offset) or "<null>"
        songs.append((song_id, song_ref(song_id, text(file_offset), title), title))
    return songs


def open_tracklists(node, found=None):
    # {lower-case path: node} of the tracklists in the opened file or folder
    found = {} if found is None else found
    if isinstance(node, TLSTNode):
        found[Path.GetFullPath(node.FilePath).lower()] = node
    elif isinstance(node, FolderNode) and node._children is not None:
        for child in node._children:
            open_tracklists(child, found)
    return found


def load_without_songs(tracklist):
    # Reading a tracklist's entries makes BrawlCrate load each song file. Without a path it can't find them.
    if tracklist._children is None:
        path = tracklist._origPath
        tracklist._origPath = None
        try:
            tracklist.Children
        finally:
            tracklist._origPath = path


def save_tracklist(tracklist, path):
    if tracklist == BrawlAPI.RootNode:
        BrawlAPI.SaveFile()
    else:
        tracklist.Export(path)
    if tracklist.IsDirty:
        raise RenameError("Could not save " + path)

## End helper functions
## Start rename


class Rename:
    def __init__(self, entry, new_title, new_file):
        # new_file: file name without folder and .brstm, or None to leave the file alone
        self.entry = entry
        self.old_title = entry.Name
        self.new_title = new_title.strip() or self.old_title
        self.old_ref = entry_ref(entry)
        self.refs = {}       # old ref in lower case -> new ref
        self.moves = []      # (from, to)
        self.edited = []     # tracklists changed
        self.kept = []       # tracklists that use the file under a title of their own
        self.undo = []

        tracklist = entry.Parent
        self.strm_dir = tracklist.STRMPath
        self.new_ref = self.old_ref
        if self.old_ref and new_file is not None:
            self.new_ref = self.old_ref[:self.old_ref.rfind("/") + 1] + new_file
        if self.new_ref != self.old_ref:
            self.plan_files(new_file)

        self.open = open_tracklists(BrawlAPI.RootNode)
        self.targets = [p for p in self.all_tracklists() if self.uses_song(p)]

    def plan_files(self, new_file):
        if not new_file or new_file != new_file.strip() or new_file.endswith(".") \
                or any(c in BAD_CHARS or ord(c) < 32 for c in new_file):
            raise RenameError("Not a valid file name: \"" + new_file + "\"\n\nIt can't be empty, end in a dot, or use "
                              + " ".join(BAD_CHARS))
        for suffix in ("", "_b"):
            old = brstm_path(self.strm_dir, self.old_ref + suffix)
            new = brstm_path(self.strm_dir, self.new_ref + suffix)
            if File.Exists(old):
                if File.Exists(new) and not same_path(old, new):
                    raise RenameError("There already is a file with that name:\n" + new)
                self.moves.append((old, new))
            elif suffix == "" and not File.Exists(new):
                raise RenameError("The song file was not found:\n" + old
                                  + "\n\nTo change only the title, leave the file name as it is.")
            # Old one missing, new one there: already renamed in Windows, only the tracklists are left to fix
            self.refs[(self.old_ref + suffix).lower()] = self.new_ref + suffix

    def all_tracklists(self):
        paths = [Path.GetFullPath(self.entry.Parent.FilePath)]
        sound_dir = Path.GetDirectoryName(self.strm_dir)
        for folder in Directory.GetDirectories(sound_dir):
            for path in Directory.GetFiles(folder, "*.tlst"):
                if not same_path(path, paths[0]):
                    paths.append(path)
        return paths

    def matches(self, song_id, ref):
        if self.old_ref:
            return ref.lower() == self.old_ref.lower() or ref.lower() in self.refs
        return not ref and song_id == self.entry.SongID

    def uses_song(self, path):
        node = self.open.get(path.lower())
        if node is not None and node.IsDirty and node._children is not None:
            return any(self.matches(e.SongID, entry_ref(e)) for e in node.Children)
        return any(self.matches(song_id, ref) for song_id, ref, title in songs_on_disk(path))

    def unsaved(self):
        # Opened tracklists that will be saved and hold other changes
        return [self.open[p.lower()].Name for p in self.targets if p.lower() in self.open
                and self.open[p.lower()].IsDirty]

    def run(self):
        try:
            for old, new in self.moves:
                File.Move(old, new)
                self.undo.append(lambda old=old, new=new: File.Move(new, old))
            for path in self.targets:
                self.edit_tracklist(path)
        except Exception as e:
            problems = []
            for step in reversed(self.undo):
                try:
                    step()
                except Exception as e2:
                    problems.append(str(e2))
            msg = str(e) + "\n\n"
            if problems:
                msg += "Not everything could be put back:\n" + "\n".join(problems)
            else:
                msg += "Nothing was renamed."
            raise RenameError(msg)

    def edit_tracklist(self, path):
        tracklist = self.open.get(path.lower())
        is_open = tracklist is not None
        if not is_open:
            tracklist = NodeFactory.FromFile(None, path)
        elif not tracklist.IsDirty:
            self.undo.append(lambda: setattr(tracklist, "IsDirty", False))
        try:
            load_without_songs(tracklist)
            changed = False
            for entry in tracklist.Children:
                changed = self.edit_entry(entry, path, is_open) or changed
            if changed:
                before = File.ReadAllBytes(path)
                self.undo.append(lambda: File.WriteAllBytes(path, before))
                save_tracklist(tracklist, path)
                self.edited.append(self.label(path))
        finally:
            if not is_open:
                tracklist.Dispose()

    def edit_entry(self, entry, path, is_open):
        ref, title, file_name = entry_ref(entry), entry.Name, entry.SongFileName
        if not self.matches(entry.SongID, ref):
            return False
        new_ref = self.refs.get(ref.lower())
        new_title = title
        if ref.lower() == self.old_ref.lower():
            if entry == self.entry or (title == self.old_title and title != "<null>"):
                new_title = self.new_title
            elif title != self.new_title and self.new_title != self.old_title:
                self.kept.append(self.label(path) + ": " + title)
        if new_title == title and (new_ref is None or new_ref == file_name):
            return False

        def put_back():
            entry.Name = title
            entry.SongFileName = file_name
        if is_open:
            self.undo.append(put_back)
        entry.Name = new_title
        if new_ref is not None:
            entry.SongFileName = new_ref
        elif ref and not file_name:
            entry.SongFileName = ref   # the title was its file name: keep it playing the same file
        entry.SignalPropertyChange()
        return True

    def label(self, path):
        return Path.GetFileName(Path.GetDirectoryName(path)) + "/" + Path.GetFileNameWithoutExtension(path)

    def report(self):
        lines = []
        if self.new_title != self.old_title:
            lines.append("Title: " + self.old_title + "  ->  " + self.new_title)
        for old, new in self.moves:
            lines.append("File: " + Path.GetFileName(old) + "  ->  " + Path.GetFileName(new))
        if self.new_ref != self.old_ref and not self.moves:
            lines.append("File: was already called " + self.new_ref + ".brstm, tracklists now point at it")
        lines.append("")
        lines.append("Saved " + str(len(self.edited)) + " tracklist(s):")
        lines += shorten(self.edited)
        if self.kept:
            lines += ["", "Same song under a different title, title left as it was:"] + shorten(self.kept)
        return "\n".join(lines)


def shorten(names, limit=15):
    return names[:limit] + (["...and " + str(len(names) - limit) + " more"] if len(names) > limit else [])

## End rename
## Start dialog


class RenameDialog(Form):
    def __init__(self, entry):
        self.ref = entry_ref(entry)
        title = "" if entry.Name == "<null>" else entry.Name

        self.Text = SCRIPT_NAME
        self.FormBorderStyle = FormBorderStyle.FixedDialog
        self.StartPosition = FormStartPosition.CenterParent
        self.MinimizeBox = self.MaximizeBox = self.ShowInTaskbar = False
        self.ClientSize = Size(460, 196)

        self.add(Label(), "Song title", 12, 12, 430, 16)
        self.title = self.add(TextBox(), title, 12, 30, 436, 22)
        self.same = self.add(CheckBox(), "Name the file after the title", 12, 62, 436, 20)
        folder = self.ref[:self.ref.rfind("/") + 1]
        self.file_label = self.add(Label(), "File name (in strm/" + folder.replace("&", "&&") + ")", 12, 90, 436, 16)
        self.file = self.add(TextBox(), self.ref[len(folder):], 12, 108, 436, 22)

        ok = self.add(Button(), "Rename", 282, 156, 80, 26)
        ok.DialogResult = DialogResult.OK
        cancel = self.add(Button(), "Cancel", 368, 156, 80, 26)
        cancel.DialogResult = DialogResult.Cancel
        self.AcceptButton = ok
        self.CancelButton = cancel

        if self.ref:
            # No file there: the song is on the Brawl disc (P+ has 100 of those) or was renamed in Windows
            self.same.Checked = File.Exists(brstm_path(entry.Parent.STRMPath, self.ref))
            self.file.Enabled = not self.same.Checked
            if not self.same.Checked:
                self.file_label.Text += " - not found, so only the title changes"
        else:
            self.same.Enabled = self.file.Enabled = False
            self.file_label.Text = "One of Brawl's own songs: only the title can change"
        self.title.TextChanged += self.sync
        self.same.CheckedChanged += self.sync

    def add(self, control, text, x, y, width, height):
        control.Text = text
        control.Location = Point(x, y)
        control.Size = Size(width, height)
        self.Controls.Add(control)
        return control

    def sync(self, sender, args):
        self.file.Enabled = not self.same.Checked
        if self.same.Checked:
            self.file.Text = file_name_from_title(self.title.Text)

    def new_file(self):
        return self.file.Text if self.ref else None

## End dialog
## Start loader functions


def selected_song():
    entry = BrawlAPI.SelectedNode
    if isinstance(entry, TLSTEntryNode) and isinstance(entry.Parent, TLSTNode) and entry.Parent.FilePath:
        # A tracklist inside a .pac has no strm folder next to it
        if entry.Parent.Parent is None or isinstance(entry.Parent.Parent, FolderNode):
            return entry
    return None


def enable_check(sender, event_args):
    sender.Enabled = selected_song() is not None


def rename_song_and_file(sender, event_args):
    entry = selected_song()
    if entry is None:
        return
    dialog = RenameDialog(entry)
    try:
        if dialog.ShowDialog() != DialogResult.OK:
            return
        title, new_file = dialog.title.Text, dialog.new_file()
    finally:
        dialog.Dispose()

    try:
        rename = Rename(entry, title, new_file)
        if rename.new_title == rename.old_title and rename.new_ref == rename.old_ref:
            return
        unsaved = rename.unsaved()
        if unsaved and not BrawlAPI.ShowOKCancelWarning(
                "Renaming saves the tracklists it changes. These also have other unsaved changes, which will be saved "
                "with it:\n\n" + "\n".join(shorten(unsaved)) + "\n\nContinue?", SCRIPT_NAME):
            return
        rename.run()
    except RenameError as e:
        BrawlAPI.ShowError(str(e), SCRIPT_NAME)
        return
    BrawlAPI.ShowMessage(rename.report(), SCRIPT_NAME)

## End loader functions


BrawlAPI.AddContextMenuItem(GenericWrapper, "",
                            "Change the title, rename the .brstm in Windows and update every tracklist that uses it",
                            enable_check, ToolStripMenuItem("Rename song + file...", None, rename_song_and_file))
