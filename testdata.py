"""Locate the Legend of Dragoon discs folder for the tests.

The add-on itself has no default folder (set it in Blender's preferences).
Tests take the folder from an explicit argument or the LOD_DISC_DIR
environment variable; otherwise they exit with a usage message.
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if os.path.join(_HERE, "lod_submap_importer") not in sys.path:
    sys.path.insert(0, os.path.join(_HERE, "lod_submap_importer"))


def folder(arg=None):
    path = arg or os.environ.get("LOD_DISC_DIR")
    if not path:
        sys.exit("Legend of Dragoon disc folder not set: pass it as an argument or set "
                 "LOD_DISC_DIR (the folder holding the discs or disc folders).")
    return path


def discs(arg=None):
    """List of {"path", "raw", "label"} for the Legend of Dragoon discs under the folder."""
    import lodlib
    src = folder(arg)
    found = lodlib.find_discs(src)
    if not found:
        sys.exit("No Legend of Dragoon discs found under %s (need SUBMAP/NEWROOT.RDT "
                 "and SECT/DRGN21..24.BIN in the disc images)." % src)
    return found


def after_dashdash():
    """Arguments after `--` (Blender's --python script args)."""
    argv = sys.argv
    return argv[argv.index("--") + 1:] if "--" in argv else []
