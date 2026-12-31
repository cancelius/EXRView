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
<i>Only the outside</i> on Auto / Yes – inner layers would tear holes. Tick <i>New UVs and bake</i> to carry the
textures and the surface detail (a normal map) over. The original stays, hidden.</li>
<li><b>UVs:</b> UV map shows them (overlaps red, the checker shows stretching); <b>Auto UV</b> makes new ones;
<b>Bake</b> moves the textures from the old UVs onto the new ones.</li>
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
