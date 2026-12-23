"""Run inside Blender (never imported):  blender -b --factory-startup -P blender_wb.py -- scene.json scene.bin
Draws the carrier with its wires and modules with the WORKBENCH engine (no ray tracing: about a second per picture): smooth shading with a crease angle,
studio lighting, cavity shading, soft shadows, anti-aliasing. job.json lists the objects, the cameras and the output files."""
import array, bpy, json, math, sys
from mathutils import Matrix, Vector

jpath, bpath = sys.argv[sys.argv.index("--") + 1:][:2]
job = json.load(open(jpath))
blob = memoryview(open(bpath, "rb").read())
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
objs = []
off = 0
for o in job["objects"]:
    nv, nf = o["nv"], o["nf"]
    v = array.array("f"); v.frombytes(bytes(blob[off:off + nv * 12])); off += nv * 12
    f = array.array("i"); f.frombytes(bytes(blob[off:off + nf * 12])); off += nf * 12
    me = bpy.data.meshes.new(o["name"])
    me.vertices.add(nv); me.vertices.foreach_set("co", v)
    me.loops.add(nf * 3); me.loops.foreach_set("vertex_index", f)
    me.polygons.add(nf); me.polygons.foreach_set("loop_start", array.array("i", range(0, nf * 3, 3)))
    me.polygons.foreach_set("loop_total", array.array("i", [3] * nf)) if hasattr(me.polygons[0], "loop_total") else None
    me.polygons.foreach_set("use_smooth", [True] * nf)
    me.update(calc_edges=True)
    mat = bpy.data.materials.new(o["name"]); mat.diffuse_color = (*o["rgb"], 1.0); mat.specular_intensity = o.get("spec", 0.2); mat.roughness = o.get("rough", 0.5); mat.metallic = o.get("metal", 0.0)
    me.materials.append(mat)
    ob = bpy.data.objects.new(o["name"], me); sc.collection.objects.link(ob)
    bpy.context.view_layer.objects.active = ob
    try:                                           # keep sharp edges sharp: smooth only where faces meet at less than the crease angle
        ob.select_set(True)
        bpy.ops.object.shade_smooth_by_angle(angle=math.radians(o.get("crease", 38)))
        ob.select_set(False)
    except Exception:
        pass
    objs.append(ob)
bpy.context.view_layer.update()

sc.render.engine = "BLENDER_WORKBENCH"
sh = sc.display.shading
sh.light = "STUDIO"; sh.color_type = "MATERIAL"; sh.show_cavity = True; sh.cavity_type = "BOTH"
sh.cavity_ridge_factor = 0.9; sh.cavity_valley_factor = 1.4; sh.curvature_ridge_factor = 0.6; sh.curvature_valley_factor = 0.6
sh.show_shadows = True; sh.shadow_intensity = 0.45; sh.show_specular_highlight = True; sh.studiolight_rotate_z = math.radians(job.get("light_rot", -30))
sh.show_object_outline = False
sc.display.render_aa = "FXAA"
try:
    sc.display.render_aa = "16"
except Exception:
    pass
sc.render.film_transparent = False
bg = job.get("bg", [0.956, 0.937, 0.902])
w = bpy.data.worlds.new("w"); sc.world = w; w.color = bg
sc.view_settings.view_transform = "Standard"
sc.render.image_settings.file_format = "PNG"
sc.render.threads_mode = "FIXED"; sc.render.threads = int(job.get("threads", 4))

W, H = job["size"]
sc.render.resolution_x, sc.render.resolution_y = W, H
cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam")); sc.collection.objects.link(cam); sc.camera = cam
cam.data.type = "ORTHO"; cam.data.clip_end = 2000; cam.data.clip_start = 1
ctr = Vector(job["centre"])
for shot in job["shots"]:
    d = Vector(shot["dir"]).normalized()                 # from the object towards the camera
    up = Vector(shot.get("up", (0, 1, 0)))
    z = d; x = up.cross(z).normalized(); y = z.cross(x)
    R = Matrix((x, y, z)).transposed()
    cam.matrix_world = Matrix.Translation(ctr + z * 300) @ R.to_4x4()
    cam.data.ortho_scale = shot["scale"]
    sc.render.filepath = shot["out"]
    bpy.ops.render.render(write_still=True)
