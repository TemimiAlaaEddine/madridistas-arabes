"""Tests de onze.py (image de la composition officielle) : fenêtre, composition « predicted » refusée, places sur le terrain."""
import json
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import calendrier
import fotmob
import onze
import threads

sys.stdout.reconfigure(encoding="utf-8")  # console Windows : l'arabe fait échouer print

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
            {"id": 77, "status": {"utcTime": "2026-12-06T15:15:00.000Z"}, "pageUrl": "/matches/athletic-vs-real"}]}}}}}
    assert chemin == "/match/77", chemin  # le lien de FotMob peut ouvrir le match retour
    return {"content": {"lineup": {"lineupType": type_compo[0], "homeTeam": {"id": 8650, "name": "Athletic Club", "starters": []},
                                   "awayTeam": {"id": 8633, "name": "Real Madrid", "formation": "4-2-3-1", "starters": titulaires,
                                                "subs": [{"name": "Andriy Lunin"}, {"name": "Thiago Pitarch"}, {"name": "Jesús Fortea", "shirtNumber": "32"}]}}}}


vraie, fotmob.page = fotmob.page, page
claude, calendrier.nom_arabe_claude = calendrier.nom_arabe_claude, lambda nom: "أتلتيك بلباو" if nom == "Athletic Club" else nom
try:
    assert onze.fotmob(datetime(2026, 12, 6, 15, 15)) is None
    type_compo[0] = "standard"
    formation, joueurs, adverse, banc = onze.fotmob(datetime(2026, 12, 6, 15, 15))
    assert formation == "4-2-3-1" and joueurs[1] == ("فالفيردي", .292, .875, 8) and joueurs[8][0] == "أردا غولر"
    assert adverse == "أتلتيك بلباو" and banc == [("لونين", 13), ("تياغو بيتارش", 27), ("فورتيا", "32")]  # numéro du match, sinon config.json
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
# les 11 noms en texte (13 déc.) : 11 joueurs différents de l'effectif, sinon le post attend la carte
onze_ok = ("📋 التشكيلة الرسمية أمام أوساسونا\n\n▪️ الحارس: كورتوا\n▪️ الدفاع: فالفيردي، روديغر، هاوسن، ألفارو كاريراس\n"
           "▪️ الوسط: برناردو، كامافينغا، غولر\n▪️ الهجوم: فينيسيوس، مبابي، بيلينغهام\n\n#الليغا")
assert onze.onze_complet(onze_ok)
assert not onze.onze_complet(onze_ok.replace("، بيلينغهام", ""))  # 10 noms
assert not onze.onze_complet(onze_ok.replace("بيلينغهام", "مبابي"))  # deux fois le même
assert not onze.onze_complet(onze_ok.replace("بيلينغهام", "بودمير"))  # pas de l'effectif
assert onze.onze_complet(onze_ok.replace("كورتوا", "خافي نافارو").replace("غولر", "سيرخيو مارتينيز"))  # jeunes du Castilla
assert all(onze.onze_complet(onze_ok.replace("غولر", n)) for n in ("رشاد فتّال", "رشاد فتال", "رشاد", "ترينت ألكسندر-أرنولد"))  # avec ou sans chadda
assert not onze.onze_complet(onze_ok.replace("غولر", "مارتينيز"))  # Joan ou Sergio ? la carte tranche
assert len(set(onze.JOUEURS_AR.values())) == len(onze.JOUEURS_AR) and all(f"{l.title()} = {a}" in threads.REGLES for l, a in onze.JOUEURS_AR.items())
juvenil = onze_ok.replace("بيلينغهام", "جاكوبو أورتيغا")
assert onze.onze_complet(juvenil, club=True) and not onze.onze_complet(juvenil)  # inconnu : le club fait foi, pas un média
assert not onze.onze_complet(onze_ok.replace("، بيلينغهام", ""), club=True) and not onze.onze_complet(onze_ok.replace("بيلينغهام", "مبابي"), club=True)
assert not onze.onze_complet(onze_ok.replace("\n\n#", "\n▪️ البدلاء: لونين، ميليتاو\n\n#"))  # remplaçants mêlés
assert onze.CONFIRME.search("Es oficial: Mourinho pone") and onze.CONFIRME.search("CONFIRMED lineups") and not onze.CONFIRME.search("Posible once")

# raisons des absences : Sofascore, FotMob en secours ; malade, incertain ou choix du coach : ni blessé ni suspendu
import match
vrais = match.sofascore, calendrier.evenement, fotmob.match_du, fotmob.page
try:
    calendrier.evenement = lambda debut: {"id": 1, "homeTeam": {"id": 9}, "awayTeam": {"id": calendrier.SOFA_EQUIPE}}
    manque = lambda nom, raison, texte, type_="missing": {"player": {"name": nom}, "type": type_, "reason": raison, "description": texte}  # noqa: E731
    match.sofascore = lambda chemin: {"home": {}, "away": {"missingPlayers": [
        manque("Raúl Asencio", 1, "Leg Injury"), manque("Rodrygo", 1, None), manque("Aurélien Tchouaméni", 13, "red_card_suspension"),
        manque("Endrick", 1, "Illness"), manque("Ferland Mendy", 1, "Thigh Injury", "doubtful"), manque("Brahim Díaz", 4, "coach_decision"),
        manque("Inconnu", 1, "Leg Injury")]}}
    assert onze.raisons_absences(d) == {"أسينسيو": "blessé", "رودريغو": "blessé", "تشواميني": "suspendu"}
    match.sofascore = lambda chemin: {"home": {}, "away": {}}
    fotmob.match_du = lambda debut: {"pageUrl": "x"}
    fotmob.page = lambda chemin: {"content": {"lineup": {"homeTeam": {"id": 9}, "awayTeam": {"id": fotmob.EQUIPE, "unavailable": [
        {"name": "Rodrygo", "unavailability": {"type": "injury"}}, {"name": "Endrick", "unavailability": {"type": "suspension"}}]}}}}
    assert onze.raisons_absences(d) == {"رودريغو": "blessé", "إندريك": "suspendu"}
    fotmob.match_du = lambda debut: None
    assert onze.raisons_absences(d) is None
finally:
    match.sofascore, calendrier.evenement, fotmob.match_du, fotmob.page = vrais

# Sofascore d'abord, FotMob seulement s'il n'a rien
vrais, lus = (onze.prochain, onze.sofascore, onze.fotmob, onze.rendre), []
onze.prochain, onze.rendre = (lambda utc=None: d), (lambda compo, png, debut: compo)
onze.fotmob = lambda debut: lus.append("fotmob") or "fotmob"
try:
    with tempfile.TemporaryDirectory() as tmp:
        onze.sofascore = lambda debut: "sofascore"
        assert onze.image(tmp) == "sofascore" and not lus
        onze.sofascore = lambda debut: None
        assert onze.image(tmp) == "fotmob"
        onze.sofascore = lambda debut: 1 / 0
        assert onze.image(tmp) == "fotmob"
finally:
    onze.prochain, onze.sofascore, onze.fotmob, onze.rendre = vrais
print("OK onze")
