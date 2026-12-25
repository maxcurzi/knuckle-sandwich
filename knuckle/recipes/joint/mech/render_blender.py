"""Run inside Blender:  blender -b -P render_blender.py -- job.json      (see render.py)
job: {glb, out, view: {az, el, lens, pad, up, shift, fstop}, explode: {node: [dx,dy,dz]}, section: null | "half" | "quarter", hide: [prefix], size, samples, threads, sweep, key, fill, lines, table}
sweep: paper colour (sRGB hex) of the backdrop, or null for none.  Some system builds of Blender have no denoiser, so render.py draws at twice the size and scales down."""
import array, bpy, json, math, struct, sys
from mathutils import Matrix, Vector

job = json.load(open(sys.argv[sys.argv.index("--") + 1]))
S = 0.01
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene


PRINTED = {"bread", "lettuce", "patty", "cheese", "cheese2", "tomato", "accent", "planet", "metal_print"}


def layer_lines(mat, pitch=0.2):
    """Fine ribs along the joint axis, as a 0.2 mm layer print has them, and the sheen that goes with them."""
    nt = mat.node_tree; N, L = nt.nodes.new, nt.links.new; bsdf = nt.nodes["Principled BSDF"]
    bsdf.inputs["Roughness"].default_value = 0.42; bsdf.inputs["Coat Weight"].default_value = 0.12; bsdf.inputs["Coat Roughness"].default_value = 0.35
    geo = N("ShaderNodeNewGeometry"); sep = N("ShaderNodeSeparateXYZ"); L(geo.outputs["Position"], sep.inputs[0])
    m = N("ShaderNodeMath"); m.operation = "MULTIPLY"; m.inputs[1].default_value = 2 * math.pi / (pitch * S); L(sep.outputs["Z"], m.inputs[0])
    w = N("ShaderNodeMath"); w.operation = "SINE"; L(m.outputs[0], w.inputs[0])
    b = N("ShaderNodeBump"); b.inputs["Strength"].default_value = 0.35; b.inputs["Distance"].default_value = 0.010 * S; L(w.outputs[0], b.inputs["Height"]); L(b.outputs[0], bsdf.inputs["Normal"])


def srgb(h):
    c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c] + [1.0]


def load(path):
    """Reader for our own GLB files (float positions, one material per primitive). Blender's importer needs numpy, which a system Blender may lack."""
    raw = open(path, "rb").read()
    n = struct.unpack_from("<I", raw, 12)[0]; g = json.loads(raw[20:20 + n]); blob = memoryview(raw)[28 + n:]
    mats = []
    for m in g["materials"]:
        q = bpy.data.materials.new(m["name"]); q.use_nodes = True; p = m["pbrMetallicRoughness"]; s = q.node_tree.nodes["Principled BSDF"].inputs
        s["Base Color"].default_value = p["baseColorFactor"]; s["Metallic"].default_value = p["metallicFactor"]; s["Roughness"].default_value = p["roughnessFactor"]
        if m["name"] in PRINTED and job.get("lines", True):
            layer_lines(q)
        elif m["name"] == "aluminium":
            s["Roughness"].default_value = 0.24; s["Anisotropic"].default_value = 0.5
        mats.append(q)

    def acc(i, fmt):
        a = g["accessors"][i]; v = g["bufferViews"][a["bufferView"]]; o = v.get("byteOffset", 0) + a.get("byteOffset", 0)
        return blob[o:o + v["byteLength"]].cast("B").cast(fmt), a
    meshes = []
    for m in g["meshes"]:
        prims = []
        for p in m["primitives"]:
            pos, a = acc(p["attributes"]["POSITION"], "f"); ix, b = acc(p["indices"], "H" if g["accessors"][p["indices"]]["componentType"] == 5123 else "I")
            me = bpy.data.meshes.new(m["name"]); nt = b["count"] // 3
            me.vertices.add(a["count"]); me.vertices.foreach_set("co", pos)
            me.loops.add(b["count"]); me.loops.foreach_set("vertex_index", array.array("i", ix))
            me.polygons.add(nt); me.polygons.foreach_set("loop_start", array.array("i", range(0, b["count"], 3)))
            me.polygons.foreach_set("use_smooth", [True] * nt); me.materials.append(mats[p["material"]]); me.update(calc_edges=True); prims.append(me)
        meshes.append(prims)
    out = []
    for nd in g["nodes"]:
        M = nd.get("matrix"); M = Matrix([M[i::4] for i in range(4)]) if M else Matrix.Identity(4)
        for me in meshes[nd["mesh"]]:
            o = bpy.data.objects.new(nd["name"], me); sc.collection.objects.link(o); out.append((nd["name"], o, M))
    return out


objs = []
for name, o, M in load(job["glb"]):
    d = job.get("explode", {}).get(name, (0, 0, 0))
    o.matrix_world = Matrix.Scale(S, 4) @ Matrix.Translation(Vector(d)) @ M
    o.hide_render = any(name.startswith(h) for h in job.get("hide", []))
    objs.append(o)
bpy.context.view_layer.update()

sec = job.get("section")
if sec:
    for mat in bpy.data.materials:
        if not mat.use_nodes:
            continue
        nt = mat.node_tree; out = next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL"); bsdf = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
        col = bsdf.inputs["Base Color"].default_value
        if mat.name.split(".")[0] in job.get("solid", []):
            continue
        N = nt.nodes.new; L = nt.links.new
        geo = N("ShaderNodeNewGeometry"); sep = N("ShaderNodeSeparateXYZ"); L(geo.outputs["Position"], sep.inputs[0])
        a = N("ShaderNodeMath"); a.operation = "GREATER_THAN"; a.inputs[1].default_value = 0.0; L(sep.outputs["X"], a.inputs[0])
        test = a
        if sec == "quarter":
            b = N("ShaderNodeMath"); b.operation = "LESS_THAN"; b.inputs[1].default_value = 0.0; L(sep.outputs["Y"], b.inputs[0])
            c = N("ShaderNodeMath"); c.operation = "MULTIPLY"; L(a.outputs[0], c.inputs[0]); L(b.outputs[0], c.inputs[1]); test = c
        em = N("ShaderNodeEmission"); em.inputs["Color"].default_value = [min(1, x * 0.80 + 0.02) for x in col[:3]] + [1]; em.inputs["Strength"].default_value = 0.9
        face = N("ShaderNodeMixShader"); L(geo.outputs["Backfacing"], face.inputs[0]); L(bsdf.outputs[0], face.inputs[1]); L(em.outputs[0], face.inputs[2])
        tr = N("ShaderNodeBsdfTransparent"); mix = N("ShaderNodeMixShader"); L(test.outputs[0], mix.inputs[0]); L(face.outputs[0], mix.inputs[1]); L(tr.outputs[0], mix.inputs[2]); L(mix.outputs[0], out.inputs["Surface"])

vis = [o for o in objs if not o.hide_render]
pts = [o.matrix_world @ Vector(c) for o in vis for c in o.bound_box]
lo = Vector([min(p[i] for p in pts) for i in range(3)]); hi = Vector([max(p[i] for p in pts) for i in range(3)])
ctr = (lo + hi) / 2; rad = (hi - lo).length / 2
v = job["view"]; az, el = math.radians(v["az"]), math.radians(v["el"])
up = Vector(v.get("up", (0, 0, 1))).normalized()
# view direction in a frame whose vertical is `up`
e1 = up.orthogonal().normalized() if abs(up.z) < 0.9 else Vector((1, 0, 0))
e2 = up.cross(e1).normalized()
d = (math.cos(el) * math.cos(az)) * e1 + (math.cos(el) * math.sin(az)) * e2 + math.sin(el) * up
cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam")); sc.collection.objects.link(cam); sc.camera = cam
cam.data.lens = v.get("lens", 85); cam.data.clip_end = 1000
z = d.normalized(); x = up.cross(z).normalized(); y = z.cross(x)
R = Matrix((x, y, z)).transposed()
W, H = job.get("size", [1400, 1000]); sc.render.resolution_x, sc.render.resolution_y = W, H
asp = W / H; half = math.atan(cam.data.sensor_width / 2 / cam.data.lens)
tx = math.tan(half) * (1 if asp >= 1 else asp); ty = tx / asp
rel = [R.transposed() @ (p - ctr) for p in pts]
dist = max(max(abs(p.x) / tx, abs(p.y) / ty) + p.z for p in rel) * v.get("pad", 1.06)
cam.matrix_world = Matrix.Translation(ctr + z * dist) @ R.to_4x4()
cam.data.shift_y = v.get("shift", 0.0)
if v.get("fstop"):                                                  # focus on the front of the part, as a photographer would
    near = max(p.z for p in rel)
    cam.data.dof.use_dof = True; cam.data.dof.focus_distance = dist - near * 0.55; cam.data.dof.aperture_fstop = v["fstop"]

# ---------------------------------------------------------------- studio: a paper sweep, one big soft key light, a strip to draw the edge, a weak fill
flat = (z - up * z.dot(up)).normalized()                            # towards the camera, along the floor
side = up.cross(flat).normalized()
low = min(p.dot(up) for p in pts); foot = ctr - up * (ctr.dot(up) - low)
if job.get("sweep"):
    f0, back, arc, tall, wide = 9 * rad, 2.6 * rad, 2.2 * rad, 14 * rad, 26 * rad; n = 40
    prof = [(f0, 0.0)] + [(-back - arc * math.sin(t), arc * (1 - math.cos(t))) for t in [math.pi / 2 * i / n for i in range(n + 1)]] + [(-back - arc, tall)]
    vs, fs = [], []
    for a, b in prof:
        for s_ in (-1, 1):
            vs.append(foot + flat * a + up * (b - v.get("drop", 0.0) * rad) + side * s_ * wide)
    for i in range(len(prof) - 1):
        fs.append((2 * i, 2 * i + 1, 2 * i + 3, 2 * i + 2))
    me = bpy.data.meshes.new("sweep"); me.from_pydata([tuple(q) for q in vs], [], fs); me.polygons.foreach_set("use_smooth", [True] * len(fs)); me.update()
    o = bpy.data.objects.new("sweep", me); sc.collection.objects.link(o)
    q = bpy.data.materials.new("paper"); q.use_nodes = True; b = q.node_tree.nodes["Principled BSDF"].inputs; b["Base Color"].default_value = srgb(job["sweep"]); b["Roughness"].default_value = 0.9; b["Specular IOR Level"].default_value = 0.15
    me.materials.append(q)


if job.get("table"):                                                # table top under the cradle: {y: height of the top, z: front edge}, mm
    t = job["table"]; x0, y0, z0, y1, z1 = -170 * S, (t["y"] - 22) * S, (t["z"] - 260) * S, t["y"] * S, t["z"] * S
    bpy.ops.mesh.primitive_cube_add(size=1, location=(0, (y0 + y1) / 2, (z0 + z1) / 2)); o = bpy.context.object; o.scale = (-2 * x0, y1 - y0, z1 - z0)
    b = o.modifiers.new("round", "BEVEL"); b.width = 1.2 * S; b.segments = 3; bpy.ops.object.modifier_apply(modifier="round")
    q = bpy.data.materials.new("table"); q.use_nodes = True; b = q.node_tree.nodes["Principled BSDF"].inputs; b["Base Color"].default_value = srgb("#C9A574"); b["Roughness"].default_value = 0.55
    o.data.materials.append(q)


def area(dirv, sx, sy, power, col=(1, 1, 1), far=3.4):
    """Rectangular light. dirv is (right, up, towards the camera)."""
    l = bpy.data.lights.new("a", "AREA"); l.shape = "RECTANGLE"; l.size = sx * rad; l.size_y = sy * rad; l.energy = power * rad * rad; l.color = col
    o = bpy.data.objects.new("a", l); sc.collection.objects.link(o)
    p = ctr + (side * dirv[0] + up * dirv[1] + flat * dirv[2]).normalized() * rad * far
    o.matrix_world = Matrix.Translation(p) @ (ctr - p).to_track_quat("-Z", "Y").to_matrix().to_4x4()


key = job.get("key", 1.0)
area((-1.15, 0.95, 0.6), 2.0, 2.0, 200 * key, (1.0, 0.97, 0.93))
area((1.35, 0.5, -0.45), 0.8, 3.2, 150 * key, (0.88, 0.94, 1.0))
area((0.9, 0.25, 1.3), 2.2, 2.2, 26 * key * job.get("fill", 1.0))
w = bpy.data.worlds.new("w"); sc.world = w; w.use_nodes = True
w.node_tree.nodes["Background"].inputs[0].default_value = (0.93, 0.95, 1.0, 1); w.node_tree.nodes["Background"].inputs[1].default_value = 0.22 * key
sc.render.engine = "CYCLES"; sc.cycles.device = "CPU"; sc.cycles.samples = job.get("samples", 40)
try:
    sc.cycles.denoiser = "OPENIMAGEDENOISE"; sc.cycles.use_denoising = True
except TypeError:
    sc.cycles.use_denoising = False
sc.cycles.use_adaptive_sampling = True; sc.cycles.adaptive_threshold = 0.03
sc.cycles.max_bounces = 5; sc.cycles.diffuse_bounces = 3; sc.cycles.transparent_max_bounces = 48; sc.cycles.sample_clamp_indirect = 2.0; sc.cycles.caustics_reflective = False; sc.cycles.caustics_refractive = False
sc.render.threads_mode = "FIXED"; sc.render.threads = job.get("threads", 6)
try:
    sc.view_settings.view_transform = "Khronos PBR Neutral"         # made for product pictures: keeps the plastic's own colours
except TypeError:
    sc.view_settings.view_transform = "Standard"
sc.view_settings.exposure = job.get("exposure", -0.25)
sc.render.film_transparent = bool(job.get("transparent")); sc.render.filepath = job["out"]; sc.render.image_settings.file_format = "PNG"
bpy.ops.render.render(write_still=True)
