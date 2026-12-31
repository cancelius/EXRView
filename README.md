# EXR View

A fast, free viewer for **render sequences, images and 3D models** on Windows. It started as a simple viewer
for OpenEXR renders from Unreal Engine, V-Ray, Arnold, Blender and similar tools – including very large 360° /
VR stereo frames – and has grown into an everyday toolbox for checking renders, reviewing with colleagues and
clients, checking 3D models (from 3ds Max, Blender, Maya or AI tools such as Trellis and Hunyuan3D) and getting
assets ready for Unreal and Unity.

BETA VERSION – NOT FOR PROFESSIONAL USE!

EXR View has **two modes**, chosen by what you open:

- **Sequences and images** – EXR (with AOVs), PNG, JPEG, TIFF, PSD, video files … one picture or a whole
  sequence, with a timeline. See [Sequences and images](#sequences-and-images).
- **3D models** – OBJ, FBX, glTF / GLB, USD and more, including animated characters. See [3D models](#3d-models).
  This is a **viewer with a few useful tools** (checks, one-click Retopo, Auto UV, Bake, LODs, simple meshes,
  merging models, notes, scenes, a camera animation that goes to Unreal / Blender / 3ds Max, export) –
  not a 3D program and no match for 3ds Max, Blender or Maya: it does not model, rig or animate.

A few tools work in both: the performance panel, the work time tracker, appearance and settings – see
[Tools for both modes](#tools-for-both-modes).

![EXR View with the sequence info popup (right-click)](docs/screenshots/view_02.jpg)

The main goal is fast, smooth review:

- **The window never freezes.** Frames load in the background on several threads; long 3D jobs (Auto UV,
  Bake) run beside the window.
- **Frames load from where you are first.** Loading starts at the playhead and works forward from there. When
  you jump somewhere else on the timeline, loading moves there straight away.
- **Smooth playback from RAM.** You set the size of the RAM cache (Settings), and frames are shown on the GPU
  as 16-bit half-float images.

![Playing and scrubbing an EXR sequence](docs/screenshots/EXRView2.gif)

## Contents

- [Requirements](#requirements) · [Installation](#installation) · [Getting started](#getting-started)
- [Sequences and images](#sequences-and-images) – opening, viewing, playback, checking renders, review,
  colour, export, textures and files, controls and details
- [3D models](#3d-models) – viewing, notes, camera animation and a shot to Blender / Unreal / 3ds Max, animated models, objects and pivots, Check model, UV map, Retopology,
  Auto UV and Bake, textures, LODs and collision, export, previews and turntables
- [Tools for both modes](#tools-for-both-modes)
- [Troubleshooting](#troubleshooting) · [How it works](#how-it-works-for-developers) ·
  [Third-party libraries](#third-party-libraries) · [License](#license)

## Requirements

- Windows 10 or 11, 64-bit
- Python 3.10 – 3.14, **3.14 recommended** ([python.org](https://www.python.org/downloads/)).
  Python 3.15 also works, but without the OCIO view and the 3D model viewer, because
  OpenColorIO, assimp-py and usd-core do not yet have Python 3.15 versions. `install.bat` picks the best installed Python automatically.
- A GPU with OpenGL 3.0 or newer (any modern NVIDIA, AMD or Intel GPU)

## Installation

1. **Install Python** if you don't have it. Download **Python 3.14** for Windows (64-bit)
   from [python.org](https://www.python.org/downloads/) (look for 3.14 in the list of
   releases; the newest 3.15 works too, but without OCIO). In the **first** installer screen,
   tick **"Add python.exe to PATH"**, then click "Install Now".
2. **Download EXR View.** Use the ZIP from the
   [Releases](../../releases) page, or *Code → Download ZIP*. Unzip it to a permanent
   folder, for example `D:\Tools\EXRView`.
3. **Double-click `install.bat`.** It:
   - asks which **optional parts** you want (press Y or N for each):

     | Part | What for | Download | On disk |
     |---|---|---|---|
     | The program itself | always: images, EXR sequences, AOVs, compare, grade, overlays, export, print, tileable textures, packed maps, performance panel | about 105 MB | about 315 MB |
     | Video files | open MP4 / MOV / MKV and other videos (OpenCV – also used by 3D models) | about 42 MB | about 120 MB |
     | Video export and sound | export MP4 / ProRes, sound for videos and sequences, turntable videos, Record view, A / B compare videos | about 31 MB | about 90 MB |
     | OCIO colour management | ACES and other OCIO views | about 4 MB | about 12 MB |
     | 3D models | OBJ, FBX, glTF / GLB, USD viewer, animated models, Check model, UV map, Retopo, Auto UV (xatlas on Python 3.10 – 3.13), Bake, export, camera animation and export, 3D notes, scenes, previews, turntables (+ OpenCV) | about 16 MB | about 55 MB |
     | LODs for 3D models | fewer-triangle levels for Unreal / Unity (needs 3D models) | about 55 MB | about 180 MB |

     Everything together takes about 770 MB; only images and sequences about 315 MB.

     Next time it shows what you chose and asks whether to keep it; a part you no longer want is
     removed. `install.bat all` installs everything without questions, `install.bat same` repeats
     the last choice.
   - creates a private Python environment (`venv`) inside the folder,
   - downloads the libraries,
   - creates an **"EXR View"** shortcut on the desktop,
   - registers EXR View with Windows for `.exr` files (current user only, no admin
     rights needed).

   If Windows shows *"Windows protected your PC"*, click **More info → Run anyway**.
   This message appears because the small launcher `EXRView.exe` is not code-signed.
   Its source code is in `launcher/`.
4. **Optional: open .exr files with a double-click.** Right-click any `.exr` file and
   choose **Open with → Choose another app → EXR View → Always**.

If you move the folder later, run `install.bat` again.

## Getting started

- Start EXR View from the desktop shortcut or `EXRView.exe`.
- Drag an EXR file or folder into the window or onto the shortcut, or press **Ctrl+O**.
- Opening any frame finds the whole sequence automatically. The last number in the
  file name is used as the frame number.
- Opening an image or a sequence shows the **Sequences and images** mode (timeline, image tools); opening a
  3D model switches to the **3D models** mode (3D toolbars, Outliner, Check model …). Opening the other kind
  of file switches back.

## Sequences and images

### Opening files

- Opens a whole sequence from any one of its frames, or from a folder. Supported names
  include `shot.0001.exr`, `shot_0001.exr` and `render_0001_beauty.exr`.
- EXR (any compression), plus PNG, JPG, TIFF, TGA, DPX, HDR, BMP, WebP, PSD (merged image),
  GIF, JPEG 2000, JPEG XL, DDS, PPM / PGM, Cineon and SGI.
- **Folder browsing, like Windows Photos:** a single image that is not part of a numbered
  sequence opens together with all images in its folder (arrow keys go to the next / previous
  file). The **Folder** button next to the playback controls shows all images of the folder
  even when you open a sequence frame.
- **Video files** (MP4, MOV, MKV, AVI, WebM, MXF …) play and scrub like a sequence, at their
  own frame rate and with their sound; image sequences can play with an attached sound file; export any frame range of a sequence **to MP4 (H.264 / H.265) or MOV (ProRes)**,
  with 360° metadata if you like.
- **Multilayer EXR / AOVs:** choose the layer from the **Layer** list, or press
  PageUp / PageDown. Both kinds of multilayer EXR are supported: layers stored as
  channel-name prefixes in one part (`Diffuse.R`, `Depth.Z`) and layers stored as
  separate parts (multi-part EXR). RGB(A), XYZ (normals), single-channel (depth) and
  2-channel (UV / motion vectors) layers are shown.
- Open Recent menu, drag & drop, and command-line / "Open with" support.

### Viewing

- Mouse-wheel zoom around the cursor, middle-drag (or Alt + left-drag) to pan, and
  double-click to fit.
- View transforms: **Linear (raw), sRGB, Rec.709, Gamma 2.2 and full OCIO**. OCIO uses
  the built-in ACES studio config, or your own `.ocio` file, or the `OCIO` environment
  variable. Display/view transforms are baked into a 3D LUT and applied on the GPU.
- Exposure (in stops) and extra gamma.
- Channel isolation: R, G, B, A and Luminance.
- **Checker mode:** alpha is shown as real transparency over a checkerboard (assumes
  premultiplied alpha).
  The arrow on the **Checker** button sets how strong the checkerboard is (soft, medium,
  strong, light), the square size, or a solid background colour instead.
- **360 stereo:** show the full frame or only the top, bottom, left or right eye.
- **360° view (P):** look around inside an equirectangular frame, as if standing in the
  middle of the sphere. Check seams, zenith / nadir and the horizon without a VR headset.
  Works while playing and scrubbing, with exposure, OCIO, proxy and stereo eye selection.
  Also great for HDRI panoramas (.exr / .hdr) used to light a scene or as a rendered
  panoramic background – look around them and use exposure to see the bright sun and
  the dark parts.
- **Proxy 1/2, 1/4 and 1/8:** keeps downscaled frames in RAM, so long 8K sequences fit
  (1/8 of an 8K frame is about 1K – 64× less RAM).
- Pixel values under the cursor (true linear values).
- **Full when paused** (next to Proxy, off by default): plays at the proxy size and reads the frame again at
  full resolution as soon as you stop – smooth playback and full detail for checking (A and B in A|B compare;
  image sequences and videos).

### Playback and timeline

- Timeline with cache status: green frames are in RAM, yellow frames are loading.
- **Left-drag on the image scrubs** the sequence. Scrubbing is endless: the cursor wraps
  around at the window edge.
- **Shift while dragging on the timeline** snaps the playhead to the nearest In / Out, marker (and the end of a
  range marker), note, bad or missing frame, NaN / firefly frame, camera key or the first / last frame – as in
  editing programs; a small label says what it snapped to. Works on the 3D animation bar too.
- Playback forward and backward, with **Loop / Ping-Pong / Once** modes and adjustable FPS.
- **Stepped playback** (next to FPS): *On 2s* (every frame held for two – 24 fps gives 12 drawings a second),
  *On 3s*, *12 fps look* or *8 fps look* – the look of hand-drawn animation at the natural speed. The list turns
  orange while it is on; **Export** can bake it into the files (same length and frame numbers).
- **In / Out (I / O):** play only a part of a long sequence, e.g. frames 25–63; the rest stays
  loaded and can be reached on the timeline. Loop, Ping-Pong, Once, scrubbing on the image,
  sound and Export follow the range;
  Right-click **In** or **Out** clears just that one; **Alt+X** or **✕** plays the whole sequence again.
- **Timeline markers:** right-click the timeline (or Ctrl+M) to put a marker on a frame, with a
  name and colour; frame numbers, colours and names can each be shown or hidden. Alt+← / → jump
  between markers; double-click a marker to edit it. A marker can have a **length** (Length in its window,
  like After Effects): it is drawn as a thin bar above the timeline over all its frames – a shot, a take, a
  part to fix; overlapping ones go into thin lanes one above the other. Hover a bar for its frames and
  name; right-click it for *In / Out to this range*. The same in 3D for animations. Saved in session files; a
  newly opened sequence starts without markers.
- **Clean view (Tab):** only the picture – every bar, panel and the status line hidden, the keys and the
  mouse keep working; move the mouse to the bottom edge and the timeline comes up. Tab or Esc brings
  everything back (also the *Clean view* button in the top bar). The same in 3D.
- **View crop (Crop button, Shift+C):** draw a rectangle on the picture (or the 3D view) – outside it goes
  dark, its size in pixels is written above it; drag inside to move it, its sides or corners to resize;
  the arrow sets an aspect ratio (16:9, 2.39 : 1, the custom one …), how dark the outside is (slider), Copy and
  Clear. Shift+C or Esc when done –
  the crop stays (dashed); a click on Crop hides / shows it (kept while hidden). On pictures it sits on the picture (it follows zoom and pan). **Export** (pictures,
  sequences, videos – *Only the view crop*), **Save view** and **Record view** (3D) can keep only that part,
  and **Ctrl+Shift+C** copies the view (the crop, when there is one) to the clipboard.
- **Freeze (Shift+F):** the picture stays on the current frame while the timeline, playback
  and sound go on – also for videos. In A|B compare, **Freeze A** / **Freeze B** hold one side
  while the other keeps playing; a blue note in the corner shows what is frozen.
- **Sound waveform** under the timeline while a sound is attached (♪) or the video has one – lined up with
  the frames, follows the sound's start frame and the frame rate (S or ♪ ▸ Show waveform turns it off / on; Alt+S mutes).

### Checking renders

- **Missing and broken frames are flagged:** when a sequence opens, a red / orange bar at the
  bottom lists missing frame numbers, empty (0-byte) files, files much smaller than the rest
  (e.g. a render that stopped while writing) and frames that cannot be read. They are also
  marked on the timeline. Click the bar for the full list (Copy list) or **Check all frames**
  to read every file in the background and find frames that are cut off.
- **Right-click for sequence info:** format, resolution, bit depth, channels (with or
  without alpha), compression, number of frames and missing frames, duration, size on
  disk and metadata. Buttons copy the info or the file path, or show the file in Explorer.
  **Changes since opening** at the bottom lists what was changed since the sequence was opened:
  exposure, gamma, view / OCIO, frame rate, colour adjust, CDL / LUT, channel, layer, 360 view,
  proxy, In / Out (how many frames left out), sound file, offset, mute and volume, markers, overlays,
  guides, frozen frames, B and the compare mode. **Copy changes** puts the list on the clipboard.
- **NaN / fireflies** (top bar, Ctrl+Shift+N): looks through the whole sequence, In / Out or the frame
  on screen for NaN / Inf values, negative values and **fireflies** – single pixels far brighter than
  the pixels around them (how many times brighter, and how bright at least, can be set). A list of the
  frames that have them (click one to go there), magenta marks above the timeline and dots in the
  picture (magenta NaN / Inf, blue negative, yellow fireflies); Copy list, Clear marks.
- **Flicker** (top bar, Ctrl+Shift+G): a graph of the average brightness of every frame (and R / G / B
  if you like) for the whole sequence or In / Out, the whole frame or its centre. Frames that stand out
  from both neighbours are marked orange (flicker), lasting changes red (jumps), over a threshold you set;
  click or drag in the graph to go to a frame, `◀` / `▶` go from mark to mark, Copy as table for a
  spreadsheet. Frames are read at ¼ size, so it is quick.
- **Scopes** (top bar, Ctrl+Shift+S): histogram (R, G, B and brightness), waveform, RGB parade and
  vectorscope (75 % colour targets, skin tone line) of the frame as shown on screen – view transform,
  exposure, gamma and grade included – one at a time or all four; they follow the frame while you scrub
  or play. Log shows faint levels; below: how much is clipped white, pure black and above 1.0 in the file.
- **Metadata** (button; window: the arrow or Ctrl+Shift+M): every header field of the file – Unreal camera,
  sequence, map, frame time, compression … – searchable; *Compare all frames* marks the fields that change with
  their range; ticked fields are shown over the picture and follow the frame (Alt+M hides / shows them);
  Copy / Save as .txt or .csv (one row per frame).

### Review: notes, drawings, overlays, compare

- **Notes on frames** (Notes button: a click shows / hides them, Alt+N; the arrow: the Notes window; **N** writes one for the frame on screen): review comments with author (your own name, set in the Notes window) and time,
  kept in `<sequence>.notes.json` beside the frames so colleagues see them too. Yellow marks under the timeline
  (hover to read, click to go there, Alt+Shift+← / → between notes), a yellow note in the picture, a list with
  Done ticks, editing, Copy all and Save as .txt / .csv; shown in the contact sheet too.
- **Draw** (button; tools: the arrow or Shift+D): rectangles, ellipses, arrows and texts on the picture – move,
  resize, turn arrows by their ends, snap to guides, outline / fill colours, a text next to each shape; each shown on
  one frame, all frames or a range of frames. Alt+D hides / shows them; kept beside the sequence with the notes; Export and the contact sheet can write
  them on the frames.
- **Burn-in** (button next to Guides, Ctrl+Shift+B): frame number, timecode, file name, sequence name,
  date and your own text on the frames – bottom / top, left / centre / right, three sizes, with or without
  a dark plate (by default the frame number only). A click shows or hides it; the arrow next to the button
  opens its settings, every change shown over the picture at once (play the sequence to see the numbers run). While the button is coloured,
  Export writes it on the exported pictures or video (*As seen on screen*); Export shows the same switch.
- **Overlays (Ctrl+'):** centre cross, grid (rows × columns), rule of thirds, golden ratio,
  diagonals, safe areas (action / title %), aspect-ratio masks (2.39, 1.85, 16:9, 9:16 …).
  **Rulers** (Ctrl+R) in pixels, percent, UV, mm, cm or inches, with a movable 0, and **guides**
  dragged out of them – exact positions, steps, snapping to the centre or picture edges, colours.
  See [Overlays, rulers and guides](#overlays-rulers-and-guides).
- **Contact sheet** (Print ▸ Contact sheet…, Ctrl+Shift+K): the frames as small pictures in a grid, in one
  image – whole sequence or In / Out, a number of frames spread evenly, every n-th or every frame; columns,
  picture width, frame number / timecode / file name under each, a header with title and view settings.
  Looks as on screen; save as PNG / JPEG or copy it to paste into a mail or chat.
- **A|B compare:** two sequences side by side, with a wipe, as a difference, or flipping between them – see
  [A|B compare](#ab-compare).

### Colour

- **Colour adjust (Compose ▸ Look, Ctrl+G):** temperature, tint, contrast, saturation, lift / gamma / gain, sepia – on
  screen, in exports, and as a LUT or CDL; plus a Colour tab for the base and for every layer. See
  [Colour adjust (Look)](#colour-adjust-look).
- **View transforms and OCIO** – see [View transforms](#view-transforms-colour).

### Export, print and video

- **Export (Ctrl+E):** save the current frame, a frame range, the whole sequence or all
  images of the folder as PNG, JPEG, TIFF, OpenEXR, TGA, DPX or BMP. Colours either as seen
  on screen (view transform / OCIO, exposure, gamma, channel) or as raw values; optional
  alpha, 1/2, 1/4 or 1/8 size (optionally marked in the name: `shot_half.0001.png` or
  `shot_1024x1024.0001.png`), one stereo eye. For multilayer EXRs export the current layer
  or every layer into its own file (e.g. `shot.1001_Depth.exr`). Runs in the background
  with a progress window, and never overwrites the source images. A **Will be written as**
  box at the bottom lists exactly what you get: file names, folder, format and bit depth,
  channels (RGB / RGBA and the kind of alpha), pixel size, compression and colour handling –
  for videos also codec, encoder (GPU / CPU), length, quality, 360° metadata and sound.
- **Animated GIF / WebP** (Export ▸ Format): the range as one animation – width, every n-th frame, frame rate,
  loop; GIF with one shared palette and optional dithering, WebP High / Good / Small / Lossless.
- **Print and PDF (Ctrl+P):** print the current frame (as seen on screen) or the 3D view on an
  A4 page, or save it as a PDF. The page orientation follows the image; file name, frame and
  date are printed below it.
- **Trim to In / Out** (Ctrl+Alt+T or right-click on the timeline): copy the In / Out frames to a folder (as
  they are or numbered anew), or move the other frames into `_trimmed` (Restore puts them back); for videos a
  fast (no re-encoding) or frame-exact cut saved as a new file.

### Textures and files

- **Tileable textures (Tile…, Ctrl+T):** see a picture – or any texture of a 3D model – repeated
  2×2 / 3×3, offset it by half, make it seamless or split a packed map (ORM …) into channels;
  saved as a new file.
  See [Tileable textures](#tileable-textures).
- **Normal maps – Flip green** (Maps ▸ Flip green, Ctrl+Alt+G): OpenGL (+Y: Blender, Substance, Unity) ↔
  DirectX (−Y: Unreal, 3ds Max). Export writes the flipped map and can swap _GL / _DX in the names – a quick
  converter for single textures or whole folders. A note in the corner tells which way the name says it points.
- **Rename files (F2):** rename all frames of a sequence or one file – new name, find / replace,
  text before / after, separator, case, and frame numbers (keep, shift to e.g. 1001, or renumber
  with a step; number of digits). Preview of every new name, clash check, renamed copies to
  another folder, Undo; the attached sound, remembered look, Open Recent and session files follow.
  See [Renaming files](#renaming-files).
- **Channel-packed maps:** view, extract and pack ORM / ARM / RMA / MRA / Unity Mask Map textures – see
  [Channel-packed maps](#channel-packed-maps-orm-and-others).
- **Sessions:** each sequence remembers its look; a whole review can be saved as an `.exrv` file – see
  [Remembered looks and session files](#remembered-looks-and-session-files).

### Controls (sequences and images)

| Input | Action |
|---|---|
| Left-drag on image | Scrub through frames |
| Middle-drag / Alt + left-drag | Pan |
| Mouse wheel | Zoom around the cursor |
| Double-click / F | Fit to window |
| 1 / 2 | 100% / 200% |
| Space | Play / pause |
| Shift + Space | Play backwards |
| ← / → or , / . | Previous / next frame |
| Home / End | First / last frame – to In / Out when set (press again for the first / last frame) |
| + / − / 0 | Exposure +0.5 / −0.5 / reset |
| Ctrl+T | Tileable texture: repeat preview, offset, make seamless |
| R G B A L | Show one channel (press again, or C, to go back to RGB) |
| T | Checker (alpha as transparency) |
| PageUp / PageDown | Previous / next layer (AOV) |
| P | 360° view on / off |
| Q | A\|B compare: flip between A and B |
| Shift+Q | A\|B compare: next mode (wipe → side by side → difference) |
| Ctrl+Shift+O | Open B (second sequence to compare) |
| Shift+N | A\|B compare: show / hide the A and B names |
| Ctrl+G | Colour adjust (Compose ▸ Look) on / off |
| M | Sound on / off |
| Shift + ↑ / ↓ | Volume up / down (5 % steps; also the mouse wheel over the ♪ button) |
| Ctrl+S | Save session (.exrv) |
| Right-click on image | Sequence info |
| F1 | About (version) |
| Ctrl + O | Open |
| Ctrl + E | Export images |
| F2 | Rename files (sequence or current file) |
| Shift + F | Freeze the picture (A) on the current frame |
| I / O | Set In / Out – play only part of the sequence (Alt+I / Alt+O work too; in 3D: Alt+I / Alt+O, O is the Outliner) |
| Ctrl + Alt + O | Replace A – other files, same look |
| Ctrl + M | Add / edit a marker at the current frame |
| Alt + ← / Alt + → | Previous / next marker |
| Ctrl + ' | Overlays on / off |
| Tab | Clean view: only the picture / 3D view (Tab or Esc: back) |
| Shift + C | Draw / change the view crop |
| Ctrl + Shift + C | Copy the view (or the crop) to the clipboard |
| Ctrl + R | Rulers |
| Ctrl + ; | Show / hide guides |
| Guides button | Coloured while guides are shown; a click hides / shows them (no guides yet: shows the rulers); its arrow: rulers, lock, colour, new guide, clear |
| Ctrl + L | Lock / unlock guides |
| Right-click a ruler | Ruler units, DPI, guide colour, reset the 0 |
| Drag from the ruler corner | Move the rulers' 0 (double-click the corner resets it) |
| Shift + I / Shift + O | Go to In / Out |
| Alt + X | Clear In / Out |
| Ctrl + Shift + F | Freeze B (in A/B compare) |
| Ctrl + P | Print (the PDF… button saves a PDF) |
| Ctrl + Shift + N / G / S | NaN / fireflies, Flicker, Scopes |
| Ctrl + Shift + M | Metadata window |
| Ctrl + Shift + B | Burn-in on / off (its arrow: settings) |
| Ctrl + Shift + K | Contact sheet |
| Ctrl + Alt + T | Trim to In / Out |
| Ctrl + Shift + U | Performance panel (📊 in the status bar) |
| Ctrl + Alt + / | Purge memory: empty the frame caches |

### 360° view

Turn it on with the **360°** button or **P**. Left-drag still scrubs frames, as in the normal
view.

| Input | Action |
|---|---|
| Middle-drag / Alt + left-drag | Look around |
| Mouse wheel | Field of view (FOV) |
| Double-click / F | Reset the view (straight ahead, FOV 90°) |
| 1 | FOV where one image pixel = one screen pixel in the middle of the view |

For top/bottom or side-by-side stereo renders, choose one eye in **Stereo** first.

![Looking around a 360° equirectangular render](docs/screenshots/EXRView5.gif)

### Tips for large (8K / 360 stereo) sequences

- One 8192×8192 RGBA half-float frame uses about **512 MB of RAM**. With a 40 GB cache,
  about 80 such frames fit.
- **Proxy 1/2** uses 4× less RAM, **Proxy 1/4** uses 16× less and **Proxy 1/8** uses 64×
  less (an 8K frame becomes about 1K – 8 MB). This is usually enough for review.
- **Full when paused** (next to Proxy, off by default): play at the proxy size, and when you stop or rest on
  a frame it is read again at full resolution – smooth playback and full detail for checking.
- Compression affects playback speed. Uncompressed and ZIP (1 scanline) EXRs decode
  fastest. PIZ and DWAA files are smaller on disk but need more CPU to decode.
- The status bar shows the average read time per frame. Use it to compare compression
  settings or disks.
- **Multilayer EXRs:** in a multi-part EXR, only the selected layer is read, so it loads
  as fast as a single-layer file. In a single-part multilayer EXR, the whole file has to be
  decompressed even to show one layer, so it loads more slowly. For the fastest review,
  write AOVs as separate sequences or as multi-part EXRs.
- Depth layers usually hold values far above 1. Lower the exposure to see detail.
- **RAM cache**, **Threads** and the default **Frame rate** (30 fps; every image sequence opens
  at it, videos use their own) are in **Settings** (right end of the second toolbar).
  Raising **Threads** helps on fast NVMe drives. On slow HDDs or network drives, fewer
  threads can be better.

### Remembered looks and session files

**Every sequence remembers its look.** When you change the grade, exposure, gamma, view /
OCIO or FPS of a sequence, EXR View keeps that for it; the next time you open the sequence
(from any of its frames) it looks the same again. A sequence you have not changed opens
neutral: no grade, exposure 0, gamma 1 (the view stays as it is). The attached sound is
remembered the same way.

**Session files** keep a whole review in one small file: **Open… ▾ → Save session…**
(Ctrl+S) writes a `.exrv` file with A and B, the frame you are on, compare mode, wipe line,
B colour, grade, exposure, gamma, view / OCIO, channel, checker, 360° view, stereo eye,
proxy, loop mode, In / Out, Freeze (A and B), FPS and the attached sound. **Open session…**, a double-click on the file
(after `register_exr.bat`), dropping it on the window or **Open Recent** brings it all back.
For a **3D model** the session keeps the model, the camera (angle, distance and centre, so it
opens from the same view), Z-up, display mode, texture map, textures, grid, axes and units.
The paths are stored absolute and relative to the session file, so a session next to the
renders still works when the whole folder is moved or opened from another computer
(e.g. a shared network drive).

**Sessions of a sequence.** Opening just the sequence brings back its colours (above), not the
rest of a session (B, In / Out, markers …). When session files for it exist next to it (or one
folder up), a **Sessions (n)** button appears at the bottom right – and in **Open… ▾ → Sessions of
this sequence** – listing them newest first; one click opens the whole session. Run
`register_exr.bat` once more so `.exrlook` files get the EXR View icon too.

**Carrying a look to other files.** Everything you set up – colour (grade, LUT / CDL, exposure,
gamma, view / OCIO, channel), overlays and guides, In / Out, markers, sound, frame rate, loop
mode and the B side – can be moved to a new render, a video or an image:

- **Open… ▾ → Replace A with…** (Ctrl+Alt+O, or drag files in with **Alt** held) opens other
  files in place of A and keeps all of it.
- **Open… ▾ → Save look…** writes it without the files as a small `.exrlook` file;
  **Apply look…** (or dropping the `.exrlook` on the window) puts it on whatever is open.
  A session file can be applied as a look too.

The look is fitted to the new files: guides are scaled when the size differs (the middle stays
the middle), In / Out and markers keep their frame numbers – or move along when the new files
are numbered differently (1–40 → 101–130) – and anything that does not fit (e.g. In / Out on a
single image) is left out. The status bar lists what was changed.

### Sound

The **♪** button next to FPS:

- **Videos** play with their own sound (when the FPS field is the video's own frame rate).
- **Image sequences:** **Attach sound file…** (WAV, MP3, AAC, FLAC, OGG … or the sound of a
  video file) plays it with the sequence – e.g. music or dialogue with a render. By default
  the sound starts at the first frame; **Sound starts at frame…** moves it. The file is
  remembered for that sequence; **Remove attached sound** forgets it.
- **M** or **Sound on** mutes / unmutes; the menu also has a volume slider.
- Sound plays when playing forwards. While playing with sound, the picture follows the sound,
  so they stay in sync (a frame that is not loaded yet pauses both for a moment).
  Scrubbing, stepping, playing backwards and the backward half of Ping-Pong are silent.
- **Export to MP4 / MOV** includes the sound (*Include sound* in the export window),
  cut to the exported frame range: AAC in MP4, uncompressed PCM in ProRes MOV.

### Video: open and export

**Open:** MP4, MOV, MKV, AVI, WebM, MXF and other common video files open like a sequence
(frames numbered from 0). The frame rate is taken from the file. Everything else works as
with images: scrubbing, Ping-Pong, 360° view, A|B compare (e.g. a render against an
animatic or a client version), Grade, Export. Video is shown as it is
decoded (8-bit, display-ready), like PNG / JPG.

**Export** (Ctrl+E) → Format **MP4 – H.264**, **MP4 – H.265 (HEVC)** or **MOV – ProRes 422 HQ**:

- One video file from the current frame range, with the colours as seen on screen
  (view, OCIO, exposure, Grade). The original files are not changed.
- **Quality:** High / Good / Small file. **Frame rate:** taken from the player.
- **Use the NVIDIA GPU (NVENC)** – much faster on an NVIDIA card. H.264 on the GPU works up
  to 4096 px wide; wider videos (6K, 8K) use the CPU, or choose H.265, which the GPU can do
  up to 8K. Without an NVIDIA GPU the CPU encoders are used automatically.
- **360° video** adds the equirectangular metadata (mono, stereo top / bottom or left / right),
  so YouTube and VR players show it as a panorama.
- ProRes is for editing (After Effects, Premiere, Resolve): 10-bit 4:2:2, large files.
- **Sound level** next to *Include sound*: how loud the sound is in the video (100 % = as in the sound file); **as heard** takes the playback volume. The playback volume alone does not change the video.
- The video is written with ffmpeg from the `imageio-ffmpeg` package that `install.bat`
  installs. If you update from an older version, run `install.bat` once.

Exporting **from** a video to images (PNG, EXR …) works too: one file per frame,
`clip_00010.png` and so on.

### Colour adjust (Look)

There is no separate Grade button any more: all colour work is in **Compose**. The top row of its list,
**Look**, is the colour over the whole picture (the old Grade): **Temperature**, **Tint**, **Contrast**
(around 18 % grey), **Saturation**, **Lift** (darks), **Gamma** (mid-tones), **Gain** (highlights) and
**Sepia** (brown-toned black and white). Click a name to reset it. Sepia goes into .cube files but not into CDL.
The **Base** row has its own **Colour** tab (the open sequence alone, before the layers), and every layer has one too.

- The Look works on the linear image, after the layers and exposure and before the view transform (sRGB, OCIO …).
- **Ctrl+G**, the tick of the Look row or **Look on** switches it off and on, to compare before and after.
  The Compose button is coloured while a Look, a base colour or layers change the picture.
- With A|B compare, **Also on B** (or **Look on B** in the B bar) decides whether B gets the same Look
  (untick it to compare a graded A with the original B).
- **Export**, **Print** and **PDF** use it when colours are "as seen". Source files are never changed.
- **Open .cube… / .cdl…** apply a LUT or an ASC CDL from a colourist.
- **Save .cube…** writes a 3D LUT for sRGB footage (PNG, JPG, video) – in After Effects:
  *Effect → Utility → Apply Color LUT*.
- **Save .cdl…** writes an ASC CDL (slope, offset, power, saturation) for scene-linear
  footage – DaVinci Resolve, Nuke, OCIO. Contrast is folded into the CDL exactly.

### A|B compare

![A|B wipe compare of a 360° render and its sketch, with rulers, guides, timeline markers and sound](docs/screenshots/EXRView_05.jpg)

Compare two renders, e.g. `shot_v03` and `shot_v04`, frame by frame:

1. Open the first sequence as usual – this is **A**.
2. **Compare → Open B…** (or drop a file with **Ctrl** held) opens the second one – **B**.
3. A third toolbar row for B appears (it is hidden again when B is closed). It holds all
   compare controls: B's name, the modes, the wipe line presets, the difference strength,
   **B colour**, **Look on B**, **Names**, **Swap A ↔ B** and **Close B**.
   The same is in the **Compare** menu. The modes:
   - **Wipe** – A on one side of a line, B on the other. Drag the dot to move the line
     (hold **Shift** to make it stick to the nearest guide), the ring to turn it to any angle (hold **Shift** for 15° steps); double-click a handle
     to reset. **Wipe line** in the menu sets it vertical, horizontal or diagonal.
   - **Side by side** – both images next to each other.
   - **Difference** – only what changed: |A − B|, black where the two are equal.
     **Difference strength** (×4, ×16, ×64) makes small changes (noise, flicker) visible.
   - **Show A / Show B** – one image at a time; **Q** flips between them.

B can also be a single still image (e.g. a reference frame or a concept painting): it stays
on every frame of A. If A is the still image and B the sequence, they are swapped so that
the sequence drives the timeline.

**Freeze A** / **Freeze B** in the B row hold one side on its current frame while the other
keeps playing and scrubbing (e.g. compare every frame of a new render with one frame of
the old one). **Shift+F** freezes A, **Ctrl+Shift+F** freezes B.

A numbered file (`photo_01.jpg` next to `photo_02.jpg` …) opens as a sequence. To compare
with just one of them, go to it and press **Freeze B**, or use
**Compare → Open one image as B…** to open only that file.

If B was made differently from A – e.g. A is a linear EXR and B a PNG or JPG that is already
display-ready, or A is ACEScg and B sRGB – set **Compare → B colour**: *Linear (raw)* for a
display-ready image, another view transform, or (with View = OCIO) B's own OCIO input space.
Display and view stay the same for both, so they are shown alike; B's name shows the setting.
Right-click on A or B shows that image's info.

Both play and scrub together; B follows A by frame number (or by position when the
numbers differ). Missing or broken frames of B are listed in the warning bar and marked on
the timeline; where B has no frame, its side stays empty with a red note. With both, playback waits until both frames are loaded, and the RAM cache
is shared half and half. Exposure, view, channel and stereo settings apply to both.
Everything works in the 360° view too. The status bar shows which image (A or B) the pixel
values come from. The A / B names sit in the corners, away from the middle of the frame;
**Show A / B names** (Shift+N) hides them. **Swap A ↔ B** swaps the sides on screen.
**Make B the main sequence** (Compare menu) makes B drive the timeline instead: its frame
numbers, length and checks. **Close B** stops comparing.

**Export the compare:** with B open, **Export** has *Compare – the A|B compare as shown*: what the view shows –
the wipe with its line where it is (and its angle), side by side (a picture twice as wide) or the difference (with
its strength) – with the A / B names, into pictures or a video, with the burn-in and sound as usual. The names keep
off the edge the burn-in is on. **A / B names at the bottom** (Compare menu) moves the names to the bottom corners,
e.g. when the pictures have their own burn-in at the top.

### Compose – layers over a sequence

**Compose** in the toolbar puts other sequences, videos or pictures over the open one – the **base**,
which gives the canvas (size, frame count, frame rate). Not a compositor, a quick stack: a character
over a background plate, AOV passes split into separate sequences put back together (beauty + emission
with **Add**, × ambient occlusion with **Multiply**), a logo or a watermark on a video.

- **Add layer…** (or drop files on the window): a sequence (one frame of it is enough), a video or a
  picture – it goes on top. A single picture shows from its Offset to the end, or for **Length** frames
  (*End here* ends it at the current frame); one smaller than the canvas keeps its own size, centred.
- Per layer: visible (the tick), **Blend** – 28 modes grouped like After Effects: Normal; Darken,
  Multiply, Color Burn, Linear Burn, Darker Color; Add, Lighten, Screen, Color Dodge, Lighter Color;
  Overlay, Soft Light, Hard Light, Linear Light, Vivid Light, Pin Light, Hard Mix; Difference, Exclusion,
  Subtract, Divide; Hue, Saturation, Color, Luminosity; Stencil Alpha, Silhouette Alpha (hover a mode for
  what it does) – **Opacity**, **Offset** in
  frames (*Start here* starts it at the current frame), **After the end** Once / Loop / Ping-Pong / Hold
  the last frame, **Before the start** not there / Hold the first frame,
  **Freeze** on one frame (*Freeze here*), **Fade** In / Out in frames, **Alpha** Auto / Straight / Ignore, **Size** Fit / Center / Stretch, **Position** X / Y
  and **Scale** – or **✥ Move on the view**: drag the selected layer on the picture (Shift: one axis), its
  outline shows where it is – **Solo**; drag a row up or down (or ▲ ▼) to change the order; *Compose* off shows only the base.
- **Text** (any Windows font, letter spacing, outline, shadow, box; still, *Roll up* credits or a *Crawl* line –
  *takes … s* sets its speed; *✥ Move on the view* is on the Text tab too),
  **Subtitles…** from an .srt file, and **Adjust** – an adjustment layer for everything below it (exposure,
  gamma, contrast, saturation, hue, temperature, tint, sepia). Every layer – and the **Base** – also has its
  own **Colour** tab with the same controls for it alone; the small colour wheel after its name switches that
  colour off and on (before / after), like the locks in the 3D Outliner. The top row, **Look**, is the colour over the whole
  picture with LUT / CDL (the old Grade) – see [Colour adjust (Look)](#colour-adjust-look).
- **Start** and **End** columns in the list: double-click and type the frame (*From In / Out* takes the
  timeline's In and Out). *Move on the view* snaps to the edges, the middle, guides and the grid.
- Put together in **linear light** like Nuke: pictures and videos in display colour (PNG, JPEG, MP4 …)
  are made linear first and the result goes back to the base's encoding – the View settings stay right.
- Composed **on the graphics card**: every layer loads into its own cache (like the base), and blend,
  opacity, order, size or solo changes show at once – nothing is loaded again. Playback runs as fast
  as the slowest layer loads (Proxy ½ helps with big frames); with *Full when paused* the layers come at
  full resolution too. The pixel readout shows the base's values.
- **Export** composes the frames on the CPU (same maths) and writes them – EXR, PNG, ProRes 4444 with
  alpha, MP4.
- **Memory:** the RAM cache is shared equally by the base and every layer; on the graphics card only one
  frame per layer is held, whatever the length (about 150 MB for 6K, 16 MB for Full HD). When the graphics
  memory is short the layers are shown at ½, ¼ … by themselves (Export stays full size); if the card still
  refuses (out of memory, a very old driver) Compose moves to the CPU by itself. **Guide** in the Compose
  window explains RAM, VRAM, disk speed and what to do when it does not play smoothly.
- **Save…** writes a small **.exrlayers** file; open it like a sequence (Open…, drag and drop) and the
  base and all layers come back with their settings.
- **To AE…** writes an **After Effects script (.jsx)**. In After Effects: *File ▸ Scripts ▸ Run Script File…* –
  it imports the base and the layer files from where they are and builds the same comp (size, frame rate,
  length): the order, blend modes, opacity, fades, Start / End, position and scale; Offset, Loop / Ping-Pong /
  Hold, Before the start and Freeze as Time Remap expressions (frame-exact); Text and Subtitles as AE text layers
  (font, size, colour, tracking, outline, drop shadow, roll / crawl); adjustment layers and the Colour tabs as
  Exposure, Hue/Saturation and Brightness & Contrast effects. The project is set to 32 bit with *Blend Colors
  Using 1.0 Gamma*, like Compose. Not carried over (it says which): temperature, tint, sepia, the text box and the
  Look – for the Look, save a .cube and use *Apply Color LUT* on an adjustment layer.

### Overlays, rulers and guides

Click **Overlays** (Ctrl+') to show the overlays; the arrow next to it picks which:

- **Centre cross**, **Grid** (rows and columns of your choice), **Rule of thirds**,
  **Golden ratio**, **Diagonals**.
- **Safe areas** – action safe (93 %) and title safe (90 %, dashed); both adjustable.
- **Aspect ratio mask** – darkens what is outside 2.39 : 1, 2.35, 2 : 1, 1.85, 16 : 9, 4 : 3,
  1 : 1, 4 : 5, 9 : 16 or your own ratio (letterbox / pillarbox), with adjustable darkness.
- **Overlay settings…** has all of them in one window, plus colour and opacity.

**Rulers** (Ctrl+R) show the image along the top and left edge, with the image edges and
the mouse position marked – in **pixels**, **percent**, **UV 0–1** or **millimetres / centimetres /
inches** (right-click a ruler, or Overlays ▸ Ruler units). Drag from the ruler corner to move the rulers' 0 anywhere (measure both ways from it); Shift / Ctrl+Shift / Ctrl step it by 10 / 100 / 0.1 units, like the guides, Alt puts it exactly in the image centre and Ctrl+Alt on the nearest picture edges; double-click the corner to reset it. The physical units use the print resolution stored in the file (PNG,
TIFF, JPEG …), or the DPI set in the Overlays window when the file has none (e.g. EXR renders) – handy
for checking images made for print. Guide positions, the exact-position window and the Shift / Ctrl
steps use the same units. **Guides:** drag from the top ruler for a horizontal guide or from
the left ruler for a vertical one; the position is shown while dragging – whole pixels, or hold
**Shift** for steps of 10 px, **Ctrl + Shift** for 100 px and **Ctrl** for 0.1 px. A guide already placed is
dragged by its line (the cursor changes over it); with **Ctrl** or **Shift** held the nearest guide is
grabbed from further away (about 40 px), so frames are not scrubbed by mistake. Drag a guide to move it, **double-click** it to type the exact position
(or press *Centre*), drag it onto either ruler or **right-click** it to delete. Guides belong to the open
sequence: a newly opened one starts without them; Save session and look files keep them. **New guide…**
adds one by numbers, Alt while dragging puts a guide exactly in the image centre, **Ctrl+Alt** snaps it to the nearest edge in the picture (a shape's outline, also in the alpha), **Lock guides** (Ctrl+L) keeps them from moving, Ctrl+; hides / shows them. **Guide colour** (Overlays menu, the Overlays window or right-click) sets their colour.
In side by side the overlays and vertical guides are shown on both images; in the 360° view
only the centre cross (of the view) is shown. Overlays, rulers and guides are remembered and
saved in session files, but never exported or printed.

### Tileable textures

**Tile…** in the top bar (Ctrl+T) opens the picture you are viewing – in 3D mode any texture of the
model (pick it in the *Texture* list; the one shown behind the UV map is chosen first) – repeated:

- **Repeat** 1×1 … 4×4, with dashed **tile borders** – seams and repeating patterns show at once.
  Wheel zooms (the repeat continues past the window), drag pans, double-click fits.
- **Offset by half** moves the texture by half its width and height, so the edges meet in the
  middle. Save it and fix the cross in the middle – e.g. with inpaint in ComfyUI or a clone brush.
- **Make seamless** blends the edges with the texture shifted by half; **Blend** sets how far in
  from the edges (5–50 %). Good for noisy textures – sand, concrete, grass, fabric. Clear details
  near the edges can show twice, and uneven lighting still repeats.

- **Channel** shows one channel as a grey texture. Channel-packed maps get their meaning – ORM, ARM,
  RMA … by the file name (or the layout chosen in *Maps*), and a glTF *Roughness / Metallic* map as
  R Occlusion, G Roughness, B Metallic; the first channel with content is picked.
- **Save channels separately…** splits the map into grey textures, e.g. `T_Rock_ORM.png` →
  `T_Rock_Roughness.png`, `T_Rock_Metallic.png` (`T_Rock_AO.png`); a channel holding one flat value
  is skipped. Offset / Make seamless are applied to each.

**Save…** writes the result (the whole texture, or the chosen channel as grey) at full resolution as a new file (never over the source): the same
format and bit depth by default (EXR stays half / float, 16-bit PNG / TIFF stay 16-bit), or PNG,
TIFF, JPEG, EXR, TGA. The preview uses a copy of at most 1024 px.

### Renaming files

**Rename…** in the toolbar (or **Open… ▾ → Rename files…**, F2) renames all frames of the open sequence, or only the current
file (also a video):

- **Name** – the part before the frame number (`shot.0001.exr` → `forest.0001.exr`).
- **Find / replace** (optionally *Match case*), **Add before** / **after** (e.g. `_v02`).
- **Separator** between name and number (`.` `_` `-` or none) and **Case** (lower / UPPER).
- **Frame numbers:** keep them; **shift** so the first frame gets a new number (e.g. 1001,
  gaps stay); or **renumber** in order with a step (gaps are closed); **Digits** sets the
  padding (`0001` / `001` …).
- The list shows every old and new name before anything happens; clashes with other
  files or with each other are shown in red and block the rename.
- **Write renamed copies to** a folder instead, leaving the originals untouched.
- The attached sound (kept in sync when the numbers move), the remembered look,
  Open Recent and session files (`.exrv`) next to the files follow the new names.
- **Open… ▾ → Undo rename** gives the last renamed files their old names back
  (also after restarting EXR View).

### Channel-packed maps (ORM and others)

Game engines store several greyscale maps in the channels of one texture, e.g. Unreal's
**ORM**: R = Ambient Occlusion, G = Roughness, B = Metallic. The **Maps** button handles them:

- **Show channels as:** the R / G / B / A buttons get the map names (R AO, G Rough, B Metal),
  and the status bar shows the values under the cursor with those names. The maps are shown
  as raw values. A file whose name ends in `_ORM`, `_ARM`, `_RMA`, `_MRA` or `_MaskMap`
  is recognised automatically.
- **Extract channels…** saves each channel as a greyscale PNG next to the file:
  `T_Rock_ORM.png` → `T_Rock_AO.png`, `T_Rock_Roughness.png`, `T_Rock_Metallic.png`.
  It can also do this for all packed files of the same kind in the folder.
- **Pack channels…** builds one packed texture from separate maps. **Find maps…** fills in
  the whole set from any one of its maps. For each channel you can choose the source channel,
  **Invert** it (Gloss / Smoothness → Roughness) or use a fixed value when the map is missing.
  Maps of different sizes are scaled to the largest one. The **Will be written as** box shows
  the file name, bit depth, RGB / RGBA, the size and which map goes into which channel.
  Extract channels and Pack folder show the size and bit depth of what they write, too.
- **Size** in Extract channels, Pack channels and Pack folder writes the textures at full
  resolution, 1/2, 1/4 or 1/8 (averaged down, like a mip level). **Add to name** marks the size
  in the file name – a size word (`T_Rock_half_ORM.png`) or the resolution
  (`T_Rock_1024x1024_ORM.png`); the map name stays at the end, so the file is still recognised.
- **Pack folder…** packs every texture set in a folder (optionally with subfolders), found by
  file names such as `T_Rock_AO.png`, `T_Rock_Roughness.png`, `T_Rock_Metallic.png`.
  If only a Gloss / Smoothness map exists, it is inverted into Roughness automatically
  (and the other way round for Unity's Smoothness).

| Layout | R | G | B | A |
|---|---|---|---|---|
| ORM (Unreal / glTF), ARM | AO | Roughness | Metallic | – |
| RMA | Roughness | Metallic | AO | – |
| MRA | Metallic | Roughness | AO | – |
| Unity Mask Map | Metallic | AO | Detail mask | Smoothness |

Your own layouts can be added with **Show channels as → Edit custom layouts…**.
Results are PNG (8 or 16-bit). Alpha is kept as data, never premultiplied.
In Unreal, untick **sRGB** on a packed texture and set **Compression** to **Masks**.

**In the 3D viewer** the Maps button stays: *Extract channels…* asks for a texture (starting in
the model's folder), *Pack channels* and *Pack folder* start next to the model, and
**Save model textures…** writes every texture of the model as a PNG – also those packed
inside a GLB or FBX. A glTF metallic-roughness map is saved as `_ORM` (R = AO, G = Roughness,
B = Metallic), so *Extract channels* splits it right away.

### View transforms (colour)

- **Linear (raw):** no transform.
- **sRGB, Rec.709, Gamma 2.2:** standard display curves.
- **OCIO:** choose the input colour space, display and view. Unreal Engine renders are
  usually *Linear Rec.709 (sRGB)*. The built-in config includes ACES 2.0 and
  Un-tone-mapped views. Use **Config…** to load your own `.ocio` file.

## 3D models

> **What the 3D mode is – and is not.** EXR View looks at 3D models and helps get them ready: it checks them,
> fixes the common problems, makes UVs and LODs, bakes textures, puts simple stand-ins or a second model in
> the scene and exports the result. It is **not a full 3D program** and does not try to be one – there is no
> modelling, sculpting, rigging or animating, and the tools that change a model are deliberately simple. For
> real work on a model use 3ds Max, Blender, Maya or your engine; EXR View is for the quick look before and
> after.

Open or drag in a model file. The image tools are hidden while a model is shown (an animated model gets
its own animation bar and timeline); opening an image sequence switches back.

![Quick look at a 3D model](docs/screenshots/EXRView7.gif)

At a glance:

- **Formats:** OBJ, FBX, GLB / glTF, USD / USDA / USDC / USDZ, STL, PLY, DAE and 3DS – opened the same way as
  an image.
- **Viewing:** shaded, wire, X-Ray, normals and bounding box (with sizes); **PBR** with all maps lit by an HDRI
  and a ground shadow; one map at a time, a UV checker or any picture; grid, axes, units; normals worked out by
  angle for files that have none. PBR has no ray tracing – it is a fast look, not a final renderer.
- **Animated models:** skinned characters and moving objects play, with takes, speed, stepped playback, root
  motion / in place, bones, a sound track, a timeline with In / Out and markers, Freeze pose, and recording
  to video.
- **Scenes:** **Merge** a second model (still or animated – two characters talking, face to face), **simple
  meshes** (box, plane, sphere, cylinder, cone, capsule) as quick stand-ins, camera views on Ctrl+0 … 9.
- **Objects:** Outliner, selecting, hiding, locks, move / rotate / scale gizmo with snapping, pivots (27 box
  points or by hand), Drop to origin, measuring lengths and areas.
- **Checking:** Check model (open edges, flipped faces, UV problems …) with simple fixes, an Unreal budget,
  the UV map with texel density, UDIMs and UV sets.
- **Retopology:** **Retopo** – a light quad or triangle mesh over a heavy AI model or scan, with new UVs and
  the original's look baked on, in one click.
- **UVs and textures:** **Auto UV** (unwrap), **Bake** (textures to the new UVs), a texture finder, tileable
  textures.
- **Game-ready assets:** LODs, Unreal collision, export to FBX (also animated), OBJ, GLB / glTF (also animated)
  and USD, converting whole folders.
- **Pictures of the model:** Save view, asset previews, turntables, Record view, print and PDF.

### Controls (3D)

| Input | Action |
|---|---|
| Left-drag | Orbit |
| Middle-drag / Alt + left-drag / Shift + left-drag | Pan |
| Mouse wheel | Zoom |
| Double-click / F | Frame the model (all that is shown) |
| Ctrl + F | Frame the selected objects (the camera keeps its angle) |
| Alt + 1 … 7 | Front, Back, Left, Right, Top, Bottom, Isometric view (orthographic; turning the view goes back to perspective) |
| Alt + 0 | Perspective / orthographic |
| Ctrl + K | Key the camera at this frame (camera animation) |
| Ctrl + Alt + K | Delete the camera key at this frame |
| Ctrl + Shift + V | Camera window: turn, tilt, distance, target as numbers |
| Ctrl + drag / wheel | Fine camera moves (5× slower) |
| Shift + wheel | The lens (zoom): focal length / field of view, the camera stays |
| Alt + click | That point of the model becomes the camera's target |
| Alt + L | Lock camera: the mouse, F, camera views and the preset views leave the view alone (CAMERA LOCKED in the corner) |
| Q / W / E / R | Select / Move / Rotate / Scale (gizmo in the view) |
| K | Measure lengths and areas; again: hide / show (Enter / Esc ends, Backspace takes a point back, Ctrl+C copies as text) |
| D | Display mode: Shaded, Shaded + Wire, Wireframe, Normals, X-Ray (see-through faces with the model's edges), Bounding box, Shaded + Bounding box (with the size along X / Y / Z in the units in use) |
| Shift + D | 3D: the display modes backwards (e.g. back from Shaded + Wire to Shaded); pictures: Draw tools |
| Space | Animated models (characters with a skeleton, moving parts): play / pause the animation – the animation bar under the 3D view |
| L | PBR on / off: all texture maps at once, lit by an HDRI (PBR button; its arrow: settings, HDRI, ground, normal map OpenGL / DirectX) |
| Shift + L | The HDRI behind the model on / off (PBR) |
| Ctrl + 0 … 9 | Keep the camera view (per model file, as in Unreal) |
| 0 … 9 | Back to a kept camera view (also on the numpad) |
| Ctrl + Shift + I | Merge another model into the open one |
| Shift + A | Add a simple mesh (box; the Model menu has the others) |
| Delete | Delete the selected simple meshes or merged models |
| Double-click a simple mesh | Its sizes |
| F2 | 3D: rename the selected object (also right-click ▸ Rename… in the Outliner) – its own node in an animated file and the materials only it uses are renamed too, so exports carry the new name |
| Alt+R | 3D: Retopo result ↔ original (quick comparison) |
| Right-click the timeline | *Timeline in seconds*: marks every 10 s and minutes instead of every 10 / 100 frames |
| Shift + right-drag | Turn the HDRI around the model (PBR) |
| T / G | Textures / grid on or off. The grid lies at the world's 0 (Y = 0, with the axes) – Ctrl+B puts the model on it; the arrow of the Grid button switches it to *under the model*; the arrow also sets the **grid colour** and strength |
| Colour (button) | The model's colour where no texture is shown: material colour, greys, clay, blue-grey or any other |
| Texture list (next to Textures, PBR off) | Show the model with another of its maps: Base colour, Normal, Roughness / Metallic, Occlusion, Emissive ... The glTF Roughness / Metallic map can also be shown one channel at a time: Roughness (G), Metallic (B) |
| X | Coloured X / Y / Z world axes at 0, 0, 0 on or off (labelled *World 0, 0, 0*; the pivot has its own small axes, labelled *Pivot*, joined to 0, 0, 0 by a dashed line when apart, with its distance from 0, 0, 0 along X / Y / Z; the small axes in the bottom-left corner are always shown) |
| U | Z-up: stand up models that use Z as up (e.g. from 3ds Max); **Remember** next to it keeps Z-up (on or off) for that file, so it opens the right way next time |
| P | Show / hide the pivots (in 3D; with images P is the 360° view) |
| Shift + P | Pivot on any of the 27 points of the bounding box (corners, edge middles, face centres, centre) |
| Insert | Move / turn the pivot by hand: the Move gizmo moves only the pivot, Rotate turns its axes; Shift+click on the model puts the pivot on that point |
| Shift / Ctrl+Shift / Ctrl while dragging the gizmo | Steps: grid step / 10 grid steps / a tenth (Move), 15° / 45° / 1° (Rotate), 10 / 50 / 1 % (Scale) |
| V | Snap vertex on / off: moving with the gizmo, the pivot sticks to a vertex near the cursor (other objects' vertices when moving objects) |
| O | Outliner on the left: a tree of the objects (show / hide, select; click empty space to select none) with their LOD levels under them (in 3D; with images O is the out point) |
| Click / Ctrl + click | Select an object / add or remove one (click an empty place to clear) |
| Ctrl + Z | Undo a pivot or move change |
| Ctrl + B | Drop to origin: pivot to the bottom, move to 0, 0, 0, reset transforms (selected objects, or the whole model) |
| Alt + B | Restore transforms: take back only the gizmo's Move / Rotate / Scale (a dropped object stays at 0, 0, 0) – Retopo, UVs, fixes and other changes stay |
| Ctrl + S | Save scene (.exrscene) – again into the same file once it is a scene |
| Ctrl + E | Export the model (FBX, OBJ, GLB / glTF, USD / USDZ) – Export everywhere, as with images |
| Ctrl + Shift + E | Save the 3D view as an image |
| Ctrl + Shift + U | Performance panel: RAM, CPU, GPU, disk (📊 in the status bar) |
| Ctrl + Alt + / | Purge memory: empty the frame caches |
| ⏱ (status bar) | Work time per sequence / model – carries on when reopened; projects, CSV |
| Ctrl + Shift + R | Record the 3D view: an animation → video (MP4, ProRes) or PNG / JPEG sequence, with burn-in |
| Ctrl + Shift + P | Asset preview (thumbnail next to the model; Turn / Tilt or drag in the picture) |
| Ctrl + Shift + T | Turntable (MP4, GIF, WebP, PNG sequence, sprite sheet) |
| Ctrl + Shift + X | Textures: find missing ones, set maps by hand |
| Ctrl + Shift + L | LODs and collision (fewer-triangle levels, UCX / UBX collision, FBX for Unreal) |
| Ctrl + Shift + Q | Retopo – a new, light mesh (quads or triangles) with the original baked on |
| Ctrl + Shift + W | Auto UV – unwrap the model or the selected objects (smart projection / xatlas) |
| Ctrl + Shift + J | Bake – move the textures from one UV set to another |
| Ctrl + T | Tileable texture: any texture of the model |
| H / Shift + H / Alt + H | Hide the selected objects / hide all but the selected / show all objects |
| Right-click | Model info and warnings (e.g. textures that were not found) |
| Ctrl + Shift + E | Save view: PNG / JPEG up to 4× the window size, optionally with a transparent background, with or without grid and axes |
| Ctrl + P | Print the 3D view (PDF… button: save as PDF) |

### Viewing

**PBR** (the PBR button next to Textures, or L): all the model's maps at once – base colour, normal map,
roughness (or glossiness), metallic, occlusion or ORM (R = occlusion, G = roughness, B = metallic), emissive
and opacity (cut-outs) – lit by an HDRI, like in a game engine. There is no ray tracing, so it is instant:
diffuse light comes from the HDRI, reflections from its blurred levels (blurrier on rougher surfaces), and a
filmic tone curve keeps bright highlights soft. PBR is the lighting; **Textures** stays your own choice – off,
the model is lit by the HDRI with its material colours, on, with all its maps. The arrow next to the button: **PBR settings…** (light – the
built-in soft studio or your own .hdr / .exr, a list of recent ones; turn the light; exposure; the HDRI behind
the model with blur; normal map Auto (by the _GL / _DX name) / OpenGL / DirectX and its strength; occlusion
on / off; *Show* one input on its own – base colour, normals, roughness, metallic, occlusion, emissive, opacity – to check the
maps), **HDRI behind the model** (Shift+L) and **Ground**: a soft contact shadow under the model and a dark
floor instead of the lower half of the HDRI, so nothing lights the model from below and it stands on the
ground. **Floor seen** (next to Ground, and in the PBR menu) switches the dark floor in the background on / off –
off keeps only the shadow over the HDRI as it is (a shadow catcher). Shift + right-drag turns the HDRI. Asset previews and turntables can use the PBR look too (with or
without the ground shadow).

**Lines** (next to Display) sets the line colour: one for Shaded + Wire, one shared by Wireframe
and X-Ray – e.g. black outlines when the model is light or textures are off.

**UV checker:** *UV checker* in the texture list puts a test texture on the model to see stretching,
seams, texel density, rotation and mirrored UVs. *UV checker settings…* (or **Settings…** next to the
UV map background) opens a window with a preview: **Checker** (two colours), **Color grid** or **Grid lines**;
2×2 – 256×256 cells; cell labels (A1 …), direction arrows (+V up) and subdivision lines on / off; the colours;
the size (512 – 8192 px); **Save PNG…** to use it as a texture in 3ds Max, Blender or Unreal. The same
checker is used on the model and in the UV map.

![UV checker settings, the rotate gizmo and the UV map with a faded checker background](docs/screenshots/EXRView_06.jpg)

**Picture…** in the same list puts any picture of yours (PNG, JPG, TGA, TIFF, EXR …) on the model
as a temporary texture – an orange note in the viewport and the status bar says it is not one of
the model's maps. The last picture stays in the list for the next models.

**Normals:** a file without normals (common for hard-surface models from some programs) is shaded with
normals worked out by angle – smooth across edges flatter than 30°, hard across sharper ones. Check model ▸ Fix
▸ *Normals (shading)* makes them again for any model: auto smooth 30° / 45° / 60°, flat or smooth.

**Units and grid:** FBX, USD, DAE and glTF files store their units, and EXR View reads them.
OBJ, STL, PLY and 3DS files contain only numbers, so choose what one unit means in the
**Units** list (e.g. cm for a 3ds Max export). The grid then uses round real sizes
(1 mm, 1 cm, 10 cm, 1 m, ...), its cell size is shown in the bottom-left corner, and the
model info shows the size in real units.

Textures are looked for next to the model and in `textures` / `maps` subfolders. If the
file does not link any textures at all (typical for Quixel Megascans FBX), images named like
the model are used: `Rock_Low.fbx` → `Rock_Low_4K_BaseColor.jpg`, `_Normal`, `_Roughness`,
`_AO`, `_Metallic`, `_Opacity`, `_Displacement`. USD
files use their own up axis automatically. MaterialX materials are not read (the model is
shown in grey).

FBX and OBJ files that also contain lines or splines (e.g. from 3ds Max) are loaded too:
the lines are skipped, and binary FBX files that the main library cannot read are opened
with a built-in FBX reader, which also reads textures embedded in the FBX.

**Settings** in 3D: the background colour, the largest texture size (2048 – 16384 px; bigger maps are made
smaller when a model opens) and how much room the saved model checks may take (with Clear saved checks).

### Overlays in 3D

The **Overlays** button (3D bar, next to View; Ctrl+') shows the same overlays as for pictures over the 3D
view: centre cross, grid, rule of thirds, golden ratio, diagonals, safe areas and an aspect ratio mask
(16:9, 2.39 : 1 … or **Custom ratio…**: any width × height, e.g. 5760 x 1080 for a projection, 32:9, or 2.4)
– for framing Save view, turntables and recordings. The custom ratio is the same for pictures and 3D. The arrow chooses them; *Overlay
settings…* sets rows / columns, safe area sizes, colour and opacity (shared with pictures). Rulers and guides
are for pictures only. Overlays are only shown on screen – never saved into pictures or videos.

### Notes in 3D

**Notes** (3D toolbar, N; Alt+N hides / shows them) – review comments on the model, for yourself or for
colleagues: write the note, then choose where it goes – **On a point…** (click the model: a yellow note with a
pointer to that spot, which follows the object when it is moved or animated), **On the selected object** (the
pointer goes to the top of the object) or **On this frame** of an animation (a yellow mark on the timeline and the
note in the corner while that frame is shown). The Notes window lists them all: click one to select its object or
go to its frame, double-click *Where* to turn the view to it, tick **Done** when it is fixed; a selected
note's text comes into the box at the top – what you type there is saved into it, and the buttons become
*Move to …* (the frame shown, the selected object or a new point; **New note** writes a new one);
**Copy all** / **Save…** as text or a table. They are kept in a small file beside the model
(*name*.notes3d.json), so colleagues opening the same file see them too, and inside a saved scene. Notes are
shown on screen only – not in Save view, recordings or exports.

### Camera animation

**View ▸ Camera animation** shows the camera bar. Set the view, press **Ctrl+K** (or ◆ Key) – a key on that
frame; go to another frame, change the view, Ctrl+K again – the camera flies from key to key (turn, tilt,
distance, target and orthographic). Keys are blue diamonds on the timeline: **drag one** to another frame,
`◀◆` / `◆▶` jump between them, right-click one to delete it or move it to an exact frame, Ctrl+Alt+K deletes the key at the frame shown, and
Ctrl+K on a key takes the view shown now.

- **Still models** get their own timeline on the camera bar: the Play button (or Space) plays, the frame, the length
  (*of 150*) and the frame rate.
- **Animated models** use the animation's timeline – the character and the camera move together.
- **Smooth** flows through the keys, **Ease in / out** stops softly at each key, **Linear** goes at an even
  speed.
- **Moves** makes keys from the view shown: orbit 360° / 180° / 90°, dolly in / out, crane up / down, fly past,
  reveal.
- **Record view** (Ctrl+Shift+R) writes it as a video or pictures – with crop, background picture and
  burn-in. Scenes (.exrscene) keep the keys.

**Lens (FOV).** **Shift + wheel** changes the lens (zoom) – the camera stays where it is; View ▸ Camera… has the
focal length in mm (for a full-frame 36 × 24 mm camera, with 18 / 24 / 35 / 50 / 85 / 135 buttons) and the vertical
field of view. Camera keys and camera views (Ctrl+0 … 9) keep the lens too, so a zoom can be animated; **Moves**
adds *Zoom in / out* (the lens only) and *Dolly zoom* ("Vertigo": closer while the lens widens, the model keeps
its size). The default lens is about 38 mm (35° vertical).

**Export the camera** (camera bar ▸ Export…): the camera with its keys (every frame) – or the view as it is, when
there are no keys – as **FBX** (Z up cm for Unreal, Z up cm for 3ds Max, Z up m for Blender, Y up cm for Maya) or **GLB**.
**Picture** (export window): the size the other program renders – the view's shape, 1920 × 1080, 4K, 2.39 : 1,
vertical or custom. Render there, and record EXR View's own view (Record view), at that same size and the pictures
match (EXR View keeps its vertical field of view; the sides follow the shape).
For 3ds Max there is also **3ds Max script (.ms)**: run it in 3ds Max (Scripting ▸ Run Script…, or drag the file
into a viewport) and it makes the camera itself – a Free camera keyed on every frame, the frame rate, the time
range and the render size, in the scene's units.
Unreal and 3ds Max read a camera's up differently, so each has its own choice. In Unreal the camera is imported in
Sequencer – right-click a Cine Camera ▸ **Import…** (Match by Name Only off) – not in the Content Browser, since a
camera is not an asset (the Content Browser says *there was nothing to import*); delete the camera's default *CurrentFocalLength*
track first – the imported lens animation makes a new one. Keep the Cine Camera's default film back (16:9 Digital Film) – the lens is
written for it.
It is written in the model's own space and units, so it lines up with the model exported from EXR View with the
same axes and the same In – Out (or with the original file imported the same way). The film is 24 mm high in the
picture's shape, the focal length animated (FBX; glTF keeps the first frame's field of view). With a view crop the
camera sees just the crop (a longer lens, shifted when the crop is off the middle). In the other program set the
same picture shape (the export window shows a size, e.g. 1920 × 1081), the frame rate and the frame range. In
Unreal: add a Cine Camera to a Level Sequence, right-click its track ▸ Import… and pick the FBX (or drag the FBX
into the Sequencer). Orthographic keys are written as perspective.

**Placing the camera exactly:**

- hold **Ctrl** while dragging or turning the wheel – fine moves (5× slower); **View ▸ Mouse speed** sets the
  speed for good (slow / medium / normal / fast);
- **Alt+click** on the model – that point becomes the camera's **target** (it turns around it from now on);
- the target shows as a small yellow cross while you turn the view (**View ▸ Show the camera target** keeps
  it on);
- **View ▸ Camera…** (Ctrl+Shift+V): the camera as numbers – turn, tilt, distance and the target X Y Z – type
  them or step with the arrows; *Target to the selection* turns the camera around the selected objects;
- camera views (Ctrl+0 … 9) and the Front / Top … views (Alt+1 … 7) are good starting points for keys.

### A shot to Blender, Unreal or 3ds Max (characters + camera)

Merged characters, an In – Out range and a camera animation made in EXR View go to the other programs frame for
frame. Use EXR View 2.59.3 or newer and the **same In – Out** for the characters and the camera.

The proof: EXR View's own recorded view (**A**) against the same shot rendered after the export (**B**), in EXR View's
A|B wipe compare – the characters and the camera match frame for frame.

| Unreal Engine | Blender | 3ds Max |
|---|---|---|
| ![EXR View camera vs Unreal Engine render](docs/screenshots/camera_match_UE.gif) | ![EXR View camera vs Blender viewport render](docs/screenshots/camera_match_Blender.gif) | ![EXR View camera vs 3ds Max preview](docs/screenshots/camera_match_3dsMax.gif) |

**In EXR View**

1. Open the first character (animated FBX / GLB), **Merge** the second one (*When its animation ends*: hold, loop
   or ping-pong), place them (W / E / R – an animated character moves as a whole).
2. Set **In** (Alt+I) and **Out** (Alt+O); make the camera keys (View ▸ Camera animation, **Ctrl+K**; the lens in
   View ▸ Camera…, Ctrl+Shift+V). Check every key's lens – Shift+wheel changes it easily. **Lock keys** keeps them
   safe. **Ctrl+S** saves the scene.
3. **Export** (Ctrl+E): FBX, *Whole model*, *Put each object at 0, 0, 0* **off**, Pose *Animated*, Animation
   *In – Out*, **FBX for** the program (*Z up, metres – Blender*, *Z up, centimetres – 3ds Max, Unreal*).
4. Camera bar ▸ **Export…**: the same frames (*In – Out*) and the format for the program:
   *FBX – Z up, metres (Blender)*, *FBX – Z up, centimetres (Unreal)* or *3ds Max script (.ms)*.
   **Picture** = the size you will render there (it starts at Record view's size, e.g. 1920 × 1080) – render
   there, and record EXR View's own view, at that same size.
5. **Keep the frame numbers** (both windows) keeps EXR View's frame numbers; off, the range starts at frame 1
   (Blender) / 0 (Unreal, 3ds Max).

**Blender**

1. File ▸ New ▸ General, delete the default objects (A, X).
2. File ▸ Import ▸ **FBX (.fbx)** (not the experimental one) – the characters, then the camera; the default
   settings are right (Scale 1.00, Animation on, Automatic Bone Orientation off).
3. Select *EXRView_Camera*, **Ctrl+Numpad 0** makes it the scene camera.
4. Output Properties: **Resolution** = the export's Picture size, **Frame Rate** 30 (or yours), Frame Start 1 /
   End = the number of frames (Keep the frame numbers: the first / last frame).
5. A quick preview: View ▸ **Viewport Render Animation** (Output: FFmpeg video, or PNG).

**Unreal Engine**

1. Import the characters in the Content Browser (Skeletal Mesh + Animation); place them in the level at
   **0, 0, 0**, rotation 0, scale 1 – their places are in the animation.
2. A Level Sequence: 30 fps, range 0 – (number of frames). Add each character (+ Track ▸ Actor To Sequencer) and
   its Anim Sequence starting at frame 0.
3. The camera is **not** imported in the Content Browser (a camera is not an asset – it says *nothing to import*):
   make a Cine Camera with Sequencer's camera button, **delete its default CurrentFocalLength track**, then
   right-click the camera ▸ **Import…** ▸ the camera FBX, with **Match by Name Only off**. The lens comes in as a
   new CurrentFocalLength track.
4. Keep the Cine Camera's default **Filmback (16:9 Digital Film)** – the lens is written for it. Focus Settings ▸
   Focus Method *Disable* removes the depth-of-field blur.
5. Check that **Camera Cuts** points at this camera – Movie Render Queue renders only through it (else a plain
   perspective view).
6. A grey sphere at 0, 0, 0 in the render is the *DefaultPawn*: World Settings ▸ GameMode Override ▸
   **MoviePipelineGameMode**.
7. Movie Render Queue: Output Resolution = the export's Picture size. Unreal frame 0 = EXR View's In frame.

**3ds Max**

1. Characters: File ▸ Import ▸ the FBX (*Z up, centimetres – 3ds Max*), Include ▸ Animation on.
2. Camera: run the **.ms** script (Scripting ▸ Run Script…, or drag it into a viewport) – it makes a Free camera
   keyed on every frame, sets the frame rate, the time range and the render size, in the scene's units, and
   looks through it.
3. **Shift+F** shows the Safe Frame (the picture's shape). For a preview: Create Preview to a PNG sequence, then
   open it in EXR View and Export ▸ MP4.

**Checking:** EXR View frame = In + Blender frame − 1 = In + Unreal / 3ds Max frame (without Keep the frame
numbers). Put the renders over each other in EXRView with the *Difference* mode – the same frame shows
almost black.

### Background picture

**View ▸ Background picture ▸ Choose a picture…** puts your own picture (PNG, JPEG, TIFF, EXR, HDR …) behind
the 3D model – a photo of the place, a sketch, a frame of the shot. With PBR the HDRI still lights the model
(and makes its reflections); only what you see behind it changes. Without PBR it works too. Fill the view
(cut to fit), the whole picture (bars) or stretch it, and make it darker (100 / 75 / 50 / 30 %) so the model
stands out. It stays for the next start and is kept in scenes. Save view and Record view have a
*Background picture* tick to take it along or leave it out (never with a transparent background); Copy
(Ctrl+Shift+C) takes it as seen. *No background picture* takes it away.

Camera key changes (add, delete, drag, move, clear, a ready-made move, the ease) are undone with Ctrl+Z.
**Lock keys** (camera bar) keeps the keys from being changed by accident – a click on a key only goes to it;
the camera still plays. It is saved in scenes.

### Lock camera

**View ▸ Lock camera** (Alt+L) keeps the 3D view where it is: turning, panning and zooming with the mouse,
F / Fit, Ctrl+F, camera views and the preset views do nothing (clicks still select, the gizmo still works),
Follow waits, and the next model you open is seen from the same place – handy for comparing versions or
for setting up a shot for Save view or Record. *CAMERA LOCKED – Alt+L* shows in the corner; Alt+L again
unlocks it.

### Front, top, side and isometric views

The **View** button (next to Fit) and **Alt + 1 … 7**: Front, Back, Left, Right, Top, Bottom and Isometric.
The camera glides there around the point it looks at and switches to an **orthographic** view (no
perspective – sizes can be compared and lines stay parallel, as in the 3ds Max / Blender side views); the
corner says *FRONT · ORTHOGRAPHIC*. Turn the view by hand and it is perspective again, as in Blender.
**Alt+0** (or View ▸ Orthographic) switches orthographic on for good, and off again; pan and zoom work as
usual, and so do Save view, picking and the gizmo. Front is the file's front (+Z in glTF, −Y in Z-up files
from 3ds Max) – a character that looks the other way (many Mixamo files) shows its back there: use Back.

### Camera views (Ctrl+0 … 9)

Ten camera views can be kept for each model, as bookmarks – the same way as in Unreal:

1. Turn, pan and zoom the 3D view until the model looks the way you want.
2. Press **Ctrl + a digit** (Ctrl+1, Ctrl+2 … Ctrl+0). The view is kept; *CAMERA 3 – kept* shows in the
   corner of the view.
3. Later, press **just the digit** (1 … 0, also on the numpad): the camera glides back to that view in a
   quarter of a second, and *CAMERA 3* stays in the corner until you turn, pan or zoom. A view kept in
   orthographic comes back orthographic (*CAMERA 3 · ORTHOGRAPHIC*), a perspective one in perspective.

The views are kept **per model file** and stay after closing the program – open the same file next week and
1 … 0 still bring back the same views. Ctrl + the same digit again overwrites a view.

What it is good for:

- **The same shot every time** – e.g. 1 the front, 2 the face close up, 3 from above: compare a model before
  and after a fix, or two versions of a model, from exactly the same place.
- **Pictures for a client or a report** – Save view, Asset preview or Record view from the same angles each
  time, so a set of pictures matches.
- **Checking details quickly** – jump between a problem spot (a seam, a hand, a texture) and the whole model
  without turning the view by hand.
- **Animated scenes** – keep a wide view and a close one of two merged characters and switch while the
  animation plays.

### Animated models

**Animated models** (FBX, GLB / glTF – characters with a skeleton, e.g. from Mixamo, Blender, 3ds Max, Unreal,
or objects that move): an animation bar appears under the 3D view. Its first row is laid out as the sequence
bar – go to start / end (Home / End, In / Out first), previous / next frame (← / →), play backwards
(Shift+Space) / play (Space), the frame number, frame rate, stepped playback, ♪, In, Out, Loop / Ping-Pong / Once
and the timeline; the second row has what only animations have: the take (when the
file has several, e.g. Idle, Walk, Run), the time and frame, speed (×0.1 – ×2), frame rate
(the file's, or 12 – 60 fps with a warning that the speed is then not natural), **stepped playback** (On 2s / On 3s / 12 or 8 fps look – like hand-drawn animation, at natural speed), Loop, Ping-Pong,
**Root motion / In place**, **Follow**, **Bones** (draws the skeleton over the model) and **Rest pose**.
**Freeze pose** (the viewport then says FROZEN POSE and shows a *Back to the animation* button) makes the model a still mesh in the pose shown now – no bones, no animation (like Unreal's *Make
Static Mesh*); Export then saves that pose as OBJ, FBX, glTF or USD, and Ctrl+Z brings the animation back.
**♪ Sound** (for review, e.g. dialogue or music for the motion): *Attach sound…* (WAV, MP3, FLAC, … or the sound
of a video), *Sound starts at…* (seconds of the animation), *Remove sound*. It is kept for that model file, plays
along with the animation (restarted after a scrub or jump, looping with Loop) at ×1 and the file's frame rate –
silent at other speeds, backwards and in Ping-Pong. The ♪ menu has *Sound on* (M) and a Volume slider (also the
mouse wheel over ♪) – one volume for sequences and 3D.
The animation has the same timeline as sequences: In (Alt+I, or I) / Out (Alt+O), markers (Ctrl+M, Alt+← / →), click
or drag to scrub – and **Shift + left-drag** in the 3D view scrubs too. Record, Turntable and Asset preview use
In – Out and the markers.
For a walk or run that moves the character (e.g. Mixamo without *In Place*): **Root motion** – it really
walks, and each loop goes on from where the last one ended, so you can see whether the feet slide; **In
place** – it walks on the spot (the side sway stays), like Mixamo's *In Place*, from the same file. **Follow**
moves the camera along with the character; the grid stays put and grows with the walk. The moving bone
(Hips, root …) is found by itself; for takes that do not move the character these choices are greyed out.
To open animated models without their animation – in the rest pose, as plain still models – choose **Still**
in the arrow of Open… (*Animated 3D models open as*) or in 3D settings; an open model is opened again the new
way. The model info (right-click) lists the takes. The pose is only shown – exports, checks and
*Changes since opening* use the model in its rest pose. Not supported yet: blend shapes / morph targets
(facial expressions). Export asks for the pose – Rest pose or the frame shown (still meshes, any format) – or writes the model
**animated** as FBX, GLB or glTF: skeleton, skin and all takes (or the take shown, In – Out). Animated FBX
keys every frame and writes one take (Animation Stack) each, in the axes / units chosen for the program.
**Keep the frame numbers** (model and camera export): an In – Out part normally starts at frame 1 in Blender
(0 in Unreal); with it ticked it keeps EXR View's numbers – frame 61 here is frame 61 in Blender (Unreal counts
from 0: 60). Use the same choice for the model and the camera.

**Moving an animated character.** Move, Rotate, Scale, Drop to origin and Move to 0, 0, 0 work on animated
models too: the whole character (all its parts and its skeleton) is placed, and its animation goes along – a
walk turned by 90° walks the new way. Nothing is changed in the animation itself, and it doesn't jump back on
the next frame. Notes:

- A character moves as **one piece**: select any of its parts (e.g. Alpha_Surface) and its joints mesh comes
  along. Two merged characters are two pieces, each moved on its own.
- **Scale is the same on all axes** (a skeleton stretched on one axis would bend its animation).
- **Drop to origin** (Ctrl+B) uses the **first frame** of the take shown: the bottom centre between the feet
  goes to 0, 0, 0 – handy for motion capture that stands far from the origin. A walk still walks away from
  there; *In place* (under the timeline) keeps it on the spot.
- **Restore transforms** (Model menu, Alt+B) takes back only the gizmo's moves, turns and scales of the
  selected objects, or of all. An object dropped to the origin (Ctrl+B) stays there, pivot under its feet –
  only turned and scaled back as in its file. Unlike *Back to the file*, Retopo, UVs, fixes, merged models and
  simple meshes stay.
- **Settings ▸ Animated:** *Drop animated models to the origin when they open* (off by default) does that at
  once for every animated file you open; Ctrl+Z undoes it.
- Export (animated FBX / glTF) writes the new place into the skeleton's top node, so Unreal or Blender get the
  character where you put it.

### Objects, pivots and moving

**Objects** (in the 3D toolbar) lists the separate objects of the model, with the names from the 3D
program, each with a tick to show or hide it: filter by name, All / None / Invert, Fit to the objects
shown, and double-click an object to show only that one. Two locks per object: the **orange lock** keeps
it from being selected (clicks in the view go through it to what is behind), the **red lock** keeps it
from being moved (gizmo, Ctrl+B, Move to 0,0,0 – locked objects stay where they are). Click a lock to
turn it on or off (on a selected row: for all the selected rows); **Lock selected** and **Unlock all**
are under the list. The header row above the list does the same for all objects at once: its box
shows or hides every object, its two locks lock or unlock every object.

**Selecting:** click an object in the 3D view (or its name in the Objects list) to select it – it is
tinted orange; Ctrl+click adds or removes objects, a click on an empty place clears. Check model and
the UV map then show only that object (its UVs over the faint UVs of the others); **Whole model** goes back.
A click on a UV island in the UV map selects its object too (click again for the next object sharing
that UV space). While objects are hidden, a note in the 3D view says how many.

**Model menu** (in the 3D toolbar; Drop to origin also has its own button after Check model): **Drop to origin** (Ctrl+B) – pivot to the lowest point, move to 0, 0, 0 and reset the transforms in one step (handy for models made by AI generators, which often have the pivot in the middle and float off the ground: one key and they stand on the ground at 0, 0, 0 with the pivot at the base); **Pivot** – bottom, centre, top, left, right, front, back, the world
origin, the original one from the file, or **any of 27 box points…** (Shift+P: a small window with
three 3 × 3 grids – top, middle and bottom of the bounding box – for the 8 corners, 12 edge middles, 6
face centres and the centre; it stays open, a click sets the pivot), or **by hand** (Insert: the Move gizmo then
moves only the pivot – *PIVOT ONLY* next to it, grid snap works – and **Shift+click** on the model puts
the pivot on that point, snapping to corners; Insert again ends it; with **Snap vertex** (V, in the
Snap button's menu) the dragged pivot sticks to the vertex nearest the cursor; **Rotate** (E) turns the pivot's
axes – the object's own axes: the gizmo's *Local* setting follows them, and FBX / glTF exports write
the object with that rotation, its vertices in its own axes. Unreal bakes a node's rotation into the
vertices on import unless *Transform Vertex to Absolute* is off) – for the selected objects (each its own) or, with nothing
selected, for the whole model; **Move to 0, 0, 0** moves them so the pivot is at the origin; **Show pivots**;
**Undo** (Ctrl+Z), **Redo** (Ctrl+Y or Ctrl+Shift+Z – the last ten undos; doing something new
ends them) and **Back to the file**. The file itself is never changed.

**Move / Rotate / Scale** (Q / W / E / R, or the buttons in the 3D toolbar): a gizmo on the selected
objects (or, with nothing selected, the whole model) – arrows and plane squares to move, the centre
circle to move freely along the screen, rings to rotate,
axis boxes and a centre box (uniform) to scale; rotation and scale turn around each object's pivot. Every
change goes straight into the vertices; Ctrl+Z undoes. **World / Local** axes; one **Snap** button (coloured
while any is on) with grid steps, vertices (V), rotate steps (1 – 90°) and scale steps (1 – 50 %), each on / off with
its step size.
**Steps while dragging**, without the Snap button – hold a key, as with the guides for pictures:

| Hold | Move | Rotate | Scale |
|---|---|---|---|
| Shift | one grid step | 15° | 10 % |
| Ctrl + Shift | 10 grid steps | 45° | 50 % |
| Ctrl | a tenth of a grid step | 1° | 1 % |

**Measure** (K, or the button next to Scale): click points on the model – each click goes on from the
last point, so you can walk round an area. Every part shows its length (a single line also shows how far
apart its ends are along X, Y and Z), a path with several parts its **total**. Click the **first point
again** to close the outline: it is filled lightly and shows its **area** (in the chosen units², e.g.
cm²) and perimeter; "≈" marks an outline that is not flat (its area is then the area of the outline
seen face-on). Points snap to the nearest corner (a square marks it; a circle is a point on the surface);
hold **Alt** to place a point anywhere on the surface. **Enter** or **Esc** ends the line, **Backspace**
takes the last point back, Esc again clears all; **Ctrl+C** copies all lengths and areas as text.
Press **Measure** (K) again to hide the measurements (the button says *Measure (hidden)*) and once more
to see them again – they are not deleted. They stay while you orbit and show in Save view images.

### Check model, Fix and Budget

**Why and how to fix…** (in Check model, and in the Model menu) explains why models from AI tools, scans and other
programs come with problems, the order to prepare one (clean up → Retopo → UVs → Bake → Drop to origin → Export)
and what to do when a result is not good enough.

**Check model** (in the 3D toolbar) opens a narrow panel on the right of the 3D view and lists,
with ✓ / ⚠ and numbers: open edges, non-manifold edges, flipped neighbours (normals),
degenerate and duplicate faces, separate and tiny loose parts, meshes without UVs, overlapping /
mirrored / zero-area UVs, UVs outside 0–1, UV seams, n-gons and loose vertices (read from OBJ,
binary FBX and USD files; glTF keeps only triangles). Tick a line to see the problem in the 3D
view in its own colour (faintly also through the model); **Show all in 3D** at the top ticks
or unticks them all. **Copy report** puts it all on the clipboard. **Save report…** writes it to a text file next to the model
(e.g. `model_check.txt`). The results are saved (in `%LOCALAPPDATA%\EXRView\check`, up to 1 GB, oldest
removed first): opening the same, unchanged file again shows the check at once – a note says so, and
**Check again** works it out anew. A changed file is always checked again. Mirrored or overlapping UVs and open edges can be on purpose (symmetric models,
planes, leaves) – they are shown, not judged.

**Fix** (at the bottom of the Problems tab) repairs the simple things, on the selected objects or else
the whole model: **Remove degenerate faces**, **Remove duplicate faces** (one copy stays), **Remove tiny
loose parts**, **Turn flipped faces round** (neighbouring faces are made to agree; each piece faces the
way its vertex normals – or most of its surface – point, and vertex normals that end up pointing
against their faces are turned too), **Remove unused vertices**, or **Fix all of these**. Each entry
shows how many were found; the check runs again afterwards. Ctrl+Z undoes, **Model ▸ Export…** saves the
fixed model. Open edges, non-manifold edges and UV problems are left to a 3D program.

Under the list, **Since opening** shows what changed since the model was opened – per object how it
was moved (where its pivot went), rotated (angle, and the axis when it is X, Y or Z) and scaled –,
triangles, LODs, textures, collision – and how the problem counts changed compared with the first check
(e.g. *Degenerate faces: 12 → 0*). **Copy report** includes it.

Above the list, next to the size: the model's **volume** when it is closed (≈ when only a few edges
are open) and its **surface** area – for an open model or one without thickness, the surface alone –
in the units chosen in the toolbar (mm³ / cm³ / m³, mm² / cm² / m²).

To see the problems better: **Lines** (Normal / Thick / Extra thick – thick also outlines marked faces),
**Dark edge** (a dark rim around lines and dots so they stand out on any colour), and your own colour
per problem – double-click a line in the list to pick it, right-click to reset one or all colours.
The settings are remembered.

The **Budget** tab of the same panel adds up what the model costs in Unreal, for a chosen target
(Desktop / console, Mobile (Android), VR): triangles and GPU vertices per LOD, draw calls (objects ×
materials), each texture with its size, the compression Unreal gives that kind of map (BC1 / BC5 /
BC7 …, ASTC on mobile) and its memory with mips – not the file size –, the total, the collision and
the UVs (lightmap UV or not). **Worth a look** lists what is over the usual limits for the target
(too many triangles, 4K maps on mobile, no LODs, no collision …). **Since opening** lists what changed
since the model was opened: triangles, LODs, draw calls, texture memory, maps added or taken off,
missing textures, collision shapes, moved / scaled. **Copy as text** puts it on the clipboard.

**Leaving a changed model.** When you open another file, open a session or quit, and the model was
changed (moved, scaled, fixed, LODs, collision, textures, pivot) but not exported, EXR View asks first and
shows the *Since opening* list: **Export…**, **Close without exporting** or **Cancel**. After an export
(Model ▸ Export… or the LOD export) it does not ask again – until you change something more.
**Back to the file** drops the changes on purpose and does not ask.

![Check model panel and the bounding box with the size along X / Y / Z](docs/screenshots/EXRView_04.jpg)

### UV map, texel density and UV sets

**UV map** (in the 3D toolbar) splits the view: the model on the left, its UV map on the right –
drag the bar between them to change the sizes (double-click or right-click it for the default
sizes). **Background** puts the UV checker, one of the model's texture maps (base colour, normal,
roughness …) or any picture behind the UVs; the list next to it shows one channel as grey (e.g. Roughness = G
and Metallic = B of a glTF metallic-roughness map, or the channels of an ORM picture). The slider next to it fades the background so the UVs stand out. **Alpha** shows what is transparent (empty areas and the background picture's own alpha) over a
checkerboard. Buttons switch **Wire**, **Solid** (every island in
its own colour), **Overlaps** (tinted red) and the **0–1 frame**; the colour square sets the wire colour. Wheel zooms, middle-drag pans,
**Fit** (or a double-click on an empty place) fits. Below: Islands, Seams, Space used, Overlap, Mirrored faces, Outside 0–1 and UV sets.

**Picking faces** (**Faces**, on by default): a click on the UV map picks one face, **Ctrl+click** adds or takes it
away, a **drag** draws a box (the faces whose middle is inside), a **double-click** picks the whole UV island. The
picked faces are cyan both in the UV map and on the model – and while the UV panel is open, a click on the model
picks faces too (double-click: the island, Ctrl: add / take away), so you see at once where a face sits in the UVs.
**Esc** clears them. With Faces off a click selects the object and a drag pans, as before.
With several materials a list picks which UVs are shown – **All materials** (first) shows every UV of the model in one picture.
**Save…** writes the UV map as an image – PNG, TGA, TIFF or EXR with a transparent background
(alpha), or JPEG – at 512 to 8192 px, for the 0–1 tile (to paint textures over) or all tiles,
with the wire (colour and width), solid islands, overlaps, background and frame as you choose.

**Texel density** (in the UV map): pixels per metre for the texture size of the material's base colour
map or one you pick, shown as the average with the low and high end – for the model, the selected object
or one UDIM tile. **Heatmap in 3D** colours the model against its average or a target (e.g. 1024 px/m):
blue = too few pixels, green = about right, red = too many, magenta = no UV area.

**UV sets and UDIMs:** a model with several UV sets (for example a lightmap UV) gets a *UV 1 / UV 2*
list next to the texture list – textures, the checker and pictures use that set. The UV map can
show one set at a time or all sets overlaid (each in its own colours). Models using UDIM tiles show
the tile borders and numbers (1001, 1002 …) on the UV map; a list shows all tiles or one tile on its
own – then islands, seams, mirrored faces, faces, space used and overlap are all for that tile.

![UV map with the base colour map behind the UVs, texel density, and the model in Shaded + Bounding box](docs/screenshots/EXRView_03.jpg)

### Retopology

**Retopo** (the last toolbar button, Ctrl+Shift+Q) turns a heavy mesh – an AI model from ComfyUI (Trellis,
Hunyuan3D …), a scan or a sculpt – into a light one, for the whole model or the selected objects. **In one
click** it makes the new mesh, gives it UVs and bakes the original's look onto it; the result is ready to
export to Unreal or Unity.

An AI-made axe (about 700 000 triangles) → one click of **Retopo** (about 22 000 triangles, the look baked) →
the baked maps touched up with **Adjust…** in Textures (still about 22 000 triangles):

![AI-generated axe, about 700 000 triangles](docs/screenshots/Axe_AI_generated_tris.jpg)
![The same axe after EXR View's Retopo, about 22 000 triangles](docs/screenshots/Axe_retopo_tris.jpg)
![After Retopo, the baked maps adjusted in EXR View, about 22 000 triangles](docs/screenshots/Axe_maps_adjusted_tris.jpg)

- **Quads** – even, flowing quads (Instant Meshes), with an option to keep edges sharper than an angle
  (hard-surface models). FBX and OBJ export write them as real quads; the wireframe shows them without the
  diagonals; the Outliner's Faces column and Details box count them.
- **Triangles** – the shape kept as close as possible for the number of faces (quadric simplification).

Set about how many faces you want (2k, 5k, 10k … for all the chosen objects together) and the texture size.
With *New UVs, and bake* on (the default) the new mesh gets UVs (smart projection) and every map the original
has – base colour, roughness / metallic, occlusion … – is baked onto them, plus its surface detail as a
**normal map**, traced from the new surface to the old one along the normals. The new mesh is named after the
original with **_LP** (a high-poly tail such as _HP, _HighPoly or _high, or a count such as _200k, is dropped
first: Axe_HighPoly → Axe_LP). The original stays in the model, hidden, as “… (original)” – **Alt+R** (Model ▸
*Retopo: result ↔ original*) switches between the two for a quick comparison (the selected pair, or all;
it still works after renaming them); leave the original hidden (or untick it) to export only the new mesh. The status bar, Since opening and the model info
say how long it took. Animated parts are left as they are (their bones and weights would not fit a new mesh).
Ctrl+Z puts everything back.

**Models from ComfyUI and other AI tools – what goes wrong and what Retopo does about it**

- **Far too many triangles** (300 000 – 2 000 000 for a prop), dense and uneven, with no edge flow – heavy in
  an engine and hard to work on. → A few thousand quads or triangles instead.
- **A second layer under the skin.** Many AI meshes are a thin shell: the outer surface, an inner one a few
  millimetres under it (a thickness), and loose bits inside. Retopology tools – Instant Meshes too – mix the
  two layers up and **tear holes** in the new mesh. → *Only the outside*: what can't be seen from outside
  (rays from all round the model) is left out of the new mesh and of the baking. *Auto* (the default) does
  this only for messy meshes (edges shared by more than two triangles); a clean model with a real inside – a
  coat and its lining – is retopologised whole.
- **Tangled edges and holes** (non-manifold geometry, tiny gaps). → The few small holes Instant Meshes still
  leaves are closed with quads (a triangle where the count is odd).
- **Faces turned inside out** – they show as holes in an engine with back-face culling. → Every piece of the
  new mesh is turned to look outwards.
- **UVs cut into thousands of tiny islands, or none at all**, and textures that only fit that mesh. → New UVs,
  and all maps baked onto them (a normal map keeps the fine detail the light mesh no longer has).
- **Doubled or stray parts** (floating bits, an extra copy inside) – hide them in the Outliner first, or select
  only the parts to keep: Retopo works on what is shown / selected.

**What it is good for – and what not.** This is a fast way to turn generated or scanned models into usable
**assets**: props, set dressing, background and mid-ground objects, things for blocking, previz and VR scenes,
rocks, furniture, statues, a crowd of background characters. It is **not** meant for a **hero** asset – a
character seen close up who runs, moves arms and legs or talks. Such a model needs hand-made topology (edge
loops around eyes, mouth and joints so it deforms well), clean UVs and careful baking in a real 3D program;
Retopo's quads flow evenly over the surface but do not follow how a body bends.

### Auto UV and Bake

**Auto UV** (next to UV map, Ctrl+Shift+W) unwraps the model – or the selected objects – automatically:
**Smart projection** (built in, like Blender's *Smart UV Project*: faces within an angle limit become one island,
projected flat) or **xatlas** (fewer seams, comes with the 3D models part of install.bat, Python 3.10 – 3.13).
All islands keep the surface's real size (the same texel density everywhere), none is mirrored or overlaps, and
they are packed by their real shapes (small ones in the gaps of big ones) into the UV square with a padding in pixels for the chosen texture size – all objects in one
square, or each object in its own. The result goes to **UV 1** (replacing it – the old textures will not fit) or
to a **new UV set** (e.g. lightmap UVs for Unreal). Every triangle stays; vertices on the seams are split.
Animated models are unwrapped in the rest pose and keep their skin weights. The view keeps the textures you had
(a model without textures gets the UV checker). Ctrl+Z undoes; Export writes the UVs.

**Bake** (next to Auto UV, Ctrl+Shift+J) moves the model's textures from one UV set to another – e.g. after
Auto UV added a UV 2: every map (base colour, normal, ORM / roughness / metallic, AO, emissive …) is redrawn
for the new UVs. Each texel is traced back through its triangle to the old UVs, so the result is exact; tangent-
space normal maps are turned into the new UVs' tangent frame (OpenGL or DirectX as set in PBR settings). The
islands get a padding in pixels, the size is each texture's own or one you choose, and the new textures are
saved as PNG (`Model_Material_BaseColor.png` …) and put on the model; optionally the new UVs become UV 1, so
model, textures and exports fit together at once. Ctrl+Z undoes. (Baking from a separate high-poly model comes
next.)

The whole way, step by step: **Auto UV** with *Write to: Add as a new UV set* (UV 2 appears; the textures stay on
UV 1) → **Bake** from UV 1 to UV 2 with *Then make the new UVs UV 1* ticked → the baked textures are on the model,
the new UVs are now **UV 1 (new · baked)** and the old ones **UV 2 (old)** → **Export**. The UV set lists name the
sets this way, and *Since opening* lists every step.

### Textures

Opening a model, EXR View looks for each texture where the file says, next to the model, in its
`textures` / `maps` / `images` folders, then by the same name with **any picture extension**
(`Wood_D.tga` → `Wood_D.png`) in the model's folder tree, its parent folder and folders you showed
before. A model whose file names no textures at all (OBJ without .mtl, downloads, AI models) gets the
pictures beside it whose **names** say which map they are (`Robot_BaseColor.png`, `_Normal`, `_ORM` …).
The status bar says when something is still missing.

**Model ▸ Textures…** (Ctrl+Shift+X) lists every material with its maps – found (and how), embedded,
or ✗ missing with the file the model asks for:

- **Look in folder…** finds the missing pictures in a folder and its subfolders; the folder is
  remembered and searched for later models too.
- **Find by name…** gives the materials the pictures of a folder by their names (BaseColor / Albedo /
  Diffuse, Normal, Roughness, Metallic, AO, ORM, Emissive, Height, Opacity …).
- **Choose…** (or double-click), **drag a picture from Explorer onto a row**, **Add map ▾**, **Remove**.

The view updates at once, and exports (FBX, OBJ, glTF / GLB, USD) carry the maps as now shown.

### Adjust a texture

**Set Maps** in the 3D toolbar (after Retopo) opens the Textures window; its arrow has *Make PBR maps* and
*Adjust ▸* with every map of the model. In the Textures window select a map – one the model came with, a baked one, one you set or made – and
press **Adjust…**:

- **colour maps** (Base colour, Emissive): brightness, contrast, gamma, levels (black / white point),
  saturation, hue, temperature, **tint** (a colour of your choice, multiplied in) and invert;
- **data maps** (roughness, metallic, occlusion, height …): brightness, contrast, gamma, levels and invert
  (invert turns a glossiness map into roughness);
- **packed maps** (ORM): the same, channel by channel (R occlusion, G roughness, B metallic);
- **normal maps**: strength (0 – 300 %) and *Flip green* (OpenGL ↔ DirectX).

The model changes as you drag (a 2K colour map in a few tens of milliseconds – only that texture is sent
to the graphics card). **Before** (hold) shows the original, **Reset** brings it back, **Copy / Paste**
carries the settings to another map. The original stays with the model – also in saved scenes, where the
settings can be changed later; exports write the adjusted texture, and **Save as…** writes it as a PNG
(the original file is not touched). The Textures window marks adjusted maps.

### Make PBR maps from a colour texture

Many models – AI models (Trellis, Hunyuan …), scans, downloads – come with a colour texture only.
**Make PBR maps…** (Model menu, the Textures window, or *Maps ▸ Make PBR maps from this picture* for a
picture in Sequences mode) guesses a **Normal**, **Height**, **Occlusion** and **Roughness** map from
the colour – with filters, no AI, in well under a second for a 2K texture:

- sliders for the relief strength, smoothing, *Ignore light / shade* (big bright and dark areas are not
  taken as relief), occlusion and roughness; *Invert* when the raised parts are the darker ones;
- the normal map as **OpenGL** (Blender, Unity, glTF) or **DirectX** (Unreal, 3ds Max);
- on a model it shows on the model while you change it (the PBR look is switched on), and
  **Respect the UV islands** stretches each island out past its edges before filtering – the filters
  never see the neighbouring islands or the empty background between them, so no seams along the
  island edges (on an AI texture with black gaps this cuts the false relief at the edges to a third);
- **Save maps…** writes `_Normal_GL` / `_Normal_DX`, `_Height` (16-bit), `_AO` and `_Roughness` PNGs
  and sets them on the model, so exports carry them.

It is a guess: the colour has the light baked in, dark is taken as low and bright as high. It works best
on flat, evenly lit surfaces (stone, concrete, bark, fabric, ground) and adds fine relief seen from a
middle distance – not real geometry. On AI models the cleanest result comes after **Retopo** (with *New UVs,
and bake* – it makes big tidy UV islands).

### LODs

**Model ▸ LODs…** (Ctrl+Shift+L) makes levels with fewer triangles – for Unreal (meshes with
translucent materials, mobile / VR projects, where Nanite does not help), Unity and others:

- **LODs** 2 – 8 (LOD0 is the model as it is) and the **share of triangles** for each level
  (100 / 50 / 25 / 12 % by default); the triangle count is shown next to each.
- **Make LODs**, then click **LOD0 … LODn** (in the LODs window or in the **Outliner**, O) to see
  each level in the view. Made LODs stay while the model is open – close and reopen the window,
  they are still there; moving or changing the model drops them. An FBX with LODs (`…_LODs.fbx`, or
  objects named `…_LOD0`, `_LOD1` …) opens showing LOD0, with the same buttons for the other levels. UV seams and sharp
  edges are kept (MeshLab's quadric edge collapse); **Keep open borders** keeps open edges in
  shape (when a low share cannot be reached that way, the borders are held but allowed to move). Only the first UV set is kept in LOD1 and up. Very low shares on models made of many
  small parts can lose pieces – check each level with Show.
- **Export…**: one **FBX with a LOD Group** – in Unreal tick *Import Mesh LODs* and all levels go
  into one Static Mesh – or **one FBX per level** (`Name_LOD0.fbx` …), for Unreal / 3ds Max,
  Blender, Maya or Unity; suggested Unreal screen sizes are shown. **Folder…** makes and exports
  LODs for every model in a folder.
- Needs the optional *LODs for 3D models* part (PyMeshLab, about 55 MB) – choose it in `install.bat`.

### Collision for Unreal

In the same window (**Model ▸ LODs and collision…**), **Collision for Unreal** adds simple collision
to the FBX: a **box**, **sphere** or **capsule** per object, a **convex hull** per object, or
**convex hulls per loose part** (parts smaller than a set share of the object are skipped). Hulls
keep at most the set number of points (8 – 255; 8 – 32 is usual). The shapes are shown as green
wire in the view. They are written as `UBX_` / `USP_` / `UCP_` / `UCX_<mesh>_01 …` meshes next to the
mesh – with LODs next to the LOD Group, named after LOD0 – which Unreal's importer turns into the
mesh's simple collision. Without LODs, Export writes the model with its collision
(`Name_collision.fbx`). Box, sphere and capsule work without PyMeshLab; convex hulls need it. The collision is also listed in the **Outliner**: tick / untick the *Collision* row to show or hide it, and untick a single shape to leave it out of the view and of the FBX.

### Scenes (Save scene)

**Save scene** (top bar, next to Open; **Ctrl+S** in 3D) keeps the whole 3D scene as it is now in one
**.exrscene** file: merged characters and where they stand, simple meshes (still editable), moves, turns,
Retopo, new UVs and baked textures, pivots, locks, hidden objects, the camera, the take and frame, In / Out
and markers, the camera views (0 … 9), the camera animation, the view crop and the background picture. Open it like any model (Open…, drag and drop, Recent) – it comes
back exactly so, and Ctrl+S then saves into the same file again (Save scene on the button asks for a name, for
a copy). The scene holds the models themselves, so it doesn't need the original files any more; textures
are inside too (a scene can be some tens of MB).

**Session (.exrv) or scene (.exrscene)?** A session is a small file for **pictures and sequences**: which
files, the look, A|B, grade, sound, In / Out, notes – the files themselves stay where they are. A scene is for
**3D** and holds the models themselves with everything done to them. In 3D, Save session saves a scene; older
3D session files still open.

A scene is EXR View's own file – for Unreal, Blender or 3ds Max use Export (FBX / GLB). Like a .blend or .max
file it can run code when opened, so open only scenes you or people you trust saved.

### Export and converting folders

**Export…** (in the top bar next to Open, Ctrl+E) writes **FBX** (7.4 binary – or text, if you tick it), **OBJ + MTL**, **GLB**, **glTF**, **USD**, **USDA** or
**USDZ**: the whole model, only the objects shown, the selected objects, or every object to its own file
(named after the object). Each object is written at its pivot (OBJ has no pivots: vertices stay where they
are); optionally every object is put at 0, 0, 0. Textures go along when the model has them – the original
files are copied next to the export (packed into GLB / USDZ). glTF is converted to Y-up metres; FBX is converted to the program it is for – Z up in centimetres (3ds Max,
Unreal), Z up in metres (Blender), Y up in centimetres (Maya) or Y up in metres (Unity) – so objects
import with no rotation and 100 % scale.

![An exported FBX in 3ds Max: at 0, 0, 0 with the pivot at the base, 100 % scale](docs/screenshots/EXRView_08.jpg)

![An exported FBX ("Z up, metres – Blender") in Blender: at 0, 0, 0, no rotation, scale 1](docs/screenshots/EXRView_07.jpg)

**Simple meshes** (the **Simple meshes** button next to Model, Shift+A for a box): box, plane, sphere, cylinder, cone and capsule –
quick stand-ins for checks, e.g. a table for a character to sit at. Sizes in the units shown (width, depth,
height, radius); it stands on the floor where the view looks. Move / turn / scale it with the gizmo – also in
an animated scene; double-click it for new sizes; Delete removes it.
Exports take them along (animated FBX / glTF as still meshes beside the skeleton).

**Merge another model…** (the **Merge** button next to Export, Ctrl+Shift+I): a second file – still or animated – goes into the open
model, e.g. two characters talking. Choose where it stands – in front of it (where it looks), behind it, on
its right or left (found from the character's left / right joints), where its file has it, or at 0, 0, 0
(its first frame's bottom centre, like Ctrl+B) – which way it looks (towards it, face to face; the way it
looks; or as in its file), the distance between them, which of its takes plays with the open model's takes and how many seconds later it starts. Units and up axis are matched. Export
then saves both in one file – animated FBX and glTF keep both skeletons; Ctrl+Z takes it out again. After
merging, move / turn it like any object (W / E / R, Shift for 15° steps).
When the merged character's animation is shorter than the open model's take, choose what it does after its
end: **holds its last pose**, **loops** or goes **Ping-Pong** (back and forth) – in the Merge window, or later:
select it ▸ Model menu ▸ *Merged animation – when it ends*. Export (animated FBX / glTF) keeps it.
A merged model can also be **deleted** later: select it and press Delete. A still one goes alone; an animated
one asks first and goes as a whole (all its parts with their animation), so no half character is left. The
files on the disk are not touched; Ctrl+Z brings it back.

**Convert a folder of 3D models…** (the **Convert folder** button next to Export, or the arrow next to Open – also without a model open):
every model in a folder (and its subfolders, if you like) written in another format in one go – FBX, OBJ,
GLB, glTF, USD / USDA / USDZ – with the same choices for all: which kinds of files to take (OBJ, FBX,
GLB / glTF, USD, others), FBX axes and units, **pivots** (keep, drop to origin like Ctrl+B, or each
object's bottom / centre / top / world origin), each object at 0, 0, 0, the units the files are in, and
the **simple fixes** (degenerate and duplicate faces, unused vertices). The subfolders are made again in
the output folder (by default *<folder>_converted*); files already there are skipped or replaced. A
progress bar and a list show each file (✓ converted, ✗ failed with the reason, – skipped); the list is
also saved as *convert_report.txt* in the output folder. Textures go along at full size.

### Asset previews

**Save view ▾ ▸ Asset preview…** (Ctrl+Shift+P) makes a square thumbnail of the model for an asset
library (Connecter and others pick up `Chair.png` next to `Chair.fbx`):

- **Size** 256 – 2048 px, **background** transparent, one colour or a gradient.
- **Angle**: 3/4 view from above (front right or left), front, or the current view.
- **Object fills the frame** crops to the object and centres it with a margin.
- **Model's base colour textures** shows the colour textures whatever map the viewport shows;
  the display mode (Shaded, Wire …) is taken from the 3D toolbar. Grid, axes, selection and pivots
  are left out.
- **Save preview** for the open model, or **Folder…** for every model in a folder (with subfolders):
  each one is opened, rendered and saved next to itself; models that already have a picture are
  skipped unless *Replace existing pictures* is ticked. A model's own texture is never replaced –
  the preview is then saved as `Name_preview.png`.
- **Pose** (animated models): the rest pose, the frame shown, or one picture per marker; the **PBR look** with
  the HDRI as background can be used too.

### Turntables

**Save view ▾ ▸ Turntable…** (Ctrl+Shift+T) renders the model going round:

- **Rotate**: the camera goes round and the light stays on the object (its dark side comes into
  view), or the object turns under a studio light that stays in place.
- **Length** in frames and fps (30 by default), **direction** (clockwise / counter-clockwise seen
  from above), **camera height** and the **start** angle (0° front, 90° right side).
- **Size** square (512 – 2048), 16:9 (HD, Full HD) or vertical 9:16; **background** transparent, one
  colour or a gradient; **object fills the frame** – one crop that holds the object in every frame.
- **Save as** any of: **MP4** (H.264), **animated GIF**, **animated WebP** (smaller, with real
  transparency), a **PNG sequence** (with transparency, for After Effects) and a **sprite sheet**
  (all frames in one picture, at most 8192 px, with a .txt listing columns, rows and fps).
  MP4 and GIF cannot be transparent – a transparent background becomes the background colour.
- Saved next to the model (`Chair_turntable.mp4`, `Chair_turntable.gif`, `Chair_turntable/` …) or in
  a chosen folder; **Folder…** renders a turntable for every model in a folder.
- The slider under the preview looks through the turn. GIF / WebP are made with Pillow (run `install.bat`
  again after updating), or with ffmpeg when Pillow is missing.
- **Animation** (animated models): the pose shown, the rest pose, or the animation played once or looped while
  it turns; the PBR look and HDRI background as in the viewport.

### Record view

**● Record…** on the animation bar (Ctrl+Shift+R) records the 3D view of an animated model: **PNG / JPEG
sequences**, **MP4** (H.264 / H.265) or **ProRes**, at the window size or a chosen one, for the whole take or
In – Out, optionally with a **burn-in** (time, frame, speed, fps, take). Stepped playback is recorded as shown.
MP4 / ProRes take the **sound** attached with ♪ (a checkbox; only at ×1 – a shorter sound is filled with silence).

## Tools for both modes

- **Performance panel** (📊 in the status bar, Ctrl+Shift+U): RAM (EXR View, its cache, the computer), CPU, GPU
  load, VRAM and temperature, disk reads. The numbers turn **orange / red** when they get high, and the whole
  panel (and the 📊 button) does too when the GPU gets hot (78 / 85 °C), VRAM is nearly full or the computer's
  RAM runs low (under 10 % / 5 % free). **Purge memory** (Ctrl+Alt+/, as in After Effects) empties the frame
  caches.
- **Work time** (⏱ in the status bar): how long you have worked on each sequence or model – it carries on when
  the file is opened again; projects, a list per day and CSV export. Kept in `%LOCALAPPDATA%\ExrView\worktime.json`.
- **Appearance** (Settings): theme (dark, dark grey, black), accent colour (or your own), how buttons
  that are on look (filled / accent frame / both), frames around buttons and lists, text size.
- **Settings** (right end of the second toolbar): RAM cache, threads, default frame rate; in 3D also the
  background, the largest texture size and the room for saved model checks.
- **Print and PDF**, **Export** and **Open Recent** work in both modes.

## Troubleshooting

- Run `run_debug.bat` to see error messages in a console window.
- Errors are also written to `exrview_error.log` in the program folder.
- To remove the file registration, run `unregister_exr.bat`.
- To uninstall, run `unregister_exr.bat`, then delete the folder and the desktop shortcut.

## How it works (for developers)

| File | Purpose |
|---|---|
| `core.py` | Sequence detection, frame loading (OpenImageIO, half-float) and a RAM cache. Worker threads always pick the most important missing frame: the playhead first, then forward, then a little behind. |
| `glyphs.py` | The transport buttons (`⏮ ◀| ◀ ▶ |▶ ⏭ ⏸`) drawn by the program, the same on every computer. |
| `color.py` | OCIO display/view transforms baked into a 65³ 3D LUT with a log2 shaper. |
| `exrview.py` | Qt UI (PySide6) and the OpenGL viewer (GLSL view transforms, checker compositing). |
| `grade.py` | Colour adjust: CDL maths, GLSL, the Look panel (inside Compose), .cube / .cdl files. |
| `packing.py` | Channel-packed maps (ORM …): layouts, extract, pack. |
| `rename.py` | Renaming sequences and files, with preview, copies and Undo. |
| `overlays.py` | Overlays, rulers and guides. |
| `meshcheck.py` | 3D model check and UV map. |
| `checker.py` | UV checker texture and its settings window. |
| `model_export.py` | Pivots, moving to the origin and exporting 3D models (FBX, OBJ, glTF / GLB, USD / USDZ). |
| `gizmo.py` | Move / rotate / scale gizmo in the 3D view. |
| `exporter.py` | Image export, 3D Save view, Print and PDF. |
| `video_export.py` | MP4 / MOV writing with ffmpeg, NVENC detection, 360° metadata. |
| `audio.py` | Sound: decoding with ffmpeg, playback with Qt Multimedia, the sound clock. |
| `model3d.py`, `view3d.py`, `fbxreader.py` | 3D model loading and drawing. |
| `pbr.py` | The PBR look: HDRI light, maps, ground shadow. |
| `compose.py` | Layers: sequences, videos and pictures composed over the open sequence (linear light), .exrlayers. |
| `aeexport.py` | Compose ▸ To AE…: writes an After Effects script (.jsx) that builds the same comp. |
| `texadjust.py` | Adjust a texture map: levels, colour, tint, invert, normal strength – non-destructive. |
| `pbrgen.py` | Make PBR maps: Normal, Height, Occlusion and Roughness guessed from a colour texture, UV islands respected. |
| `anim3d.py` | Animated models: skeleton, skinning, takes, the animation bar. |
| `gltf_anim.py`, `fbx_anim.py`, `fbx_bin.py` | Animated GLB / glTF and FBX export; FBX text → binary. |
| `retopo.py` | Retopology (Instant Meshes quads, simplified triangles) and baking the original onto it (Embree rays). |
| `uvunwrap.py`, `bake.py` | Auto UV (smart projection, xatlas, shape packing) and Bake (textures to another UV set). |
| `lods.py`, `collision.py` | LODs and Unreal collision. |
| `viewrec.py`, `turntable.py`, `preview.py` | Record view, turntables and asset previews. |
| `perf.py`, `worktime.py` | Performance panel and work time tracker. |
| `launcher/` | Source of `EXRView.exe` (see `launcher/BUILD.md`). |

Run it directly with: `python exrview.py [file_or_folder]`

## Third-party libraries

These are installed by `install.bat` from PyPI:

- [OpenImageIO](https://github.com/AcademySoftwareFoundation/OpenImageIO) (Apache-2.0)
- [OpenColorIO](https://github.com/AcademySoftwareFoundation/OpenColorIO) (BSD-3-Clause)
- [PySide6 / Qt](https://www.qt.io/qt-for-python) (LGPL-3.0)
- [PyOpenGL](https://github.com/mcfletch/pyopengl) (BSD-style)
- [NumPy](https://numpy.org) (BSD-3-Clause)
- [OpenCV](https://opencv.org) (Apache-2.0) – also reads the video files
- [imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg) (BSD-2-Clause) with its bundled [FFmpeg](https://ffmpeg.org) binary (GPL / LGPL), run as a separate program to write videos
- [assimp-py](https://pypi.org/project/assimp-py/) / [Assimp](https://github.com/assimp/assimp) (BSD-3-Clause)
- [usd-core / OpenUSD](https://github.com/PixarAnimationStudios/OpenUSD) (Tomorrow Open Source Technology License)
- [Pillow](https://python-pillow.org) (MIT-CMU) – GIF / WebP turntables
- [psutil](https://github.com/giampaolo/psutil) (BSD-3-Clause) – the performance panel
- [Instant Meshes](https://github.com/wjakob/instant-meshes) (BSD) via [pynanoinstantmeshes](https://pypi.org/project/pynanoinstantmeshes/) – Retopo quads
- [fast-simplification](https://github.com/pyvista/fast-simplification) (MIT) – Retopo triangles
- [Embree](https://github.com/RenderKit/embree) (Apache 2.0) via [embreex](https://github.com/trimesh/embreex) – baking for Retopo
- [xatlas](https://github.com/jpcy/xatlas) / [xatlas-python](https://github.com/mworchel/xatlas-python) (MIT) – Auto UV, optional (Python 3.10 – 3.13)
- [PyMeshLab](https://github.com/cnr-isti-vclab/PyMeshLab) / [MeshLab](https://www.meshlab.net) (GPL-3.0) – LODs; optional,
  installed only when chosen in `install.bat` and not part of EXR View's own (MIT) code

## Feedback

Found a bug or have an idea? Please open an [issue](https://github.com/cancelius/EXRView/issues).

## Author

[cancelius](https://github.com/cancelius) and [Claude](https://claude.ai) by Anthropic.

## License

MIT. See [LICENSE](LICENSE).
