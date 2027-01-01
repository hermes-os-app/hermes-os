"""Ranger un article par rayon, dans l'ordre où l'on traverse le magasin."""
from __future__ import annotations

import re
import unicodedata

RAYONS = ("Fruits et légumes", "Boucherie et poisson", "Frais", "Boulangerie", "Épicerie", "Surgelés", "Boissons",
          "Maison et hygiène", "Divers")

#: Du plus précis au plus général : « crème glacée » avant « crème », « jus de pomme » avant « pomme ».
_MOTS: tuple[tuple[str, str], ...] = (
    ("Surgelés", "surgele glace glacee sorbet frites"),
    ("Maison et hygiène", "papier essuie lessive savon dentifrice shampoing eponge liquide sac poubelle aluminium couche "
                          "mouchoir nettoyant javel gel pile ampoule"),
    ("Boissons", "jus eau soda cafe the tisane biere vin sirop cola limonade"),
    ("Épicerie", "pate pates spaghetti coquillette macaroni penne tagliatelle lasagne gnocchi vermicelle pesto poivre laurier riz semoule farine sucre sel huile vinaigre moutarde ketchup conserve coulis "
                 "concentre bouillon epice curry paprika cumin levure chocolat biscuit cereale confiture miel lentille "
                 "pois haricot mais thon nouille soja coco sauce olive cornichon chips noix amande quinoa boulgour"),
    ("Boulangerie", "pain baguette brioche croissant tortilla wrap burger galette"),
    ("Frais", "lait beurre creme fraiche yaourt fromage emmental gruyere mozzarella parmesan feta chevre raclette oeuf "
              "jambon lardon tofu compote feuilletee brisee"),
    ("Boucherie et poisson", "poulet boeuf porc veau agneau dinde canard steak hache saucisse merguez chipolata roti "
                             "escalope filet saumon cabillaud colin crevette poisson moule rosbif cote"),
    ("Fruits et légumes", "pomme poire banane orange clementine citron kiwi raisin fraise ananas mangue avocat tomate "
                          "carotte oignon ail echalote courgette aubergine poivron salade laitue epinard brocoli chou "
                          "poireau celeri champignon concombre radis betterave potiron courge patate navet persil "
                          "basilic thym menthe coriandre ciboulette gingembre legume fruit endive"),
)
_INDEX = {mot: (rang, rayon) for rang, (rayon, mots) in enumerate(_MOTS) for mot in mots.split()}


def _mots(texte: str) -> list[str]:
    plat = "".join(c for c in unicodedata.normalize("NFD", texte.lower().replace("œ", "oe"))
                   if unicodedata.category(c) != "Mn")
    return re.findall(r"[a-z]+", plat)


def rayon_de(texte: str) -> str:
    trouves = [_INDEX[m] for mot in _mots(texte) for m in (mot, mot.rstrip("sx")) if m in _INDEX]
    return min(trouves)[1] if trouves else "Divers"
