"""Conférence de presse du Real en direct (refonte du 6 déc., CONCEPTION_CONFERENCE.md) : workflow conference_direct.yml,
lancé par le passage principal sur un signal observé (signaux), jamais sur une heure devinée.

- Sources lues ensemble : directs écrits de conférence de Marca et d'AS ; après le match, le direct du match de Marca et
  l'article qu'il relie ; articles des flux de Marca et d'AS en repli (toujours lus après le match).
- Le texte neuf (entrées, paragraphes) passe par Claude, qui en extrait les questions-réponses de la conférence du jour, quel
  que soit le format.
- Registre des réponses publiées (« reponses » des sessions d'une même conférence, conference.json) : une réponse déjà
  publiée (80 % de texte commun, deja_traduite) n'est jamais republiée, quelle que soit la source ou la session.
- Fin : 5 min sans réponse nouvelle quand une source annonce la fin (état rendu par l'extraction, « terminee »), sinon 20 min ;
  90 min sans rien de neuf avant la première réponse, 5 h 50 au plus.

    python conference.py --a-lancer        (passage principal : « auto » ou rien)
    python conference.py --suivre auto     (workflow dédié) ; --a-blanc : affiche les tweets sans les publier
"""
import calendar
import hashlib
import html
import json
import re
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timedelta, timezone

import feedparser

from commun import BASE, CONFIG, ErreurClaude, NOMS_AR, appeler_claude, maintenant, plat, pousser
from onze import NOMS_EFFECTIF

ETAT = BASE / "conference.json"  # sessions du direct et leurs réponses publiées (registre) ; lu par le passage principal
FLUX = {"Marca": ["https://e00-marca.uecdn.es/rss/futbol/real-madrid.xml"],
        "AS": ["https://feeds.as.com/mrss-s/list/as/site/as.com/tag/real_madrid_a/",  # tag Real Madrid : 2 jours d'articles
               "https://feeds.as.com/mrss-s/pages/as/site/as.com/section/futbol/portada/"]}  # tout le football : vite renouvelé
INTERVALLE = 60  # secondes entre deux lectures, avant la première réponse de la session
RAPIDE = 15  # dès la première réponse : Marca, AS et Mundo Deportivo publient à moins d'une minute d'écart (1er et 5 déc.)
SILENCE = timedelta(minutes=20)  # après la dernière réponse publiée de la conférence
FIN_ANNONCEE = timedelta(minutes=5)  # après l'annonce de la fin : l'autre journal finit d'écrire (12 déc. : Marca 4 min 30 après AS)
ATTENTE = timedelta(minutes=90)  # avant la première réponse : sans aucun morceau neuf dans les sources
LIMITE = timedelta(hours=5, minutes=50)  # un job GitHub dure 6 h au plus
LECTURE_LISTES = timedelta(minutes=5)  # pages de rubrique de Marca et d'AS relues pour trouver un direct ouvert
FRAIS = timedelta(minutes=30)  # un article ou une entrée plus vieux que le lancement (moins 30 min) n'est pas lu
RECENTE = timedelta(hours=3)  # signal : entrée d'un direct de conférence publiée depuis moins de 3 h et pas encore vue
VIEUX_DIRECT = timedelta(hours=12)  # un direct sans entrée depuis 12 h est celui d'une autre conférence
FENETRE_APRES = timedelta(hours=2)  # après la fin réelle du match : conférence d'après-match attendue
MATCH_LONG = timedelta(hours=3, minutes=30)  # suivi du match pas fini au-delà : planté, on n'attend plus sa fin
AVANCE = timedelta(hours=1, minutes=30)  # calendrier du club : entraînement avec conférence dans moins de 1 h 30 (indice)
RECAP_MIN = 4  # réponses au registre pour un récapitulatif tiré du direct (décision 4) ; sinon la page du club
RECAP_COMPLET = 1000  # caractères : au-delà, une entrée du direct du match de Marca est une conférence entière, pas un lien

# direct écrit de conférence d'AS (« Rueda de prensa de Mourinho ... en directo »), listé sur sa page Real Madrid ; la page
# refuse parfois les programmes (403) : lue par Bright Data dans le direct, jamais dans le passage principal
LISTE_AS = "https://as.com/noticias/real-madrid/"
DIRECT_AS = re.compile(r"https://as\.com/[\w/-]*rueda-de-prensa[\w-]*-d/")
UNITE = re.compile(r'<div id="([0-9a-f]{32})"[^>]*?data-sort-time="(\d+)"[^>]*?class="ev-unit[^"]*"[^>]*>(.*?)(?=<div id="[0-9a-f]{32}"|\Z)', re.S)
# directs de Marca : conférence sous /futbol/real-madrid/<date>/ (ouvert 15 à 30 min avant celui d'AS, 5 déc.), match sous
# /futbol/<compétition>/<équipes>/<date>/
LISTE_MARCA = "https://www.marca.com/futbol/real-madrid.html"
DIRECT_CONF_MARCA = re.compile(r"https://www\.marca\.com/futbol/real-madrid/(\d{4}/\d{2}/\d{2})/\w+-directo\.html")
DIRECT_MARCA = re.compile(r"https://www\.marca\.com/futbol/[\w-]+/[\w-]*r-madrid[\w-]*/(\d{4}/\d{2}/\d{2})/\w+-directo\.html")
MATCH_AS = re.compile(r"https://as\.com/futbol/[\w/-]*real-madrid[\w-]*-d/")  # directs du match d'AS (déclarations des joueurs)
# lien d'un récapitulatif de conférence : « #rueda-de-prensa » (tiré du registre) ; « -directo.html#link- » (ancien, Marca)
RECAP = re.compile(r"-directo\.html#link-|#rueda-de-prensa$")


def est_declaration(titre, resume=""):
    """Titre qui commence par l'entraîneur et contient une citation (« Mourinho: "..." »), ou titre qui n'est qu'une citation
    dont le chapeau le nomme (forme d'AS). shortcut: une vieille phrase passe aussi ; l'extraction par Claude l'écarte."""
    nom = CONFIG.get("entraineur", "mourinho")
    titre = titre or ""
    return bool((re.match(rf"\s*(jose\s+)?{nom}\b", plat(titre)) and re.search(r"[\"“”«]", titre))
                or (re.match(r"\s*[\"“«]", titre) and nom in plat(resume)))


def declarations(journal, depuis):
    """[(publié UTC, titre, lien, résumé)] des déclarations des flux de ce journal parues après `depuis`, de la plus ancienne à la plus récente."""
    sortie = {}
    for url in FLUX[journal]:
        for e in feedparser.parse(url).entries:
            pub = e.get("published_parsed") or e.get("updated_parsed")
            quand = datetime.fromtimestamp(calendar.timegm(pub), timezone.utc).replace(tzinfo=None) if pub else None
            if quand and quand >= depuis and est_declaration(e.get("title", ""), e.get("summary", "")):
                sortie.setdefault(e.get("link", ""), (quand, e.get("title", ""), e.get("link", ""), e.get("summary", "")))
    return sorted(sortie.values())


net_html = lambda h: html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h))).strip()  # noqa: E731
cle_texte = lambda t: re.sub(r"\W+", "", t).lower()[:200]  # noqa: E731
BLOC_MARCA = r'<div class="ue-c-streamlive-comment__body">(.*?)</div>'


def entrees_direct(page):
    """[(id, publié UTC, question, texte)] d'un direct écrit d'AS, du plus ancien au plus récent ; question "" pour une entrée
    sans titre (commentaire, ou « Thème : “réponse” », 27 nov. : l'extraction par Claude s'en charge)."""
    sortie = {}
    for id_, ms, bloc in UNITE.findall(page):
        bloc = bloc.split('<div class="ev-foo')[0]  # sans le pied de l'entrée (« Comenta ») ni le reste de la page
        q = re.search(r'<p class="ev-title">(.*?)</p>', bloc, re.S)
        sortie.setdefault(id_, (id_, datetime.fromtimestamp(int(ms) / 1000, timezone.utc).replace(tzinfo=None),
                                net_html(q[1]) if q else "",
                                net_html(re.sub(r'<p class="ev-title">.*?</p>', " ", bloc, flags=re.S))))  # épinglée : deux fois
    return sorted(sortie.values(), key=lambda e: e[1])


def entrees_marca(page, url):
    """Entrées d'un direct de Marca (conférence ou match) : [(lien, publié UTC, "", texte)]. Heure et ancre dans le JSON-LD
    (liveBlogUpdate), texte dans le HTML (il garde les guillemets), apparié par son contenu."""
    blocs = {cle_texte(t): t for t in (net_html(b) for b in re.findall(BLOC_MARCA, page, re.S))}
    sortie = []
    for bloc in re.findall(r'<script type="application/ld\+json">(.*?)</script>', page, re.S):
        try:
            donnees = json.loads(bloc)
        except ValueError:
            continue
        for x in (donnees if isinstance(donnees, list) else [donnees]):
            for u in (x.get("liveBlogUpdate") or []) if isinstance(x, dict) else []:
                if not isinstance(u, dict) or not u.get("datePublished") or "#" not in u.get("url", ""):
                    continue
                quand = datetime.fromisoformat(u["datePublished"].replace("Z", "+00:00")).astimezone(timezone.utc).replace(tzinfo=None)
                corps = u.get("articleBody", "")
                sortie.append((f"{url}#{u['url'].rsplit('#', 1)[-1]}", quand, "", blocs.get(cle_texte(corps), corps)))
    return sorted(set(sortie), key=lambda e: e[1])


# depuis son direct du match, Marca renvoie à l'article de la conférence d'après-match (« Toda la rueda de prensa de Mou »),
# 34 à 49 min après la fin (24 nov., 2 et 6 déc.)
ARTICLE_CONF = re.compile(r'href="(https://www\.marca\.com/futbol/real-madrid/\d{4}/\d{2}/\d{2}/([\w-]+)\.html)"')
TELE = re.compile(r"movistar|dazn|real madrid tv|gol play", re.I)


def liens_conference_marca(page, url):
    """Articles de conférence liés depuis le direct du match de Marca : [(article, publié UTC)], jamais une interview télé.
    shortcut: repéré au nom de l'entraîneur en tête de l'adresse (mourinho-…) ; à revoir si Marca la nomme autrement."""
    bruts = [(cle_texte(net_html(b)), b) for b in re.findall(BLOC_MARCA, page, re.S)]
    entraineur = CONFIG.get("entraineur", "mourinho")
    sortie = []
    for _, quand, _, texte in entrees_marca(page, url):
        lien = texte and ARTICLE_CONF.search(next((b for k, b in bruts if k.startswith(cle_texte(texte)[:60])), ""))
        if lien and lien[2].startswith(entraineur + "-") and len(texte) < RECAP_COMPLET and not TELE.search(texte):
            sortie.append((lien[1], quand))
    return sortie


PAGES = {}  # dernière page lue de chaque direct : photos des tweets sans relecture
# photo postée dans le direct = <figure> nu avec l'image dedans (8 déc. : asmedia.epimg.net/les/…) ; écarte avatars des
# rédacteurs (<figure class="ev-au-photo">) et vignettes d'articles liés (<figure><a href>), prises à tort pour Arsenal
PHOTO = re.compile(r'<figure>\s*(<img[^>]+src="(https://(?:img\.)?asmedia\.epimg\.net/[^"]+)"[^>]*>)')


def lire_direct(url, lire=None):
    """Entrées du direct écrit d'AS : lecture simple d'abord (gratuite), Bright Data seulement si AS la refuse."""
    from commun import lire_page_secours
    page = (lire or lire_page_secours)(url)
    PAGES[url] = page
    return entrees_direct(page)


def photos_page(page, depuis, orateur):
    """Photos d'un tweet, prises dans la page d'où vient sa réponse (direct d'AS ou de Marca, direct du match, article ;
    règle du 9 déc.) : photos de la séance postées dans un direct d'AS dont la légende nomme l'orateur, les plus récentes
    d'abord ; sinon l'image principale de la page si sa légende le nomme ; sinon rien (jamais un autre orateur)."""
    from generer_site import nom_cle, photo_principale
    nom = nom_cle(orateur)  # « José Mourinho » -> « mourinho »
    if not (nom and page):
        return []
    photos = [html.unescape(u) for _, ms, bloc in UNITE.findall(page)
              if datetime.fromtimestamp(int(ms) / 1000, timezone.utc).replace(tzinfo=None) >= depuis
              for img, u in PHOTO.findall(bloc.split('<div class="ev-foo')[0])
              if nom in plat(html.unescape((re.search(r'alt="([^"]*)"', img) or [0, ""])[1]))]
    if not photos:
        image, legende = photo_principale(page)
        photos = [image] if nom in plat(legende) else []
    return [u for u in dict.fromkeys(reversed(photos)) if u]


def page_de_conference(page):
    """Un direct de Marca sous /real-madrid/ est-il celui d'une conférence (titre) ? Pas un direct de mercato ou d'assemblée."""
    t = re.search(r"<title>(.*?)</title>", page, re.S)
    return bool(t and re.search(rf"prensa|comparecencia|{CONFIG.get('entraineur', 'mourinho')}", plat(t[1])))


def directs_conference(utc, lire):
    """[(journal, url)] des directs écrits de conférence listés par Marca (datés d'aujourd'hui ou d'hier) et par AS."""
    jours = {(utc - timedelta(days=k)).strftime("%Y/%m/%d") for k in (0, 1)}
    sortie = []
    for journal, liste, motif in (("Marca", LISTE_MARCA, DIRECT_CONF_MARCA), ("AS", LISTE_AS, DIRECT_AS)):
        try:
            page = lire(liste)
        except (OSError, ValueError, subprocess.SubprocessError) as err:
            print(f"  ! liste de {journal} illisible ({err!r})")
            continue
        sortie += [(journal, m[0]) for m in motif.finditer(page) if journal == "AS" or m[1] in jours]
    return list(dict.fromkeys(sortie))


def morceaux_direct(journal, url, lire):
    """[(id, publié UTC, texte)] d'un direct de Marca ou d'AS ; la question d'AS précède sa réponse. Id = entrée~contenu :
    Marca complète la même entrée au fil de la conférence (13 déc. : 1 réponse publiée sur 5), elle doit être relue."""
    if journal == "AS":
        morceaux = [(i, p, f"« {q} »\n{t}" if q else t) for i, p, q, t in lire_direct(url, lire)]
    else:
        PAGES[url] = page = lire(url)
        morceaux = [(i, p, t) for i, p, _, t in entrees_marca(page, url)]
    return [(f"{i}~{hashlib.md5(t.encode()).hexdigest()[:10]}", p, t) for i, p, t in morceaux]


def entree(id_):
    """Entrée d'un morceau de direct, sans l'empreinte de son contenu."""
    return id_.split("~")[0]


def paragraphes(url, texte):
    """[(id, texte)] des paragraphes d'un article : un article qui grandit ne donne que ses paragraphes nouveaux."""
    return [(f"{url}#{hashlib.md5(p.encode()).hexdigest()[:10]}", p)
            for p in (x.strip() for x in re.split(r"\n+", texte)) if len(p) > 30]


def lire_etat():
    try:
        return json.loads(ETAT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def propres(s):
    """Tweets publiés par la session elle-même (« herites » : ancien format, avant le 6 déc.)."""
    return (s.get("tweets") or [])[s.get("herites", 0):]


def session_recente(utc=None):
    """Dernière session commencée il y a moins de 6 h, ou None."""
    utc = utc or maintenant()
    s = lire_etat()[-1:] or [None]
    return s[0] if s[0] and utc - datetime.fromisoformat(s[0]["debut"]) < timedelta(hours=6) else None


def en_direct(utc=None):
    """La conférence est-elle en cours : une session a publié et son tweet de fin n'est pas parti (session pas finie) ? Le
    passage principal retient alors les autres nouvelles, pour ne pas les intercaler au milieu de la conférence. Run annulé :
    le finally de suivre finit la session ; run tué net : le direct suivant la finit, sinon LIMITE borne l'attente."""
    utc = utc or maintenant()
    return any(s.get("reponses") and not s.get("fini") and utc - datetime.fromisoformat(s["debut"]) < LIMITE
               for s in lire_etat()[-5:])


def orateurs_couverts(utc=None):
    """Noms arabes des orateurs dont le direct a publié une réponse il y a moins de 12 h : un article de n'importe quel
    média sur leur conférence redit ce que le direct a publié (9 déc. : récaps du Guardian et de Managing Madrid après
    celui d'AS, la règle ne regardait que Marca et AS)."""
    utc = utc or maintenant()
    return set(orateurs([r["tweet"] for s in lire_etat()[-5:] for r in s.get("reponses", [])
                         if r.get("publiee") and r.get("tweet") and utc - datetime.fromisoformat(r["publiee"]) < VIEUX_DIRECT]))


def tweets_recents(utc=None):
    """Tweets des sessions des 6 dernières heures : le passage principal s'en sert pour ses doublons."""
    utc = utc or maintenant()
    return [tw for s in lire_etat() if utc - datetime.fromisoformat(s["debut"]) < timedelta(hours=6) for tw in propres(s)]


def conference_du_jour(utc):
    """(identifiant, phase, match) de la conférence attendue : après-match d'un match commencé il y a moins de 6 h, sinon
    avant-match du prochain match (matchs.json). Toutes les sessions d'une conférence partagent son registre."""
    from calendrier import lire_matchs
    try:
        matchs = lire_matchs()
    except (OSError, ValueError):
        matchs = []
    ko = lambda m: datetime.fromisoformat(m["debut"])  # noqa: E731
    fini = [m for m in matchs if timedelta(0) <= utc - ko(m) < timedelta(hours=6)]
    if fini:
        return f"apres-{fini[-1]['debut'][:10]}-{fini[-1]['match']}", "apres", fini[-1]
    prochain = min((m for m in matchs if ko(m) > utc), key=ko, default=None)
    return (f"avant-{prochain['debut'][:10]}-{prochain['match']}" if prochain else f"avant-{utc:%Y-%m-%d}"), "avant", prochain


def fin_du_match(match):
    """Fin du match (UTC) : vue par le suivi du match (direct.json), sinon coup d'envoi + 2 h ; None s'il est encore en cours."""
    from calendrier import lire_direct
    if not match:
        return None
    ko = datetime.fromisoformat(match["debut"])
    suivi = lire_direct().get(match["debut"]) or {}
    if suivi.get("fin_a"):
        return datetime.fromisoformat(suivi["fin_a"])
    if suivi and not suivi.get("fini") and maintenant() < ko + MATCH_LONG:
        return None  # prolongation en cours
    return ko + timedelta(hours=2)


def registre_de(etat, ident):
    return [r for s in etat if s.get("conference") == ident for r in s.get("reponses", [])]


def flux_en_repli(phase, registre):
    """Les déclarations des flux sont-elles lues ? Après le match toujours ; avant, tant qu'aucun direct écrit n'a donné de
    réponse (ensuite, un article sur la conférence ne fait que redire le direct)."""
    return phase == "apres" or not any(r.get("origine", "").startswith("direct") for r in registre)


def signaux(utc=None, page=None, lire=None):
    """Raisons observées de lancer le direct (principe 1 : observer, ne pas deviner) : un direct écrit de conférence avec une
    entrée pas encore vue (ou jamais suivi, si sa page refuse la lecture simple) ; après le match, une déclaration de l'entraîneur
    pas encore vue dans les flux ; la fin du match depuis moins de 2 h, pour une conférence sans aucune session ; un entraînement avec
    conférence dans moins de 1 h 30 (calendrier du club), pour une conférence sans aucune réponse. Lectures simples seulement (gratuites)."""
    from calendrier import URL, conferences
    from commun import lire_page
    lire = lire or lire_page
    utc = utc or maintenant()
    etat = lire_etat()
    ident, phase, match = conference_du_jour(utc)
    recentes = [s for s in etat if utc - datetime.fromisoformat(s["debut"]) < timedelta(hours=24)]
    vus = {entree(v) for s in recentes for v in s.get("vus", [])}  # une coquille corrigée après coup ne relance pas un direct
    suivis = {u for s in recentes for u in s.get("directs", [])}
    # même fenêtre que la session (lancement - FRAIS) : une entrée plus vieille, aucune session ne la lit ni ne la note vue
    # (16 déc. : 6 entrées de 13 h 42-14 h 02 jamais notées, 6 relances vides jusqu'à 16 h 41)
    depuis = max([utc - RECENTE] + [datetime.fromisoformat(s["debut"]) - FRAIS for s in recentes])
    raisons = []
    for journal, url in directs_conference(utc, lire):
        try:
            morceaux = morceaux_direct(journal, url, lire)
        except (OSError, ValueError, subprocess.SubprocessError):
            if url not in suivis:
                raisons.append(f"direct écrit de conférence ({journal}) jamais suivi : {url}")
            continue
        if journal == "Marca" and not page_de_conference(PAGES.get(url, "")):
            continue
        if any(entree(i) not in vus and p >= depuis for i, p, _ in morceaux):
            raisons.append(f"direct écrit de conférence ({journal}) : entrée nouvelle")
    try:  # après le match seulement : avant, ces articles ont lancé 7 directs du 8 au 23 déc., tous sans une réponse
        if phase == "apres" and any(d[2] not in vus for j in FLUX for d in declarations(j, utc - FRAIS)):
            raisons.append("déclaration de l'entraîneur dans les flux")
    except (OSError, ValueError) as err:
        print(f"  ! flux illisibles ({err!r})")
    if not any(s.get("conference") == ident for s in etat):
        fin = fin_du_match(match) if phase == "apres" else None
        if fin and fin <= utc < fin + FENETRE_APRES:
            raisons.append("fin du match")
    if not registre_de(etat, ident):  # une session vide ne couvre pas la conférence (23 déc. : message de Noël pris pour elle)
        try:
            prevues = conferences(page if page is not None else lire(URL), utc)
        except (OSError, ValueError) as err:
            print(f"  ! calendrier du club illisible ({err})")
            prevues = []
        if any(utc < h <= utc + AVANCE for h in prevues):
            raisons.append("entraînement avec conférence (calendrier du club)")
    return raisons


def a_lancer(utc=None, page=None):
    """« auto » s'il y a une raison de lancer et que GitHub confirme qu'aucun direct ne tourne (gh illisible : on attend le
    passage suivant), sinon "". Un lancement de trop ne coûte que quelques minutes : le registre empêche tout doublon."""
    from calendrier import direct_actif
    if direct_actif("conference_direct.yml", inconnu=None) is not False:
        return ""
    raisons = signaux(utc, page)
    for r in raisons:
        print(f"  signal de conférence : {r}")
    return "auto" if raisons else ""


EXTRACTION = """Tu suis en direct les sources écrites d'une conférence de presse du Real Madrid ({quand}). Ci-dessous, les
morceaux NOUVEAUX (entrées de direct, paragraphes d'article), chacun avec son identifiant, après quelques morceaux déjà lus.

Extrais chaque réponse donnée AUJOURD'HUI en salle de presse par l'entraîneur du Real Madrid ({nom}) ou par un joueur du Real
qui partage sa conférence. Jamais : l'entraîneur ou un joueur adverse, une interview télé (Movistar, DAZN, Real Madrid TV, au
bord du terrain), une zone mixte, un commentaire ou une chronique du journaliste, une phrase d'une conférence passée.
Dernier orateur déjà publié : {dernier} ; si les morceaux n'annoncent pas d'autre orateur, c'est encore lui qui répond.
Une réponse déjà publiée (liste ci-dessous) n'est jamais extraite une 2e fois, même transcrite autrement par un autre journal
(Marca et AS rapportent les mêmes réponses avec d'autres mots, plus courtes ou plus longues) : même question ou même sujet, et
même idée = déjà publiée. Extrais-la seulement si elle apporte une réponse à une AUTRE question.

Pour chaque réponse, un objet :
{{"id": "<identifiant du morceau qui contient la réponse>", "orateur": "<nom>", "question": "<la question telle que la source la donne, sinon le thème en quelques mots>", "reponse": "<la réponse recopiée telle quelle, en espagnol, sans la résumer>"}}
Un paragraphe d'article peut contenir plusieurs réponses ; une réponse coupée sur plusieurs morceaux : un seul objet, avec
l'identifiant du dernier.
Dis aussi où en est la conférence : "terminee" vaut true seulement si un morceau NOUVEAU dit que la conférence du Real est finie
(l'entraîneur ou le dernier orateur quitte la salle, le journaliste clôt son suivi). Dans tous les autres cas, false : un orateur
laisse la place au suivant ou l'entraîneur est encore attendu, fin du match, de l'entraînement ou de la conférence adverse,
simple « dernière question », ou rien ne le dit. Dans le doute, false.

Réponds UNIQUEMENT avec un objet JSON : {{"reponses": [<les réponses, [] s'il n'y en a aucune>], "terminee": <true ou false>}}

DÉJÀ PUBLIÉES PENDANT CETTE CONFÉRENCE :
{deja}

DÉJÀ LUS (contexte) :
{contexte}

NOUVEAUX :
{neufs}
"""


def extraire(neufs, contexte, dernier, quand, deja=()):
    """(réponses, terminee) : questions-réponses de la conférence extraites par Claude (modèle du tri, décision 2), [{id,
    orateur, question, reponse}], et « une source annonce-t-elle la fin de la conférence ? ». Sans
    celles du registre `deja`, même reformulées (rejeu du 5 déc. : la règle des 80 % laissait passer 5 réponses sur 10
    transcrites autrement par Marca et AS). ValueError si sa réponse n'est pas l'objet JSON demandé."""
    fmt = lambda ms: "\n".join(f"[{m[0]}] ({m[3]}, {m[1]:%H:%M}) {m[2][:8000]}" for m in ms) or "(aucun)"  # noqa: E731
    r = appeler_claude(EXTRACTION.format(quand=quand, nom=CONFIG.get("entraineur", "mourinho").capitalize(),
                                         dernier=dernier or "(aucun)", contexte=fmt(contexte)[:4000], neufs=fmt(neufs)[:14000],
                                         deja="\n".join(f"- {r.get('question') or '?'} : {r['reponse'][:200]}" for r in deja) or "(aucune)"),
                       CONFIG.get("modele_tri", "sonnet"), "low")
    m = re.search(r"\{.*\}", r, re.S)
    etat = json.loads(m[0]) if m else {}
    if not isinstance(etat.get("reponses"), list):
        raise ValueError(f"extraction illisible : {r[:200]!r}")
    ids = [x[0] for x in neufs]
    sortie = []
    for x in etat["reponses"]:
        if isinstance(x, dict) and (x.get("reponse") or "").strip():
            x["id"] = x.get("id") if x.get("id") in ids else ids[-1]
            sortie.append(x)
    return sortie, etat.get("terminee") is True


PROMPT_TWEET = """Tu écris en direct, pour le compte X « المدريديستا علاء » (supporters arabes du Real Madrid), un tweet sur une
réponse donnée en conférence de presse du Real Madrid.

Forme, en arabe (choix de l'utilisateur, 8 déc. : la question et la réponse seulement, sans phrase mise en avant) :
ligne 1 : « 🎙️ مؤتمر <nom de l'orateur en arabe> | » puis la question telle quelle, traduite exactement, sans préfixe
(jamais « سؤال: ») : « 🎙️ مؤتمر مورينيو | كيف ترى ريال سوسيداد؟ » ; si on n'a qu'un thème (« Thème : »), « عن <thème> »
(عن إصابة ميندي، عن تصريحات ديكو), jamais une question inventée ni un thème présenté comme une question.
ligne vide, puis la réponse complète traduite exactement entre «», sans la résumer ni la couper (rires ou pauses entre
parenthèses peuvent être omis) ; pronoms et personnes gardés tels que dans l'original ; noms de lieux et de personnes dans
leur graphie arabe courante (Ávila = أبيلا) ; joueurs du Real toujours ainsi : {effectif} ; autres noms : {noms_ar}.
« Exactement » veut dire fidèle au sens de chaque phrase (rien d'ajouté, d'omis ni d'adouci), pas mot à mot : écris-la
avec les mots qu'un journaliste sportif arabe emploierait, jamais un calque de l'espagnol (9 déc. : « corrupción
económica » rendu « فساد اقتصادي » au lieu de « فساد مالي »).
Exception, rare : si une plaisanterie, un double sens ou un sous-entendu rend la réponse incompréhensible à un lecteur arabe
qui n'a que la question, ajoute avant la réponse une courte ligne de contexte entre parenthèses, hors des «», qui dit ce que
demandait le journaliste et comment l'orateur a joué dessus (13 déc. : « ¿Cómo está Vinicius en el vestuario? — Creo que está
desnudo » : « (السؤال كان عن علاقته بزملائه، فردّ مورينيو مازحًا وكأنه سُئل عمّا يفعله اللاعب هناك الآن) »), puis une ligne
vide. Elle s'en tient à ce que la question et la réponse montrent ; la citation reste exacte. Une réponse claire, même ironique,
n'en a pas ; dans le doute, pas de ligne.
ligne vide, puis : #<nom de l'orateur en arabe, espaces remplacés par _> #ريال_مدريد
Pas de source, pas de média cité, pas de lien, aucun autre émoji, aucun fait absent de la réponse. Pas de limite de longueur.
Nom arabe de l'orateur : {nom_ar}
Réponds UNIQUEMENT avec le texte du tweet.

Orateur : {orateur}
Question : {question}
Réponse : {reponse}
"""


def en_question(q):
    """Question ou thème, pour PROMPT_TWEET. Marca ne donne souvent qu'un thème (« Las palabras de Deco »), jamais traduit en
    question, et oublie parfois les « ¿? » d'une vraie (« Cómo está Vinicius en el vestuario », 13 déc.) : l'accent la trahit."""
    if "?" in q:
        return q
    if re.match(r"(?:(?:por|de|a|con|en|para|desde|hasta) )?(?:qué|cómo|cuál(?:es)?|cuándo|dónde|quién(?:es)?|cuánt[oa]s?)\b", q.strip(), re.I):
        return f"¿{q.strip(' ¿.')}?"
    return f"Thème : {q}"


def traduire(rep):
    """Tweet arabe d'une réponse extraite (modèle de rédaction)."""
    # nom arabe de nos tweets habituels (« مورينيو »), pas une transcription du nom complet (« خوسيه مورينيو », rejeu du 5 déc.)
    orateur = plat(rep.get("orateur") or "")
    nom_ar = next((v["nom"] for k, v in CONFIG.get("personnes", {}).items()
                   if isinstance(v, dict) and v.get("nom") and plat(k) in orateur.split()), None)
    r = appeler_claude(PROMPT_TWEET.format(nom_ar=f"{nom_ar} (à écrire tel quel, en ligne 1 et dans le hashtag)" if nom_ar else
                                           "celui que l'on emploie couramment dans la presse arabe (nom de famille seul)",
                                           effectif=NOMS_EFFECTIF, noms_ar=NOMS_AR, orateur=rep.get("orateur") or "?",
                                           question=en_question(rep.get("question") or ""),
                                           reponse=rep["reponse"][:6000]),
                       CONFIG.get("modele_redaction", "sonnet"), "low").strip()
    if not r:
        raise ValueError("tweet vide")
    # un seul tweet, sans le brouillon ni les remarques du modèle (Cucurella, 8 déc. : « Wait — the hashtag... Final output: »
    # entre deux copies du tweet) : sinon retenté une fois par la boucle, puis noté raté
    if not r.startswith("🎙️ مؤتمر") or r.count("🎙️ مؤتمر") != 1:
        raise ValueError(f"pas un tweet unique : {r[:120]!r}")
    if prose := next((ligne for ligne in r.splitlines() if re.search(r"[A-Za-z]", ligne) and not re.search(r"[؀-ۿ]", ligne)), None):
        raise ValueError(f"ligne hors tweet : {prose[:120]!r}")
    return r


def cle_reponse(texte):
    return re.sub(r"\W+", "", texte or "").lower()[:600]


def deja_traduite(texte, cles):
    """Cette réponse (texte espagnol) est-elle déjà au registre, venue d'une autre source ou d'une autre session ? Vrai si
    80 % de la plus courte des deux se retrouve dans l'autre (une source n'en cite souvent qu'un morceau). Une réponse très
    courte (« Sí. ») ne compte pas."""
    from difflib import SequenceMatcher
    a = cle_reponse(texte)
    if len(a) < 40:
        return False
    for b in (b for b in cles if len(b) >= 40):
        commun = sum(x.size for x in SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks())
        if commun / min(len(a), len(b)) >= 0.8:
            return True
    return False


def orateurs(tweets):
    """Noms arabes des orateurs, dans l'ordre, d'après la 1re ligne des tweets (« 🎙️ مؤتمر كورتوا | <question> »)."""
    return list(dict.fromkeys(m[1].strip() for t in tweets if (m := re.match(r"🎙️ مؤتمر (.+?)\s*\|", t))))


def tweet_de_fin(utc, noms=None, mot="نهاية"):
    """« 🎙️ نهاية المؤتمر الصحفي لمورينيو قبل/بعد مباراة ريال مدريد و... » d'après matchs.json : un match commencé il y a moins
    de 6 h -> conférence d'après-match, sinon celle d'avant le prochain match. mot="بداية" : tweet de début."""
    from calendrier import nom_arabe_claude, lire_matchs
    nom = CONFIG.get("entraineur", "mourinho")
    nom_ar = CONFIG.get("personnes", {}).get(nom, {}).get("nom", nom)
    try:
        matchs = lire_matchs()
    except (OSError, ValueError):
        matchs = []
    apres = [m for m in matchs if timedelta(0) <= utc - datetime.fromisoformat(m["debut"]) < timedelta(hours=6)]
    avant = [m for m in matchs if datetime.fromisoformat(m["debut"]) > utc]
    m, quand = (apres[-1], "بعد") if apres else (avant[0], "قبل") if avant else (None, "")
    noms = noms or [nom_ar]  # orateurs du direct (Mourinho et un joueur), sinon l'entraîneur
    texte = f"🎙️ {mot} المؤتمر الصحفي ل" + " و".join(noms)
    if m:
        equipes = [("ريال مدريد" if e.strip() == "Real Madrid" else nom_arabe_claude(e.strip())) for e in m["match"].split(" vs ")]
        texte += f" {quand} مباراة {' و'.join(equipes)}"
    return texte + "\n\n" + " ".join(f"#{n.replace(' ', '_')}" for n in noms) + " #ريال_مدريد"


def sauver(etat, message):
    """Pousse conference.json : le passage principal y voit le registre (doublons, récapitulatif, nouvelles retenues)."""
    ETAT.write_text(json.dumps(etat, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    pousser(message, ETAT)


def recap(utc):
    """Récapitulatif tiré du registre (article de la forme de commun.collecter) : dernière conférence, toutes ses sessions
    finies depuis moins de 6 h, au moins RECAP_MIN réponses ; sinon [] (la page du club reste le repli)."""
    etat = lire_etat()
    ident = (etat[-1:] or [{}])[0].get("conference")
    soeurs = [s for s in etat if ident and s.get("conference") == ident]
    if not soeurs or not all(s.get("fini") for s in soeurs):
        return []
    if utc - datetime.fromisoformat(max(s.get("fin") or s["debut"] for s in soeurs)) >= timedelta(hours=6):
        return []
    reps = sorted(registre_de(soeurs, ident), key=lambda r: r["parue"])
    if len(reps) < RECAP_MIN:
        return []
    texte = "\n\n".join(f"{r.get('orateur') or ''} — {r.get('question') or ''} : {r['reponse']}" for r in reps)[:12000]
    lien = f"{reps[0]['url']}#rueda-de-prensa"
    qui = " y ".join(dict.fromkeys(r.get("orateur") or CONFIG.get("entraineur", "mourinho").capitalize() for r in reps))
    titre = f"Rueda de prensa de {qui}, " + ("tras el partido" if soeurs[0].get("phase") == "apres" else "en directo")
    return [{"cle": lien, "lien": lien, "titre": titre, "resume": texte[:300], "source": reps[0].get("journal") or "AS",
             "auteur": "", "texte_flux": texte, "image": "", "pays": "es", "autorise": False, "opinion": False,
             "officiel": False, "publie": reps[-1]["publiee"], "recap": True}]


def attendre_recap(utc=None):
    """Une session de la conférence du moment tourne-t-elle ? La page du club attend alors la fin du direct."""
    utc = utc or maintenant()
    s = session_recente(utc)
    return bool(s and not s.get("fini") and s.get("conference"))


ERREURS = (OSError, ValueError, KeyError, ErreurClaude, subprocess.SubprocessError)


def suivre(publier=True, dormir=time.sleep, horloge=None, sauvegarder=None, lire=None, texte_article=None):
    """Direct de conférence : lit les sources de la phase, extrait les questions-réponses, publie celles qui ne sont pas au
    registre, et s'arrête après un silence (FIN_ANNONCEE si une source annonce la fin, sinon SILENCE), ATTENTE ou LIMITE."""
    import threads
    from commun import lire_page_secours
    from generer_site import texte_complet
    lire = lire or lire_page_secours

    def lire_article(url):  # page gardée dans PAGES : la photo du tweet y est prise
        PAGES[url] = lire(url)
        return texte_complet({"lien": url, "texte_flux": "", "type": "conference"}, brut=PAGES[url])
    texte_article = texte_article or lire_article
    horloge = horloge or maintenant
    if publier:  # conference.json à jour (une session précédente de la même conférence a pu publier)
        subprocess.run(["git", "pull", "-q", "--rebase", "--autostash"], capture_output=True, timeout=60, cwd=BASE)
    etat = lire_etat()
    enregistrer = lambda message: (sauvegarder or (sauver if publier else (lambda e, m: None)))(etat, message)  # noqa: E731
    debut = horloge()
    for s in etat:  # run tué net avant son finally (annulé le 13 déc.) : un seul direct tourne à la fois, il est donc fini
        if not s.get("fini"):
            s.update(fini=True, fin=debut.isoformat(timespec="seconds"))
    ident, phase, match = conference_du_jour(debut)
    registre = registre_de(etat, ident)
    vus = {v for s in etat if s.get("conference") == ident for v in s.get("vus", [])}
    session = {"conference": ident, "phase": phase, "journal": None, "debut": debut.isoformat(timespec="seconds"),
               "directs": [], "vus": [], "tweets": [], "reponses": [], "origines": [], "fini": False}
    etat.append(session)
    enregistrer(f"Conférence en direct : lancée ({ident})")
    quand = f"{'après' if phase == 'apres' else 'avant'} le match {match['match'] if match else '?'}, {debut:%d/%m}"
    fin_match = fin_du_match(match) if phase == "apres" else None
    directs, articles, essais, contexte, file = {}, {}, {}, [], []
    listes_lues = direct_match = None
    nouveau = debut  # dernier morceau neuf
    derniere = debut if registre else None  # dernière réponse de la conférence (relance : un silence de plus)
    annonce = None  # fin annoncée par une source, et aucune réponse nouvelle extraite depuis

    def noter_vus(ids):
        for i in ids:
            if i not in vus:
                vus.add(i)
                session["vus"].append(i)

    def poster(titre, texte, images=()):
        """Tweet immédiat (Buffer, Typefully en secours), avec sa photo s'il en a une ; identifiant du post."""
        print(f"{horloge():%H:%M:%S} >> {titre[:40]}{'' if publier else ' (à blanc)'}{' + photo' if images else ''}")
        if not publier:
            return "a-blanc"

        def par_typefully():
            post = {"text": texte}
            try:
                media = threads.typefully_image(*threads.telecharger_image(images[0], f"conf-{len(session['tweets'])}")) if images else None
                if media:
                    post["media_ids"] = [media]
            except (OSError, ValueError, KeyError) as err:
                print(f"  ! photo refusée ({err})")
            return threads.typefully_api("drafts", {"draft_title": titre, "publish_at": "now",
                                                    "platforms": {"x": {"enabled": True, "posts": [post]}}})
        return threads.publier_x("conference", texte, images[:1], par_typefully, relais=session.setdefault("relais", []))

    def lire_sources(instant):
        """Morceaux neufs de la minute : [(id, publié, texte, origine, url, journal)], du plus ancien au plus récent."""
        nonlocal listes_lues, direct_match
        neufs = []
        if listes_lues is None or instant - listes_lues >= LECTURE_LISTES:
            listes_lues = instant
            for journal, url in directs_conference(instant, lire):
                directs.setdefault(url, journal)
                session["directs"] += [] if url in session["directs"] else [url]
        for url, journal in list(directs.items()):
            if journal is None:
                continue  # écarté : vieux direct, ou direct de Marca qui n'est pas une conférence
            try:
                morceaux = morceaux_direct(journal, url, lire)
            except ERREURS as err:
                print(f"{instant:%H:%M:%S} ! direct écrit ({journal}) illisible ({err!r})")
                continue
            if (journal == "Marca" and not page_de_conference(PAGES.get(url, ""))) or (
                    morceaux and not any(p >= instant - VIEUX_DIRECT for _, p, _ in morceaux)):
                directs[url] = None
                continue
            origine = f"direct écrit ({journal})"
            neufs += [(i, p, t, origine, url, journal) for i, p, t in morceaux if i not in vus and p >= debut - FRAIS]
        if phase == "apres" and fin_match:  # la conférence passe aussi dans le direct du match de Marca (2 déc.)
            try:
                if not direct_match:
                    jours = {(instant - timedelta(days=k)).strftime("%Y/%m/%d") for k in (0, 1)}
                    direct_match = next((m[0] for m in DIRECT_MARCA.finditer(lire(LISTE_MARCA)) if m[1] in jours), None)
                if direct_match:
                    morceaux = morceaux_direct("Marca", direct_match, lire)
                    # rien d'avant le lancement (moins 30 min) : un direct lancé tard (à blanc à 21:13 le 6 déc.) aurait
                    # republié la conférence d'après-match de 17:30, absente du registre
                    neufs += [(i, p, t, "direct du match (Marca)", direct_match, "Marca") for i, p, t in morceaux
                              if i not in vus and p >= max(fin_match - timedelta(minutes=5), debut - FRAIS)]
                    for article, lie in liens_conference_marca(PAGES.get(direct_match, ""), direct_match):
                        if lie >= debut - FRAIS:
                            articles.setdefault(article, {"long": 0, "vu": instant, "journal": "Marca"})
            except ERREURS as err:
                print(f"{instant:%H:%M:%S} ! direct du match de Marca illisible ({err!r})")
        # flux : toujours notés vus (sinon le passage principal relancerait un direct sur eux) ; lus en repli avant le
        # match, tant qu'aucun direct écrit n'a donné de réponse ; toujours après le match
        repli = flux_en_repli(phase, registre)
        try:
            for j in FLUX:
                for d in declarations(j, debut - FRAIS):
                    if d[2] not in vus and repli:
                        articles.setdefault(d[2], {"long": 0, "vu": instant, "journal": j})
                    noter_vus([d[2]])
        except ERREURS as err:
            print(f"{instant:%H:%M:%S} ! flux illisibles ({err!r})")
        for url, a in articles.items():  # article complété au fil de la conférence : relu tant qu'il grandit
            if instant - a["vu"] >= SILENCE:
                continue
            try:
                texte = texte_article(url)
            except ERREURS as err:
                print(f"{instant:%H:%M:%S} ! article illisible ({err!r})")
                continue
            if len(texte) > a["long"]:
                a["long"], a["vu"] = len(texte), instant
                neufs += [(i, instant, p, f"article ({a['journal']})", url, a["journal"])
                          for i, p in paragraphes(url, texte) if i not in vus]
        return sorted(dict((m[0], m) for m in neufs).values(), key=lambda m: m[1])

    def publier_reponse(rep, m):
        """Traduit et publie une réponse extraite, puis la note au registre ; False si elle y était déjà."""
        nonlocal derniere
        if deja_traduite(rep["reponse"], [r["cle"] for r in registre]):
            print(f"{horloge():%H:%M:%S} doublon écarté ({m[3]}) : {rep['reponse'][:80]}")
            return False
        texte = traduire(rep)
        photos = photos_page(PAGES.get(m[4], ""), debut - FRAIS, rep.get("orateur") or "")
        if not registre and not session.get("annonce"):  # tweet de début de la conférence (demande du 1er déc.)
            session["annonce"] = True
            poster("بداية المؤتمر", tweet_de_fin(horloge(), mot="بداية"), photos[:1])
        post = poster(f"مؤتمر {rep.get('question', '')[:60]}", texte, photos[len(registre) % len(photos):][:1] if photos else [])
        entree = {"cle": cle_reponse(rep["reponse"]), "orateur": rep.get("orateur") or "", "question": rep.get("question") or "",
                  "reponse": rep["reponse"][:3000], "tweet": texte, "origine": m[3], "journal": m[5], "url": m[4],
                  "parue": m[1].isoformat(timespec="seconds"), "publiee": horloge().isoformat(timespec="seconds"),
                  "post": post if isinstance(post, str) else str(post)}
        registre.append(entree)
        session["reponses"].append(entree)
        session["tweets"].append(texte)
        session["origines"].append(m[3])
        session["journal"] = session["journal"] or m[5]
        derniere = horloge()
        print(f"{derniere:%H:%M:%S} >> tweet ({m[3]}, parue à {m[1]:%H:%M:%S}){'' if publier else ' (à blanc)'} :\n   "
              + texte.replace("\n", "\n   "))
        enregistrer(f"Conférence en direct : {len(session['reponses'])} réponse(s)")
        return True

    try:
        while True:
            instant = horloge()
            h = f"{instant:%H:%M:%S}"
            try:
                neufs = lire_sources(instant)
                if neufs:
                    nouveau = instant
                    paquet = neufs[:40]
                    try:
                        dernier = (session["reponses"] or registre or [{}])[-1].get("orateur")
                        reps, terminee = extraire(paquet, contexte[-8:], dernier, quand, registre)
                        if terminee or reps:  # une réponse parue après l'annonce l'annule : la conférence continue
                            annonce = instant if terminee else None
                    except (ErreurClaude, ValueError, subprocess.SubprocessError) as err:
                        k = paquet[0][0]
                        essais[k] = essais.get(k, 0) + 1
                        print(f"{h} ! extraction : {err!r} ({'retentée' if essais[k] < 2 else 'abandonnée'})")
                        if essais[k] < 2:
                            raise  # morceaux pas notés vus : relus à la lecture suivante
                        session.setdefault("rates", []).append(f"extraction ({len(paquet)} morceaux) : {err!r}"[:300])
                        reps = []
                    noter_vus(m[0] for m in paquet)
                    contexte = (contexte + paquet)[-8:]
                    par_id = {m[0]: m for m in paquet}
                    file += [(rep, par_id[rep["id"]]) for rep in reps]
                    print(f"{h} {len(paquet)} morceau(x) neuf(s), {len(reps)} réponse(s) extraite(s)"
                          + (" ; fin de la conférence annoncée" if annonce == instant else ""))
                else:
                    print(f"{h} rien de neuf" + (f" ; fin {'annoncée' if annonce else 'au silence'}, dernière réponse à {derniere:%H:%M}"
                                                 if derniere else f" ; attente jusqu'à {nouveau + ATTENTE:%H:%M} UTC"))
                while file:
                    rep, m = file.pop(0)
                    try:
                        publier_reponse(rep, m)
                    except ERREURS as err:  # Claude ou publication en échec : retentée une fois, puis notée ratée
                        k = cle_reponse(rep["reponse"])
                        essais[k] = essais.get(k, 0) + 1
                        print(f"{h} ! réponse : {err!r} ({'retentée' if essais[k] < 2 else 'ratée'})")
                        if essais[k] < 2:
                            file.insert(0, (rep, m))
                            break
                        session.setdefault("rates", []).append(f"{rep['reponse'][:80]} ({err!r})"[:300])
            except ERREURS as err:
                print(f"{h} ! {err!r} : réessayé à la lecture suivante")
            maintenant_ = horloge()
            if maintenant_ - debut >= LIMITE:
                print("Limite de 5 h 50 atteinte")
                break
            silence = FIN_ANNONCEE if annonce else SILENCE
            if derniere and maintenant_ - max(derniere, annonce or derniere) >= silence and not file:
                print(f"{silence.seconds // 60} min sans réponse nouvelle{' après la fin annoncée' if annonce else ''} : fin du direct")
                break
            if not derniere and maintenant_ - nouveau >= ATTENTE:
                print(f"{ATTENTE.seconds // 60} min sans rien de neuf : fin de l'attente")
                break
            dormir(RAPIDE if session["reponses"] or file else INTERVALLE)
        # cette session a publié : on annonce la fin, une fois par conférence (16 déc. : une relance sur Marca l'a reposté, doublon refusé par X)
        deja_fin = any(s.get("tweet_fin") for s in etat if s.get("conference") == ident)
        if session["reponses"] and not deja_fin:
            fin = tweet_de_fin(horloge(), orateurs(session["tweets"]))
            try:
                poster("نهاية المؤتمر", fin)
                session["tweet_fin"] = True
                print(f">> tweet de fin{'' if publier else ' (à blanc)'} :\n   " + fin.replace("\n", "\n   "))
            except ERREURS as err:
                print(f"! tweet de fin impossible ({err!r})")
        elif not registre and len({entree(v) for v in session["vus"] if re.fullmatch(r"[0-9a-f]{32}|.*#link-\d+", entree(v))}) >= 5:
            # un direct écrit a avancé (5 entrées et plus) sans aucune réponse extraite : format ou extraction en cause
            session["alerte"] = f"! ALERTE : {len(session['vus'])} morceaux lus, aucune réponse extraite ({', '.join(session['directs'])})"
            print(session["alerte"])
    finally:  # run annulé (SIGTERM du workflow, Ctrl+C) ou planté : session finie quand même
        session["fini"] = True
        session["fin"] = horloge().isoformat(timespec="seconds")
        enregistrer(f"Conférence en direct : fin ({len(session['reponses'])} réponses)")
    print(f"Fin du direct ({ident}) : {len(session['reponses'])} réponse(s), {len(registre)} au registre"
          + "".join(f"\n  {n} × {o}" for o, n in Counter(session["origines"]).most_common()))
    return session


ARCHIVE = BASE / "sortie" / "conference"  # artefact « pages-conference » du workflow (14 jours)
EMPREINTES = set()


def archiver(lire):
    """Lecteur de pages qui garde chaque page lue dans ARCHIVE, une fois par contenu : les tests rejouent de vraies pages."""

    def lu(url, *args, **kwargs):
        page = lire(url, *args, **kwargs)
        empreinte = hashlib.md5(page.encode("utf-8", "replace")).hexdigest()[:12]
        if empreinte not in EMPREINTES:
            EMPREINTES.add(empreinte)
            ARCHIVE.mkdir(parents=True, exist_ok=True)
            (ARCHIVE / f"{maintenant():%Y%m%dT%H%M%S}-{empreinte}.html").write_text(f"<!-- {url} -->\n{page}", encoding="utf-8")
        return page
    return lu


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    import signal
    import socket
    socket.setdefaulttimeout(30)  # feedparser n'a pas de délai : un flux muet bloquait le direct ou le passage
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))  # run annulé ou hors délai : le finally de suivre finit la session
    if sys.argv[1:2] == ["--a-lancer"]:
        import contextlib
        with contextlib.redirect_stdout(sys.stderr):  # seule la réponse va sur la sortie : le workflow la lit
            reponse = a_lancer()
        print(reponse)
    elif sys.argv[1:2] == ["--suivre"]:  # --suivre auto [--heure <ignorée>] [--a-blanc]
        import commun
        import generer_site  # importé par nom : texte_complet lit les articles avec sa propre référence
        commun.lire_page, commun.lire_page_secours = archiver(commun.lire_page), archiver(commun.lire_page_secours)
        generer_site.lire_page_secours = commun.lire_page_secours
        s = suivre(publier="--a-blanc" not in sys.argv, lire=commun.lire_page_secours)
        if s.get("alerte") or s.get("rates"):  # direct qui avance sans réponse extraite, réponses ratées deux fois
            print("\n".join(["! Ratés :", *s.get("rates", [])]))
            sys.exit(1)  # workflow en rouge : GitHub prévient le propriétaire du dépôt
