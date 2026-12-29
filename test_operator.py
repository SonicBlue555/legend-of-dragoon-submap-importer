"""Headless check: register the LoD submap add-on, scan discs, import cuts, toggles, unregister.

    blender.exe --background --python test_operator.py [-- DiscDir]
"""
import os
import sys

PROJECT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PROJECT)
for _k in list(sys.modules):
    if _k.startswith("lod_submap_importer"):
        del sys.modules[_k]

import bpy
from mathutils import Matrix, Vector

import lod_submap_importer as lod
from lod_submap_importer import lodlib
import testdata

_argv = testdata.after_dashdash()
FOLDER = testdata.folder(_argv[0] if _argv else None)
DISCS = testdata.discs(FOLDER)
BY_RAW = {d["raw"]: d for d in DISCS}
assert 0 in BY_RAW and 1 in BY_RAW, [d["raw"] for d in DISCS]
DISC1 = BY_RAW[0]["path"]
DISC2 = BY_RAW[1]["path"]

bpy.ops.wm.read_factory_settings(use_empty=True)
lod.register()
assert lod.bl_info["name"] == "Legend of Dragoon Submap Importer", lod.bl_info["name"]

# ---- source scan + picker items ------------------------------------------------
lod._scan_source(FOLDER)
assert not lod._SCAN["error"], lod._SCAN["error"]
scan_discs = lod._SCAN["discs"]
assert len(scan_discs) == len(DISCS), (len(scan_discs), len(DISCS))
by_raw = {d["raw"]: d for d in scan_discs}
assert by_raw[0]["label"] == "Disc 1 (456 maps)", by_raw[0]["label"]
assert by_raw[1]["label"] == "Disc 2 (356 maps)", by_raw[1]["label"]
if 2 in by_raw:
    assert by_raw[2]["label"] == "Disc 3 (148 maps)", by_raw[2]["label"]
if 3 in by_raw:
    assert by_raw[3]["label"] == "Disc 4 (317 maps)", by_raw[3]["label"]
print("scan:", [(d["label"], len(lod._SCAN["cuts"][d["path"]])) for d in scan_discs])


class _NS:
    def __init__(self, source=FOLDER, disc=DISC1, search="", cut=""):
        self.source = source
        self.disc = disc
        self.search = search
        self.cut = cut


ns = _NS()
disc_items = lod._disc_items(ns, bpy.context)
assert len(disc_items) == len(DISCS) and disc_items[0][0] == DISC1, disc_items
cut_items = lod._cut_items(ns, bpy.context)
assert len(cut_items) == 456, len(cut_items)
labels = {i[0]: i[1] for i in cut_items}
assert labels["0"] == "Cut 000 - 384x256 - 3 bg + 1 fg - 53 coll - 16 trans", labels["0"]
assert labels["18"] == "Cut 018 - 512x512 - 8 bg + 20 fg - 118 coll - 2 trans", labels["18"]
assert labels["12"] == "Cut 012 - 640x384 - 10 bg + 14 fg - 54 coll - 16 trans", labels["12"]
assert "59" not in labels, "empty virtual cut slots must not be listed"

# search filters by cut number, size, counts and keywords
ns.search = "018"
matched = [i[0] for i in lod._cut_items(ns, bpy.context)]
assert matched[0] == "18" and all("018" in i[1] for i in lod._cut_items(ns, bpy.context)), matched
ns.search = "018 512x512"
assert [i[0] for i in lod._cut_items(ns, bpy.context)] == ["18"]
ns.search = "512x512"
big = lod._cut_items(ns, bpy.context)
assert big and all("512x512" in i[1] for i in big), big[:3]
ns.search = "trans"
assert len(lod._cut_items(ns, bpy.context)) == 456
ns.search = "zzz-no-such-cut"
none_items = lod._cut_items(ns, bpy.context)
assert none_items == [("none", "(no cut matches)", "")], none_items
ns.search = ""

# second disc listing
ns.disc = DISC2
items2 = lod._cut_items(ns, bpy.context)
assert len(items2) == 356, len(items2)
assert items2[0][1] == "Cut 000 - 384x256 - 3 bg + 1 fg - 53 coll - 16 trans", items2[0]
assert any(i[0] == "665" for i in items2)
ns.disc = DISC1

# selection helpers keep the chosen cut across searches when still visible
ns.search = ""
ns._SEL = None
lod._SEL.update({"disc": "", "cut": "18"})
lod._scan_source(FOLDER)
ns.source = FOLDER
ns.disc = DISC1
lod._SEL["disc"] = DISC1
lod._select_cut(ns)
assert ns.cut == "18", ns.cut
ns.search = "zzz"
lod._select_cut(ns)
assert ns.cut == "none", ns.cut
ns.search = ""
lod._select_cut(ns)
assert ns.cut == "0", ns.cut  # cleared selection falls back to the first cut
print("picker items + search OK")


# ---- helpers -------------------------------------------------------------------
def _root(name):
    roots = [c for c in bpy.data.collections if c.get("lod_root") and c.name.startswith(name)]
    return roots


def _child(root, prefix):
    return next(c for c in root.children if c.name.startswith(prefix))


# ---- import cut 18 (disc 1): full decode ---------------------------------------
res = lod.import_submap(bpy.context, DISC1, 18)
assert res == {"FINISHED"}, res
scene = bpy.context.scene
roots = _root("LoD Cut 018")
assert len(roots) == 1, [c.name for c in roots]
root = roots[0]
assert root.name in scene.collection.children
cams_col, bg_col, coll_col = _child(root, "Cameras"), _child(root, "Backgrounds"), _child(root, "Collision")
cam = scene.camera
assert cam is not None and cam.name == "Cut018_Camera" and cam.name in cams_col.objects
assert cam.data.sensor_fit == "HORIZONTAL"
data = lodlib.load_scene(lodlib.Disc(DISC1), 18)
env = data["env"]
assert abs(cam.data.angle - lodlib.camera_fov_h(env["proj"])) < 1e-6
assert abs(cam["lod_projection_distance"] - env["proj"]) < 1e-6
expect = Matrix(lodlib.camera_world_matrix(env["viewpoint"], env["refpoint"], env["rot"], env["proj"]))
for r in range(4):
    for c in range(4):
        assert abs(cam.matrix_world[r][c] - expect[r][c]) < 1e-6, (r, c)
assert (scene.render.resolution_x, scene.render.resolution_y) == (384, 240)
assert abs(scene.render.pixel_aspect_x - 1.0) < 1e-6
assert abs(scene.render.pixel_aspect_y - 1.2) < 1e-6
assert abs((scene.render.resolution_x * scene.render.pixel_aspect_x)
           / (scene.render.resolution_y * scene.render.pixel_aspect_y) - 4.0 / 3.0) < 1e-6
assert scene.render.resolution_percentage == 100
assert scene.frame_start == 0 and scene.frame_end == 0

card = next(o for o in bg_col.objects if o.get("lod_bg_card"))
assert card.name == "Cut018_Background" and card.parent == cam
mat = card.data.materials[0]
tex = next(n for n in mat.node_tree.nodes if n.type == "TEX_IMAGE")
assert tex.image is not None and tuple(tex.image.size) == (512, 512), tuple(tex.image.size)
assert tex.interpolation == "Closest"
assert tex.image.packed_file is not None
assert tex.image["lod_import"] == "LoD Cut 018"
# plane size = canvas pixels * distance / projection distance
dist = -card.location.z
assert dist >= 100.0
xs = [v.co.x for v in card.data.vertices]
ys = [v.co.y for v in card.data.vertices]
assert abs((max(xs) - min(xs)) - 512 * dist / env["proj"]) < 1e-3, (max(xs) - min(xs), dist)
assert abs((max(ys) - min(ys)) - 512 * 1.2 * dist / env["proj"]) < 1e-3
assert abs(max(xs) + min(xs)) < 1e-5 and abs(max(ys) + min(ys)) < 1e-5
assert len(card.data.polygons) == 1 and card.data.uv_layers.active is not None
assert len(card.data.uv_layers.active.data) == 4

coll = next(o for o in coll_col.objects if o.get("lod_collision"))
assert coll.name == "Cut018_Collision"
assert coll.display_type == "WIRE" and coll.hide_render is False
assert coll_col.hide_render is True
mesh = coll.data
assert mesh.name == "LoD_018_collision"
assert len(mesh.vertices) == 265
assert len(mesh.polygons) == 118
assert [m.name for m in mesh.materials] == [
    "LoD_Collision", "LoD_Collision_Blocked", "LoD_Collision_Transition", "LoD_Collision_Shop"]
# collision primitive 0 is a transition -> index 2; prim 27 has flags 0 -> default 0
assert mesh.polygons[0].material_index == 2, mesh.polygons[0].material_index
assert mesh.polygons[27].material_index == 0, mesh.polygons[27].material_index
assert coll["lod_transitions"] == "prim 0 -> cut 19 (scene 34)"
assert coll["lod_cut"] == 18
# vertex positions are PSX (x, y down, z) -> Blender (x, z, -y) metres
v0 = data["tmd"].objects[0]["verts"][0]
assert (abs(mesh.vertices[0].co.x - v0[0] * 0.001) < 1e-6
        and abs(mesh.vertices[0].co.y - v0[2] * 0.001) < 1e-6
        and abs(mesh.vertices[0].co.z + v0[1] * 0.001) < 1e-6), (tuple(mesh.vertices[0].co), v0)
print("cut 18 import OK: camera, background 512x512, collision 118 prims")

# ---- N-panel / toggles ----------------------------------------------------------
assert len(cam.constraints) == 0
r = bpy.ops.lod.toggle_collision_style()
assert r == {"FINISHED"}, r
assert coll.display_type == "SOLID"
bpy.ops.lod.toggle_collision_style()
assert coll.display_type == "WIRE"
r = bpy.ops.lod.toggle_collection(collection=coll_col.name, mode="RENDER")
assert r == {"FINISHED"} and coll_col.hide_render is False
bpy.ops.lod.toggle_collection(collection=coll_col.name, mode="RENDER")
assert coll_col.hide_render is True
bpy.ops.lod.toggle_collection(collection=cam.name if False else cams_col.name, mode="VIEW")
assert cams_col.hide_viewport is True
bpy.ops.lod.toggle_collection(collection=cams_col.name, mode="VIEW")
assert cams_col.hide_viewport is False
r = bpy.ops.lod.toggle_collection(collection="NoSuchCollection", mode="VIEW")
assert r == {"CANCELLED"}, r
bpy.ops.lod.toggle_collection(collection=coll_col.name, mode="VIEW")
assert coll_col.hide_viewport is True
bpy.ops.lod.toggle_collection(collection=coll_col.name, mode="VIEW")
assert coll_col.hide_viewport is False
print("toggles OK")

# ---- re-import same cut replaces, no duplicates --------------------------------
res = lod.import_submap(bpy.context, DISC1, 18)
assert res == {"FINISHED"}, res
assert len(_root("LoD Cut 018")) == 1
names = sorted(o.name for o in bpy.data.objects)
assert names == ["Cut018_Background", "Cut018_Camera", "Cut018_Collision"], names
assert len([c for c in bpy.data.collections if c.get("lod_import") == "LoD Cut 018"]) == 4
assert len([i for i in bpy.data.images if i.get("lod_import") == "LoD Cut 018"]) == 1
assert len([m for m in bpy.data.meshes if m.get("lod_import") == "LoD Cut 018"]) == 2
assert len([m for m in bpy.data.materials if m.get("lod_import") == "LoD Cut 018"]) == 1
print("re-import replaces OK")

# ---- options: background off, collision off ------------------------------------
res = lod.import_submap(bpy.context, DISC1, 12, import_background=False)
assert res == {"FINISHED"}
r12 = _root("LoD Cut 012")[0]
assert [o.name for o in _child(r12, "Backgrounds").objects] == []
assert len(_child(r12, "Collision").objects) == 1
assert scene.camera.name == "Cut012_Camera"
# default re-import of cut 12 now has the background too
res = lod.import_submap(bpy.context, DISC1, 12)
r12 = _root("LoD Cut 012")[0]
bg12 = _child(r12, "Backgrounds")
assert len(bg12.objects) == 1
img12 = next(n for n in bg12.objects[0].data.materials[0].node_tree.nodes
             if n.type == "TEX_IMAGE").image
assert tuple(img12.size) == (640, 384), tuple(img12.size)
res = lod.import_submap(bpy.context, DISC1, 5, import_collision=False)
r5 = _root("LoD Cut 005")[0]
assert [o.name for o in _child(r5, "Collision").objects] == []
assert len(_child(r5, "Backgrounds").objects) == 1
# pack_textures=False leaves the image unpacked; the default re-import packs it
res = lod.import_submap(bpy.context, DISC1, 7, pack_textures=False)
r7 = _root("LoD Cut 007")[0]
img7 = next(n for n in _child(r7, "Backgrounds").objects[0].data.materials[0].node_tree.nodes
            if n.type == "TEX_IMAGE").image
assert img7.packed_file is None, "pack_textures=False must not pack"
res = lod.import_submap(bpy.context, DISC1, 7)
r7 = _root("LoD Cut 007")[0]
img7 = next(n for n in _child(r7, "Backgrounds").objects[0].data.materials[0].node_tree.nodes
            if n.type == "TEX_IMAGE").image
assert img7.packed_file is not None, "default import must pack the background"
print("import options OK")

# ---- operator from bpy.ops (kwargs path) ---------------------------------------
imported = bpy.ops.import_scene.lod_submap("EXEC_DEFAULT", source=FOLDER, disc=DISC1,
                                           cut="100", import_background=True,
                                           import_collision=True, pack_textures=True)
assert imported == {"FINISHED"}, imported
r100 = _root("LoD Cut 100")
assert len(r100) == 1 and scene.camera.name == "Cut100_Camera"
# stored preference is picked up by the next invoke-less run (source default)
assert lod._SCAN["source"] == FOLDER
# an empty cut slot raises from the import entry point instead of importing nothing
try:
    lod.import_submap(bpy.context, DISC1, 59)
    raise AssertionError("empty cut slot imported")
except ValueError:
    pass
# a missing source scans to a clean error message
lod._scan_source("Z:\\no-such-lod-folder")
assert lod._SCAN["discs"] == [] and "source not found" in lod._SCAN["error"], lod._SCAN
lod._scan_source(FOLDER)
assert not lod._SCAN["error"]
print("operator kwargs import OK")

# ---- disc 2 up-to-date (late) map ----------------------------------------------
res = lod.import_submap(bpy.context, DISC2, 0)
assert res == {"FINISHED"}
assert len(_root("LoD Cut 000")) == 1
assert scene.camera.name == "Cut000_Camera"
assert (scene.render.resolution_x, scene.render.resolution_y) == (384, 240)
print("disc 2 cut 0 OK")

# ---- panel + menu registered ---------------------------------------------------
assert hasattr(bpy.types, "LOD_PT_import")
assert hasattr(bpy.types, "LOD_OT_toggle_collection")

# cleanup + unregister
for d in lod._DISCS.values():
    d.close()
lod.unregister()
assert not hasattr(bpy.types, "LOD_PT_import")
print("OPERATOR TEST PASSED")
