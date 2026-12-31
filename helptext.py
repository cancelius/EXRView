"""Short 'why and how to fix' notes for the render checks (NaN / fireflies, flicker)."""

NAN_FIREFLIES = """
<h3>NaN / Inf</h3>
<p><b>What it is:</b> a pixel with no number (NaN) or an endless one (Inf). Compositing turns it into a black or
white square, and blur, glow, motion blur or TAA / TSR spread it over the next frames.</p>
<p><b>Usual causes:</b> material maths that divides by zero or takes the root / power of a negative number;
broken normals or tangents (zero length, degenerate faces); values above 65 504 saved as half float (they
become Inf).</p>
<p><b>How to fix:</b></p>
<ul>
<li>The dots show <i>where</i> – find the object there and check its material: put a small minimum before a
division, a square root or a power (e.g. max(x, 0.0001)), clamp what can go negative.</li>
<li>Re-make the mesh normals / tangents (or fix it in Check model in 3D).</li>
<li>Very bright emissive or lights: lower them, or render to 32-bit float.</li>
<li>Only a few frames: re-render just those (the list has their numbers).</li>
<li>In compositing, a "remove NaN / clamp" step replaces the bad pixels – a patch, not a cure.</li>
</ul>
<h3>Negative values</h3>
<p>Usually small and harmless: from denoisers, sharpening, reconstruction filters with negative lobes
(Lanczos, Blackman-Harris) or colour conversions out of gamut. Clamp at 0 in compositing if they cause
dark rings; avoid strong sharpening; a Gaussian filter gives none.</p>
<h3>Fireflies</h3>
<p><b>What it is:</b> single pixels far brighter than everything around them – noise from light paths that
were found only once.</p>
<p><b>Usual causes:</b> too few samples; small, very bright lights or emissive surfaces; caustics through
glass or water; very glossy metal reflecting a bright spot; a sun hotspot in the HDRI.</p>
<p><b>How to fix (Unreal):</b></p>
<ul>
<li>Path Tracer: more samples per pixel, the denoiser on, and <i>Max Path Intensity</i> lower (Post Process
Volume ▸ Path Tracing) – it cuts the extreme paths.</li>
<li>Lumen: higher Final Gather and Reflection quality in the Post Process Volume; more Temporal samples in
Movie Render Queue.</li>
<li>Lights: a bigger Source Radius / softer source instead of a tiny bright one; tone down emissive
textures with extreme values.</li>
<li>Glass / water: turn off caustics or refraction from strong lights if they are not needed.</li>
<li>In compositing, a small median filter only on the found pixels hides the rest.</li>
</ul>
"""

FLICKER = """
<h3>Flicker and jumps in brightness</h3>
<p><b>Orange – flicker:</b> one frame brighter or darker than both neighbours. <b>Red – jump:</b> the
brightness changes and stays (a new render, other settings, a light switched, a cut).</p>
<p><b>Usual causes (Unreal):</b></p>
<ul>
<li><b>Auto exposure</b> (eye adaptation) reacting to the picture.</li>
<li><b>Lumen</b> GI / reflections not settled yet at the start of a shot or after a camera cut, or updating
when the camera moves.</li>
<li>Too few warm-up frames, so the temporal history (TSR / TAA, Lumen, Virtual Shadow Maps) starts empty.</li>
<li>Textures still streaming in, LODs popping, shadow caches rebuilding.</li>
<li>Frames rendered at different times / machines / engine versions, or with other settings.</li>
</ul>
<p><b>How to fix:</b></p>
<ul>
<li>Fixed exposure: Post Process Volume ▸ Exposure ▸ Metering Mode <i>Manual</i> (or the same min and max
EV).</li>
<li>Movie Render Queue: warm-up frames (Engine Warm Up Count, Render Warm Up Frames) and more Temporal
Sample Count.</li>
<li>Lumen: faster Scene Lighting / Final Gather Lighting Update Speed in the Post Process Volume.</li>
<li>Textures and LODs: a bigger streaming pool or fully loaded textures; a fixed LOD for the hero objects
(e.g. r.ForceLOD 0).</li>
<li>Re-render the marked frames, or the whole shot with one setup.</li>
<li>In compositing: a deflicker tool, or an exposure correction keyed from the numbers – <i>Copy as table</i>
gives them for a spreadsheet.</li>
</ul>
"""


MODEL_3D = """
<h2>3D models – why problems appear and how to fix them</h2>
<p>EXR View is a viewer with a few useful tools, not a 3D program: it checks a model, makes simple repairs, a
light retopology, new UVs and baked textures. Big fixes (closing large holes by hand, re-modelling, rigging)
belong in Blender, 3ds Max or Maya.</p>

<h3>Why models come with problems</h3>
<ul>
<li><b>AI-generated models</b> (Trellis, Hunyuan3D, Meshy …): one heavy, messy triangle mesh – many small loose
bits floating around, little holes, <b>inner layers</b> (a second skin inside the first), faces facing the wrong
way, no clean edges and often 500 000+ triangles. UVs are cut into hundreds of small islands.</li>
<li><b>Scans and photogrammetry:</b> holes where the camera did not see, noise, loose bits of the floor.</li>
<li><b>Files from other programs:</b> another up axis (Z up / Y up), other units (cm / m / inches), the pivot far
away from the object, duplicate or degenerate faces left from modelling, UVs missing or overlapping.</li>
<li><b>Animated characters:</b> parts that must not be cut or removed – the skin weights belong to each vertex, so
EXR View leaves out repairs that would tear them.</li>
</ul>

<h3>The order to prepare a model</h3>
<ol>
<li><b>Look and set it up:</b> Z-up / units (from file, cm, m …) so it stands upright at the right size.</li>
<li><b>Check model:</b> the list shows what is wrong; click a line and the problem is shown on the model.</li>
<li><b>Remove the rubbish first:</b> hide (H) or delete loose bits you do not want; <b>Fix ▸ Remove tiny loose
parts</b>, degenerate and duplicate faces, unused vertices; <b>Turn flipped faces round</b>.</li>
<li><b>Close big holes</b> in a 3D program if they matter – small ones Retopo closes by itself.</li>
<li><b>Retopo:</b> a new, light mesh (quads or triangles) over the heavy one. For AI and scan models keep
<i>Only the outside</i> on Auto / Yes – inner layers would tear holes. With <i>New UVs, and bake …</i> ticked (it
is by default) Retopo does it all in one go: the new mesh, new UVs and the textures plus the surface detail
(a normal map) baked over – no separate UV or Bake step is needed. The original stays, hidden; <b>Alt+R</b>
switches between the two.</li>
<li><b>UVs and Bake – only when needed:</b> after Retopo <b>UV map</b> just lets you look (overlaps red, the checker
shows stretching). <b>Auto UV</b> and <b>Bake</b> are for redoing the UVs or the bake alone (e.g. a bigger bake
size), after a Retopo made without <i>New UVs, and bake</i>, or for a model that skips Retopo but has poor UVs
(Auto UV makes new ones, Bake moves the textures from the old UVs onto them).</li>
<li><b>Drop to origin</b> (the base on the ground at 0, 0, 0) or <b>Move to 0, 0, 0</b>, a pivot where you want
it – only if the object needs it (a prop on the floor yes; a part of a scene in its place no).</li>
<li><b>Export</b> for the program it goes to (FBX for Unreal / 3ds Max / Blender / Maya / Unity – the axes and
units are converted, objects come in with 0° rotation and 100 % scale), or <b>Save scene</b> to go on later.</li>
</ol>

<h3>When the result is not good enough</h3>
<ul>
<li><b>Retopo tears holes or makes lumps:</b> remove the loose bits and inner layers first, then try again; set
<i>Only the outside</i> to Yes; ask for more faces.</li>
<li><b>Lost details:</b> more faces, or <i>Triangles</i> (keeps the shape closest) instead of quads; a bigger
bake size (2048 / 4096 px).</li>
<li><b>Sharp edges look soft:</b> raise <i>Keep sharp edges over</i>, or Fix ▸ Normals ▸ Auto smooth 30°.</li>
<li><b>Seams or smudges on the baked texture:</b> a bigger bake size; check the UV map for overlaps; Auto UV
again with more padding.</li>
<li><b>Black or dark faces:</b> flipped normals – Fix ▸ Turn flipped faces round.</li>
<li><b>Open edges, non-manifold edges, UV problems</b> that the Fix menu cannot repair: Blender (Mesh ▸ Clean Up,
Fill Holes, Merge by Distance) or 3ds Max (ProOptimizer, Cap Holes, STL Check).</li>
<li>Everything can be undone with <b>Ctrl+Z</b> (redone with Ctrl+Y); <b>Back to the file</b> starts again.
The file itself is never changed – only Export writes.</li>
</ul>
"""


def show(parent, title, html, QtCore, QtWidgets):
    dlg = QtWidgets.QDialog(parent)
    dlg.setWindowTitle(title)
    dlg.setWindowFlag(QtCore.Qt.WindowContextHelpButtonHint, False)
    lay = QtWidgets.QVBoxLayout(dlg)
    tb = QtWidgets.QTextBrowser()
    tb.setOpenExternalLinks(True)
    tb.setHtml(html)
    lay.addWidget(tb, 1)
    bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close)
    bb.rejected.connect(dlg.close)
    lay.addWidget(bb)
    dlg.resize(640, 620)
    dlg.show()
    return dlg


COMPOSE = """
<h2>Compose – layers over a sequence</h2>
<p>The open sequence is the <b>base</b>: it gives the canvas – the size, the number of frames and the frame
rate. Layers (sequences, videos, pictures) go over it, bottom to top as listed (the top row is drawn last).
It is a quick stack for checking and showing work, not a compositor.</p>

<h3>Typical uses</h3>
<ul>
<li><b>A character over a background</b> – the character sequence with alpha, Blend <i>Normal</i>.</li>
<li><b>Render passes put back together</b> – beauty as the base; emission or glow with <i>Add</i>; ambient
occlusion with <i>Multiply</i>; a light pass with <i>Add</i> and a lower opacity.</li>
<li><b>What changed between two renders</b> – the new render over the old one with <i>Difference</i>: black
where nothing changed.</li>
<li><b>A logo, a title or a watermark</b> – a single picture shows from its Offset to the end, or for
<i>Length</i> frames (<i>End here</i> ends it at the current frame); one smaller than the canvas keeps its own
size, centred (<i>Size: Center</i>).</li>
<li><b>Grading a single pass</b> – <i>Hue / Saturation / Color / Luminosity</i> with a solid-colour picture as
the layer tints or recolours everything below.</li>
</ul>

<h3>Text, subtitles and adjustment layers</h3>
<ul>
<li><b>Text</b> – type a title or a caption; any font installed in Windows, size, bold / italic, colour,
alignment, line spacing, an <i>outline</i>, a soft <i>shadow</i> and a <i>box</i> behind it. <i>Motion</i>:
<i>Roll up</i> runs it from below the picture to above it over the layer's time (end credits), <i>Crawl
left</i> runs it from right to left (a running line) – <i>takes … s</i> next to Motion sets the speed (more seconds = slower; it is the layer's Length). <i>Letters</i>: space between the letters. <i>✥ Move on the view</i> is on the Text tab too.</li>
<li><b>Subtitles…</b> – an .srt file: each line shows at its own time with the same style (Offset moves them
all; Fade softens every line). Lithuanian letters are read from UTF-8 or Windows-1257 files.</li>
<li><b>Adjust</b> – an adjustment layer changes everything below it: exposure, gamma, contrast, saturation,
hue, temperature, tint, lift. Its Opacity, Fade and time work as for any layer.</li>
<li><b>Look</b> (the top row) – the colour over the whole picture, after all layers (the old Grade):
temperature, tint, contrast, saturation, lift / gamma / gain, sepia, LUT and CDL (open or save). Ctrl+G or its
tick switches it off and on to compare before and after; <i>Also on B</i> for A|B compare.</li>
<li><b>Base ▸ Colour</b> – the open sequence's own colour, before the layers go over it.</li>
<li>The small <b>colour wheel</b> after a name switches that row's own colour off and on (before / after) without selecting the row; faint and crossed out = off. The same as <i>Colour on</i> in the Colour tab.</li>
<li><b>Colour</b> (a tab of every layer) – the same controls for <i>that layer alone</i>, before it is blended:
e.g. darken a too bright background plate or desaturate a logo, without touching the others. The list marks
such layers with “· colour”.</li>
<li>Text and subtitles move like any layer – with <b>✥ Move on the view</b> they snap to the picture's edges
and middle, the guides and the grid / thirds (Ctrl: no snapping).</li>
</ul>

<h3>The settings of a layer</h3>
<ul>
<li><b>Blend</b> – 28 modes grouped like After Effects; hover a mode in the list for what it does.</li>
<li><b>Opacity</b> – how much of the layer is used.</li>
<li><b>Start / End</b> – in the list, double-click a layer's Start or End and type the base frame. Start moves
the layer (Offset); End shortens it, or – past its last frame – holds its last frame until then (Length).
<i>Start here / End here</i> use the current frame, <i>From In / Out</i> the timeline's In and Out points.
Fades follow the layer's own Start and End, not the timeline's In / Out.</li>
<li><b>After the end</b> – what a layer does after its last frame: <i>Once</i> (gone), <i>Loop</i>,
<i>Ping-Pong</i> (back and forth) or <i>Hold</i> (its last frame stays). <b>Before the start</b> – when Offset
moves it later: not there yet, or <i>Hold the first frame</i> (it shows from the very beginning).</li>
<li><b>Fade In / Out</b> – frames from nothing to full opacity at the layer's start, and back to nothing at its
end (its last frame, or the end of the shot when it loops or holds). It multiplies the Opacity.</li>
<li><b>Freeze</b> – the layer shows one frame of its own the whole time (like Freeze Frame in After Effects);
<i>Freeze here</i> takes the frame that shows now.</li>
<li><b>Position and Scale</b> – X / Y in pixels of the base (right / down) and the size in %. Easier: turn on
<b>✥ Move on the view</b> and drag the selected layer on the picture (Shift: only across or only up / down);
a dashed outline shows where it is. <i>Reset</i> puts it back in the middle at 100 %.</li>
<li><b>Alpha</b> – <i>Auto</i> suits EXR and PNG. <i>Straight</i> for files saved with unpremultiplied colour
(dark or light fringes around the edges); <i>Ignore</i> makes the layer opaque.</li>
<li><b>Size</b> – when the layer is not the size of the base: <i>Fit</i> keeps its shape, <i>Center</i> keeps its
pixels, <i>Stretch</i> fills the canvas.</li>
<li><b>Solo</b> – only the solo layers are shown (without the base); the tick hides a layer.</li>
</ul>

<h3>Colour</h3>
<p>Everything is put together in <b>linear light</b>, like Nuke or After Effects in 32-bit: pictures and videos
in display colour (PNG, JPEG, MP4 …) are made linear first, and the result goes back to the base's encoding,
so the View settings stay right. In linear EXR values above 1 are normal; there the contrast modes (Overlay,
Soft Light …) and Divide act on them as AE 32-bit does – for renders Normal, Add, Multiply, Screen and
Difference are the usual ones.</p>

<h3>Where the work happens</h3>
<ul>
<li><b>The view</b> composes on the <b>graphics card</b>. Each layer loads into its own cache, like the base, so
changing a blend mode, the opacity, the order, the size or solo shows at once – nothing is loaded again.</li>
<li><b>Export</b> composes on the <b>CPU</b> with the same maths, always at full size – EXR, PNG, ProRes 4444
with alpha, MP4. Drawn shapes (Draw) go on top of the composed frames.</li>
</ul>

<h3>Memory and speed</h3>
<p><b>RAM (the cache)</b> – the RAM set at the bottom of the window is shared equally by the base, B (A|B
compare) and every layer. With 16 GB and five layers each gets about 2.7 GB. A short sequence may fit whole
and then plays in a loop with no loading; a long one keeps the frames around the playhead (mostly the ones
ahead) and loads the rest while playing. The length of a sequence never runs the memory out – it only decides
how much of it is held at once.</p>
<p><b>VRAM (graphics memory)</b> – only <i>one frame of each layer</i> is on the graphics card at a time,
whatever the length of the sequence: about <b>150 MB</b> for a 6K frame, 65 MB for 4K, 16 MB for Full HD
(a quarter of that with Proxy ½), plus two buffers the size of the base. 6K with ten layers needs about
2 GB; with Proxy ½ about 0.5 GB.</p>
<p>When the graphics memory is short, the layers are shown at <b>½, ¼ or less</b> by themselves and the status bar
says so – Export stays full size. If the graphics card still refuses (out of memory, or a very old driver
without float buffers), Compose moves to the <b>CPU</b> by itself: it looks the same, only changes take longer
to show, because the composed frames are made and cached again.</p>
<p><b>The disk</b> – while playing every layer reads its own files: five 6K EXR layers read five times as much
as one. From an NVMe drive this is fine; from a hard disk or a network drive playback slows down.</p>

<h3>When it does not play smoothly</h3>
<ol>
<li><b>Proxy ½ or ¼</b> – four or sixteen times less to read, cache and send to the graphics card. With
<i>Full when paused</i> a stopped frame is shown at full size anyway, layers included.</li>
<li><b>More RAM</b> for the cache (the RAM box at the bottom), if the computer has it free.</li>
<li><b>Let it cache</b> – play once (or wait a moment); the second time it comes from memory.</li>
<li><b>Hide the layers you do not need now</b> (the tick) – a hidden layer is not loaded while playing.</li>
<li><b>Put the sequences on a fast drive</b> (NVMe SSD), not a hard disk or the network.</li>
</ol>

<h3>Saving</h3>
<p><b>Save…</b> writes a small <b>.exrlayers</b> file (the paths and settings, no pictures). Open it like a sequence
(Open…, drag and drop) and the base and all layers come back. Files beside it are found even when the folder
was moved or copied to another computer.</p>
<h3>To After Effects</h3>
<p><b>To AE…</b> saves a script (.jsx). In After Effects run it with <i>File ▸ Scripts ▸ Run Script File…</i>: it
imports the files from where they are and builds the same comp – order, blend modes, opacity, fades, Start / End,
position, scale, timing (Loop, Ping-Pong, Hold, Freeze – frame-exact Time Remap), text and subtitles as AE text
layers, colour as Exposure / Hue-Saturation / Brightness &amp; Contrast. Temperature, tint, sepia, the text box and
the Look are not carried over (it lists them); for the Look save a .cube and use <i>Apply Color LUT</i>.</p>
"""
