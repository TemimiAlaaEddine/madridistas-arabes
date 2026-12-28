"""Vérification rapide, sans navigateur ni réseau : python test_cartes_opta.py (le rendu PNG se vérifie avec graphiques.py)."""
import sys
import tempfile
from pathlib import Path

import cartes_opta as c

sys.stdout.reconfigure(encoding="utf-8")
REAL, ADV = 52, 9
NOMS = {1: "كورتوا", 2: "هاوسن", 3: "غولر", 4: "مبابي"}


def action(n, type_, equipe=REAL, joueur=3, x=50, y=50, fin=None, t=None, periode=1, reussi=1, qualifs=(), **plus):
    valeurs = [q if isinstance(q, tuple) else (q, None) for q in qualifs]
    a = {"id": 1000 + n, "eventId": n, "teamId": equipe, "playerId": joueur, "type": {"displayName": type_}, "outcomeType": {"value": reussi},
         "period": {"value": periode}, "x": x, "y": y, "minute": n, "t": n / 20 if t is None else t, "isTouch": type_ != "Foul",
         "qualifiers": [{"type": {"displayName": q}, "value": v} for q, v in valeurs]}
    return a | ({"endX": fin[0], "endY": fin[1]} if fin else {}) | plus


passe = lambda n, x, y, u, v, joueur=3, **kw: action(n, "Pass", joueur=joueur, x=x, y=y, fin=(u, v), **kw)
perte = action(1, "Pass", ADV, reussi=0)
tacle = action(2, "Tackle", joueur=2, x=30, y=70)
suite = [passe(4, 32, 70, 50, 60, 4), passe(5, 51, 60, 70, 30), passe(6, 72, 30, 88, 50)]
but = action(7, "Goal", joueur=4, x=89, y=50, isShot=True, qualifs=[("GoalMouthY", 48)])
match = [perte, tacle, action(3, "BallRecovery", joueur=4, x=31, y=70), *suite, but]

# but : passes depuis la récupération, premier joueur qui prend le ballon (pas le premier passeur)
(b, passes), = c.buts_construits(match, REAL)
assert passes == suite and c.debut(match, passes[0]) == (tacle, None)
assert c.debut([perte, *suite], suite[0]) == (suite[0], None), "ballon rendu directement : le premier passeur"
html = c.carte_but(b, passes, *c.debut(match, passes[0]), NOMS, "ريال مدريد 1-0 خيتافي")
assert all(x in html for x in (">3</div>", "هاوسن", "غولر", "مبابي", "استعادة الكرة", "خيتافي", "الدقيقة 8")) and c.VERT not in html
touche = passe(4, 32, 100, 50, 60, 2, qualifs=["ThrowIn"])
assert c.debut([perte, touche], touche) == (touche, "رمية تماس")
html = c.carte_but(but, [touche, *suite[1:]], touche, "رمية تماس", NOMS, "")
assert "رمية تماس" in html and "استعادة الكرة" not in html and c.ROUGE not in html, "jeu arrêté : pas de fausse récupération"
assert c.debut([action(1, "Goal", ADV), suite[0]], suite[0])[1] == c.debut([suite[0]], suite[0])[1] == c.ENGAGEMENT
assert not c.buts_construits([*match[:-1], but | {"qualifiers": [{"type": {"displayName": "Penalty"}}]}], REAL)
assert not c.buts_construits([perte, *suite[1:], but], REAL), "2 passes : pas de construction à montrer"
courte = [*suite[:2], passe(6, 88.5, 50, 89, 50)]
assert c.carte_but(but, courte, tacle, None, NOMS, "") is None, "dernière passe cachée sous le ballon"

# but presque impossible
but2 = action(8, "Goal", joueur=3, x=75, y=61, isShot=True, periode=2, qualifs=[("GoalMouthY", 46)]) | {"minute": 91}
assert c.but_rare([but, but2], REAL, {but["id"]: 0.048, but2["id"]: 0.024}) is but2, "le moins probable des deux"
assert not c.but_rare([but], REAL, {but["id"]: 0.06}) and not c.but_rare([but], REAL, {}) and not c.but_rare([but], ADV, {but["id"]: 0.02})
assert (c.minute(but), c.minute(but2), c.minute(but2 | {"minute": 89}), c.minute(but | {"minute": 45})) == ("8", "\u200e90+2", "90", "\u200e45+1")
html = c.carte_rare(but2, 0.0242, "فالفيردي", "")
assert "2<small>%" in html and "26 مترًا" in html and "التسديدة" in html and "90+2" in html
html = c.carte_rare(but | {"qualifiers": [{"type": {"displayName": "Head"}}]}, 0.001, "مبابي", "")
assert "1<small>%" in html and "مترًا" not in html and "الرأسية" in html, "jamais 0 % ; de près, pas de distance"

assert "35 مترًا" in c.carte_rare(but | {"x": 85, "y": 97}, 0.02, "مبابي", ""), "loin sur le côté : hors de la surface aussi"

# gardien
tir = lambda n, type_="SavedShot", **kw: action(n, type_, ADV, 90, isShot=True, qualifs=[("GoalMouthY", 46 + n % 8), ("GoalMouthZ", 10), *kw.pop("q", ())], **kw)
arret = lambda n, joueur=1, **kw: action(n, "Save", joueur=joueur, x=2, **kw)
cadres = [tir(n) for n in range(10, 15)]
saves = [arret(n) for n in range(10, 15)]
bloque = [tir(20, q=["Blocked"]), arret(20, 2, qualifs=["OutfielderBlock"])]
assert c.arrets(cadres + saves + bloque, REAL) == (1, cadres), "tir contré par un défenseur : ni tir cadré ni arrêt"
assert c.arrets(cadres + saves + [tir(15, "Goal")], REAL) and not c.arrets(cadres + saves + [tir(15, "Goal"), tir(16, "Goal")], REAL)
assert not c.arrets(cadres + saves + [arret(30)], REAL), "un arrêt de plus que de tirs : compte faux, pas de carte"
assert not c.arrets(cadres + saves[:4] + [arret(14, 5)], REAL), "deux gardiens"
assert not c.arrets(cadres[:4] + saves[:4], REAL)
xgot = {1010 + i: v for i, v in enumerate((0.04, 0.64, 0.01, 0.09, 0.16))}
html = c.carte_gardien(cadres, xgot, "كورتوا", "")
assert 'direction="rtl"' not in html, "minute « 66' », pas « '66 »"
assert 'r="80.0"' in html and 'r="20.0"' in html and "أصعب" in html, "surface proportionnelle au xGOT"
html = c.carte_gardien(cadres, {}, "كورتوا", "")
assert html.count('r="30.0"') == 5 and "أصعب" not in html, "sans xGOT : ronds égaux, sans la phrase"

# créateur
tirs = [action(41 + 2 * i, "SavedShot", joueur=4, x=88, y=50, isShot=True, qualifs=["Assisted", ("RelatedEventId", 40 + 2 * i)]) for i in range(4)]
assists = [passe(40 + 2 * i, 60 + i, 30, 85, 50) for i in range(4)]
xg = {t["id"]: v for t, v in zip(tirs, (0.1, 0.7, 0.2, 0.3))}
joueur, faites = c.createur(assists + tirs, REAL, xg)
assert joueur == 3 and [p[2] for p in faites] == [0.7, 0.3, 0.2, 0.1]
html = c.carte_createur(faites, joueur, NOMS, "")
assert html.count("<polygon") == 4 and html.count("إلى") == 1 and "مبابي 44'" in html, "seule la plus grande est nommée, aucun ballon sans but"
assert not c.createur(assists + tirs, REAL, xg | {tirs[3]["id"]: 0.5}), "aucune ne se détache"
corner = [assists[1] | {"qualifiers": [{"type": {"displayName": "CornerTaken"}}]}]
assert not c.createur(assists[:1] + corner + assists[2:] + tirs, REAL, xg), "corner écarté"
assert not c.createur(assists + tirs, REAL, {}), "sans xG"

# dribbles
dribble = lambda n, joueur=4, **kw: action(n, "TakeOn", joueur=joueur, x=60 + n, y=70, **kw)
frappe = lambda n, type_="SavedShot": action(n, type_, joueur=3, x=88, isShot=True)
serie = [dribble(1), frappe(2), dribble(4), dribble(5, reussi=0), frappe(6, "Goal"), dribble(10), action(11, "Pass", ADV), frappe(12),
         dribble(20), passe(21, 90, 0, 95, 50, qualifs=["CornerTaken"]), frappe(22), dribble(30), dribble(31, 2), frappe(35)]
joueur, faits = c.dribbleur(serie, REAL)
assert joueur == 4 and [t and t["eventId"] for _, t, _ in faits] == [2, 6, None, None, None, None], "ballon rendu, corner, tir trop tard : dribble sans suite"
html = c.carte_dribbles(faits, joueur, NOMS, "")
assert ">5</div>" in html and "من أصل 6" in html and "تسديدة غولر 3" in html and "هدف غولر 7" in html and "غير ناجحة" in html
assert html.count(f'r="32" fill="{c.OR}"') == 2 and html.count(f'stroke="{c.OR}"') == 3, "5 marques dorées pour le grand 5 : 2 pleines, 3 anneaux"
assert "غير ناجحة" not in c.carte_dribbles([d for d in faits if c.reussi(d[0])], joueur, NOMS, ""), "aucun raté : pas de croix dans les clés"
assert c.dribbleur([*serie[:2], *(dribble(40 + n) for n in range(4))], REAL), "un tir suffit"
assert not c.dribbleur([dribble(40 + n) for n in range(6)], REAL) and not c.dribbleur(serie[:8], REAL), "aucun tir ; moins de 5 réussis"
assert not c.dribbleur(serie + [dribble(40 + n, reussi=0) for n in range(5)], REAL), "moins de la moitié réussis"
fin = lambda type_, tireur, passeur: c.carte_dribbles([(dribble(1), frappe(3, type_) | {"playerId": tireur}, passeur and passe(2, 60, 50, 88, 50, passeur))], 4, NOMS, "")
assert "هدفه 4" in fin("Goal", 4, 3) and "تسديدته 4" in fin("SavedShot", 4, None), "son propre tir"
assert "تمريرة حاسمة 4" in fin("Goal", 3, 4) and "تمريرة مفتاحية 4" in fin("SavedShot", 3, 4) and "غولر" not in fin("SavedShot", 3, 4), "sa passe clé"
assert "تسديدة غولر 4" in fin("SavedShot", 3, 2), "la passe clé d'un autre"

# passes qui cassent les lignes
fiche = lambda *v: {"content": {"playerStats": {i: {"name": n, "shirtNumber": str(i), "teamName": e, "stats": [{"stats": {"Line breaking passes": {"stat": {"value": x}}}}]}
                                                for i, (n, e, x) in enumerate(v)}}}
RM_ = "Real Madrid"
joueurs = c.casseurs(fiche(("Arda Güler", RM_, 9), ("Dean Huijsen", RM_, 17), ("Autre", "Getafe", 30)))
assert [j[1:] for j in joueurs] == [("1", 17), ("0", 9)], "les joueurs adverses ne comptent pas"
html = c.carte_lignes(joueurs, "")
assert ">17</div>" in html and html.count(f'height="74" rx="8" fill="{c.OR}"') == 1
assert not c.casseurs(fiche(("A", RM_, 16), ("B", RM_, 3))) and not c.casseurs(fiche(("A", RM_, 18), ("B", RM_, 18))) and not c.casseurs({"content": {}})

# occasions gâchées
rate = lambda n, x, y, type_="MissedShots", **kw: action(n, type_, joueur=4, x=x, y=y, isShot=True, qualifs=["BigChance"], **kw)
rates = [rate(50, 90, 50), rate(51, 90, 51), rate(52, 88, 30), rate(53, 86, 70), rate(54, 92, 40)]
xg = {a["id"]: v for a, v in zip(rates, (0.1, 0.5, 0.2, 0.3, 0.4))}
faites_ = c.gachees([*rates, rate(55, 95, 50, "Goal")], REAL, xg)
assert [a["eventId"] for a in faites_] == [51, 54, 53, 52, 50], "le but ne compte pas ; la plus grosse d'abord"
html = c.carte_gachees(faites_, xg, NOMS, "")
assert ">5</div>" in html and html.count(f'fill="{c.ROUGE}"') == 5 and html.count("مبابي") == 4 and "مبابي 51" not in html, "5 ronds rouges, 4 nommés"
assert html.count('r="6" fill="#fff"') == 1 and f"line-height:290px;color:{c.ROUGE}" in html, "un trait : seul nommé dont le rond en touche un autre"
assert not c.gachees(rates[:3], REAL, xg) and not c.gachees(rates, REAL, {}) and not c.gachees(rates, ADV, xg)

# pressing par mi-temps
gagne = lambda n, x, periode: [action(n, "Pass", ADV, x=40, periode=periode), action(n, "Tackle", x=x, periode=periode), action(n, "BallRecovery", x=x, periode=periode)]
jeu = [a for n in range(3) for a in gagne(n, 70, 1)] + [a for n in range(8) for a in gagne(50 + n, 60, 2)] + gagne(70, 20, 2)
mi_temps = c.pressing(jeu, REAL)
assert [(len(g), h, p) for g, h, p in mi_temps] == [(3, 3, 1), (9, 8, 1)], "tacle puis ballon ramassé : une seule récupération"
html = c.carte_pressing(mi_temps, "")
assert ">8</div>" in html and "في الشوط الثاني" in html and html.count(f'r="11" fill="{c.OR}"') == 11
assert not c.pressing(jeu + [a for n in range(2) for a in gagne(20 + n, 70, 1)], REAL), "5 puis 8 : pas assez de contraste"
assert not c.pressing(jeu[:-6], REAL), "7 au plus"

# ballons perdus par un joueur
rates = [action(100 + n, ("Pass", "TakeOn", "BallTouch")[n % 3], joueur=4, x=60, reussi=0) for n in range(19)]
jeu = [*rates, action(130, "Dispossessed", joueur=4, x=70), action(133, "SavedShot", ADV, 9, isShot=True), action(140, "Pass", joueur=4)]
joueur, pertes = c.perdant(jeu, REAL, {1}, {4: 20})
assert joueur == 4 and len(pertes) == 20 and [t and t["eventId"] for _, t in pertes][-1] == 133, "la passe réussie ne compte pas"
assert not c.perdant(jeu, REAL, {1}, {4: 21}) and not c.perdant(jeu, REAL, {1}, {}), "Sofascore dit autre chose, ou rien : pas de carte"
assert not c.perdant(jeu, REAL, {4}, {4: 20}) and not c.perdant(jeu[1:], REAL, {1}, {4: 19}), "gardien ; sous le seuil"
assert c.tir_suivant([jeu[19], action(131, "BallRecovery"), jeu[20]], 0, 1, ADV) is None, "ballon repris avant le tir"
assert c.perdant([*jeu, action(150, "OffsidePass", joueur=4)], REAL, {1}, {4: 21}), "passe à un joueur hors-jeu : perdue aussi"
html = c.carte_pertes(pertes, "مبابي", "")
assert ">20</div>" in html and html.count(f'stroke="{c.ROUGE}"') == 20 and "تسديدة للخصم" in html and "نصف ملعبه" not in html
assert "منها 20 في نصف ملعبه" in c.carte_pertes([(a | {"x": 20}, None) for a, _ in pertes], "مبابي", "")

# lignes d'Opta posées sur celles du terrain dessiné
proche = lambda a, b: all(abs(u - v) < 0.01 for u, v in zip(a, b))
assert proche(c.metres(83, 78.9), (88.5, 13.84)) and proche(c.metres(17, 21.1), (16.5, 54.16)) and proche(c.metres(50, 50), (52.5, 34))
assert c.metres(83.7, 65)[0] > 88.5 and c.metres(100.6, 50)[0] > 105, "but de Leipzig dans la surface ; ballon au fond du but"

# photo du joueur dans la carte
assert "photo\"" not in html and "height:1080px" in html
html = c.carte_createur(faites, joueur, NOMS, "", ("file:///p.jpg", (1200, -100, -20)))
assert "url(file:///p.jpg) -100px -20px / 1200px auto" in html and "height:1350px" in html
l, x, y = c.cadrage((1200, 800), (0.4, 0.1, 0.6, 0.9))
assert l > 1200 and x <= 0 and y <= 0 and x + l >= 670 and y + l * 2 / 3 >= 660 and 200 < x + l * 0.5 < 380, "joueur à gauche, aucun vide"
assert c.cadrage((1200, 800), (0.45, 0.4, 0.5, 0.6)) is None, "joueur trop petit : photo floue"
assert c.cadrage((1200, 800), (0, 0.1, 1, 0.9)) is None and c.cadrage((1200, 800), (40, 10, 60, 90)) is None

assert c.nom_arabe("Andrii Lunin") == c.nom_arabe("Andriy Lunin") == "لونين" and c.nom_arabe("Joueur Inconnu") == "Joueur Inconnu"
assert c.cartes("matchs/inexistant", "") == []

# une carte qui plante ne fait pas perdre les autres
with tempfile.TemporaryDirectory() as t:
    Path(t, "whoscored.html").write_text("", encoding="utf-8")
    vrais = c.whoscored.lire, c.bascules.preparer, c.but_rare
    c.whoscored.lire = lambda _: {k: {"name": n, "teamId": e, "players": [{"playerId": i, "name": x, "shirtNo": i} for i, x in enumerate(("Thibaut Courtois", "Dean Huijsen", "Arda Güler", "Kylian Mbappé"), 1)]}
                                  for k, n, e in (("home", RM_, REAL), ("away", "Getafe", ADV))}
    c.bascules.preparer = lambda _: (match + serie,)
    c.but_rare = lambda *_: 1 / 0
    try:
        assert [x[0] for x in c.cartes(t, "")] == ["carte-but", "carte-dribbles"]
    finally:
        c.whoscored.lire, c.bascules.preparer, c.but_rare = vrais
print("OK cartes Opta")
