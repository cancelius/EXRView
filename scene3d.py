"""Scenes (.exrscene): the open 3D model as it is now – merged characters, simple meshes, moves, retopo,
UVs, baked textures, pivots, locks, hidden objects, the camera and the animation bar – in one file that
opens again exactly so.

The file is the program's own objects, compressed (zlib). Like a .blend or .max file it can run code
when opened, so open only scenes you (or people you trust) saved."""
import os
import pickle
import zlib

MAGIC = b"EXRVIEW-SCENE 1\n"
EXT = ".exrscene"


def save(path, model, state, app_version=""):
    keep = model.__dict__.pop("scene_state", None)
    try:
        data = pickle.dumps({"app": app_version, "model": model, "state": state}, protocol=pickle.HIGHEST_PROTOCOL)
    finally:
        if keep is not None:
            model.scene_state = keep
    tmp = path + ".part"
    with open(tmp, "wb") as f:
        f.write(MAGIC)
        f.write(zlib.compress(data, 3))
    os.replace(tmp, path)                       # never a half-written scene in place of a good one
    return os.path.getsize(path)


def load(path):
    with open(path, "rb") as f:
        head = f.read(len(MAGIC))
        if head != MAGIC:
            raise ValueError("not an EXR View scene (or saved by a newer version)")
        d = pickle.loads(zlib.decompress(f.read()))
    m = d["model"]
    m.source_path = getattr(m, "source_path", None) or m.path
    m.path = path
    m.scene_state = d.get("state", {})
    m.scene_app = d.get("app", "")
    m.edited = False
    return m
