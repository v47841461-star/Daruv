"""Render a custom Daruv die with Blender 4.3. See README for encoding."""
import math
import os
from pathlib import Path

import bpy
from mathutils import Euler, Vector

scene = bpy.context.scene
bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete()
scene.render.engine = "CYCLES"
scene.cycles.samples = 64
scene.cycles.max_bounces = 5
scene.cycles.use_denoising = False
scene.render.resolution_x = scene.render.resolution_y = 288
scene.render.resolution_percentage = 100
scene.render.film_transparent = True
scene.render.image_settings.color_mode = "RGBA"
scene.view_settings.view_transform = "AgX"
scene.view_settings.look = "AgX - Medium High Contrast"
scene.world.use_nodes = True
scene.world.node_tree.nodes["Background"].inputs[0].default_value = (.28,.12,.20,1)
scene.world.node_tree.nodes["Background"].inputs[1].default_value = .8


def enamel(name, color, metallic, roughness, coat=0.7):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    shader = m.node_tree.nodes["Principled BSDF"]
    for prop, value in (("Base Color", (*color, 1)), ("Metallic", metallic), ("Roughness", roughness),
                        ("Coat Weight", coat), ("Coat Roughness", .1)):
        shader.inputs[prop].default_value = value
    return m


def finish(ob, material):
    ob.data.materials.append(material)
    for face in ob.data.polygons:
        face.use_smooth = True
    ob.parent = pivot


def point(ob):
    ob.rotation_euler = (-ob.location).to_track_quat("-Z", "Y").to_euler()


def light(x, y, z, energy, color, width, height):
    bpy.ops.object.light_add(type="AREA", location=(x, y, z))
    ob = bpy.context.object
    ob.data.energy = energy
    ob.data.color = color
    ob.data.shape = "RECTANGLE"
    ob.data.size, ob.data.size_y = width, height
    point(ob)


pink = enamel("Raspberry", (.8,.001,.16), .4, .19, .55)
pearl = enamel("Porcelain", (.96,.94,1), .08, .21)
rim = enamel("Rose quartz", (.29,.001,.041), .46, .18)
bpy.ops.object.empty_add()
pivot = bpy.context.object
bpy.ops.mesh.primitive_cube_add()
cube = bpy.context.object
finish(cube,pink)
mod = cube.modifiers.new("Round", "BEVEL")
mod.width = .36
mod.segments = 12
mod.harden_normals = True
cube.modifiers.new("Smooth", "WEIGHTED_NORMAL")
sides = {
    (0,-1,0): 5, (0,1,0): 2, (1,0,0): 3, (-1,0,0): 4,
    (0,0,1): 1, (0,0,-1): 6,
}
for axis, number in sides.items():
    normal = Vector(axis)
    q = normal.to_track_quat("Z","Y")
    dots = [(0,0)] if number % 2 else []
    if number >= 2:
        dots += [(-1,-1),(1,1)]
    if number >= 4:
        dots += [(1,-1),(-1,1)]
    if number == 6:
        dots += [(1,0),(-1,0)]
    for x,y in dots:
        pos = q @ Vector((.429*x,.429*y,1.002))
        bpy.ops.mesh.primitive_torus_add(major_radius=.161,minor_radius=.026,location=pos,rotation=q.to_euler())
        finish(bpy.context.object,rim)
        bpy.ops.mesh.primitive_uv_sphere_add(segments=32,ring_count=16,location=pos,rotation=q.to_euler())
        pip = bpy.context.object
        pip.scale = (.158,.158,.054)
        finish(pip,pearl)

bpy.ops.object.camera_add(location=(0,-8,0))
scene.camera = bpy.context.object
point(scene.camera)
scene.camera.data.type = "ORTHO"
scene.camera.data.ortho_scale = 3.25
light(-4,-3,5,390,(1,.86,.94),3,3)
light(3,-6,.5,220,(1,.75,.88),1,4)
light(-2,3,4,760,(1,.85,1),4,.6)
light(4,2,1,375,(.66,.77,1),1,4)
light(-2,0,-4,195,(1,.08,.25),4,2)
light(-4,-1,1,170,(1,.97,1),.4,4)
out = Path(os.environ.get("DARUV_RENDER", "/tmp/dice"))
out.mkdir(parents=True, exist_ok=True)
for frame in range(int(os.environ.get("DARUV_FRAMES","1"))):
    u = frame / 32
    t = (u - math.sin(2*math.pi*u)/(2*math.pi)) * 2 * math.pi
    pivot.rotation_euler = Euler((.46 + t, .28 + .32*math.sin(t), -.66 - t),"ZYX")
    scene.render.filepath = str(out / f"{frame:02d}.png")
    bpy.ops.render.render(write_still=True)
