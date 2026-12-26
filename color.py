"""
EXR View - colour: OCIO display/view transforms baked into a 3D LUT that the
GPU shader applies in real time (log2 shaper so HDR values keep detail).
"""
import os

import numpy as np

try:
    import PyOpenColorIO as OCIO
except Exception:  # OCIO not installed -> only built-in transforms
    OCIO = None

LUT_SIZE = 65
SHAPER_LO = -12.0   # stops: 2^-12 ~ 0.00024
SHAPER_HI = 8.0     # stops: 2^8 = 256


class OcioManager:
    def __init__(self):
        self.config = None
        self.source = ""
        self.error = None
        self.load_config(os.environ.get("OCIO", ""))

    def load_config(self, path=""):
        if OCIO is None:
            self.error = ("OpenColorIO is not installed. It may not be available yet for your Python version - "
                          "use Python 3.10-3.14, delete the venv folder and run install.bat again.")
            return False
        try:
            if path:
                cfg = OCIO.Config.CreateFromFile(path)
                self.source = path
            else:
                cfg = OCIO.Config.CreateFromFile("ocio://default")
                self.source = "ocio://default (built-in ACES studio config)"
            self.config = cfg
            self.error = None
            return True
        except Exception as e:
            self.error = str(e)
            return False

    @property
    def available(self):
        return self.config is not None

    def colorspaces(self):
        return list(self.config.getColorSpaceNames()) if self.config else []

    def displays(self):
        return list(self.config.getDisplays()) if self.config else []

    def views(self, display):
        return list(self.config.getViews(display)) if self.config else []

    def default_input(self):
        names = self.colorspaces()
        for want in ("Linear Rec.709 (sRGB)", "lin_rec709", "Utility - Linear - sRGB", "linear"):
            if want in names:
                return want
        try:
            return self.config.getColorSpace("scene_linear").getName()
        except Exception:
            return names[0] if names else ""

    def bake_lut(self, src, display, view):
        """Returns float32 array (N,N,N,3) indexed [b][g][r] for glTexImage3D."""
        n = LUT_SIZE
        t = OCIO.DisplayViewTransform(src=src, display=display, view=view)
        cpu = self.config.getProcessor(t).getDefaultCPUProcessor()
        x = np.linspace(0.0, 1.0, n, dtype=np.float64)
        lin = shaper_inverse(x).astype(np.float32)
        b, g, r = np.meshgrid(lin, lin, lin, indexing="ij")
        rgb = np.stack([r, g, b], axis=-1).reshape(-1, 3).astype(np.float32).copy()
        cpu.applyRGB(rgb)
        return np.ascontiguousarray(rgb.reshape(n, n, n, 3).astype(np.float32))


def shaper_inverse(x):
    """LUT coordinate 0..1 -> linear value (0 maps to exactly 0)."""
    lo = 2.0 ** SHAPER_LO
    return 2.0 ** (SHAPER_LO + x * (SHAPER_HI - SHAPER_LO)) - lo
