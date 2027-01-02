"""Revue du lundi : les 5 prochains matchs du Real Madrid, lus sur la page calendrier du site officiel (une seule requête,
sans Claude) et gardés dans matchs.json. Le tri s'en sert pour la règle « pendant un match » (match_en_cours)."""
import json
import re
import subprocess
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from datetime import datetime, timedelta, timezone

import feedparser

from commun import BASE, ErreurClaude, appeler_claude, lire_page, maintenant, plat, pousser, heure_madrid

URL = "https://www.realmadrid.com/es-ES/futbol/calendario"
FICHIER = BASE / "matchs.json"
ESPAGNE = {"La Liga", "Copa del Rey", "Supercopa de España"}  # compétitions où l'adversaire est forcément espagnol
DUREE = timedelta(hours=2, minutes=30)  # fin supposée sans suivi (fin_match), avec de la marge
FIN_NORMALE = timedelta(hours=2)  # la même sans marge, pour la conférence d'après-match, qui commence un quart d'heure après la fin
SUIVI_MAX = timedelta(hours=3, minutes=15)  # arrêt du suivi dédié ; prolongation et tirs au but : fin vers 2 h 45
SOFA_EQUIPE = 2829  # Real Madrid sur Sofascore
MI_TEMPS = 31  # status.code Sofascore de la mi-temps (« Halftime ») ; « 1st half » est 6, « 2nd half » 7
ARCHIVE = BASE / "sortie" / "direct"  # réponses de Sofascore où le score a changé sans tweet : artefact « reponses-direct » (14 jours)
DIRECT = BASE / "direct.json"  # tweets du direct déjà partis, par match : partagé entre le suivi dédié et le passage principal
PAUSE_MI_TEMPS = 12 * 60  # suivi dédié : pas de lecture pendant la mi-temps (15 min), reprise avant le 2e coup d'envoi
INTERVALLE = 30  # suivi dédié : une lecture de Sofascore toutes les 30 s, durée de la lecture comprise (6 déc. : ~42 s → ~24 s en moyenne entre Sofascore et le tweet ; ~230 requêtes Bright Data par match au lieu de ~170)
# données de la page du calendrier : bloc JSON d'Angular (« ng-state »), lu par nom de champ (7 déc. : trois expressions
# régulières qui dépendaient de l'ordre et du format des champs ; les virgules de « Martes, 8 dic, 11:00 h » cachaient les conférences)
ETAT_PAGE = re.compile(r'<script[^>]*\bid="ng-state"[^>]*>(.*?)</script>', re.S)
CONFERENCE_ANNONCEE = re.compile(r"Rueda de prensa:\s*(?:&nbsp;\s*)*s[íi]")


GARDE = timedelta(days=3)  # matchs passés gardés dans matchs.json : analyse rattrapée 2 jours, déclarations de l'adversaire 24 h


def lire_matchs():
    """Matchs de matchs.json (à venir, et passés depuis moins de GARDE), du plus ancien au plus récent ; [] s'il est illisible.
    Seule lecture du fichier dans le projet."""
    try:
        return sorted(json.loads(FICHIER.read_text(encoding="utf-8")), key=lambda m: m["debut"])
    except (OSError, ValueError, KeyError, TypeError):
        return []


def avec_recents(nouveaux, anciens, utc):
    """Calendrier à écrire : les prochains matchs du site du club, plus les matchs passés depuis moins de GARDE (le site ne
    montre que ceux à venir ; direct.json n'a pas leur nom). Avant : un match du dimanche disparaissait à la revue du lundi."""
    vus = {m["debut"] for m in nouveaux}
    recents = [m for m in anciens if m["debut"] not in vus and utc - GARDE <= datetime.fromisoformat(m["debut"]) <= utc]
    return sorted(recents + nouveaux, key=lambda m: m["debut"])


# flux de l'adversaire (déclarations de son entraîneur et de ses joueurs, generer_site.declarations_adversaire) : cherchés à la
# revue du lundi et rangés avec chaque match dans matchs.json, partis avec lui (7 déc. : le tag AS deviné d'Arsenal était mort)
AS_TAG = "https://feeds.as.com/mrss-s/list/as/site/as.com/tag/{}/"
MARCA_EQUIPE = "https://e00-marca.uecdn.es/rss/futbol/{}.xml"
GENERIQUES = {"real", "club", "cf", "fc", "cd", "ud", "sd", "rc", "rcd", "sc", "ac", "afc", "de", "del", "la"}
FRAIS = 7 * 86400  # même seuil que l'alerte « flux figé » du passage


def adversaire_de(match):
    return next((x.strip() for x in match.split(" vs ") if x.strip() and x.strip() != "Real Madrid"), "")


def adresses_adversaire(club):
    """Adresses à essayer : nom entier, sans les mots génériques, premier mot distinctif ; AS : suffixes _a, _fc_a, _cf_a
    (vus le 7 déc. : athletic_a, arsenal_fc_a, getafe_cf_a, deportivo_a ; Marca : athletic, arsenal, getafe, deportivo)."""
    mots = plat(club).replace("-", " ").split()
    utiles = [m for m in mots if len(m) > 1 and m not in GENERIQUES]
    bases = [b for b in dict.fromkeys(["_".join(mots), "_".join(utiles), *utiles[:1]]) if b]
    return {"AS": [AS_TAG.format(b + s) for b in bases for s in ("_a", "_fc_a", "_cf_a")],
            "Marca": [MARCA_EQUIPE.format(b.replace("_", "-")) for b in bases]}


def flux_adversaire(club, lire=feedparser.parse, horloge=time.time):
    """{"AS": adresse, "Marca": adresse} : par journal, l'adresse dont le dernier article est le plus récent (moins de 7 jours)
    et dont un article nomme le club ; journal absent si aucune (Real Ávila, 7 déc. : ni AS ni Marca)."""
    import calendar
    mots = [m for m in plat(club).replace("-", " ").split() if len(m) > 1 and m not in GENERIQUES]
    nom = mots[0] if mots else plat(club)
    trouves = {}
    for source, urls in adresses_adversaire(club).items():
        meilleur = (0, None)
        for url in urls:
            try:
                entrees = lire(url).entries
            except Exception:  # noqa: BLE001 - adresse illisible : la suivante
                continue
            if not any(nom in plat(x.get("title", "") + " " + x.get("summary", "")) for x in entrees):
                continue  # tag d'un autre club ou vide
            dernier = max((calendar.timegm(p) for x in entrees if (p := x.get("published_parsed") or x.get("updated_parsed"))), default=0)
            if horloge() - dernier < FRAIS and dernier > meilleur[0]:
                meilleur = (dernier, url)
        if meilleur[1]:
            trouves[source] = meilleur[1]
    return trouves


def avec_flux(matchs):
    """Chaque match avec les flux de son adversaire, cherchés à nouveau à chaque revue (un flux mort est remplacé)."""
    clubs = list(dict.fromkeys(adversaire_de(m["match"]) for m in matchs))
    with ThreadPoolExecutor(5) as pool:
        trouves = dict(zip(clubs, pool.map(flux_adversaire, clubs)))
    return [dict(m, flux=trouves[adversaire_de(m["match"])]) for m in matchs]


def evenements(page):
    """Objets datés (champ « dateTime ») du JSON de la page du calendrier : matchs (chacun deux fois) et entraînements.
    ValueError si le bloc JSON manque ou est illisible (structure de la page changée) : à signaler, pas une liste vide."""
    m = ETAT_PAGE.search(page)
    if not m:
        raise ValueError("calendrier du club : bloc JSON « ng-state » introuvable")
    sortie, pile = [], [json.loads(m.group(1))]
    while pile:
        x = pile.pop()
        if isinstance(x, dict):
            if isinstance(x.get("dateTime"), str):
                sortie.append(x)
            pile.extend(x.values())
        elif isinstance(x, list):
            pile.extend(x)
    return sortie


def champ(objet, cle, sous):
    """objet[cle][sous] quand objet[cle] est un objet (« description »: {"plaintext": …}), sinon None."""
    v = objet.get(cle)
    return v.get(sous) if isinstance(v, dict) else None


def prochains(page, apres, n=5):
    """Les `n` prochains matchs après `apres` : nom (« Real Madrid vs Celta de Vigo »), coup d'envoi UTC, heure fixée ou non
    (date seule), compétition, journée ou tour (Copa : « Dieciseisavos de final »), stade. ValueError : voir evenements."""
    matchs = {}
    for e in evenements(page):
        nom, debut = champ(e, "description", "plaintext"), e["dateTime"][:19]
        if e.get("status") != "pre_match" or not nom or datetime.fromisoformat(debut) <= apres:
            continue
        sem = None if e.get("week") is None else str(e["week"])
        matchs[(debut, nom)] = {"match": nom, "debut": debut, "heure_fixee": bool(e.get("isScheduled")),
                                "competition": champ(e, "competition", "name"), "journee": sem if sem and sem.isdigit() else None,
                                "tour": e.get("weekAsText") or (sem if sem and not sem.isdigit() else None), "stade": champ(e, "venue", "name")}
    return [matchs[k] for k in sorted(matchs)][:n]


def conferences(page, apres):
    """Heures (UTC) des événements annoncés avec une conférence de presse (« Rueda de prensa: sí ») à partir de `apres` : celle
    de l'entraînement, ou de la conférence quand le club la donne (Arsenal, 8 déc. : 17:30 UTC). ValueError : voir evenements."""
    return sorted({datetime.fromisoformat(e["dateTime"][:19]) for e in evenements(page)
                   if CONFERENCE_ANNONCEE.search(champ(e, "tv", "html") or "") and datetime.fromisoformat(e["dateTime"][:19]) >= apres})


PRE, LIVE, POST, SEMAINE = "PRE_MATCH_24H", "LIVE_MATCH", "POST_MATCH_24H", "WEEK_MODE"


def fin_match(debut, sans_suivi=DUREE, direct=None):
    """Fin (UTC) du match commencé à `debut` : vue par le suivi dédié (direct.json), sinon coup d'envoi + `sans_suivi`. 14 déc. : avec
    DUREE seule, 18 opinions d'après-match et 7 articles de notes refusés « pendant le match » en trois matchs."""
    fin_a = ((lire_direct() if direct is None else direct).get(debut.isoformat()) or {}).get("fin_a")
    return datetime.fromisoformat(fin_a) if fin_a else debut + sans_suivi


def match_fini(debut, utc, sans_suivi=DUREE, direct=None):
    """Le match commencé à `debut` est-il fini à `utc` ? Un suivi qui n'a pas vu la fin l'emporte sur l'heure supposée (prolongation,
    tirs au but), jusqu'à SUIVI_MAX : au-delà, il est en panne."""
    direct = lire_direct() if direct is None else direct
    suivi = direct.get(debut.isoformat())
    return utc >= (debut + SUIVI_MAX if suivi and not suivi.get("fin_a") else fin_match(debut, sans_suivi, direct))


def phase(utc=None):
    """Phase éditoriale, une seule à la fois (P2 de l'audit du 28 nov.) : LIVE_MATCH du coup d'envoi à la fin (match_fini, heure
    fixée seulement), puis POST_MATCH_24H pendant 24 h, PRE_MATCH_24H dans les 24 h avant un match, sinon WEEK_MODE. Les
    modules prioritaires (conférence, compositions, liste) se superposent à la phase, ils ne la remplacent pas."""
    return phase_et_match(utc)[0]


def phase_et_match(utc=None):
    """(phase, match concerné « Real Madrid vs Alavés » ou None). Matchs de matchs.json et de direct.json (matchs suivis : un
    match du dimanche reste connu après le calendrier du lundi, sans son nom)."""
    utc = utc or maintenant()
    try:
        matchs = {m["debut"]: (m.get("heure_fixee", True), m.get("match")) for m in lire_matchs()}
    except (OSError, ValueError):
        matchs = {}
    for debut in lire_direct():
        matchs.setdefault(debut, (True, None))
    # fini : sans heure fixée, jamais LIVE
    ecarts = sorted((utc - k, not fixee or match_fini(k, utc), nom) for k, fixee, nom in
                    ((datetime.fromisoformat(d), fixee, nom) for d, (fixee, nom) in matchs.items()))
    for phase_, dans in ((LIVE, lambda e, fini: timedelta(0) <= e and not fini),
                         (POST, lambda e, fini: timedelta(0) <= e < DUREE + timedelta(hours=24) and fini),
                         (PRE, lambda e, fini: timedelta(hours=-24) <= e < timedelta(0))):
        m = next((nom for e, fini, nom in ecarts if dans(e, fini)), False)
        if m is not False:
            return phase_, m
    return SEMAINE, None


def dernier_coup_envoi(utc=None):
    """Coup d'envoi (UTC) du dernier match commencé, d'après matchs.json et direct.json, ou None."""
    utc = utc or maintenant()
    try:
        debuts = [m["debut"] for m in lire_matchs()]
    except (OSError, ValueError):
        debuts = []
    passes = [d for d in map(datetime.fromisoformat, [*debuts, *lire_direct()]) if d <= utc]
    return max(passes, default=None)


def match_courant(utc):
    """Le match de matchs.json en cours (du coup d'envoi à la fin : match_fini ; heure fixée seulement), sinon None."""
    try:
        matchs = lire_matchs()
    except (OSError, ValueError):
        return None
    return next((m for m in matchs if m["heure_fixee"] and datetime.fromisoformat(m["debut"]) <= utc
                 and not match_fini(datetime.fromisoformat(m["debut"]), utc)), None)


def match_en_cours(utc=None):
    """Consigne ajoutée au tri pendant un match du Real Madrid, sinon ""."""
    m = match_courant(utc or maintenant())
    if not m:
        return ""
    return (f"\nMATCH EN COURS : {m['match']} (coup d'envoi à {heure_madrid(datetime.fromisoformat(m['debut'])):%H:%M}, heure de Madrid)."
            " Écarte les faits de jeu (actions, occasions, cartons, buts racontés en direct) ; garde en revanche la composition"
            " officielle, les déclarations d'avant-match, le résultat de la mi-temps (score et buteurs), le résultat final (score et"
            " buteurs) et les déclarations d'après-match.\n"
            # Real-Celta, 21 nov. : le thread de la mi-temps reprenait « لم يصنع الفريق أي فرصة حقيقية » (Cadena SER), démenti par
            # les stats (occasion de Bernardo, penalty manqué) ; l'article portait en fait sur une critique du banc du Real
            "Pendant tout le match, du coup d'envoi au coup de sifflet final, le compte est celui d'un supporter du Real Madrid :\n"
            "- aucun jugement négatif sur le jeu du Real, de ses joueurs, de son entraîneur ou de son banc (pas de « أسوأ شوط »,"
            " « لم يصنع أي فرصة », « نائم », « مخيب »), même attribué à un média ;\n"
            "- résultat de la mi-temps : le score, les buteurs et la minute, rien d'autre ; si le Real est mené, une phrase sobre qui"
            " regarde vers la suite, à la troisième personne comme tout tweet tiré d'un article (« ما زال أمام ريال مدريد شوط كامل ») ;"
            " s'il mène, la joie ;\n"
            "- résultat final : victoire du Real, la joie ; nul ou défaite, une phrase sobre et fidèle au club, sans reproche à chaud"
            " (l'analyse critique viendra après, dans le thread d'après-match) ;\n"
            "- écarte, jusqu'au coup de sifflet final, les articles dont le sujet est une critique du Real pendant ce match (jeu,"
            " joueurs, entraîneur, banc, attitude) : ils pourront être traités après le match, comme un débat.\n")


CANULARS = {(12, 28), (4, 1)}  # (mois, jour), chaque année : Santos Inocentes en Espagne, 1er avril ailleurs


def jour_des_canulars(utc=None):
    """La presse publie-t-elle des canulars aujourd'hui, de minuit à minuit à Madrid ?"""
    local = heure_madrid(utc or maintenant())
    return (local.month, local.day) in CANULARS


def contexte_du_jour(utc=None):
    """Consignes de circonstance du tri et de la rédaction : match en cours, canulars (le lendemain aussi : articles de la veille)."""
    utc = utc or maintenant()
    canulars = ("\nJOUR DES CANULARS (28 décembre en Espagne, 1er avril ailleurs) : la presse, les clubs et les joueurs publient ce jour-là"
                " de fausses nouvelles, souvent avouées à la fin du texte (« inocente », « inocentada », « poisson d'avril », « April"
                " Fools »).\n"
                "- Canular sur le Real Madrid avoué par le texte, ou article qui recense ceux du jour : garde-le, en info, et présente-le"
                " comme une blague dès le titre et la première phrase du texte, puis dans les titres_fb et le tweet : qui l'a faite, ce"
                " qu'elle racontait, et que c'est faux ; aucun fait durable dans faits. Écarte-le si la blague porte sur la santé ou la vie privée.\n"
                "- Canular manifeste que le texte n'avoue pas : écarte-le. Le titre et le chapeau ne suffisent pas pour en juger : si tu"
                " n'as pas le texte, garde.\n"
                "- Une nouvelle seulement surprenante n'est pas un canular : traite-la comme d'habitude.\n")
    return match_en_cours(utc) + (canulars if jour_des_canulars(utc) or jour_des_canulars(utc - timedelta(days=1)) else "")


def evenement(debut, equipe=SOFA_EQUIPE):
    """Le match du Real qui commence à `debut` (UTC), tel que Sofascore le donne (la page du club restait sur « live » 0-0 et
    sans mi-temps pendant Real-Celta, le 21 nov.) ; None si absent. En direct, le match est dans events/next ; fini, dans
    events/last. Écart de 3 h toléré si le coup d'envoi a bougé."""
    from match import sofascore  # Edge, sinon Bright Data (serveurs de GitHub)
    ts = datetime.fromisoformat(debut).replace(tzinfo=timezone.utc).timestamp()
    for sens in ("next", "last"):
        for e in sofascore(f"team/{equipe}/events/{sens}/0").get("events", []):
            if abs(e["startTimestamp"] - ts) < 3 * 3600:
                return e
    return None


def arabe(objet):
    """Traduction arabe donnée par Sofascore (équipe ou joueur), sinon None."""
    return (objet.get("fieldTranslations") or {}).get("nameTranslation", {}).get("ar")


@lru_cache
def nom_arabe_claude(nom):
    try:
        # « پي إس في » le 23 nov. : lettres persanes refusées, nom tel que l'écrivent les médias sportifs arabes (آيندهوفن)
        ar = appeler_claude(f"Écris le nom du club de football « {nom} » tel que l'écrivent les médias sportifs arabes (beIN, Kooora), "
                            "en lettres arabes seulement (jamais پ ni گ ni ڤ), et rien d'autre.", "sonnet", "low").strip()
        ar = ar.translate(str.maketrans("پڤگ", "بفغ"))  # haiku ne respectait pas la consigne (« ڤيغو سيلتا »)
    except (ErreurClaude, SystemExit):  # SystemExit : Claude pas installé (suivi dédié), appeler_claude arrêterait tout
        return nom
    return ar if len(ar) < 40 and re.search(r"[؀-ۿ]", ar) else nom


def nom_arabe(equipe):
    if equipe.get("id") == SOFA_EQUIPE:
        return "ريال مدريد"
    return arabe(equipe) or nom_arabe_claude(equipe["name"])


def joueur(incident):
    p = incident.get("player") or incident.get("manager") or {}  # carton d'un entraîneur : « manager », sans « player »
    return arabe(p) or p.get("name") or incident.get("playerName") or "?"


def minute(incident):
    if incident["time"] < 0:  # Sofascore date de -5 le carton de quelqu'un du banc (remplaçant, joueur sorti, entraîneur)
        return "من مقاعد البدلاء"
    return f"{incident['time']}+{incident['addedTime']}'" if incident.get("addedTime") else f"{incident['time']}'"


# uniqueTournament Sofascore -> hashtag ; une compétition absente n'a que le tag du match
COMPETITIONS = {8: "#الليغا", 7: "#دوري_أبطال_أوروبا", 329: "#كأس_الملك", 213: "#السوبر_الإسباني",
                357: "#كأس_العالم_للأندية", 465: "#السوبر_الأوروبي"}
BARCA = 2817


def hashtags_match(e, dom, ext):
    """Tag du match (équipe qui reçoit d'abord) + compétition, ou #الكلاسيكو contre le Barça (choix de l'utilisateur, 2026-11-22)."""
    match = "#" + re.sub(r"\W+", "_", f"{dom} {ext}").strip("_")
    if BARCA in (e["homeTeam"].get("id"), e["awayTeam"].get("id")):
        return f"{match} #الكلاسيكو"
    comp = COMPETITIONS.get(((e.get("tournament") or {}).get("uniqueTournament") or {}).get("id"))
    return f"{match} {comp}" if comp else match


def cri_but(r0, a0, r1, a1, tardif, temps=0):
    """Titre d'un but du Real selon ce qu'il change (choix de l'utilisateur, 6 et 16 déc.) : plus le but compte, plus le cri
    est long ; le « Goool » s'allonge avec la minute et les autres buts ont un cri par rang, pour que deux tweets d'un même
    match ne se ressemblent jamais."""
    if r0 <= a0 and r1 > a1:  # le Real passe devant ; dans les dernières minutes : but de la victoire
        return "G" + "O" * 108 + "L" if tardif else "G" + "o" * (14 + temps // 6) + "l"
    if r1 == a1:  # égalisation : plus courte qu'un but qui donne l'avantage à la même minute
        return "G" + "O" * 30 + "L" if tardif else "G" + "o" * (7 + temps // 8) + "l"
    if r1 < a1:  # toujours mené
        return "هدددف! هيا مدريد! 🔥" if a1 - r1 == 1 else "ما زال فينا نفس! 💪"
    return {2: "وهدف ثانٍ! 🔥", 3: "والثالث!! الليلة ليلة مدريد 🤍", 4: "الرابع! مدريد لا ترحم 🔥",
            5: "مانيتا! 🖐️🤍"}.get(r1, "مهرجان أهداف! 🎉")


# souhait de la reprise selon le score à la pause (choix de l'utilisateur, 16 déc.) ; choisi par le numéro du match :
# le même pendant un match, différent d'un match à l'autre
SOUHAITS = {"devant": ("إن شاء الله نحافظ على التقدم ونزيد", "يا رب نكمل بنفس الروح", "بإذن الله شوط ثانٍ يحسم الأمور"),
            "egal": ("إن شاء الله هدف الفوز في هذا الشوط", "يا رب يكون الهدف لنا", "بإذن الله الفوز في النهاية"),
            "mene": ("إن شاء الله العودة في هذا الشوط", "يا رب ريمونتادا جديدة", "بإذن الله الشوط الثاني لنا")}


def souhait_reprise(match, real, adv):
    return SOUHAITS["devant" if real > adv else "egal" if real == adv else "mene"][match % 3]


# chant du buteur sous le cri (fragment du nom Sofascore, sans accents) ; joueur absent : son nom suivi de « !!! »
CHANTS = {"mbappe": "كيلياااان!", "vinicius": "فينيييي!", "bellingham": "جود! جود! جود!", "guler": "أرداااا!",
          "valverde": "فيدييي!", "diomande": "ديومانديييي!", "espi": "إسبيييي!", "rudiger": "روديغرررر!",
          "silva": "برناردووو!", "camavinga": "كامافينغااا!", "huijsen": "هوييييسن!", "endrick": "إندريييك!",
          "carreras": "كاريراااس!"}


def chant(incident):
    nom = plat((incident.get("player") or {}).get("name") or incident.get("playerName"))
    return next((c for k, c in CHANTS.items() if k in nom), f"{joueur(incident)}!!!")


def contexte_but(r0, a0, r1, a1, pour_real, adversaire, buts_joueur, menee, tardif):
    """Ligne qui dit ce que le but change (score avant/après côté Real), en voix de supporter : jamais de critique du Real."""
    if pour_real:
        if r1 == a1:
            ligne = "التعادل! ريال مدريد يعود في النتيجة 💪"
        elif r1 < a1:
            ligne = "ريال مدريد يقلّص الفارق، والعودة ممكنة 💪"
        elif r0 == a0:
            ligne = ("ريمونتادا! ريال مدريد يقلب الطاولة 🔥" if menee else "ريال مدريد يفتتح التسجيل 🔥" if r0 == 0
                     else "ريال مدريد يتقدم من جديد 🔥")
        else:
            ligne = f"ريال مدريد يوسّع الفارق إلى {r1 - a1} أهداف 🔥" if r1 - a1 >= 3 else "ريال مدريد يعزز تقدمه بفارق هدفين 🔥"
        if tardif and r1 - a1 in (0, 1):
            ligne += "\nفي الوقت القاتل! ⏱️"
        if buts_joueur == 2:
            ligne += "\nثنائية! ✌️"
        elif buts_joueur == 3:
            ligne += "\nهاتريك! 🎩"
        return ligne
    # but adverse : constat froid, sans soutien (choix de l'utilisateur, 16 déc.)
    if a1 == r1:
        return f"{adversaire} يعادل"
    if a1 < r1:
        return f"{adversaire} يقلّص الفارق"
    if a0 > r0:
        return f"{adversaire} يوسّع الفارق"
    return f"{adversaire} يفتتح التسجيل" if a0 == 0 and r0 == 0 else f"{adversaire} يتقدم"


# décisions de la VAR (incident Sofascore « varDecision ») : classe -> (phrase si la décision de l'arbitre est confirmée,
# phrase si elle est annulée) ; isHome = équipe concernée. 28 nov. : penalty de Bellingham annulé (penaltyAwarded,
# confirmed False, 87e), rien publié par le direct
VAR = {"penaltyAwarded": ("ركلة جزاء مؤكدة لـ{eq} بعد مراجعة الفار", "إلغاء ركلة جزاء لـ{eq} بعد مراجعة الفار"),
       "penaltyNotAwarded": ("لا ركلة جزاء لـ{eq} بعد مراجعة الفار", "ركلة جزاء لـ{eq} بعد مراجعة الفار"),
       "goalAwarded": ("الهدف صحيح لـ{eq} بعد مراجعة الفار", "إلغاء هدف لـ{eq} بعد مراجعة الفار"),
       "goalNotAwarded": ("لا هدف لـ{eq} بعد مراجعة الفار", "احتساب هدف لـ{eq} بعد مراجعة الفار")}
VAR_POUR = {("penaltyAwarded", True), ("penaltyNotAwarded", False), ("goalAwarded", True), ("goalNotAwarded", False)}  # profite à l'équipe


def chiffres_match(id_match, real_dom, equipe=SOFA_EQUIPE):
    """Chiffres de Sofascore pour les tweets de mi-temps et de fin (2 requêtes, seulement à ces moments) : lignes en arabe,
    équipe qui reçoit d'abord comme le score, et le joueur du Real le mieux noté. "" si Sofascore ne répond pas (le tweet part
    sans)."""
    import subprocess
    from match import sofascore
    try:  # jamais bloquant : une réponse inattendue de Sofascore laisse partir le tweet sans chiffres
        with ThreadPoolExecutor(2) as pool:  # lues ensemble : le tweet de mi-temps ou de fin part ~5 s plus tôt
            stats, lineups = pool.map(sofascore, (f"event/{id_match}/statistics", f"event/{id_match}/lineups"))
        stats = stats.get("statistics", [])
        items = {it.get("key"): it for p in stats if p.get("period") == "ALL" for g in p.get("groups", [])
                 for it in g.get("statisticsItems", [])}
        notes = [(float(j["statistics"]["rating"]), joueur(j)) for j in (lineups.get("home" if real_dom else "away") or {}).get("players", [])
                 if (j.get("statistics") or {}).get("rating")]
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError, subprocess.SubprocessError) as err:
        print(f"  ! chiffres du match illisibles ({err!r})")
        return ""
    lignes = [f"{titre}: {items[k].get('home')} - {items[k].get('away')}"
              for k, titre in (("ballPossession", "الاستحواذ"), ("totalShotsOnGoal", "التسديدات"), ("shotsOnGoal", "على المرمى"))
              if k in items]
    if notes:
        note, nom = max(notes)
        lignes.append(f"⭐ الأفضل في ريال مدريد: {nom} ({note:.1f})")
    return "\n".join(lignes)


def chiffres_attendus(e, deja):
    """Le tweet de mi-temps ou de fin va-t-il partir ? (les chiffres coûtent 2 requêtes : lus seulement alors)"""
    return ((e["status"].get("code") == MI_TEMPS and "mi-temps" not in deja)
            or (e["status"].get("type") == "finished" and "fin" not in deja))


# ce qui décide du match, dans l'ordre (champs du score de Sofascore) -> phrase du tweet de fin (gagné, perdu). « aggregated » : cumul
# aller-retour, donné au match retour seulement ; un nul peut qualifier, une défaite aussi
ISSUES = {"penalties": ("ريال مدريد يحسمها بركلات الترجيح! هلا مدريد 🤍", "خسارة بركلات الترجيح، وسنعود أقوى 🤍"),
          "aggregated": ("ريال مدريد يتأهل! هلا مدريد 🤍", "خروج مؤلم، وسنعود أقوى 🤍"),
          "current": ("فوز ريال مدريد! هلا مدريد 🤍", "خسارة مؤلمة، وسنعود أقوى 🤍")}


def issue(dom, ext, real_dom):
    """Phrase du tweet de fin d'après les scores Sofascore (`homeScore`, `awayScore`)."""
    for cle, (gagne, perdu) in ISSUES.items():
        if dom.get(cle) != ext.get(cle):
            return gagne if (dom[cle] > ext[cle]) == real_dom else perdu
    return "تعادل، والموسم طويل 💪"


def tweets_du_match(e, incidents, equipe=SOFA_EQUIPE, deja=(), chiffres=""):
    """[(clé, texte)] des tweets que l'état du match appelle, dans l'ordre : début, buts, cartons rouges, décisions de la VAR,
    penaltys manqués et changements du Real (chronologiques), mi-temps, reprise, fin. L'appelant écarte les clés déjà
    parties ; `deja` (clés déjà parties) sert à regrouper les changements du Real faits à la même minute dans un seul tweet,
    sans republier ceux déjà tweetés. `chiffres` (chiffres_match) : ajoutés aux tweets de mi-temps et de fin."""
    dom, ext = nom_arabe(e["homeTeam"]), nom_arabe(e["awayTeam"])
    real_dom = e["homeTeam"].get("id") == equipe
    adversaire = ext if real_dom else dom
    statut, tag = e["status"], "\n\n" + hashtags_match(e, dom, ext)
    score = f"{dom} {e.get('homeScore', {}).get('current', 0)} - {e.get('awayScore', {}).get('current', 0)} {ext}"
    tweets, buts, avant = [], [], (0, 0)
    # voix de supporter du Real pendant tout le match (choix de l'utilisateur, 2026-11-22) : joie pour le Real, soutien quand il souffre
    sd, se = e.get("homeScore", {}).get("current", 0) or 0, e.get("awayScore", {}).get("current", 0) or 0
    real, adv = (sd, se) if real_dom else (se, sd)
    if statut.get("type") == "inprogress":  # pas de « coup d'envoi » rattrapé une fois le match fini
        tweets.append(("début", f"▶️ انطلاق المباراة\n\n{dom} - {ext}\n\nهلا مدريد! 🤍{tag}"))
    cle_de = lambda i: f"{i.get('id') or minute(i)}"
    # changements du Real pas encore tweetés, par minute : ceux de la pause (3 d'un coup à la 46e) partent ensemble
    partis = {c for k in deja if k.startswith("changement:") for c in k[len("changement:"):].split("+")}
    changements = defaultdict(list)
    # cartons du banc (minute négative) en dernier : leur vraie minute est inconnue
    incidents = sorted(incidents, key=lambda i: (i.get("time", 0) < 0, i.get("time", 0), i.get("addedTime") or 0))
    for i in incidents:
        if i.get("incidentType") == "substitution" and bool(i.get("isHome")) == real_dom and cle_de(i) not in partis:
            changements[minute(i)].append(i)
    marqueurs, menee = Counter(), False
    for i in incidents:
        cle = cle_de(i)
        if i.get("incidentType") == "goal":
            apres = (i.get("homeScore", avant[0]), i.get("awayScore", avant[1]))
            # côté qui marque d'après le score (sûr même pour un but contre son camp), sinon isHome
            domicile = apres[0] > avant[0] if apres != avant else bool(i.get("isHome"))
            (r0, a0), (r1, a1) = (avant, apres) if real_dom else (avant[::-1], apres[::-1])
            avant = apres
            pour_real = domicile == real_dom
            if pour_real and i.get("incidentClass") != "ownGoal":
                marqueurs[joueur(i)] += 1
            ligne = f"{joueur(i)} {minute(i)}" + {"penalty": " (ركلة جزاء)", "ownGoal": " (ضد مرماه)"}.get(i.get("incidentClass"), "")
            buts.append(f"⚽ {ligne}" + ("" if pour_real else f" ({adversaire})"))
            courant = f"{dom} {apres[0]} - {apres[1]} {ext}"
            sans_nom = joueur(i) == "?"  # Sofascore donne parfois le but avant le buteur : tweet tout de suite, buteur au tour suivant
            temps = i.get("time") or 0
            tardif = 85 <= temps <= 90 or temps >= 115  # fin du match, ou de la prolongation
            contexte = contexte_but(r0, a0, r1, a1, pour_real, adversaire,
                                    marqueurs[joueur(i)] if pour_real and i.get("incidentClass") != "ownGoal" and not sans_nom else 0,
                                    menee, tardif)
            menee = r1 < a1 or (menee and r1 <= a1)  # remontada : mené depuis la dernière fois où le Real menait
            if f"but:{cle}?" in deja:  # but déjà tweeté sans nom : buteur donné dès qu'il est connu
                if not sans_nom:
                    tweets.append((f"but:{cle}", f"⚽ مسجّل الهدف: {buts[-1][2:]}\n\n{courant}{tag}"))
                continue
            if sans_nom:
                ligne = ligne[2:]  # « ? 56' » : minute seule
            cri = cri_but(r0, a0, r1, a1, tardif, temps)
            if not sans_nom and i.get("incidentClass") != "ownGoal":
                cri += f"\n{chant(i)}"
            texte = (f"⚽🔥 {cri}\n\n{ligne}\n\n{courant}\n\n{contexte}" if pour_real
                     else f"⚽ هدف لـ{adversaire}\n\n{ligne}\n\n{courant}\n\n{contexte}")  # but adverse : ton froid
            tweets.append((f"but:{cle}" + ("?" if sans_nom else ""), texte + tag))
        elif i.get("incidentType") == "card" and i.get("incidentClass") in ("red", "yellowRed") and not i.get("rescinded"):  # « rescinded » : carton annulé
            equipe = dom if i.get("isHome") else ext
            second = " (إنذار ثانٍ)" if i["incidentClass"] == "yellowRed" else ""
            du_real = bool(i.get("isHome")) == real_dom
            if i.get("manager") or i["time"] < 0:  # carton du banc : les deux équipes gardent leurs joueurs
                suite = "كلنا مع الفريق 🤍" if du_real else "💪"
            else:
                suite = "ريال مدريد بعشرة لاعبين، وكلنا مع الفريق 🤍" if du_real else "ريال مدريد في تفوق عددي 💪"
            tweets.append((f"rouge:{cle}", f"🟥 بطاقة حمراء\n\n{joueur(i)} ({equipe}) {minute(i)}{second}\n\n{suite}{tag}"))
        elif i.get("incidentType") == "varDecision" and i.get("incidentClass") in VAR:
            confirme = bool(i.get("confirmed"))
            concerne = dom if i.get("isHome") else ext
            pour_real = ((i["incidentClass"], confirme) in VAR_POUR) == (bool(i.get("isHome")) == real_dom)
            phrase = VAR[i["incidentClass"]][0 if confirme else 1].format(eq=concerne)
            qui = f"{joueur(i)} {minute(i)}" if i.get("player") else minute(i)
            suite = "💪" if pour_real else "كلنا مع الفريق 🤍"
            tweets.append((f"var:{cle}", f"📺 الفار\n\n{phrase}\n{qui}\n\n{suite}{tag}"))
        elif i.get("incidentType") == "inGamePenalty" and i.get("incidentClass") in ("missed", "saved"):
            equipe_p = dom if i.get("isHome") else ext
            suite = "ما زال الوقت أمامنا 💪" if bool(i.get("isHome")) == real_dom else "ريال مدريد ينجو 🤍"
            tweets.append((f"penalty:{cle}", f"❌ ركلة جزاء ضائعة\n\n{joueur(i)} ({equipe_p}) {minute(i)}\n\n{suite}{tag}"))
        elif i.get("incidentType") == "substitution" and changements.get(minute(i), [None])[0] is i:  # Real seulement, un tweet par minute
            lot = changements[minute(i)]
            paires = "\n\n".join(f"🟢⬆️ {joueur({'player': c.get('playerIn')})}\n🔴⬇️ {joueur({'player': c.get('playerOut')})}"
                                 + (" (إصابة)" if c.get("injury") else "") for c in lot)
            titre = "تبديل" if len(lot) == 1 else "تبديلان" if len(lot) == 2 else f"{len(lot)} تبديلات"
            tweets.append(("changement:" + "+".join(cle_de(c) for c in lot), f"🔄 {titre} لريال مدريد {minute(i)}\n\n{paires}{tag}"))
    if statut.get("code") == MI_TEMPS:
        suite = "ريال مدريد في المقدمة 🤍" if real > adv else "ما زال أمامنا شوط كامل 💪" if real < adv else "الكلمة للشوط الثاني 💪"
        tweets.append(("mi-temps", f"⏸️ نهاية الشوط الأول\n\n{score}\n\n{suite}" + (f"\n\n{chiffres}" if chiffres else "") + tag))
    # reprise : seulement avant le 1er but ou carton du 2e acte (rattrapée plus tard, elle partirait après ses buts) ;
    # les changements faits à la pause sont datés de la 46e (Real-Celta) : ils ne comptent pas
    if statut.get("code") == 7 and not any(i.get("incidentType") in ("goal", "card") and (i.get("time") or 0) > 45 for i in incidents):
        tweets.append(("reprise", f"▶️ انطلاق الشوط الثاني\n\n{score}\n\n{souhait_reprise(e.get('id') or 0, real, adv)} 🤍{tag}"))
    if statut.get("type") == "finished":
        h, a = e.get("homeScore", {}), e.get("awayScore", {})
        serie = f"\nركلات الترجيح: {h['penalties']} - {a['penalties']}" if "penalties" in h else ""
        tweets.append(("fin", f"🏁 نهاية المباراة\n\n{score}{serie}\n\n{issue(h, a, real_dom)}" + ("\n\n" + "\n".join(buts) if buts else "")
                       + (f"\n\n{chiffres}" if chiffres else "") + tag))
    return tweets


def suivre_match(con, utc=None):
    """Pendant un match (fenêtre de match_courant), à chaque passage : l'état lu sur Sofascore est noté dans suivi_match quand
    il change, et les tweets du direct partent tout de suite sur X, chacun une seule fois (table tweets_match) : coup
    d'envoi, chaque but (célébré si c'est le Real), chaque carton rouge, chaque changement du Real, mi-temps, reprise, fin avec les buteurs."""
    import subprocess
    import threads
    from match import sofascore
    utc = utc or maintenant()
    m = match_courant(utc)
    if not m:
        return 0
    if direct_actif():  # le suivi dédié lit Sofascore chaque minute et tweete : pas de requête Bright Data en double ici
        print("  Suivi du match : suivi dédié en cours (suivi_direct.yml)")
        return 0
    try:
        e = evenement(m["debut"])
        incidents = ([] if not e or e["status"].get("type") == "notstarted"
                     else sofascore(f"event/{e['id']}/incidents").get("incidents", []))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as err:  # Bright Data refuse parfois : passage suivant
        print(f"  ! suivi du match : Sofascore illisible ({err})")
        return 0
    if not e:
        print(f"  ! suivi du match : {m['match']} introuvable sur Sofascore")
        return 0
    statut = e["status"].get("description") or e["status"].get("type")
    sd, se = e.get("homeScore", {}).get("current"), e.get("awayScore", {}).get("current")
    score = f"{sd}-{se}" if sd is not None and se is not None else ""
    con.execute("CREATE TABLE IF NOT EXISTS suivi_match (debut TEXT, vu TEXT, statut TEXT, score TEXT, typefully TEXT)")
    con.execute("CREATE TABLE IF NOT EXISTS tweets_match (debut TEXT, cle TEXT, typefully TEXT, PRIMARY KEY (debut, cle))")
    dernier = con.execute("SELECT statut, score FROM suivi_match WHERE debut = ? ORDER BY rowid DESC LIMIT 1", (m["debut"],)).fetchone()
    if tuple(dernier or ()) != (statut, score):
        con.execute("INSERT INTO suivi_match VALUES (?, ?, ?, ?, NULL)", (m["debut"], utc.isoformat(timespec="seconds"), statut, score))
        con.commit()
    print(f"  Suivi du match : {e['homeTeam']['name']} {score or '?'} {e['awayTeam']['name']}, statut « {statut} »")
    if not threads.reglage("typefully_api_key"):
        return 0
    deja ={r[0] for r in con.execute("SELECT cle FROM tweets_match WHERE debut = ?", (m["debut"],))}
    deja |= set(lire_direct().get(m["debut"], {}).get("cles", []))  # déjà partis par le suivi dédié
    n = 0
    ch = chiffres_match(e["id"], e["homeTeam"].get("id") == SOFA_EQUIPE) if chiffres_attendus(e, deja) else ""
    for cle, texte in tweets_du_match(e, incidents, deja=deja, chiffres=ch):
        if cle in deja:
            continue
        try:
            ident = threads.publier_x("direct", texte, typefully=lambda: threads.typefully_api("drafts", {
                "draft_title": f"{cle} {m['match']}", "publish_at": "now", "platforms": {"x": {"enabled": True, "posts": [{"text": texte}]}}}), con=con)
        except (OSError, KeyError) as err:  # repris au passage suivant, dans l'ordre
            print(f"  ! suivi du match : tweet « {cle} » impossible ({err}), repris au prochain passage")
            threads.noter(con, "Suivi du match", str(err))
            return n
        con.execute("INSERT INTO tweets_match VALUES (?, ?, ?)", (m["debut"], cle, ident))
        con.commit()
        n += 1
    if n:
        threads.noter(con, "Suivi du match")
    return n


# ---------- suivi dédié (workflow suivi_direct.yml) : une lecture toutes les 30 s pendant tout le match ----------
def lire_direct():
    try:
        return json.loads(DIRECT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def direct_actif(workflow="suivi_direct.yml", inconnu=False):
    """Le workflow du suivi dédié tourne-t-il (ou attend-il) ? `inconnu` si gh est absent ou refuse (False par défaut : le
    passage principal tweete ; None pour distinguer « arrêté » de « illisible »). Un run « à blanc » (dans son nom) ne compte
    pas : il ne publie rien."""
    try:
        r = subprocess.run(["gh", "run", "list", "--workflow", workflow, "--limit", "5", "--json", "status,displayTitle"],
                           capture_output=True, text=True, timeout=30)
        if r.returncode != 0:
            return inconnu
        return any(x["status"] in ("in_progress", "queued", "waiting", "pending")
                   and "à blanc" not in x.get("displayTitle", "") for x in json.loads(r.stdout))
    except (OSError, ValueError, subprocess.SubprocessError):
        return inconnu


def direct_a_lancer(utc=None):
    """Coup d'envoi (UTC) du match à suivre en direct maintenant, ou "" : de 15 min avant le coup d'envoi à la fin de la fenêtre,
    si le suivi de ce match n'est pas fini et que le workflow ne tourne pas déjà."""
    utc = utc or maintenant()
    m = match_courant(utc + timedelta(minutes=15))
    if not m or lire_direct().get(m["debut"], {}).get("fini") or direct_actif():
        return ""
    return m["debut"]


def sauver_direct(message):
    """Pousse direct.json dans le dépôt (sur GitHub) : le passage principal y voit les tweets déjà partis."""
    pousser(message, DIRECT)


def avec_incidents(e, incidents):
    """L'événement mis à jour d'après les incidents (seuls lus chaque minute par le suivi dédié) : score du dernier but ou de
    la dernière fin de période (sauf « PEN » : score de la série de tirs au but), et mi-temps dès l'incident « HT » tant que le
    statut lu date de la 1re mi-temps."""
    e = dict(e)
    marques = [i for i in incidents if i.get("incidentType") in ("goal", "period") and i.get("homeScore") is not None and i.get("text") != "PEN"]
    if marques:
        d = max(marques, key=lambda i: (i.get("time") or 0, i.get("addedTime") or 0))
        e["homeScore"], e["awayScore"] = {**e.get("homeScore", {}), "current": d["homeScore"]}, {**e.get("awayScore", {}), "current": d["awayScore"]}
    if e["status"].get("code") == 6 and any(i.get("incidentType") == "period" and i.get("text") == "HT" for i in incidents):
        e["status"] = {"code": MI_TEMPS, "type": "inprogress", "description": "Halftime"}
    return e


def fin_de_periode(incidents):
    """Une fin de période autre que la mi-temps (« FT », prolongation…) : le statut dira si le match est vraiment fini."""
    return any(i.get("incidentType") == "period" and i.get("text") != "HT" for i in incidents)


def suivre_en_direct(debut, equipe=SOFA_EQUIPE, publier=True, intervalle=INTERVALLE, dormir=time.sleep, horloge=None):
    """Lit Sofascore toutes les `intervalle` secondes, du coup d'envoi à la fin, et tweete chaque fait une seule fois, dans
    l'ordre : coup d'envoi, buts, cartons rouges, changements du Real, mi-temps, reprise, fin. Seuls les incidents sont lus chaque minute ; le statut
    ne l'est qu'avant le coup d'envoi, après la pause jusqu'à la reprise, et après une fin de période jusqu'à « terminé ».
    publier=False : affiche sans tweeter."""
    import threads
    from match import sofascore
    horloge = horloge or maintenant
    t0 = datetime.fromisoformat(debut)
    attente = (t0 - timedelta(minutes=2) - horloge()).total_seconds()
    if attente > 0:
        print(f"Attente du coup d'envoi : {attente / 60:.0f} min")
        dormir(attente)
    etat = lire_direct()
    suivi = etat.setdefault(debut, {"cles": [], "fini": False})
    e = id_match = None
    avant, incidents, pause_faite, lire_statut = None, [], False, True
    while horloge() < t0 + SUIVI_MAX and not suivi["fini"]:
        tour = horloge()
        h = tour.strftime("%H:%M:%S")
        try:
            if id_match is None:
                e = evenement(debut, equipe)
                id_match = e["id"] if e else None
            elif lire_statut:
                e = sofascore(f"event/{id_match}")["event"]
            if not e:
                print(f"{h} ! match introuvable sur Sofascore")
            else:
                if e["status"].get("type") != "notstarted":
                    incidents = sofascore(f"event/{id_match}/incidents").get("incidents", [])
                    if fin_de_periode(incidents) and not lire_statut and e["status"].get("type") != "finished":
                        e = sofascore(f"event/{id_match}")["event"]  # fin vérifiée tout de suite, pas à la minute suivante
                    e = avec_incidents(e, incidents)
                # shortcut: après « FT », statut relu chaque minute jusqu'à « terminé » (4 requêtes/min en prolongation, rare)
                lire_statut = e["status"].get("type") == "notstarted" or e["status"].get("code") == MI_TEMPS or fin_de_periode(incidents)
                cle_etat = (e["status"].get("code"), e.get("homeScore", {}).get("current"), e.get("awayScore", {}).get("current"))
                if cle_etat != avant:
                    print(f"{h} {e['homeTeam']['name']} {cle_etat[1]}-{cle_etat[2]} {e['awayTeam']['name']}, "
                          f"« {e['status'].get('description')} » (code {cle_etat[0]})")
                score_change = avant is not None and None not in avant[1:] and cle_etat[1:] != avant[1:]
                avant, partis = cle_etat, 0
                ch = chiffres_match(id_match, e["homeTeam"].get("id") == equipe) if chiffres_attendus(e, suivi["cles"]) else ""
                for cle, texte in tweets_du_match(e, incidents, equipe, suivi["cles"], ch):
                    if cle in suivi["cles"]:
                        continue
                    if publier:
                        threads.publier_x("direct", texte, typefully=lambda: threads.typefully_api("drafts", {
                            "draft_title": f"{cle} {e['homeTeam']['name']}-{e['awayTeam']['name']}", "publish_at": "now",
                            "platforms": {"x": {"enabled": True, "posts": [{"text": texte}]}}}), relais=suivi.setdefault("relais", []))
                    print(f"{h} >> tweet « {cle} »{'' if publier else ' (à blanc, non publié)'} :\n   " + texte.replace("\n", "\n   "))
                    suivi["cles"].append(cle)
                    suivi.setdefault("reperes", []).append(  # minute et score des observations de l'utilisateur (observations.situer)
                        [horloge().isoformat(timespec="seconds"), cle, f"{cle_etat[1] or 0}-{cle_etat[2] or 0}"])
                    partis += 1
                    suivi["fini"] = cle == "fin"
                    if suivi["fini"]:  # heure réelle de fin (prolongation) : la conférence d'après-match est cherchée 30 min après
                        suivi["fin_a"] = horloge().isoformat(timespec="seconds")
                    if publier:
                        DIRECT.write_text(json.dumps(etat, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
                        sauver_direct(f"Direct : {cle}")
                if score_change and not partis:  # but de Huijsen (6 déc.) : score vu, tweet parti au tour suivant ; cause cherchée sur la réponse brute
                    print(f"{h} ! score changé sans tweet : réponse de Sofascore gardée dans {ARCHIVE.name}/")
                    ARCHIVE.mkdir(parents=True, exist_ok=True)
                    (ARCHIVE / f"{tour:%Y%m%dT%H%M%S}.json").write_text(json.dumps({"event": e, "incidents": incidents, "cles": suivi["cles"]},
                                                                                  ensure_ascii=False, indent=1), encoding="utf-8")
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as err:  # lecture ou envoi raté : minute suivante
            print(f"{h} ! {err!r} : réessayé dans {intervalle} s")
        # pause une seule fois, et seulement une fois le tweet de mi-temps parti (un suivi relancé en 2e mi-temps a déjà la clé)
        mi_temps = not pause_faite and bool(e) and e["status"].get("code") == MI_TEMPS and "mi-temps" in suivi["cles"]
        pause_faite = pause_faite or mi_temps
        if not suivi["fini"]:
            dormir(PAUSE_MI_TEMPS if mi_temps else max(0, intervalle - (horloge() - tour).total_seconds()))  # un tour = `intervalle`, lecture comprise
    print("Fin du suivi :", suivi["cles"])
    return suivi["cles"]


if __name__ == "__main__" and sys.argv[1:2] == ["--direct-a-lancer"]:
    sys.stdout.reconfigure(encoding="utf-8")
    print(direct_a_lancer())
elif __name__ == "__main__" and sys.argv[1:2] == ["--direct"]:  # --direct <coup d'envoi UTC> [--equipe <id>] [--a-blanc]
    sys.stdout.reconfigure(encoding="utf-8")
    args = sys.argv[2:]
    suivre_en_direct(args[0], int(args[args.index("--equipe") + 1]) if "--equipe" in args else SOFA_EQUIPE,
                     publier="--a-blanc" not in args)
elif __name__ == "__main__":
    import uefa
    print("\n## Calendrier (site officiel)\n")
    if panne := uefa.actualiser():
        print(panne + "\n")
    try:
        matchs = prochains(lire_page(URL), maintenant())
        probleme = "aucun match à venir sur la page"
    except (OSError, ValueError) as err:
        matchs, probleme = [], f"page calendrier illisible ({err})"
    if not matchs:
        print(f"⚠️ {probleme} : matchs.json gardé tel quel.")
    else:
        matchs = avec_flux(avec_recents(matchs, lire_matchs(), maintenant()))
        FICHIER.write_text(json.dumps(matchs, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        for m in matchs:
            h = heure_madrid(datetime.fromisoformat(m["debut"]))
            print(f"- {m['match']} : {h:%d/%m} " + (f"à {h:%H:%M} (heure de Madrid)" if m["heure_fixee"] else "(heure pas encore fixée)")
                  + f" · {uefa.force(adversaire_de(m['match']), m['competition'] in ESPAGNE)}")
            print(f"  flux de l'adversaire : " + (" · ".join(f"{s} {u}" for s, u in m["flux"].items()) if m["flux"] else
                  "⚠️ aucun trouvé chez AS ni Marca : ses déclarations ne seront pas suivies"))
