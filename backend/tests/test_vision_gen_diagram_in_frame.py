"""vision_gen.diagram_connectivity — 2026-09-27.

L'incident : la dernière boîte du diagramme sortait du cadre (600 → 710 px
sur une toile de 640), et c'est toujours elle la réponse. InternVL3.5-4B
répondait « Ap » pour « Approved » en lisant fidèlement l'image : trois
faux échecs par passe. Et l'empreinte du jeu de tâches ne couvrait pas le
générateur, si bien que la correction n'aurait rien distingué.
"""
from __future__ import annotations

import random

import pytest

from backend.benchmark_suite import registry, vision_gen
from backend.benchmark_suite.schema import Role


@pytest.mark.parametrize("n", [2, 3, 4, 5])
def test_every_box_is_inside_the_canvas(n):
    labels = [f"L{i}xxxxx" for i in range(n)]
    img, _ = vision_gen.diagram_connectivity(random.Random(0), {"labels": labels, "source_idx": 0})
    largeur = img.size[0]
    # The rightmost non-white column must sit inside the canvas with margin:
    # a box cut by the edge draws up to the very last column.
    px = img.load()
    derniere = max(x for x in range(largeur) for y in range(img.size[1]) if px[x, y] != (255, 255, 255))
    assert derniere < largeur - 5


def test_the_vision_fingerprint_covers_the_image_generator(monkeypatch):
    avant = registry.task_set_hash(Role.VISION)
    vrai = vision_gen.__file__
    original = type(registry.Path(vrai)).read_text

    def _lu(self, *a, **kw):
        texte = original(self, *a, **kw)
        return texte + "\n# changed" if self.name == "vision_gen.py" else texte

    monkeypatch.setattr(type(registry.Path(vrai)), "read_text", _lu)
    assert registry.task_set_hash(Role.VISION) != avant
