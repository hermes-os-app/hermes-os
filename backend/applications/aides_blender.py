"""Ce qu'un script du chat trouve déjà prêt dans Blender (`service.py`, `blender`). Ce fichier s'exécute **dans** Blender, copié à côté
du script : rien d'autre de Hermes OS n'y existe.

Premier essai réel, 2026-12-24 : « une sphère bleue sur un sol gris » a coûté huit scripts (`primitive_sphere_add`, `point_at`, le type
de lampe `LIGHT` n'existent pas), et l'image enfin rendue ne montrait que le sol : la caméra visait à côté. L'assistant l'a annoncée
réussie, parce que Blender avait rendu 0. Deux réponses : les gestes que les petits modèles inventent sont fournis, et chaque rendu dit
quels objets sont dans l'image.
"""
import json
import math
import os

import bpy
from bpy.app.handlers import persistent
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

__all__ = ["sphere", "cube", "cylindre", "sol", "texte", "couleur", "camera", "soleil", "rendre"]


def _pose(nom, rvb, geste, **options):
    geste(**options)
    objet = bpy.context.object
    objet.name = nom
    if rvb is not None:
        couleur(objet, rvb)
    return objet


# Les signatures sont celles que le modèle a écrites de lui-même : position, taille, couleur (trois scènes, 2026-12-24).

def sphere(position=(0, 0, 1), rayon=1.0, rvb=None, nom="Sphere"):
    objet = _pose(nom, rvb, bpy.ops.mesh.primitive_uv_sphere_add, radius=rayon, location=position, segments=64, ring_count=32)
    bpy.ops.object.shade_smooth()
    return objet


def cube(position=(0, 0, 1), taille=2.0, rvb=None, nom="Cube"):
    """`taille` : un nombre, ou (largeur, profondeur, hauteur)."""
    objet = _pose(nom, rvb, bpy.ops.mesh.primitive_cube_add, size=1.0, location=position)
    objet.scale = taille if hasattr(taille, "__len__") else (taille, taille, taille)
    return objet


def cylindre(debut=(0, 0, 0), fin=(0, 0, 2), rayon=0.5, rvb=None, nom="Cylindre"):
    """D'un point à l'autre : un tronc, un bras, un nez."""
    d, f = Vector(debut), Vector(fin)
    objet = _pose(nom, rvb, bpy.ops.mesh.primitive_cylinder_add, radius=rayon, depth=(f - d).length, location=(d + f) / 2, vertices=64)
    objet.rotation_euler = (f - d).to_track_quat("Z", "Y").to_euler()
    return objet


def sol(rvb=(0.5, 0.5, 0.5), taille=40.0, nom="Sol"):
    return _pose(nom, rvb, bpy.ops.mesh.primitive_plane_add, size=taille, location=(0, 0, 0))


def texte(contenu, position=(0, 0, 1), taille=1.0, rvb=None, nom="Texte"):
    if hasattr(taille, "__len__"):  # `texte("Mot", position, couleur)`
        taille, rvb = 1.0, taille
    objet = _pose(nom, None, bpy.ops.object.text_add, location=position, rotation=(math.pi / 2, 0, 0))
    objet.data.body, objet.data.size, objet.data.align_x, objet.data.extrude = str(contenu), taille, "CENTER", 0.05
    if rvb is not None:
        couleur(objet, rvb)
    return objet


def couleur(objet, rvb, rugosite=0.5, metal=0.0):
    """Une matière unie : `couleur(objet, (0.1, 0.2, 0.8))`."""
    matiere = bpy.data.materials.new(objet.name)
    if matiere.node_tree is None:
        matiere.use_nodes = True
    noeud = next(n for n in matiere.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    noeud.inputs["Base Color"].default_value = (*rvb[:3], 1.0)
    noeud.inputs["Roughness"].default_value = rugosite
    noeud.inputs["Metallic"].default_value = metal
    objet.data.materials.clear()
    objet.data.materials.append(matiere)
    return matiere


def camera(position=(6, -6, 4), vise=(0, 0, 1), focale=50):
    """Une caméra tournée vers `vise` (un point ou un objet), et active."""
    bpy.context.view_layer.update()  # la place d'un objet qui vient d'être posé n'est pas encore calculée
    but = vise.matrix_world.translation if hasattr(vise, "matrix_world") else Vector(vise)
    donnees = bpy.data.cameras.new("Camera")
    donnees.lens = focale
    objet = bpy.data.objects.new("Camera", donnees)
    bpy.context.scene.collection.objects.link(objet)
    objet.location = position
    objet.rotation_euler = (but - Vector(position)).to_track_quat("-Z", "Y").to_euler()
    bpy.context.scene.camera = objet
    return objet


def soleil(force=3.0, position=(4, -4, 8)):
    donnees = bpy.data.lights.new("Soleil", "SUN")
    donnees.energy = force
    objet = bpy.data.objects.new("Soleil", donnees)
    bpy.context.scene.collection.objects.link(objet)
    objet.location = position
    objet.rotation_euler = (-Vector(position)).to_track_quat("-Z", "Y").to_euler()
    return objet


def rendre(nom="image.png", largeur=1280, hauteur=720):
    """L'image, dans le dossier de sortie. Sans caméra ni lampe, il en pose."""
    scene = bpy.context.scene
    if scene.camera is None:
        camera()
    if not any(o.type == "LIGHT" for o in scene.objects):
        soleil()
    scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = largeur, hauteur, 100
    scene.render.image_settings.file_format = "JPEG" if nom.lower().endswith((".jpg", ".jpeg")) else "PNG"
    scene.render.filepath = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.path.basename(nom))
    bpy.ops.render.render(write_still=True)
    return scene.render.filepath


@persistent
def _dire_le_cadre(scene, *_):
    """Une ligne `CADRE {…}` par rendu : `service.py` la relit."""
    vus, hors = [], []
    for o in scene.objects:
        if o.type not in ("MESH", "CURVE", "SURFACE", "META", "FONT") or o.hide_render:
            continue
        points = [world_to_camera_view(scene, scene.camera, o.matrix_world @ Vector(c)) for c in o.bound_box]
        devant = [p for p in points if p.z > 0]
        dedans = devant and min(p.x for p in devant) < 1 and max(p.x for p in devant) > 0 and min(p.y for p in devant) < 1 and max(p.y for p in devant) > 0
        (vus if dedans else hors).append(o.name)
    print("CADRE " + json.dumps({"dans_l_image": vus[:30], "hors_de_l_image": hors[:30]}, ensure_ascii=False), flush=True)


bpy.app.handlers.render_post.append(_dire_le_cadre)
