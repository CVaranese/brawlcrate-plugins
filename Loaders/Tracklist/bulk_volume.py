__author__ = "Chris Varanese"
__version__ = "1.0"

# Right-click > Plugins > "Change volume..." on
#   - one or more songs in a tracklist
#   - one or more tracklists (.tlst)
#   - an opened folder of tracklists (P+: sound/tracklist)
# Sets every song in there to one volume, raises / lowers them by an amount, or scales them by a percentage.
# Nothing is written until you save in BrawlCrate.

import clr

clr.AddReference("System.Drawing")

from BrawlCrate.API import *
from BrawlCrate.NodeWrappers import *
from BrawlLib.SSBB.ResourceNodes import *
from BrawlLib.SSBB.ResourceNodes.ProjectPlus import *
from System.Drawing import Point, Size
from System.IO import Directory, File, Path
from System.Windows.Forms import (Button, DialogResult, Form, FormBorderStyle, FormStartPosition, Label,
                                  NumericUpDown, RadioButton, ToolStripMenuItem)

SCRIPT_NAME = "Change volume"
MAX_VOLUME = 127   # P+ reads 0-127 (CSE.asm)
SET, ADD, SCALE = "set", "add", "scale"

## Start helper functions


def has_tracklists(folder):
    return bool(folder.FolderPath) and Directory.Exists(folder.FolderPath) \
        and Directory.GetFiles(folder.FolderPath, "*.tlst").Length > 0


def is_target(node):
    return isinstance(node, (TLSTEntryNode, TLSTNode)) or (isinstance(node, FolderNode) and has_tracklists(node))


def load_without_songs(tracklist):
    # Reading a tracklist's entries makes BrawlCrate load each song file; for all of P+ that is gigabytes.
    # Without a path it can't find them.
    if tracklist._children is None:
        path = tracklist._origPath
        tracklist._origPath = None
        try:
            tracklist.Children
        finally:
            tracklist._origPath = path


def songs_in(nodes):
    tracklists, songs = [], []
    for node in nodes:
        if isinstance(node, TLSTEntryNode):
            songs.append(node)
        elif isinstance(node, TLSTNode):
            tracklists.append(node)
        elif isinstance(node, FolderNode):
            tracklists += [child for child in node.Children if isinstance(child, TLSTNode)]
    for tracklist in tracklists:
        if len(tracklists) > 1:
            load_without_songs(tracklist)
        songs += list(tracklist.Children)
    return songs


def new_volume(old, mode, amount):
    if mode == SET:
        value = amount
    elif mode == ADD:
        value = old + amount
    else:
        value = int(old * amount / 100.0 + 0.5)
    return max(0, min(MAX_VOLUME, value))


def change_volume(songs, mode, amount):
    # Returns the songs changed as (song, old volume, new volume)
    changed = []
    for song in songs:
        old = int(song.Volume)
        new = new_volume(old, mode, amount)
        if new != old:
            song.Volume = new
            changed.append((song, old, new))
    return changed


def volume_range(volumes):
    low, high = min(volumes), max(volumes)
    return str(low) if low == high else str(low) + " to " + str(high)


def tracklist_count(songs):
    return len(set(song.Parent.FilePath or song.Parent.Name for song in songs))


def untouched_copies(songs):
    # Folders next to the changed tracklists that hold tracklists of the same name (P+: sound/netplaylist has its own
    # copy of everything in sound/tracklist, used for netplay)
    paths = set(Path.GetFullPath(song.Parent.FilePath) for song in songs if song.Parent.FilePath)
    changed = set(path.lower() for path in paths)
    folders = set()
    for path in paths:
        parent = Path.GetDirectoryName(Path.GetDirectoryName(path))
        if parent:
            for other in Directory.GetDirectories(parent):
                copy = Path.Combine(other, Path.GetFileName(path))
                if copy.lower() not in changed and File.Exists(copy):
                    folders.add(Path.GetFileName(other))
    return sorted(folders)

## End helper functions
## Start dialog


class VolumeDialog(Form):
    def __init__(self, songs):
        self.volumes = [int(song.Volume) for song in songs]

        self.Text = SCRIPT_NAME
        self.FormBorderStyle = FormBorderStyle.FixedDialog
        self.StartPosition = FormStartPosition.CenterParent
        self.MinimizeBox = self.MaximizeBox = self.ShowInTaskbar = False
        self.ClientSize = Size(380, 206)

        self.add(Label(), str(len(songs)) + " song(s) in " + str(tracklist_count(songs)) + " tracklist(s), volume now "
                 + volume_range(self.volumes), 12, 12, 356, 18)
        self.rows = []
        self.add_row(SET, "Set all to", 40, 0, MAX_VOLUME, 80, "(0 - 127)")
        self.add_row(ADD, "Raise / lower by", 68, -MAX_VOLUME, MAX_VOLUME, -10, "(minus = quieter)")
        self.add_row(SCALE, "Scale to", 96, 0, 1000, 90, "% of the current volume")
        self.preview = self.add(Label(), "", 12, 130, 356, 32)

        ok = self.add(Button(), "Change", 202, 168, 80, 26)
        ok.DialogResult = DialogResult.OK
        cancel = self.add(Button(), "Cancel", 288, 168, 80, 26)
        cancel.DialogResult = DialogResult.Cancel
        self.AcceptButton = ok
        self.CancelButton = cancel

        self.rows[0][1].Checked = True
        self.update_preview(None, None)

    def add(self, control, text, x, y, width, height):
        control.Text = text
        control.Location = Point(x, y)
        control.Size = Size(width, height)
        self.Controls.Add(control)
        return control

    def add_row(self, mode, text, y, low, high, value, unit):
        radio = self.add(RadioButton(), text, 12, y, 128, 22)
        number = NumericUpDown()
        number.Minimum, number.Maximum, number.Value = low, high, value
        self.add(number, str(value), 144, y, 64, 22)
        self.add(Label(), unit, 214, y + 3, 154, 18)
        self.rows.append((mode, radio, number))
        radio.CheckedChanged += self.update_preview
        number.ValueChanged += self.update_preview

        def pick(sender, args):
            radio.Checked = True
        number.Enter += pick

    def choice(self):
        for mode, radio, number in self.rows:
            if radio.Checked:
                return mode, int(number.Value)
        return SET, int(self.rows[0][2].Value)

    def update_preview(self, sender, args):
        if len(self.rows) < 3:
            return
        mode, amount = self.choice()
        after = [new_volume(v, mode, amount) for v in self.volumes]
        text = "Volume after: " + volume_range(after)
        if mode != SET:
            capped = sum(1 for v in self.volumes
                         if (v + amount if mode == ADD else v * amount / 100.0) > MAX_VOLUME)
            if capped:
                text += "\n" + str(capped) + " song(s) stop at the maximum of " + str(MAX_VOLUME)
        self.preview.Text = text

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


def change_volume_action(sender, event_args):
    songs = songs_in(selection())
    if not songs:
        BrawlAPI.ShowWarning("No songs in the selection.", SCRIPT_NAME)
        return
    dialog = VolumeDialog(songs)
    try:
        if dialog.ShowDialog() != DialogResult.OK:
            return
        mode, amount = dialog.choice()
    finally:
        dialog.Dispose()

    changed = change_volume(songs, mode, amount)
    if not changed:
        BrawlAPI.ShowMessage("Every song already has that volume.", SCRIPT_NAME)
        return
    changed_songs = [c[0] for c in changed]
    msg = "Changed " + str(len(changed)) + " of " + str(len(songs)) + " song(s) in " \
        + str(tracklist_count(changed_songs)) + " tracklist(s).\n\nNot saved yet: save in BrawlCrate to keep it."
    copies = untouched_copies(changed_songs)
    if copies:
        msg += "\n\nThese folders have their own copies of the same tracklists, which were not changed: " \
            + ", ".join(copies)
    BrawlAPI.ShowMessage(msg, SCRIPT_NAME)

## End loader functions


# BrawlCrate shows GenericWrapper items on every node type; enable_check limits them to songs, tracklists and folders
TOOLTIP = "Set, raise / lower or scale the volume of every selected song or tracklist"
BrawlAPI.AddContextMenuItem(GenericWrapper, "", TOOLTIP, enable_check,
                            ToolStripMenuItem("Change volume...", None, change_volume_action))
BrawlAPI.AddMultiSelectContextMenuItem(GenericWrapper, "", TOOLTIP, enable_check,
                                       ToolStripMenuItem("Change volume...", None, change_volume_action))
