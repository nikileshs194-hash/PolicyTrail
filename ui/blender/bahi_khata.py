"""Build the PolicyTrail hero model: a bahi-khata (the red cloth Budget folder) tied with a marigold
cord, six speech pages peeking from the top edge, a gold medallion on the flap.

Run headless from the repository root:
    blender -b -P ui/blender/bahi_khata.py -- <out_dir>

Writes <out_dir>/bahi-khata.glb (used by the WebGL hero) and <out_dir>/bahi-khata.png and
bahi-khata.webp-ready PNG renders (used as the static fallback when WebGL or motion is off).
The State Emblem that the real folder carries is deliberately left off: a plain medallion stands in.
"""

import math
import os
import sys

import bpy
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
OUT = os.path.abspath(argv[0] if argv else "ui/public/models")
os.makedirs(OUT, exist_ok=True)

# ----------------------------------------------------------------------------- scene reset
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene

W, H, T = 1.5, 2.0, 0.24  # folder width (x), height (z), thickness (y); front faces -Y


def srgb(h):
    h = h.lstrip("#")
    c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return (*lin, 1.0)


def material(name, color, rough, metal=0.0, sheen=0.0, sheen_tint="#ffffff", coat=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = srgb(color)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    if sheen and "Sheen Weight" in b.inputs:
        b.inputs["Sheen Weight"].default_value = sheen
        b.inputs["Sheen Tint"].default_value = srgb(sheen_tint)
    if coat and "Coat Weight" in b.inputs:
        b.inputs["Coat Weight"].default_value = coat
    return m


def weave(m, scale=420.0, strength=0.35):
    """Fine woven-cloth bump for the still render (the web scene adds its own weave normal map)."""
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    coord = nt.nodes.new("ShaderNodeTexCoord")
    w1 = nt.nodes.new("ShaderNodeTexWave")
    w2 = nt.nodes.new("ShaderNodeTexWave")
    for w, d in ((w1, "X"), (w2, "Z")):
        w.wave_type, w.bands_direction = "BANDS", d
        w.inputs["Scale"].default_value = scale
        w.inputs["Distortion"].default_value = 1.2
        nt.links.new(coord.outputs["Object"], w.inputs["Vector"])
    mix = nt.nodes.new("ShaderNodeMath")
    mix.operation = "MULTIPLY"
    nt.links.new(w1.outputs["Fac"], mix.inputs[0])
    nt.links.new(w2.outputs["Fac"], mix.inputs[1])
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = strength
    bump.inputs["Distance"].default_value = 0.002
    nt.links.new(mix.outputs[0], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], b.inputs["Normal"])


CLOTH = material("Cloth", "#b8321f", 0.82, sheen=0.7, sheen_tint="#ffb59a")
CLOTH_DARK = material("ClothFlap", "#a42a19", 0.8, sheen=0.7, sheen_tint="#ffb59a")
PAPER = material("Paper", "#f7f0e4", 0.9)
GOLD = material("Gold", "#e2a43a", 0.24, metal=1.0)
CORD = material("Cord", "#d9962c", 0.55, metal=0.25, sheen=0.4, sheen_tint="#ffe2a8")


def finish(obj, mat, bevel=0.0, segments=4, subsurf=0, smooth=True):
    obj.data.materials.append(mat)
    bpy.context.view_layer.objects.active = obj
    if bevel:
        mod = obj.modifiers.new("bevel", "BEVEL")
        mod.width, mod.segments, mod.limit_method = bevel, segments, "NONE"
        bpy.ops.object.modifier_apply(modifier=mod.name)
    if subsurf:
        mod = obj.modifiers.new("sub", "SUBSURF")
        mod.levels = mod.render_levels = subsurf
        bpy.ops.object.modifier_apply(modifier=mod.name)
    if smooth:
        bpy.ops.object.shade_smooth()
    return obj


def box(name, size, loc, mat, **kw):
    bpy.ops.mesh.primitive_cube_add(size=1, location=loc)
    o = bpy.context.active_object
    o.name = name
    o.scale = size
    bpy.ops.object.transform_apply(scale=True)
    return finish(o, mat, **kw)


def pillow(obj, amount):
    """Puff the large faces outward a little so the cloth reads as padded, not as a plastic block."""
    for v in obj.data.vertices:
        x, y, z = v.co
        fx = max(0.0, 1 - (abs(x) / (W / 2)) ** 4)
        fz = max(0.0, 1 - (abs(z) / (H / 2)) ** 4)
        v.co.y += math.copysign(amount * fx * fz, y) if abs(y) > 1e-4 else 0.0


def tube(name, points, radius, mat, cyclic=False):
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions = "3D"
    cu.bevel_depth = radius
    cu.bevel_resolution = 4
    cu.resolution_u = 12
    sp = cu.splines.new("NURBS")
    sp.points.add(len(points) - 1)
    for p, co in zip(sp.points, points, strict=True):
        p.co = (*co, 1)
    sp.use_cyclic_u = cyclic
    sp.use_endpoint_u = not cyclic
    sp.order_u = 4
    o = bpy.data.objects.new(name, cu)
    scene.collection.objects.link(o)
    bpy.context.view_layer.objects.active = o
    o.select_set(True)
    bpy.ops.object.convert(target="MESH")
    o = bpy.context.active_object
    return finish(o, mat)


# ----------------------------------------------------------------------------- geometry
cover = box("Cover", (W, T, H), (0, 0, 0), CLOTH, bevel=0.07, segments=5, subsurf=1)
pillow(cover, 0.035)

# six speech pages peeking out of the top, staggered heights, slight fan
for i in range(6):
    y = -T / 2 + 0.05 + i * (T - 0.1) / 5
    rise = 0.07 + 0.035 * ((i * 5) % 3) + 0.012 * i
    page = box(f"Page{i + 1}", (W - 0.2 - i * 0.012, 0.012, 0.4), (0.01 * (i - 2.5), y, H / 2 - 0.2 + rise),
               PAPER, bevel=0.004, segments=2, smooth=False)
    page.rotation_euler = (0, math.radians((i - 2.5) * 0.9), 0)

# front flap, slightly darker cloth, covering the upper part of the face
flap_h = 0.86
flap = box("Flap", (W - 0.02, 0.03, flap_h), (0, -T / 2 - 0.035, H / 2 - flap_h / 2 - 0.02), CLOTH_DARK,
           bevel=0.03, segments=4, subsurf=1)
pillow(flap, 0.012)

# gold piping along the flap edge
z0 = H / 2 - flap_h - 0.02
yfront = -T / 2 - 0.058
tube("Piping", [(-W / 2 + 0.03, yfront, z0 + 0.012), (-W / 4, yfront - 0.004, z0 + 0.006), (0, yfront - 0.006, z0 + 0.004),
                (W / 4, yfront - 0.004, z0 + 0.006), (W / 2 - 0.03, yfront, z0 + 0.012)], 0.011, GOLD)

# medallion on the flap (plain: no State Emblem)
mz = H / 2 - flap_h / 2 - 0.02
bpy.ops.mesh.primitive_cylinder_add(vertices=96, radius=0.2, depth=0.018, location=(0, yfront - 0.006, mz),
                                    rotation=(math.pi / 2, 0, 0))
med = finish(bpy.context.active_object, GOLD, bevel=0.006, segments=3)
med.name = "Medallion"
bpy.ops.mesh.primitive_torus_add(major_radius=0.155, minor_radius=0.009, major_segments=96, minor_segments=12,
                                 location=(0, yfront - 0.018, mz), rotation=(math.pi / 2, 0, 0))
ring = finish(bpy.context.active_object, GOLD)
ring.name = "MedallionRing"
for j, r in enumerate((0.115, 0.085, 0.05)):  # guilloché rings
    bpy.ops.mesh.primitive_torus_add(major_radius=r, minor_radius=0.0045, major_segments=96, minor_segments=8,
                                     location=(0, yfront - 0.016, mz), rotation=(math.pi / 2, 0, 0))
    g = finish(bpy.context.active_object, GOLD)
    g.name = f"Guilloche{j + 1}"

# the cord: one loop around the folder, a knot at the front, two hanging tails with tassels
cz = -0.18
hw, ht = W / 2 + 0.012, T / 2 + 0.05
loop = [(-hw, -ht * 0.2, cz), (-hw, ht, cz + 0.01), (0, ht + 0.02, cz + 0.02), (hw, ht, cz + 0.01),
        (hw, -ht * 0.2, cz), (hw * 0.6, -ht - 0.02, cz - 0.005), (0, -ht - 0.03, cz), (-hw * 0.6, -ht - 0.02, cz - 0.005)]
tube("CordLoop", loop, 0.017, CORD, cyclic=True)
bpy.ops.mesh.primitive_uv_sphere_add(radius=0.05, segments=32, ring_count=16, location=(0.02, -ht - 0.04, cz))
knot = finish(bpy.context.active_object, CORD)
knot.name = "Knot"
knot.scale = (1.2, 0.8, 0.9)
for k, (dx, end) in enumerate(((0.05, -0.62), (-0.03, -0.5))):
    tail = [(0.02, -ht - 0.05, cz), (0.02 + dx * 0.5, -ht - 0.09, cz - 0.12), (0.02 + dx, -ht - 0.08, cz + end * 0.6),
            (0.02 + dx * 1.3, -ht - 0.06, cz + end)]
    tube(f"CordTail{k + 1}", tail, 0.012, CORD)
    bpy.ops.mesh.primitive_cone_add(vertices=24, radius1=0.035, radius2=0.012, depth=0.11,
                                    location=(0.02 + dx * 1.3, -ht - 0.06, cz + end - 0.05))
    t = finish(bpy.context.active_object, GOLD)
    t.name = f"Tassel{k + 1}"

# one root so the web scene can move the whole folder
root = bpy.data.objects.new("BahiKhata", None)
scene.collection.objects.link(root)
for o in list(scene.objects):
    if o is not root and o.parent is None:
        o.parent = root

# ----------------------------------------------------------------------------- export glTF
bpy.ops.object.select_all(action="SELECT")
bpy.ops.export_scene.gltf(
    filepath=os.path.join(OUT, "bahi-khata.glb"), export_format="GLB", use_selection=True,
    export_yup=True, export_apply=True, export_normals=True, export_draco_mesh_compression_enable=False,
    export_materials="EXPORT",
)

# ----------------------------------------------------------------------------- render the fallback still
weave(CLOTH)
weave(CLOTH_DARK)
root.rotation_euler = (math.radians(4), math.radians(-24), math.radians(-28))  # the diagonal, LUMEN-style
world = bpy.data.worlds.new("World")
scene.world = world
world.use_nodes = True
world.node_tree.nodes["Background"].inputs["Color"].default_value = srgb("#fbe9dc")
world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.7


def area(name, loc, energy, size, color="#fff3e2"):
    li = bpy.data.lights.new(name, "AREA")
    li.energy, li.size, li.color = energy, size, srgb(color)[:3]
    o = bpy.data.objects.new(name, li)
    scene.collection.objects.link(o)
    o.location = loc
    o.rotation_euler = (Vector((0, 0, 0)) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()


area("Key", (3.2, -4.2, 3.6), 900, 3.5)
area("Fill", (-4.0, -2.5, 0.8), 260, 4.0, "#ffd9bf")
area("Rim", (0.5, 3.5, 3.0), 500, 2.0, "#fff7e8")

cam_data = bpy.data.cameras.new("Cam")
cam_data.lens = 82
cam = bpy.data.objects.new("Cam", cam_data)
scene.collection.objects.link(cam)
cam.location = (0.4, -7.6, 0.5)
cam.rotation_euler = (Vector((0, 0, 0.05)) - cam.location).to_track_quat("-Z", "Y").to_euler()
scene.camera = cam

for engine in ("BLENDER_EEVEE", "BLENDER_EEVEE_NEXT"):
    try:
        scene.render.engine = engine
        break
    except TypeError:
        continue
scene.render.film_transparent = True
scene.render.resolution_x = scene.render.resolution_y = 1400
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGBA"
scene.view_settings.view_transform = "Standard"
scene.view_settings.exposure = -0.35
scene.render.filepath = os.path.join(OUT, "bahi-khata.png")
bpy.ops.render.render(write_still=True)
print("PT_DONE", OUT)
