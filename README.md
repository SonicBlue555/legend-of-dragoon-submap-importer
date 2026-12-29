# Legend of Dragoon Submap Importer for Blender

Blender importer for **The Legend of Dragoon** (PSX, 4 discs) submap cuts: the
composited background, the game camera and the collision mesh, read straight from
the disc images.

No game data is included: you need your own copy of The Legend of Dragoon to use
the importer.

Supported source: The Legend of Dragoon PSX disc images (`.cue`/`.bin`/`.iso`),
either one disc image or a game folder holding the disc folders/images. Tested
with the Japanese/Asia 4-disc release (SCPS_101.19/101.20 and Discs 3-4): 1277
maps in total - Disc 1 456, Disc 2 356, Disc 3 148, Disc 4 317.

## Features

- **Import Submap picker** (floating dialog): set **Source** to the game folder
  (it finds the disc folders and `.cue`/`.bin`/`.iso` images inside it), a single
  disc folder or a disc image. Pick a **Disc** (shown when several discs are
  found), optionally type in **Search** to filter, pick a **Cut** and OK. Cut
  labels look like `Cut 018 - 512x512 - 8 bg + 20 fg - 118 coll - 2 trans`
  (cut id, composed canvas size, background + foreground tile counts, collision
  primitives, transition entries); Search matches words in that label, e.g.
  `018`, `512x512`, `8 bg`, `coll`, `trans`. Empty cut slots (e.g. 59-64, which
  hold no map data) are left out. Some cuts have an early map on an earlier
  disc and a later (chapter 2+) variant on Disc 2 or Disc 4; the map belonging
  to the chosen disc is imported, like the game does.
- **Background** - the submap canvas is assembled from the TIM textures: the
  background tiles (tile type `0x4e`) are placed at their offsets, then the
  foreground cutout tiles are drawn on top at their offsets with colour 0
  transparent (they fill the `0x7fe0` placeholder holes of the tiles, giving the
  complete painted background). Canvas sizes range from 384x256 to 640x512
  (widest 768x256, 11 sizes in total). The composite is shown on a **backdrop
  plane** parented to the camera at 1 canvas pixel = 1 display pixel, centred
  in the 384x240 submap display and cropped like the game's screen-space
  background (a 384-wide canvas fills the width; taller canvases show their
  central 240 rows). The image is an emission material with Closest sampling
  and is packed into the .blend by default (the PNG is generated in memory;
  nothing is written to disk).
- **Camera** - the cut's viewpoint, ref-point, rotation (roll) and projection
  distance from its environment file. Submaps run at the PSX 384x240 mode
  (4:3 non-square pixels: GsInitGraph scales view-space Y by 5/6, i.e. pixel
  aspect 1.2). The Blender camera uses the game's GTE projection: horizontal
  FOV `2*atan(192 / projectionDistance)` and vertical
  `2*atan(144 / projectionDistance)`. The scene's output resolution is set to
  384x240 with pixel aspect 1:1.2 (a 4:3 display); the collision geometry lines
  up with the game camera to sub-pixel accuracy.
- **Collision** - the cut's flat-shaded TMD collision model (quads and
  triangles), with faces coloured by the collision/transition entries:
  grey-blue default, **red** blocked (`0x8`), **green** map transition (`0x10`),
  **yellow** shop/inn (`0x20`). Transition/blocked/shop entries are listed on
  the Collision object's `lod_transitions` custom property (e.g.
  `prim 4 -> cut 114 (scene 1)`).
  The mesh displays as wireframe by default and its collection is hidden from
  renders (the game draws collision only as the floor/objects layer).
- **Outliner / N-panel** - each import creates one root collection
  `LoD Cut NNN` with `Cameras`, `Backgrounds` and `Collision` children. The 3D
  View **LoD** tab has the import button, **Toggle Collision Style**
  (wireframe / solid faces) and per-collection viewport/render visibility
  buttons. Re-importing a cut replaces its previous objects and data blocks.
  The last Source is saved in the add-on preferences.

Not imported: 3D scene objects (sObj models and scripts), script-driven
foreground cutout motion/parallax, battle scenes and audio.

The add-on makes no edits to the game data; backgrounds are decoded in memory.

## Installation

1. Open Blender.
2. `Edit > Preferences > Add-ons`.
3. Use `Install from Disk...` and select `lod_submap_importer-0.1.0.zip` (from
   the Releases page).
4. Enable **Legend of Dragoon Submap Importer**.

## Usage

- `File > Import > Legend of Dragoon Submap...`, or the **LoD** tab in the 3D
  View N-panel > **Import Submap...**.
- Set **Source** to the folder holding the Legend of Dragoon discs (or a disc
  folder / disc image), pick the **Disc**, filter with **Search** if wanted, pick
  the **Cut** and press OK.
- For accurate colours set the scene's **View Transform** (Output Properties >
  Color Management) to **Standard** - Blender's default AgX filmic look changes
  the painted background colours. The backdrop plane is real geometry with an
  emission material: it shows in F12 renders, and in the viewport under Material
  Preview / Rendered shading (Solid shading shows the wireframe collision over a
  flat card).
- Collision target cuts in `lod_transitions` are plain cut ids: import that cut
  from the picker to inspect the connected map.

## Tests

Tests take the Legend of Dragoon discs folder as an argument or from the
`LOD_DISC_DIR` environment variable; there is no built-in default. For the
Blender tests pass the folder after `--`, e.g.
`blender.exe --background --python test_operator.py -- "<path-to-LoD>"`.

```
python test_lodlib.py [DiscDir]                                  # pure-Python parser checks (no Blender)
blender.exe --background --python test_operator.py -- [DiscDir]  # add-on registration, picker, imports, toggles
blender.exe --background --python test_alignment.py -- [DiscDir] # Blender camera vs game projection, card pixel mapping
blender.exe --background --python test_render.py -- [DiscDir]    # rendered frame vs composited background
```

## License

GPL-3.0 - see [LICENSE](LICENSE).

The submap formats (NEWROOT cut table, DRGN2x MRG archives, environment camera
and tile metrics, TIM layout, flat TMD collision model and collision entries)
were worked out with reference to the Legend of Dragoon decompilation
[Legend-of-Dragoon-Modding/Severed-Chains](https://github.com/Legend-of-Dragoon-Modding/Severed-Chains)
and the file tooling in
[Legend-of-Dragoon-Modding/lodmods](https://github.com/Legend-of-Dragoon-Modding/lodmods)
(GPL-3.0); this add-on is an independent Python implementation.

The Legend of Dragoon is a trademark of Sony Interactive Entertainment. This
project is not affiliated with or endorsed by Sony Interactive Entertainment and
ships no game data.
