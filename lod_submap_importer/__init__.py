bl_info = {
    "name": "Legend of Dragoon Submap Importer",
    "author": "SonicBlue",
    "version": (0, 1, 0),
    "blender": (4, 2, 0),
    "location": "File > Import > Legend of Dragoon Submap",
    "description": "Import Legend of Dragoon submap backgrounds, game camera and collision "
                   "from the PSX disc images",
    "doc_url": "",
    "category": "Import-Export",
}

import math
import os
import struct

import bpy
from bpy.props import StringProperty, EnumProperty, BoolProperty
from mathutils import Matrix

from . import lodlib


# ---------------------------------------------------------------------------
# Add-on preferences
# ---------------------------------------------------------------------------

class LODPreferences(bpy.types.AddonPreferences):
    bl_idname = __name__

    source_path: StringProperty(
        name="Source (Folder / Disc Image)",
        description="Legend of Dragoon game folder or disc image used by the Import Submap picker",
        subtype="DIR_PATH",
        default="",
    )

    def draw(self, context):
        self.layout.prop(self, "source_path")


# ---------------------------------------------------------------------------
# Source scanning + picker state
# ---------------------------------------------------------------------------

_DISCS = {}      # path -> lodlib.Disc (kept open while scanning / importing)
_SCAN = {"source": "", "error": "", "discs": [], "cuts": {}}
_SEL = {"disc": "", "cut": ""}


def _close_discs():
    for disc in _DISCS.values():
        try:
            disc.close()
        except Exception:
            pass
    _DISCS.clear()


def _open_disc(path):
    disc = _DISCS.get(path)
    if disc is None:
        disc = lodlib.Disc(path)
        _DISCS[path] = disc
    return disc


def _cut_label(s):
    return (f"Cut {s['cut']:03d} - {s['w']}x{s['h']} - "
            f"{s['nbg']} bg + {s['nfg']} fg - {s['collision']} coll - {s['transitions']} trans")


def _scan_source(source):
    """Scan `source` for Legend of Dragoon discs and their submap cuts."""
    _close_discs()
    _SCAN.update({"source": source, "error": "", "discs": [], "cuts": {}})
    if not source:
        _SCAN["error"] = "set the Legend of Dragoon game folder, or a disc image (.cue/.bin/.iso)"
        return
    if not os.path.exists(source):
        _SCAN["error"] = f"source not found: {source}"
        return
    try:
        found = lodlib.find_discs(source)
    except (OSError, ValueError) as exc:
        _SCAN["error"] = str(exc)
        return
    if not found:
        _SCAN["error"] = ("no Legend of Dragoon discs found (need SUBMAP/NEWROOT.RDT and "
                          "SECT/DRGN21..24.BIN on the image)")
        return
    try:
        for d in found:
            disc = _open_disc(d["path"])
            cuts = []
            for cut in disc.cuts():
                s = disc.summary(cut)
                if s is not None:
                    cuts.append(s)
            _SCAN["cuts"][d["path"]] = cuts
            _SCAN["discs"].append({
                "path": d["path"], "raw": d["raw"],
                "label": f"Disc {d['raw'] + 1} ({len(cuts)} maps)",
            })
    except (OSError, ValueError, struct.error) as exc:
        _SCAN["error"] = f"failed to read disc: {exc}"
        _SCAN["discs"] = []
        _SCAN["cuts"] = {}


def _cut_list(disc_path, search):
    cuts = _SCAN["cuts"].get(disc_path) or []
    terms = [t for t in (search or "").lower().split() if t]
    if not terms:
        return cuts
    out = []
    for s in cuts:
        hay = (f"cut {s['cut']} {s['cut']:03d} {s['w']}x{s['h']} "
               f"{s['nbg']} bg {s['nfg']} fg {s['collision']} coll {s['transitions']} trans").lower()
        if all(t in hay for t in terms):
            out.append(s)
    return out


def _autoscan(self):
    src = getattr(self, "source", "") or ""
    src = bpy.path.abspath(src) if src else ""
    if src != _SCAN["source"]:
        _scan_source(src)
    return src


def _effective_disc(self):
    disc = getattr(self, "disc", "") or ""
    if disc in _SCAN.get("cuts", {}):
        return disc
    discs = _SCAN.get("discs") or []
    return discs[0]["path"] if discs else ""


def _cut_rows(self):
    _autoscan(self)
    return _cut_list(_effective_disc(self), getattr(self, "search", ""))


def _disc_items(self, context):
    _autoscan(self)
    discs = _SCAN.get("discs") or []
    return [(d["path"], d["label"], d["path"]) for d in discs] or [("none", "(no disc)", "")]


def _cut_items(self, context):
    rows = _cut_rows(self)
    return [(str(s["cut"]), _cut_label(s), "") for s in rows] or [("none", "(no cut matches)", "")]


def _pick_disc(self):
    discs = _SCAN.get("discs") or []
    paths = [d["path"] for d in discs]
    target = _SEL["disc"] if _SEL["disc"] in paths else (paths[0] if paths else "none")
    _SEL["disc"] = target if target != "none" else ""
    if getattr(self, "disc", None) != target:
        try:
            self.disc = target
        except Exception:
            pass


def _select_cut(self):
    rows = _cut_list(_effective_disc(self), getattr(self, "search", ""))
    if not rows:
        _SEL["cut"] = ""
        try:
            self.cut = "none"
        except Exception:
            pass
        return
    codes = [str(s["cut"]) for s in rows]
    target = _SEL["cut"] if _SEL["cut"] in codes else codes[0]
    _SEL["cut"] = target
    if getattr(self, "cut", None) != target:
        try:
            self.cut = target
        except Exception:
            pass


def _disc_changed(self, context):
    value = getattr(self, "disc", "")
    if value and value != "none":
        _SEL["disc"] = value
    _select_cut(self)


def _search_changed(self, context):
    _select_cut(self)


def _cut_changed(self, context):
    value = getattr(self, "cut", "")
    if value and value != "none":
        _SEL["cut"] = value


def _source_changed(self, context):
    _scan_source(bpy.path.abspath(self.source) if self.source else "")
    _pick_disc(self)
    _select_cut(self)


def _ensure_source(self):
    source = bpy.path.abspath(self.source) if self.source else ""
    if source != _SCAN["source"] or (not _SCAN["discs"] and not _SCAN["error"]):
        _source_changed(self, None)
    return source


def _selected_summary(self):
    disc = getattr(self, "disc", "")
    if disc not in _SCAN["cuts"]:
        disc = _effective_disc(self)
    cuts = _SCAN["cuts"].get(disc, [])
    code = getattr(self, "cut", "")
    for s in cuts:
        if str(s["cut"]) == code:
            return s
    return None


# ---------------------------------------------------------------------------
# Import operator (searchable picker dialog)
# ---------------------------------------------------------------------------

class LOD_OT_import_submap(bpy.types.Operator):
    bl_idname = "import_scene.lod_submap"
    bl_label = "Import Legend of Dragoon Submap"
    bl_description = ("Pick a Legend of Dragoon submap cut from the game folder or disc image: "
                      "background, game camera and collision")
    bl_options = {"REGISTER", "UNDO"}

    source: StringProperty(
        name="Source (Folder / Disc Image)",
        subtype="DIR_PATH",
        description="Legend of Dragoon game folder (with the disc folders/images), a disc "
                    "folder holding one .cue/.bin/.iso, or a disc image (.cue/.bin/.iso)",
        update=_source_changed,
    )
    disc: EnumProperty(name="Disc", items=_disc_items, description="Disc to list cuts from",
                       update=_disc_changed)
    search: StringProperty(
        name="Search",
        description="Filter the cut list (cut number, size like 512x512, 'bg', 'coll', 'trans')",
        options={"TEXTEDIT_UPDATE"},
        update=_search_changed,
    )
    cut: EnumProperty(name="Cut", items=_cut_items, description="Submap cut to import",
                      update=_cut_changed)
    import_background: BoolProperty(
        name="Import Background", default=True,
        description="Compose the TIM background tiles and foreground cutouts into a backdrop card")
    import_collision: BoolProperty(
        name="Import Collision", default=True,
        description="Import the TMD collision mesh with blocked / transition / shop faces coloured")
    pack_textures: BoolProperty(
        name="Pack Background into .blend", default=True,
        description="Pack the composed background image into the .blend file")

    def invoke(self, context, event):
        addon = context.preferences.addons.get(__name__)
        if not self.source and addon and addon.preferences.source_path:
            self.source = addon.preferences.source_path
        _ensure_source(self)
        _pick_disc(self)
        _select_cut(self)
        return context.window_manager.invoke_props_dialog(self, width=560)

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "source", text="Source")
        if _SCAN["error"]:
            layout.label(text=_SCAN["error"], icon="ERROR")
        elif not _SCAN["discs"]:
            layout.label(text="Set the game folder or a disc image (.cue/.bin/.iso)", icon="INFO")
        discs = _SCAN.get("discs") or []
        row = layout.row()
        row.enabled = len(discs) > 1
        row.prop(self, "disc", text="Disc")
        layout.prop(self, "search", text="Search", icon="VIEWZOOM")
        layout.prop(self, "cut", text="Cut")
        info = _selected_summary(self)
        if info:
            layout.label(text=(f"Canvas {info['w']}x{info['h']}, {info['tims']} TIMs, "
                               f"{info['collision']} collision prims, "
                               f"{info['transitions']} transitions"), icon="INFO")
        else:
            layout.label(text="No cut selected", icon="INFO")
        col = layout.column(align=True)
        col.prop(self, "import_background")
        col.prop(self, "import_collision")
        col.prop(self, "pack_textures")

    def execute(self, context):
        _ensure_source(self)
        if _SCAN["error"]:
            self.report({"ERROR"}, _SCAN["error"])
            return {"CANCELLED"}
        disc_path = getattr(self, "disc", "")
        if not disc_path or disc_path == "none":
            self.report({"ERROR"}, "No disc selected")
            return {"CANCELLED"}
        if not self.cut or self.cut == "none":
            self.report({"ERROR"}, "No cut selected")
            return {"CANCELLED"}
        addon = context.preferences.addons.get(__name__)
        if addon is not None:
            try:
                addon.preferences.source_path = self.source
            except Exception:
                pass
        try:
            return import_submap(context, disc_path, int(self.cut),
                                 import_background=self.import_background,
                                 import_collision=self.import_collision,
                                 pack_textures=self.pack_textures, operator=self)
        except (OSError, ValueError, KeyError, struct.error) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}


# ---------------------------------------------------------------------------
# Blender data helpers
# ---------------------------------------------------------------------------

def _report(operator, level, msg):
    if operator is not None:
        operator.report({level}, msg)
    else:
        print(f"LoD importer [{level}]: {msg}")


def _clear_import(root_name):
    """Re-importing a cut replaces its previous objects and orphaned data blocks."""
    for obj in list(bpy.data.objects):
        if obj.get("lod_import") == root_name:
            bpy.data.objects.remove(obj, do_unlink=True)
    while True:
        doomed = [c for c in bpy.data.collections
                  if c.get("lod_import") == root_name and not c.children]
        if not doomed:
            break
        for c in doomed:
            bpy.data.collections.remove(c)
    for store in (bpy.data.cameras, bpy.data.meshes, bpy.data.materials, bpy.data.images):
        for block in list(store):
            if block.get("lod_import") == root_name and block.users == 0:
                store.remove(block)


def _background_image(name, w, h, rgba, root_name, pack=True):
    """Create an sRGB image from top-first RGBA bytes (packed into the .blend if asked)."""
    import numpy as np
    arr = np.empty((h, w, 4), dtype=np.float32)
    rows = np.frombuffer(rgba, dtype=np.uint8).reshape(h, w, 4)[::-1]
    arr[:, :, :] = rows.astype(np.float32) / 255.0
    arr[:, :, 3] = 1.0
    img = bpy.data.images.new(name, width=w, height=h, alpha=True)
    img.pixels.foreach_set(arr.ravel())
    img["lod_import"] = root_name
    if pack:
        # Pack before touching colorspace_settings: changing the colorspace resets
        # a generated image's buffer, which makes pack() silently keep it GENERATED.
        try:
            img.pack()
        except Exception:
            pass
    img.colorspace_settings.name = "sRGB"
    return img


def _emission_material(name, image, root_name):
    mat = bpy.data.materials.new(name)
    mat["lod_import"] = root_name
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    tex = nodes.new("ShaderNodeTexImage")
    tex.image = image
    tex.interpolation = "Closest"
    emit = nodes.new("ShaderNodeEmission")
    out = nodes.get("Material Output")
    if out is None:
        out = nodes.new("ShaderNodeOutputMaterial")
    links.new(tex.outputs["Color"], emit.inputs["Color"])
    links.new(emit.outputs["Emission"], out.inputs["Surface"])
    mat.diffuse_color = (0.02, 0.02, 0.02, 1.0)
    return mat


def _add_background_card(cam_obj, image, canvas, proj, dist, root_name, cut):
    """Backdrop plane parented to the camera at `dist` metres.

    Submaps run at 384x240 with non-square pixels (4:3 display). The game draws
    the composed canvas 1:1 in that framebuffer, centred: 384 canvas pixels
    span the frame width and 240 canvas pixels the frame height, with the
    vertical pixel being pixel_aspect_y (1.2) times as tall. At `dist` the frame
    is 384 * dist / proj metres wide, so the plane is canvas_w * dist / proj
    wide and canvas_h * 1.2 * dist / proj tall.
    """
    w_px, h_px = canvas
    px_w = dist / float(proj)
    px_h = px_w * lodlib.PIXEL_ASPECT_Y
    w = w_px * px_w
    h = h_px * px_h
    name = f"LoD_{cut:03d}_bg"
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([(-w * 0.5, -h * 0.5, 0.0), (w * 0.5, -h * 0.5, 0.0),
                      (w * 0.5, h * 0.5, 0.0), (-w * 0.5, h * 0.5, 0.0)],
                     [], [(0, 1, 2, 3)])
    uv_layer = mesh.uv_layers.new(name="UVMap")
    for loop_i, uv in zip(mesh.polygons[0].loop_indices, ((0, 0), (1, 0), (1, 1), (0, 1))):
        uv_layer.data[loop_i].uv = uv
    mesh.materials.append(_emission_material(name + "_mat", image, root_name))
    mesh["lod_import"] = root_name
    obj = bpy.data.objects.new(f"Cut{cut:03d}_Background", mesh)
    obj["lod_import"] = root_name
    obj["lod_bg_card"] = True
    obj.parent = cam_obj
    obj.location = (0.0, 0.0, -dist)
    return obj


_COLLISION_MATS = (
    ("LoD_Collision", (0.62, 0.68, 0.78, 1.0)),
    ("LoD_Collision_Blocked", (0.90, 0.12, 0.12, 1.0)),
    ("LoD_Collision_Transition", (0.10, 0.85, 0.25, 1.0)),
    ("LoD_Collision_Shop", (0.95, 0.72, 0.10, 1.0)),
)


def _collision_materials():
    mats = []
    for name, color in _COLLISION_MATS:
        mat = bpy.data.materials.get(name)
        if mat is None:
            mat = bpy.data.materials.new(name)
            mat.diffuse_color = color
            mat.use_nodes = True
            bsdf = mat.node_tree.nodes.get("Principled BSDF")
            if bsdf is not None:
                bsdf.inputs["Base Color"].default_value = color
                bsdf.inputs["Roughness"].default_value = 0.9
        mats.append(mat)
    return mats


def _transition_lines(transitions):
    lines = []
    for prim in sorted(transitions):
        tr = transitions[prim]
        if tr["transition"]:
            lines.append(f"prim {prim} -> cut {tr['cut']} (scene {tr['scene']})")
        elif tr["blocked"]:
            lines.append(f"prim {prim} blocked")
        elif tr["shop"]:
            lines.append(f"prim {prim} shop/inn")
    return lines


def _build_collision(cut, data, root_name):
    obj0 = data["tmd"].objects[0]
    verts = [lodlib.to_blender(v) for v in obj0["verts"]]
    faces = []
    mat_indices = []
    transitions = data["transitions"]
    for info in data["collision"]:
        prim = obj0["prims"][info["prim"]]
        idx = lodlib.Tmd.face_indices(prim)
        if len(set(idx)) < 3:
            continue
        faces.append(tuple(idx))
        tr = transitions.get(info["prim"])
        if tr is not None and tr["blocked"]:
            mat_indices.append(1)
        elif tr is not None and tr["transition"]:
            mat_indices.append(2)
        elif tr is not None and tr["shop"]:
            mat_indices.append(3)
        else:
            mat_indices.append(0)
    name = f"LoD_{cut:03d}_collision"
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    mesh["lod_import"] = root_name
    for mat in _collision_materials():
        mesh.materials.append(mat)
    for poly, mi in zip(mesh.polygons, mat_indices):
        poly.material_index = mi
        poly.use_smooth = False
    mesh.validate()
    obj = bpy.data.objects.new(f"Cut{cut:03d}_Collision", mesh)
    obj["lod_import"] = root_name
    obj["lod_collision"] = True
    obj["lod_cut"] = cut
    lines = _transition_lines(transitions)
    if lines:
        obj["lod_transitions"] = "\n".join(lines)
    obj.display_type = "WIRE"
    return obj


# ---------------------------------------------------------------------------
# Import entry point
# ---------------------------------------------------------------------------

def import_submap(context, disc_path, cut, import_background=True, import_collision=True,
                  pack_textures=True, operator=None, foregrounds=True):
    """Import one Legend of Dragoon submap cut into the current scene."""
    disc = _open_disc(disc_path)
    data = disc.load_cut(cut)
    if data is None:
        raise ValueError(f"cut {cut} has no submap on this disc")
    env = data["env"]
    bg = None
    if import_background:
        bg = lodlib.compose_background(env, data["tims"], foregrounds=foregrounds)
        if bg is None:
            _report(operator, "WARNING", "No background tiles in this cut")

    root_name = f"LoD Cut {cut:03d}"
    _clear_import(root_name)
    scene = context.scene
    root = bpy.data.collections.new(root_name)
    root["lod_import"] = root_name
    root["lod_root"] = True
    root["lod_cut"] = cut
    scene.collection.children.link(root)
    col_cam = bpy.data.collections.new("Cameras")
    col_bg = bpy.data.collections.new("Backgrounds")
    col_coll = bpy.data.collections.new("Collision")
    for col in (col_cam, col_bg, col_coll):
        col["lod_import"] = root_name
        root.children.link(col)

    # Camera: 384x240 submap display (4:3 non-square pixels), GTE H = proj:
    # horizontal FOV 2*atan(192/proj), vertical 2*atan(144/proj) via pixel aspect 1.2.
    cam_name = f"Cut{cut:03d}_Camera"
    cam_data = bpy.data.cameras.new(cam_name)
    cam_data["lod_import"] = root_name
    cam_data.sensor_fit = "HORIZONTAL"
    cam_data.angle = lodlib.camera_fov_h(env["proj"])
    cam_data.clip_start = 0.05
    cam_obj = bpy.data.objects.new(cam_name, cam_data)
    cam_obj["lod_import"] = root_name
    cam_obj["lod_camera"] = True
    cam_obj["lod_cut"] = cut
    cam_obj["lod_projection_distance"] = env["proj"]
    cam_obj.matrix_world = Matrix(lodlib.camera_world_matrix(
        env["viewpoint"], env["refpoint"], env["rot"], env["proj"]))
    col_cam.objects.link(cam_obj)

    collision_obj = None
    max_dist = 0.0
    if import_collision and data["collision"]:
        collision_obj = _build_collision(cut, data, root_name)
        col_coll.objects.link(collision_obj)
        eye = lodlib.to_blender(env["viewpoint"])
        for v in collision_obj.data.vertices:
            d = math.sqrt((v.co.x - eye[0]) ** 2 + (v.co.y - eye[1]) ** 2 +
                          (v.co.z - eye[2]) ** 2)
            if d > max_dist:
                max_dist = d
        col_coll.hide_render = True

    # Backdrop sits behind all collision geometry (1:1 pixel mapping at its plane).
    dist = max(100.0, max_dist * 2.0) if max_dist > 0.0 else 100.0
    cam_data.clip_end = dist + 500.0
    bg_obj = None
    if bg is not None:
        image = _background_image(f"LoD_{cut:03d}_bg", bg["w"], bg["h"], bg["rgba"],
                                  root_name, pack=pack_textures)
        bg_obj = _add_background_card(cam_obj, image, (bg["w"], bg["h"]), env["proj"],
                                      dist, root_name, cut)
        col_bg.objects.link(bg_obj)

    scene.camera = cam_obj
    scene.render.resolution_x = lodlib.SCREEN_W
    scene.render.resolution_y = lodlib.SCREEN_H
    scene.render.resolution_percentage = 100
    scene.render.pixel_aspect_x = 1.0
    scene.render.pixel_aspect_y = lodlib.PIXEL_ASPECT_Y
    scene.frame_start = 0
    scene.frame_end = 0
    scene.frame_set(0)

    parts = [f"camera H={env['proj']}"]
    if bg_obj is not None:
        parts.append(f"background {bg['w']}x{bg['h']}")
        if bg["missing"]:
            parts.append(f"{len(bg['missing'])} unmatched tiles")
    if collision_obj is not None:
        parts.append(f"{len(data['collision'])} collision prims")
    _report(operator, "INFO", f"Imported cut {cut:03d}: " + ", ".join(parts))
    return {"FINISHED"}


# ---------------------------------------------------------------------------
# N-panel: visibility + collision style toggles
# ---------------------------------------------------------------------------

class LOD_OT_toggle_collection(bpy.types.Operator):
    bl_idname = "lod.toggle_collection"
    bl_label = "Toggle Collection Visibility"
    bl_description = "Toggle this collection in the viewport or render"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}

    collection: StringProperty(name="Collection")
    mode: StringProperty(name="Mode", default="VIEW")

    def execute(self, context):
        coll = bpy.data.collections.get(self.collection)
        if coll is None:
            self.report({"WARNING"}, f"Collection not found: {self.collection}")
            return {"CANCELLED"}
        if self.mode == "RENDER":
            coll.hide_render = not coll.hide_render
        else:
            coll.hide_viewport = not coll.hide_viewport
        return {"FINISHED"}


class LOD_OT_toggle_collision_style(bpy.types.Operator):
    bl_idname = "lod.toggle_collision_style"
    bl_label = "Toggle Collision Style"
    bl_description = "Switch the collision meshes between wireframe and solid surfaces"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        objs = [o for o in context.scene.objects if o.get("lod_collision")]
        if not objs:
            self.report({"WARNING"}, "No LoD collision objects in this scene")
            return {"CANCELLED"}
        solid = any(o.display_type == "WIRE" for o in objs)
        for o in objs:
            o.display_type = "SOLID" if solid else "WIRE"
        self.report({"INFO"}, "Collision solid" if solid else "Collision wireframe")
        return {"FINISHED"}


class LOD_PT_import(bpy.types.Panel):
    bl_label = "LoD Submap Import"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "LoD"

    def draw(self, context):
        layout = self.layout
        layout.label(text="Legend of Dragoon submap import")
        layout.operator("import_scene.lod_submap", text="Import Submap...", icon="IMPORT")
        layout.operator("lod.toggle_collision_style", text="Toggle Collision Style",
                        icon="SHADING_WIRE")
        for root in [c for c in bpy.data.collections if c.get("lod_root")]:
            box = layout.box()
            box.label(text=root.name)
            for child in root.children:
                row = box.row(align=True)
                row.label(text=child.name)
                view = row.operator(
                    "lod.toggle_collection", text="", emboss=False,
                    icon="RESTRICT_VIEW_OFF" if not child.hide_viewport else "RESTRICT_VIEW_ON")
                view.collection = child.name
                view.mode = "VIEW"
                render = row.operator(
                    "lod.toggle_collection", text="", emboss=False,
                    icon="RESTRICT_RENDER_OFF" if not child.hide_render else "RESTRICT_RENDER_ON")
                render.collection = child.name
                render.mode = "RENDER"
        addon = context.preferences.addons.get(__name__)
        if addon is not None:
            box = layout.box()
            box.label(text="Default Source")
            box.prop(addon.preferences, "source_path")


classes = (
    LOD_OT_import_submap,
    LOD_OT_toggle_collection,
    LOD_OT_toggle_collision_style,
    LOD_PT_import,
    LODPreferences,
)


def menu_func_import(self, context):
    self.layout.operator(LOD_OT_import_submap.bl_idname, text="Legend of Dragoon Submap...")


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.TOPBAR_MT_file_import.append(menu_func_import)


def unregister():
    bpy.types.TOPBAR_MT_file_import.remove(menu_func_import)
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
    _close_discs()


if __name__ == "__main__":
    register()
