"""Données et photos d'un match pour une vidéo d'analyse (/video). La page de la vidéo les lit, video.mjs la filme.

    python video.py matchs/<dossier> --action 64:40-65:00               -> les événements Opta de l'action, ballon compris
    python video.py matchs/<dossier> videos/<dossier> 28 12 presse-16   -> videos/<dossier>/donnees.js, avec ces photos du match
        --periodes 0-45,45-65   minutes à comparer (0-45,45-90 par défaut)

donnees.js : MATCH = {periodes: [{real, adverse, recuperations}], photos}. real et adverse : {numéro: [x, y]}, moyenne des touches
de balle des joueurs encore sur le terrain à la fin de la période. recuperations : [[x, y]] du Real. Repère Opta : x de 0 (but de
l'équipe) à 100, y de 0 (sa droite) à 100. photos : {nom: image dans la page, sinon le canvas ne pourrait pas être filmé}.
"""
import argparse
import base64
import json
import subprocess
from collections import defaultdict
from pathlib import Path

import galerie
import whoscored
from match import WS_EQUIPE

ARRETES = {"CornerTaken", "Penalty", "ThrowIn", "FreekickTaken"}
RECUPERATIONS = {"BallRecovery", "Interception", "Tackle"}


def seconde(e):
    """Seconde de jeu ; le temps additionnel de la 1re mi-temps reste avant la 45e minute."""
    s = e["minute"] * 60 + e.get("second", 0)
    return min(s, 45 * 60 - 1) if e["period"]["value"] == 1 else s


def periode(d, debut, fin):
    numeros = {p["playerId"]: p["shirtNo"] for c in ("home", "away") for p in d[c]["players"]}
    touches, sortis, recuperations, derniere = defaultdict(lambda: defaultdict(list)), set(), [], (None, 0)
    for e in d["events"]:
        joueur, genre, s, real = e.get("playerId"), e["type"]["displayName"], seconde(e), e["teamId"] == WS_EQUIPE
        if e["period"]["value"] not in (1, 2) or not joueur or not debut * 60 <= s < fin * 60:
            continue
        if genre == "SubstitutionOff":
            sortis.add(joueur)
        if e.get("isTouch") and not ARRETES & {q["type"]["displayName"] for q in e["qualifiers"]}:
            touches[real][joueur].append((e["x"], e["y"]))
        if real and genre in RECUPERATIONS and e["outcomeType"]["value"] == 1:
            if derniere[0] != joueur or s - derniere[1] > 5:  # tacle puis ballon gardé : une seule récupération
                recuperations.append([e["x"], e["y"]])
            derniere = (joueur, s)
    moyennes = {real: {numeros[j]: [round(sum(v) / len(p), 1) for v in zip(*p)] for j, p in t.items() if j not in sortis}
                for real, t in touches.items()}
    return {"real": moyennes.get(True, {}), "adverse": moyennes.get(False, {}), "recuperations": recuperations}


def action(d, debut, fin):
    """Une ligne par événement entre deux instants (secondes), pour rejouer l'action avec les vraies positions."""
    noms = d["playerIdNameDictionary"]
    for e in d["events"]:
        if debut <= seconde(e) <= fin and e.get("playerId"):
            arrivee = f" -> ({e['endX']}, {e['endY']})" if "endX" in e else ""
            but = f" cage y={e['goalMouthY']}" if "goalMouthY" in e else ""
            yield (f"{e['minute']}:{e.get('second', 0):02d} {'Real' if e['teamId'] == WS_EQUIPE else 'adverse'} {noms[str(e['playerId'])]} "
                   f"{e['type']['displayName']}/{e['outcomeType']['displayName']} ({e['x']}, {e['y']}){arrivee}{but}")


def photo(nom, dossier, ids):
    """Photo en data URL : celle du club dans sa taille d'origine (scl=1), sinon le fichier déjà enregistré pour les articles."""
    fichier = dossier / "photos" / f"{nom}.jpg"
    octets = b""
    if nom.isdigit() and 0 < int(nom) <= len(ids):
        try:
            octets = galerie.lire(galerie.IMAGE.format(ids[int(nom) - 1]).replace("wid=1200", "scl=1"))
        except subprocess.SubprocessError:
            print(f"  ! photo {nom} : taille d'origine indisponible, fichier de l'article utilisé")
    return "data:image/jpeg;base64," + base64.b64encode(octets or fichier.read_bytes()).decode()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("match", type=Path)
    p.add_argument("video", type=Path, nargs="?")
    p.add_argument("photos", nargs="*")
    p.add_argument("--periodes", default="0-45,45-90")
    p.add_argument("--action")
    a = p.parse_args()
    d = whoscored.lire((a.match / "whoscored.html").read_text(encoding="utf-8"))
    if a.action:
        print(*action(d, *(int(m) * 60 + int(s) for m, s in (t.split(":") for t in a.action.split("-")))), sep="\n")
    if a.video:
        url = galerie.chronique(a.match.name[:10]) if a.photos else None
        ids = galerie.photos(galerie.lire(url).decode("utf-8", "replace")) if url else []
        donnees = {"periodes": [periode(d, *map(int, x.split("-"))) for x in a.periodes.split(",")],
                   "photos": {n: photo(n, a.match, ids) for n in a.photos}}
        a.video.mkdir(parents=True, exist_ok=True)
        (a.video / "donnees.js").write_text(f"const MATCH={json.dumps(donnees)}", encoding="utf-8")
        print(f"{a.video / 'donnees.js'} : {len(donnees['periodes'])} périodes, {len(donnees['photos'])} photos")


if __name__ == "__main__":
    main()
