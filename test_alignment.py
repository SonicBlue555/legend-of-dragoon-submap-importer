"""Headless alignment check: the Blender camera must project the collision
vertices exactly like the game's camera. Submaps run at 384x240 (SMap.tick
resizeDisplay(384, 240)): GTE focal H = proj on the 384-wide frame, view-space
Y scaled by 5/6 (GsInitGraph aspect for 4:3 non-square pixels) and pixel aspect
1.2, i.e. horizontal FOV 2*atan(192/proj) and vertical 2*atan(144/proj).
The backdrop card must map 1 canvas pixel to 1 display pixel (centered, unscaled).

    blender.exe --background --python test_alignment.py [-- DiscDir]
"""
import math
import os
import sys

PROJECT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PROJECT)
for _k in list(sys.modules):
    if _k.startswith("lod_submap_importer"):
        del sys.modules[_k]

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

import lod_submap_importer as lod
from lod_submap_importer import lodlib
import testdata

_argv = testdata.after_dashdash()
FOLDER = testdata.folder(_argv[0] if _argv else None)
DISCS = {d["raw"]: d["path"] for d in testdata.discs(FOLDER)}
CASES = [(0, c) for c in (0, 5, 9, 11, 12, 13, 15, 18, 100)]
if 1 in DISCS:
    CASES += [(1, 0), (1, 665)]
if 2 in DISCS:
    CASES += [(2, 327)]
if 3 in DISCS:
    CASES += [(3, 201)]


def check(raw, cut):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    path = DISCS[raw]
    res = lod.import_submap(bpy.context, path, cut)
    assert res == {"FINISHED"}, res
    scene = bpy.context.scene
    bpy.context.view_layer.update()
    cam = scene.camera
    data = lodlib.load_scene(lodlib.Disc(path), cut)
    env = data["env"]
    W, H = lodlib.SCREEN_W, lodlib.SCREEN_H
    assert (scene.render.resolution_x, scene.render.resolution_y) == (W, H)

    # camera orientation: look-at target on the optical axis
    co = world_to_camera_view(scene, cam, Vector(lodlib.to_blender(env["refpoint"])))
    ex, ey = co.x * W, (1.0 - co.y) * H
    assert abs(ex - W / 2) < 0.02 and abs(ey - H / 2) < 0.02, (raw, cut, ex, ey)

    # every collision vertex: game projection vs Blender camera projection
    max_err = 0.0
    checked = 0
    for v in data["tmd"].objects[0]["verts"]:
        g = lodlib.project_point(v, env["viewpoint"], env["refpoint"], env["rot"], env["proj"])
        if g is None:
            continue
        co = world_to_camera_view(scene, cam, Vector(lodlib.to_blender(v)))
        px, py = co.x * W, (1.0 - co.y) * H
        if not (0 <= px <= W and 0 <= py <= H):
            continue
        max_err = max(max_err, abs(px - g[0]), abs(py - g[1]))
        checked += 1
        if max_err > 1.0:
            break
    assert checked > 0, (raw, cut, "no collision vertices in frame")
    assert max_err < 0.05, (raw, cut, max_err)

    # backdrop card: canvas pixels *D/proj wide, * 1.2 that per row tall, centred
    card = next(o for o in bpy.data.objects if o.get("lod_bg_card"))
    bg = data["background"]
    dist = -card.location.z
    xs = [v.co.x for v in card.data.vertices]
    ys = [v.co.y for v in card.data.vertices]
    pw = (max(xs) - min(xs)) / bg["w"]
    ph = (max(ys) - min(ys)) / bg["h"]
    assert abs(pw - dist / env["proj"]) < 1e-4, (pw, dist / env["proj"])
    assert abs(ph - 1.2 * dist / env["proj"]) < 1e-4, (ph, dist / env["proj"])
    assert abs(max(xs) + min(xs)) < 1e-4 and abs(max(ys) + min(ys)) < 1e-4
    # 384x240 frame size at the card plane (pixel aspect 1.2 -> 4:3 frame)
    assert abs(cam.data.angle - lodlib.camera_fov_h(env["proj"])) < 1e-6
    assert abs(scene.render.pixel_aspect_y - lodlib.PIXEL_ASPECT_Y) < 1e-6
    frame_w = 2.0 * dist * math.tan(cam.data.angle * 0.5)
    frame_h = frame_w * (H * scene.render.pixel_aspect_y) / (W * scene.render.pixel_aspect_x)
    assert abs(frame_w - W * pw) < 1e-3, (frame_w, W * pw)
    assert abs(frame_h - H * ph) < 1e-3, (frame_h, H * ph)
    print("disc %d cut %03d: %d verts in frame, max error %.4f px, card %dx%d px" % (
        raw + 1, cut, checked, max_err, bg["w"], bg["h"]))
    return max_err


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    lod.register()
    errs = [check(raw, cut) for raw, cut in CASES]
    lod.unregister()
    print("ALIGNMENT TEST PASSED: max error %.4f px" % max(errs))
    assert max(errs) < 0.05


if __name__ == "__main__":
    main()
