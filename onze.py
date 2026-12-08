"""Carte de la composition officielle du Real Madrid (cartes.html_compo) : les 11 titulaires numérotés à leur place, jointe au post « 📋 التشكيلة »
(le texte ne liste plus les joueurs, choix de l'utilisateur du 4 déc.).

Positions lues sur FotMob (page du match, sans Bright Data) dès que sa composition n'est plus « predicted » (avant la
confirmation, FotMob recopie le onze du match précédent) ; Sofascore en secours à partir de 55 min avant le coup d'envoi
(Edge, sinon Bright Data). Recherche de 1 h 20 avant le coup d'envoi jusqu'au coup d'envoi.

Usage : python onze.py AAAA-MM-JJTHH:MM:SS   (coup d'envoi UTC d'un match joué : refait son image dans sortie/)
"""
import re
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from commun import BASE, maintenant, plat

DEBUT, SECOURS = timedelta(minutes=80), timedelta(minutes=55)  # avant le coup d'envoi
JOUEURS_AR = {  # nom court arabe, comme dans les tweets ; un nom absent est demandé à Claude
    "thibaut courtois": "كورتوا", "andriy lunin": "لونين", "sergio mestre": "مستري", "raul asencio": "أسينسيو",
    "eder militao": "ميليتاو", "dean huijsen": "هاوسن", "trent alexander-arnold": "ترينت", "ibrahima konate": "كوناتي",
    "marc cucurella": "كوكوريا", "alvaro carreras": "كاريراس", "antonio rudiger": "روديغر", "ferland mendy": "ميندي",
    "denzel dumfries": "دمفريز", "jude bellingham": "بيلينغهام", "eduardo camavinga": "كامافينغا", "federico valverde": "فالفيردي",
    "rodrygo": "رودريغو", "aurelien tchouameni": "تشواميني", "arda guler": "أردا غولر", "bernardo silva": "برناردو سيلفا",
    "vinicius junior": "فينيسيوس", "endrick": "إندريك", "kylian mbappe": "مبابي", "carlos espi": "إسبي", "brahim diaz": "إبراهيم دياز",
    "yan diomande": "ديوماندي", "thiago pitarch": "تياغو بيتارش",
}


def prochain(utc=None):
    """Coup d'envoi (UTC) du match de matchs.json dans la fenêtre de la composition (1 h 20 avant, jusqu'au coup d'envoi), sinon None."""
    from calendrier import lire_matchs
    now = utc or maintenant()
    for m in lire_matchs():
        try:
            d = datetime.fromisoformat(m["debut"])
        except (KeyError, ValueError):
            continue
        if d - DEBUT <= now < d:
            return d
    return None


def attendre(utc=None):
    """Le post « 📋 التشكيلة » attend son image : un match commence dans moins de 3 h (au coup d'envoi, il part sans elle)."""
    from calendrier import lire_matchs
    now = utc or maintenant()
    return any(timedelta(0) < datetime.fromisoformat(m["debut"]) - now < timedelta(hours=3) for m in lire_matchs() if m.get("debut"))


def nom_ar(nom):
    if plat(nom).strip() in JOUEURS_AR:
        return JOUEURS_AR[plat(nom).strip()]
    try:
        from commun import appeler_claude
        ar = appeler_claude(f"Écris le nom de famille du footballeur « {nom} » tel que l'écrivent les médias sportifs arabes "
                            "(beIN, Kooora), en lettres arabes seulement, et rien d'autre.", "sonnet", "low").strip()
        return ar if len(ar) < 30 and re.search(r"[؀-ۿ]", ar) else nom
    except BaseException:  # noqa: BLE001 - Claude absent ou en échec : le nom latin plutôt que pas d'image
        return nom


def fotmob(debut):
    """(formation, [(nom, x, y, numéro)], adversaire, [(nom, numéro)] du banc) du Real si FotMob a la composition confirmée,
    sinon None. x : de son but (0) au but adverse (1) ; y : de la gauche (0) à la droite (1) du Real (Valverde arrière droit à
    0,875 le 2 déc.). Numéros : config.json (cartes.numero)."""
    import fotmob as f
    match = f.match_du(debut)
    if not match:
        return None
    lu = f.page(match["pageUrl"])["content"].get("lineup") or {}
    if lu.get("lineupType") == "predicted":
        return None
    real = next((lu[c] for c in ("homeTeam", "awayTeam") if (lu.get(c) or {}).get("id") == f.EQUIPE
                 or "Real Madrid" in (lu.get(c) or {}).get("name", "")), None)
    titulaires = (real or {}).get("starters") or []
    if len(titulaires) != 11:
        return None
    from calendrier import nom_arabe_claude
    adverse = next((lu[c].get("name") for c in ("homeTeam", "awayTeam") if lu.get(c) and lu[c] is not real), None)
    from cartes import numero
    return (real.get("formation"), [(nom_ar(j["name"]), j["horizontalLayout"]["x"], j["horizontalLayout"]["y"], numero(j["name"])) for j in titulaires],
            nom_arabe_claude(adverse) if adverse else "", [(nom_ar(j["name"]), numero(j["name"])) for j in real.get("subs") or []])


def sofascore(debut):
    """Même chose depuis Sofascore (composition « confirmed ») ; places tirées de la formation, joueurs dans l'ordre donné."""
    from calendrier import SOFA_EQUIPE, evenement, nom_arabe
    from cartes import numero
    from match import sofascore as lire
    evt = evenement(debut.isoformat())
    if not evt:
        return None
    lu = lire(f"event/{evt['id']}/lineups")
    if not lu.get("confirmed"):
        return None
    real = lu["home" if evt["homeTeam"]["id"] == SOFA_EQUIPE else "away"]
    titulaires = [j for j in real.get("players", []) if not j.get("substitute")]
    formation = real.get("formation") or ""
    lignes = [1] + [int(n) for n in formation.split("-") if n.isdigit()]
    if len(titulaires) != 11 or sum(lignes) != 11:
        return None
    # shortcut: chaque ligne supposée donnée de la droite vers la gauche du Real (ordre habituel de Sofascore), à vérifier au 1er secours
    joueurs, i = [], 0
    for r, n in enumerate(lignes):
        for k in range(n):
            nom = titulaires[i]["player"]["name"]
            joueurs.append((nom_ar(nom), 0.1 + 0.77 * r / (len(lignes) - 1), 1 - (k + 0.5) / n, numero(nom)))
            i += 1
    adverse = evt["awayTeam" if evt["homeTeam"]["id"] == SOFA_EQUIPE else "homeTeam"]
    return formation, joueurs, nom_arabe(adverse), [(nom_ar(j["player"]["name"]), numero(j["player"]["name"])) for j in real.get("players", []) if j.get("substitute")]


def image(dossier=None, utc=None):
    """PNG de la composition du match en cours de fenêtre (faite une fois, reprise ensuite), ou None tant qu'elle n'est pas confirmée."""
    debut = prochain(utc)
    if not debut:
        return None
    dossier = Path(dossier or tempfile.gettempdir())
    png = dossier / f"onze-{debut:%Y%m%dT%H%M}.png"
    if png.exists():
        return png
    try:
        compo = fotmob(debut)
    except (OSError, ValueError, KeyError, TypeError) as err:
        print(f"  ! composition : FotMob illisible ({err})")
        compo = None
    if not compo and (utc or maintenant()) >= debut - SECOURS:
        try:
            compo = sofascore(debut)
        except Exception as err:  # noqa: BLE001 - Sofascore refusé, Bright Data épuisé : passage suivant
            print(f"  ! composition : Sofascore aussi illisible ({err})")
    if not compo:
        return None
    return rendre(compo, png, debut)


def rendre(compo, png, debut):
    """Carte de la composition (cartes.html_compo) : thème de la compétition, en-tête du match, numéros."""
    import cartes
    formation, joueurs, adverse, banc = compo
    try:
        m = cartes.entete_match(debut)
    except Exception as err:  # noqa: BLE001 - FotMob ou Claude en échec : la carte sans logos ni thème plutôt que pas d'image
        print(f"  ! composition : en-tête du match incomplet ({err})")
        m = {"theme": "neutre", "real": "", "adverse": "", "ligue": "", "adv": "", "competition": "", "date": cartes.date_ar(debut), "stade": ""}
    m["adv"] = m["adv"] or adverse
    return cartes.rendre(cartes.html_compo(m, formation, joueurs, banc), png)


if __name__ == "__main__":
    d = datetime.fromisoformat(sys.argv[1])
    sortie = BASE / "sortie"
    print(rendre(fotmob(d), sortie / f"onze-{d:%Y%m%dT%H%M}.png", d))
