"""Exécuté DANS Blender (`blender -b … -P scene_camera.py -- demande.json`) : rend le plateau gris qui guide H3.

Repris de `chaine-labo/orphee/plateau/previs_camera.py` (essai validé le 2026-12-11), où chaque plan demandait de récrire
le script. Ici, la demande dit tout : où est le personnage, où il va, et d'où la caméra part et arrive autour de lui.

Les angles se comptent autour du personnage, dans le sens où il marche : 0 derrière lui, 90 à sa droite, 180 devant, 270
à sa gauche. Écrit une réponse JSON à côté de la demande ; n'importe rien de Hermes OS (le Python est celui de Blender).
"""
import json
import math
import sys

import bpy
from mathutils import Vector

DEMANDE = sys.argv[sys.argv.index("--") + 1]
with open(DEMANDE, encoding="utf-8") as fichier:
    d = json.load(fichier)
sc = bpy.context.scene
N = int(d["images"])
reponse = {}


def mat(nom, gris):
    m = bpy.data.materials.new(nom)
    m.diffuse_color = (gris, gris, gris, 1)
    return m


def plateau_nu():
    """Sans lieu : un sol et des bornes basses, pour que le déplacement de la caméra se lise."""
    for o in list(sc.objects):
        bpy.data.objects.remove(o)
    bpy.ops.mesh.primitive_plane_add(size=200)
    bpy.context.object.data.materials.append(mat("sol", 0.55))
    pierre = mat("borne", 0.35)
    for y in range(-30, 31, 5):
        for x in (-7, 7):
            bpy.ops.mesh.primitive_cube_add(size=1, location=(x, y, 0.4))
            bpy.context.object.scale = (0.8, 0.8, 0.8)
            bpy.context.object.data.materials.append(pierre)


if not d.get("lieu"):
    plateau_nu()
for o in [o for o in sc.objects if o.type == "CAMERA" or o.name.startswith(("orphee", "mannequin", "cam_", "t_"))]:
    bpy.data.objects.remove(o)
bpy.context.view_layer.update()
graphe = bpy.context.evaluated_depsgraph_get()


def sol(x, y):
    """La hauteur du décor sous (x, y), en partant d'un peu au-dessus d'un homme : sous une voûte, le sol et pas le toit."""
    for haut in (3.0, 60.0):
        touche, point, *_ = sc.ray_cast(graphe, Vector((x, y, haut)), Vector((0, 0, -1)))
        if touche:
            return point.z
    return 0.0


def mannequin(nom, gris):
    """Un corps, une tête et un nez qui dit où il regarde ; 1,75 m, pieds à l'origine."""
    bpy.ops.mesh.primitive_cylinder_add(radius=0.2, depth=1.45, location=(0, 0, 0.75))
    corps = bpy.context.object
    bpy.ops.mesh.primitive_uv_sphere_add(radius=0.14, location=(0, 0, 1.6))
    tete = bpy.context.object
    bpy.ops.mesh.primitive_cone_add(radius1=0.06, depth=0.16, location=(0, 0.17, 1.6), rotation=(math.radians(-90), 0, 0))
    nez = bpy.context.object
    m = mat(nom, gris)
    for o in (corps, tete, nez):
        o.data.materials.append(m)
    bpy.ops.object.select_all(action="DESELECT")
    for o in (corps, tete, nez):
        o.select_set(True)
    bpy.context.view_layer.objects.active = corps
    bpy.ops.object.join()
    corps.name = nom
    sc.cursor.location = (0, 0, 0)
    bpy.ops.object.origin_set(type="ORIGIN_CURSOR")
    return corps


def doux(t):
    return t * t * (3 - 2 * t)


def entre(a, b, t):
    return a + (b - a) * t


acteurs = d["personnages"]


def place(p, t):
    x, y = entre(p["x"], p["vers_x"], t), entre(p["y"], p["vers_y"], t)
    dx, dy = p["vers_x"] - p["x"], p["vers_y"] - p["y"]
    cap = math.atan2(dy, dx) if math.hypot(dx, dy) > 0.05 else math.radians(p.get("regarde", 90))
    return Vector((x, y, 0)), cap


# Tout ce qui se mesure au rayon (sol, décor qui cache) se calcule avant de poser les mannequins : un rayon lancé ensuite
# toucherait leur tête, et la caméra du plateau nu se retrouvait 1,74 m trop haut.
SOLS = [[sol(*place(p, i / max(1, N - 1))[0][:2]) for i in range(N)] for p in acteurs]

cam = bpy.data.objects.new("cam_previs", bpy.data.cameras.new("previs"))
sc.collection.objects.link(cam)
cam.data.lens = float(d["focale"])
cam.data.clip_end = 5000
sc.camera = cam
sc.frame_start, sc.frame_end = 1, N
sc.render.fps = 24
sc.render.resolution_x, sc.render.resolution_y = int(d["largeur"]), int(d["hauteur"])
sc.render.resolution_percentage = 100
sc.render.engine = "BLENDER_WORKBENCH"
sc.display.shading.light = "STUDIO"
sc.display.shading.color_type = "MATERIAL"
sc.display.shading.show_shadows = True

depart, arrivee = d["depart"], d["arrivee"]
trajet, cachees = [], 0
for i in range(N):
    t = i / max(1, N - 1)
    u = doux(t) if d.get("adouci", True) else t
    pos, cap = place(acteurs[0], t if d.get("suivre", True) else 0.0)
    z = SOLS[0][i if d.get("suivre", True) else 0]
    angle = cap + math.pi + math.radians(entre(depart["angle"], arrivee["angle"], u))
    distance = entre(depart["distance"], arrivee["distance"], u)
    x, y = pos.x + distance * math.cos(angle), pos.y + distance * math.sin(angle)
    ici = Vector((x, y, max(z + entre(depart["hauteur"], arrivee["hauteur"], u), sol(x, y) + 0.25)))
    vise = Vector((pos.x, pos.y, z + entre(depart["vise"], arrivee["vise"], u)))
    cam.location = ici
    cam.rotation_euler = (vise - ici).to_track_quat("-Z", "Y").to_euler()
    cam.rotation_euler.rotate_axis("Y", -math.radians(entre(depart.get("pan", 0), arrivee.get("pan", 0), u)))
    cam.keyframe_insert("location", frame=i + 1)
    cam.keyframe_insert("rotation_euler", frame=i + 1)
    trajet.append([round(ici.x, 2), round(ici.y, 2), round(ici.z, 2)])
    poitrine = Vector((pos.x, pos.y, z + 1.3))
    touche, point, _, _, objet, _ = sc.ray_cast(graphe, ici, (poitrine - ici).normalized(), distance=(poitrine - ici).length - 0.4)
    cachees += bool(touche)

for k, p in enumerate(acteurs):
    corps = mannequin(f"mannequin{k}", 0.12 if k == 0 else 0.3)
    for i in range(N):
        pos, cap = place(p, i / max(1, N - 1))
        corps.location = (pos.x, pos.y, SOLS[k][i])
        corps.rotation_euler.z = cap - math.pi / 2
        corps.keyframe_insert("location", frame=i + 1)
        corps.keyframe_insert("rotation_euler", frame=i + 1)

reponse.update(trajet=trajet, images_cachees=cachees)
rendu = sc.render
rendu.image_settings.file_format = "PNG"
rendu.image_settings.color_mode = "BW"

if d["mode"] == "dessus":
    p = d["personnages"][0]
    cx, cy, cote = float(d.get("centre_x", p["x"])), float(d.get("centre_y", p["y"])), float(d.get("cote", 40))
    vue = bpy.data.objects.new("cam_dessus", bpy.data.cameras.new("dessus"))
    sc.collection.objects.link(vue)
    vue.data.type, vue.data.ortho_scale, vue.data.clip_end = "ORTHO", cote, 5000
    vue.location = (cx, cy, 400)
    sc.camera = vue
    rendu.resolution_x = rendu.resolution_y = 720
    rendu.filepath = d["sortie"]
    bpy.ops.render.render(write_still=True)
    reponse.update(centre_x=cx, centre_y=cy, cote=cote)
elif d["mode"] == "reperes":
    for k, f in enumerate((1, (N + 1) // 2, N)):
        sc.frame_set(f)
        rendu.filepath = f"{d['sortie']}_{k}.png"
        bpy.ops.render.render(write_still=True)
else:
    rendu.filepath = d["sortie"]
    bpy.ops.render.render(animation=True)

with open(DEMANDE + ".reponse", "w", encoding="utf-8") as fichier:
    json.dump(reponse, fichier)
