# Changelog

## 2.71.0
- **Compose ▸ To AE…** – an After Effects script (.jsx) that builds the same comp: files (sequences, videos,
  pictures), order, blend modes, opacity, fades, Start / End, position, scale; Offset, Loop / Ping-Pong / Hold,
  Before the start and Freeze as frame-exact Time Remap expressions; Text and Subtitles as AE text layers;
  adjustment layers and Colour tabs as Exposure, Hue/Saturation and Brightness & Contrast. It lists what has no
  simple match (temperature, tint, sepia, text box, Look).
- A numbered file that is alone (e.g. `Axe_00001_view.png` with no other frames) shows its own name instead of
  `Axe_#####_view.png` – it is a picture, not a sequence.
- README: GIFs showing EXR View's camera matching Unreal Engine, Blender and 3ds Max after the export.
- README ▸ Retopology: an AI-made axe before (about 700 000 triangles), after Retopo and after adjusting the baked
  maps (about 22 000 triangles).

## 2.70.4
- Fix: a .exrlayers opened at start-up (double-click, or the program opening with it) could be composed on the CPU
  because the graphics card was not ready yet – very slow, the timeline seemed stuck. It now moves to the graphics
  card as soon as that is ready. The Compose window says when it composes on the CPU.

## 2.70.3
- Compose: drag a layer up or down in the list with the mouse to change the order – a line shows where it
  goes (▲ ▼ still work). Look and Base stay where they are.

## 2.70.2
- Compose: **✥ Move on the view** is on the Text tab too (the same switch as on the Layer tab), so a title can be
  dragged on the picture without changing tabs.
- Text: **Letters** – space between the letters (tracking, px; below 0 tighter).
- Text: **takes … s** next to Motion – how long the roll / crawl takes (more seconds = slower); it is the layer's
  Length shown in seconds.
- Fix: 2.70.1 could not add or show Text, Subtitle and Adjust layers (missing colour on / off setting).

## 2.70.1
- Compose: a colour on / off switch for every layer and the base, like the locks in the 3D Outliner – a small
  colour wheel right after the name (faint and crossed out when off; a click switches it without selecting the
  row), and *Colour on* at the top of the Colour tab. Touching a slider switches it back on. Saved in .exrlayers.

## 2.70.0
- **Grade moved into Compose.** The Grade button is gone; the top row of the Compose list, **Look**, is the old
  Grade – the colour over the whole picture with LUT / CDL open and save, Also on B, Ctrl+G before / after (also
  the row's tick). A saved Grade comes back as the Look.
- **Base ▸ Colour:** the open sequence's own colour (exposure, gamma, contrast, saturation, hue, temperature,
  tint, lift, sepia), before the layers – on the graphics card and in Export; saved in .exrlayers.
- **Sepia** in every Colour / Adjustment tab.
- Compose opens without layers too (for the base colour and the Look); the Compose button is coloured while
  layers, a base colour or the Look change the picture. "Grade on B" in the B bar is now "Look on B".

## 2.69.2
- Tabs show clearly which one is open: the open tab is filled with the accent colour, the others are flat and dim
  (before, only the open tab was styled, so the closed ones looked like raised buttons and seemed active).

## 2.69.1
- Typing a frame number and pressing Enter jumps there at once (Enter was taken by the 3D measure shortcut, so the
  number only took effect after clicking elsewhere). The same for every number box.

## 2.69.0
- Timeline (Sequences and 3D): **marks** – small ones every 10 frames, brighter ones every 100 with their numbers
  (on round frame numbers, also when a shot starts at 1001); fewer when the shot is long, more when it is short.
- **Timeline in seconds** (right-click the timeline): marks every 10 s, minutes brighter (every second on short
  shots), the playhead shows the time and the frame (12.4 s · 373), the end shows the length; remembered.

## 2.68.1
- Compose: every layer has its own **Colour** tab – exposure, gamma, contrast, saturation, hue, temperature, tint,
  lift for that layer alone, before it is blended (the layers below are not touched); marked “· colour” in the list,
  saved in .exrlayers, the same in the view and in Export.

## 2.68.0
- Compose: **Text** layers – any font installed in Windows, size, bold / italic, colour, alignment, line spacing,
  outline, soft shadow, a box behind; Motion: still, **Roll up** (credits) or **Crawl left** (a running line).
- Compose: **Subtitles** from an .srt file (UTF-8 or Windows-1257) – each line at its own time, one style, Offset
  moves them all, Fade per line.
- Compose: **Adjustment layer** – exposure, gamma, contrast, saturation, hue, temperature, tint, lift for everything
  below it; with Opacity, Fade and time like any layer.
- Compose: **Start** and **End** columns in the list – double-click to type the frame; End shortens a layer or holds
  its last frame until then; **From In / Out** takes the timeline's In and Out; Length works for sequences too.
- Compose: **Move on the view** snaps to the picture's edges and middle, the guides and the grid / thirds
  (Ctrl: no snapping), with a line where it snapped.
- The GPU places layers on whole pixels like Export (identical edges).

## 2.67.3
- Compose: **Fade In / Fade Out** per layer, in frames – from its start and to its end (or the end of the shot when
  it loops or holds); multiplies the opacity, the same in the view and in Export.

## 2.67.2
- Compose: a **picture layer** (one still image) now has a **Length** in frames (0 = to the end, *End here* ends it at
  the current frame) and follows Offset and Before the start / After the end like a sequence – a title or a logo
  for just a part of the shot.

## 2.67.1
- Compose: **Before the start** per layer – not there yet, or Hold the first frame (for a layer moved later with
  Offset).
- Compose: **Freeze** a layer on one of its frames for the whole time (*Freeze here* takes the frame on screen).

## 2.67.0
- Compose: **After the end** per layer – Once, Loop, Ping-Pong or Hold the last frame.
- Compose: **Position** (X / Y) and **Scale** per layer, and **✥ Move on the view** – drag the selected layer on the
  picture with the mouse (Shift: one axis), with a dashed outline and its position; saved in .exrlayers.

## 2.66.1
- Compose is safer on weaker computers: when the graphics memory is short (NVIDIA / AMD report it) the layers are
  shown at ½, ¼ … by themselves, with a note in the status bar (Export stays full size); if the graphics card still
  refuses (out of memory, no float buffers) the composition moves to the CPU by itself instead of a black or
  missing layer.
- **Guide** in the Compose window: uses, settings, colour, and memory and speed (RAM, VRAM, disk, what to do when
  it does not play smoothly).

## 2.66.0
- Compose: **28 blend modes**, grouped like After Effects – Darken, Multiply, Color Burn, Linear Burn, Darker Color,
  Add, Lighten, Screen, Color Dodge, Lighter Color, Overlay, Soft Light, Hard Light, Linear Light, Vivid Light,
  Pin Light, Hard Mix, Difference, Exclusion, Subtract, Divide, Hue, Saturation, Color, Luminosity, Stencil Alpha,
  Silhouette Alpha (W3C / AE formulas); the viewer (GPU) and Export (CPU) give the same result.
- Compose with *Full when paused*: the layers are shown at full resolution too, not only the base.

## 2.65.0
- **Compose on the graphics card**: the viewer puts the layers together on the GPU (float buffers, linear light,
  the same maths as before); each layer loads into its own cache, so blend / opacity / order / size / solo changes
  show at once with nothing loaded again, and playback no longer waits for the CPU to compose. Export still
  composes on the CPU (identical result); very old drivers fall back to the CPU in the viewer too.

## 2.64.1
- Two "Layers" no longer side by side: the compose button is now **Compose**, and the EXR channel-set
  picker is labelled **EXR layer**.

## 2.64.0
- **Layers – compose sequences** (Sequences mode, *Compose* in the toolbar): sequences, videos and pictures over the
  open sequence – Normal / Add / Multiply / Screen, opacity, frame offset, alpha (Auto / Straight / Ignore), size
  (Fit / Center / Stretch), solo, order; put together in linear light and returned to the base's encoding; cached,
  played and exported like any sequence; saved as .exrlayers.

## 2.63.3
- *Why and how to fix* guide: Retopo with *New UVs, and bake* does the new mesh, the UVs and the bake in one go –
  the UV / Bake step is now clearly only for redoing them, Retopo without bake, or models that skip Retopo.

## 2.63.2
- 3D toolbar: **Set Maps** after Retopo – a click opens the Textures window (find, set, adjust); the arrow has
  *Make PBR maps* and *Adjust ▸* every map of the model. **Notes** moved up, next to View.

## 2.63.1
- **Alt+R – Retopo result ↔ original** (also Model menu): hides the new mesh and shows the original, and back – the
  selected pair or all of them; works after renaming them too.
- **Rename** also renames the object's own node in an animated file (no more old name next to the new one in FBX /
  glTF) and the materials only it uses (`fox_material` → `Zuikis_material`, so the exported texture files follow);
  bones keep their names. Ctrl+Z puts all of it back.

## 2.63.0
- **Adjust a texture** (Textures window ▸ *Adjust…*): brightness, contrast, gamma, levels, saturation, hue,
  temperature, tint and invert for colour maps; levels and invert for data maps, channel by channel for packed
  (ORM) maps; strength and green flip for normal maps – live on the model, Before / Reset / Copy / Paste, Save as…
  The original is kept (also in scenes); exports write the adjusted texture.
- Only the changed texture is sent to the graphics card (Adjust, Make PBR maps) – no longer the whole model.

## 2.62.2
- Retopo: with *Leave out inner layers* on **Auto**, a model whose inner layers the quick check missed no longer
  comes out full of holes – when the new surface has holes (or Instant Meshes fails) it is made once more from
  only what can be seen from outside; the status bar says so.

## 2.62.1
- Retopo (quads): when Instant Meshes fails ("Internal error in extraction" and the like) it tries again – with
  the mesh cleaned (faces without area, the same face twice, edges with more than two faces), then without the
  crease angle and with slightly more / fewer faces; the status bar says when a second try was needed.

## 2.62.0
- **Make PBR maps from a colour texture** (Model menu, Textures window, Maps menu for pictures): Normal, Height,
  Occlusion and Roughness guessed from the colour (filters, no AI) – sliders, OpenGL / DirectX, shown live on the
  model, saved as PNGs and set on the model. **Respect the UV islands**: each island is stretched out before
  filtering, so AI textures with gaps between the islands get no seams along their edges.

## 2.61.3
- "A / B names at the bottom" with a slanted wipe: each name goes as low as it fits on its own side (e.g. at the
  left edge just above the line), not back to the top where the pictures' burn-in usually is.

## 2.61.2
- Wipe names: on their edge they stand as far from the line as they can (not next to it); when their side does
  not reach the bottom, the top – again far from the line.

## 2.61.1
- Wipe: the A / B names keep fully on their own side of a slanted line, slide along the edge to fit, keep off
  the Performance panel, and *names at the bottom* really puts them at the bottom where they fit.

## 2.61.0
- **Export the A|B compare**: with B open, Export has *Compare – the A|B compare as shown*: the wipe (with its line
  where it is now and its angle), side by side (twice as wide) or the difference (with its strength), with the A / B
  names, into pictures or a video – burn-in and sound as usual. The names keep off the edge the burn-in is on.
- **A / B names at the bottom** (Compare menu): the names in the bottom corners, e.g. when the pictures carry their
  own burn-in at the top.

## 2.60.0
- **3D guide: Why and how to fix** (Check model ▸ *Why and how to fix…*, Model menu): why AI, scan and other
  models come with problems, the order to prepare one (clean up, Retopo, UVs, Bake, Drop to origin, Export) and
  what to do when a result is not good enough.
- README: **A shot to Blender, Unreal or 3ds Max** – step by step, characters and camera, frame for frame.

## 2.59.3
- Camera export: **Picture** starts at *Like Record view* (the size Record view is set to, e.g. 1920 × 1080) instead
  of the view's shape, so the camera and the recording match without changing anything; the frame count shown
  follows the chosen frames (In – Out).

## 2.59.2
- **Camera export: Picture size.** The camera was written for the view's shape, so a Record view (or a render in
  Unreal / Blender / 3ds Max) at another size, e.g. 1920 × 1080, showed a slightly different picture – EXR View keeps
  its vertical field of view, the others the horizontal one. The export window now asks for the picture: the view's
  shape, 1920 × 1080, 4K, 2.39 : 1, vertical or a custom size; use the same size in the other program and in Record
  view and the pictures match (checked against Blender: 99 % overlap of the silhouettes).

## 2.59.1
- **Snapping on the timeline**: hold Shift while dragging (or clicking) the playhead and it snaps to the nearest
  In / Out, marker (and a range marker's end), note, bad / missing / NaN frame, camera key or first / last frame,
  with a small label saying what it snapped to – in both modes.

## 2.59.0
- **UV panel: pick faces.** With **Faces** on (the default) a click on the UV map picks one face, Ctrl+click adds
  or takes it away, a drag draws a box, a double-click picks the whole UV island; middle-drag pans. The picked
  faces are cyan in the UV map and on the model. While the UV panel is open, a click on the model picks faces
  too (double-click: the island, Ctrl: add / take away). Esc clears them; Faces off brings back the old way
  (a click selects the object, a drag pans).

## 2.58.5
- **Camera for 3ds Max as a script**: the camera export has a new choice, *3ds Max script (.ms)* – run it in 3ds Max
  (Scripting ▸ Run Script…, or drag it into a viewport) and it makes the camera itself: a Free camera keyed on
  every frame (place and field of view), the frame rate, the time range and the render size, in the scene's units.
- Animated FBX (model and camera) now also writes the *Takes* list – 3ds Max showed "No animation" without it.

## 2.58.4
- 3D notes: a selected note can be **moved** – to the frame shown, the selected object or a new point (the
  buttons say *Move to …* while a note is selected).

## 2.58.3
- 3D notes: with a note selected, the **Author** box shows its author and changes it as you type (with none
  selected it is the author of new notes, as before).

## 2.58.2
- **3D notes: change a note's text easily** – select it in the list and its text comes into the box at the top;
  what you type there is saved into that note at once. **New note** (or a click on no note) goes back to writing a
  new one.

## 2.58.1
- **Camera keys: Undo and Lock keys.** Adding, deleting, dragging, moving, clearing camera keys, a ready-made move
  and the ease are undone with Ctrl+Z (and redone with Ctrl+Y). **Lock keys** on the camera bar keeps them from
  being changed by accident (a click on a key only goes there); saved in scenes.
- Notes in the top-right corner (3D frame notes and sequence notes) are shown below the Performance panel, not
  under it.

## 2.58.0
- **Notes in 3D** (Notes button in the 3D toolbar, N; Alt+N hides / shows): notes on a point of the model (with a
  pointer that follows the object when it moves or is animated), on an object, or on a frame of an animation
  (a mark on the timeline, the note in the corner). Done, edit, copy / save as text or CSV; kept beside the model
  (*name*.notes3d.json) and inside saved scenes.
- **Redo** in 3D (Ctrl+Y / Ctrl+Shift+Z, Model menu): the last ten undos can be redone; a new change ends them.
- **Keep the frame numbers** (animated model export and camera export): the In – Out part keeps EXR View's frame
  numbers instead of starting at 1 (Blender) / 0 (Unreal).

## 2.57.5
- **Camera export – the animated lens reaches Unreal**: the focal length is also written as a user property on the
  camera node, where Unreal's Sequencer import looks for extra curves – it becomes the Cine Camera's
  *CurrentFocalLength* track (checked in Unreal 5.9). Blender reads the lens as before.
- The Unreal camera's lens is written for the Cine Camera's default film back (16:9 Digital Film, 23.76 mm wide),
  which Unreal keeps on import – the same field of view as in EXR View.

## 2.57.4
- **Camera export for Unreal**: a new format *FBX – Z up, centimetres (Unreal)*. Unreal reads a camera's up as its
  local Z, so the camera came in turned 90° (horizon standing up); checked in Unreal. *(3ds Max)* keeps the
  standard FBX camera. The window says to import it in Sequencer (a Cine Camera ▸ Import…), not the Content Browser.

## 2.57.3
- **Camera export fixed** (checked by rendering the same frames in Blender and EXR View):
  - the near plane was 1 m in metre FBX files – close objects (a character next to the camera) were cut away;
  - the film now has the picture's shape (24 mm high), so Blender / Unreal show the same field of view as EXR View
    (it was too wide for 16:9);
  - with a view crop the camera sees just the crop (a longer lens, shifted when the crop is off the middle);
  - camera keys made before 2.57 (no lens) count as the default lens everywhere.
- The export window says which size and frame range to set in the other program.

## 2.57.2
- Export: with *FBX for: Z up, metres – Blender* the *FBX as text (ASCII)* tick is hidden and off (Blender reads only
  binary FBX); for the others it says it is rarely needed.

## 2.57.1
- Animated export: when In / Out is set on the animation bar, *Animation* starts on **In – Out of the take shown**
  (frames a – b, named) instead of all takes – the part between In and Out is written (FBX, GLB, glTF).
- Camera export: **Frames** – all, In – Out (animated models) or from the first to the last key.

## 2.57.0
- **Lens / FOV:** Shift + wheel zooms the lens (the camera stays); View ▸ Camera… has the focal length (mm, full
  frame) with 18 – 135 mm buttons and the vertical FOV. Camera keys and camera views keep the lens (animated zooms);
  new Moves: Zoom in / out and Dolly zoom ("Vertigo"). Scenes keep it.
- **Export the camera** (camera bar ▸ Export…): FBX (Z up cm – Unreal / 3ds Max, Z up m – Blender, Y up cm – Maya)
  or GLB, keys on every frame, in the model's space and units, full-frame lens with the focal length animated
  (FBX). Checked in Blender: position, direction and lens match frame for frame.

## 2.56.3
- **Camera keys can be dragged** on the timeline to another frame (the camera bar's and the animation's); right-click
  on the animation timeline also has *Delete / Move this camera key*.
- View menu: *Lock camera* moved up to the other camera items.

## 2.56.2
- 3D: **Alt+I** sets In, as Alt+O sets Out (one pair of keys; I still works). Alt+O also sets Out for sequences.

## 2.56.1
- Crop ▸ **Darkness outside**: a slider (0–100 %) for how dark the part outside the crop is; remembered.

## 2.56.0
- **Crop button shows / hides the crop** (a click; Shift+C changes it; Crop ▸ Show the crop). A hidden crop is
  kept – also in scenes – and Save view, Record, Export and Copy leave it out while hidden. (After opening a
  scene the crop could not be hidden.)
- **Merged animation shorter than the take: Hold / Loop / Ping-Pong** – in the Merge window (*When its animation
  ends*) or later (select it ▸ Model menu ▸ *Merged animation – when it ends*); Ctrl+Z undoes; animated FBX / glTF
  export keeps it.

## 2.55.3
- **Save scene keeps the view crop** (and its aspect ratio); it comes back on the same part of the view.

## 2.55.2
- **Full when paused** works for videos (MP4, MOV …) too – plays at the Proxy size, the stopped frame at full
  resolution (also B in A|B compare).

## 2.55.1
- 3D view crop keeps its shape and its place on the picture when the view changes size (Outliner, UV map or
  Check model opened / closed, the window resized) – it changed its ratio before.

## 2.55.0
- **Camera animation** (View ▸ Camera animation, **Ctrl+K** keys the view): keys for turn, tilt, distance,
  target and orthographic on frames; Smooth / Ease in-out / Linear; blue diamonds on the timeline, jump, move,
  delete. Still models get their own camera timeline (▶ / Space, length, fps); animated models use the
  animation's timeline. **Moves**: orbit 360 / 180 / 90°, dolly, crane, fly past, reveal. **Record view**
  writes it (also for still models); scenes keep it.
- **Precise camera:** Ctrl while dragging / turning the wheel = fine; View ▸ Mouse speed; **Alt+click** makes a
  point the camera's target; the target shows as a cross while turning (View ▸ Show the camera target);
  **View ▸ Camera…** (Ctrl+Shift+V) – turn, tilt, distance and target as numbers, *Target to the selection*.

## 2.54.0
- **Background picture** (3D, View ▸ Background picture): your own picture behind the model – with PBR the HDRI
  still lights it, without PBR too. Fill / whole picture / stretch, brightness 100–30 %, recent pictures; kept
  for the next start and in scenes; Save view and Record view have a *Background picture* tick to include it
  or leave it out (never when transparent).

## 2.53.0
- **Markers with a length** (both modes): *Length* in the marker window makes a range – a thin bar above the
  timeline over its frames (like After Effects); overlapping ranges go into thin lanes; hover for frames and
  name; right-click: *In / Out to this range*.
- **Clean view (Tab, or the button in the top bar):** only the picture / 3D view; the keys keep working and
  the timeline comes up at the bottom edge; Tab or Esc brings everything back.
- **View crop (Crop button, Shift+C):** draw a rectangle on the view (Snip & Sketch style) – outside goes dark,
  the size is shown; move / resize it, aspect ratios (also the custom one). Used by Export (pictures, sequences,
  videos), Save view and Record view (3D), and **Ctrl+Shift+C** copies the view or the crop to the clipboard.

## 2.52.1
- The corner note always says ORTHOGRAPHIC while the view is orthographic – also when it was switched on
  after going to a camera view (CAMERA 3 · ORTHOGRAPHIC).

## 2.52.0
- **Lock camera** (View ▸ Lock camera, **Alt+L**): mouse orbit / pan / zoom, F, Ctrl+F, camera views and preset
  views leave the 3D view alone; Follow waits; the next model opens with the same view. *CAMERA LOCKED* in the
  corner.
- Overlays: **custom aspect ratio** as width × height (5760 x 1080, 32:9 or 2.4 – up to 100 : 1) – in the
  Overlays menu (*Custom ratio…*) and in Overlay settings; for pictures and 3D.

## 2.51.1
- **ORTHOGRAPHIC** stays in the corner of the 3D view as long as the view is orthographic (Alt+0, Fit …), not
  only after a preset view or a camera view.
- Camera views keep perspective / orthographic too: a view kept orthographic comes back so, and the corner says
  *CAMERA 3 · ORTHOGRAPHIC*.

## 2.51.0
- **Overlays in 3D** (button next to View, Ctrl+'): centre cross, grid, rule of thirds, golden ratio,
  diagonals, safe areas and aspect ratio masks over the 3D view – the same settings as for pictures. Rulers and
  guides stay with pictures.
- In 3D, **Save session** saves a scene (.exrscene) – a scene holds everything a 3D session did and more.
  Scenes now also keep the texture map shown, Textures, Grid and Axes.

## 2.50.0
- **View** button (3D, next to Fit) and **Alt+1 … 7**: Front, Back, Left, Right, Top, Bottom and Isometric
  views – the camera glides there and switches to **orthographic**; turning the view by hand goes back to
  perspective (as in Blender). **Alt+0**: orthographic on / off for good. The corner names the view.
- The camera note (CAMERA 3, FRONT · ORTHOGRAPHIC) sits below the animation info box, so the box no longer
  jumps when the note comes and goes.

## 2.49.1
- 3D animation bar: the playback speed (× 1) moved next to the frame rate and Every frame / On 2s, with the
  other speed settings.

## 2.49.0
- **Save scene** (top bar, **Ctrl+S** in 3D): the whole 3D scene in one **.exrscene** file – merged
  characters, simple meshes, moves, Retopo, UVs, baked textures, pivots, locks, hidden objects, camera, take,
  frame, In / Out, markers and camera views. It opens like any model and comes back exactly so; Ctrl+S then
  saves into the same file.
- **Restore transforms** now takes back only the gizmo's Move / Rotate / Scale: an object dropped to the origin
  stays at 0, 0, 0 with the pivot under its feet, only turned and scaled back – no longer the same as *Back to
  the file*.

## 2.48.0
- **Restore transforms** (Model menu, **Alt+B**): takes back only what Move / Rotate / Scale, Drop to origin
  and Move to 0, 0, 0 did – to the selected objects, or to all; Retopo, UVs, fixes and other changes stay
  (unlike *Back to the file*). Animated characters too. Ctrl+Z undoes it.
- **CAMERA 3** in the corner of the 3D view after going to a kept camera view (3), until the camera moves;
  *CAMERA 3 – kept* after Ctrl+3.
- Merge: new place **At 0, 0, 0** (its first frame's bottom centre, like Ctrl+B); *Turn it further* is gone –
  the merged model can be turned afterwards with Rotate (Shift: 15° steps).

## 2.47.0
- **Animated characters can be moved, turned and scaled** – Move, Rotate, Scale, Drop to origin and Move to
  0, 0, 0. The whole character (its skeleton) is placed and the animation goes along; it no longer jumps back
  on the next frame. Scale is the same on all axes. Ctrl+Z undoes; animated FBX / glTF export keeps the place.
- **Drop to origin for animated models** uses the **first frame**: the bottom centre between the feet goes to
  0, 0, 0 (motion capture that starts far from the origin).
- **Settings ▸ Animated:** *Drop animated models to the origin when they open* (off by default).
- Merged characters: each one can be moved on its own after Merge.

## 2.46.0
- **Remember** next to Z-up: keeps Z-up (on or off) for the open file – next time it opens already standing
  the right way. Click again to forget it.
- Animated model: **Move, Rotate, Scale, Snap, World / Local and Drop to origin are greyed out** while an
  animated part (or nothing) is selected, and come back as soon as a still object is selected (a simple mesh,
  a still merged model); W / E / R do nothing there either, with a note.

## 2.45.0
- **Steps while dragging the gizmo** – hold Shift, Ctrl+Shift or Ctrl (as with the guides for pictures):
  Move by one grid step / 10 grid steps / a tenth of one, Rotate by 15° / 45° / 1°, Scale by 10 / 50 / 1 %.
  Works without turning Snap on; the Snap button's steps stay for when no key is held.
- **Drop to origin** moved before UV map, so UV map and Auto UV sit side by side.

## 2.44.1
- **Ctrl+F** (3D): frame the selected objects – a simple mesh, a merged character, any object – the camera
  glides there and keeps its angle (F still frames everything that is shown).

## 2.44.0
- **Outliner: Shift+Click and Ctrl+Click** select several objects (a range, or one by one) – before, a click
  selected only the clicked row.
- **Toolbar tidied (3D):** **Simple meshes** is its own drop-down button next to Model; **Drop to origin** has
  a button after UV map (still in the Model menu too); **Merge** sits before Export and **Convert folder**
  after it, in the top bar.
- **Merged models can be deleted** (Delete): a still one alone; an animated one, after asking, as a whole – all
  its parts with their animation. The files stay as they are; Ctrl+Z brings it back.
- README: a section on **camera views** (Ctrl+0 … 9 to keep, 0 … 9 to come back) – how and what for.

## 2.43.3
- The Display list's tooltip names both keys: D the next mode, Shift+D the previous one.
- README: the Retopology part tells what goes wrong with models from ComfyUI and other AI tools and what Retopo
  does about it, that it is one click (retopology, UVs and baking), and what it suits (assets) and what not (a
  hero character seen close up); the 3D overview lists Retopo, Merge, simple meshes, sound and camera views.

## 2.43.2
- Retopo names the new mesh **…_LP** – a high-poly tail (_HP, _HighPoly, _high, _sculpt …) or a count (_200k)
  dropped first: Axe_HighPoly → Axe_LP, Coat_200k → Coat_LP.
- **Shift+D** (3D): the display modes backwards – one key back from Shaded + Wire to Shaded (for pictures
  Shift+D still opens the Draw tools).

## 2.43.1
- Retopo *Only the outside* is now **Auto / Yes / No**; Auto uses it only for messy meshes (edges shared by more
  than two triangles, as AI models have) – a clean model with a real inside (a coat and its lining) keeps it.
- Retopo closes the small holes Instant Meshes leaves (quads, a triangle for an odd count): a coat now comes
  out closed; quads and triangles are kept apart for the wireframe, the counts and FBX / OBJ export.
- **F2** renames the selected 3D object (it clashed with F2 for renaming sequence files and did nothing).
- Model info (right-click): **Changes since opening** – Retopo, Auto UV, Bake, renames … with their times, at
  once (no model check).

## 2.43.0
- **Retopo: no more holes in AI models** – *Only the outside* (on by default) leaves out what can't be seen
  from outside: inner layers under the skin (a thickness) and loose bits inside, which made Instant Meshes tear
  holes (an AI axe: 1 182 hole edges → 82). The baking traces only to the outside too. New faces are turned
  to look outwards (they were partly inside-out).
- **Times**: Retopo, Auto UV and Bake say how long they took (status bar and Since opening).
- **Rename objects**: F2 in the Outliner, or right-click ▸ Rename… (pivots, axes and locks follow; Undo).
- The Retopo button moved to the end of the toolbar (after Bake).

## 2.42.2
- Grid *under the model*: it stays under the objects that are shown – it followed where the camera looks, so
  after panning (or hiding objects, e.g. the original after Retopo) it could end up beside or in front of the
  model.

## 2.42.1
- Outliner: a **Faces** column (quads or triangles of each object, e.g. 3.0k quads; the tooltip has the exact
  vertices, quads and triangles) and a foldable **Details** box under the list – objects, vertices, quads,
  triangles and materials of the selection, else of all shown objects.
- Model info (right-click): a **Faces** row for models with quad meshes (quads + triangles).

## 2.42.0
- **Retopology** (toolbar *Retopo*, Ctrl+Shift+Q): a new, light mesh over a heavy one (AI models, scans) – for
  the whole model or the selected objects. **Quads** (Instant Meshes, optional sharp edges) or **Triangles**
  (quadric simplification), about the number of faces you set. Optionally (default) new UVs and the
  original's look baked onto it: all its maps plus its surface detail as a normal map (rays along the normals,
  Embree). The original stays hidden as "… (original)"; animated parts are left as they are; one Undo step.
- Quad meshes: the wireframe shows quads (no diagonals); FBX and OBJ export write real quads.
- install.bat: the 3D part adds pynanoinstantmeshes, fast-simplification and embreex.

## 2.41.2
- README: says plainly what the 3D mode is – a viewer with a few useful tools, not a full 3D program (no
  modelling, sculpting, rigging or animating).

## 2.41.1
- **Merge places characters by where they look**: In front of it / Behind it / On its right / On its left follow
  the open character's facing (from its left / right joints), not the world axes – Mixamo characters that
  look along −Z were put behind. New **Looking**: towards it (face to face, the default), the way it looks, or
  as in its file; plus a further turn and the **distance between them** (80 cm in front, 30 cm beside).
- Simple meshes: a plane went black (or lost its colour) after new sizes – a flat shape lost its up axis.
- The ground shadow (PBR) follows new sizes of a simple mesh at once.

## 2.41.0
- **Simple meshes** (Model ▸ Simple meshes, Shift+A): box, plane, sphere, cylinder, cone, capsule with sizes
  in the units shown; placed on the floor where the view looks; double-click for new sizes (keeps where it
  stands and how it is turned); Delete removes it; all with Undo.
- **Animated scenes: still objects can be moved** – Move / Rotate / Scale, pivots and Drop to origin work on
  still objects (simple meshes, props); the animated parts stay locked.
- **Animated FBX / glTF export takes still meshes along** (simple meshes, merged props) beside the skeleton.
  Exporting selected objects that are all still writes a still file.
- **Freeze pose** now says so in the viewport (FROZEN POSE …) with a *Back to the animation* button.
- The animation read-out (time, frame, speed) sits below the notes at the top instead of on them
  (e.g. TEMPORARY PICTURE).

## 2.40.0
- **Camera views** (3D): Ctrl+0 … 9 keeps the view, 0 … 9 (also the numpad) glides back to it – as in Unreal.
  Kept per model file. For pictures 1 / 2 still zoom 1:1 / 2:1 and 0 still resets the exposure.
- **Merge another model…** (Model menu, Ctrl+Shift+I): a second file, still or animated, put into the open
  model – beside it (right / left / front / behind) or where its file has it, turned about the up axis, its
  take and a start delay chosen; units and up axis matched. Both play together; Export saves both (animated
  FBX and glTF with both skeletons); Ctrl+Z takes it out.
- Animated FBX export: each skeleton gets its own armature node (needed for merged models).

## 2.39.0
- **Freeze pose** (animation bar): the animated model becomes a still mesh in the pose shown now – no bones,
  no animation, like Unreal's *Make Static Mesh*. Export saves that pose; Ctrl+Z brings the animation back.
  Since opening lists it ("Pose frozen: take, frame …").
- **Textures found by name no longer come from other models**: a model whose materials name no textures took
  any single set of maps in its folder (or a subfolder) – e.g. another model's baked textures beside it. Now a
  set that is not named after the model or its material is used only when the model is alone in its folder.

## 2.38.0
- **PBR no longer switches Textures on**: PBR is the lighting (HDRI), Textures stays as you set it. With
  Textures off the model is lit by the HDRI in its material colours; Textures on adds all its maps. Picking the
  UV checker or a picture in the list still shows it. The status bar says which of the two you see.

## 2.37.5
- 3D settings: **Background** moved into the Appearance group (with its note, which had slipped under
  Animated models).

## 2.37.4
- The launcher's source folder (launcher/: icons.py, app.ico, file.ico, launcher.rc) brought up to date with the
  "EXRView" icons, for anyone building EXRView.exe themselves. The program itself is unchanged.

## 2.37.3
- **3D ♪ menu: Sound on (M) and a Volume slider**, as for sequences (one volume for both modes); the mouse wheel
  over the 3D ♪ sets the volume too, and its tooltip shows it. While the sound is off the 3D ♪ turns grey and
  crossed out; M stops the sound at once and turning it on again picks it up where the animation is.

## 2.37.2
- **Transport buttons drawn by the program** (⏮ ◀| ◀ ▶ |▶ ⏭ ⏸, sequence and 3D bars): sharp and the same size
  on every computer – Windows drew the characters as blue emoji (⏮ ⏭) or small and ragged (◀ ▶).

## 2.37.1
- **Full when paused works for B too**: in A|B compare the paused B frame is read again at full resolution, like A
  (both are read in the same background pass; a frozen B stays as it is).

## 2.37.0
- **The 3D animation bar is laid out as the sequence bar**: ⏮ ◀| ◀ ▶ |▶ ⏭, the frame number, frame rate,
  stepped playback, ♪, In, Out, Loop / Ping-Pong / Once and the timeline on the first row; take, time, speed,
  Root motion / In place, Follow, Bones, Info, Rest pose and Record on the second. New in 3D: **play backwards**
  (◀, Shift+Space), **go to start / end** (Home / End – In / Out first), previous / next frame buttons and a
  frame number box; Loop / Ping-Pong / Once is one list, as for sequences.
- **Burn-in: Stepped playback** – a new field writes *On 2s*, *12 fps look* … on the frames (shown over the
  picture while it is on; in exports when the stepped playback is baked). Record view's burn-in names it too.

## 2.36.0
- **Sound in the 3D mode** (♪ on the animation bar): attach a sound file (or a video's sound) to an animated
  model for review – kept per model file, with *Sound starts at…* (seconds) and *Remove sound*. It plays along with
  the animation, follows scrubs, jumps, In – Out and Loop, and is silent at other speeds, backwards, in Ping-Pong
  and in the Rest pose. M and the volume work as for sequences.
- **Record view** writes that sound into MP4 / ProRes (checkbox *Sound*, at ×1 only; a shorter sound is padded
  with silence instead of cutting the video).
- The performance button's tooltip names both shortcuts: show / hide the panel Ctrl+Shift+U, Purge memory Ctrl+Alt+/.

## 2.35.1
- The program icon (window, desktop shortcut, `.exrv` session and `.exrlook` files) says **EXRView** too, like
  the `.exr` file icon (it still said EXR).

## 2.35.0
- **Stepped playback for sequences** (next to FPS): Every frame, On 2s, On 3s, 12 fps look, 8 fps look – the
  hand-drawn look at the natural speed, as in the 3D animation bar; orange while on, remembered. **Export** can
  bake it: *Bake the stepped playback into the files* – every frame keeps its number and place, but shows the
  held frame (counted from the first frame exported); videos repeat the held frames.
- **Purge memory** is now **Ctrl+Alt+/** (also the / on the number pad), as Purge All Memory in After Effects.
- **README rewritten around the two modes**: *Sequences and images* (opening, viewing, playback, checking renders,
  review, colour, export, textures and files, controls and details) and *3D models* (viewing, animated models,
  objects and pivots, Check model, UV map, Auto UV and Bake with the whole way step by step, textures, LODs and
  collision, export, previews, turntables, Record view), plus *Tools for both modes* (performance panel, work time,
  appearance, settings). Outdated lines fixed (animation is shown now), missing ones added (Record view,
  performance panel, work time, stepped playback, Full when paused); more shortcuts in the sequence controls;
  the developer file list and third-party libraries brought up to date.

## 2.34.0
- Animation bar: **stepped playback** like hand-drawn animation – *On 2s* (each pose held for two frames: 24 fps
  → 12 drawings a second), *On 3s*, *12 fps look* and *8 fps look* (that many poses a second at any frame
  rate). The speed stays natural; the box turns orange when on; remembered; Info / burn-in say it; recordings
  and the timeline show the held poses.
- Frame-rate list: **12 fps** added.

## 2.33.0
- **Hard-surface models without normals keep their shape**: a file with no normals is no longer smoothed all
  over – EXR View works the normals out itself, smooth across edges flatter than 30° and hard across sharper ones
  (like *Auto Smooth*); vertices are split only where an edge stays hard. Files with normals are shown with
  their own, as before; animated files keep plain smooth normals (the skin needs the file's vertices).
- Check model ▸ Fix ▸ **Normals (shading)**: auto smooth 30° / 45° / 60°, flat, or smooth – on the selected
  objects or the whole model, for files whose own normals are soft everywhere. One Undo step; listed in
  *Since opening*; exports take the new normals along.

## 2.32.5
- Fix: a model that had **no UVs** got none of the texture choices after Auto UV – the map list (UV checker,
  Picture…) was not refreshed. Now it appears at once and the UV checker is put on; Undo takes it away again.

## 2.32.4
- The UV set list next to Textures grows to fit names like *UV 1 (new · baked)* (it cut them off).

## 2.32.3
- The UV set lists (next to Textures, in the UV map panel) say what EXR View did with a set: **UV 2 (Auto UV)**,
  and after Bake **UV 1 (new · baked)** / **UV 2 (old)**. After Bake the status bar says where the new UVs are
  ("the new UVs are now UV 1, the old ones moved to UV 2"). Undo puts the names back too.

## 2.32.2
- Auto UV (smart projection): islands whose surface **folds back under itself** (common on AI-made meshes –
  Trellis, Hunyuan …) are split, so their faces no longer lie on top of each other in UV. On a test model from
  ComfyUI the overlap went from 2.8 % to 0.13 %, and after Bake the share of texels with a clearly wrong colour
  (the patches on sleeves / collar) from 0.4 % to 0.02 %. The faces are drawn on a small grid per island, the main
  surface first; a face landing on ground already covered goes to an island of its own.

## 2.32.1
- **Bake and Auto UV no longer freeze the window**: the work runs beside it, the window keeps drawing and
  answering (longest pause on the test models ~0.15 s instead of several seconds). Bake shows its progress map by
  map (and step by step within a map) and can be **cancelled** – nothing is changed then. The texel-to-triangle
  map is worked out once per material and shared by all its maps (faster).

## 2.32.0
- **Bake** (3D toolbar, Ctrl+Shift+J), step 1: the model's textures moved from one UV set to another – e.g. onto
  the UV 2 Auto UV made. Every map of every material; each texel traced back through its triangle to the old
  UVs (exact, bilinear); tangent-space normal maps turned into the new tangent frame (checked: 0.25° median
  difference in world space, 2.2° / 17° at p90 if just copied); padding grown outwards; size of each texture or
  chosen. Saved as PNG next to the model, put on the model, and optionally the new UVs become UV 1. Listed in
  *Since opening*; one Undo step.

## 2.31.2
- Animated models: *Since opening* (and the "changed and not exported" question) no longer reports **Size
  changed / Moved by** – it compared the pose on the animation bar (e.g. the rest pose Auto UV switches to) with
  the pose at opening. Animated models cannot be moved or scaled here, so these lines are left out for them.

## 2.31.1
- UV map: with several materials the list starts with **All materials** – every UV of the model in one picture
  (with its own Islands / Space used / Overlap; overlaps there include islands of different materials, which is
  fine when the materials use different textures). The single materials are still in the list.

## 2.31.0
- **FBX, OBJ and USD exports are connected meshes again**: vertices that were split only for UV seams or hard
  normals (the way the GPU, glTF and EXR View keep them) are written as one point, with the UVs and normals per
  face corner. Blender / 3ds Max now see the real topology – e.g. the test helmet came in with 11 704 open edges,
  now 1 820 (its real ones). Animated FBX too (vertices joined only where the skin weights are the same).
  glTF / GLB stay split (the format needs it).
- USD files with per-corner UVs open with one vertex per point and UV (seams only), not one per corner.

## 2.30.5
- *Since opening / Since the first check* lists UV changes too: each **Auto UV** run (method, new set or UV 1
  replaced, islands), **UV sets 1 → 2**, and **Vertices … → …** when seams split vertices (same triangles).
  Undo takes the line away again.

## 2.30.4
- Check model keeps the boxes you ticked / unticked: after Auto UV, a UV set change, Fix, Undo or Check again
  the same problems stay shown in 3D (and the ones you turned off stay off). Another model starts with the
  usual defaults.

## 2.30.3
- Check model: the UV checks (seams, overlaps, mirrored, outside 0–1, zero-area, missing) follow the **UV set
  shown** – pick UV 2 in the UV list next to Textures (or in the UV map panel) and they are worked out for UV 2,
  marked *(UV 2)*; the seams in 3D are UV 2's. The other checks stay as they were.

## 2.30.2
- Auto UV no longer switches the view to the UV checker when the model has textures – the base colour (or the map
  / PBR look you had) stays. With *Add as a new UV set* the textures keep the UV set they were shown with; the
  status bar says which set to pick to see the new UVs. Models without textures still get the checker.

## 2.30.1
- Auto UV packs much tighter: islands are placed by their **real shape** (not their box) – small ones go into
  the gaps of big ones, C- and ring-shaped islands nest – each tried in four turns, at the lowest free place,
  and the size is searched so the layout fills the square. Space used on test models: helmet 38 → 60 %,
  character body 38 → 53 %, ball 48 → 74 %. Still no overlaps, nothing mirrored, the padding kept.

## 2.30.0
- **Auto UV** (3D toolbar, Ctrl+Shift+W): automatic unwrap of the model or the selected objects – *Smart
  projection* (built in, angle limit) or *xatlas* (optional: installed with the 3D models part, Python 3.10 – 3.13).
  Islands keep the real surface size, are never mirrored, never overlap and are packed with a padding for the
  texture size chosen; one UV square for all, or one per object; written to UV 1 or added as a new UV set
  (lightmap UVs). Every triangle stays; animated models keep their skin weights. One Undo step; the UV checker and
  the UV map open on the result.
- UV map / Check model: **Overlap** no longer counts neighbouring triangles that only touch – each triangle's edges
  are moved a little inwards (about its incentre) before counting, and slivers too thin for the raster are left
  out. A clean layout now shows 0 % (it showed 3 – 12 % before on dense meshes).

## 2.29.1
- Export: *Use the UV checker shown as the base colour texture* is offered with **PBR on** too (it was missing
  there – the checker as PBR base colour was not exported; a picture was).

## 2.29.0
- **Animated FBX export**: Export ▸ Pose ▸ *Animated* now writes FBX too – the skeleton (bones as LimbNodes),
  the skinned meshes (skin, clusters, bind pose) and the takes, each its own Animation Stack with every frame
  keyed (rotations as continuous Euler angles), all of them whole or the take shown from In to Out. Converted to
  the axes / units chosen (Z up cm for 3ds Max / Unreal, Z up m for Blender, Y up for Maya / Unity) by changing
  every transform the same way – no extra root node, nothing for the importer to convert. Checked by reading the
  files back (assimp) and in Blender 5.3: the same vertices at the same frames (< 0.03 mm).
- **FBX is now written as binary** (FBX 7.4) – Blender's importer does not open FBX text at all. *Write FBX as
  text (ASCII)* in the Export dialog brings the old text form back. LOD and collision FBX are binary too.

## 2.28.0
- **Export the UV checker / temporary picture as a texture**: when one is shown on the model, the Export dialog
  offers *Use the UV checker shown as the base colour texture* (on by default). Every material gets it as its base
  colour – in every format, animated GLB too. The checker is written as `UV_checker.png` (with your checker
  options), a picture is copied as it is; inside a GLB both are embedded.

## 2.27.1
- Performance panel: the numbers themselves turn **orange / red** – CPU and GPU load (85 / 97 %), VRAM (90 / 97 %
  full), GPU temperature (78 / 85 °C) and the computer's RAM (90 / 95 % used). A nearly full VRAM now also colours
  the whole panel, like heat and RAM do. A busy CPU / GPU alone only colours its number – that's not dangerous.

## 2.27.0
- **Animated GLB / glTF export**: Export ▸ Pose ▸ *Animated – skeleton, skin and animation*. Writes the whole node
  tree, the skinned meshes as rigged (joints, weights, inverse bind matrices) and the takes – all of them whole, or
  the take shown from In to Out. Converted to glTF's Y up and metres by a root node, so joints and keys stay as in
  the file. Your texture / material changes, the objects chosen and the face fixes go along. Checked with the
  Khronos glTF Validator (no errors) and by reading the file back (same vertices at the same time to < 0.001 mm).
  FBX with animation: not yet.
- Performance panel: the whole panel – and the 📊 button – turns **orange / red** when the GPU gets hot (78 / 85 °C)
  or the computer's RAM runs low (under 10 % / 5 % free).

## 2.26.2
- The "TEMPORARY PICTURE – not one of the model's maps" note (view and status bar) stays when PBR is on and the
  picture is the base colour.

## 2.26.1
- With PBR on, **Textures** now only switches the maps and the UV checker on / off – PBR stays on (plain colours lit
  by the HDRI when off). Picking the checker in the list switches Textures on again. PBR goes off only with its own
  button (or L).

## 2.26.0
- **PBR with the UV checker**: with the checker (or a picture) picked in the map list, PBR lights the model with it
  as the base colour (normal / roughness / metallic maps still apply). The list stays usable while PBR is on –
  pick a map of the model to go back to its own base colour. Asset previews and turntables keep the model's own
  maps.
- Animated models: Move / Rotate / Scale say why they are off (as Snap and World do).

## 2.25.4
- Animated models: **Snap** and the gizmo axes choice (World / Local …) are off too – they only serve Move / Rotate /
  Scale.

## 2.25.3
- Fix: on a model without texture maps, Textures on still lit the model with PBR after PBR was switched off
  (the PBR choice stayed behind because the map list is empty).

## 2.25.2
- Shift + left-drag scrubbing of an animation is endless: at the edge of the view the cursor jumps across.
- Turntable: with Animation ▸ Rest pose the character vanished from the preview (the camera was framed on the
  animated pose, metres away). The pose is now set first, then the framing.

## 2.25.1
- Animated models: the LODs window is now just **Collision** – the LOD rows, the LOD viewer and the LOD export are
  gone (the Model menu and the Outliner say "Collision…"); Check model no longer suggests making LODs.
- Collision: **Refresh collision** next to *Show in the view* – makes it again from the model as shown (an
  animated model: the frame you stand on).
- Fix: switching Textures off while PBR was on left PBR on, so Textures on again brought PBR back. Now Textures
  off turns PBR off too.

## 2.25.0
- Animated models get the **sequence timeline**: In / Out, markers (name, colour), click and drag to scrub,
  right-click menu – remembered per model and take.
  - Keys as for sequences: **I** In, **Alt+O** Out (O is the Outliner in 3D), **Alt+X** clear, **Shift+I / Shift+O**
    go to In / Out, **Ctrl+M** marker, **Alt+← / →** previous / next marker, **← / →** one frame. In and Out
    buttons on the animation bar.
  - Playback, Loop and Ping-Pong stay inside In – Out.
  - **Shift + left-drag in the 3D view** scrubs the animation (the view's width = the whole take or In – Out);
    pan stays on the middle button and Alt + left.
- Exports use them:
  - **Record**: In – Out, the whole take, or from the time shown.
  - **Turntable**: Animation – the pose shown, the Rest pose, In – Out once during the turn, or at its own speed.
  - **Asset preview**: Pose – as shown, Rest pose, In, Out, or **each marker** (one picture per marker,
    named after it).

## 2.24.0
- **Performance panel** (📊 in the status bar, Ctrl+Shift+U): RAM (EXR View, its frame cache, the computer's free
  memory), CPU, GPU (NVIDIA: load, VRAM, temperature – orange from 78 °C, red from 85 °C) and disk (MB/s, frames
  read per second, ms per frame). **Purge memory** (Ctrl+Alt+P), as in After Effects: the frame caches are
  emptied and read again from the current frame.
- **Work time** (⏱ in the status bar): how long you work on each sequence, picture, video and model in EXR View.
  It counts while EXR View is in front and used (or playing), stops after a few idle minutes (1 – 60, default 5)
  and carries on where it left off when the same file is opened again. Click ⏱ for the list: projects (put
  items together, totals), reset, remove, save as CSV (Excel-ready). Kept in %LOCALAPPDATA%\ExrView.
- The orange speed / fps boxes on the animation bar: readable lists (lighter text on a darker orange).
- install.bat: one more small package (psutil) for the RAM / CPU numbers.

## 2.23.0
- Animated models, as rigged:
  - **Check model** switches to the Rest pose and checks the model as it is rigged (not a pose of the
    animation).
  - Fix: *Remove tiny loose parts* and *Remove unused vertices* are off – they remove vertices, and the skin
    weights belong to the vertices, so the animation would tear the mesh. The other fixes (degenerate,
    duplicate, flipped faces) keep every vertex and stay.
  - **LODs are off** (the simplified meshes would lose the skin weights; Unreal makes skeletal-mesh LODs
    itself). Collision is unchanged.
- The UV checker window opens in the top-left corner of the view too.

## 2.22.1
- 3D: **Tile**, **Extract channels**, **Pack channels** and **Pack folder** ask first – this model's textures (or
  the maps / folder next to it) or any texture / folder on the disk.
- Export of an animated model no longer says "with your pivot / move changes".

## 2.22.0
- **Record the 3D view** (Save view ▸ Record…, Ctrl+Shift+R, or ● Record… on the animation bar): the animation of
  an animated model, as seen in the viewport – camera, display mode, PBR / HDRI, shadow – to a PNG / JPEG
  sequence or a video (MP4 H.264 / H.265, MOV ProRes 422 HQ). Size (viewport, HD, Full HD, 4K, vertical, square),
  the whole take or from the time shown, 24 – 60 fps, grid, axes, bones, transparent PNG and a **burn-in** of
  time, frame, speed and fps.
- Animation bar: **Info** – big time, frame, speed and fps in the corner of the 3D view (orange ⚠ when not ×1).
- Animated models: pivots, Move to 0, 0, 0 and Drop to origin are off too (the animation places the mesh).
- Z-up no longer throws the camera back to the default view – angle and zoom stay.
- The axes at 0, 0, 0 are no longer cut by the clip planes when the camera is close to them or far away.
- Turntable: the same Look / Background choices as Asset preview – HDRI behind the model (with the PBR look);
  the base-colour look no longer takes PBR / HDRI from the viewport.
- Fix: the orange speed / fps boxes showed an unreadable black list.

## 2.21.0
- Asset preview: Background **HDRI (with the PBR look)** – the PBR light behind the model, cropped around it.
  *Base colour, studio light* no longer picks up the HDRI or PBR from the viewport (it could not be switched
  off before).
- Animation bar: **frame rate** – *File NN fps* (read from the FBX, or from the key spacing in glTF) or 24 / 25 /
  30 / 50 / 60 fps, which plays the keys as frames at that rate. A different rate shows a warning (⚠ ×1.25 – not
  the natural speed). The frame counter and arrow steps follow the file's frames.
- The speed and frame-rate boxes turn orange when they are not × 1.

## 2.20.0
- Animated models:
  - **Rest pose** on / off (and another take) takes the camera along when the model jumps somewhere else.
  - The grid lies under the character (on its rest floor), not around 0, 0, 0 metres away; the clip planes
    include the whole grid, so its far edge is no longer cut when you zoom out (for every model).
  - The ground shadow keeps up with the motion (~12 times a second) and catches up when you stop.
  - **Move / Rotate / Scale are off** for animated models – the animation places the parts again on every frame,
    so such changes could not stay (pivots can still be moved with Insert).
  - Export: a **Pose** choice – Rest pose (T-pose) or the frame shown now – and a note that the meshes are
    written still (no skeleton, no animation).
  - Animation bar: a click on the time bar jumps straight there; a bigger handle; the play / pause button keeps
    its width.
- Asset preview: **Turn** and **Tilt** for the preset angles, or drag in the preview picture – e.g. to show a
  character from the front.
- Fix: Shaded + Bounding box lost its sizes when the selected object was hidden in the Outliner (every model).

## 2.19.2
- Animated models (tested with Mixamo-style FBX: Alpha_Surface / Alpha_Joints):
  - A character that the animation places away from 0, 0, 0 (mocap often is metres away) is now in view when
    it opens; Fit, the grid and the clip planes use the model as it is posed.
  - No more "chewed" or flickering surfaces where parts touch: the near clip plane now sits as far out as the
    model allows (the depth precision was too low).
  - The selection outline and the X-Ray lines follow the pose (they stayed in the T-pose).
  - The grid is not made finer than for the rest pose.

## 2.19.1
- Animated models: parts no longer vanish or get cut while orbiting, and the mesh is no longer "chewed" where
  parts meet. The clip planes now follow the model as it is posed, and skinned meshes open in the skeleton's
  rest pose (some FBX files, e.g. Mixamo, put an extra 100× / 0.01× transform on the mesh that the skeleton
  does not use, so the model, its bounds and the animation did not match).
- Animation bar: **Ping-Pong** next to Loop – forward, then backward (remembered).
- PBR off turns Textures off again if PBR turned them on (your own Textures choice stays).

## 2.19.0
- PBR Ground: **floor seen** on / off – in PBR settings next to Ground, and in the PBR button's menu. Off: only
  the contact shadow is drawn over the HDRI behind the model, which stays as it is (a shadow catcher); the
  model is still not lit from below. Remembered; on by default (as before).

## 2.18.0
- **Full when paused** – a checkbox next to Proxy (off by default). Playback uses the proxy size; when you stop,
  step or rest on a frame while scrubbing, that frame is read again at full resolution in the background and
  replaces the proxy one (zoom and position stay). Not for video files.

## 2.17.4
- The *LODs and collision* window opens in the top-left corner of the 3D view too – right of the Outliner
  when it is open (and where it was moved to after that).

## 2.17.3
- The *Any of 27 box points* window (Shift+P) opens in the top-left corner of the view too (and where it was
  moved to).

## 2.17.2
- The Overlays window opens in the top-left corner of the view too (and where it was moved to).

## 2.17.1
- The windows of the top bar – Grade, NaN / fireflies, Flicker, Scopes, Notes, Draw, Burn-in – open in the
  top-left corner of the view (like PBR settings), not over the middle of the picture. Moved elsewhere, each
  opens there the next time. Metadata still opens in the middle (its fields are drawn in that corner).

## 2.17.0
- Grade: **Sepia** – quick on / off in the arrow of the Grade button, and a Sepia slider (0 – 1) in Grade
  settings for less. On screen, in exports and in saved .cube LUTs (a CDL cannot hold it – Save .cdl says so).

## 2.16.3
- Scopes: **Reset window** button – back to the default size (760 × 520).

## 2.16.2
- Fix: small text over the picture (burn-in preview, shape labels, notes, metadata …) could come out as
  diagonal stripes, mostly at lower zoom. The frame upload left an OpenGL setting that Qt's text drawing did
  not expect; it is now set back before any text is drawn (2D and 3D).

## 2.16.1
- File icon: says **EXRView** instead of EXR, so GLB, FBX, MP4 … files opened with EXR View are not shown as
  EXR files.

## 2.16.0
- **Animated 3D models open as: Animated / Still** – in the arrow of Open… and in 3D settings (remembered).
  Still: the animation is not read, the model opens in its rest pose like any still model; switching opens
  the current model again the new way (asks first if it has changes).
- Model info (right-click): the takes and their length, or how many were not read (Still).

## 2.15.0
- Animation bar: **Root motion / In place** (as in Mixamo). Root motion – a walking character really walks,
  and each loop goes on from where the last one ended (do the feet slide?); In place – it walks on the spot,
  side sway kept, from the same file. The moving bone (Hips, root …) is found by itself; greyed out for takes
  that do not move the character.
- **Follow**: the camera goes along with the walking character; the grid stays put and grows with the walk.

## 2.14.0
- **Animated 3D models.** FBX and GLB / glTF files with animation – skinned characters (a skeleton with weights,
  e.g. from Mixamo, Blender, 3ds Max, Unreal) and objects that move – now play in the 3D view. An animation bar
  under the view: play / pause (**Space**), take (Idle, Walk, Run …), time slider with time and frame, speed
  ×0.1 – ×2, Loop, **Bones** (the skeleton drawn over the model) and **Rest pose**.
- The pose is only for viewing: export, model checks and *Changes since opening* use the rest pose, so playing
  an animation does not count as a change.
- Not yet: blend shapes / morph targets.
## 2.13.2
- PBR settings ▸ Show: **Emissive** and **Opacity** too (black where there is no map / fully opaque = white).

## 2.13.1
- install.bat: each optional part shows its download and its space on disk after installing (e.g. LODs:
  55 MB / 180 MB), and the total – about 315 MB for the program alone, about 770 MB with everything.

## 2.13.0
- **Asset preview and Turntable: Look** – *PBR (all maps, lit by the HDRI)*, *Base colour, studio light* (as
  before) or *As in the viewport* – and **Ground shadow** (PBR): the soft contact shadow under the model, also on a
  transparent background (PNG, sprite sheet, WebP). The HDRI itself is not drawn behind – the picture has its own
  background. Batch previews and turntables use the same choices.

## 2.12.3
- PBR settings open in the top-left corner of the 3D view (not over the middle of the model); moved elsewhere,
  they open there the next time.

## 2.12.2
- Fix: Measure stayed on (and coloured) after Esc. Esc ends the line, Esc again clears the measurements, and Esc
  once more (nothing left) leaves Measure – back to Select.
- PBR: its arrow menu starts with "PBR on  L"; the tooltip names L and Shift + right-drag.

## 2.12.1
- Fix: PBR – **black spots in bright reflections.** HDRIs with a very bright sun (above 65 504) became infinite
  on the graphics card and turned black; the light is now kept within range and no NaN reaches the picture.
- PBR: **glossiness / smoothness maps** (_Gloss, _Glossiness, _Smoothness) are used too (roughness = 1 − gloss),
  when the model has no roughness map.
- **Turn the HDRI with Shift + right-drag** in the 3D view (as in Substance Painter); remembered.

## 2.12.0
- **PBR button** in the 3D bar (next to Textures, key **L**): all maps at once, lit by an HDRI; the Textures list
  shows one map again when it is off. Its arrow: PBR settings…, **HDRI behind the model (Shift+L)**, **Ground**,
  the light (built-in studio, your recent HDRIs, Load HDRI…) and the normal map (Auto / OpenGL / DirectX).
- **Ground** (PBR): a soft contact shadow under the model – darker where its parts are closer to the floor – and
  the lower half of the HDRI turns into a dark floor, so nothing lights the model from below; it stands on the
  ground. No ray tracing (no sharp sun shadows). Shadow strength in PBR settings; it follows moved parts.
- **The 3D bar in two rows** (view / editing tools), so everything fits; the Textures list is narrower.
- **One Snap button** for grid steps, vertices, rotate and scale steps (with their step sizes) – coloured while
  any is on, "Snap (2)" tells how many.
- **Grid colour** (Grid ▸ arrow ▸ Grid colour): grey, light, white, dark, black, yellow, cyan or any other, and
  faint / normal / strong – for HDRIs where the grid disappeared.

## 2.11.1
- Fix: PBR – a loaded HDRI was upside down in reflections and in the background (the sky below). The light
  itself (the diffuse part) was already the right way up.

## 2.11.0
- **3D: PBR – all maps at once, lit by an HDRI** (first entry of the Textures list): base colour, normal map,
  roughness, metallic, occlusion or ORM (R = occlusion, G = roughness, B = metallic), emissive and opacity
  (cut-outs) together, like in a game engine. No ray tracing: diffuse light from the HDRI (spherical harmonics),
  reflections from its blurred levels (blurrier on rough surfaces), a filmic tone curve.
- **PBR settings…** (second entry): light – the built-in soft studio or your own HDRI (.hdr / .exr, remembered in a
  list), turn the light, exposure, show the HDRI behind the model (with blur); **normal map: Auto (by the
  _GL / _DX name) / OpenGL / DirectX**, its strength; occlusion on / off; "Show" one input (base colour,
  normals with the normal map, roughness, metallic, occlusion) to check the maps.
- The PBR choice is remembered for the next model. Turntables and asset previews use it too.
- About: **Print…** button (or save as PDF from the print window).

## 2.10.2
- Draw: **opacity of the outline and the arrow** (the % box next to the width), like the fill's; also in Export.

## 2.10.1
- **About** fits the screen: a smaller window with a scroll bar, and a Copy button (versions and shortcuts for a
  bug report). The feature list names the newer tools too.
- **Changes since opening** list the drawn shapes (drawn, deleted, moved, resized, ends moved, text, look, frames
  shown on) and the notes (added, removed / edited, marked done).

## 2.10.0
- **Shapes in Export:** *Draw the shapes on the frames* (Export ▸ Shapes) writes the drawn rectangles, ellipses,
  arrows and texts into the exported pictures, videos and GIF / WebP – each on its own frames (one, all or a range).
  Only with *As seen on screen*. Line and text sizes grow with the picture (as on a 1920 px wide screen).
- **Contact sheet:** *Shapes* tick box draws them on the small pictures too.

## 2.9.1
- Sound keys: **S** shows / hides the waveform under the timeline; **Alt+S** switches the sound on / off (M still
  works too).

## 2.9.0
- **Draw on the picture** (Draw button in the top bar; Draw tools: the arrow or **Shift+D**): rectangles, ellipses,
  arrows and texts that show exactly where a problem is.
  - Draw by dragging; Shift: a square / a circle / arrows in 15° steps. After drawing, the shape is selected.
  - **Select:** click a shape to change it, drag it to move it (Shift: straight), drag the blue handles to resize it
    or to move an arrow's tail and point anywhere (that also turns its direction).
  - **Snap to guides and image edges** (on / off): ends, edges and centres stick to them.
  - **Look:** outline on / off, colour, width; fill on / off, colour, opacity; arrow with a point at the end, at both
    ends or none; **a text next to each shape** (or a text on its own), its size.
  - **Shown on:** each shape on this frame only, on all frames, or on frames from … to … (= In / Out fills them in).
  - Delete, Undo (Ctrl+Z), Clear this frame. While the Draw tools are open the left button draws
    (Alt+drag / the middle button still pans).
  - The button is coloured while shapes are shown – a click (or Alt+D) hides / shows them, "Draw (5)" tells how
    many. Kept with the notes beside the sequence (`<sequence>.notes.json`), so colleagues see them too.

## 2.8.0
- **Sound waveform on the timeline:** while a sound is attached (♪) or the video has its own, a strip under the
  timeline shows its waveform, lined up with the frames – so you see where the beats, hits and words are and can
  place cuts, In / Out and markers on them. It follows "Sound starts at frame…" and the frame rate; dimmed while
  the sound is off (M); dashed lines where the sound starts and ends. ♪ ▸ Show waveform on the timeline turns it
  off.
- Timeline right-click menu in groups with headings – **Markers** (add / edit, previous / next, Marker labels ▸
  frame numbers / colours / names, Delete all markers), **Notes**, **In / Out** (Trim) – so it is clear what
  belongs to the markers.

## 2.7.0
- **Trim to In / Out** (Ctrl+Alt+T, or right-click on the timeline): keep only the frames between In and Out.
  - Image sequences: **copy** the In / Out frames to a folder – the files untouched, with their numbers or
    numbered anew (from 1 or from any number, e.g. 1001); or **move the other frames** into a `_trimmed`
    subfolder next to them – nothing is deleted, and **Restore** in the same window puts them back.
  - Videos: the In / Out part saved as a new video – **Fast** (no re-encoding, same quality, cut at the nearest
    key frame) or **Exact frames** (encoded again, H.264 high quality). The original stays.

## 2.6.0
- **Animated GIF and WebP** (Export ▸ Format: GIF – animated / WebP – animated): a frame range or the whole
  sequence as one animation – for a chat, a forum post, a README or a quick review.
  - Width (full size, 1920 … 320 px), every frame or every 2nd / 3rd / 4th (smaller file, same length),
    frame rate, loop or play once.
  - GIF: one palette for all frames (no colour flicker), dithering on / off. WebP: High / Good / Small file /
    Lossless – much smaller than GIF with full colour.
  - As seen on screen (view, exposure, grade, burn-in …); the summary shows size, length and frame rate.
- **Stereo** box is coloured while it shows one eye (not Full), like the buttons that are on.
- Choosing another Stereo eye keeps the zoom and position (no jump to Fit).

## 2.5.1
- **Grade button works like Burn-in, Notes and Metadata:** a click switches the colour adjust off / on (like
  Ctrl+G; "Grade (off)" while off); with nothing set yet it opens the settings. The arrow: Grade settings…,
  Switch off / on, Reset (asks first).

## 2.5.0
- **Metadata** (button in the top bar; window: the arrow or **Ctrl+Shift+M**; also "All metadata…" in the info
  popup): everything written in the file's header – Unreal camera position / rotation / FOV, level sequence, map,
  frame time, engine version, compression, date … grouped (File, unreal, …), full values, matrices as 4 × 4.
  - **Search** names and values.
  - **Compare all frames:** reads every frame's header and marks the fields that change (blue) with their range,
    e.g. "fov 75.5 … 80"; *Only fields that change* hides the rest.
  - **Tick fields to show them over the picture** (top-left); they follow the frame while playing. The button is
    coloured while they are shown – a click (or Alt+M) hides / shows them; with none ticked it opens the window.
  - Copy all, Ctrl+C for selected rows, Save as .txt or .csv (after Compare all frames the .csv has one row per
    frame – opens in LibreOffice / Excel).

## 2.4.3
- Fix: the Notes button stayed coloured after all notes were deleted. It is coloured only while there are notes
  and they are shown; with no notes a click opens the Notes window to write the first one.

## 2.4.2
- Notes: **Author** box in the Notes window – write your name, initials or anything you like (remembered; empty:
  no author). At first it holds the Windows user name. The author of an existing note can be changed with a
  double-click in its Author column.

## 2.4.1
- **Notes button works like Burn-in:** a click hides / shows the notes (timeline marks and the note in the
  picture; the notes themselves stay), shortcut **Alt+N**. The button is coloured while they are shown and tells
  how many there are – "Notes (3)". The arrow: Notes window…, Add note at this frame (N), Previous / Next note,
  Hide notes. Writing a note (N) shows them again.

## 2.4.0
- **Normal map: Flip green** (Maps ▸ Flip green – normal map OpenGL ↔ DirectX, **Ctrl+Alt+G**): the green channel
  turned over (G → 1 − G). An OpenGL normal map (+Y: Blender, Substance, Unity) is shown as DirectX (−Y: Unreal,
  3ds Max) and back. The Maps button is coloured and says "G flipped" while it is on.
- **Export writes it so** – a quick converter, also for a whole folder of textures. With *Swap _GL / _DX in the
  names* (on by default) Rock_Normal_GL.png is written as Rock_Normal_DX.png and back.
- Normal maps are recognised by their names (_Normal, _Nrm, _Nor, _N …): a small note in the corner says whether
  the name marks it OpenGL or DirectX, and how it is shown.

## 2.3.0
- **Notes on frames** (Notes button in the top bar; **N** writes one for the frame on screen): review comments
  such as "shadow flickers on the left wall". Each note keeps its author (Windows user name) and time.
  - Kept in a small file beside the frames (`<sequence>.notes.json`), saved at once – colleagues opening the same
    sequence see the same notes. If the render folder cannot be written, they are kept in EXR View's own folder.
  - Yellow marks under the timeline (grey when done) – hover to read, click to go there; Alt+Shift+← / → jumps
    between notes; right-click on the timeline: Add note at this frame.
  - A yellow note in the top-right corner of the picture on frames that have notes (can be turned off).
  - Notes window: list of all notes – click to go to the frame, double-click to edit, tick Done when fixed,
    show / hide done ones, Delete, Copy all (as text for a mail or chat), Save as .txt or .csv.
  - Contact sheet: the notes in yellow under each picture (Notes tick box).
- Contact sheet: the title is no longer remembered between sequences (empty = the sequence name).

## 2.2.0
- **Contact sheet** (Print ▸ Contact sheet…, Ctrl+Shift+K): the frames of the sequence as small pictures in a grid,
  in one image – to see a whole shot at a glance or send it for review. Whole sequence or In / Out; a number of
  frames spread evenly, every n-th or every frame; columns, picture width; frame number, timecode and file name
  under each; a header with title, frame range, view settings and date; dark, black, grey or white background.
  The frames look as on screen (view, exposure, gamma, grade, channel). The sheet is made again after every
  change. Save as PNG / JPEG, or Copy and paste it into a mail or chat.

## 2.1.2
- Fix: the Burn-in settings window showed old choices after they were changed in Export; it now always
  shows the current ones.

## 2.1.1
- The Burn-in button only shows / hides the burn-in; its settings are under the arrow. Default: frame number.

## 2.1.0
- **Burn-in has its own button and window.** Click **Burn-in** (next to Guides, or Ctrl+Shift+B) to show or hide it.
  The arrow next to the button opens its settings – fields, your text, place, size, plate – every change shown over
  the picture at once. By default only the frame number is written.
- **One setting for the view and Export:** while the button is coloured, Export writes the burn-in on the frames.
  Export shows the same switch with a short summary and a Settings… button (no second set of settings).

## 2.0.1
- **Burn-in button** next to Guides: coloured while the burn-in preview is drawn over the picture; one click
  turns it off (or on again) without opening Export. Shortcut **Ctrl+Shift+B**. The orange tag over the
  preview says so too.

## 2.0.0
- A milestone after many new tools (NaN / fireflies, flicker graph, scopes, burn-in, appearance settings, 3D measure / locks / pivots …); shortcuts changed in 1.88: Ctrl+E is Export everywhere, Save view is Ctrl+Shift+E
- Burn-in preview: the burn-in text is drawn over the picture at once while you set it in Export, and stays after closing (play the sequence to see it change); Overlays ▸ Burn-in preview turns it on / off

## 1.99.0
- Export: Burn-in – write the frame number, timecode, file name, sequence name, date and / or your own text on the exported pictures or video (As seen on screen); six positions, three sizes, with or without a dark plate

## 1.98.4
- Maps stays for pictures too (packed textures can be opened and changed there); while a packed-maps layout is used, a note in the corner of the picture says which one and what each channel holds

## 1.98.2
- Compare is coloured while B is open, Maps while a packed-maps layout is used, Settings and About while open

## 1.98.1
- Export, Print, Rename and Save view are coloured while their window is open

## 1.98.0
- Scopes (top bar, Ctrl+Shift+S): histogram, waveform, RGB parade and vectorscope (75 % targets, skin tone line) of the frame as shown on screen (view, exposure, gamma, grade), one or all four; follow the frame; log scale; clipped white / pure black / file values above 1.0 in %

## 1.97.0
- NaN / fireflies and Flicker: a "Why and how to fix…" button – short notes on the usual causes and how to fix them (Unreal settings, re-rendering, compositing)

## 1.96.1
- Timeline: the marks explain themselves under the mouse – missing frames (which ones and how many), unreadable / empty and suspiciously small frames, NaN / firefly frames

## 1.96.0
- Flicker (top bar, Ctrl+Shift+G): brightness graph of every frame (and R / G / B), whole sequence or In / Out, whole frame or centre; flicker frames (orange) and jumps (red) over a threshold are marked; click / drag in the graph to go to a frame, previous / next mark, Copy as table; read in parallel at ¼ size

## 1.95.0
- Find NaN / fireflies (top bar, Ctrl+Shift+N): the whole sequence, In / Out or this frame is checked for NaN / Inf, negative values and fireflies (pixels many times brighter than their neighbours – ratio and minimum brightness can be set), read in parallel; a sortable list of the frames with counts and the brightest value (click to go there), magenta marks above the timeline, dots in the picture; Copy list, Clear marks

## 1.94.1
- 3D: while a LOD other than LOD0 is shown, a warning in the top-left corner of the view says which LOD and its triangles (also with the Outliner closed)

## 1.94.0
- Tile is coloured while the Tileable texture window is open; clicking it again (or Ctrl+T) closes the window

## 1.93.2
- Check model ▸ Fix: Remove unused vertices is greyed out ("– none") when the check finds no loose vertices, like the other fixes

## 1.93.1
- Tile moved next to Maps in the top bar

## 1.93.0
- Guides button next to Overlays: coloured while guides are shown, a click hides / shows them ("Guides (n)" when hidden); with no guides a click shows the rulers to drag them from; its arrow holds the rulers and guide commands (show, lock, rulers, ruler units, colour, new guide, clear), moved out of the Overlays menu

## 1.92.6
- Folder, Freeze, In and Out under the picture are filled with the accent colour when on (In / Out while a point is set) – the bar's own background had hidden it

## 1.92.5
- Ticked boxes in the toolbars (Grade on B, Names, Colour …) are filled with the accent colour; Settings ▸ Ticked boxes in the accent colour does it everywhere

## 1.92.4
- Freeze / Freeze A / Freeze B use the same accent colour as the other buttons that are on (they had their own darker blue)

## 1.92.3
- Fix: the / wipe button made a \ line – the diagonal wipe now leans the way its button shows

## 1.92.2
- Changes since opening is shown in B's info (right-click on B) too; it also lists showing A / B, B colour and the A / B labels

## 1.92.1
- Exposure and Gamma: the words are coloured while the value is changed (not 0 / 1.00); a click still resets it

## 1.92.0
- Grade: the button is coloured (like the other buttons that are on) while a colour adjust is on, instead of the ● / ○ dot; "Grade (off)" when one is set but switched off

## 1.91.2
- Layer: the tooltip (also on the word Layer, and when greyed out) says these are the EXR layers / AOVs inside one file, not compositing layers

## 1.91.1
- Fix: Back to the default look now also sets the choices in Settings back (theme, colour, buttons, frames, text size)

## 1.91.0
- Appearance (in Settings, for images and 3D): theme (dark, dark grey, black), accent colour (blue, orange, green, teal, purple, red, yellow or your own), how buttons that are on look (filled, accent frame, both), frames around toolbar buttons and lists, ticked boxes in the accent colour, text size; applied at once and remembered
- New default look: buttons that are on are filled with the accent colour and toolbar buttons have a light frame, so it is easy to see what is on

## 1.90.0
- Outliner: a header row above the objects – its box shows / hides every object (shows "some" when only part is shown), its two locks lock / unlock every object against selecting or moving

## 1.89.0
- Convert a folder of 3D models (Model menu, or the arrow next to Open): every model in a folder (and subfolders) to FBX, OBJ, GLB, glTF or USD at once – file kinds to take, FBX axes / units, pivots (keep, drop to origin, each object's bottom / centre / top / origin), objects at 0, 0, 0, the files' units, the simple fixes; subfolders kept, existing files skipped or replaced; progress, a list of results and convert_report.txt; full-size textures

## 1.88.0
- Shortcuts: Ctrl+E is Export everywhere – images and sequences as before, the 3D model now too (was Save view); Save view is Ctrl+Shift+E

## 1.87.1
- Fix: turning the pivot with nothing selected in a model of several objects did nothing – it now turns every object's pivot axes (and the model's own)
- Export 3D model: a note when turned pivots are exported – Unreal keeps their rotation only with Transform Vertex to Absolute off; OBJ / USD keep no rotation

## 1.87.0
- Move gizmo: a big centre circle to grab – drags freely along the screen (grid and vertex snap work); the pivot dot is bigger
- Turn the pivot by hand: with Insert on, Rotate (E) turns only the pivot's axes (the object's own axes); Local gizmo axes follow, FBX and glTF exports write the object with that rotation (vertices in its own axes); Since opening says "Pivot turned …"; Ctrl+Z undoes

## 1.86.1
- Since opening shows a moved pivot ("Pivot moved by X …", per object; the model's own pivot too) and follows pivot changes at once

## 1.86.0
- Snap vertex (V, button next to Snap grid, remembered): dragging the Move gizmo, the pivot jumps onto the vertex nearest the cursor (a square marks it) – any vertex when moving the pivot by hand, the other objects' vertices when moving objects

## 1.85.0
- Move the pivot by hand (Insert, or Model ▸ Pivot ▸ Move the pivot by hand): the Move gizmo moves only the pivot (PIVOT ONLY shown, grid snap works), Shift+click on the model puts the pivot on that point (snaps to corners); one Undo step each; Insert again or another gizmo mode ends it

## 1.84.1
- Since opening: moving, rotating and scaling are worked out per object from its own vertices – e.g. "Z_kojos: moved by X 12 cm, rotated 35° around Z, scaled × 1.4" (also uneven scale and mirroring), so a turned or scaled object is no longer reported as moved only

## 1.84.0
- Model ▸ Pivot ▸ Any of 27 box points… (Shift+P): three 3 × 3 grids (top, middle, bottom) for the corners, edge middles, face centres and centre of the bounding box; stays open, one click sets the pivot (selected objects or the whole model)
- Check model: volume (closed models, ≈ when nearly closed) and surface area next to the size, in the chosen units; the size itself in the chosen units too
- Since opening: a moved model is reported as "Moved by …" (no more "Size changed" from float rounding on large coordinates); a real change says Rotated, Scaled × k or the old and new size
- Saved check results from older versions are worked out again

## 1.83.1
- Measure: areas and lengths without the 2.127e+04 notation – big numbers with spaces (21 270 units²); metric areas in mm², cm² or m², whichever reads best

## 1.83.0
- Measure: every click goes on from the last point (a path with each part's length and the total); click the first point again to close it – the area (units², e.g. cm²) and perimeter are shown, "≈" when the outline is not flat; Enter / Esc ends, Backspace takes a point back
- Measure again (button or K) hides the measurements, once more shows them – they are kept
- Ctrl+C copies the lengths and areas as text (said in the status bar)

## 1.82.0
- 3D: Measure tool (K, button next to Scale) – click two points for the distance, with X / Y / Z, in the chosen units; snaps to corners (Alt: anywhere on the surface), Shift+click chains from the last point with a running total, Esc cancels / clears, Ctrl+C copies; measurements stay while orbiting and show in Save view images

## 1.81.1
- Open… and Open session… ask about an unexported changed model before the file dialog, not after

## 1.81.0
- 3D: opening another file, a session or quitting with a changed model that was not exported asks first, with the Since opening list – Export…, Close without exporting or Cancel; after an export (Model ▸ Export… or the LOD export) it does not ask until something else changes; pivot changes count too

## 1.80.1
- Check model keeps one width for the Problems and Budget tabs (no jumping when switching)

## 1.80.0
- Check model (Problems tab): "Since opening" under the list – what changed in the model and how the problem counts changed since the first check; included in Copy report
- Problems are easier to see: brighter default colours, Lines Normal / Thick / Extra thick (thick also outlines marked faces), Dark edge around lines and dots, and your own colour per problem (double-click a line; right-click to reset) – remembered
- Saved check results from older versions are worked out again
- Small lengths are written as plain decimals (0.0001 m, not 8.079e-05 m); "Moved by" lists only the axes the model really moved along

## 1.79.0
- Check model: Fix button – remove degenerate faces, duplicate faces, tiny loose parts and unused vertices, turn flipped faces round (with their vertex normals), or fix all of these; on the selected objects or the whole model, with the counts shown; Ctrl+Z undoes, Model ▸ Export… saves the result

## 1.78.1
- Fix: "invalid index to scalar variable" when clicking in the 3D view in Move / Rotate / Scale mode while the object was locked against moving

## 1.78.0
- Outliner: two locks per object – orange: cannot be selected (clicks in the view go through it), red: cannot be moved (gizmo, Ctrl+B, Move to 0,0,0 leave it where it is); Lock selected and Unlock all buttons
- Sequence info (right-click): "Changes since opening" – exposure, gamma, view / OCIO, frame rate, colour adjust, CDL / LUT, channel, layer, In / Out, sound and volume, markers, overlays, guides, freeze, B and compare; Copy changes button

## 1.77.1
- Fix: in 3D the mouse cursor could stay a "no" sign (or a guide arrow) left from the image view – when a model was opened with the mouse over a locked guide

## 1.77.0
- Check model: new Budget tab – what the model costs in Unreal for Desktop / console, Mobile or VR: triangles and GPU vertices per LOD, draw calls, texture memory as Unreal stores it (BC / ASTC compression, mips), collision and UVs, with "Worth a look" hints over the usual limits
- "Since opening" in the Budget tab: what changed since the model was opened (triangles, LODs, draw calls, texture memory, maps, missing textures, collision, moved / scaled)
- Copy as text for the budget; the panel is wider while the Budget tab is shown

## 1.76.1
- Video export: Sound level (0 – 400 %, 100 % = as in the sound file) next to Include sound, with an "as heard" button that takes the playback volume; shown in the summary

## 1.76.0
- Textures are found in more places: the same name with any picture extension (Wood_D.tga → Wood_D.png), in the model's folder tree and its parent, and in folders shown before; models that name no textures get the pictures beside them whose names say which map they are (…_BaseColor, _Normal, _ORM …); the status bar says when some are still missing
- Model ▸ Textures… (Ctrl+Shift+X): every material with its maps – found (and how), embedded or missing; Look in folder…, Find by name…, Choose…, drag a picture onto a row, Add map, Remove; the view and exports follow
- Fix: the collision stayed where it was after Ctrl+B or the gizmo; it is made again round the moved model

## 1.75.0
- Outliner: the collision is listed – a "Collision – …" row turns it on / off in the view, and each shape (UCX_01, UCX_02 …) can be unticked to leave it out of the view and of the exported FBX
- The collision stays shown after the LODs and collision window is closed (until the model is moved or another one is opened)

## 1.74.0
- Collision for Unreal (Model ▸ LODs and collision…, Ctrl+Shift+L): box, sphere, capsule, convex hull per object or convex hulls per loose part (small parts skipped), at most N points per hull; shown as green wire in the view
- Written into the FBX as UBX_ / USP_ / UCP_ / UCX_<mesh>_01 … meshes – with LODs beside the LOD Group, named after LOD0; without LODs Export writes the model with its collision
- The window opens without PyMeshLab too (box, sphere and capsule collision); LODs and hulls say which part to install

## 1.73.0
- Outliner: a tree – each object's LOD levels are shown under it (with triangle counts; click one to see it); a file's Name_LOD0, _LOD1 … objects are one Name row
- Outliner: a click on empty space selects nothing (also in the 3D view); buttons Show all, Hide all, Invert, Fit, Hide selected, Hide unselected
- LODs: with Keep open borders, low shares stopped at the same count (LOD3 = LOD4); now the borders give way when needed – held but allowed to move – and the window says for which levels

## 1.72.0
- 3D: **Outliner** on the left (O or the Outliner button, remembered) – the objects (show / hide, filter, select) and the LOD levels; replaces the Objects drop-down
- LODs: clear LOD0 … LODn buttons with triangle counts in the LODs window and the Outliner; made LODs stay while the model is open (reopening the window keeps them); edits and exports go back to LOD0 by themselves; moving the model drops them
- An FBX with LODs (…_LODs.fbx, objects named …_LOD0, _LOD1 …) opens showing LOD0, the other levels one click away
- Model menu: Drop to origin moved under Move to 0, 0, 0

## 1.71.1
- Volume easier to reach: mouse wheel over the ♪ button and Shift+↑ / Shift+↓ (5 % steps), the percentage next to the slider in the ♪ menu and in the ♪ tooltip, "Volume 60 %" in the status bar

## 1.71.0
- install.bat: OpenCV is optional too – new part "Video files" (open MP4 / MOV / MKV); 3D models bring it along (Check model, UV map). Images and sequences alone now take about 315 MB instead of about 770 MB for everything
- Without OpenCV, resizing (proxies, packed maps, tileable textures, the UV checker preview) and PNG writing use NumPy / Pillow; Check model and the UV map say which part to install

## 1.70.0
- LODs (3D: Model ▸ LODs…, Ctrl+Shift+L): 2 – 8 levels with a share of triangles each, made with MeshLab's quadric edge collapse keeping UV seams, sharp edges and open borders; Show LOD0 … LODn in the view; export as one FBX with a LOD Group (Unreal: Import Mesh LODs → one Static Mesh) or one FBX per level, for Unreal / 3ds Max, Blender, Maya or Unity; Folder… for every model in a folder
- install.bat asks which optional parts to install – video export and sound, OCIO, 3D models, LODs – remembers the choice, removes parts no longer wanted; `install.bat all` / `install.bat same`
- New optional library: PyMeshLab (LODs, about 55 MB)

## 1.69.4
- README: feature lists brought up to date – 3D viewer (bounding box display modes, objects, gizmo, pivots, check, export, asset previews, turntables), rulers in other units with a movable 0, guide snapping, tileable textures and packed-map channels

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
