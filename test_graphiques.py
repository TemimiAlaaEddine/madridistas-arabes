"""Vérification rapide, sans navigateur ni réseau : python test_graphiques.py (le rendu PNG se vérifie avec graphiques.py)."""
import sys

import graphiques as g

sys.stdout.reconfigure(encoding="utf-8")  # console Windows : l'arabe fait échouer print

stats = {"statistics": [{"period": "ALL", "groups": [{"statisticsItems": [
    {"key": "ballPossession", "homeValue": 32, "awayValue": 68}, {"key": "expectedGoals", "homeValue": 0.18, "awayValue": 2.34}]}]}]}
svg = g.comparaison(stats, rm_dom=False, noms=("ريال مدريد", "فالنسيا"))
assert "68%" in svg and "2.34" in svg and "0.18" in svg, "valeurs du Real Madrid (à l'extérieur) bien lues"

joueur = lambda nom: {"name": nom, "fieldTranslations": {"shortNameTranslation": {"ar": f"ك. {nom}"}}}
tirs = [{"isHome": False, "time": 28, "xg": 0.1, "shotType": "goal", "player": joueur("فالفيردي"), "playerCoordinates": {"x": 20, "y": 40}},
        {"isHome": True, "time": 60, "xg": 0.05, "shotType": "miss", "player": joueur("سادق"), "playerCoordinates": {"x": 15, "y": 50}},
        {"isHome": False, "time": 75, "xg": 0.5, "shotType": "goal", "goalType": "own", "player": joueur("غايا"), "playerCoordinates": {"x": 5, "y": 50}}]
courbe = g.chronologie(tirs, rm_dom=False, noms=("ريال مدريد", "فالنسيا"), officiel={True: 0.6, False: 0.05})
assert "فالفيردي د28" in courbe and "غايا" not in courbe, "but marqué nommé, but contre son camp sans point"
assert "0.60" in courbe, "total officiel affiché en bout de courbe"
resume, carte = g.carte_tirs(tirs, rm_dom=False, xg_officiel=0.6)
assert resume.startswith("2 تسديدة") and carte.count("<circle cx") == 2 + 1, "seulement les tirs du Real Madrid (+ point de penalty)"
assert g.nom_court(joueur("كورتوا")) == "كورتوا"
assert g.nom_court({"name": "Yan Diomande", "fieldTranslations": {"shortNameTranslation": {"ar": "ي. ديوماند"}}}) == "ديوماندي", "graphie maison avant Sofascore"
print("OK")

# momentum : deux buts proches partagent une étiquette, un but en fin de match garde la sienne dans le cadre
import bascules
vraies_periodes, bascules.periodes = bascules.periodes, lambda *a: [{"mom": 10, "m0": 0, "nom": "0'-90'"}]
but = lambda m, equipe=g.fotmob.EQUIPE: {"eventType": "Goal", "teamId": equipe, "min": m}
fm = {"general": {"homeTeam": {"id": g.fotmob.EQUIPE}}, "content": {"momentum": {"main": {"data": [{"minute": m, "value": 5} for m in range(1, 91)]}},
      "shotmap": {"shots": [but(87), but(51), but(69), but(77), but(89), but(52, 1)]}}}
svg = g.momentum(fm, ("ريال مدريد", "أوساسونا"))
assert all(x in svg for x in (">51'<", ">69'<", ">77'<", ">87' 89'<", ">52'<")), "étiquettes séparées, sauf les buts trop proches"
assert svg.count("stroke-dasharray") == 1 and ">90'<" in svg and ">105'<" not in svg
# prolongation : axe jusqu'à la 120e, trait de séparation à la 90e, et sa propre bande
bascules.periodes = vraies_periodes
fm["content"]["momentum"]["main"]["data"] = [{"minute": m, "value": 5} for m in (*range(1, 46), 45.5, *range(46, 91), 90.5, *range(91, 121), 120.5)]
svg = g.momentum(fm, ("ريال مدريد", "أتلتيكو مدريد"))
assert svg.count("stroke-dasharray") == 2 and all(x in svg for x in (">120'<", "46&#x27;-90+&#x27;", "91&#x27;-120+&#x27;")), svg
print("OK momentum")

# Sofascore sans xG ni xA par joueur (Real Ávila, Coupe) : pas de graphique des joueurs, au lieu de tout faire échouer
assert g.joueurs({"home": {"players": [{"player": {"name": "Endrick"}, "statistics": {"minutesPlayed": 90}}]}}, True) is None
print("OK joueurs sans xG")
