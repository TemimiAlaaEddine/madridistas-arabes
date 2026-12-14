"""Carte de la composition officielle du Real Madrid (cartes.html_compo) : les 11 titulaires numérotés à leur place, publiée en 2e post
après les 11 noms en texte (choix du 13 déc. : le texte attendait la carte, 14 à 19 min de retard sur trois matchs).

Positions lues sur Sofascore (Edge, sinon Bright Data) dès que sa composition est « confirmed » ; FotMob en secours, dès que la
sienne n'est plus « predicted » (avant, un onze supposé ; le 13 déc., encore faux 31 min avant le match). Recherche de 1 h 20 avant le coup d'envoi jusqu'au coup d'envoi.

Usage : python onze.py AAAA-MM-JJTHH:MM:SS   (coup d'envoi UTC d'un match joué : refait son image dans sortie/)
"""
import re
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from commun import BASE, maintenant, plat

DEBUT = timedelta(minutes=80)  # avant le coup d'envoi
JOUEURS_AR = {  # nom court arabe, donné à Claude dans threads.REGLES ; un nom absent lui est demandé
    "thibaut courtois": "كورتوا", "andriy lunin": "لونين", "raul asencio": "أسينسيو",
    "eder militao": "ميليتاو", "dean huijsen": "هاوسن", "trent alexander-arnold": "أرنولد", "ibrahima konate": "كوناتي",
    "marc cucurella": "كوكوريا", "alvaro carreras": "كاريراس", "antonio rudiger": "روديغر", "ferland mendy": "ميندي",
    "denzel dumfries": "دمفريز", "jude bellingham": "بيلينغهام", "eduardo camavinga": "كامافينغا", "federico valverde": "فالفيردي",
    "rodrygo": "رودريغو", "aurelien tchouameni": "تشواميني", "arda guler": "أردا غولر", "bernardo silva": "برناردو سيلفا",
    "vinicius junior": "فينيسيوس", "endrick": "إندريك", "kylian mbappe": "مبابي", "carlos espi": "إسبي", "brahim diaz": "إبراهيم دياز",
    "yan diomande": "ديوماندي", "thiago pitarch": "تياغو بيتارش",
}
CASTILLA_AR = {  # effectif du club au 13 déc. (realmadrid.com), noms latins de Sofascore ; à revoir chaque été
    "sergio mestre": "ميستري", "javi navarro": "نافارو", "ferran quetglas": "كيتغلاس", "diego arroyo": "أرويو", "ilya voloshyn": "فولوشين",
    "jesus fortea": "فورتيا", "diego aguado": "أغوادو", "mario rivas": "ريفاس", "joan martinez": "خوان مارتينيز",
    "oscar naasei": "ناسي", "lamini fati": "لاميني", "jorge cestero": "ثيستيرو", "hugo de llanos": "دي يانوس",
    "pol fortuny": "فورتوني", "alvaro leiva": "ليفا", "izan regueira": "ريغيرا", "sergio martinez": "سيرخيو مارتينيز",
    "alexis ciria": "ثيريا", "roberto martin": "روبرتو مارتين", "daniel mesonero": "ميسونيرو", "daniel yanez": "يانييز",
    "rachad fettal": "رشاد فتّال", "angel carvajal": "أنخيل كارفاخال",
}
# pour les consignes de rédaction ; les jeunes à part : jamais comptés parmi les absents d'une liste
NOMS_EFFECTIF = " ; jeunes du Castilla : ".join("، ".join(f"{latin.title()} = {ar}" for latin, ar in d.items()) for d in (JOUEURS_AR, CASTILLA_AR))
PREMIERE = list(JOUEURS_AR.values())  # équipe première : à jour à chaque départ, un joueur vendu serait dit absent à chaque liste
JOUEURS_AR |= CASTILLA_AR


CONFIRME = re.compile(r"ofici|confirm", re.I)  # titre d'un média qui annonce le onze officiel (« Es oficial », « CONFIRMED », « compositions officielles »)


# titres fixes, sans accord avec le nombre (choix de l'utilisateur, 14 déc.)
RAISONS = (("blessé", "المصابون"), ("suspendu", "الموقوفون"), (None, "خارج القائمة"))
LIGNE_ABSENTS = re.compile(r"\s*(?:▪️\s*)?(الغائب\w*|المصابون|الموقوفون|خارج القائمة)\s*:\s*(.*)")  # « الغائبان » : écrit par Claude


def lignes_des_postes(tweet):
    """Noms écrits dans chaque ligne « ▪️ poste: nom، nom », sans les lignes d'absents."""
    return [[n.strip() for n in l.split(":", 1)[1].split("،")] for l in tweet.splitlines()
            if l.startswith("▪️") and ":" in l and not LIGNE_ABSENTS.match(l)]


def noms_des_postes(tweet):
    return [n for noms in lignes_des_postes(tweet) for n in noms]


def reconnus(tweet):
    """Joueurs des lignes « ▪️ poste: nom، nom » (sauf les absents), graphie de JOUEURS_AR ; [] si un nom n'est pas sûr."""
    mots = lambda nom: set(re.findall(r"\w+", re.sub("[\u064b-\u0652]", "", nom)))  # noqa: E731 - sans voyelles ni chadda (« فتّال »)
    noms = [mots(n) for n in noms_des_postes(tweet)]
    # « ألفارو كاريراس » pour « كاريراس », « برناردو » pour « برناردو سيلفا » : reconnu si un seul joueur correspond
    trouves = [[j for j in JOUEURS_AR.values() if n and (mots(j) <= n or n <= mots(j))] for n in noms]
    return [t[0] for t in trouves] if all(len(t) == 1 for t in trouves) else []


def onze_complet(tweet, club=False):
    """Le tweet donne-t-il 11 titulaires différents ? Les noms du club font foi, même un jeune inconnu ; ceux d'un média doivent
    être de l'effectif."""
    noms = [n for n in noms_des_postes(tweet) if n] if club else reconnus(tweet)
    return len(noms) == 11 == len(set(noms))


def avec_absents(tweet, presents=None, raisons=None):
    """Liste des convoqués avec ses absents calculés : l'équipe première moins les convoqués (l'article ne cite que quelques
    absents, ou aucun : Athletic, 5 déc.), par raison (raisons_absences) : blessés, suspendus, puis « خارج القائمة », toujours vrai
    (repos, choix, gêne) ; « الغائبون » si aucune source ne donne de raison. presents : noms arabes lus sur la page du club
    (cartes.presents) ; sinon ceux du tweet, laissé tel quel si la liste est incomplète ou un nom pas sûr."""
    if presents is None and len(presents := reconnus(tweet)) < 18:
        return tweet
    absents = [j for j in PREMIERE if j not in presents]
    groupes = [(titre, [j for j in absents if raisons.get(j) == r]) for r, titre in RAISONS] if raisons else [("الغائبون", absents)]
    lignes = [l for l in tweet.split("\n") if not LIGNE_ABSENTS.match(l)]
    fin = max(i for i, l in enumerate(lignes) if l.startswith("▪️")) + 1
    lignes[fin:fin] = [f"▪️ {titre}: {'، '.join(noms)}" for titre, noms in groupes if noms]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lignes)).strip()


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
    """Un post « 📋 التشكيلة » sans les 11 noms sûrs attend son image : un match commence dans moins de 3 h (au coup d'envoi, il part sans elle)."""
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


def raisons_absences(debut):
    """{nom arabe: « blessé » ou « suspendu »} du Real pour le match, lu sur Sofascore, FotMob en secours ; None sans rien. Un
    malade ou un joueur incertain n'est ni l'un ni l'autre."""
    def lire_sofascore():
        from calendrier import SOFA_EQUIPE, evenement
        from match import sofascore as lire
        evt = evenement(debut.isoformat())
        cote = lire(f"event/{evt['id']}/lineups")["home" if evt["homeTeam"]["id"] == SOFA_EQUIPE else "away"]
        for j in cote.get("missingPlayers") or []:
            texte = (j.get("description") or "").lower()
            if j.get("type") != "missing" or re.search(r"illness|virus|gastro|unknown", texte):
                continue
            if "suspension" in texte or j.get("reason") in (3, 11, 12, 13):  # cartons (relevé de 45 matchs, 14 déc.)
                yield j["player"]["name"], "suspendu"
            elif j.get("reason") == 1:
                yield j["player"]["name"], "blessé"

    def lire_fotmob():
        import fotmob as f
        lu = f.page(f.match_du(debut)["pageUrl"])["content"]["lineup"]
        for c in ("homeTeam", "awayTeam"):
            for j in (lu[c].get("unavailable") or []) if lu[c].get("id") == f.EQUIPE else []:
                if quoi := {"injury": "blessé", "suspension": "suspendu"}.get((j.get("unavailability") or {}).get("type")):
                    yield j["name"], quoi

    for nom, lecture in (("Sofascore", lire_sofascore), ("FotMob", lire_fotmob)):
        try:
            if lu := {JOUEURS_AR[plat(n).strip()]: r for n, r in lecture() if plat(n).strip() in JOUEURS_AR}:
                print(f"  absences : raisons de {nom}")
                return lu
        except Exception as err:  # noqa: BLE001 - source en panne ou match pas encore en ligne : la suivante, sinon « الغائبون »
            print(f"  ! absences : {nom} illisible ({err})")
    return None


def fotmob(debut):
    """(formation, [(nom, x, y, numéro)], adversaire, [(nom, numéro)] du banc) du Real si FotMob a la composition confirmée,
    sinon None. x : de son but (0) au but adverse (1) ; y : de la gauche (0) à la droite (1) du Real (Valverde arrière droit à
    0,875 le 2 déc.). Numéros : ceux du match, sinon config.json (cartes.numero)."""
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
    return (real.get("formation"), [(nom_ar(j["name"]), j["horizontalLayout"]["x"], j["horizontalLayout"]["y"], j.get("shirtNumber") or numero(j["name"])) for j in titulaires],
            nom_arabe_claude(adverse) if adverse else "", [(nom_ar(j["name"]), j.get("shirtNumber") or numero(j["name"])) for j in real.get("subs") or []])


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
    # shortcut: chaque ligne supposée donnée de la droite vers la gauche du Real (vérifié le 13 déc. en 4-2-3-1), à revoir si un autre système sort inversé
    joueurs, i = [], 0
    for r, n in enumerate(lignes):
        for k in range(n):
            nom, num = titulaires[i]["player"]["name"], titulaires[i].get("jerseyNumber")
            joueurs.append((nom_ar(nom), 0.1 + 0.77 * r / (len(lignes) - 1), 1 - (k + 0.5) / n, num or numero(nom)))
            i += 1
    adverse = evt["awayTeam" if evt["homeTeam"]["id"] == SOFA_EQUIPE else "homeTeam"]
    return formation, joueurs, nom_arabe(adverse), [(nom_ar(j["player"]["name"]), j.get("jerseyNumber") or numero(j["player"]["name"])) for j in real.get("players", []) if j.get("substitute")]


def image(dossier=None, utc=None):
    """PNG de la composition du match en cours de fenêtre (faite une fois, reprise ensuite), ou None tant qu'elle n'est pas confirmée."""
    debut = prochain(utc)
    if not debut:
        return None
    dossier = Path(dossier or tempfile.gettempdir())
    png = dossier / f"onze-{debut:%Y%m%dT%H%M}.png"
    if png.exists():
        return png
    for nom, source in (("Sofascore", sofascore), ("FotMob", fotmob)):
        try:
            compo = source(debut)
        except Exception as err:  # noqa: BLE001 - source refusée, Bright Data épuisé : la suivante, sinon passage suivant
            print(f"  ! composition : {nom} illisible ({err})")
            continue
        if compo:
            print(f"  composition : positions de {nom}")
            return rendre(compo, png, debut)
        print(f"  composition : pas encore confirmée par {nom}")
    return None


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
