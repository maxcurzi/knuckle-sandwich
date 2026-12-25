"""Turns the output of the CAD program into cad/robot.glb, the 3D model that the KnuckleSandwich studio shows.

    uv run python robots/dentist/cad/glb.py BUILT.json        BUILT.json comes from the CAD program (--built)

One node per part, named part:<name>, in millimetres with z up, as studio/VIEWS.md asks. Parts that exist several times share one shape.
Positions are stored in hundredths of a millimetre as 16-bit numbers, so the file stays small enough for the repository.
"""
import base64
import json
import re
import struct
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
UNIT = 0.01      # mm per step


def name(body):
    """tyres[0] -> tyres_1: ids of the studio have no brackets."""
    return re.sub(r"\[(\d+)\]", lambda m: f"_{int(m[1]) + 1}", body["id"].split("#")[1])


def matrix(body):
    m = np.array(body["matrix"], float).reshape(4, 4)
    return m if abs(m[3, :3]).sum() < 1e-9 else m.T


def write(built, out):
    blob, views, accessors, meshes, nodes, mesh_of, used = bytearray(), [], [], [], [], {}, {}
    materials = []

    def store(data, target, **more):
        while len(blob) % 4:
            blob.append(0)
        views.append(dict(buffer=0, byteOffset=len(blob), byteLength=data.nbytes, target=target, **({"byteStride": 8} if target == 34962 else {})))
        blob.extend(data.tobytes())
        accessors.append(dict(bufferView=len(views) - 1, **more))
        return len(accessors) - 1

    for b in built["bodies"]:
        colour = b.get("color") or "#c8b36a"
        if (b["shape"], colour) not in mesh_of:
            s = built["shapes"][b["shape"]]
            p = np.frombuffer(base64.b64decode(s["positions"]), "<f4").reshape(-1, 3)
            i = np.frombuffer(base64.b64decode(s["indices"]), "<u4")
            step = np.round(p / UNIT)
            assert abs(step).max() < 32767, b["id"]
            # corners that the faces do not share are merged: the studio works out its own normals
            corner, back = np.unique(step.astype("<i2"), axis=0, return_inverse=True)
            i = back.reshape(-1)[i].reshape(-1, 3)
            i = i[(i[:, 0] != i[:, 1]) & (i[:, 1] != i[:, 2]) & (i[:, 2] != i[:, 0])].reshape(-1)
            four = np.zeros((len(corner), 4), "<i2")
            four[:, :3] = corner
            at = store(four, 34962, componentType=5122, count=len(corner), type="VEC3", min=corner.min(0).tolist(), max=corner.max(0).tolist())
            small = len(corner) < 65535
            ix = store(i.astype("<u2" if small else "<u4"), 34963, componentType=5123 if small else 5125, count=len(i), type="SCALAR")
            rgb = [(int(colour[k:k + 2], 16) / 255) ** 2.2 for k in (1, 3, 5)]
            materials.append(dict(pbrMetallicRoughness=dict(baseColorFactor=[*np.round(rgb, 4).tolist(), 1], metallicFactor=0)))
            meshes.append(dict(primitives=[dict(attributes=dict(POSITION=at), indices=ix, material=len(materials) - 1)]))
            mesh_of[b["shape"], colour] = len(meshes) - 1
        m = matrix(b) @ np.diag([UNIT, UNIT, UNIT, 1])
        n = name(b)
        assert n not in used, n
        used[n] = 1
        nodes.append(dict(name=f"part:{n}", mesh=mesh_of[b["shape"], colour], matrix=np.round(m.T, 9).reshape(-1).tolist()))
    while len(blob) % 4:
        blob.append(0)
    head = dict(asset=dict(version="2.0", generator="cad/glb.py"), scene=0, scenes=[dict(nodes=list(range(len(nodes))))], nodes=nodes, meshes=meshes, materials=materials,
                accessors=accessors, bufferViews=views, buffers=[dict(byteLength=len(blob))], extensionsUsed=["KHR_mesh_quantization"], extensionsRequired=["KHR_mesh_quantization"])
    text = json.dumps(head, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    out.write_bytes(struct.pack("<III", 0x46546C67, 2, 28 + len(text) + len(blob)) + struct.pack("<II", len(text), 0x4E4F534A) + text + struct.pack("<II", len(blob), 0x004E4942) + bytes(blob))
    print(out.name, len(nodes), "parts", out.stat().st_size, "bytes")


if __name__ == "__main__":
    write(json.loads(Path(sys.argv[1]).read_text()), HERE / "robot.glb")
