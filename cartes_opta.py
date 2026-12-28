"""Cartes d'après-match tirées des actions Opta (PNG 1080×1080, arabe) : la construction d'un but, le but le moins probable, les arrêts
du gardien, les passes du meilleur créateur, les dribbles d'un joueur. Chacune ne sort que si le match a quelque chose à montrer ; graphiques.generer les dessine avec les autres.

Règle visuelle (choix de l'utilisateur, 27 déc. 2026) : la taille dit combien (danger, difficulté), la couleur dit quoi (or = moment fort,
gris = le reste) ; un chiffre géant collé à sa phrase ; une carte ne dit qu'une chose.
Sources : whoscored.html (actions) et fotmob.json (xG et xGOT de chaque tir, même identifiant) ; coordonnées : voir bascules.py.
"""
import json
import math
import tempfile
from pathlib import Path

import bascules
import whoscored
from commun import plat
from couvertures import capture
from graphiques import ADV, COUV_POLICES, DOUX, FOND, GRILLE, LIGNE, RM, e as echappe, legende, titre_match
from onze import JOUEURS_AR

COTE, AVEC_PHOTO = 1080, 1350  # hauteur : carte seule, carte avec la photo du joueur
ZONE_PHOTO = 670, 660  # largeur (fondu compris) et hauteur de la photo, en haut à gauche
OR, GRIS, ROUGE, VERT = "#e3b92f", "#6f84a6", "#e5383b", "#1fa67a"
PASSES_BUT = range(3, 10)  # au-delà de 9 passes, le dessin s'emmêle (essai PSV, 12 passes) : sujet de vidéo
TIRS_CADRES, BUTS_ENCAISSES = 5, 1  # carte du gardien : au moins, au plus
BUT_RARE = 5  # carte du but presque impossible : chances de marquer, en %, au plus
PASSES_CREATEUR, GRANDE_OCCASION = 3, 0.3  # et la plus grande occasion vaut au moins le double de la suivante
DRIBBLES, DANGEREUX = 5, 1  # carte des dribbles : réussis (et la moitié au moins des tentés), suivis d'un tir, au moins
SUITE = 10 / 60  # minutes entre un dribble et le tir qui le suit
REMISES = {"FreekickTaken": "ركلة حرة", "ThrowIn": "رمية تماس", "GoalKick": "ركلة مرمى", "CornerTaken": "ركلة ركنية"}
ENGAGEMENT = "ركلة البداية"

typ = lambda a: a["type"]["displayName"]
reussi = lambda a: a["outcomeType"]["value"] == 1


def valeur(a, nom):
    return next((float(q["value"]) for q in a.get("qualifiers", []) if q["type"]["displayName"] == nom), None)


def minute(a):
    """« 28 », ou « 90+2 » dans le temps ajouté (marque de sens : une page arabe l'écrirait 2+90)."""
    fin = {1: 45, 2: 90, 3: 105, 4: 120}[a["period"]["value"]]
    return f"\u200e{fin}+{a['minute'] + 1 - fin}" if a["minute"] >= fin else str(a["minute"] + 1)


def chances(xg):
    return max(1, round(100 * xg))  # jamais « 0% » : le but a été marqué


def nom_arabe(nom):
    """Graphie de onze.JOUEURS_AR ; à défaut, par le nom de famille s'il est seul à le porter (WhoScored écrit « Andrii Lunin », le club « Andriy »)."""
    n = plat(nom).strip()
    famille = [ar for cle, ar in JOUEURS_AR.items() if cle.split()[-1] == n.split()[-1]]
    return JOUEURS_AR.get(n) or (famille[0] if len(famille) == 1 else nom)


# ---------- ce que le match a à montrer ----------
def construction(actions, i, equipe):
    """Passes réussies jusqu'au but actions[i], en remontant jusqu'au ballon pris à l'adversaire ou à la remise en jeu."""
    passes, suivante = [], actions[i]
    for a in reversed(actions[:i]):
        if (a["period"]["value"] != actions[i]["period"]["value"] or suivante["t"] - a["t"] > 0.5 or typ(a) == "Foul"
                or a["teamId"] != equipe and a.get("isTouch")):
            break
        if a["teamId"] == equipe and typ(a) == "Pass" and reussi(a):
            passes.append(a)
            if bascules.quals(a) & set(REMISES):
                break
        suivante = a
    return passes[::-1]


def debut(actions, passe):
    """(action, remise en jeu ou None) : l'action qui prend le ballon à l'adversaire avant cette première passe (la passe elle-même s'il
    l'a rendu directement), ou la passe et le nom de la remise en jeu."""
    if remise := bascules.quals(passe) & set(REMISES):
        return passe, REMISES[remise.pop()]
    recup = passe
    for a in reversed(actions[:actions.index(passe)]):
        if typ(a) == "Goal" or a["period"]["value"] != passe["period"]["value"]:
            break
        if a["teamId"] != passe["teamId"]:
            if a.get("isTouch"):
                return recup, None
        elif typ(a) in bascules.RECUP and reussi(a) and "playerId" in a:
            recup = a
    return passe, ENGAGEMENT


def buts_construits(actions, equipe):
    """[(but, passes)] des buts marqués dans le jeu après 3 à 9 passes, la plus longue construction d'abord."""
    hors_jeu = {"OwnGoal", "Penalty", "DirectFreekick", "FromCorner", "SetPiece"}
    buts = [(a, construction(actions, i, equipe)) for i, a in enumerate(actions)
            if typ(a) == "Goal" and a["teamId"] == equipe and not bascules.quals(a) & hors_jeu]
    return sorted((b for b in buts if len(b[1]) in PASSES_BUT), key=lambda b: -len(b[1]))


def but_rare(actions, equipe, xg):
    """Le but de l'équipe qui avait le moins de chances d'entrer, 5 % au plus ; sinon None."""
    buts = [a for a in actions if typ(a) == "Goal" and a["teamId"] == equipe and "OwnGoal" not in bascules.quals(a) and xg.get(int(a["id"]))]
    but = min(buts, key=lambda a: xg[int(a["id"])], default=None)
    return but if but and chances(xg[int(but["id"])]) <= BUT_RARE else None


def arrets(actions, equipe):
    """(gardien, tirs cadrés adverses), ou None : trop peu de tirs, trop de buts, deux gardiens, ou un compte d'arrêts différent de celui
    des tirs arrêtés (Inter, 8 sept. 2026 : un arrêt sans tir adverse ; la carte aurait dit 6, tout le monde 7)."""
    tirs = [a for a in actions if a["teamId"] != equipe and valeur(a, "GoalMouthY") is not None
            and (typ(a) == "Goal" and "OwnGoal" not in bascules.quals(a) or typ(a) == "SavedShot" and "Blocked" not in bascules.quals(a))]
    buts = sum(typ(a) == "Goal" for a in tirs)
    gardiens = [a.get("playerId") for a in actions if a["teamId"] == equipe and typ(a) == "Save" and "OutfielderBlock" not in bascules.quals(a)]
    if len(tirs) < TIRS_CADRES or buts > BUTS_ENCAISSES or len(set(gardiens)) != 1 or len(gardiens) != len(tirs) - buts:
        return None
    return gardiens[0], tirs


def passe_du_tir(actions, tir):
    """La passe qui a donné ce tir (la passe clé), ou None."""
    if "Assisted" not in bascules.quals(tir):
        return None
    n = int(tir.get("relatedEventId") or valeur(tir, "RelatedEventId") or -1)
    return next((a for a in actions if a["teamId"] == tir["teamId"] and int(a["eventId"]) == n and typ(a) == "Pass"), None)


def createur(actions, equipe, xg):
    """(joueur, [(passe, tir, xG)] la plus grande occasion d'abord) de celui dont les passes dans le jeu ont créé le plus de danger, si l'une
    d'elles se détache nettement ; sinon None."""
    creations = {}
    for tir in actions:
        if tir["teamId"] == equipe and tir.get("isShot") and xg.get(int(tir["id"])):
            passe = passe_du_tir(actions, tir)
            if passe and not bascules.quals(passe) & set(REMISES):
                creations.setdefault(passe["playerId"], []).append((passe, tir, xg[int(tir["id"])]))
    if not creations:
        return None
    joueur, passes = max(creations.items(), key=lambda c: sum(p[2] for p in c[1]))
    passes.sort(key=lambda p: -p[2])
    if len(passes) < PASSES_CREATEUR or passes[0][2] < max(GRANDE_OCCASION, 2 * passes[1][2]):
        return None
    return joueur, passes


def tir_apres(actions, i):
    """Le tir de l'équipe dans les 10 s après le dribble actions[i], sans que l'adversaire ait eu le ballon ni que le jeu ait repris ; sinon None."""
    dribble = actions[i]
    for a in actions[i + 1:]:
        if a["period"]["value"] != dribble["period"]["value"] or a["t"] - dribble["t"] > SUITE or bascules.quals(a) & set(REMISES):
            return None
        if a["teamId"] != dribble["teamId"]:
            if typ(a) in bascules.POSSESSION and reussi(a):
                return None
        elif a.get("isShot"):
            return a
    return None


def dribbleur(actions, equipe):
    """(joueur, [(dribble, tir qui suit ou None, passe clé de ce tir ou None)]) de celui dont les dribbles ont amené le plus de tirs, ou None si personne n'atteint les seuils."""
    par_joueur = {}
    for i, a in enumerate(actions):
        if a["teamId"] == equipe and typ(a) == "TakeOn":
            par_joueur.setdefault(a["playerId"], []).append((a, tir := tir_apres(actions, i) if reussi(a) else None, tir and passe_du_tir(actions, tir)))
    note = lambda liste: (sum(bool(tir) for _, tir, _ in liste), sum(reussi(a) for a, *_ in liste))
    retenus = [(j, l) for j, l in par_joueur.items() if note(l)[0] >= DANGEREUX and note(l)[1] >= max(DRIBBLES, len(l) / 2)]
    return max(retenus, key=lambda c: note(c[1]), default=None)


# ---------- dessin ----------
def cadrage(taille, boite):
    """(largeur, x, y) en pixels de la photo affichée : le joueur en grand, tête en haut, sans laisser de vide dans ZONE_PHOTO ; None si
    le joueur en sort ou si la photo serait trop agrandie. boite : (gauche, haut, droite, bas) du joueur, en parts de la photo."""
    (l, h), (g, t, d, b), (zl, zh) = taille, boite, ZONE_PHOTO
    if not (0 <= g < d <= 1 and 0 <= t < b <= 1):
        return None
    k = max(zl / l, zh / h, min(780 / ((b - t) * h), 540 / ((d - g) * l)))
    x = max(zl - k * l, min(0, 290 - k * l * (g + d) / 2))
    y = max(zh - k * h, min(0, 60 - k * h * t))
    if k > 2 or x + k * l * g < -60 or x + k * l * d > zl or y + k * h * t < 0:
        return None
    return round(k * l), round(x), round(y)


def cadre(nombre, phrase, nom, sous, dessin, cles, corps=88, photo=None):
    """Page carrée : le chiffre et sa phrase d'un seul bloc, le dessin (960 px de large, 520 de haut) et ses clés. Avec photo (adresse,
    cadrage) : plus haute, le joueur à gauche du chiffre."""
    haut, image = (AVEC_PHOTO, '<div class="photo" style="background:url({}) {}px {}px / {}px auto no-repeat"></div>'.format(photo[0], *photo[1][1:], photo[1][0])) if photo else (COTE, "")
    bloc = (f'<div><div class="nom">{echappe(nom)}</div><div class="sous">{echappe(sous).replace(" · ", "<br>")}</div><div class="nombre">{nombre}</div><div class="phrase">{phrase}</div></div>' if photo else
            f'<div class="nombre">{nombre}</div><div><div class="phrase">{phrase}</div><div class="nom">{echappe(nom)}</div><div class="sous">{echappe(sous)}</div></div>')
    return f"""<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8">{COUV_POLICES}<style>
body{{margin:0;width:{COTE}px;height:{haut}px;overflow:hidden;position:relative;background:{FOND};color:#fff;font-family:Cairo,Tahoma,sans-serif}}
body>*{{position:absolute;right:56px;left:56px}} svg text{{font-family:Cairo,Tahoma,sans-serif;font-weight:700;text-anchor:middle}}
.tete{{top:40px;height:290px;display:flex;align-items:center;gap:36px;font-weight:700}} .nombre{{font-size:390px;line-height:290px;color:{OR}}}
.nombre small{{font-size:.6em;line-height:0}} .phrase{{font-size:{corps}px;line-height:1.25}} .nom{{font-size:60px;line-height:1.35;color:{OR}}} .sous{{font-size:32px;line-height:1.4;font-weight:400;color:{DOUX}}}
.cles{{bottom:78px;font-size:30px}} .legende{{display:flex;gap:28px;white-space:nowrap}} .legende i{{display:inline-block;width:22px;height:22px;border-radius:50%;margin-left:10px;vertical-align:-2px}}
.pied{{bottom:24px;display:flex;justify-content:space-between;font-size:26px;color:{DOUX}}} .pied b{{color:{RM};direction:ltr}}
.photo{{top:0;left:0;right:auto;width:{ZONE_PHOTO[0]}px;height:{ZONE_PHOTO[1]}px;-webkit-mask-image:linear-gradient(#000 72%,transparent),linear-gradient(90deg,#000 60%,transparent);-webkit-mask-composite:source-in}}
.photo+.tete{{top:36px;height:auto;display:block}} .photo+.tete .nom{{font-size:76px;color:#fff}} .photo+.tete .nombre{{font-size:320px;line-height:240px;margin:22px 0 18px}} .photo+.tete .phrase{{font-size:54px}}
</style></head><body>{image}<div class="tete">{bloc}</div>
<svg style="top:{haut - 710}px;left:0;right:0;overflow:visible" width="{COTE}" height="520" direction="ltr">{dessin}</svg>
<div class="cles">{cles}</div><div class="pied"><span>المصدر: أوبتا</span><b>@ElMadridistAlaa</b></div></body></html>"""


def texte(x, y, corps, contenu, couleur="#fff", sens="rtl"):
    return (f'<text x="{x:.1f}" y="{y:.1f}" direction="{sens}" font-size="{corps}" fill="{couleur}" stroke="{FOND}" stroke-width="{corps / 5:.0f}" '
            f'stroke-linejoin="round" paint-order="stroke">{contenu}</text>')


def ballon(x, y, r=28):
    """Dessiné, pas l'emoji : son aspect change avec la machine, et GitHub peut ne pas l'avoir."""
    pointe = lambda k, d: (x + d * r * math.sin(k * math.tau / 5), y - d * r * math.cos(k * math.tau / 5))
    coutures = "".join("M{:.1f} {:.1f}L{:.1f} {:.1f}".format(*pointe(k, 0.38), *pointe(k, 0.92)) for k in range(5))
    return (f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="#fff" stroke="{FOND}" stroke-width="3"/><path d="{coutures}" stroke="{FOND}" stroke-width="3"/>'
            f'<polygon points="{" ".join("{:.1f},{:.1f}".format(*pointe(k, 0.42)) for k in range(5))}" fill="{FOND}"/>')


def metres(x, y):
    """Point Opta -> mètres sur un terrain de 105 × 68, d'une ligne à l'autre : Opta place la surface à x = 83, pas à 88,5 / 1,05 = 84,3."""
    def entre(v, reperes):
        (a, b), (p, q) = next((c for c in zip(reperes, reperes[1:]) if v <= c[1][0]), reperes[-2:])
        return b + (q - b) * (v - a) / (p - a)
    return (entre(x, [(0, 0), (5.8, 5.5), (17, 16.5), (83, 88.5), (94.2, 99.5), (100, 105)]),
            entre(100 - y, [(0, 0), (21.1, 13.84), (36.8, 24.84), (45.2, 30.34), (54.8, 37.66), (63.2, 43.16), (78.9, 54.16), (100, 68)]))


def terrain(points, marge, trait=0.3):
    """La partie utile du terrain, but adverse à droite : (svg du fond, position en pixels d'un point Opta, hauteur). points : coordonnées Opta ; trait : opacité des lignes."""
    X, Y = zip(*(metres(*p) for p in points), (105, 30), (105, 38))  # 30 à 38 : le but
    k = min(960 / (107 - max(0, min(X) - 5)), 520 / (max(Y) - min(Y) + marge))
    haut = min(68, 520 / k)
    x0, y0 = 107 - 960 / k, min(max((min(Y) + max(Y)) / 2, haut / 2), 68 - haut / 2) - haut / 2
    M = lambda x, y: (60 + (x - x0) * k, (y - y0) * k)
    def rect(a, b, c, d, style=f'fill="none" stroke="{DOUX}" stroke-opacity="{trait}" stroke-width="2.5"'):
        (u, v), (p, q) = M(a, b), M(c, d)
        return f'<rect x="{u:.1f}" y="{v:.1f}" width="{p - u:.1f}" height="{q - v:.1f}" {style}/>'
    cx, cy = M(52.5, 34)
    lignes = (rect(0, 0, 105, 68) + rect(0, 0, 52.5, 68) + rect(88.5, 13.84, 105, 54.16) + rect(99.5, 24.84, 105, 43.16) + rect(0, 13.84, 16.5, 54.16)
              + f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{9.15 * k:.1f}" fill="none" stroke="{DOUX}" stroke-opacity="{trait}" stroke-width="2.5"/>'
              + rect(105, 30.34, 106.8, 37.66, 'fill="#fff" fill-opacity=".25" stroke="#fff" stroke-width="4"'))
    h = haut * k
    fond = (f'<defs><clipPath id="t"><rect x="58" y="-2" width="966" height="{h + 4:.1f}"/></clipPath></defs>'
            f'<rect x="60" width="960" height="{h:.1f}" rx="10" fill="{LIGNE}" fill-opacity=".7"/><g clip-path="url(#t)">{lignes}</g>')
    return fond, lambda x, y: M(*metres(x, y)), h


def fleche(a, b, retrait_a, retrait_b, couleur, epaisseur, pointe=None, pointille=False):
    """(svg, points du trait) de a vers b, raccourci aux deux bouts ; pointe : identifiant du marqueur."""
    d = math.dist(a, b)
    if d <= retrait_a + retrait_b + 2:
        return "", []
    p = lambda s: (a[0] + (b[0] - a[0]) * s / d, a[1] + (b[1] - a[1]) * s / d)
    (x0, y0), (x1, y1) = p(retrait_a), p(d - retrait_b)
    svg = (f'<path d="M{x0:.1f} {y0:.1f}L{x1:.1f} {y1:.1f}" stroke="{couleur}" stroke-width="{epaisseur}"'
           + (f' marker-end="url(#{pointe})"' if pointe else "") + (' stroke-dasharray="3 8"' if pointille else "") + "/>")
    return svg, [p(retrait_a + (d - retrait_a - retrait_b) * i / 20) for i in range(21)]


def place_libre(x, y, r, largeur, hauteur, boites, traits, h, biais=False):
    """Coin haut gauche d'un nom autour du point (x, y, rayon r), là où il couvre le moins de ronds, de noms et de traits.
    biais : aussi un peu plus loin, en biais (sur la carte du but, le nom y couvrirait le point de départ : Valencia)."""
    essais = ([(x - largeur / 2 + d, y + v) for d in (0, -largeur / 3, largeur / 3) for v in (r + 6, -r - hauteur - 4)]
              + [(x + r + 8, y - hauteur / 2), (x - r - largeur - 8, y - hauteur / 2)]
              + [(x + d, y - hauteur / 2 + v) for d in (r + 26, -r - largeur - 26) for v in (16, -16) if biais])
    def gene(c):
        couvert = sum(max(0, min(c[0] + largeur, bx + bl) - max(c[0], bx)) * max(0, min(c[1] + hauteur, by + bh) - max(c[1], by)) for bx, by, bl, bh in boites)
        dessus = sum(c[0] < u < c[0] + largeur and c[1] < v < c[1] + hauteur for u, v in traits)
        return 3 * couvert + 150 * dessus + 1e6 * (c[0] < 62 or c[0] + largeur > 1018 or c[1] < 0 or c[1] + hauteur > h)
    return min(essais, key=gene)


def carte_but(but, passes, recup, remise, nom, score, photo=None):
    """Page de la construction d'un but, ou None si sa dernière passe est trop courte pour se voir. nom : {playerId: nom affiché}."""
    fond, P, h = terrain([(a["x"], a["y"]) for a in (*passes, but, recup)] + [(p["endX"], p["endY"]) for p in passes], 9)
    points, depart = [P(a["x"], a["y"]) for a in (*passes, but)], P(recup["x"], recup["y"])
    if math.dist(points[-2], points[-1]) < 35:
        return None
    dessin, traits = [], []
    def trait(*args, **kw):
        svg, pts = fleche(*args, **kw)
        dessin.append(svg)
        traits.extend(pts)
    trait(depart, points[0], 24, 9, GRIS, 3, pointille=True)
    for i, p in enumerate(passes):
        derniere = i == len(passes) - 1
        couleur, rayon, fin = OR if derniere else GRIS, 30 if derniere else 9, P(p["endX"], p["endY"])
        ecart = math.dist(fin, points[i + 1])
        if ecart > rayon + 12:  # le receveur a avancé avec le ballon
            trait(fin, points[i + 1], 4, rayon, couleur, 3, pointille=True)
        trait(points[i], fin, 9, max(0, rayon + 2 - ecart), couleur, 12 if derniere else 4.5, "or" if derniere else "gris")
    trait(points[-1], P(100.6, valeur(but, "GoalMouthY") or 50), 30, 0, "#fff", 7, "blanc")
    dessin += [f'<circle cx="{x:.1f}" cy="{y:.1f}" r="8" fill="{GRIS}" stroke="{FOND}" stroke-width="2.5"/>' for x, y in points[:-2]]
    dessin.append('<circle cx="{:.1f}" cy="{:.1f}" r="13" fill="{}" stroke="{}" stroke-width="2.5"/>'.format(*points[-2], OR, FOND))
    pastille = lambda x, y, r: f'<g transform="translate({x:.1f} {y:.1f}) scale({r / 21:.2f})"><circle r="21" fill="{VERT if remise else ROUGE}" stroke="{FOND}" stroke-width="4"/>' + (
        '<path d="M-6 -10l17 10l-17 10z" fill="#fff"/></g>' if remise else '<path d="M-8 -8l16 16m0 -16l-16 16" stroke="#fff" stroke-width="5.5" stroke-linecap="round"/></g>')
    dessin += [pastille(*depart, 21), ballon(*points[-1])]
    boites = [(x - r, y - r, 2 * r, 2 * r) for (x, y), r in zip([depart, *points], [23] + [8] * (len(passes) - 1) + [13, 28])]
    for (x, y), r, joueur, couleur, corps in ((points[-1], 28, but, "#fff", 38), (points[-2], 13, passes[-1], OR, 38), (depart, 23, recup, "#fff", 33)):
        n = nom[joueur["playerId"]]
        largeur, hauteur = len(n) * corps * 0.56 + 16, corps + 12
        a, b = place_libre(x, y, r, largeur, hauteur, boites, traits, h)
        boites.append((a, b, largeur, hauteur))
        dessin.append(texte(a + largeur / 2, b + corps, corps, echappe(n), couleur))
    pointes = "".join(f'<marker id="{i}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="{t}" markerHeight="{t}" orient="auto"><path d="M0 0L10 5L0 10z" fill="{c}"/></marker>'
                      for i, c, t in (("or", OR, 2.9), ("gris", GRIS, 4), ("blanc", "#fff", 3.4)))
    cles = legende(("التمريرة الأخيرة", OR), ("بناء الهجمة", GRIS), fin=(
        f'<span><svg width="32" height="32" style="vertical-align:-7px;margin-left:10px">{pastille(16, 16, 14)}</svg>{remise or "استعادة الكرة"}</span>'))
    return cadre(len(passes), "تمريرات ثم هدف", nom[but["playerId"]], f"{score} · الدقيقة {minute(but)}",
                 f'<defs>{pointes}</defs><g transform="translate(0 {(520 - h) / 2:.1f})">{fond}{"".join(dessin)}</g>', cles, photo=photo)


def carte_rare(but, xg, nom, score, photo=None):
    """Page d'un but presque impossible : ses chances d'entrer, et le tir vu de derrière le tireur ; distance écrite s'il vient de loin."""
    x, y = metres(but["x"], but["y"])
    fond, large = 105 - x, abs(y - 34)
    haut, k = 90, min(430 / max(20, fond + 4), 480 / (large + 3))
    P = lambda x, y: (540 + (y - 34) * k, haut + (105 - x) * k)
    trait = f'fill="none" stroke="{DOUX}" stroke-opacity=".45" stroke-width="3"'
    surface = lambda demi, profondeur: f'<rect x="{540 - demi * k:.1f}" y="{haut}" width="{2 * demi * k:.1f}" height="{profondeur * k:.1f}" {trait}/>'
    arc = (9.15 ** 2 - 5.5 ** 2) ** 0.5 * k
    ici, cible = P(x, y), (P(105, metres(100, valeur(but, "GoalMouthY") or 50)[1])[0], haut - 10)
    dessin = (f'<defs><clipPath id="t"><rect x="60" y="0" width="960" height="520"/></clipPath><marker id="or" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="3" markerHeight="3" '
              f'orient="auto"><path d="M0 0L10 5L0 10z" fill="{OR}"/></marker></defs><rect x="60" y="{haut}" width="960" height="{520 - haut}" rx="10" fill="{LIGNE}" fill-opacity=".7"/>'
              f'<g clip-path="url(#t)">{surface(20.16, 16.5)}{surface(9.16, 5.5)}<path d="M{540 - arc:.1f} {haut + 16.5 * k:.1f}A{9.15 * k:.1f} {9.15 * k:.1f} 0 0 0 {540 + arc:.1f} {haut + 16.5 * k:.1f}" {trait}/></g>'
              f'<rect x="{540 - 3.66 * k:.1f}" y="{haut - 28}" width="{7.32 * k:.1f}" height="28" fill="#fff" fill-opacity=".25" stroke="#fff" stroke-width="4"/>'
              + fleche(ici, cible, 30, 0, OR, 12, "or")[0] + ballon(*ici))
    if fond > 16.5 or large > 20.16:  # hors de la surface ; de près, c'est l'angle qui rend le but difficile : la flèche le montre
        cote = 1 if ici[0] < cible[0] else -1
        dessin += texte((ici[0] + cible[0]) / 2 + cote * 130, (ici[1] + cible[1]) / 2 + 60, 46, f"{math.hypot(fond, large):.0f} مترًا")
    return cadre(f"{chances(xg)}<small>%</small>", f"فرصة هذه {'الرأسية' if 'Head' in bascules.quals(but) else 'التسديدة'}<br>لتصبح هدفًا", nom, f"{score} · الدقيقة {minute(but)}", dessin,
                 f'<span style="color:{DOUX}">حسب الأهداف المتوقعة (xG)</span>', corps=56, photo=photo)


def carte_gardien(tirs, xgot, nom, score, photo=None):
    """Page des tirs cadrés dans le but, vus par le tireur : surface du rond = xGOT (difficulté de l'arrêt), le plus dur en or ; ronds égaux
    si le xGOT d'un tir manque. Même échelle pour tous les matchs."""
    note = lambda a: xgot.get(int(a["id"])) or 0
    complet = all(note(a) for a in tirs)
    tirs = sorted(tirs, key=lambda a: -note(a))  # gros ronds dessous
    plus_dur = next((a for a in tirs if typ(a) != "Goal"), None) if complet else None
    g, haut, large, h = 70, 60, 940, 313  # but de 7,32 × 2,44 m : y de 54,8 à 45,2 et z de 0 à 38 en unités Opta
    dessin = [f'<path d="M{g + large * i / 24:.0f} {haut}v{h}" stroke="{GRILLE}" stroke-width="1.5"/>' for i in range(1, 24)]
    dessin += [f'<path d="M{g} {haut + h * i / 8:.0f}h{large}" stroke="{GRILLE}" stroke-width="1.5"/>' for i in range(1, 8)]
    dessin.append(f'<path d="M{g} {haut + h + 6}V{haut}h{large}V{haut + h + 6}" stroke="#fff" stroke-width="13" fill="none" stroke-linejoin="round"/>'
                  f'<path d="M20 {haut + h + 6}H{COTE - 20}" stroke="{DOUX}" stroke-width="3"/>')
    ronds = [(g + large * (54.8 - valeur(a, "GoalMouthY")) / 9.6, haut + h * (1 - (valeur(a, "GoalMouthZ") or 0) / 38), 100 * note(a) ** 0.5 if complet else 30, a) for a in tirs]
    for x, y, r, a in ronds:
        couleur = ADV if typ(a) == "Goal" else OR if a is plus_dur else RM
        dessin.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}" fill="{couleur}" stroke="#fff" stroke-width="{5 if a is plus_dur else 2.5}"/>')
    minutes = []
    for i, (x, y, r, a) in enumerate(ronds):  # minute dans le rond s'il est assez grand et dégagé, sinon à côté, au premier endroit libre
        corps = round(min(38, max(23, r * 0.75)))
        dedans = r >= 25 and all(math.hypot(x - u, y - v) > s + corps * 0.8 for u, v, s, _ in ronds[i + 1:])
        if not dedans:
            corps = 30 if a is plus_dur else 26
            autour = [(x + (r + corps * 0.95) * math.sin(t), y - (r + corps * 0.75) * math.cos(t)) for t in (k * math.pi / 8 * s for k in range(9) for s in (1, -1))]
            x, y = min(autour, key=lambda q: sum(math.hypot(q[0] - u, q[1] - v) < s + corps * 0.6 for u, v, s, _ in ronds) + sum(math.dist(q, m) < 45 for m in minutes)
                       + (min(abs(q[0] - g), abs(q[0] - g - large)) < 28 or not haut + 22 <= q[1] <= haut + h - 12))
        minutes.append((x, y))
        contenu = f"{a['minute'] + 1}'"
        if dedans:
            dessin.append(f'<text x="{x:.1f}" y="{y + corps * 0.36:.1f}" font-size="{corps}" fill="{FOND if a is plus_dur else "#fff"}">{contenu}</text>')
        else:
            dessin.append(texte(x, y + corps * 0.36, corps, contenu, OR if a is plus_dur else "#fff", "ltr"))
    buts = sum(typ(a) == "Goal" for a in tirs)
    n = len(tirs) - buts
    cles = legende(("تصدٍّ", RM), *([("هدف", ADV)] if buts else []), fin=f'<span style="color:{DOUX}">الرقم = الدقيقة</span>')
    return cadre(n, "تصديات" if n <= 10 else "تصديًا", nom, score, "".join(dessin), cles + ("<b>كلما كبرت الدائرة، كان التصدي أصعب</b>" if complet else ""), photo=photo)


def carte_createur(passes, createur_, nom, score, photo=None):
    """Page des passes suivies d'un tir : largeur de la flèche = xG de l'occasion, la plus grande en or et seule nommée."""
    fond, P, h = terrain([(a["x"], a["y"]) for p in passes for a in p[:2]] + [(p["endX"], p["endY"]) for p, _, _ in passes], 12)
    dessin = []
    for i, (passe, tir, xg) in reversed(list(enumerate(passes))):  # la plus grande en dernier, au-dessus
        a, b, s, l = P(passe["x"], passe["y"]), P(passe["endX"], passe["endY"]), P(tir["x"], tir["y"]), max(7, 56 * xg)
        d = math.dist(a, b) or 1
        ux, uy = (b[0] - a[0]) / d, (b[1] - a[1]) / d
        tete = min(d * 0.45, 20 + l * 0.9)
        col = (b[0] - ux * tete, b[1] - uy * tete)
        cote = lambda c, o: f"{c[0] - uy * o:.1f},{c[1] + ux * o:.1f}"
        contour = [cote(a, l * 0.3), cote(col, l / 2), cote(col, l / 2 + 10), cote(b, 0), cote(col, -l / 2 - 10), cote(col, -l / 2), cote(a, -l * 0.3)]
        dessin.append(f'<polygon points="{" ".join(contour)}" fill="{GRIS if i else OR}" stroke="{FOND}" stroke-width="2"/>')
        if i == 0:
            if typ(tir) == "Goal":
                dessin += [fleche(b, s, 0, 30, OR, 4, pointille=True)[0], ballon(*s, 30)]
            contenu = f"إلى {echappe(nom[tir['playerId']])} {minute(tir)}'"
            demi = len(contenu) * 10
            sous = b[1] < a[1] and a[1] + 90 < h or a[1] < 80  # le nom du côté opposé à la passe
            dessin.append(texte(min(max(a[0], 70 + demi), 1010 - demi), a[1] + l * 0.3 + 58 if sous else a[1] - 30, 42, contenu))
    return cadre(len(passes), "تمريرات صنعت الخطر", nom[createur_], score, f'<g transform="translate(0 {(520 - h) / 2:.1f})">{fond}{"".join(dessin)}</g>',
                 '<b style="font-size:34px">كلما كان السهم أعرض، كانت الفرصة أخطر</b>', corps=72, photo=photo)


def carte_dribbles(dribbles, joueur, nom, score, photo=None):
    """Page des dribbles d'un joueur à leur place sur le terrain : anneau doré pour les réussis, or plein pour ceux qu'un tir a suivis
    (le sien, sa passe clé, ou le tir d'un coéquipier, alors nommé), croix grise pour les ratés : le grand chiffre doré compte les marques dorées."""
    fond, P, h = terrain([(a["x"], a["y"]) for a, *_ in dribbles], 12, trait=0.17)
    rayon = lambda a, tir: 32 if tir else 17 if reussi(a) else 10
    dessin, noms, boites = [], [], []
    for a, tir, _ in dribbles:
        (x, y), r = P(a["x"], a["y"]), rayon(a, tir)
        boites.append((x - r, y - r, 2 * r, 2 * r))
    for a, tir, passe in sorted(dribbles, key=lambda d: (bool(d[1]), not reussi(d[0]))):  # les ratés au-dessus des réussis, l'or au-dessus de tout
        x, y = P(a["x"], a["y"])
        if not reussi(a):
            dessin += [f'<path d="M{x - 8:.1f} {y - 8:.1f}l16 16m0 -16l-16 16" stroke="{c}" stroke-width="{l}" stroke-linecap="round"/>' for c, l in ((FOND, 10), (GRIS, 4))]
            continue
        dessin.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{32 if tir else 14}" fill="{OR if tir else FOND}" stroke="{FOND if tir else OR}" stroke-width="{3 if tir else 5}"/>')
        if tir:
            but = typ(tir) == "Goal"
            if tir["playerId"] == joueur:
                fait = "هدفه" if but else "تسديدته"
            elif passe and passe["playerId"] == joueur:
                fait = "تمريرة حاسمة" if but else "تمريرة مفتاحية"
            else:
                fait = f"{'هدف' if but else 'تسديدة'} {echappe(nom[tir['playerId']])}"
            contenu = f"{fait} {minute(tir)}"
            large = 19 * len(contenu)
            u, v = place_libre(x, y, 32, large, 36, boites, [], h, biais=True)
            boites.append((u, v, large, 36))
            noms.append(texte(u + large / 2, v + 30, 36, contenu, OR))
    reussis = sum(reussi(a) for a, *_ in dribbles)
    cles = legende(("بعدها تسديدة أو هدف", OR), ("مراوغة ناجحة", f"radial-gradient({FOND} 45%, {OR} 50%)"), fin=f'<span style="color:{DOUX}">✕ غير ناجحة</span>' if reussis < len(dribbles) else "")
    return cadre(reussis, f"{'مراوغات' if reussis < 11 else 'مراوغة'} ناجحة<br>من أصل {len(dribbles)}", nom[joueur], score,
                 f'<g transform="translate(0 {(520 - h) / 2:.1f})">{fond}{"".join(dessin + noms)}</g>', cles, corps=76, photo=photo)


# ---------- les cartes d'un match ----------
def cartes(dossier, score, photo=None):
    """[(nom du fichier, page HTML, ce qu'elle montre, (nom, numéro) du joueur)] des cartes que ce match mérite ; [] sans actions WhoScored.
    photo : voir cadre."""
    page = Path(dossier) / "whoscored.html"
    if not page.exists():
        return []
    d = whoscored.lire(page.read_text(encoding="utf-8"))
    actions = bascules.preparer(d)[0]
    reel = next(d[c] for c in ("home", "away") if d[c]["name"] == "Real Madrid")
    equipe, nom = reel["teamId"], {p["playerId"]: nom_arabe(p["name"]) for p in reel["players"]}
    maillot = {p["playerId"]: (p["name"], p["shirtNo"]) for p in reel["players"]}
    fm = Path(dossier) / "fotmob.json"
    tirs = (json.loads(fm.read_text(encoding="utf-8"))["content"].get("shotmap") or {}).get("shots") or [] if fm.exists() else []
    par_tir = lambda cle: {int(t["id"]): t.get(cle) for t in tirs}
    faites = []
    for but, passes in buts_construits(actions, equipe):
        if html := carte_but(but, passes, *debut(actions, passes[0]), nom, score, photo):
            faites.append(("carte-but", html, f"construction du but de {nom[but['playerId']]} ({minute(but)}) : {len(passes)} passes, départ de l'action, dernière passe, tir",
                           maillot[but["playerId"]]))
            break
    xg = par_tir("expectedGoals")
    if but := but_rare(actions, equipe, xg):
        faites.append(("carte-rare", carte_rare(but, xg[int(but["id"])], nom[but["playerId"]], score, photo),
                       f"but presque impossible de {nom[but['playerId']]} ({minute(but)}) : {chances(xg[int(but['id'])])} % de chances de marquer, trajectoire du tir", maillot[but["playerId"]]))
    if gardien := arrets(actions, equipe):
        faites.append(("carte-gardien", carte_gardien(gardien[1], par_tir("expectedGoalsOnTarget"), nom[gardien[0]], score, photo),
                       f"arrêts de {nom[gardien[0]]} : place et minute de chaque tir cadré, taille = difficulté de l'arrêt (xGOT)", maillot[gardien[0]]))
    if meilleur := createur(actions, equipe, xg):
        faites.append(("carte-createur", carte_createur(meilleur[1], meilleur[0], nom, score, photo),
                       f"passes de {nom[meilleur[0]]} suivies d'un tir, dans le jeu : largeur = xG de l'occasion", maillot[meilleur[0]]))
    if meilleur := dribbleur(actions, equipe):
        faites.append(("carte-dribbles", carte_dribbles(meilleur[1], meilleur[0], nom, score, photo),
                       f"dribbles de {nom[meilleur[0]]} : {sum(reussi(a) for a, *_ in meilleur[1])} réussis sur {len(meilleur[1])}, en or les {sum(bool(t) for _, t, _ in meilleur[1])} suivis d'un tir ou d'un but", maillot[meilleur[0]]))
    return faites


def avec_photo(dossier, nom, photo, boite):
    """La carte `nom` refaite avec cette photo du joueur, dans <dossier>/photos/ (hors des graphiques proposés), ou None si le cadrage ne convient pas."""
    from PIL import Image
    with Image.open(photo) as im:
        place = cadrage(im.size, boite)
    if not place:
        return None
    score = titre_match(json.loads((Path(dossier) / "sofascore.json").read_text(encoding="utf-8"))["event"])
    html = next(c[1] for c in cartes(dossier, score, (Path(photo).resolve().as_uri(), place)) if c[0] == nom)
    png = Path(dossier).resolve() / "photos" / f"{nom}.png"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        return png if capture(html, png, COTE, AVEC_PHOTO, Path(tmp)) else None
