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
