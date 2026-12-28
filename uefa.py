"""Classement UEFA des clubs (coefficient sur 5 saisons) : la force de l'adversaire pour comparer les matchs d'un joueur (postes.forme).

Usage : python uefa.py     (chaque lundi, workflow revue_sources.yml : une requête sur uefa.com, sans Claude, gardée dans uefa.json)
"""
import json
import sys

from calendrier import GENERIQUES, adversaire_de, lire_matchs
from commun import BASE, lire_page, maintenant, plat

URL = "https://comp.uefa.com/v2/coefficients?coefficientRange=OVERALL&coefficientType=MEN_CLUB&language=EN&page=1&pagesize=500&seasonYear={}"
FICHIER = BASE / "uefa.json"


def classement(reponse):
    """{"espagne": points, "clubs": [[noms, points]]}, du mieux au moins bien classé. Règle de l'UEFA : un club a au moins les points de son pays."""
    membres = sorted(reponse["data"]["members"], key=lambda m: m["overallRanking"]["position"])
    points = lambda m: max(m["overallRanking"]["totalPoints"], m["overallRanking"]["nationalAssociationPoints"])
    noms = lambda m: list(dict.fromkeys(m["member"][k] for k in ("displayName", "internationalName", "displayOfficialName")))
    return {"espagne": next(m["overallRanking"]["nationalAssociationPoints"] for m in membres if m["member"]["countryCode"] == "ESP"),
            "clubs": [[noms(m), points(m)] for m in membres if "Real Madrid" not in noms(m)]}  # jamais son propre adversaire


def points(club, donnees=None):
    """Points UEFA d'un adversaire du Real ; absent du classement (pas d'Europe depuis 5 ans : Elche, Valencia…), ceux de l'Espagne."""
    donnees = donnees or json.loads(FICHIER.read_text(encoding="utf-8"))
    mots = lambda nom: set(plat(nom).replace("-", " ").split()) - GENERIQUES
    cherche = mots(club)
    # shortcut: un adversaire de Copa de division inférieure compte comme un petit de Liga ; à séparer si ses matchs entrent dans les notes
    return next((pts for noms, pts in donnees["clubs"] if any((m := mots(n)) and (m <= cherche or cherche <= m) for n in noms)), donnees["espagne"])


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print("\n## Classement UEFA des prochains adversaires\n")
    jour = maintenant()
    try:
        donnees = classement(json.loads(lire_page(URL.format(jour.year + (jour.month >= 7)))))
    except (OSError, ValueError, KeyError, TypeError, StopIteration) as err:
        print(f"⚠️ classement illisible ({err!r}) : uefa.json gardé tel quel.")
    else:
        FICHIER.write_text(json.dumps(donnees, ensure_ascii=False) + "\n", encoding="utf-8")
        for club in dict.fromkeys(adversaire_de(m["match"]) for m in lire_matchs()):
            print(f"- {club} : {points(club, donnees):.0f} points")
