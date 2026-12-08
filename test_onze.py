"""Tests de onze.py (image de la composition officielle) : fenêtre, composition « predicted » refusée, places sur le terrain."""
import json
import tempfile
from datetime import datetime
from pathlib import Path

import calendrier
import fotmob
import onze

with tempfile.TemporaryDirectory() as tmp:
    fichier, calendrier.FICHIER = calendrier.FICHIER, Path(tmp) / "matchs.json"
    try:
        calendrier.FICHIER.write_text(json.dumps([{"debut": "2026-12-06T15:15:00"}]), encoding="utf-8")
        d = datetime(2026, 12, 6, 15, 15)
        assert onze.prochain(datetime(2026, 12, 6, 13, 54)) is None  # 1 h 21 avant
        assert onze.prochain(datetime(2026, 12, 6, 13, 55)) == d and onze.prochain(datetime(2026, 12, 6, 15, 14)) == d
        assert onze.prochain(d) is None  # coup d'envoi : plus de recherche
        assert onze.attendre(datetime(2026, 12, 6, 13, 0)) and not onze.attendre(d) and not onze.attendre(datetime(2026, 12, 6, 12, 0))
        assert onze.image(tmp, datetime(2026, 12, 6, 12, 0)) is None  # hors fenêtre : rien n'est lu
    finally:
        calendrier.FICHIER = fichier

# FotMob : composition « predicted » (le onze du match précédent recopié) refusée, la confirmée lue avec ses places
titulaires = [{"name": n, "horizontalLayout": {"x": x, "y": y}} for n, x, y in
              [("Thibaut Courtois", .1, .5), ("Federico Valverde", .292, .875), ("Antonio Rüdiger", .292, .625), ("Dean Huijsen", .292, .375),
               ("Marc Cucurella", .292, .125), ("Aurélien Tchouaméni", .485, .7), ("Eduardo Camavinga", .485, .3), ("Yan Diomande", .678, .837),
               ("Arda Güler", .678, .5), ("Vinícius Júnior", .678, .163), ("Kylian Mbappé", .87, .5)]]
type_compo = ["predicted"]


def page(chemin):
    if "fixtures" in chemin:
        return {"fallback": {"team-8633": {"fixtures": {"allFixtures": {"fixtures": [
            {"status": {"utcTime": "2026-12-06T15:15:00.000Z"}, "pageUrl": "/matches/athletic-vs-real"}]}}}}}
    return {"content": {"lineup": {"lineupType": type_compo[0], "homeTeam": {"id": 8650, "name": "Athletic Club", "starters": []},
                                   "awayTeam": {"id": 8633, "name": "Real Madrid", "formation": "4-2-3-1", "starters": titulaires,
                                                "subs": [{"name": "Andriy Lunin"}, {"name": "Thiago Pitarch"}]}}}}


vraie, fotmob.page = fotmob.page, page
claude, calendrier.nom_arabe_claude = calendrier.nom_arabe_claude, lambda nom: "أتلتيك بلباو" if nom == "Athletic Club" else nom
try:
    assert onze.fotmob(datetime(2026, 12, 6, 15, 15)) is None
    type_compo[0] = "standard"
    formation, joueurs, adverse, banc = onze.fotmob(datetime(2026, 12, 6, 15, 15))
    assert formation == "4-2-3-1" and joueurs[1] == ("فالفيردي", .292, .875, 8) and joueurs[8][0] == "أردا غولر"
    assert adverse == "أتلتيك بلباو" and banc == [("لونين", 13), ("تياغو بيتارش", 27)]  # numéros de config.json
finally:
    fotmob.page, calendrier.nom_arabe_claude = vraie, claude

# terrain : le Real attaque vers le haut, sa droite à droite de l'image (Valverde à droite, Cucurella à gauche, Courtois en bas)
import cartes
m = {"theme": "liga", "real": "", "adverse": "", "ligue": "", "adv": adverse, "competition": "الليغا، الجولة 15",
     "date": cartes.date_ar(datetime(2026, 12, 6, 15, 15)), "stade": "سان ماميس"}
html = cartes.html_compo(m, formation, joueurs, banc)
assert "أمام أتلتيك بلباو" in html and '<em class="titre">27</em>تياغو بيتارش' in html and "18:15 بتوقيت مكة" in html
assert '<i class="titre">8</i><b>فالفيردي</b>' in html
place = lambda nom: html.split(f"<b>{nom}</b>")[0].rsplit('style="', 1)[1]  # noqa: E731
assert "left:87.5%" in place("فالفيردي") and "left:12.5%" in place("كوكوريا")
assert int(place("كورتوا").split("top:")[1].split("px")[0]) > int(place("مبابي").split("top:")[1].split("px")[0])
print("OK onze")
