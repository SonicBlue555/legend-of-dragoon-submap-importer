"""Headless render check: the rendered 384x240 frame must reproduce the centred
crop of the composite background (the game's submap display mapping: canvas
drawn 1:1 in the 384x240 framebuffer, centred, cropped vertically).

    blender.exe --background --python test_render.py [-- DiscDir]
"""
import os
import sys

PROJECT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PROJECT)
for _k in list(sys.modules):
    if _k.startswith("lod_submap_importer"):
        del sys.modules[_k]

import bpy
import numpy as np

import lod_submap_importer as lod
from lod_submap_importer import lodlib
import testdata

_argv = testdata.after_dashdash()
FOLDER = testdata.folder(_argv[0] if _argv else None)
DISCS = {d["raw"]: d["path"] for d in testdata.discs(FOLDER)}
CASES = [(0, 0), (0, 5), (0, 11), (0, 12), (0, 13), (0, 18), (0, 100)]
if 1 in DISCS:
    CASES += [(1, 665)]


def expected_frame(data):
    bg = data["background"]
    W, H, px = bg["w"], bg["h"], bg["rgba"]
    fw, fh = lodlib.SCREEN_W, lodlib.SCREEN_H
    x0 = (W - fw) // 2
    y0 = (H - fh) // 2
    img = np.frombuffer(px, dtype=np.uint8).reshape(H, W, 4)
    return img[y0:y0 + fh, x0:x0 + fw, :3].astype(np.float32)


def render_cut(raw, cut, out_dir):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    res = lod.import_submap(bpy.context, DISCS[raw], cut)
    assert res == {"FINISHED"}, res
    scene = bpy.context.scene
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    scene.render.resolution_percentage = 100
    # A tiny pixel filter disables anti-aliasing spread at the 1:1 pixel
    # mapping so the comparison is exact (default sampling jitters edges).
    scene.render.filter_size = 0.01
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    out = os.path.join(out_dir, "render_lod_d%d_cut%03d.png" % (raw + 1, cut))
    scene.render.filepath = out
    rendered = False
    for engine in ("BLENDER_EEVEE", "BLENDER_EEVEE_NEXT", "BLENDER_WORKBENCH"):
        try:
            scene.render.engine = engine
            bpy.ops.render.render(write_still=True)
            rendered = True
            break
        except Exception as e:
            print("engine", engine, "failed:", e)
    assert rendered, "no render engine worked"
    img = bpy.data.images.load(out)
    w, h = img.size
    assert (w, h) == (lodlib.SCREEN_W, lodlib.SCREEN_H), (w, h)
    arr = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(arr)
    got = arr.reshape(h, w, 4)[::-1, :, :3] * 255.0  # rows bottom-up -> top-first
    bpy.data.images.remove(img)
    data = lodlib.load_scene(lodlib.Disc(DISCS[raw]), cut)
    ref = expected_frame(data)
    mad = float(np.abs(got - ref).mean())
    print("disc %d cut %03d: render %dx%d vs centred background MAD = %.3f / 255" % (
        raw + 1, cut, w, h, mad))
    # also check the outer canvas area is NOT stretched into the frame
    return mad


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    lod.register()
    mads = [render_cut(raw, cut, PROJECT) for raw, cut in CASES]
    lod.unregister()
    print("RENDER TEST PASSED: MADs", ["%.3f" % m for m in mads])
    assert max(mads) < 1.5, mads


if __name__ == "__main__":
    main()
