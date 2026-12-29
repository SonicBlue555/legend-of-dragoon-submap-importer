"""Self-checks for lodlib against the real Legend of Dragoon discs.

Run with any Python 3 (no Blender needed):
    python test_lodlib.py [path-to-discs-folder]
"""
import hashlib
import math
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "lod_submap_importer"))
import lodlib
import testdata


def approx(a, b, tol=1e-3):
    return abs(a - b) <= tol


def cyan_pixels(rgba):
    return sum(1 for i in range(0, len(rgba), 4)
               if rgba[i] < 8 and rgba[i + 1] > 240 and rgba[i + 2] > 240)


def synthetic_tests():
    # --- MRG: real, duplicate, virtual alias and empty entries ---------------
    blob = bytearray(64)
    blob[0:4] = b"MRG\x1a"
    struct.pack_into("<I", blob, 4, 4)
    # entry 0: offset 48, size 4 ; entry 1: virtual alias of 0 ; entry 2: empty ;
    # entry 3: offset 56, size 3
    struct.pack_into("<IIIIIIII", blob, 8, 48, 4, 48, 0, 99, 0, 56, 3)
    blob[48:52] = b"ABCD"
    blob[56:59] = b"xyz"
    m = lodlib.Mrg(bytes(blob))
    assert m.count == 4
    assert m.get(0) == (48, 4) and m.blob(0) == b"ABCD"
    assert m.get(1) == (48, 4) and m.blob(1) == b"ABCD", "virtual alias resolves to parent"
    assert m.blob(2) is None, "no-parent zero entry is empty"
    assert m.blob(3) == b"xyz"
    assert m.get(99) is None and m.blob(-1) is None
    # sector aligned: offsets are 0x800 sectors and virtual aliases do not match
    sec = bytearray(8 + 2 * 8 + 0x800)
    sec[0:4] = b"MRG\x1a"
    struct.pack_into("<I", sec, 4, 2)
    struct.pack_into("<IIII", sec, 8, 1, 5, 1, 0)
    sec[0x800:0x805] = b"HELLO"
    ms = lodlib.Mrg(bytes(sec), sector_aligned=True)
    assert ms.get(0) == (0x800, 5)
    assert ms.blob(0) == b"HELLO"
    assert ms.blob(1) is None
    for bad in (b"", b"MRG\x1a", b"XXXX" + bytes(8)):
        try:
            lodlib.Mrg(bad)
            raise AssertionError("bad MRG accepted")
        except ValueError:
            pass
    print("MRG synthetic OK")

    # --- NEWROOT cut mapping ------------------------------------------------
    nr = bytearray(0x2000 + 0x40)
    struct.pack_into("<HHhH", nr, 0, 0x0000, 0x2005, 0, 2)   # cut 0: early disc 0, late disc 1
    struct.pack_into("<HHhH", nr, 8, 0x2003, 0xEFFF, 8, 1)   # cut 1: early disc 1, late none
    struct.pack_into("<HHhH", nr, 16, 0x4007, 0xC000, -1, 0)  # cut 2: no map on discs 0-1
    struct.pack_into("<HHhH", nr, 24, 0x0002, 0x2002, 16, 0)  # cut 3: early on 0 and late on 1
    struct.pack_into("<II", nr, 0x2000, 0x1C811010, 0x00000008)
    root = lodlib.NewRoot(bytes(nr))
    assert root.map_for_cut(0, 0) == (0, 0 * 3 + 4)
    assert root.map_for_cut(0, 1) == (1, 5 * 3 + 4)
    assert root.map_for_cut(0, 2) is None
    assert root.map_for_cut(1, 1) == (1, 3 * 3 + 4)
    assert root.map_for_cut(2, 0) is None
    assert root.map_for_cut(3, 0) == (0, 2 * 3 + 4)
    assert root.map_for_cut(3, 1) == (1, 2 * 3 + 4)
    assert root.collision_entries(0) == [0x1C811010, 8]
    assert root.collision_entries(2) == []
    tr = lodlib.parse_transition_words([0x1C811010, 0x00000008])
    assert tr[4]["transition"] and tr[4]["cut"] == 114 and tr[4]["scene"] == 1
    assert tr[4]["flags"] == 0x10 and not tr[4]["blocked"]
    assert tr[0]["blocked"] and not tr[0]["transition"] and tr[0]["flags"] == 8
    print("NEWROOT + transitions synthetic OK")

    # --- TMD packet sizes / face indices ------------------------------------
    assert lodlib.packet_size(0x28808080) == 16   # flat untextured quad
    pkt = struct.pack("<I", 0x28808080)            # colour + command word
    pkt += struct.pack("<H", 2)                    # normal index
    pkt += struct.pack("<4H", 3, 1, 0, 2)          # stored order
    pkt += b"\x00\x00"                             # pad to 16-byte packet
    assert len(pkt) == 16
    prim = {"offset": 4, "cmd": 0x28808080, "data": pkt}
    # PSX quad (v0,v1,v2)+(v1,v2,v3) -> polygon loop v0,v1,v3,v2
    assert lodlib.Tmd.face_indices(prim) == [3, 1, 2, 0]
    assert lodlib.packet_size(0x20808080) == 12   # flat untextured triangle
    print("TMD synthetic OK")

    # --- camera math --------------------------------------------------------
    right, down, fwd = lodlib.camera_basis((0, 0, 0), (0, 0, 100), 0)
    assert all(approx(a, b) for a, b in zip(right, (1, 0, 0)))
    assert all(approx(a, b) for a, b in zip(down, (0, 1, 0)))
    assert all(approx(a, b) for a, b in zip(fwd, (0, 0, 1)))
    # pitch down 45 deg (PSX Y is down)
    r, d, f = lodlib.camera_basis((0, -100, 0), (0, 0, 100), 0)
    c = math.sqrt(0.5)
    assert all(approx(a, b) for a, b in zip(r, (1, 0, 0)))
    assert all(approx(a, b) for a, b in zip(d, (0, c, -c))), d
    assert all(approx(a, b) for a, b in zip(f, (0, c, c))), f
    # yaw 45 deg to the right: forward = (+x, 0, +z)
    r, d, f = lodlib.camera_basis((0, 0, 0), (100, 0, 100), 0)
    assert all(approx(a, b) for a, b in zip(r, (c, 0, -c))), r
    assert all(approx(a, b) for a, b in zip(d, (0, 1, 0)))
    assert all(approx(a, b) for a, b in zip(f, (c, 0, c))), f
    # submap display is 384x240 with 5/6 view-space Y scale (4:3, pixel aspect 1.2)
    assert (lodlib.SCREEN_W, lodlib.SCREEN_H) == (384, 240)
    assert approx(lodlib.SCREEN_Y_SCALE, 5.0 / 6.0) and approx(lodlib.PIXEL_ASPECT_Y, 1.2)
    px, py, depth = lodlib.project_point((50, 30, 100), (0, 0, 0), (0, 0, 100), 0, 400)
    assert approx(px, 192.0 + 400 * 50 / 100) and approx(py, 120.0 + 400 * 30 / 100 * 5 / 6), (px, py)
    assert approx(py, 220.0, 1e-9) and approx(depth, 100.0, 1e-9)
    # projection: ref point lands on the optical centre, below -> larger sy
    eye, ref = (635, -904, -1), (565, -807, -1)
    x, y, _ = lodlib.project_point(ref, eye, ref, 0, 457)
    assert approx(x, 192.0) and approx(y, 120.0), (x, y)
    x2, y2, depth = lodlib.project_point((ref[0], ref[1] + 50, ref[2] + 1000), eye, ref, 0, 457)
    assert y2 > 120.0 and depth > 0
    behind = tuple(eye[k] - (ref[k] - eye[k]) * 5 for k in range(3))
    assert lodlib.project_point(behind, eye, ref, 0, 457) is None
    # twist: orthonormal basis, and rotation 90 deg maps right onto down (-x)
    for rot in (0, 90, 180, 270, 45, -30):
        r, d, f = lodlib.camera_basis((5, -7, 9), (50, 30, 400), lodlib.camera_twist(rot))
        cols = (r, d, f)
        for i in range(3):
            for j in range(3):
                dot = sum(cols[i][k] * cols[j][k] for k in range(3))
                assert approx(dot, 1.0 if i == j else 0.0, 1e-6), (rot, i, j, dot)
        # right x down = forward for this axis convention (row-vector view)
        cross = (r[1] * d[2] - r[2] * d[1], r[2] * d[0] - r[0] * d[2], r[0] * d[1] - r[1] * d[0])
        assert all(approx(a, b, 1e-6) or approx(a, -b, 1e-6) for a, b in zip(cross, f)), (rot, cross, f)
    r, d, f = lodlib.camera_basis((0, 0, 0), (0, 0, 100), lodlib.camera_twist(90))
    assert all(approx(a, b, 1e-6) for a, b in zip(r, (0, -1, 0))), r
    assert all(approx(a, b, 1e-6) for a, b in zip(d, (1, 0, 0))), d
    assert all(approx(a, b, 1e-6) for a, b in zip(f, (0, 0, 1))), f
    assert approx(lodlib.camera_fov_h(192), math.pi / 2, 1e-6)
    assert approx(lodlib.camera_fov_h(384), 2.0 * math.atan(0.5), 1e-9)
    assert approx(lodlib.camera_fov_v(144), math.pi / 2, 1e-6)
    for proj in (182, 381, 1407, 8055):
        ratio = math.tan(lodlib.camera_fov_h(proj) / 2) / math.tan(lodlib.camera_fov_v(proj) / 2)
        assert approx(ratio, 384.0 / 288.0, 1e-9), (proj, ratio)  # 4:3 angular frame
    m = lodlib.camera_world_matrix((0, -100, 0), (0, 0, 100), 0, 500)
    # eye (x, y, z) = (0, -100, 0) -> Blender (x, z, -y) = (0, 0, 0.1)
    assert [round(row[3], 6) for row in m[:3]] == [0.0, 0.0, 0.1], m
    # local -Z looks at the target: forward (0, 1, 1)/sqrt2 -> Blender (0, 1, -1)/sqrt2
    col_z = [m[0][2], m[1][2], m[2][2]]
    assert all(approx(-a, b, 1e-6) for a, b in zip(col_z, (0, c, -c))), col_z
    print("camera synthetic OK")


def disc_tests():
    discs = testdata.discs(sys.argv[1] if len(sys.argv) > 1 else None)
    by_raw = {d["raw"]: d for d in discs}
    assert 0 in by_raw and 1 in by_raw, [d["raw"] for d in discs]
    print("discs:", [(d["label"], os.path.basename(d["path"])) for d in discs])
    expected = {0: (479, 456), 1: (390, 356), 2: (173, 148), 3: (372, 317)}
    opened = {}
    for raw, d in sorted(by_raw.items()):
        disc = lodlib.Disc(d["path"])
        opened[raw] = disc
        cuts = disc.cuts()
        maps = [c for c in cuts if disc.summary(c) is not None]
        print(f"{d['label']}: {len(cuts)} cut slots, {len(maps)} maps ({disc.drgn_path})")
        if raw in expected:
            assert (len(cuts), len(maps)) == expected[raw], (raw, len(cuts), len(maps))
        assert all(disc.summary(c) is None for c in cuts if c not in set(maps))
    d1 = opened[0]
    assert d1.cut_file_index(0) == 4
    assert d1.summary(59) is None, "empty virtual slot has no map"
    assert 59 in d1.cuts()

    # --- cut 0 / 5 / 12 / 18 detailed decode --------------------------------
    data = lodlib.load_scene(d1, 0)
    env = data["env"]
    assert (env["viewpoint"], env["refpoint"], env["proj"], env["rot"]) == (
        (635, -904, -1), (565, -807, -1), 457, 0)
    assert (env["nall"], env["nbg"], env["nfg"]) == (4, 3, 1)
    t0 = data["tims"][0]
    assert t0.bpp_code == 1 and t0.has_clut
    assert (t0.clut_x, t0.clut_y) == (768, 496)
    assert t0.bounds() == (384, 0, 64, 256)
    assert (t0.pix_w, t0.pix_h) == (128, 256)
    assert len(t0.palettes) == 1 and len(t0.palettes[0]) == 256
    assert t0.palettes[0][1] == (248, 248, 248, 255)
    assert lodlib.find_tim(data["tims"], env["tiles"][0]) == 0
    assert lodlib.find_tim(data["tims"], env["tiles"][2]) == 2
    assert len(data["collision"]) == len(data["tmd"].objects[0]["prims"]) == 53
    assert data["collision"][0] == {"vc": 4, "flag": 0, "vio": 0, "poff": 4, "prim": 0, "plane": 0}
    assert data["transitions"][4]["cut"] == 114 and data["transitions"][4]["scene"] == 1
    assert data["transitions"][52]["cut"] == 9 and data["transitions"][52]["scene"] == 6
    assert len(data["transitions"]) == 16
    assert sum(1 for v in data["vertexinfo"] if v["boundary"]) == 108
    bg = data["background"]
    assert (bg["w"], bg["h"]) == (384, 256) and bg["missing"] == []
    assert hashlib.md5(bg["rgba"]).hexdigest() == "22e5f45f1680c09ace6e22137b3f7416"
    print("disc 1 cut 0 OK")

    data5 = lodlib.load_scene(d1, 5)
    assert (data5["env"]["nall"], data5["env"]["nbg"], data5["env"]["nfg"]) == (6, 3, 3)
    assert len(data5["tims"]) == 4 and len(data5["collision"]) == 60
    assert len(data5["transitions"]) == 17
    assert data5["transitions"][57]["cut"] == 624 and data5["transitions"][57]["scene"] == 12
    assert lodlib.find_tim(data5["tims"], data5["env"]["tiles"][3]) == 3  # 3 cutouts share 1 TIM
    bg5 = data5["background"]
    assert (bg5["w"], bg5["h"]) == (384, 256) and bg5["missing"] == [] and cyan_pixels(bg5["rgba"]) == 0
    assert hashlib.md5(bg5["rgba"]).hexdigest() == "226f056116d7fdaa4b84f7fbcc756f34"
    print("disc 1 cut 5 OK")

    data12 = lodlib.load_scene(d1, 12)
    assert (data12["env"]["nall"], data12["env"]["nbg"], data12["env"]["nfg"]) == (24, 10, 14)
    assert len(data12["tims"]) == 10 and len(data12["collision"]) == 54
    bg12 = data12["background"]
    assert (bg12["w"], bg12["h"]) == (640, 384) and cyan_pixels(bg12["rgba"]) == 0
    assert hashlib.md5(bg12["rgba"]).hexdigest() == "036ca54f4b9bf5a36f8a382ee47943a8"
    print("disc 1 cut 12 OK")

    data18 = lodlib.load_scene(d1, 18)
    env = data18["env"]
    assert (env["viewpoint"], env["refpoint"], env["proj"], env["rot"]) == (
        (567, -3917, -9302), (567, -3849, -9129), 2721, 0)
    assert (env["nall"], env["nbg"], env["nfg"]) == (28, 8, 20)
    assert len(data18["tims"]) == 9 and len(data18["collision"]) == 118
    obj = data18["tmd"].objects[0]
    assert (len(obj["verts"]), len(obj["normals"]), len(obj["prims"])) == (265, 118, 118)
    assert sorted(set((p["cmd"] >> 24) & 0xFF for p in obj["prims"])) == [0x20, 0x28]
    prim0 = obj["prims"][0]
    assert prim0["offset"] == 4 and prim0["cmd"] == 0x28808080
    assert lodlib.Tmd.face_indices(prim0) == [2, 3, 0, 1]
    assert data18["collision"][0]["plane"] == 200704
    assert data18["transitions"][0]["cut"] == 19 and data18["transitions"][0]["scene"] == 34
    bg18 = data18["background"]
    assert (bg18["w"], bg18["h"]) == (512, 512) and bg18["missing"] == [] and cyan_pixels(bg18["rgba"]) == 0
    assert hashlib.md5(bg18["rgba"]).hexdigest() == "21bd8f3f95ea0d8e7180859650724a45"
    # camera of cut 18: ref point at frame centre, point below camera lower on screen
    x, y, _ = lodlib.project_point(env["refpoint"], env["viewpoint"], env["refpoint"], env["rot"], env["proj"])
    assert approx(x, 192.0, 1e-6) and approx(y, 120.0, 1e-6), (x, y)
    proj_m = lodlib.camera_world_matrix(env["viewpoint"], env["refpoint"], env["rot"], env["proj"])
    assert approx(proj_m[0][3], 0.567) and approx(proj_m[1][3], -9.302) and approx(proj_m[2][3], 3.917)
    print("disc 1 cut 18 OK")

    # --- other discs: same format, late-game maps ---------------------------
    if 1 in opened:
        d2 = opened[1]
        data2 = lodlib.load_scene(d2, 0)
        bg2 = data2["background"]
        assert bg2["rgba"] == bg["rgba"], "disc 2 cut 0 background should match disc 1"
        assert len(data2["collision"]) == 53
        data665 = lodlib.load_scene(d2, 665)
        assert cyan_pixels(data665["background"]["rgba"]) <= 3
        # a cut whose early map is on disc 1 uses its late map on disc 2
        assert d2.newroot.map_for_cut(7, 1) == (1, (d2.newroot.cuts[7][1] & 0x1FFF) * 3 + 4)
        assert d2.newroot.map_for_cut(7, 0) == (0, (d2.newroot.cuts[7][0] & 0x1FFF) * 3 + 4)
        print("disc 2 OK")
    if 2 in opened:
        data327 = lodlib.load_scene(opened[2], 327)
        bg327 = data327["background"]
        assert (bg327["w"], bg327["h"]) == (640, 256) and bg327["missing"] == []
        assert cyan_pixels(bg327["rgba"]) == 0
        assert hashlib.md5(bg327["rgba"]).hexdigest() == "3c38e00b0c0849133e09a19b7437e088"
        print("disc 3 cut 327 OK")
    if 3 in opened:
        data201 = lodlib.load_scene(opened[3], 201)
        bg201 = data201["background"]
        assert (bg201["w"], bg201["h"]) == (512, 384) and bg201["missing"] == []
        assert cyan_pixels(bg201["rgba"]) == 0
        assert hashlib.md5(bg201["rgba"]).hexdigest() == "66c6a487aa5136add4c6d9afaec77deb"
        data718 = lodlib.load_scene(opened[3], 718)
        assert cyan_pixels(data718["background"]["rgba"]) <= 1
        print("disc 4 cut 201 OK")
    for disc in opened.values():
        disc.close()


def main():
    synthetic_tests()
    disc_tests()
    print("LODLIB TESTS PASSED")


if __name__ == "__main__":
    main()
