# Changelog

## 1.69.3
- 3D: P shows / hides the pivots (Model ▸ Show pivots); with images P stays the 360° view

## 1.69.2
- 3D: under the Pivot label, how far it is from 0, 0, 0 along X / Y / Z, in the units in use (the dashed line to 0, 0, 0 is where Move to 0, 0, 0 takes the model)

## 1.69.1
- Fix: with Show pivots on, a newly opened model did not show its pivot until a pivot command was used

## 1.69.0
- 3D grid at the world's 0 (Y = 0), centred on 0, 0, 0 with the axes – as in 3ds Max / Blender; Ctrl+B (Drop to origin) puts the model on it. The arrow of the Grid button switches back to "Grid under the model" (remembered)

## 1.68.4
- 3D: the pivot and the world axes are told apart – the pivot is labelled "Pivot" (or "Pivot (at 0, 0, 0)"), the long axes "World 0, 0, 0" where they meet, and a dashed line joins the pivot to 0, 0, 0 when they are apart (Move to 0, 0, 0 brings it along that line)

## 1.68.3
- Fix: in a model with one object the whole-model pivot and the object's pivot were two different points – after Model ▸ Move to 0, 0, 0 the selected object's gizmo could stay in its old place; they are now one and the same
- Fix: objects' own pivots always move along when the whole model is moved (before, an object first selected after the move could show its pivot where it was)

## 1.68.2
- About: up to date – images and 3D features (tileable textures, rulers and guides, asset preview, turntable …), Pillow / ffmpeg versions, and all current shortcuts (3D: D display mode, Q / W / E / R gizmo, H hide, Ctrl+B, Ctrl+Shift+P / T …)
- README: missing shortcuts added to the tables

## 1.68.1
- Turntable: GIF / WebP work without Pillow too (made with ffmpeg then); formats that cannot be made are reported before rendering starts, not after the MP4 is written

## 1.68.0
- Turntable (3D: Save view ▾ ▸ Turntable…, Ctrl+Shift+T): camera goes round (light stays on the object) or object turns (studio light); frames, fps, direction, camera height, start angle; square / 16:9 / 9:16 sizes; transparent / one colour / gradient background; object fills the frame in every frame
- Saves MP4, animated GIF, animated WebP, PNG sequence and / or a sprite sheet (+ .txt with columns, rows, fps); next to the model or in a folder; Folder… for every model in a folder
- New library: Pillow (for GIF / WebP) – run install.bat again

## 1.67.0
- Asset preview (3D: Save view ▾ ▸ Asset preview…, Ctrl+Shift+P): square thumbnail 256 – 2048 px, transparent / one colour / gradient background, 3/4 view from above, front or current view, object filling the frame with a margin, base colour textures
- Saved next to the model with the same name (Chair.fbx → Chair.png) or anywhere; **Folder…** makes previews for every model in a folder and its subfolders, skipping ones that already have a picture; a model's own textures are never replaced

## 1.66.0
- Tileable texture window: **Channel** – show / save one channel as grey; packed maps named (ORM, ARM, RMA … by file name or the Maps layout; glTF Roughness / Metallic as Occlusion / Roughness / Metallic)
- **Save channels separately…** – splits a packed map into grey textures (T_Rock_ORM → T_Rock_Roughness, T_Rock_Metallic …); flat channels skipped

## 1.65.2
- Fix: the Tile… button was missing from the top bar in 3D mode (Ctrl+T worked)

## 1.65.1
- Ctrl+Alt edge snapping: Ctrl / Alt are read from the keyboard directly (not only from the mouse event); the picture's own border counts as an edge; works when the mouse is beside the picture; search ±20 px; the status bar says whether an edge was found

## 1.65.0
- Ctrl+Alt while dragging a guide or the ruler 0: snaps to the nearest edge in the picture (within about 16 screen px) – colour edges and, stronger, transparency edges; the line sits exactly between the two pixels

## 1.64.0
- Tileable textures – Tile… in the top bar (Ctrl+T), in images and in 3D (any texture of the model):
  - Repeat preview 1×1 … 4×4 with tile borders, zoom and pan
  - Offset by half (edges meet in the middle)
  - Make seamless: edges blended with the texture shifted by half, adjustable blend width
  - Save… at full resolution as a new file, same format and bit depth or PNG / TIFF / JPEG / EXR / TGA

## 1.63.0
- Guide colour: Yellow, White, Cyan, Magenta, Green, Red, Black or any custom colour – in the Overlays window (Guides: Colour), Overlays ▸ Guide colour, and the right-click menus of a guide and of the rulers

## 1.62.7
- Shift while moving the compare wipe line: it sticks to the nearest guide (vertical and horizontal, within 30 px)

## 1.62.6
- Fix: the compare wipe line could not be dragged when it lay on a locked guide; a locked guide no longer blocks it

## 1.62.5
- Alt while dragging a guide: it jumps exactly to the image centre

## 1.62.4
- Alt while moving the ruler 0: it jumps exactly to the image centre

## 1.62.3
- Fit leaves room for the rulers when they are on, so the image is no longer hidden under them; showing / hiding the rulers refits

## 1.62.2
- Ctrl+L locks / unlocks the guides (also shown in Overlays ▸ Lock guides and the Overlays window); the status bar says which

## 1.62.1
- Moving the ruler 0 steps like the guides: 1 unit, Shift 10, Ctrl+Shift 100, Ctrl 0.1 (counted from the image corner); its position is shown while dragging

## 1.62.0
- Ruler 0 can be moved, as in Photoshop: drag from the corner where the rulers meet and drop where the 0 should be (Ctrl: sub-pixel). Values left of and above it are negative
- Double-click the corner (or right-click a ruler ▸ Reset the 0) puts it back at the image corner
- The 0 belongs to the sequence like the guides: kept in sessions, reset when another sequence is opened

## 1.61.1
- Right-click a ruler: its units (pixels, percent, UV, mm, cm, inches), DPI from the file on / off, Set DPI…, Hide rulers

## 1.61.0
- Rulers and guides in other units: pixels, percent, UV 0–1, millimetres, centimetres or inches (Overlays window, or Overlays ▸ Ruler units); the unit is shown in the ruler corner
- mm / cm / inches use the print resolution stored in the file (PNG, TIFF, JPEG …) – or the DPI set in the Overlays window when the file has none, or when "from the file" is off
- The guide position while dragging, the exact-position window and the steps (no key / Shift / Ctrl + Shift / Ctrl) follow the units – e.g. 1 / 10 / 100 / 0.1 mm

## 1.60.4
- Fixed: right-clicking a toolbar showed a menu that could hide every toolbar with no way to get them back (only a restart did); that menu is gone

## 1.60.3
- Images: Print and PDF are one button in the top bar – click: Print; the arrow: Print, PDF (Ctrl+P as before)

## 1.60.2
- Guides belong to the open sequence: a newly opened sequence starts without them (before, the guides of the last sequence stayed); session and look files keep them, renaming keeps them
- Fixed: a horizontal guide dragged onto the left ruler was not deleted (now either ruler deletes any guide)

## 1.60.1
- Guides: over a locked guide the cursor shows "not allowed", and trying to drag it says in the status bar that guides are locked and how to unlock them (the click no longer scrubs frames)

## 1.60.0
- Guides: easier to grab – a wider hit area (8 px), and with Ctrl or Shift held the nearest guide is grabbed from up to about 40 px away (no frame scrubbing then); the step keys work at once (Shift 10 px, Ctrl + Shift 100 px, Ctrl 0.1 px)

## 1.59.1
- Guides: while dragging, Shift moves in steps of 10 px, Ctrl + Shift in 100 px and Ctrl in 0.1 px (Shift used to mean 0.1 px); whole pixels without a key

## 1.59.0
- 3D: Colour button next to Display – the model's colour where no texture is shown (textures off, or none): the material colour from the file, light / mid / dark grey, clay, blue-grey or any other; makes Check model highlights and UV seams easier to see; remembered

## 1.58.1
- README: new Blender screenshot (FBX for Blender: scale 1)

## 1.58.0
- FBX export: "FBX for" – Z up in centimetres (3ds Max, Unreal), Z up in metres (Blender), Y up in centimetres (Maya) or Y up in metres (Unity), so each program imports objects at 100 % scale (Blender showed 0.01 with centimetres)
- README: screenshots of an exported FBX in 3ds Max and Blender

## 1.57.3
- Fixed: the UV checker window stayed open after leaving 3D (e.g. opening a sequence)

## 1.57.2
- README: screenshots of the UV map, Check model, UV checker settings and A|B compare

## 1.57.1
- Authors in About, README and LICENSE: cancelius and Claude (Anthropic)

## 1.57.0
- Settings in 3D opens 3D settings (the image settings – RAM cache, frame rate, threads – do nothing for models): background colour (greys, black, white or any other; also used by Save view), the largest texture size (2048 – 16384 px, default 4096; "Open the model again" applies it – keeps 8K / 16K maps sharp, also in GLB export) and the size of the saved model checks (256 MB – 10 GB) with how much they use now and Clear saved checks

## 1.56.5
- Settings and About are on the right of the top bar for images too, in the same place as in 3D

## 1.56.4
- 3D: the Save view button sits in the top bar next to Export

## 1.56.3
- 3D toolbar: Save view, Print and PDF are one button – click: Save view; the arrow: Save view, Print, PDF (Ctrl+E / Ctrl+P as before)

## 1.56.2
- Fixed: in 3D the About button was pushed off the full 3D toolbar – it and the mouse hint are now on the right of the top bar

## 1.56.1
- README: Drop to origin (Ctrl+B) is handy for AI-generated models, which often have the pivot in the middle

## 1.56.0
- FBX export converts the points to centimetres with Z up (3ds Max, Unreal) – or Y up (Maya, Blender, Unity), chosen in the Export window – so the importer has nothing to convert: objects come in with 0° rotation and 100 % scale. Before, a glTF model (Y up, metres) came into 3ds Max rotated 90° and scaled 10 000 %

## 1.55.1
- Fixed: Ctrl+B (Drop to origin) and Ctrl+Z (Undo) did nothing once the Model menu had been opened – the menu registered the same keys again and Qt then ignored both; the menu now only shows them

## 1.55.0
- 3D: Drop to origin (Ctrl+B, first line of the Model menu) – in one step: the pivot to the lowest point (centre of the base), the object moved to 0, 0, 0 and its transforms reset (pivot at the origin, its own axes = world axes); for the selected objects (each on its own) or, with nothing selected, the whole model; one Ctrl+Z undoes it

## 1.54.0
- 3D: in the bounding box modes the size along X, Y and Z is written next to the box edges nearest the camera, in the axis colours and in the units in use (chosen in the toolbar, or the file's own) – for the selected objects; with nothing selected for every object when there are up to 8, else for the whole model

## 1.53.1
- 3D: Export… is in the top bar next to Open… (the same button that exports images when a sequence is open)

## 1.53.0
- 3D: two display modes – Bounding box (only the boxes of the objects) and Shaded + Bounding box (the model with its boxes); one box per object, the selected one in orange, faint where hidden; the Lines button sets their colour
- Export… moved to the 3D toolbar, next to Save view (Ctrl+Shift+E as before)

## 1.52.0
- 3D: Move / Rotate / Scale gizmo (Q / W / E / R, or the Select / Move / Rotate / Scale buttons) on the selected objects or the whole model – arrows and plane squares, rings, axis boxes and a centre box for uniform scale; the amount is shown while dragging; rotation and scale turn around each object's pivot
- Changes always go straight into the vertices (applied), are exported as they are and undone with Ctrl+Z
- World / Local axes (Local: the object's own axes from the file, turned along when it is rotated)
- Snap grid (ground grid steps), Snap ° (1, 5, 10, 15, 30, 45, 90°) and Snap % (1, 5, 10, 25, 50 %) – each on / off, the arrow picks the step; remembered
- Shortcut change: the display mode is now D (W is Move); in 3D, Q is Select and R is Scale (in images they still switch A / B and the red channel)

## 1.51.0
- 3D: Model menu – Pivot (bottom, centre, top, left, right, front, back, world origin, original from the file) for the selected objects (each its own) or the whole model; Move to 0, 0, 0 (pivot to the origin); Show pivots (X / Y / Z marks in the view); Undo (Ctrl+Z); Back to the file. The file itself is never changed
- 3D: Export… (Ctrl+Shift+E) – FBX (7.4 text), OBJ + MTL, GLB, glTF, USD, USDA, USDZ; the whole model, only the objects shown, the selected objects, or every object to its own file named after it; objects written at their pivots (OBJ: where they are), optionally all at 0, 0, 0; textures copied along (the original files when known) or packed into GLB / USDZ; materials with base colour, normal, roughness / metallic, occlusion and emissive maps; all UV sets (OBJ: the first); units and up axis kept (glTF: Y-up metres)
- Objects keep their pivot from the file (the node position)

## 1.50.0
- UV checker: finer cells – 64×64, 128×128 and 256×256 – and an 8192 px size; columns past Z are named AA, AB …
- Labels, arrows and subdivision lines are left out where the cells are too small for them (under 24 / 12 / 32 px); the window says so and suggests a bigger size or fewer cells

## 1.49.0
- UV checker settings (in the texture list, or Settings… next to the UV map background): Checker (two colours), Color grid or Grid lines; 2×2 – 32×32 cells; cell labels (A1 …), direction arrows (+V up) and subdivision lines, each on / off; the colours; size 512 – 4096 px; a live preview; Save PNG… to use the checker as a texture elsewhere; Reset
- The same checker is used on the model and in the UV map, and is remembered; the three fixed sizes (large / medium / small) became one "UV checker" entry

## 1.48.0
- UV map: texel density – the average (weighted by face area) with the low and high end (5 % / 95 %), in pixels per metre, for the texture size from the material's base colour map or one you pick (256–8192); for the whole model, the selected object or one UDIM tile; follows the units chosen in the toolbar
- UV map: Heatmap in 3D colours the model by texel density against the model's average or a target you set (px/m): dark blue under 0.6×, light blue 0.6–0.85×, green about right, yellow 1.2–1.7×, red over 1.7×, magenta for faces without UV area
- Saved model checks are worked out once more (they lack the face areas)

## 1.47.1
- 3D: the selected object's name is shown in a small orange tag above it (kept inside the view; not in saved views and prints)

## 1.47.0
- 3D: while any object is hidden, an orange note in the view says how many ("3 OF 19 OBJECTS HIDDEN – Alt+H shows all"); not in saved views and prints
- UV map: click a UV island to select its object (also in the 3D view); objects sharing the same UV space are picked one after another by clicking again; a click on an empty place clears the selection

## 1.46.1
- Fixed: parts of the 3D model (and the grid) could be cut off after Fit on a small object, hiding / showing objects or panning far – the clip planes now come from the whole model, not from the last Fit

## 1.46.0
- 3D: H hides the selected objects, Shift+H hides all but the selected, Alt+H shows every object again – also as buttons (Hide selected, Hide unselected, Show all) in the Objects list

## 1.45.0
- 3D: click an object in the view to select it – it is tinted orange with its outline (also seen faintly through other objects); Ctrl+click adds or removes objects; click an empty place to clear. Clicking a name in the Objects list selects it too
- Check model and UV map show only the selected object: its own problems, numbers, islands, seams, overlaps and space used ("Object: name" on top, "Whole model" to go back); the UV map shows the other objects' UVs faintly behind it. N-gons and loose vertices are read from the whole file, so they are shown with nothing selected

## 1.44.0
- UV map: an opacity slider next to Background (0–100 %) – fade the UV checker, map or picture so the UVs stand out; with Alpha on, a faded background is see-through; Save… uses the same opacity (a faded background is partly transparent in PNG / TGA / TIFF / EXR); double-click the number for 100 %

## 1.43.2
- UV map: the wire colour button sits right next to Wire

## 1.43.1
- README: 360° view also for HDRI panoramas (.exr / .hdr); Proxy 1/8 in the tips for large sequences

## 1.43.0
- UV map: Alpha button – what is transparent is shown over a checkerboard: the empty areas, and the background picture's own alpha (e.g. a PNG with transparency or a base colour map with alpha), like a saved PNG with alpha

## 1.42.0
- 3D: Objects (in the 3D toolbar) lists the separate objects of the model with a tick each to show or hide them – filter by name, All / None / Invert, Fit to the objects shown, double-click to show only one; the button shows how many are shown (e.g. Objects (3/5)); 3D sessions remember hidden objects
- 3D: models keep their separate objects with the names from the 3D program – before, every object with the same material was merged into one (sizes and positions are unchanged)
- Saved model checks are worked out once more (the objects are now separate)

## 1.41.1
- UV map: with one UDIM tile shown, every number is for that tile – islands, seams, mirrored faces and its face count (instead of "Outside 0–1"), besides space used and overlap
- UV map: a line under the numbers says what they are for (this tile, UV 1 with all its tiles, or all UV sets together)
- Saved checks from 1.41.0 are worked out once more (they lack the per-tile numbers)

## 1.41.0
- Check model: results are saved (in %LOCALAPPDATA%\EXRView\check, up to 1 GB, oldest removed first) – opening the same, unchanged model file again shows the check and the UV map at once; a note tells when it was worked out. A changed file is checked again; Check again always works it out anew
- Check model: Save report… writes the report to a text file next to the model (model_check.txt)
- Fixed: Check again did not really check again (it showed the earlier result)

## 1.40.0
- UV sets: models with more than one UV set (e.g. a lightmap UV) get a "UV 1 / UV 2 …" list in the 3D toolbar – the textures, UV checker and picture use the chosen set
- UV map: a list chooses UV 1, UV 2 … one at a time, or "All UV sets (overlaid)" with every set in its own colours (UV 1 blue, UV 2 orange …); the 3D model follows the chosen set
- UV map: UDIM tiles – borders and UDIM numbers (1001, 1002 …) on the map, and a list to show all tiles or one tile on its own, with space used and overlap for that tile; Save… then saves that tile
- Fixed: Textures could not be switched off while the UV checker or a picture was on a model without textures of its own
- Fixed: the material list of the UV map was not shown for models with several materials

## 1.39.0
- 3D: "Picture…" in the Textures list puts any picture (PNG, JPG, TGA, TIFF, EXR …) on the model as a temporary texture; while it is shown, an orange note in the viewport and the status bar says it is not one of the model's maps (the note is left out of saved views and prints)
- The last picture stays in the list for the next models; 3D sessions remember it

## 1.38.0
- UV map: a channel list next to Background shows one channel as grey – for glTF metallic-roughness "G – Roughness", "B – Metallic" and "R (occlusion, if packed)"; for pictures named like packed maps (…_ORM, _ARM, _RMA, _MRA, Unity mask …) the channels get their meaning from the layout; otherwise R, G, B, A
- Save UV map uses the chosen channel for the background

## 1.37.1
- 3D: the Lines button is also shown in Shaded + Wire, which has its own line colour (dark by default); Wireframe and X-Ray share the other one; both are remembered and saved in 3D session files

## 1.37.0
- UV map: Save… – the UV map as an image: PNG, TGA, TIFF or OpenEXR with an alpha channel (transparent where there are no UVs), or JPEG
- Size 512 – 8192 px, drawn again at that size (sharp wire at any size); the UV tile (normally 0–1, for painting textures) or all tiles in use
- Choose what goes in: wire (its colour and 1–8 px width), solid island colours, overlaps, the background (UV checker, a texture map or a picture) and the tile frame

## 1.36.0
- UV map: Background list instead of the Checker button – None, UV checker, any texture map of the material (base colour, normal, roughness / metallic, occlusion, emissive …) or any picture (PNG, JPG, TIFF, TGA, EXR …); repeated over every UV tile, remembered
- Double-click or right-click the bar between the model and the panels: back to the default sizes (UV map half, Check model about 1/5)

## 1.35.1
- Check model: "Show all in 3D" box at the top of the list switches every highlight on / off at once (shows ▣ when only some are on); it replaces the Show all / Hide all buttons
- Fixed: Show all put tick boxes also on lines with nothing to show (e.g. Separate parts, N-gons –)

## 1.35.0
- 3D: Lines button next to Display (shown in X-Ray and Wireframe) – colour of the X-Ray outlines and the wireframe lines: white, light / dark grey, black, yellow, orange, cyan, green, magenta, red or any other; remembered and saved in 3D session files
- X-Ray outlines are a little stronger

## 1.34.0
- Check model now opens as a narrow panel on the right of the 3D view (about 1/5) instead of a separate window; its highlights go away when it is closed
- UV map is its own button: it splits the view into the model and the UV map (half and half at first, drag the bar to resize)
- UV map: Wire, Solid (islands in colour), Checker, Overlaps and 0–1 frame can each be switched on / off, the wire colour can be chosen; zoom with the wheel, pan by dragging, double-click to fit; sharper (2048 px) map
- Both panels follow a newly opened model and close when going back to images

## 1.33.0
- 3D: Check model… – open edges, non-manifold edges, flipped neighbours (normals), degenerate and duplicate faces, separate and tiny loose parts, meshes without UVs, overlapping / mirrored / zero-area UVs, UVs outside 0–1, UV seams, n-gons and loose vertices (from OBJ, binary FBX and USD files)
- Tick a check to highlight it in the 3D view in its own colour (optionally also through the model); Show all / Hide all; Copy report
- UV map: islands in their own colours, overlaps tinted red, the UV wireframe and the measured tile; Islands, Seams, Space used, Overlap, Mirrored faces, Outside 0–1, UV sets – per material
- 3D: UV checker texture (large / medium / small) in the texture list – coloured, labelled cells with arrows show stretching, seams, rotation and mirrored UVs
- The number of UV sets of each mesh is now read

## 1.32.1
- Fixed: with Freeze on, the right-click info showed the file at the timeline position (e.g. the first image of a folder) instead of the frozen one on screen; it now shows the frozen file (A or B), marked "Frozen frame"

## 1.32.0
- Sessions of a sequence: when a sequence is opened on its own and session files (.exrv) for it are next to it (or one folder up), a "Sessions (n)" button appears at the bottom right with the list (newest first, the open one ticked) – one click opens the whole session; also Open… ▾ → Sessions of this sequence
- Opening just the sequence still brings back only its colours (grade, LUT / CDL, exposure, gamma, view, FPS); B, In / Out, markers and the rest come with a session
- register_exr.bat: .exrlook files get the EXR View icon and open with a double-click (run it once more)

## 1.31.0
- Replace A with… (Open… ▾, Ctrl+Alt+O, or drop files with Alt held): open a new render, video or image in place of A and keep the look – grade, LUT / CDL, exposure, gamma, view / OCIO, channel, overlays, guides, In / Out, markers, sound, FPS, loop mode and B
- Save look… / Apply look… (Open… ▾): the same without the files, as a small .exrlook file; dropping a .exrlook on the window applies it; a session file can be applied as a look too
- Fitted to the new files: guides scale with a different image size; In / Out and markers keep their frame numbers, or move along when the new files are numbered differently (e.g. 1–40 → 101–130); what does not fit is left out; the status bar lists every change

## 1.30.2
- With the rulers shown, the "Frozen at frame …" note and the loading / error note move below / beside the rulers instead of covering them

## 1.30.1
- Markers belong to the session: they are saved with Save session and cleared when another sequence is opened (no longer remembered per sequence)
- Renaming / renumbering the open sequence keeps its markers on the right frames

## 1.30.0
- Colour adjust: Open .cube… – a 3D LUT applied to what you see (after the view transform), on screen, in A|B (with "Also on B"), Export, Print and PDF; DOMAIN_MIN / MAX supported
- Colour adjust: Open .cdl… – an ASC CDL (.cdl, .cc, .ccc) applied to the scene-linear image before the sliders
- The opened LUT / CDL are shown under the buttons with ✕ to remove them; remembered per sequence and in session files
- Save .cube now bakes the opened CDL and LUT too; Save .cdl refuses to mix an opened CDL with slider changes (save a .cube instead)

## 1.29.0
- Timeline markers: right-click the timeline → Add marker at frame N… (or Ctrl+M for the current frame) – name, frame and colour (9 colours or any other)
- On the timeline: a coloured flag and line, with the frame number and name below; right-click menu: Show frame numbers / Show colours / Show names – each on its own
- Click a marker to go to its frame exactly, double-click to edit, right-click to edit / delete / delete all; Alt+← / Alt+→ jump to the previous / next marker; the tooltip shows frame and name
- Markers are remembered per sequence, saved in session files, and follow the frames when the files are renamed or renumbered

## 1.28.1
- Fixed: the ✕ button next to In / Out cleared only Out; now it clears both (like Alt+X)

## 1.28.0
- The Maps button is shown in the 3D viewer too
- 3D: Maps → Save model textures… writes every texture of the model as PNG, also the ones packed inside a GLB / FBX (BaseColor, Normal, ORM, AO, Emissive …); a glTF metallic-roughness map is saved as _ORM, ready for Extract channels
- 3D: Extract channels… asks for a texture (starting in the model's folder); Pack channels and Pack folder start next to the model; "Show channels as" is greyed out (3D has its own texture map / channel choice)

## 1.27.2
- In / Out: left-drag scrubbing on the image stays inside In / Out (one view width = the whole range, so scrubbing a short range is finer); the timeline below can still reach any frame

## 1.27.1
- Rename… button in the main toolbar (next to PDF…), besides Open… ▾ → Rename files… and F2

## 1.27.0
- Overlays – new **Overlays** button (Ctrl+'); its arrow picks centre cross, grid (rows × columns), rule of thirds, golden ratio, diagonals, safe areas (action / title %) and aspect-ratio masks (2.39, 2.35, 2, 1.85, 16:9, 4:3, 1:1, 4:5, 9:16 or custom, adjustable darkness)
- Overlay settings window with everything in one place, plus colour and opacity
- Rulers (Ctrl+R) in image pixels, with the image edges and the mouse position marked
- Guides: drag out of the top / left ruler, drag to move (position shown, Shift for tenths of a pixel), double-click for an exact position or Centre, drag back onto a ruler or right-click to delete; New guide…, Lock guides, Show guides (Ctrl+;), Clear guides
- Side by side: overlays and vertical guides on both images; 360° view: centre cross of the view
- Overlays, rulers and guides are remembered and saved in session files; never exported or printed

## 1.26.3
- Home / End and the ⏮ / ⏭ buttons go to In / Out when they are set; pressing again goes to the very first / last frame

## 1.26.2
- Session files remember Freeze: the frozen frame of A and / or B is held again when the session is opened

## 1.26.1
- In / Out: right-click on the In or Out button clears just that one (In goes back to the first frame, Out to the last)

## 1.26.0
- In / Out – new In and Out buttons next to Freeze (I / O): play only part of the sequence, e.g. frames 25–63 of 100; Shift+I / Shift+O go to In / Out, Alt+X or ✕ clears them
- The range is shown on the timeline (gold brackets, the rest dimmed); Loop, Ping-Pong and Once, the attached sound and loading of frames into RAM stay inside it; frames outside can still be scrubbed – Play goes back into the range
- Export opens with "From … to" set to In / Out; session files remember In / Out
- Freeze: in A|B compare the frozen frame is now written next to the A / B names (the separate note overlapped the names, e.g. when zoomed in); with the names switched off the note sits at the bottom
- A|B: the "Only <file>" checkbox in the B row is gone – Freeze B does the same; Compare → Open one image as B… stays

## 1.25.0
- Freeze – new button next to Folder (Shift+F): the picture stays on the current frame while the timeline, playback and sound go on; works for sequences and videos
- A|B compare: Freeze A and Freeze B in the B row (Shift+F / Ctrl+Shift+F) – the frozen side stays, the other keeps playing and scrubbing
- A blue note in the top-right corner shows what is frozen and at which frame; a frozen side never makes playback wait
- Freeze is released when a new sequence or B is opened, or when proxy or layer change

## 1.24.0
- A|B compare: a numbered file picked as B (e.g. kristalas_01.jpg next to kristalas_02.jpg …) can be shown alone – tick "Only kristalas_01.jpg" in the B row (untick for the whole sequence again); a note in the status bar points to it
- Compare → Open one image as B… opens only the chosen file from the start
- Session files remember a single-file B

## 1.23.0
- Proxy 1/8 in the main window: 64× less RAM, handy for previewing very large (8K) sequences
- "Add to name" next to Size – mark the size in the written file names with a size word (_half, _quarter, _eighth) or the resolution (_1024x1024):
  - Export: before the frame number, e.g. shot__01_1024x1024_0001.png, shot_half.0001.png
  - Extract / Pack channels and Pack folder: before the map name, e.g. T_Rock_half_ORM.png, book_1024x1024_AO.png, so packed files are still recognised
- The "Will be written as" box and the overwrite check use the new names

## 1.22.0
- Extract channels, Pack channels and Pack folder: new **Size** choice – full resolution, 1/2, 1/4 or 1/8 (averaged down, like a mip level); the "Will be written as" box shows the new size
- Export: 1/8 size added (besides full, 1/2 and 1/4)

## 1.21.0
- Rename files – Open… ▾ → Rename files… (F2): all frames of the sequence or only the current file (images or a video)
- New name, find / replace (match case optional), text before / after the name, separator (. _ - none) and lower / UPPER case
- Frame numbers: keep, shift so the first frame gets a new number (gaps kept), or renumber in order with a step (gaps closed); number of digits
- Preview of every old and new name; name clashes and characters Windows does not allow are shown in red and block the rename
- Safe renaming also when old and new numbers overlap (e.g. shift by +1); if anything fails, all files keep their old names
- Write renamed copies to another folder instead of renaming
- The attached sound (moved with the frame numbers), remembered look, Open Recent and nearby session files (.exrv) follow the new names
- Undo rename (Open… ▾), also after restarting

## 1.20.0
- Export: a new **Will be written as** box lists exactly how the files will be saved – file name(s), folder, format and bit depth, channels (RGB / RGBA, straight or stored alpha, and why alpha is left out), pixel size (also after 1/2, 1/4 or one stereo eye), compression and colour handling; it updates with every change
- Export to video: the box shows container and codec, the pixel size (padded to even), the encoder that will be used (NVIDIA NVENC or CPU), length, quality, 360° metadata and sound
- Pack channels: the same box with file name, PNG bit depth, RGB / RGBA, size (and whether maps are scaled) and which map or value goes into each channel; Extract channels shows the files, size and bit depth; Pack folder shows size and bit depth of each result
- Warnings in the export window are shown in amber
- Fixed: the default video name from an image sequence had a double dot (shot..mp4)

## 1.19.1
- 3D: resizing the window no longer resets the camera
- Fixed an error message when a 3D model was opened while frames of a sequence were still loading
- Session files for 3D models: the model, the camera (angle, distance, centre), Z-up, display mode, texture map / channel, textures, grid, axes and units

## 1.19.0
- Every sequence remembers its look: grade, exposure, gamma, view / OCIO and FPS come back when it is opened again; a sequence you have not changed opens neutral
- Session files (.exrv): Open… ▾ → Save session… (Ctrl+S) keeps a whole review – A and B, current frame, compare mode and wipe line, B colour, grade, exposure, gamma, view / OCIO, channel, checker, 360°, stereo eye, proxy, loop, FPS and attached sound; Open session…, double-click (register_exr.bat), drag and drop or Open Recent bring it back
- Session paths are stored absolute and relative, so a session moved together with its renders still opens

## 1.18.6
- Default frame rate: every image sequence opens at 30 fps (Settings → Frame rate changes it); videos still play at their own rate, so a video no longer leaves its rate behind for the next sequence

## 1.18.5
- Loop with sound: the sound now goes round with the sequence without stopping the sound device; very short sequences (e.g. 9 frames at 30 fps) were silent because the device was restarted every few tenths of a second

## 1.18.4
- Playing with sound on a slow computer: when the frame the sound has reached is not loaded yet, the newest loaded frame is shown and the sound goes on (frames are skipped, like in a video player) instead of pausing again and again; it waits only when no newer frame is loaded

## 1.18.3
- Sound longer than the sequence: the sound stops when the sequence ends (it used to keep playing on the last frame); with Loop it starts again with the sequence, in Ping-Pong the backward pass is silent

## 1.18.2
- An attached sound is always shown: the ♪ button shows its file name on an amber background (also for a video whose own sound it replaces); the tooltip tells where it starts and how to remove it

## 1.18.1
- Sound on Windows: "no sound device found" – the light PySide6 package has no Qt audio backend, so sound now plays through Windows' own WinMM (nothing to install)

## 1.18.0
- Sound – new ♪ button next to FPS:
  - Videos play with their own sound
  - Image sequences: attach a sound file (WAV, MP3, AAC, FLAC, OGG … or a video's sound); "Sound starts at frame…" moves it; remembered per sequence
  - While playing forwards the picture follows the sound clock, so they stay in sync; scrubbing, stepping and backwards playback are silent
  - M mutes; volume slider in the ♪ menu
  - Export to MP4 / MOV includes the sound, cut to the exported range (AAC in MP4, PCM in ProRes)

## 1.17.0
- Video files open like a sequence: MP4, MOV, MKV, AVI, WebM, MXF and more; frame-accurate scrubbing, Ping-Pong, 360° view, A|B compare, Grade and Export; the frame rate comes from the file (no sound)
- Export to video: MP4 – H.264, MP4 – H.265 (HEVC) and MOV – ProRes 422 HQ, with the colours as seen; quality High / Good / Small file; NVIDIA NVENC when available (falls back to the CPU), 6K / 8K H.264 on the CPU
- 360° video: equirectangular metadata (mono, stereo top / bottom, left / right) for YouTube and VR players
- Export from a video to image files (one file per frame)
- Videos whose decoder used the wrong colour matrix (e.g. ProRes) are corrected automatically
- New requirement: imageio-ffmpeg (run install.bat once after updating)
- Open Recent / Open recent as B: a sequence is listed once, whichever of its frames was opened (before, shot.0001.exr and shot.0050.exr made two identical "shot.####.exr" lines)

## 1.16.2
- Swap A ↔ B now swaps the sides on screen: in Wipe the image on the left goes to the right, in Side by side the two change places, in A / B the other image is shown; the names follow
- The old role swap (B drives the timeline) is in the Compare menu as "Make B the main sequence (timeline)"

## 1.16.1
- A|B compare has its own toolbar row, shown only while B is open: B's name, A / B / Wipe / Side by side / Difference buttons, line presets (in Wipe), difference strength (in Difference), B colour, Grade on B, Names, Swap A ↔ B and Close B

## 1.16.0
- Colour adjust – new **Grade** button: temperature, tint, contrast (around 18 % grey), saturation, lift, gamma and gain on the linear image, before the view transform
  - Ctrl+G switches it on / off for before / after; the button shows Grade ● while on
  - A|B compare: "Also on B" grades B too, or untick to compare a graded A with the original B
  - Used by Export, Print and PDF ("as seen"); remembered between sessions
  - Save .cube (3D LUT for sRGB footage, e.g. After Effects Apply Color LUT) and .cdl (ASC CDL for scene-linear footage – Resolve, Nuke, OCIO); both include exposure

## 1.15.6
- RAM cache and Threads moved from the toolbar to a new Settings window (button at the right end of the second toolbar), to keep the toolbar for viewing controls
- Click the word "Gamma" to reset gamma to 1.00 (like "Exposure" and the exposure number reset exposure to 0)

## 1.15.5
- A|B compare: right-click shows the info of the image under the cursor – A or B (with B's own file, frame and missing frames)
- A|B compare: B can have its own colour handling – Compare → B colour: Same as A, Linear (raw) (for a display-ready PNG / JPG), sRGB, Rec.709, Gamma 2.2, or with OCIO its own input space (e.g. A in ACEScg, B in sRGB); display and view stay shared; B's name shows the setting, e.g. "B · Linear (raw)"
- Side by side: the view now fits both images also when B's first frame arrives after switching the mode

## 1.15.4
- Folder mode: a folder that holds only one numbered sequence is opened as that sequence, so frame numbers are kept and missing frames are found (before, the files were just numbered 1, 2, 3 … and gaps were not noticed)

## 1.15.3
- A|B compare: missing, empty and broken frames of B are found and shown too – in the warning bar ("A: …", "B: …"), in the sequence check list and as red marks on the timeline
- When B has no frame for the current frame number (or it is broken), B's side is left empty with a red "B: frame N missing" note, instead of quietly showing another frame; playback does not stop on it

## 1.15.2
- A|B wipe: the A / B names are placed in the corner of each side farthest from the line, away from the middle of the frame
- A / B names can be switched off: Compare → Show A / B names, or Shift+N (remembered)

## 1.15.1
- A|B wipe line can be moved anywhere and turned to any angle: drag the dot to move it, the ring to turn it (Shift: 15° steps), double-click a handle to reset; Compare → Wipe line: vertical, horizontal, diagonal
- B is always one sequence or one still image, never "all images of the folder"; a still B stays on every frame
- If A is a still image and B a sequence, they are swapped automatically so the sequence drives the timeline

## 1.15.0
- A|B compare – new **Compare** button: open a second sequence (B) and compare it with the current one (A)
  - Wipe with a draggable line, side by side, difference |A − B| with ×1 / ×4 / ×16 / ×64 strength, or one image at a time (Q flips A / B; Shift+Q next mode)
  - Both play and scrub together; B follows A by frame number; playback waits for both frames; the RAM cache is shared half and half
  - Works in the 360° view; exposure, view, channel and stereo apply to both; pixel values show whether they come from A or B
  - Open B from the menu, from recent files, with Ctrl+Shift+O or by dropping a file with Ctrl held; Swap A ↔ B; Close B

## 1.14.0
- Checker background is adjustable: the arrow on the Checker button chooses soft (new default), medium (the old look), strong or light checker, solid dark grey, black, white or any colour, and small, medium or large squares; remembered between sessions

## 1.13.4
- 3D viewer: models whose file does not link any textures (typical for Quixel Megascans FBX) get them by file name: images next to the model or in textures/ named like the model, e.g. Rock_Low.fbx → Rock_Low_4K_BaseColor.jpg, _Normal, _Roughness, _AO, _Metallic, _Opacity, _Displacement (the highest resolution is used); the model info says which files were used

## 1.13.3
- 3D viewer: .gltf files with separate .bin / texture files whose names contain spaces or brackets (e.g. Blender's "old_book_(GLTF).bin") now open; before, "could not open referenced file" was shown
- 3D viewer: materials that no part of the model uses are no longer counted (e.g. the extra default material added to glTF / GLB files); the model info lists each material with its texture maps
- 3D viewer: when the model has textures but Textures is switched off, the status bar says "Textures are off – press T to show them"

## 1.13.2
- 3D viewer texture list: the glTF Roughness / Metallic map can be shown one channel at a time as grey – Roughness (G), Metallic (B), and Occlusion (R)

## 1.13.1
- 3D viewer: fixed GLB / glTF models showing the wrong texture (e.g. the normal map instead of the base colour) when the file stores its images in a different order (common with Blender exports)
- 3D viewer: new texture list next to Textures – show the model with its Base colour, Normal, Roughness / Metallic, Occlusion, Emissive ... maps (all maps of glTF, FBX, OBJ and DAE materials)
- Model info lists the texture maps

## 1.13.0
- Channel-packed texture maps – new **Maps** button:
  - Show channels as ORM (Unreal / glTF), ARM, RMA, MRA, Unity Mask Map or your own layouts: channel buttons and the pixel readout show the map names; raw values; recognised automatically from the file name (_ORM, _MaskMap ...)
  - Extract channels: one greyscale PNG per map (T_Rock_ORM.png → T_Rock_AO / _Roughness / _Metallic.png), also for all packed files in the folder
  - Pack channels: build a packed PNG from separate maps; Find maps fills the set from one file; per channel: source channel, Invert, value for a missing map; different sizes are scaled to the largest
  - Pack folder: pack every texture set in a folder (and subfolders); Gloss / Smoothness is inverted to Roughness automatically
  - 8 or 16-bit PNG; alpha is stored as data, never premultiplied
- Packed textures with alpha (e.g. Unity Mask Map) are shown with their true channel values
- README: Feedback section

## 1.12.5
- Save as PDF: overwriting an existing PDF that is open in another program now shows a clear message instead of "could not start printing"; the PDF is written to a temporary file first, so a failed save never damages the old file

## 1.12.4
- 3D Print / PDF and transparent Save view: fixed jagged "staircase" edges and dark fringes around the model and on grid lines (the empty background is now cleared as true premultiplied transparency)

## 1.12.3
- Save view: grid and axis lines no longer make an opaque background partly transparent (the alpha channel stays solid)
- Save view: "Transparent" background is now the default for PNG (object alpha 1, background alpha 0)

## 1.12.2
- About window and README describe everything the program does now; About also lists the 3D library versions

## 1.12.1
- The About button (version) is now also shown in the 3D viewer toolbar

## 1.12.0
- Sequence check: a clearly visible bar at the bottom warns about missing frames, empty files, suspiciously small files and unreadable frames
- Problems are marked on the timeline (red ticks for missing frames, red / orange blocks for broken / suspicious files)
- Click the bar for the full list (Copy list) and "Check all frames", which reads every file in the background; a green "All frames checked: OK" confirms a clean sequence

## 1.11.0
- 3D viewer: Save view… (Ctrl+E) – PNG / JPEG at 1×, 2× or 4× the window size (rendered again at that size, not stretched), dark or transparent background, with or without grid and axes
- Print… (Ctrl+P) and PDF… for the current frame (as seen on screen) and for the 3D view: A4 page, orientation by image shape, caption with file name, frame and date; 3D views are printed on white

## 1.10.1
- Fixed: BMP files were missing from the Open dialog's image filter
- More image formats can be opened: WebP, PSD (merged image), GIF, JPEG 2000, JPEG XL, DDS, PPM / PGM, Cineon, SGI

## 1.10.0
- Image export (Export… button or Ctrl+E): current frame / range / whole sequence / all folder images
- Formats: PNG (8/16-bit), JPEG (quality), TIFF (8/16-bit, compression), OpenEXR (half/float, compression), TGA, DPX, BMP
- Colours as seen on screen (view transform or OCIO, exposure, gamma, channel) or raw values; alpha is un-premultiplied for PNG/TIFF/TGA
- Half / quarter size, current stereo eye only
- Multilayer EXR: export the current layer or all layers, one file per layer; raw EXR export keeps channel names (e.g. a Depth layer stays a single Z channel)
- Background export with progress and Cancel; source images are never overwritten

## 1.9.0
- Folder browsing like Windows Photos: a single image that is not part of a sequence opens with all images of its folder (natural sort, mixed formats and sizes)
- Folder button next to the playback controls: show all images in the folder instead of only the numbered sequence
- In folder mode the window title shows the current file name and its position (e.g. 3 / 25)

## 1.8.3
- 3D viewer: X-Ray display mode – see-through faces with the model's real edges (outlines and creases, without triangle diagonals), hidden edges visible too

## 1.8.2
- 3D viewer units: read from FBX (binary and ASCII), USD, DAE and glTF; for OBJ / STL / PLY / 3DS choose them in the new Units list
- Grid cells in round real sizes (1 mm, 1 cm, 10 cm, 1 m ...) with the cell size and units shown in the bottom-left corner
- Model info shows the size in real units

## 1.8.1
- 3D viewer: coloured X / Y / Z axes at the model's origin (Axes button, X key) and small always-visible axes in the bottom-left corner
- FBX and OBJ files that also contain lines / splines no longer fail to load: lines are skipped
- Built-in binary FBX reader as a fallback (also reads textures embedded in the FBX)

## 1.8.0
- Simple 3D model viewer: OBJ, FBX, GLB / glTF, USD / USDA / USDC / USDZ, STL, PLY, DAE, 3DS
- Shaded with base colour textures (also embedded GLB / USDZ textures), Shaded + Wire, Wireframe and Normals modes, ground grid, Z-up switch
- Left-drag orbit, middle / Alt / Shift + drag pan, wheel zoom, F / double-click to frame; endless dragging
- Right-click: model info (vertices, triangles, materials, size, up axis) and warnings such as missing textures
- New optional libraries: assimp-py and usd-core (run install.bat again when updating)

## 1.7.3
- Smarter RAM cache: cached frames are only dropped when RAM is really needed for new frames, farthest from the playhead first. Before, turning around (Ping-Pong, playing backwards) or jumping threw away a large part of the cache straight away when the whole sequence did not fit in RAM

## 1.7.2
- Frames keep loading at full speed when EXR View is in the background: the program opts out of Windows power throttling (EcoQoS) for background apps

## 1.7.1
- 360° view: looking around is endless; the cursor wraps at the window edges (top/bottom and left/right) instead of stopping at the screen border

## 1.7.0
- 360° view (P): look around inside equirectangular frames. Middle-drag or Alt+left-drag to look around, wheel for FOV, double-click / F to reset; left-drag still scrubs frames
- Works with playback, exposure, OCIO, channels, checker, proxy and stereo eye selection
- Pixel values under the cursor are correct in the 360° view too

## 1.6.3
- install.bat picks the best installed Python automatically (3.14 → 3.10) and checks the version
- OpenColorIO is now optional: on Python 3.15 (no OpenColorIO version yet) EXR View installs and works, only without the OCIO view
- README: Python 3.14 recommended

## 1.6.2
- Status line rebuilt: the info text is fitted to the real available width (no more cut-off last word on maximized windows); size grip removed

## 1.6.1
- Status bar info adapts to narrow windows: less important parts (compression, layer, proxy size) are hidden first; the full text is in the tooltip

## 1.6.0
- Faster proxy (1/2, 1/4) downscaling with OpenCV. The downscaling step itself is about 2x faster, but the total read time per frame improves less (about 15% in one test with 8K frames on an old PC), because most of the time is spent decoding the file.
- New dependency: opencv-python-headless (run install.bat again when updating). Without it the old method is used.

## 1.5.3
- Fixed: while scrubbing on the image, the long pixel readout pushed the status bar info off the right edge of the window

## 1.5.2
- Fixed: in Once / Ping-Pong mode only part of the sequence was cached, even with plenty of free RAM

## 1.5.1
- Comma and period step one frame back / forward (in addition to the arrow keys)

## 1.5.0
- Right-click on the image shows sequence info: format, resolution, bit depth, channels / alpha, compression, frame range and missing frames, duration, size on disk, metadata
- Info popup buttons: Copy info, Copy path, Show in Explorer

## 1.4.0
- Multilayer EXR / AOV support: Layer list in the toolbar (PageUp / PageDown)
- Works with layers stored as channel prefixes (single-part) and as separate parts (multi-part EXR)
- RGB(A), XYZ, single-channel (depth) and 2-channel (UV / motion) layers
- Only the selected layer is kept in RAM; switching layers reloads from the playhead

## 1.3.1
- Version shown in the window title and an About dialog (button on the right of the toolbar, or F1)

## 1.3.0
- Endless scrubbing on the image: the cursor wraps at the window edge; stale mouse events after a wrap are ignored, so the frame no longer jumps to the start or end
- When scrubbing hits the first/last frame, dragging back responds immediately
- All UI text and documentation in English

## 1.2.0
- First version of endless scrubbing (cursor wraps at the edge)

## 1.1.0
- Checker mode (T): alpha shown as real transparency over a checkerboard
- Left-drag on the image scrubs through the sequence; middle-drag (or Alt+left-drag) pans
- Loop / Ping-Pong / Once playback modes
- Open Recent menu (arrow next to "Open…")
- `EXRView.exe` launcher with its own name and icon; `.exr` file registration for "Open with"

## 1.0.0
- First release: background multi-threaded loading, playhead-first RAM cache, GPU display with mouse-wheel zoom, sRGB / Rec.709 / Gamma 2.2 / OCIO view transforms, exposure and gamma, channel isolation, 360 stereo eye selection, proxy resolution
