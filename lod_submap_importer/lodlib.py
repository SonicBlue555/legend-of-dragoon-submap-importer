"""Legend of Dragoon submap data decoding (pure Python, no Blender imports).

Format notes follow the Legend of Dragoon decompilation Severed Chains
(https://github.com/Legend-of-Dragoon-Modding/Severed-Chains): submap cuts are
indexed by SUBMAP/NEWROOT.RDT (SubmapCutInfo / NewRootStruct), each cut's
directory is an MRG archive inside SECT/DRGN2x.BIN (MrgArchive / DrgnFiles) and
holds the environment file, collision data, a flat-shaded TMD collision model
and the TIM textures (EnvironmentFile, EnvironmentTextureMetrics24, Tim, TMD,
CollisionGeometry).

Disc layout (PSX ISO9660):
    SUBMAP/NEWROOT.RDT      cut table + collision/transition entries
    SECT/DRGN2<disc>.BIN    sector-aligned MRG of submap cut directories
Other SECT/DRGN*.BIN, XA, STR, OVL files are not needed for submap import.
"""
import math
import os
import struct
from pathlib import Path

GAME_SCALE = 1.0 / 1000.0  # PSX world units -> Blender metres

ISO_SECTOR = 2352
ISO_DATA_OFFSET = 24
ISO_DATA_SIZE = 2048

# Submaps switch the PSX framebuffer to 384x240 (SMap.tick -> resizeDisplay(384, 240)).
# 384x240 is shown on a 4:3 TV, so the pixels are not square: GsInitGraph's aspect
# factor (height / width * 4 / 3 = 5/6) scales view-space Y before the GTE
# projection. Blender reproduces that with render pixel aspect 1.2.
SCREEN_W = 384
SCREEN_H = 240
SCREEN_HALF_W = SCREEN_W / 2.0
SCREEN_HALF_H = SCREEN_H / 2.0
SCREEN_Y_SCALE = 5.0 / 6.0
PIXEL_ASPECT_Y = 1.0 / SCREEN_Y_SCALE  # 1.2; 384 / (240 * 1.2) = 4:3

TILE_BACKGROUND = 0x4E
TILE_FOREGROUND = 0x00
TILE_SPECIAL_4F = 0x4F

FLAG_BLOCKED = 0x08
FLAG_TRANSITION = 0x10
FLAG_SHOP = 0x20


# ---------------------------------------------------------------------------
# CD image + ISO9660
# ---------------------------------------------------------------------------

class Iso:
    """Minimal ISO9660 reader for raw 2352-byte (Mode 1/Mode 2) or 2048-byte images."""

    def __init__(self, path):
        self.path = str(path)
        self._f = open(self.path, "rb")
        size = os.path.getsize(self.path)
        layouts = []
        if size % ISO_SECTOR == 0:
            layouts += [(ISO_SECTOR, 24), (ISO_SECTOR, 16)]
        layouts.append((2048, 0))
        found = None
        for raw, off in layouts:
            try:
                self._f.seek(16 * raw + off)
                if self._f.read(6) == b"\x01CD001":
                    found = (raw, off)
                    break
            except OSError:
                break
        if found is None:
            self._f.close()
            raise ValueError(f"{Path(path).name} is not an ISO9660 disc image")
        self.raw, self.off = found
        pvd = self.read(16, 2048)
        root = pvd[156:190]
        self.root = (struct.unpack_from("<I", root, 2)[0],
                     struct.unpack_from("<I", root, 10)[0])
        self._extents = {}

    def close(self):
        try:
            self._f.close()
        except OSError:
            pass

    def read(self, lba, size):
        """Read `size` bytes of file data starting at sector `lba`."""
        if size <= 0:
            return b""
        if self.raw == 2048:
            self._f.seek(lba * 2048 + self.off)
            return self._f.read(size)
        out = bytearray()
        for i in range((size + ISO_DATA_SIZE - 1) // ISO_DATA_SIZE):
            self._f.seek((lba + i) * self.raw + self.off)
            out += self._f.read(ISO_DATA_SIZE)
        return bytes(out[:size])

    def _extent_entries(self, lba, size):
        """Directory records of one directory extent (uppercase name -> (lba, size, flags))."""
        key = (lba, size)
        if key in self._extents:
            return self._extents[key]
        data = self.read(lba, size)
        out = {}
        pos = 0
        while pos + 34 <= len(data):
            rl = data[pos]
            if rl == 0:
                pos = (pos // ISO_DATA_SIZE + 1) * ISO_DATA_SIZE
                continue
            rec = data[pos:pos + rl]
            if len(rec) < 34:
                break
            elba = struct.unpack_from("<I", rec, 2)[0]
            esize = struct.unpack_from("<I", rec, 10)[0]
            flags = rec[25]
            nl = rec[32]
            name = rec[33:33 + nl].decode("latin1", "replace").split(";")[0]
            if name not in ("\x00", "\x01", ".", ".."):
                out[name.upper()] = (elba, esize, flags)
            pos += rl
        self._extents[key] = out
        return out

    def find(self, path):
        """Resolve SUBMAP/NEWROOT.RDT style path -> (lba, size, flags) or None."""
        parts = [p for p in path.strip("/").split("/") if p]
        if not parts:
            return None
        cur = self.root
        for i, part in enumerate(parts):
            ents = self._extent_entries(cur[0], cur[1])
            node = ents.get(part.upper())
            if node is None:
                return None
            if i == len(parts) - 1:
                return node
            if not (node[2] & 2):
                return None
            cur = node
        return None

    def has_file(self, path):
        return self.find(path) is not None

    def read_slice(self, path, offset, length):
        """Read `length` bytes at byte `offset` of the file at `path`."""
        node = self.find(path)
        if node is None:
            raise KeyError(f"{path} not found on disc")
        lba, size = node[0], node[1]
        offset = max(0, offset)
        length = min(length, size - offset)
        out = bytearray()
        pos = offset
        while length > 0:
            rem = pos % ISO_DATA_SIZE
            take = min(ISO_DATA_SIZE - rem, length)
            base = (lba + pos // ISO_DATA_SIZE) * self.raw + self.off + rem
            self._f.seek(base)
            out += self._f.read(take)
            pos += take
            length -= take
        return bytes(out)

    def read_file(self, path):
        node = self.find(path)
        if node is None:
            raise KeyError(f"{path} not found on disc")
        return self.read_slice(path, 0, node[1])


def _cue_track1(cue_path):
    """Track 1 image referenced by a .cue sheet (the data track)."""
    import re
    cue_path = Path(cue_path)
    cur = None
    first = None
    try:
        text = cue_path.read_text(encoding="latin1", errors="ignore")
    except OSError:
        return None
    for line in text.splitlines():
        s = line.strip()
        m = re.match(r'(?i)^FILE\s+(?:"([^"]+)"|(.+?))\s+(?:BINARY|MOTOROLA|WAVE|MP3|AIFF)\s*$', s)
        if m:
            cur = (m.group(1) or m.group(2)).strip()
            if first is None:
                first = cur
            continue
        if re.match(r"(?i)^TRACK\s+0?1\b", s) and cur:
            p = cue_path.parent / cur
            return p if p.is_file() else None
    if first:
        p = cue_path.parent / first
        if p.is_file():
            return p
    return None


def _looks_like_iso(path):
    try:
        with open(path, "rb") as f:
            size = os.path.getsize(path)
            layouts = []
            if size % ISO_SECTOR == 0:
                layouts += [(ISO_SECTOR, 24), (ISO_SECTOR, 16)]
            layouts.append((2048, 0))
            for raw, off in layouts:
                f.seek(16 * raw + off)
                if f.read(6) == b"\x01CD001":
                    return True
    except OSError:
        pass
    return False


def _candidate_images(src):
    """Disc image files referenced by a folder or file path (cue sheets, iso/img/bin)."""
    src = Path(src)
    images = []
    if src.is_file():
        if src.suffix.lower() == ".cue":
            track = _cue_track1(src)
            if track is not None:
                images.append(track)
        elif _looks_like_iso(src):
            images.append(src)
        return images
    if not src.is_dir():
        return images
    cue_files = sorted(set(src.rglob("*.cue")) | set(src.rglob("*.CUE")))
    for cue in cue_files:
        track = _cue_track1(cue)
        if track is not None:
            images.append(track)
    seen = {p.resolve() for p in images}
    if not images:
        for pat in ("*.iso", "*.ISO", "*.img", "*.IMG", "*.bin", "*.BIN"):
            for p in src.rglob(pat):
                if p.is_file() and p.resolve() not in seen and _looks_like_iso(p):
                    images.append(p)
                    seen.add(p.resolve())
    return images


def find_discs(source):
    """Legend of Dragoon discs under `source` (folder or image path).

    Returns a list of {"path": str, "raw": 0..3, "label": "Disc N"} sorted by
    disc number. A disc qualifies when its ISO9660 tree has SUBMAP/NEWROOT.RDT
    and one of SECT/DRGN21.BIN .. SECT/DRGN24.BIN.
    """
    out = []
    seen = set()
    for img in _candidate_images(source):
        key = str(img.resolve()).lower()
        if key in seen:
            continue
        seen.add(key)
        try:
            iso = Iso(img)
        except (OSError, ValueError):
            continue
        try:
            if not iso.has_file("SUBMAP/NEWROOT.RDT"):
                continue
            raw = None
            for r in range(4):
                if iso.has_file("SECT/DRGN2%d.BIN" % (r + 1)):
                    raw = r
                    break
        finally:
            iso.close()
        if raw is None:
            continue
        out.append({"path": str(img), "raw": raw, "label": "Disc %d" % (raw + 1)})
    out.sort(key=lambda d: (d["raw"], d["path"]))
    return out


# ---------------------------------------------------------------------------
# MRG archive
# ---------------------------------------------------------------------------

class Mrg:
    """Legend of Dragoon MRG archive (`MRG\\x1a`, u32 count, count x (u32 off, u32 size)).

    Offsets are byte offsets, or 0x800-byte sector numbers for the top-level
    DRGN2x.BIN files (sector_aligned=True). Entries with size 0 are virtual
    entries that alias an earlier real entry at the same offset (their data is
    the parent's); entries with no matching real entry are empty.
    """

    def __init__(self, data, sector_aligned=False):
        if data is None or len(data) < 8 or data[:4] != b"MRG\x1a":
            raise ValueError("not an MRG archive")
        count = struct.unpack_from("<I", data, 4)[0]
        self.data = data
        self.count = count
        self.sector_aligned = sector_aligned
        self.entries = [None] * count
        table_end = 8 + count * 8
        if table_end > len(data):
            raise ValueError("MRG table extends past the data")
        for i in range(count):
            off, sz = struct.unpack_from("<II", data, 8 + i * 8)
            if sz == 0:
                continue
            real_off = off * 0x800 if sector_aligned else off
            dup = None
            for j in range(i):
                e = self.entries[j]
                if e is not None and e[3] == -1 and e[0] == real_off:
                    dup = j
                    break
            self.entries[i] = (real_off, sz, sz, dup if dup is not None else -1)
        for i in range(count):
            if self.entries[i] is not None:
                continue
            off, sz = struct.unpack_from("<II", data, 8 + i * 8)
            parent = None
            for j in range(count):
                e = self.entries[j]
                if e is not None and e[3] == -1 and e[0] == off and e[1] != 0:
                    parent = j
                    break
            if parent is not None:
                self.entries[i] = (self.entries[parent][0], self.entries[parent][1], 0, parent)
            else:
                self.entries[i] = (off, 0, 0, -1)

    def get(self, index):
        """(offset, size) of entry `index`; virtual entries resolve to their parent."""
        if index < 0 or index >= self.count:
            return None
        e = self.entries[index]
        if e is None:
            return None
        if e[3] != -1:
            e = self.entries[e[3]]
        return (e[0], e[1])

    def blob(self, index):
        e = self.get(index)
        if e is None or e[1] == 0:
            return None
        return self.data[e[0]:e[0] + e[1]]


# ---------------------------------------------------------------------------
# NEWROOT.RDT: submap cut table
# ---------------------------------------------------------------------------

def _drgn_raw(value):
    return (value >> 13) & 7


def _drgn_index(value):
    return value & 0x1FFF


class NewRoot:
    """SUBMAP/NEWROOT.RDT: 0x400 SubmapCutInfo entries (8 bytes each), then
    collision/transition entries as s32/u32 words at 0x2000."""

    def __init__(self, data):
        if len(data) < 0x2000:
            raise ValueError("NEWROOT.RDT too short")
        self.data = data
        self.cuts = [struct.unpack_from("<HHhH", data, i * 8) for i in range(0x400)]

    def map_for_cut(self, cut, raw_disc):
        """(drgn_raw, submap_dir) for `cut` on disc raw index 0..3, or None.

        A cut has an early (Disc 1..) and a late (later disc) map. On the map's
        own disc the early map is used when it belongs to that disc (the game's
        NewRootStruct.getDrgnFile check); otherwise the late map is used.
        """
        early, late, _, _ = self.cuts[cut]
        if _drgn_raw(early) == raw_disc:
            return _drgn_raw(early), _drgn_index(early) * 3 + 4
        if _drgn_raw(late) == raw_disc:
            return _drgn_raw(late), _drgn_index(late) * 3 + 4
        return None

    def cuts_for_disc(self, raw_disc):
        return [c for c in range(0x400) if self.map_for_cut(c, raw_disc) is not None]

    def collision_entries(self, cut):
        """Raw packed collision/transition words for `cut`."""
        _, _, off, count = self.cuts[cut]
        if off < 0:
            return []
        out = []
        for i in range(count):
            at = 0x2000 + off + i * 4
            if at + 4 > len(self.data):
                break
            out.append(struct.unpack_from("<I", self.data, at)[0])
        return out


def parse_transition_words(words):
    """Decode packed NEWROOT collision/transition entries.

    Returns {collision_primitive_index: {"flags", "blocked", "transition",
    "shop", "scene", "cut"}}.
    """
    out = {}
    for packed in words:
        prim = ((packed >> 8) & 0xFC) // 4
        flags = packed & 0xFF
        out[prim] = {
            "flags": flags,
            "blocked": bool(flags & FLAG_BLOCKED),
            "transition": bool(flags & FLAG_TRANSITION),
            "shop": bool(flags & FLAG_SHOP),
            "scene": (packed >> 16) & 0x3F,
            "cut": (packed >> 22) & 0x3FF,
        }
    return out


# ---------------------------------------------------------------------------
# TIM textures
# ---------------------------------------------------------------------------

def _colour15(v):
    """PSX 15-bit colour -> RGBA bytes. Value 0 is transparent."""
    r = (v & 31) * 8
    g = ((v >> 5) & 31) * 8
    b = ((v >> 10) & 31) * 8
    return r, g, b, 0 if v == 0 else 255


class Tim:
    """Legend of Dragoon TIM texture (12-byte block headers with explicit w/h).

    Header: u32 magic 0x10, u32 flags (bpp = flags&7, CLUT = flags&8).
    CLUT block: u32 length, u16 org_x, u16 org_y, u16 w, u16 h, palette data.
    Image block: u32 length, u16 org_x, u16 org_y, u16 w (in 16-bit VRAM words),
    u16 h, pixel data.
    """

    def __init__(self, data):
        if data is None or len(data) < 8 or struct.unpack_from("<I", data, 0)[0] != 0x10:
            raise ValueError("not a TIM file")
        self.data = data
        self.flags = struct.unpack_from("<I", data, 4)[0]
        self.bpp_code = self.flags & 7
        self.has_clut = (self.flags & 8) != 0
        p = 8
        self.palettes = []
        self.clut_x = self.clut_y = 0
        if self.has_clut:
            clen = struct.unpack_from("<I", data, p)[0]
            self.clut_x, self.clut_y = struct.unpack_from("<HH", data, p + 4)
            raw = data[p + 12:p + clen]
            self.raw_clut = raw
            self.palettes = self._parse_clut(raw)
            p += clen
        else:
            self.raw_clut = b""
        ilen = struct.unpack_from("<I", data, p)[0]
        self.img_x, self.img_y, self.img_w, self.img_h = struct.unpack_from("<HHHH", data, p + 4)
        self.img_data = data[p + 12:p + ilen]
        divisor = (4, 2, 1, 0)[self.bpp_code] if self.bpp_code < 3 else 0
        self.pix_w = self.img_w * divisor if divisor else self.img_w
        self.pix_h = self.img_h
        self._rgba = {}

    def _parse_clut(self, raw):
        n = 16 if self.bpp_code == 0 else 256
        size = n * 2
        out = []
        for i in range(0, len(raw) - size + 1, size):
            pal = []
            for j in range(n):
                v = struct.unpack_from("<H", raw, i + j * 2)[0]
                pal.append(_colour15(v))
            out.append(pal)
        if not out:
            out.append([(0, 0, 0, 0)] * n)
        return out

    def bounds(self):
        """(org_x, org_y, width, height) in VRAM words / pixel rows (what a
        texture page coordinate is compared against)."""
        return (self.img_x, self.img_y, self.img_w, self.img_h)

    def contains(self, x, y):
        bx, by, bw, bh = self.bounds()
        return bx <= x < bx + bw and by <= y < by + bh

    def decode_rgba(self, clut_y=None):
        """Whole image as (w, h, RGBA bytes) with top row first."""
        w, h = self.pix_w, self.pix_h
        palette_index = 0
        if clut_y is not None and len(self.palettes) > 1:
            palette_index = (clut_y - self.clut_y) % len(self.palettes)
        if palette_index in self._rgba:
            return self._rgba[palette_index]
        pal = self.palettes[palette_index]
        pal_bytes = [bytes(c) for c in pal]
        data = self.img_data
        out = bytearray(w * h * 4)
        if self.bpp_code == 1:
            n = min(w * h, len(data))
            for i in range(n):
                out[i * 4:i * 4 + 4] = pal_bytes[data[i]]
        elif self.bpp_code == 0:
            for y in range(h):
                row = y * self.img_w * 2
                o = y * w * 4
                for x in range(w):
                    p = row + x // 2
                    if p >= len(data):
                        break
                    idx = (data[p] >> ((x & 1) * 4)) & 0xF
                    out[o + x * 4:o + x * 4 + 4] = pal_bytes[idx]
        elif self.bpp_code == 2:
            for i in range(w * h):
                if i * 2 + 1 >= len(data):
                    break
                v = struct.unpack_from("<H", data, i * 2)[0]
                out[i * 4:i * 4 + 4] = bytes(_colour15(v))
        else:
            raise ValueError("unsupported TIM bit depth %d" % self.bpp_code)
        res = (w, h, bytes(out))
        self._rgba[palette_index] = res
        return res

    def region(self, rx, ry, rw, rh, clut_y=None):
        """Sub-rectangle of the decoded image (texel coordinates) as RGBA bytes."""
        fw, fh, rgba = self.decode_rgba(clut_y=clut_y)
        out = bytearray(rw * rh * 4)
        for y in range(rh):
            sy = ry + y
            if sy < 0 or sy >= fh:
                continue
            x0 = max(0, -rx)
            x1 = min(rw, fw - rx)
            if x1 <= x0:
                continue
            s = (sy * fw + rx + x0) * 4
            d = (y * rw + x0) * 4
            out[d:d + (x1 - x0) * 4] = rgba[s:s + (x1 - x0) * 4]
        return bytes(out)


# ---------------------------------------------------------------------------
# Environment file
# ---------------------------------------------------------------------------

def parse_env(data):
    """EnvironmentFile: camera, texture counts and per-tile placement metrics.

    viewpoint/refpoint: 3 x s16 at 0x0 / 0x8 (third word is padding)
    0x10: u16 projection distance, s16 rotation (degrees)
    0x14: u8 all, background and foreground texture counts
    0x18: all x 36-byte EnvironmentTextureMetrics24
    """
    if len(data) < 0x18:
        raise ValueError("environment file too short")
    vp = struct.unpack_from("<3h", data, 0)
    rp = struct.unpack_from("<3h", data, 8)
    proj, rot, nall, nbg, nfg = struct.unpack_from("<HhBBB", data, 0x10)
    tiles = []
    for i in range(nall):
        at = 0x18 + i * 0x24
        if at + 0x24 > len(data):
            break
        t = data[at:at + 0x24]
        wp = struct.unpack_from("<3h", t, 0)
        tile_type = struct.unpack_from("<h", t, 6)[0]
        vx, vy, vw, vh = struct.unpack_from("<4h", t, 8)
        ox, oy = struct.unpack_from("<2h", t, 0x10)
        zv = struct.unpack_from("<3h", t, 0x14)
        sz = struct.unpack_from("<i", t, 0x1C)[0] / 4096.0
        tpage, clut_y = struct.unpack_from("<Hh", t, 0x20)
        tiles.append({
            "world": wp, "tile_type": tile_type, "vram": (vx, vy, vw, vh),
            "offset": (ox, oy), "zvec": zv, "screen_z": sz,
            "tpage": tpage, "clut_y": clut_y,
        })
    return {
        "viewpoint": vp, "refpoint": rp, "proj": proj, "rot": rot,
        "nall": nall, "nbg": nbg, "nfg": nfg, "tiles": tiles,
    }


def find_tim(tims, tile):
    """Index of the TIM whose VRAM rect covers the tile's texture page, or None."""
    tx = (tile["tpage"] & 0xF) * 64
    ty = 256 if (tile["tpage"] & 0x10) else 0
    for i, tim in enumerate(tims):
        if tim.contains(tx, ty):
            return i
    return None


def _tile_clut_y(tile, index, nbg):
    """Background tiles clamp handheld CLUT rows to 0x1f0..0x1ff (buildBackgroundRenderingPacket)."""
    cy = abs(tile["clut_y"])
    if index < nbg and (cy < 0x1F0 or cy >= 0x200):
        cy = index + 0x1F0
    return cy


def compose_background(env, tims, foregrounds=True):
    """Assemble the submap background canvas.

    Background tiles (tile_type 0x4e) are placed at their offset with their
    vram rect copied from the TIM chosen by texture page. Foreground cutout
    tiles (the remaining entries below nall) are drawn on top at their offset,
    texels with colour value 0 transparent; they fill the 0x7fe0 placeholder
    holes in the tiles and reconstruct the full painted background.

    Returns {"w", "h", "rgba", "left", "top", "tiles", "missing"} or None.
    """
    bg = [(i, t) for i, t in enumerate(env["tiles"])
          if i < env["nbg"] and t["tile_type"] == TILE_BACKGROUND]
    if not bg:
        return None
    left = min(t["offset"][0] for _, t in bg)
    top = min(t["offset"][1] for _, t in bg)
    right = max(t["offset"][0] + t["vram"][2] for _, t in bg)
    bottom = max(t["offset"][1] + t["vram"][3] for _, t in bg)
    w, h = right - left, bottom - top
    if w <= 0 or h <= 0:
        return None
    img = bytearray(w * h * 4)
    placed = []
    missing = []

    def blit(tile, index, use_alpha):
        tim_index = find_tim(tims, tile)
        if tim_index is None:
            missing.append(index)
            return
        vx, vy, vw, vh = tile["vram"]
        if vw <= 0 or vh <= 0:
            return
        tim = tims[tim_index]
        clut_y = _tile_clut_y(tile, index, env["nbg"])
        region = tim.region(vx, vy, vw, vh, clut_y=clut_y)
        ox = tile["offset"][0] - left
        oy = tile["offset"][1] - top
        placed.append((index, tim_index, ox, oy, vw, vh))
        for y in range(vh):
            dy = oy + y
            if dy < 0 or dy >= h:
                continue
            for x in range(vw):
                dx = ox + x
                if dx < 0 or dx >= w:
                    continue
                s = (y * vw + x) * 4
                if use_alpha and region[s + 3] == 0:
                    continue
                d = (dy * w + dx) * 4
                img[d:d + 4] = region[s:s + 4]

    for i, t in bg:
        blit(t, i, False)
    if foregrounds:
        for i in range(env["nbg"], env["nall"]):
            t = env["tiles"][i]
            if t["vram"][2] <= 0 or t["vram"][3] <= 0:
                continue  # unused placeholder slot
            blit(t, i, True)
    return {"w": w, "h": h, "rgba": bytes(img), "left": left, "top": top,
            "tiles": placed, "missing": missing}


# ---------------------------------------------------------------------------
# TMD collision model + collision info
# ---------------------------------------------------------------------------

def packet_size(cmd):
    """Size in bytes of a TMD primitive packet including its GTE command word
    (CtmdTransformer.primitivePacketSize)."""
    pid = (cmd >> 24) & 0xFF
    gradated = (cmd & 0x40000) != 0
    normals = (cmd & 0x10000) == 0
    shaded = (pid & 0x10) != 0
    quad = (pid & 0x08) != 0
    textured = (pid & 0x04) != 0
    lit = (pid & 1) == 0
    vc = 4 if quad else 3
    b = vc * 2
    if normals:
        b += (vc if shaded else 1) * 2
    if gradated or not lit:
        b += vc * 4
    elif not textured:
        b += 4
    if textured:
        b += vc * 4
    return (b + 3) & ~3


class Tmd:
    """Legend of Dragoon TMD with the 4-byte object id prefix (TmdWithId).

    Layout: u32 id, u32 flags, u32 object count, objects x 28 bytes (vertex
    offset/count, normal offset/count, primitive offset/count, scale), then
    s16x3+p ADT vertices, s16x3+p normals and GTE primitive packets. The offset
    fields are relative to the object table at 0x0c. Each primitive packet is a
    4-byte length word followed by `packet_size` bytes (GTE command + data).
    Submap collision models only use flat-shaded quads/triangles (0x28 / 0x20).
    """

    def __init__(self, data):
        if data is None or len(data) < 0x20 or data[0] != 0x41:
            raise ValueError("not a Legend of Dragoon TMD")
        self.data = data
        self.id = struct.unpack_from("<I", data, 0)[0]
        flags, nobj = struct.unpack_from("<II", data, 4)
        self.flags = flags
        self.objects = []
        table = 12
        for i in range(nobj):
            at = table + i * 0x1C
            voff, nv, noff, nn, poff, np_, scale = struct.unpack_from("<7i", data, at)
            verts = [struct.unpack_from("<3h", data, table + voff + j * 8) for j in range(nv)]
            normals = [struct.unpack_from("<3h", data, table + noff + j * 8) for j in range(nn)]
            p = table + poff
            prims = []
            for _ in range(np_):
                if p + 8 > len(data):
                    break
                lw, cmd = struct.unpack_from("<II", data, p)
                ps = packet_size(cmd)
                prims.append({
                    "offset": p + 4 - (table + poff),  # offset of the packet after its length word
                    "cmd": cmd,
                    "data": data[p + 4:p + 4 + ps],
                })
                p += 4 + ps
            self.objects.append({
                "verts": verts, "normals": normals, "prims": prims, "scale": scale,
            })

    @staticmethod
    def face_indices(prim):
        """Vertex indices of one primitive packet (untextured flat/Gouraud quad or tri)."""
        cmd = prim["cmd"]
        d = prim["data"]
        pid = (cmd >> 24) & 0xFF
        quad = (pid & 0x08) != 0
        textured = (pid & 0x04) != 0
        lit = (pid & 1) == 0
        gradated = (cmd & 0x40000) != 0
        shaded = (pid & 0x10) != 0
        gouraud = lit and (shaded or gradated)
        vc = 4 if quad else 3
        if textured:
            raise ValueError("textured TMD primitive not supported")
        o = 0
        if shaded or not lit:
            o += vc * 4  # per-vertex colours
        else:
            o += 4  # flat colour word
        indices = []
        normal = None
        for i in range(vc):
            if lit:
                if gouraud or i == 0:
                    normal = struct.unpack_from("<H", d, o)[0]
                    o += 2
                else:
                    normal = normal
            indices.append(struct.unpack_from("<H", d, o)[0])
            o += 2
        if quad:
            # PSX draws a quad as triangles (v0,v1,v2) and (v1,v2,v3); the
            # equivalent polygon loop is v0,v1,v3,v2.
            return [indices[0], indices[1], indices[3], indices[2]]
        return indices


def parse_collision(coll, obj):
    """Collision info file for one TMD object (CollisionGeometry.loadCollisionInfo).

    n = len(obj["prims"]) entries of 12 bytes:
        u8 vertex_count, u8 flat_enough_to_walk_on, u16 vertex_info_offset,
        u32 primitive_packet_offset, s32 plane_constant (fixed point, /4096)
    followed by n*4 vertex info entries of 12 bytes:
        s16 x, s16 z, s32 w, u8 boundary flag (+3 padding): the boundary test
        is x*x + z*z + w < 0 (w is fixed point).
    Returns (infos, vertex_infos).
    """
    prims = obj["prims"]
    n = len(prims)
    by_offset = {p["offset"]: i for i, p in enumerate(prims)}
    infos = []
    for i in range(n):
        at = i * 12
        if at + 12 > len(coll):
            break
        vc, flag, vio, poff, c08 = struct.unpack_from("<BBHII", coll, at)
        prim_index = by_offset.get(poff)
        if prim_index is None:
            break
        infos.append({
            "vc": vc, "flag": flag, "vio": vio, "poff": poff,
            "prim": prim_index, "plane": c08,
        })
    vinfos = []
    base = len(infos) * 12
    for i in range(len(infos) * 4):
        at = base + i * 12
        if at + 12 > len(coll):
            break
        x, z, w, bnd = struct.unpack_from("<hhii", coll, at)
        vinfos.append({"x": x, "z": z, "w": w, "boundary": bnd != 0})
    return infos, vinfos


# ---------------------------------------------------------------------------
# Disc / cut loading
# ---------------------------------------------------------------------------

class Disc:
    """A Legend of Dragoon disc: NEWROOT.RDT and the sector-aligned DRGN2x table."""

    def __init__(self, image_path):
        self.path = str(image_path)
        self.iso = Iso(image_path)
        self.newroot = NewRoot(self.iso.read_file("SUBMAP/NEWROOT.RDT"))
        raw = None
        for r in range(4):
            if self.iso.has_file("SECT/DRGN2%d.BIN" % (r + 1)):
                raw = r
                break
        if raw is None:
            raise ValueError(f"{Path(image_path).name}: no SECT/DRGN2x.BIN on disc")
        self.raw = raw
        self.drgn_path = "SECT/DRGN2%d.BIN" % (raw + 1)
        head = self.iso.read_slice(self.drgn_path, 0, 8)
        if len(head) < 8 or head[:4] != b"MRG\x1a":
            raise ValueError(f"{self.drgn_path} is not an MRG archive")
        count = struct.unpack_from("<I", head, 4)[0]
        table = self.iso.read_slice(self.drgn_path, 8, count * 8)
        self.table = []
        for i in range(count):
            if i * 8 + 8 > len(table):
                break
            off, sz = struct.unpack_from("<II", table, i * 8)
            self.table.append((off * 0x800, sz) if sz else None)

    def close(self):
        self.iso.close()

    def cuts(self):
        """Cuts whose map belongs to this disc (0..1023)."""
        return self.newroot.cuts_for_disc(self.raw)

    def cut_file_index(self, cut):
        m = self.newroot.map_for_cut(cut, self.raw)
        return None if m is None else m[1]

    def table_entry(self, index):
        if index is None or index < 0 or index >= len(self.table):
            return None
        return self.table[index]

    def _read_blob(self, index):
        entry = self.table_entry(index)
        if entry is None or entry[1] == 0:
            return None
        return self.iso.read_slice(self.drgn_path, entry[0], entry[1])

    def cut_blob(self, cut):
        """Raw submap directory MRG for `cut`, or None when the slot is empty."""
        return self._read_blob(self.cut_file_index(cut))

    def summary(self, cut):
        """Cheap header-only description of a cut for pickers; None if no map."""
        fidx = self.cut_file_index(cut)
        entry = self.table_entry(fidx)
        if entry is None or entry[1] == 0:
            return None
        try:
            blob = self._read_blob(fidx)
            mrg_count = struct.unpack_from("<I", blob, 4)[0]
            env_at = 8 + mrg_count * 8
            if env_at + 0x18 > len(blob):
                return None
            env = parse_env(blob[env_at:])
            bg = [t for i, t in enumerate(env["tiles"])
                  if i < env["nbg"] and t["tile_type"] == TILE_BACKGROUND]
            if not bg:
                return None
            left = min(t["offset"][0] for t in bg)
            top = min(t["offset"][1] for t in bg)
            right = max(t["offset"][0] + t["vram"][2] for t in bg)
            bottom = max(t["offset"][1] + t["vram"][3] for t in bg)
            sub = Mrg(blob, sector_aligned=False)
            tmd = Tmd(sub.blob(2))
            ncoll = len(tmd.objects[0]["prims"]) if tmd.objects else 0
            words = self.newroot.collision_entries(cut)
            return {
                "cut": cut, "w": right - left, "h": bottom - top,
                "nall": env["nall"], "nbg": env["nbg"], "nfg": env["nfg"],
                "tims": max(0, sub.count - 3), "collision": ncoll,
                "transitions": len(words),
            }
        except (ValueError, struct.error, KeyError, IndexError):
            return None

    def load_cut(self, cut):
        """Decode everything the importer needs for one cut; None if no map."""
        blob = self.cut_blob(cut)
        if blob is None:
            return None
        sub = Mrg(blob, sector_aligned=False)
        env = parse_env(sub.blob(0))
        tims = []
        for i in range(sub.count - 3):
            raw = sub.blob(3 + i)
            if raw is not None:
                tims.append(Tim(raw))
        tmd = Tmd(sub.blob(2))
        obj = tmd.objects[0] if tmd.objects else None
        infos, vinfos = parse_collision(sub.blob(1), obj) if obj else ([], [])
        words = self.newroot.collision_entries(cut)
        return {
            "cut": cut,
            "env": env,
            "tims": tims,
            "tmd": tmd,
            "collision": infos,
            "vertexinfo": vinfos,
            "transition_words": words,
            "transitions": parse_transition_words(words),
        }


# ---------------------------------------------------------------------------
# Camera
# ---------------------------------------------------------------------------

def _mat_mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def camera_basis(viewpoint, refpoint, rotation=0):
    """PSX view matrix of GsSetSmapRefView2L as (right, down, forward) vectors
    in PSX world space (X right, Y down, Z forward).

    `rotation` is the RAW viewpointTwist shifted by 12 (the <<12 value, 4096 per
    turn), matching RVIEW2.viewpointTwist_18.
    """
    # Standard column-vector matrices (JOML m<col><row> assignments).
    m = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    if rotation:
        # FUN_8003d5d0(-twist): rads = (-twist / 360) * (2*pi / 4096)
        rads = -(rotation * (2.0 * math.pi)) / (4096.0 * 360.0)
        s = -math.sin(rads)
        c = math.cos(rads)
        rz = [[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]]
        m = _mat_mul(m, rz)
    dx = refpoint[0] - viewpoint[0]
    dy = refpoint[1] - viewpoint[1]
    dz = refpoint[2] - viewpoint[2]
    length = math.sqrt(dx * dx + dy * dy + dz * dz)
    if length == 0.0:
        return (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)
    horizontal = math.sqrt(dx * dx + dz * dz)
    ny = dy / length
    nh = horizontal / length
    # rotation around X (pitch), applied after the yaw below
    rx = [[1.0, 0.0, 0.0], [0.0, nh, -ny], [0.0, ny, nh]]
    m = _mat_mul(m, rx)
    if horizontal != 0.0:
        nx = -dx / horizontal
        nz = dz / horizontal
        # rotation around Y (yaw)
        ry = [[nz, 0.0, nx], [0.0, 1.0, 0.0], [-nx, 0.0, nz]]
        m = _mat_mul(m, ry)
    # p_view = m * (p - eye): m's rows are the camera axes in PSX world space
    right = (m[0][0], m[0][1], m[0][2])
    down = (m[1][0], m[1][1], m[1][2])
    forward = (m[2][0], m[2][1], m[2][2])
    return right, down, forward


def camera_twist(rotation):
    """RVIEW2.viewpointTwist_18 from EnvironmentFile.rotation (degrees)."""
    return int(rotation) << 12


def camera_fov_h(proj):
    """Horizontal field of view in radians for the 384x240 display (GTE H = proj)."""
    return 2.0 * math.atan(SCREEN_HALF_W / float(proj))


def camera_fov_v(proj):
    """Vertical field of view in radians for the 384x240 display (5/6 Y scale)."""
    return 2.0 * math.atan(SCREEN_HALF_H / (SCREEN_Y_SCALE * float(proj)))


def project_point(point, viewpoint, refpoint, rotation, proj):
    """Project a PSX world point to 384x240 display pixels (sx, sy, depth)."""
    right, down, forward = camera_basis(viewpoint, refpoint, camera_twist(rotation))
    vx = point[0] - viewpoint[0]
    vy = point[1] - viewpoint[1]
    vz = point[2] - viewpoint[2]
    depth = vx * forward[0] + vy * forward[1] + vz * forward[2]
    if depth <= 0.0:
        return None
    x = vx * right[0] + vy * right[1] + vz * right[2]
    y = vx * down[0] + vy * down[1] + vz * down[2]
    return (SCREEN_HALF_W + proj * x / depth,
            SCREEN_HALF_H + SCREEN_Y_SCALE * proj * y / depth, depth)


def to_blender(p, scale=GAME_SCALE):
    """PSX world (X right, Y down, Z forward) -> Blender (Z up) metres."""
    return (p[0] * scale, p[2] * scale, -p[1] * scale)


def camera_world_matrix(viewpoint, refpoint, rotation, proj, scale=GAME_SCALE):
    """Row-major 4x4 Blender matrix for the game camera (Blender camera looks
    down local -Z, local +Y is up)."""
    right, down, forward = camera_basis(viewpoint, refpoint, camera_twist(rotation))
    r = to_blender(right, 1.0)
    u = to_blender(down, -1.0)
    f = to_blender(forward, 1.0)
    e = to_blender(viewpoint, scale)
    return [
        [r[0], u[0], -f[0], e[0]],
        [r[1], u[1], -f[1], e[1]],
        [r[2], u[2], -f[2], e[2]],
        [0.0, 0.0, 0.0, 1.0],
    ]


# ---------------------------------------------------------------------------
# Whole-cut import bundle helper
# ---------------------------------------------------------------------------

def load_scene(disc, cut, foregrounds=True):
    """Decode a cut for import: data, composite background and collision mesh inputs."""
    data = disc.load_cut(cut)
    if data is None:
        raise ValueError("cut %d has no submap on this disc" % cut)
    data["background"] = compose_background(data["env"], data["tims"], foregrounds=foregrounds)
    return data
