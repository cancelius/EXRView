"""Small picture helpers that use OpenCV when it is installed and plain NumPy / Pillow otherwise
(OpenCV is an optional part: it comes with "Video files" and "3D models" in install.bat)."""
import io

import numpy as np

try:
    import cv2
except Exception:                  # noqa: BLE001
    cv2 = None


def _resize_axis(a, n, axis):
    """Resample one axis to n samples: box average when shrinking (like INTER_AREA), linear when growing."""
    m = a.shape[axis]
    if m == n:
        return a
    a = np.moveaxis(a, axis, 0).astype(np.float32, copy=False)
    if n < m:
        # integral along the axis, read at the fractional edges of each output cell
        c = np.concatenate([np.zeros((1,) + a.shape[1:], np.float64), np.cumsum(a, axis=0, dtype=np.float64)])
        edges = np.linspace(0.0, m, n + 1)
        i0 = np.floor(edges).astype(np.int64)
        fr = (edges - i0).reshape((-1,) + (1,) * (a.ndim - 1))
        i1 = np.minimum(i0 + 1, m)
        val = c[i0] + (c[i1] - c[i0]) * fr
        out = (val[1:] - val[:-1]) / (m / n)
    else:
        x = (np.arange(n) + 0.5) * (m / n) - 0.5
        x = np.clip(x, 0, m - 1)
        i0 = np.floor(x).astype(np.int64)
        i1 = np.minimum(i0 + 1, m - 1)
        fr = (x - i0).reshape((-1,) + (1,) * (a.ndim - 1)).astype(np.float32)
        out = a[i0] * (1 - fr) + a[i1] * fr
    return np.moveaxis(out.astype(np.float32), 0, axis)


def resize(a, w, h):
    """a (h, w[, c]) of any number type -> (h, w[, c]) of the same type."""
    a = np.asarray(a)
    if a.shape[1] == w and a.shape[0] == h:
        return a
    if cv2 is not None and (a.ndim == 2 or a.shape[2] <= 4) and a.dtype != np.float16:
        interp = cv2.INTER_AREA if a.shape[1] > w else cv2.INTER_LINEAR
        r = cv2.resize(a, (int(w), int(h)), interpolation=interp)
        return r[:, :, None] if (a.ndim == 3 and r.ndim == 2) else r
    out = _resize_axis(_resize_axis(a, int(h), 0), int(w), 1)
    if np.issubdtype(a.dtype, np.integer):
        info = np.iinfo(a.dtype)
        out = np.clip(np.rint(out), info.min, info.max)
    return out.astype(a.dtype)


def png_bytes(a):
    """RGB(A) or grey uint8 / uint16 array -> PNG file bytes."""
    a = np.asarray(a)
    if cv2 is not None:
        if a.ndim == 3 and a.shape[2] >= 3:
            a = cv2.cvtColor(a, cv2.COLOR_RGBA2BGRA if a.shape[2] == 4 else cv2.COLOR_RGB2BGR)
        ok, buf = cv2.imencode(".png", a)
        if ok:
            return buf.tobytes()
    from PIL import Image
    if a.ndim == 3 and a.shape[2] == 1:
        a = a[:, :, 0]
    im = Image.fromarray(a)
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()
