"""Classement UEFA des clubs (coefficient sur 5 saisons) : la force de l'adversaire, affichée au calendrier de la revue du lundi (calendrier.py,
qui l'actualise : une requête sur uefa.com, sans Claude) et utilisée pour comparer les matchs d'un joueur (postes.forme)."""
import json

from calendrier import GENERIQUES
from commun import BASE, lire_page, maintenant, plat

URL = "https://comp.uefa.com/v2/coefficients?coefficientRange=OVERALL&coefficientType=MEN_CLUB&language=EN&page=1&pagesize=500&seasonYear={}"
FICHIER = BASE / "uefa.json"
GRAND, PETIT = 100, 30  # choix validé le 28 déc. 2026 ; nos adversaires de la saison : 50 points en moyenne


def classement(reponse):
    """{"espagne": points, "clubs": [[noms, points, pays]]}, du mieux au moins bien classé. Règle de l'UEFA : un club a au moins les points de son pays."""
    membres = sorted(reponse["data"]["members"], key=lambda m: m["overallRanking"]["position"])
    points = lambda m: max(m["overallRanking"]["totalPoints"], m["overallRanking"]["nationalAssociationPoints"])
    noms = lambda m: list(dict.fromkeys(m["member"][k] for k in ("displayName", "internationalName", "displayOfficialName")))
    return {"espagne": next(m["overallRanking"]["nationalAssociationPoints"] for m in membres if m["member"]["countryCode"] == "ESP"),
            "clubs": [[noms(m), points(m), m["member"]["countryCode"]] for m in membres if "Real Madrid" not in noms(m)]}  # jamais son propre adversaire


def lire():
    return json.loads(FICHIER.read_text(encoding="utf-8"))


def trouver(club, espagnol, donnees):
    """Points UEFA d'un club, None s'il n'est pas classé. `espagnol` (match de Liga, de Copa…) : cherché parmi les clubs d'Espagne seulement,
    un club étranger peut porter le même nom."""
    mots = lambda nom: set(plat(nom).replace("-", " ").split()) - GENERIQUES
    cherche = mots(club)
    return next((pts for noms, pts, pays in donnees["clubs"] if (pays == "ESP" or not espagnol)
                 and any((m := mots(n)) and (m <= cherche or cherche <= m) for n in noms)), None)


def points(club, espagnol, donnees=None):
    """Points UEFA d'un adversaire du Real ; absent du classement (pas d'Europe depuis 5 ans : Elche, Valencia…), ceux de l'Espagne."""
    donnees = donnees or lire()
    # shortcut: un adversaire de Copa de division inférieure compte comme un petit de Liga ; à séparer si ses matchs entrent dans les notes
    pts = trouver(club, espagnol, donnees)
    return donnees["espagne"] if pts is None else pts


def force(club, espagnol, donnees=None):
    """La force de l'adversaire en clair, pour le calendrier."""
    pts = trouver(club, espagnol, donnees or lire())
    if pts is None:
        return "pas classé à l'UEFA"
    return f"UEFA {pts:.0f} points, " + ("grand" if pts >= GRAND else "petit" if pts < PETIT else "moyen")


def actualiser():
    """Relit le classement ; en cas de panne, garde uefa.json et renvoie l'avertissement à afficher."""
    jour = maintenant()
    try:
        donnees = classement(json.loads(lire_page(URL.format(jour.year + (jour.month >= 7)))))
    except (OSError, ValueError, KeyError, TypeError, StopIteration) as err:
        return f"⚠️ classement UEFA illisible ({err!r}) : points de la dernière lecture."
    FICHIER.write_text(json.dumps(donnees, ensure_ascii=False) + "\n", encoding="utf-8")
    return ""
