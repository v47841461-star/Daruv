"""Daruv's own 3D character and objects. Blender 4.3, no external meshes."""
import os
from math import cos, pi, sin, tau
from pathlib import Path

import bpy

scene=bpy.context.scene
bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete()
scene.render.engine="CYCLES"
scene.cycles.samples=int(os.getenv("SAMPLES","48"))
scene.cycles.max_bounces=5
scene.cycles.use_denoising=False
scene.render.resolution_x=scene.render.resolution_y=int(os.getenv("SIZE","384"))
scene.render.resolution_percentage=100
scene.render.film_transparent=True
scene.render.image_settings.color_mode="RGBA"
scene.view_settings.view_transform="Khronos PBR Neutral"
scene.view_settings.look="None"
scene.world.use_nodes=True
scene.world.node_tree.nodes["Background"].inputs[0].default_value=(.85,.85,1,1)
scene.world.node_tree.nodes["Background"].inputs[1].default_value=.28


def paint(name,color,metal=0.1,rough=.22,coat=.6):
    m=bpy.data.materials.new(name)
    m.use_nodes=True
    p=m.node_tree.nodes["Principled BSDF"]
    for key,val in (("Base Color",(*color,1)),("Metallic",metal),("Roughness",rough),("Coat Weight",coat),("Coat Roughness",.12)):
        p.inputs[key].default_value=val
    return m


def aim(obj):
    obj.rotation_euler=(-obj.location).to_track_quat("-Z","Y").to_euler()


def light(pos,w,h,power,color):
    bpy.ops.object.light_add(type="AREA",location=pos)
    ob=bpy.context.object
    ob.data.energy=power
    ob.data.color=color
    ob.data.shape="RECTANGLE"
    ob.data.size=w
    ob.data.size_y=h
    aim(ob)


def group(parent=None,xyz=(0,0,0)):
    bpy.ops.object.empty_add(location=xyz)
    ob=bpy.context.object
    ob.parent=parent
    return ob


def done(ob,material,parent):
    ob.data.materials.append(material)
    if ob.type=='MESH':
        for face in ob.data.polygons:
            face.use_smooth=True
    ob.parent=parent
    return ob


def ball(parent,xyz,r,mat):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=48,ring_count=32,location=xyz)
    ob=bpy.context.object
    ob.scale=(r,r,r) if isinstance(r,(int,float)) else r
    return done(ob,mat,parent)


def box(parent,xyz,dim,mat,r=.1):
    bpy.ops.mesh.primitive_cube_add(location=xyz)
    ob=bpy.context.object
    ob.dimensions=dim
    bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
    bevel=ob.modifiers.new("Round","BEVEL")
    bevel.width=r
    bevel.segments=12
    bevel.harden_normals=True
    ob.modifiers.new("Smooth","WEIGHTED_NORMAL")
    return done(ob,mat,parent)


def path(parent,pts,mat,r=.04,*,depth=None,closed=False):
    curve=bpy.data.curves.new("Path","CURVE")
    curve.dimensions="3D" if depth is None else "2D"
    if depth is not None:
        curve.extrude=depth
        curve.fill_mode="BOTH"
        closed=True
    curve.resolution_u=16
    curve.bevel_depth=r
    curve.bevel_resolution=7
    curve.use_fill_caps=True
    points=curve.splines.new("BEZIER")
    points.bezier_points.add(len(pts)-1)
    for p,v in zip(points.bezier_points,pts):
        p.co=tuple(v) if len(v)==3 else (*v,0)
        p.handle_left_type=p.handle_right_type="AUTO"
    points.use_cyclic_u=closed
    ob=bpy.data.objects.new("Daruv",curve)
    bpy.context.collection.objects.link(ob)
    if depth is not None:
        ob.rotation_euler.x=pi/2
    return done(ob,mat,parent)


def loop(parent,pos,major,minor,mat):
    bpy.ops.mesh.primitive_torus_add(location=pos,rotation=(pi/2,0,0),major_radius=major,minor_radius=minor,major_segments=96,minor_segments=32)
    return done(bpy.context.object,mat,parent)


def tube(parent,pts,r,mat):
    for v in (pts[0],pts[-1]):
        ball(parent,v,r,mat)
    return path(parent,pts,mat,r)


white=paint('Pearl',(.98,.97,1),.19,.26)
pink=paint('Daruv',(1,.003,.158),.4,.16)
blush=paint('Blush',(1,.071,.31),.15,.24)
rose=paint('Petal',(1,.26,.52),.13,.21)
lilac=paint('Lilac',(.43,.17,1),.2,.22)
sky=paint('Glacier',(.21,.53,1),.22,.18)
gold=paint('Apricot',(1,.39,.058),.16,.2)
ink=paint('Onyx',(.003,.002,.007),.1,.18,.29)
light((-3,-4,4),3,4,330,(1,.93,.965))
light((3,-3,2),1,4,108,(.79,.87,1))
light((-3,1,2),.9,4,535,(1,.59,.85))
light((3,2,3),2,2,575,(.8,.86,1))
light((0,-2,-4),4,2,65,(1,.71,.88))
bpy.ops.object.camera_add(location=(0,-10,.4))
cam=bpy.context.object
scene.camera=cam
aim(cam)
cam.data.type="ORTHO"
cam.data.ortho_scale=4.66
root=group()


def mascot(t, embrace=False):
    # White U and its companion lower-case d, modelled after web/logo.png.
    # Smooth ease into the embrace, short hold, then release.
    half=.5-.5*cos(t)
    h=min(1.,max(0.,(half-.06)/.62)) if embrace else 0
    hold=h*h*(3-2*h)
    lift=.057*sin(t)+hold*.18
    root.rotation_euler=(.07+.05*cos(t),-.11+.06*sin(t),-.24+.13*sin(t))
    if embrace:
        root.rotation_euler=(.06-.1*hold,-.06+.17*hold,-.22+.29*hold)
    person=group(root,(0,0,-.70+lift))
    # Keep the characteristic flat shoulders and notch.
    path(person,[(-.73,.52),(-.72,.76),(-.48,.77),(-.43,.7),(-.43,.43),(-.39,.25),(0,.22),(.39,.25),(.43,.43),(.43,.7),(.48,.77),(.72,.76),(.73,.52),(.73,-.24),(.55,-.59),(0,-.77),(-.55,-.59),(-.73,-.24)],white,.112,depth=.21)
    for sign in (-1,1):
        x=.26*sign
        blink=1-.95*max(0,cos(t-pi))**30
        if embrace and hold>.86:
            tube(person,[(x-.082,-.342,-.11),(x,-.366,-.055),(x+.082,-.342,-.11)],.033,ink)
        else:
            height=(1-.3*hold) if embrace else (blink if sign<0 else 1)
            ball(person,(x,-.33,-.102),(.075,.057,.092*height),ink)
            if sign > 0 or blink>.65:
                ball(person,(x-.023,-.379,-.069),(.017,.012,.017),white)
        ball(person,(sign*.45,-.321,-.237),(.098,.024,.046),rose)
        tube(person,[(sign*.34,0,-.74),(sign*.38,0,-1.04),(sign*.41,0,-1.15)],.091,white)
        ball(person,(sign*.41,-.10,-1.17),(.20,.252,.118),white)
    tube(person,[(-.14,-.34,-.33),(-.083,-.366,-.407),(0,-.367,-.428),(.083,-.366,-.407),(.14,-.34,-.33)],.033,ink)
    if embrace:
        # Keep the palms outside the glossy heart as the elbows come forward.
        for sign in (-1,1):
            hand=(sign*(1.39-.88*hold),-.28-.66*hold,.23-1.10*hold)
            tube(person,[(.77*sign,0,-.05),(1.04*sign,-.05-.46*hold,-.24-.24*hold),
                         (sign*(1.32-.46*hold),-.19-.58*hold,-.08-.72*hold),hand],.091,white)
            ball(person,hand,(.17,.145,.16),white)
        if hold>.001:
            heart(person,(0,-.705,-1.23+.40*hold),(.66+.055*sin(4*t))*hold,pink,.02*sin(t))
        for sign in (-1,1):
            u=(t/tau+(.48 if sign<0 else 0.))%1.
            h2=sin(pi*u)**2
            if h2>.001:
                heart(root,(sign*(1.15+.22*sin(t)),.12,.22+1.26*u),.285*h2,rose,sign*.18)
                star(root,(sign*1.52,0,.98-.85*u),gold,.22*h2)
    else:
        # Lifted hand and a waving arm.
        tube(person,[(-.76,0,.01),(-1.125,0,.42),(-.98,-.01,.89),(-.56,-.04,1.20)],.083,white)
        ball(person,(-.56,-.035,1.2),.135,white)
        wave=sin(2*t)*(.5-.5*cos(t))
        hand=(1.29+.265*wave,-.20,.80-.11*wave)
        tube(person,[(.79,0,.08),(1.09,0,.01),(1.30,-.1,.31),hand],.082,white)
        ball(person,hand,(.157,.15,.18),white)
    brand=group(person,(0,.03,1.49+.043*sin(t+.1)))
    brand.rotation_euler=(0,.12+.15*sin(t),.08)
    loop(brand,(0,0,0),.5,.13,pink)
    tube(brand,[(.50,0,-.46),(.50,0,.10),(.50,0,.87)],.131,pink)


moving={}


def bubble():
    for i,(pos,col) in enumerate((((.24,.14,.21),rose),((-.2,-.21,-.05),blush))):
        b=group(root,pos)
        b.rotation_euler=(.04,-.16 if i else .18,-.32)
        path(b,[(-.93,.07),(-.84,.47),(-.47,.67),(.45,.67),(.86,.47),(.91,-.24),(.59,-.56),(-.06,-.62),(-.5,-.9),(-.48,-.59),(-.8,-.43)],col,.142,depth=.05)
        if i:
            for x in (-.45,0,.45):
                moving.setdefault("dots",[]).append(ball(b,(x,-.21,.03),(.139,.084,.139),white))


def wand():
    w=moving["wand"]=group(root,(0,0,0))
    w.rotation_euler=(.1,.72,-.27)
    tube(w,[(0,0,-1.32),(0,0,.6)],.151,lilac)
    tube(w,[(0,0,-1.31),(0,0,-1.16)],.152,white)
    star(w,(0,0,.77),gold,.77,5)
    moving["stars"]=[star(root,(-.78,-.04,.7),blush,.36),star(root,(1.03,0,-.62),lilac,.34)]


def star(parent,xyz,col,r=.5,n=4):
    item=group(parent,xyz)
    item.scale=(r,r,r)
    pts=[((1 if i%2==0 else .45)*sin(pi*i/n),(1 if i%2==0 else .45)*cos(pi*i/n)) for i in range(n*2)]
    path(item,pts,col,.115,depth=.025)
    return item


def gift():
    g=group(root,(0,0,-.18))
    g.rotation_euler=(.34,-.12,-.46)
    box(g,(0,0,-.12),(1.8,1.56,1.53),rose,.18)
    lid=moving["lid"]=group(g)
    box(lid,(0,0,.46),(1.94,1.69,.45),blush,.13)
    for k in (-1,1):
        box(g,(0,.791*k,-.30),(.34,.08,1.14),pink,.038)
        box(lid,(0,.854*k,.46),(.34,.062,.42),pink,.025)
        box(g,(.90*k,0,-.30),(.08,.34,1.14),pink,.038)
        box(lid,(.97*k,0,.46),(.06,.34,.42),pink,.024)
        path(lid,[(0,0,.75),(.56*k,.04,1.15),(.72*k,0,.93),(.39*k,-.04,.76)],pink,.105,closed=True)
    box(lid,(0,0,.683),(.34,1.66,.075),pink,.035)
    box(lid,(0,0,.683),(1.88,.34,.075),pink,.035)
    ball(lid,(0,-.05,.78),.21,pink)


def film():
    g=group(root)
    g.rotation_euler=(.14,-.2,-.24)
    box(g,(0,0,-.28),(2.15,.54,1.48),lilac,.19)
    stripe=moving["stripe"]=group(g,(-1,0,.64))
    stripe.rotation_euler.y=-.24
    box(stripe,(1,0,0),(2.22,.49,.39),ink,.08)
    for i in range(4):
        band=box(stripe,(.24+.5*i,-.25,0),(.23,.05,.38),white,.024)
        band.rotation_euler.y=.45
    path(g,[(-.2,.02),(.29,-.28),(-.2,-.58)],white,.07,depth=.03).location.y=-.29


def heart(parent, xyz, r, color, spin=0):
    ob=group(parent,xyz)
    ob.rotation_euler.y=spin
    ob.scale=(r,r,r)
    path(ob,[(0,.49),(-.49,.77),(-.93,.36),(-.83,-.18),(-.27,-.8),
             (0,-1),(.27,-.8),(.83,-.18),(.93,.36),(.49,.77)],color,.105,depth=.14)
    return ob


def expression(kind):
    # A separate sculpt per tone. These share the eye and mouth proportions of the Daruv mascot.
    model=group(root)
    model.rotation_euler=(.06,-.12,-.17)
    mango=paint('Honey',(1,.43,.028),.045,.32,.5)
    peach=paint('Sorbet',(1,.25,.115),.06,.31,.48)
    iris=paint('Iris',(.30,.11,1),.2,.23)
    candy=paint('Toffee',(1,.057,.23),.1,.29)
    if kind=='natural':
        model.rotation_euler=(.08,.12,-.24)
        loop(model,(-.16,0,-.17),.79,.236,pink)
        tube(model,[(.63,0,-.9),(.63,0,0),(.63,0,1.12)],.236,pink)
        return
    if kind=='kind':
        heart(model,(-.28,0,.03),1,blush,-.2)
        heart(model,(.63,-.52,.40),.63,rose,.39)
        return
    if kind=='cold':
        model.rotation_euler=(.23,-.19,-.45)
        box(model,(0,0,0),(2.03,1.9,2.03),sky,.35)
        for k in range(6):
            branch=group(model,(0,-.971,0))
            branch.rotation_euler.y=k*pi/3
            tube(branch,[(0,0,0),(0,0,.73)],.065,white)
            tube(branch,[(-.19,0,.53),(0,0,.38),(.19,0,.53)],.059,white)
        return
    if kind=='beautiful':
        star(model,(-.18,0,.04),gold,1.09,5)
        star(model,(.90,-.4,.74),blush,.34)
        star(model,(.88,-.4,-.54),lilac,.45)
        return
    if kind=='gentle':
        for k in range(6):
            petal=group(model)
            petal.rotation_euler.y=k*pi/3
            ball(petal,(0,0,.67),(.46,.29,.61),rose if k%2 else blush)
        ball(model,(0,-.26,0),(.54,.30,.54),mango)
        return
    if kind=='smart':
        model.rotation_euler=(.34,-.16,-.25)
        bpy.ops.mesh.primitive_cylinder_add(vertices=64, radius=.87, depth=.85,location=(0,0,-.18))
        ob=done(bpy.context.object,iris,model)
        bevel=ob.modifiers.new("Round cap","BEVEL")
        bevel.width=.12
        bevel.segments=8
        lid=box(model,(0,0,.33),(2,2,.19),lilac,.086)
        lid.rotation_euler.z=.77
        ball(model,(0,0,.42),.134,gold)
        tube(model,[(0,0,.465),(.47,-.18,.465),(.85,-.59,.41),(.95,-.75,-.10)],.063,gold)
        ball(model,(.95,-.75,-.28),(.17,.17,.33),mango)
        return
    face_color={'lazy':lilac,'bold_raw':candy,'bold':peach,'cute':rose}.get(kind,mango)
    ball(model,(0,0,0),1.16,face_color)
    for sign in (-1,1):
        x=.39*sign
        if kind=='cute':
            heart(model,(x,-1.11,.22),.30,pink,.15*sign)
        elif kind=='confident':
            lens=box(model,(x*1.12,-1.092,.23),(.83,.23,.64),ink,.11)
            lens.rotation_euler.y=-sign*.12
            tube(model,[(x*1.12-.13,-1.214,.38),(x*1.12-.24,-1.214,.26)],.034,white)
        elif kind in ('funny','lazy'):
            d=1 if kind=='funny' else -1
            tube(model,[(x-.22,-1.05,.12),(x,-1.09,.12+.14*d),(x+.22,-1.05,.12)],.071,ink)
        else:
            ball(model,(x,-1.07,.05),(.111,.105,.15),ink)
            tube(model,[(x-.19*sign,-1.09,.23),(x+.17*sign,-1.01,.44)],.07,ink)
        if kind!='bold_raw':
            ball(model,(.70*sign,-.915,-.19),(.17,.078,.099),blush)
    if kind=='confident':
        tube(model,[(-.16,-1.06,.24),(.16,-1.06,.24)],.08,ink)
    if kind=='bold_raw':
        box(model,(0,-1.066,-.41),(1.38,.22,.52),ink,.11)
        for j in range(3):
            star(model,((j-1)*.39,-1.21,-.41),gold,.12,5)
    elif kind=='funny':
        ob=path(model,[(-.39,-.18),(0,-.20),(.39,-.18),(.23,-.54),(0,-.65),(-.23,-.54)],ink,.032,depth=.026)
        ob.location.y=-1.138
        ball(model,(0,-1.207,-.532),(.203,.032,.096),blush)
    elif kind=='lazy':
        ball(model,(0,-1.12,-.33),(.123,.068,.168),ink)
        star(model,(.83,-.4,.85),gold,.36)
        star(model,(.37,-.43,1.09),white,.18)
    else:
        tilt=.17 if kind=='bold' else .04
        tube(model,[(-.32,-1.078,-.27),(0,-1.093,-.47),(.35,-1.062,-.29-tilt)],.071,ink)


mode=os.environ.get("MODEL","mascot")
out=Path(os.getenv("RENDER_DIR","/tmp/objects"))
out.mkdir(parents=True,exist_ok=True)
frames=int(os.environ.get("FRAMES","1"))
if mode=="hug":
    cam.data.ortho_scale=5.28
    scene.render.film_transparent=False
    # A lit pink studio cyclorama with an emissive radial falloff.
    bpy.ops.mesh.primitive_plane_add(size=7,location=(0,3,-.08),rotation=(pi/2,0,0))
    plane=bpy.context.object
    plane.visible_diffuse=plane.visible_glossy=plane.visible_shadow=False
    surface=bpy.data.materials.new("Cyclorama")
    surface.use_nodes=True
    nodes=surface.node_tree.nodes
    links=surface.node_tree.links
    uv=nodes.new("ShaderNodeTexCoord")
    radius=nodes.new("ShaderNodeVectorMath")
    radius.operation="DISTANCE"
    radius.inputs[1].default_value=(.5,.57,0)
    links.new(uv.outputs["UV"],radius.inputs[0])
    palette=nodes.new("ShaderNodeValToRGB")
    palette.color_ramp.elements[0].color=(1,.86,.93,1)
    palette.color_ramp.elements[1].position=.52
    palette.color_ramp.elements[1].color=(1,.22,.52,1)
    links.new(radius.outputs["Value"],palette.inputs[0])
    emit=nodes.new("ShaderNodeEmission")
    links.new(palette.outputs["Color"],emit.inputs["Color"])
    links.new(emit.outputs["Emission"],nodes.get("Material Output").inputs["Surface"])
    plane.data.materials.append(surface)
elif mode!="mascot":
    cam.data.ortho_scale=3.38
    props={"bubble":bubble,"wand":wand,"gift":gift,"film":film}
    if mode in props:
        props[mode]()
    elif mode!="stickers":
        raise ValueError(mode)
tones = ("natural","funny","cute","confident","cold","kind","smart","beautiful","bold","lazy","gentle","bold_raw")
if mode=="stickers":
    frames=len(tones)
    cam.data.ortho_scale=2.98
for frame in range(int(os.getenv("FROM","0")), min(frames,int(os.getenv("TO",str(frames))))):
    if mode in ("mascot", "hug"):
        for ob in list(root.children_recursive):
            bpy.data.objects.remove(ob,do_unlink=True)
        mascot(tau*frame/frames, mode=="hug")
    elif mode=="stickers":
        for ob in list(root.children_recursive):
            bpy.data.objects.remove(ob,do_unlink=True)
        expression(tones[frame])
    elif frames>1:
        t=tau*frame/frames
        pulse=(1-cos(t))/2
        root.rotation_euler=(.07*sin(t),.11*sin(t*2)*pulse,.44*sin(t))
        root.location.z=.10*pulse
        if mode=="bubble":
            for j,dot in enumerate(moving["dots"]):
                dot.location.z=.03+.24*pulse*sin(2*t-1.6*j)
        elif mode=="wand":
            moving["wand"].rotation_euler.y=.72+.31*sin(1.5*t)*pulse
            for j,spark in enumerate(moving["stars"]):
                spark.rotation_euler.y=t*(1 if j else -1)
                radius=(.36,.34)[j]*(1+.4*sin(2*t+j*pi)*pulse)
                spark.scale=(radius,)*3
        elif mode=="gift":
            moving["lid"].location.z=.23*pulse
            moving["lid"].rotation_euler.y=-.12*pulse
            root.location.z=-.09*pulse
        elif mode=="film":
            moving["stripe"].rotation_euler.y=-.24-.083*sin(2*t)+.18*pulse
    scene.render.filepath=str(out/f"{mode}{frame:02d}.png")
    bpy.ops.render.render(write_still=True)
