__author__ = "Chris Varanese"
__version__ = "1.0"

# Right-click > Plugins > "Shrink songs..." on
#   - one or more songs in a tracklist
#   - one or more tracklists (.tlst)
#   - an opened folder of tracklists (P+: sound/tracklist)
# Looks at the .brstm files those use (and their "_b" pinch versions) and lists what can be saved by a shorter loop
# and by converting songs above 32 kHz to 32 kHz. File names stay the same, so tracklists need no change.
# The work is done by Lib/song_shrinker.cs, compiled when first used.

import clr
import struct

clr.AddReference("System")
clr.AddReference("System.Drawing")

from BrawlCrate.API import *
from BrawlCrate.NodeWrappers import *
from BrawlCrate.UI import MainForm
from BrawlLib.Internal.Windows.Forms import ProgressWindow
from BrawlLib.SSBB.ResourceNodes import *
from BrawlLib.SSBB.ResourceNodes.ProjectPlus import *
from Microsoft.CSharp import CSharpCodeProvider
from System import Array, String
from System.CodeDom.Compiler import CompilerParameters
from System.Drawing import Point, Size
from System.IO import Directory, File, Path
from System.Threading import Thread
from System.Windows.Forms import (AnchorStyles, Application, Button, CheckBox, ColumnHeader, DialogResult, Form,
                                  FormStartPosition, HorizontalAlignment, Label, ListView, ListViewItem,
                                  ToolStripMenuItem, View)

SCRIPT_NAME = "Shrink songs"
FIRST_CUSTOM_ID = 0xF000   # P+: IDs below this are Brawl's own songs, which are not in strm under a name
SURE_DB = -20              # loops that match less well than this are marked for listening
MB = 1048576.0

engine = {}

## Start helper functions


def load_engine():
    # {"Batch": type, "SongPlan": type} from Lib/song_shrinker.cs
    if not engine:
        source = Path.Combine(BrawlAPI.LibPath, "song_shrinker.cs")
        if not File.Exists(source):
            raise Exception("Missing file: " + source + "\n\nIt comes with this plugin.")
        options = CompilerParameters()
        options.GenerateInMemory = True
        options.CompilerOptions = "/optimize+ /unsafe /platform:x86"
        for reference in ("System.dll", "System.Core.dll", clr.GetClrType(ResourceNode).Assembly.Location):
            options.ReferencedAssemblies.Add(reference)
        result = CSharpCodeProvider().CompileAssemblyFromFile(options, Array[String]([source]))
        if result.Errors.HasErrors:
            raise Exception("Could not compile " + source + "\n\n"
                            + "\n".join(str(e) for e in list(result.Errors)[:3]))
        for name in ("Batch", "SongPlan"):
            engine[name] = clr.GetPythonType(result.CompiledAssembly.GetType("SongShrink." + name))
    return engine


def song_ref(song_id, file_name, title):
    # The song file an entry plays, relative to strm and without .brstm. "" for Brawl's own songs.
    # A custom song without a file name plays the file named like its title (P+ CSE.asm).
    ref = file_name or (title if song_id >= FIRST_CUSTOM_ID and title != "<null>" else "")
    return (ref or "").replace("\\", "/")


def refs_on_disk(path):
    # The song files a tracklist uses, read from the file itself: BrawlCrate would load every song too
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

    refs = []
    for i in range(count):
        song_id = struct.unpack(">I", data[12 + 16 * i:16 + 16 * i])[0]
        file_offset, title_offset = struct.unpack(">HH", data[20 + 16 * i:24 + 16 * i])
        refs.append(song_ref(song_id, text(file_offset), text(title_offset) or "<null>"))
    return refs


def on_disk(tracklist):
    # A tracklist inside a .pac has no strm folder next to it
    return bool(tracklist.FilePath) and (tracklist.Parent is None or isinstance(tracklist.Parent, FolderNode))


def tracklists_in(folder):
    if not folder.FolderPath or not Directory.Exists(folder.FolderPath):
        return []
    return list(Directory.GetFiles(folder.FolderPath, "*.tlst"))


def is_target(node):
    if isinstance(node, TLSTEntryNode):
        return isinstance(node.Parent, TLSTNode) and on_disk(node.Parent) \
            and song_ref(node.SongID, node.SongFileName, node.Name) != ""
    if isinstance(node, TLSTNode):
        return on_disk(node)
    return isinstance(node, FolderNode) and len(tracklists_in(node)) > 0


def strm_folder(tracklist_path):
    return Path.Combine(Path.GetDirectoryName(Path.GetDirectoryName(Path.GetFullPath(tracklist_path))), "strm")


def songs_of(nodes):
    # (strm folder, paths of the .brstm files). All nodes of one opened file or folder share the strm folder,
    # songs from another one (only possible with odd folder setups) are left out.
    refs, strm = [], None
    for node in nodes:
        if isinstance(node, TLSTEntryNode):
            found = [(node.Parent.FilePath, song_ref(node.SongID, node.SongFileName, node.Name))]
        else:
            paths = [node.FilePath] if isinstance(node, TLSTNode) else tracklists_in(node)
            found = [(path, ref) for path in paths for ref in refs_on_disk(path)]
        for path, ref in found:
            strm = strm or strm_folder(path)
            if ref and strm_folder(path).lower() == strm.lower():
                refs.append(ref)
    songs = {}
    for ref in refs:
        for name in (ref, ref + "_b"):
            path = Path.GetFullPath(Path.Combine(strm, name.replace("/", "\\")) + ".brstm")
            # "../" in a name can lead out of strm: leave those alone
            if path.lower() not in songs and path.lower().startswith(strm.lower() + "\\") and File.Exists(path):
                songs[path.lower()] = path
    return strm, [songs[key] for key in sorted(songs)]


def wait_for(batch, caption, count):
    # Shows a progress window until the batch is finished or cancelled
    progress = ProgressWindow(MainForm.Instance, SCRIPT_NAME, caption, True)
    progress.Begin(0, count, 0)
    try:
        while not batch.Finished:
            progress.Update(batch.Done)
            Application.DoEvents()
            if progress.Cancelled:
                batch.Cancel = True
            Thread.Sleep(30)
    finally:
        progress.Finish()
        progress.Dispose()
    if batch.Crash:
        raise Exception(batch.Crash)


def length_text(samples, rate):
    seconds = int(round(samples / float(rate)))
    return str(seconds // 60) + ":" + str(seconds % 60).zfill(2)


def what_text(song, loop, rate):
    parts = []
    if loop and song.HasLoop:
        text = length_text(song.OldEnd, song.Rate) + " -> " + length_text(song.NewEnd, song.Rate)
        if not song.Looped:
            text += ", now loops"
        if song.WorstDb > SURE_DB:
            text += " (listen to it)"
        parts.append(text)
    if rate and song.HighRate:
        parts.append(("%.1f" % (song.Rate / 1000.0)).replace(".0", "") + " -> 32 kHz")
    return ", ".join(parts)


def mb(size):
    return "%.1f MB" % (size / MB)

## End helper functions
## Start dialog


class ShrinkDialog(Form):
    def __init__(self, songs, strm):
        self.songs = songs
        self.strm = strm
        self.items = []
        self.busy = True         # Windows reports every item as checked while the list is built or closed
        self.Shown += self.on_shown
        self.FormClosing += self.on_closing

        self.Text = SCRIPT_NAME
        self.StartPosition = FormStartPosition.CenterParent
        self.MinimizeBox = self.ShowInTaskbar = False
        self.ClientSize = Size(760, 520)
        self.MinimumSize = Size(560, 360)

        top = AnchorStyles.Top | AnchorStyles.Left
        bottom = AnchorStyles.Bottom | AnchorStyles.Left
        right = AnchorStyles.Bottom | AnchorStyles.Right
        self.loop = self.add(CheckBox(), "Shorten loops: drop parts that play twice (no loss of quality)",
                             12, 10, 700, 20, top)
        self.rate = self.add(CheckBox(), "Convert songs above 32 kHz to 32 kHz, like most P+ songs (loses the "
                             "highest treble)", 12, 32, 700, 20, top)
        self.list = self.add(ListView(), "", 12, 60, 736, 370, top | AnchorStyles.Bottom | AnchorStyles.Right)
        self.list.View = View.Details
        self.list.CheckBoxes = self.list.FullRowSelect = True
        for text, width, align in (("Song", 330, HorizontalAlignment.Left), ("Now", 70, HorizontalAlignment.Right),
                                   ("After", 70, HorizontalAlignment.Right),
                                   ("Change", 240, HorizontalAlignment.Left)):
            column = ColumnHeader()
            column.Text, column.Width, column.TextAlign = text, width, align
            self.list.Columns.Add(column)
        self.total = self.add(Label(), "", 12, 438, 500, 18, bottom)
        self.keep = self.add(CheckBox(), "Keep the original songs (in sound\\strm_originals)", 12, 460, 500, 20, bottom)
        self.all = self.add(Button(), "Check all / none", 12, 486, 110, 26, bottom)
        self.ok = self.add(Button(), "Shrink", 582, 486, 80, 26, right)
        self.ok.DialogResult = DialogResult.OK
        cancel = self.add(Button(), "Cancel", 668, 486, 80, 26, right)
        cancel.DialogResult = DialogResult.Cancel
        self.CancelButton = cancel

        self.loop.Checked = self.rate.Checked = self.keep.Checked = True
        self.fill(None, None)
        self.loop.CheckedChanged += self.fill
        self.rate.CheckedChanged += self.fill
        self.list.ItemChecked += self.update_total
        self.all.Click += self.check_all

    def add(self, control, text, x, y, width, height, anchor):
        control.Text = text
        control.Location = Point(x, y)
        control.Size = Size(width, height)
        control.Anchor = anchor
        self.Controls.Add(control)
        return control

    def on_shown(self, sender, args):
        self.busy = False

    def on_closing(self, sender, args):
        self.busy = True
        self.result = self.chosen()

    def fill(self, sender, args):
        loop, rate = self.loop.Checked, self.rate.Checked
        rows = [(song.OldBytes - song.BytesAfter(loop, rate), song) for song in self.songs]
        rows = sorted([row for row in rows if row[0] > 0], key=lambda row: -row[0])
        was_busy, self.busy = self.busy, True
        self.list.BeginUpdate()
        self.list.Items.Clear()
        self.items = []
        for saved, song in rows:
            item = ListViewItem(song.Path[len(self.strm) + 1:-len(".brstm")])
            item.SubItems.Add(mb(song.OldBytes))
            item.SubItems.Add(mb(song.OldBytes - saved))
            item.SubItems.Add(what_text(song, loop, rate))
            item.Tag = song
            item.Checked = True
            self.list.Items.Add(item)
            self.items.append(item)
        self.list.EndUpdate()
        self.busy = was_busy
        self.show_total()

    def check_all(self, sender, args):
        value = len(self.chosen()) < len(self.items)
        self.busy = True
        for item in self.items:
            item.Checked = value
        self.busy = False
        self.show_total()

    def chosen(self):
        return [item.Tag for item in self.items if item.Checked]

    def update_total(self, sender, args):
        if not self.busy:
            self.show_total()

    def show_total(self):
        chosen = self.chosen()
        saved = sum(song.OldBytes - song.BytesAfter(self.loop.Checked, self.rate.Checked) for song in chosen)
        self.total.Text = str(len(chosen)) + " of " + str(len(self.songs)) + " songs: saves " + mb(saved) \
            + " of " + mb(sum(song.OldBytes for song in self.songs))
        self.ok.Enabled = len(chosen) > 0

## End dialog
## Start loader functions


def selection():
    # SelectedNodes is empty after a right-click on a node that wasn't selected yet
    nodes = list(BrawlAPI.SelectedNodes)
    if len(nodes) > 1:
        return nodes
    return [BrawlAPI.SelectedNode] if BrawlAPI.SelectedNode is not None else []


def enable_check(sender, event_args):
    nodes = selection()
    sender.Enabled = len(nodes) > 0 and all(is_target(node) for node in nodes)


def shorten(names, limit=10):
    return names[:limit] + (["...and " + str(len(names) - limit) + " more"] if len(names) > limit else [])


def shrink_songs(sender, event_args):
    try:
        run(selection())
    except Exception as e:
        BrawlAPI.ShowError(str(e), SCRIPT_NAME)


def run(nodes):
    batch = load_engine()["Batch"]
    strm, paths = songs_of(nodes)
    if not paths:
        BrawlAPI.ShowWarning("No song files found for this selection.", SCRIPT_NAME)
        return
    scan = batch.Scan(Array[String](paths))
    wait_for(scan, "Looking at " + str(len(paths)) + " song(s)...", len(paths))
    if scan.Cancel:
        return
    songs = list(scan.Songs)
    if not any(song.BytesAfter(True, True) < song.OldBytes for song in songs):
        BrawlAPI.ShowMessage("Nothing to save: the loops can't be shorter and no song is above 32 kHz ("
                             + str(len(songs)) + " looked at).", SCRIPT_NAME)
        return

    dialog = ShrinkDialog(songs, strm)
    try:
        if dialog.ShowDialog(MainForm.Instance) != DialogResult.OK:
            return
        chosen, loop, rate = dialog.result,dialog.loop.Checked, dialog.rate.Checked
        originals = strm + "_originals" if dialog.keep.Checked else None
    finally:
        dialog.Dispose()
    if originals is None and not BrawlAPI.ShowOKCancelWarning(
            "The original songs will be deleted. This can't be undone.\n\nContinue?", SCRIPT_NAME):
        return

    work = batch.Shrink(Array[engine["SongPlan"]](chosen), loop, rate, strm, originals)
    wait_for(work, "Shrinking " + str(len(chosen)) + " song(s)...", len(chosen))
    done = [song for song in chosen if song.WrittenBytes > 0]
    failed = [song for song in chosen if song.Error and not song.WrittenBytes]
    msg = "Shrunk " + str(len(done)) + " song(s): " + mb(sum(song.OldBytes for song in done)) + " -> " \
        + mb(sum(song.WrittenBytes for song in done)) + "."
    if work.Cancel:
        msg += "\nCancelled: the other songs were not changed."
    if failed:
        msg += "\n\nNot changed because of an error:\n" + "\n".join(
            shorten([Path.GetFileNameWithoutExtension(song.Path) + ": " + song.Error for song in failed]))
    if originals and done:
        msg += "\n\nThe originals are in\n" + originals \
            + "\n\nThe game doesn't need that folder: move it off your build once you are happy with the songs."
    BrawlAPI.ShowMessage(msg, SCRIPT_NAME)

## End loader functions


# BrawlCrate shows GenericWrapper items on every node type; enable_check limits them to songs, tracklists and folders
TOOLTIP = "Make the .brstm files of the selected songs or tracklists smaller"
BrawlAPI.AddContextMenuItem(GenericWrapper, "", TOOLTIP, enable_check,
                            ToolStripMenuItem("Shrink songs...", None, shrink_songs))
BrawlAPI.AddMultiSelectContextMenuItem(GenericWrapper, "", TOOLTIP, enable_check,
                                       ToolStripMenuItem("Shrink songs...", None, shrink_songs))
