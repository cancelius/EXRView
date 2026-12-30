"""FBX 7.4 binary from the FBX text EXR View writes.

The writers make FBX as text (easy to read and check); this turns that text into the binary form, which
every program reads – Blender reads only binary FBX. The text is EXR View's own, so the parser knows its
shapes; the type of each value (32 / 64-bit integer, double, float, string, bool) comes from the rules below,
as the FBX SDK writes them."""
import re
import struct
import zlib

import numpy as np

# arrays by node name: 'd' double, 'f' float, 'i' int32, 'l' int64
ARRAY_TYPES = {"Vertices": "d", "Normals": "d", "UV": "d", "Weights": "d", "Transform": "d", "TransformLink": "d",
               "Matrix": "d", "Binormals": "d", "Tangents": "d", "Colors": "d",
               "PolygonVertexIndex": "i", "UVIndex": "i", "Materials": "i", "Indexes": "i", "Edges": "i",
               "KeyAttrFlags": "i", "KeyAttrRefCount": "i", "NormalsIndex": "i",
               "KeyTime": "l", "KeyValueFloat": "f", "KeyAttrDataFloat": "f"}
INT32_FIELDS = {"Version", "FBXHeaderVersion", "FBXVersion", "GeometryVersion", "Count", "TypedIndex", "MultiLayer",
                "NbPoseNodes", "KeyVer", "EncryptionType", "Year", "Month", "Day", "Hour",
                "Minute", "Second", "Millisecond"}
INT64_FIELDS = {"RootNode", "Node", "LocalTime", "ReferenceTime"}
DOUBLE_FIELDS = {"Default", "Link_DeformAcuracy"}
BOOL_FIELDS = {"Shading"}
P_INT = {"int", "Integer", "enum", "bool", "Bool", "Visibility Inheritance"}
P_INT64 = {"KTime", "ULongLong"}
P_STRING = {"KString", "object", "DateTime", "Compound", "Reference"}
CLASSES = {"Model", "Geometry", "Material", "Texture", "Video", "Deformer", "SubDeformer", "NodeAttribute", "Pose",
           "AnimStack", "AnimLayer", "AnimCurveNode", "AnimCurve", "Scene"}

ALWAYS_SENTINEL = {"AnimationStack", "AnimationLayer"}     # these end with a null record even when empty
_TOKEN = re.compile(r'\s*("(?:[^"]*)"|[^,]+)\s*(?:,|$)')

# the fixed time / ids Blender writes too (the SDK's check ties FileId to CreationTime)
_HEAD = b"Kaydara FBX Binary  \x00\x1a\x00"
_TIME_ID = "1970-01-01 10:00:00:000"
_FILE_ID = b"\x28\xb3\x2a\xeb\xb6\x24\xcc\xc2\xbf\xc8\xb0\x2a\xa9\x2b\xfc\xf1"
_FOOT_ID = b"\xfa\xbc\xab\x09\xd0\xc8\xd4\x66\xb1\x76\xfb\x83\x1c\xf7\x26\x7e"
_FOOT_MAGIC = b"\xf8\x5a\x8c\x6a\xde\xf5\xd9\x7e\xec\xe9\x0c\xe3\x75\x8f\x29\x0b"


class Node:
    __slots__ = ("name", "props", "children")

    def __init__(self, name, props=None):
        self.name, self.props, self.children = name, list(props or []), []

    def add(self, name, *props):
        n = Node(name, props)
        self.children.append(n)
        return n


def _tokens(s):
    out, pos = [], 0
    s = s.strip()
    while pos < len(s):
        m = _TOKEN.match(s, pos)
        if not m or m.end() == pos:
            break
        out.append(m.group(1).strip())
        pos = m.end()
    return out


def _is_int(t):
    return re.fullmatch(r"[-+]?\d+", t) is not None


def _num(t):
    return int(t) if _is_int(t) else float(t)


def _string(t, swap):
    v = t[1:-1]
    if swap and "::" in v:
        cls, _, nm = v.partition("::")
        if cls in CLASSES:
            v = nm + "\x00\x01" + cls          # binary FBX: "name\0\1Class"
    return ("S", v)


def _typed(name, toks, in_objects):
    """[(type char, value)] for the values of one line."""
    out = []
    if name == "P":                           # P: "name", "type", "label", "flags", values...
        ptype = toks[1][1:-1] if len(toks) > 1 else ""
        for k, t in enumerate(toks):
            if t.startswith('"'):
                out.append(_string(t, False))
            elif ptype in P_INT:
                out.append(("I", int(float(t))))
            elif ptype in P_INT64:
                out.append(("L", int(float(t))))
            else:
                out.append(("D", float(t)))
        return out
    for k, t in enumerate(toks):
        if t.startswith('"'):
            out.append(_string(t, in_objects or name in ("TextureName", "Media", "Document")))
        elif name == "C" or (in_objects and k == 0) or name in INT64_FIELDS or (name == "Document" and k == 0):
            out.append(("L", int(t)))
        elif name in BOOL_FIELDS or t in ("T", "F", "Y", "N"):
            out.append(("C", t in ("T", "Y", "1")))
        elif name in INT32_FIELDS:
            out.append(("I", int(float(t))))
        elif name in DOUBLE_FIELDS:
            out.append(("D", float(t)))
        else:
            v = _num(t)
            out.append(("I", v) if isinstance(v, int) and -2 ** 31 <= v < 2 ** 31 else
                       ("L", v) if isinstance(v, int) else ("D", v))
    return out


def parse(text):
    """The FBX text as a list of top-level Nodes."""
    root = Node("")
    stack = [root]
    array_node = None
    for raw in text.split("\n"):
        line = raw.strip()
        if not line or line.startswith(";"):
            continue
        if line == "}":
            if array_node is not None and stack[-1] is array_node:
                array_node = None
            stack.pop()
            continue
        name, _, rest = line.partition(":")
        name = name.strip()
        rest = rest.strip()
        if array_node is not None and name == "a" and stack[-1] is array_node:
            typ = ARRAY_TYPES.get(array_node.name, "d")
            vals = np.array([v for v in rest.split(",") if v.strip()], np.float64) if rest else np.zeros(0)
            array_node.props = [(typ, vals)]
            continue
        opens = rest.endswith("{")
        if opens:
            rest = rest[:-1].strip()
        if rest.startswith("*"):               # an array: "*N {" then "a: ..."
            n = Node(name, [(ARRAY_TYPES.get(name, "d"), np.zeros(0))])
            stack[-1].children.append(n)
            stack.append(n)
            array_node = n
            continue
        in_objects = len(stack) == 2 and stack[1].name == "Objects"
        n = Node(name, _typed(name, _tokens(rest), in_objects) if rest else [])
        stack[-1].children.append(n)
        if opens:
            stack.append(n)
    return root.children


# ------------------------------------------------------------------ binary
def _prop_bytes(typ, v):
    if typ == "C":
        return b"C" + struct.pack("<?", bool(v))
    if typ == "I":
        return b"I" + struct.pack("<i", int(v))
    if typ == "L":
        return b"L" + struct.pack("<q", int(v))
    if typ == "D":
        return b"D" + struct.pack("<d", float(v))
    if typ == "F":
        return b"F" + struct.pack("<f", float(v))
    if typ in ("S", "R"):
        b = v.encode("utf-8") if isinstance(v, str) else bytes(v)
        return typ.encode() + struct.pack("<I", len(b)) + b
    dt = {"d": "<f8", "f": "<f4", "i": "<i4", "l": "<i8", "b": "?"}[typ]
    a = np.ascontiguousarray(np.asarray(v).astype(dt))
    data = a.tobytes()
    enc = 0
    if len(data) > 128:
        z = zlib.compress(data, 6)
        if len(z) < len(data):
            data, enc = z, 1
    return typ.encode() + struct.pack("<III", a.size, enc, len(data)) + data


def _write_node(out, n):
    start = len(out)
    props = b"".join(_prop_bytes(t, v) for t, v in n.props)
    name = n.name.encode("utf-8")
    out += b"\0" * 12 + struct.pack("<B", len(name)) + name + props
    if n.children or not n.props or n.name in ALWAYS_SENTINEL:
        for c in n.children:
            _write_node(out, c)
        out += b"\0" * 13
    struct.pack_into("<III", out, start, len(out), len(n.props), len(props))


def _header_nodes(creator):
    h = Node("FBXHeaderExtension")
    h.add("FBXHeaderVersion", ("I", 1003))
    h.add("FBXVersion", ("I", 7400))
    h.add("EncryptionType", ("I", 0))
    ts = h.add("CreationTimeStamp")
    for k, v in (("Version", 1000), ("Year", 1970), ("Month", 1), ("Day", 1), ("Hour", 10), ("Minute", 0),
                 ("Second", 0), ("Millisecond", 0)):
        ts.add(k, ("I", v))
    h.add("Creator", ("S", creator))
    return [h, Node("FileId", [("R", _FILE_ID)]), Node("CreationTime", [("S", _TIME_ID)]),
            Node("Creator", [("S", creator)])]


def to_binary(text, creator="EXR View"):
    """The bytes of a binary FBX 7.4 with what the text holds."""
    nodes = [n for n in parse(text) if n.name not in ("FBXHeaderExtension", "FileId", "CreationTime", "Creator")]
    out = bytearray(_HEAD + struct.pack("<I", 7400))
    for n in _header_nodes(creator) + nodes:
        _write_node(out, n)
    out += b"\0" * 13
    out += _FOOT_ID
    pad = ((len(out) + 15) & ~15) - len(out)
    out += b"\0" * (pad or 16)
    out += struct.pack("<I", 7400) + b"\0" * 120 + _FOOT_MAGIC
    return bytes(out)


def write(path, lines_or_text, binary=True):
    """Write FBX text (a string or its lines) to path, as binary (default) or as the text itself."""
    text = lines_or_text if isinstance(lines_or_text, str) else "\n".join(lines_or_text) + "\n"
    if binary:
        with open(path, "wb") as f:
            f.write(to_binary(text))
    else:
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
