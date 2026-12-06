"""Conférence de presse de l'entraîneur en direct (workflow conference_direct.yml, lancé par le passage principal). Lancement :
- avant-match : 1 h 30 avant l'entraînement que le calendrier du club annonce avec une conférence (« Rueda de prensa: sí ») ;
  surveillance dès le lancement (la conférence peut précéder l'entraînement, 27 nov.) : direct écrit d'AS, et flux de Marca
  et d'AS tant que ce direct n'a rien donné ; le premier des deux journaux à publier une déclaration est suivi seul ensuite ;
- après-match : à la première déclaration dont l'article parle de la salle de presse (les interviews télé d'avant la
  conférence passent par le passage normal) ;
- sinon : à la première déclaration « Mourinho: "..." » de Marca ou d'AS.
Chaque déclaration part tout de suite en tweet (question et réponse traduites), sans source ; pendant le direct, les autres
nouvelles du passage principal sont retenues jusqu'à la fin.

    python conference.py --a-lancer        (passage principal : Marca, AS, auto, ou rien)
    python conference.py --suivre auto     (workflow dédié) ; --a-blanc : affiche les tweets sans les publier
"""
import calendar
import html
import json
import re
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timedelta, timezone

import feedparser

from commun import BASE, CONFIG, ErreurClaude, appeler_claude, maintenant, plat, pousser

ETAT = BASE / "conference.json"  # sessions de direct : journal suivi, articles déjà tweetés ; partagé avec le passage principal
FLUX = {"Marca": ["https://e00-marca.uecdn.es/rss/futbol/real-madrid.xml"],
        "AS": ["https://feeds.as.com/mrss-s/list/as/site/as.com/tag/real_madrid_a/",  # tag Real Madrid : 2 jours d'articles
               "https://feeds.as.com/mrss-s/pages/as/site/as.com/section/futbol/portada/"]}  # tout le football : vite renouvelé
INTERVALLE = 60
RATTRAPAGE = 15  # secondes entre deux réponses en retard (direct lancé tard, plusieurs réponses par minute)
FRAIS = timedelta(minutes=30)  # un article plus vieux ne lance pas de direct
# fin du direct : 15 min sans nouvelle déclaration (direct écrit d'AS du 23 nov. : 4 min au plus entre deux réponses, 2 min
# au changement d'orateur Courtois -> Mourinho)
SILENCE = timedelta(minutes=15)
# avant la première déclaration, le direct écrit d'AS n'est lu que toutes les 5 min (Bright Data si AS refuse la lecture) ;
# les réponses manquées sont rattrapées une par minute, le premier tweet a au plus 5 min de retard
LECTURE_ATTENTE = timedelta(minutes=5)
RECAP_COMPLET = 1000  # caractères : conférence entière dans le direct de Marca (28 nov.), pas une citation isolée
# fin de la conférence annoncée par le direct écrit d'AS : « ¡FINALIZA LA RUEDA DE PRENSA! » (23 nov.), « Y hasta aquí la rueda
# de prensa » (27 nov.) ; jamais « la rueda de prensa de Courtois » (un autre orateur suit, 23 nov.)
FIN_AS = re.compile(r"(?:finaliza|termina|acaba|hasta aqu[ií]|fin de)\s+(?:la\s+)?rueda de prensa(?!\s+de\b)", re.I)
# direct écrit d'AS (« Rueda de prensa de Mourinho y Courtois ... en directo ») : chaque réponse 1 à 2 min après, avec la
# question ; listé sur sa page Real Madrid dès sa création ; la page du direct refuse le programme (403) : lue par Bright Data
LISTE_AS = "https://as.com/noticias/real-madrid/"
DIRECT_AS = re.compile(r"https://as\.com/[\w/-]*rueda-de-prensa[\w-]*-d/")
UNITE = re.compile(r'<div id="([0-9a-f]{32})"[^>]*?data-sort-time="(\d+)"[^>]*?class="ev-unit[^"]*"[^>]*>(.*?)(?=<div id="[0-9a-f]{32}"|\Z)', re.S)
VIEUX_DIRECT = timedelta(hours=12)  # un direct sans entrée depuis 12 h est celui d'une autre conférence
DUREE_MAX = timedelta(minutes=90)  # après la première déclaration
# avant-match : attente de la première déclaration, au plus, comptée de l'heure de l'entraînement (23 nov. : entraînement 11 h,
# conférence vers 13 h 10, heure de Madrid)
ATTENTE = timedelta(hours=2, minutes=30)
# le calendrier du club ne donne pas l'heure de la conférence et retire l'entraînement dès qu'il commence ; la conférence peut
# venir AVANT lui (27 nov. : 9 h 57 - 10 h 22 pour un entraînement à 10 h 30, heure de Madrid, manquée par un direct qui dormait
# jusqu'à l'entraînement) : le direct est lancé 1 h 30 avant et surveille dès son lancement (1 h 30 + 2 h 30 + 90 min de
# direct < 6 h, limite d'un job GitHub)
AVANCE = timedelta(hours=1, minutes=30)
ATTENTE_DETECTION = timedelta(minutes=30)  # direct lancé sur un article : attente d'une vraie déclaration de conférence
APRES_MATCH = (timedelta(hours=1, minutes=30), timedelta(hours=4))  # après le coup d'envoi : fenêtre de la conférence d'après-match
# direct d'après-match (choix de l'utilisateur, 28 nov. ; dès la fin depuis le 6 déc.) : lancé à la fin réelle du match (notée par le suivi du
# match dans direct.json) ; 2 h 30 après le coup d'envoi si la fin n'a pas été vue. 28 nov. : fin à 21:55, conférence finie
# à 22:29, direct lancé à 22:30 (2 h 30 après le coup d'envoi, règle du 24 nov.)
APRES_DEBUT = timedelta(hours=2, minutes=30)
APRES_FIN = timedelta(0)  # 6 déc. : conférence publiée par Marca 14 min 30 après la fin ; lancé 15 min après, le direct arrivait trop tard
MATCH_LONG = timedelta(hours=3, minutes=30)  # suivi du match pas fini au-delà : planté, on n'attend plus sa fin
ATTENTE_APRES = timedelta(hours=1, minutes=30)  # après-match : du lancement à la première déclaration, au plus
MEME_CONFERENCE = timedelta(hours=6)  # même conférence : un direct peut durer 45 min + 3 h 30 + 90 min


def est_declaration(titre, resume=""):
    """Titre qui commence par l'entraîneur et contient une citation (« Mourinho: "..." », « Mourinho responde a Comesaña:
    “...” », « Mourinho y el calendario: "..." », vus le 23 nov.), ou titre qui n'est qu'une citation dont le chapeau le nomme
    (forme d'AS). shortcut: une vidéo d'entraînement ou une vieille phrase passe aussi ; Claude écarte ce qui n'est pas une
    déclaration de conférence (réponse HORS)."""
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


def entrees_direct(page):
    """[(id, publié UTC, question, texte)] d'un direct écrit d'AS, du plus ancien au plus récent ; question "" pour une entrée
    de commentaire (« Comienza la rueda de prensa », « Y hasta aquí, Courtois »)."""
    net = lambda h: html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h))).strip()
    sortie = {}
    for id_, ms, bloc in UNITE.findall(page):
        bloc = bloc.split('<div class="ev-foo')[0]  # sans le pied de l'entrée (« Comenta ») ni le reste de la page
        q = re.search(r'<p class="ev-title">(.*?)</p>', bloc, re.S)
        q, corps = (net(q[1]) if q else ""), net(re.sub(r'<p class="ev-title">.*?</p>', " ", bloc, flags=re.S))
        # 27 nov. : AS n'écrit plus la question, seulement « Thème : “réponse” » (« Lesionados : “Mendy mañana va al banquillo” ») ;
        # sans ce cas, toutes les réponses passaient pour des commentaires
        theme = None if q else re.match(r"([^:“”\"«»]{2,60}?)\s*:\s*([“\"«].+)", corps, re.S)
        if theme:
            q, corps = f"Thème : {theme[1].strip()}", theme[2]
        sortie.setdefault(id_, (id_, datetime.fromtimestamp(int(ms) / 1000, timezone.utc).replace(tzinfo=None),
                                q, corps))  # entrée épinglée : deux fois dans la page
    return sorted(sortie.values(), key=lambda e: e[1])


def lire_direct(url):
    """Entrées du direct écrit d'AS : lecture simple d'abord (gratuite), Bright Data seulement si AS la refuse (avant : Bright
    Data à chaque minute, dès l'ouverture du direct, la veille au soir le 27 nov.)."""
    from commun import lire_page_secours
    page = lire_page_secours(url)
    PAGES[url] = page
    return entrees_direct(page)


PAGES = {}  # dernière page lue de chaque direct écrit d'AS : ses photos illustrent les tweets, sans relecture payante
# photos seulement : pas les vignettes de vidéo (asmedia.epimg.net/les/…, entraînement du 1er déc.)
PHOTO = re.compile(r'<img[^>]+src="(https://img\.asmedia\.epimg\.net/resizer/[^"]+)"')


def photos_direct(page, depuis):
    """Photos de la séance postées dans le direct écrit d'AS (Mourinho en salle de presse, 1er déc.), sans les avatars des
    rédacteurs ; sinon la photo de la page (og:image). Les plus récentes d'abord."""
    photos = [html.unescape(u) for _, ms, bloc in UNITE.findall(page)
              if datetime.fromtimestamp(int(ms) / 1000, timezone.utc).replace(tzinfo=None) >= depuis
              for u in PHOTO.findall(bloc.split('<div class="ev-foo')[0]) if "author-service" not in u]
    og = re.search(r'<meta property="og:image" content="([^"]+)"', page)
    return list(dict.fromkeys(reversed(photos))) or ([html.unescape(og[1])] if og else [])


LISTE_MARCA = "https://www.marca.com/futbol/real-madrid.html"
DIRECT_MARCA = re.compile(r"https://www\.marca\.com/futbol/[\w-]+/[\w-]*r-madrid[\w-]*/(\d{4}/\d{2}/\d{2})/\w+-directo\.html")
# lien d'un récapitulatif de conférence tiré d'un direct : Marca après le match (#link-…), AS avant (#rueda-de-prensa)
RECAP = re.compile(r"-directo\.html#link-|#rueda-de-prensa$")


def entrees_recap_marca(page, url):
    """Conférences dans le direct du match de Marca : [(lien, publié UTC, orateur, texte)]. 28 nov. : Marca y a mis toute la
    conférence d'après-match en une entrée à 22:29 (un paragraphe « <strong>Thème:</strong> "réponse" » par question), le
    site du club vers 23:20 ; choix de l'utilisateur : le tweet long de la conférence d'après-match vient de Marca. Heure et
    ancre dans le JSON-LD (liveBlogUpdate), texte dans le HTML, qui garde les guillemets.
    shortcut: entrées JSON-LD et HTML de conférence appariées dans l'ordre de la page ; à revoir si Marca les désordonne."""
    net = lambda h: html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h))).strip()
    conf = lambda texte: "rueda de prensa" in texte.lower()
    meta = []
    for bloc in re.findall(r'<script type="application/ld\+json">(.*?)</script>', page, re.S):
        try:
            donnees = json.loads(bloc)
        except ValueError:
            continue
        for x in (donnees if isinstance(donnees, list) else [donnees]):
            meta += [u for u in (x.get("liveBlogUpdate") or []) if isinstance(u, dict) and conf(u.get("articleBody", ""))]
    corps = [b for b in re.findall(r'<div class="ue-c-streamlive-comment__body">(.*?)</div>', page, re.S) if conf(net(b))]
    sortie = []
    for u, b in zip(meta, corps):
        quand = datetime.fromisoformat(u["datePublished"].replace("Z", "+00:00")).astimezone(timezone.utc).replace(tzinfo=None)
        orateur = net((re.search(r"<strong>(.*?)</strong>", b, re.S) or [None, ""])[1]).strip(" ,:")
        texte = "\n\n".join(t for t in (net(p) for p in re.findall(r"<p[^>]*>(.*?)</p>", b, re.S)) if t)
        sortie.append((f"{url}#{u.get('url', '').rsplit('#', 1)[-1]}", quand, orateur, texte))
    return sortie


def recap_marca(utc, bright=True):
    """Articles (forme de commun.collecter) des conférences d'après-match du direct du match de Marca, pendant la fenêtre
    d'après-match (apres_match), ou []. Seules comptent les entrées publiées 1 h 30 au moins après le coup d'envoi : une entrée
    d'avant-match qui cite la conférence de la veille (« el técnico comentó en rueda de prensa… ») n'en est pas une.
    Page refusée : relue via Bright Data (comme AS aux adresses de GitHub, 28 nov.), sauf bright=False (direct : lu toutes
    les 5 min, le passage principal paie déjà Bright Data)."""
    lu = conference_marca(utc, bright)
    if not lu:
        return []
    coup_envoi, entrees, liens = lu
    if liens:  # premier article lié (6 déc. : un 2e « mourinho-… » à 18:08, une analyse) ; sa page est lue par le passage principal
        article, quand = liens[0]
        return [{"cle": article, "lien": f"{article}#rueda-de-prensa", "titre": "Mourinho, rueda de prensa tras el partido",
                 "resume": "", "source": "Marca", "auteur": "", "texte_flux": "", "image": "", "pays": "es", "autorise": False,
                 "opinion": False, "officiel": False, "publie": quand.isoformat(timespec="seconds"), "recap": True}]
    from calendrier import lire_direct
    fin = (lire_direct().get(coup_envoi.isoformat()) or {}).get("fin_a")
    if utc < (datetime.fromisoformat(fin) if fin else coup_envoi + timedelta(hours=2)) + ATTENTE_LIEN:
        return []  # pas encore de lien vers l'article : la grosse entrée attend 1 h après la fin du match
    return [{"cle": lien, "lien": lien, "titre": f"{orateur}, en rueda de prensa tras el partido", "resume": texte[:300],
             "source": "Marca", "auteur": "", "texte_flux": texte, "image": "", "pays": "es", "autorise": False,
             "opinion": False, "officiel": False, "publie": quand.isoformat(timespec="seconds"), "recap": True}
            for lien, quand, orateur, texte in entrees]


def conference_marca(utc, bright=True):
    """Conférence d'après-match dans le direct du match de Marca, pendant la fenêtre d'après-match : (coup d'envoi, grosses
    entrées [(lien, publié, orateur, texte)], articles liés [(article, publié)]), ou None. Seules comptent les entrées publiées
    1 h 30 au moins après le coup d'envoi (pas la conférence de la veille citée avant le match)."""
    from calendrier import lire_matchs
    from commun import lire_page, lire_page_secours
    if not apres_match(utc):
        return None
    try:
        coup_envoi = max(d for d in (datetime.fromisoformat(m["debut"]) for m in lire_matchs())
                         if d <= utc)
    except (OSError, ValueError):
        return None

    def lire(u):
        return lire_page_secours(u) if bright else lire_page(u)
    try:
        jours = {(utc - timedelta(days=k)).strftime("%Y/%m/%d") for k in (0, 1)}
        url = next((m[0] for m in DIRECT_MARCA.finditer(lire(LISTE_MARCA)) if m[1] in jours), None)
        page = lire(url) if url else ""
        entrees = entrees_recap_marca(page, url) if url else []
        liens = liens_conference_marca(page, url) if url else []
    except (OSError, ValueError, subprocess.SubprocessError) as err:
        print(f"  ! direct du match de Marca illisible ({err})")
        return None
    seuil = coup_envoi + APRES_MATCH[0]
    return (coup_envoi,
            [e for e in entrees if CONFIG.get("entraineur", "mourinho") in plat(f"{e[2]} {e[3][:80]}") and e[1] >= seuil
             and len(e[3]) >= RECAP_COMPLET],  # 2 déc. : une citation de 100 caractères (20:09) n'est pas la conférence
            [(a, q) for a, q in liens if q >= seuil])


# « Expulsión de Tchouaméni: "Sí, me ha parecido justa…" » : un paragraphe par question, thème puis réponse entre guillemets
THEME = re.compile(r'(?P<theme>[^"“«\n]{3,250}?)\s*:\s*(?P<reponse>["“«].*)', re.S)


def reponses(texte):
    """[(thème, réponse)] d'une conférence publiée d'un bloc. Deux formes : « Thème: "réponse" » (28 nov., 2 et 6 déc.), ou le
    thème seul sur sa ligne puis un ou plusieurs paragraphes entre guillemets (21 nov.). Une ligne sans guillemets ni réponse
    qui la suit (chapeau, signature) n'est pas une réponse."""
    sortie, theme = [], ""
    for p in (x.strip() for x in re.split(r"\n+", texte)):
        if m := THEME.fullmatch(p):
            sortie.append([m["theme"].strip(), m["reponse"].strip()])
            theme = None  # paragraphes entre guillemets suivants : suite de cette réponse
        elif p[:1] in "\"“«" and p:
            if theme is None and sortie:
                sortie[-1][1] += "\n\n" + p
            else:
                sortie.append([theme, p])
                theme = None
        elif p:
            theme = p.rstrip(":").strip()
    return [tuple(r) for r in sortie]


def reponses_bloc_marca(utc):
    """Rattrapage du direct (6 déc. : lancé à 17:33, conférence publiée par Marca à 17:27 puis 17:46) : réponses de la
    conférence d'après-match que Marca a publiée d'un bloc (grosse entrée, puis article lié), une par question
    [(lien, publié, thème, réponse)], et vrai quand l'article lié est paru (conférence finie). Sans Bright Data (lu par le direct)."""
    from generer_site import texte_complet
    lu = conference_marca(utc, bright=False)
    if not lu:
        return [], False
    _, entrees, liens = lu
    sortie = [(f"{lien}-{i}", quand, theme, rep) for lien, quand, _, texte in entrees
              for i, (theme, rep) in enumerate(reponses(texte))]
    if liens:
        article, quand = liens[0]
        texte = texte_complet({"lien": article, "texte_flux": "", "type": "conference"})
        sortie += [(f"{article}#{i}", quand, theme, rep) for i, (theme, rep) in enumerate(reponses(texte))]
    return sortie, bool(liens)


# directs du match listés par AS (match, réactions de Carrusel), hors direct de conférence (DIRECT_AS)
MATCH_AS = re.compile(r"https://as\.com/futbol/[\w/-]*real-madrid[\w-]*-d/")
CITATION = re.compile(r'["“«]')
EN_SALLE = re.compile(r"prensa")  # « rueda de prensa », « sala de prensa », « conferencia de prensa » (texte sans accents)


BLOC_MARCA = r'<div class="ue-c-streamlive-comment__body">(.*?)</div>'
net_html = lambda h: html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h))).strip()
cle_texte = lambda t: re.sub(r"\W+", "", t).lower()[:200]


def entrees_marca(page, url):
    """Toutes les entrées du direct du match de Marca : [(lien, publié UTC, "", texte)]. Heure et ancre dans le JSON-LD, texte
    dans le HTML (il garde les guillemets), apparié par son contenu : 2 déc., 169 entrées JSON-LD pour 170 blocs HTML."""
    net, cle = net_html, cle_texte
    blocs = {cle(t): t for t in (net(b) for b in re.findall(BLOC_MARCA, page, re.S))}
    sortie = []
    for bloc in re.findall(r'<script type="application/ld\+json">(.*?)</script>', page, re.S):
        try:
            donnees = json.loads(bloc)
        except ValueError:
            continue
        for x in (donnees if isinstance(donnees, list) else [donnees]):
            for u in x.get("liveBlogUpdate") or []:
                if not isinstance(u, dict) or not u.get("datePublished") or "#" not in u.get("url", ""):
                    continue
                quand = datetime.fromisoformat(u["datePublished"].replace("Z", "+00:00")).astimezone(timezone.utc).replace(tzinfo=None)
                corps = u.get("articleBody", "")
                sortie.append((f"{url}#{u['url'].rsplit('#', 1)[-1]}", quand, "", blocs.get(cle(corps), corps)))
    return sorted(set(sortie), key=lambda e: e[1])


# 24 nov., 2 et 6 déc. : depuis son direct du match, Marca renvoie à l'article de la conférence d'après-match (« Toda la rueda
# de prensa de Mou », « Todas las palabras de Mourinho » ou une simple citation), 34 à 49 min après la fin ; sa grosse entrée
# « en rueda de prensa » (21 et 28 nov., 6 déc.) n'avait le 6 déc. que 2 réponses sur 6 : elle n'est plus qu'un repli
ARTICLE_CONF = re.compile(r'href="(https://www\.marca\.com/futbol/real-madrid/\d{4}/\d{2}/\d{2}/([\w-]+)\.html)"')
TELE = re.compile(r"movistar|dazn|real madrid tv|gol play", re.I)
ATTENTE_LIEN = timedelta(hours=1)  # après la fin du match sans lien vers l'article : repli sur la grosse entrée


def liens_conference_marca(page, url):
    """Articles de conférence liés depuis le direct du match de Marca : [(article, publié UTC)]. Entrée courte (moins de
    RECAP_COMPLET) dont le lien mène à un article « <entraîneur>-… », jamais une interview télé.
    shortcut: repéré au nom de l'entraîneur en tête de l'adresse (mourinho-vestuario-…, mourinho-rescata-…, mourinho-hay-…) ;
    à revoir si Marca nomme autrement l'article de la conférence."""
    # appariés sur le début du texte : un tweet intégré (24 nov.) allonge le bloc HTML
    bruts = [(cle_texte(net_html(b)), b) for b in re.findall(BLOC_MARCA, page, re.S)]
    entraineur = CONFIG.get("entraineur", "mourinho")
    sortie = []
    for _, quand, _, texte in entrees_marca(page, url):
        lien = texte and ARTICLE_CONF.search(next((b for k, b in bruts if k.startswith(cle_texte(texte)[:60])), ""))
        if lien and lien[2].startswith(entraineur + "-") and len(texte) < RECAP_COMPLET and not TELE.search(texte):
            sortie.append((lien[1], quand))
    return sortie


def directs_match(utc):
    """Directs du match du jour : [(journal, url)], Marca (lu sans Bright Data) puis AS (ceux qui ont une entrée de moins de 12 h)."""
    from commun import lire_page, lire_page_secours
    sortie = []
    try:
        jours = {(utc - timedelta(days=k)).strftime("%Y/%m/%d") for k in (0, 1)}
        url = next((m[0] for m in DIRECT_MARCA.finditer(lire_page(LISTE_MARCA)) if m[1] in jours), None)
        sortie += [("Marca", url)] if url else []
    except OSError as err:
        print(f"  ! liste de Marca illisible ({err})")
    liste = lire_page_secours(LISTE_AS)
    for url in dict.fromkeys(MATCH_AS.findall(liste)):
        if not DIRECT_AS.fullmatch(url) and any(e[1] >= utc - VIEUX_DIRECT for e in lire_direct(url)):
            sortie.append(("AS", url))
    return sortie


def entrees_conference_match(directs, depuis):
    """Entrées des directs du match qui peuvent venir de la conférence d'après-match (2 déc. : Marca y a mis « "Hoy hemos tenido
    un árbitro de verdad", dice Mourinho en rueda de prensa » à 20:09, aucun direct de conférence ni article) : publiées depuis
    `depuis`, avec « prensa », ou l'entraîneur nommé et une citation (une chronique qui le nomme retarderait d'une minute la
    déclaration suivante) ; Claude écarte le reste (HORS : Real Madrid TV, chroniques).
    [(journal, entrée (lien, publié, question, texte), fil des 8 entrées précédentes)], de la plus ancienne à la plus récente.
    La conférence entière de Marca (RECAP_COMPLET) n'en est pas : elle finit le direct, le passage principal la publie."""
    from commun import lire_page
    nom = CONFIG.get("entraineur", "mourinho")
    sortie = []
    for journal, url in directs:
        entrees = entrees_marca(lire_page(url), url) if journal == "Marca" else lire_direct(url)
        for i, e in enumerate(entrees):
            texte = plat(f"{e[2]} {e[3]}")
            if e[1] >= depuis and (EN_SALLE.search(texte) or nom in texte and CITATION.search(e[3])) and not (journal == "Marca" and len(e[3]) >= RECAP_COMPLET):
                sortie.append((journal, e, entrees[max(0, i - 8):i]))
    return sorted(sortie, key=lambda x: x[1][1])


def recap_as(utc):
    """Récapitulatif de la conférence d'avant-match tiré du direct écrit d'AS (choix du 28 nov. : prêt à la fin de la
    conférence, la page du club ~1 h après, 23 et 27 nov.) : direct suivi par la dernière session de conference.json, finie
    depuis moins de 6 h, hors après-match (Marca s'en charge). Toutes les entrées de la séance, questions et réponses,
    commentaires compris (ils annoncent les orateurs : « ¡AHORA, MOURINHO! »). Article de la forme de commun.collecter, ou []."""
    s = next((x for x in reversed(lire_etat()) if x.get("direct_as")), None)
    if not s or not s.get("fini"):
        return []
    debut = datetime.fromisoformat(s["debut"])
    if utc - debut >= MEME_CONFERENCE or apres_match(debut):
        return []
    try:
        seance = [e for e in lire_direct(s["direct_as"]) if e[1] >= debut - FRAIS]
    except (OSError, ValueError, subprocess.SubprocessError) as err:
        print(f"  ! direct écrit d'AS illisible ({err})")
        return []
    if not any(e[2] for e in seance):  # aucune réponse : rien à récapituler
        return []
    texte = "\n\n".join(f"{q} : {t}" if q else t for _, _, q, t in seance)[:12000]
    lien = f"{s['direct_as']}#rueda-de-prensa"
    return [{"cle": lien, "lien": lien, "titre": f"Rueda de prensa de {CONFIG.get('entraineur', 'mourinho').capitalize()}, en directo",
             "resume": texte[:300], "source": "AS", "auteur": "", "texte_flux": texte, "image": "", "pays": "es", "autorise": False,
             "opinion": False, "officiel": False, "publie": seance[-1][1].isoformat(timespec="seconds"), "recap": True}]


def trouver_direct_as(utc, vus):
    """URL du direct écrit d'AS sur une conférence, listé sur sa page Real Madrid, ou None. Un vieux direct encore listé va
    dans `vus` : il ne coûte pas une requête Bright Data par minute."""
    from commun import lire_page_secours
    # 28 nov. : 403 d'AS aux adresses de GitHub pendant toute la conférence (lu le 27) ; requête payante seulement alors
    liste = lire_page_secours(LISTE_AS)
    for url in dict.fromkeys(DIRECT_AS.findall(liste)):
        if url not in vus:
            entrees = lire_direct(url)
            if any(e[1] >= utc - VIEUX_DIRECT for e in entrees):
                return url
            if entrees:  # direct encore vide (ouvert avant la conférence, PSV le 23 nov. ?) : relu à la lecture suivante
                vus.append(url)
    return None


def lire_etat():
    try:
        return json.loads(ETAT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def propres(s):
    """Tweets publiés par le direct lui-même, sans ceux hérités du passage principal (« herites ») : 5 déc., le 🗣️ de Terzic
    hérité comptait comme la conférence (journée bloquée, tableau de bord « ok »), la vraie conférence a été manquée."""
    return (s.get("tweets") or [])[s.get("herites", 0):]


def session_recente(utc=None):
    """Dernière session commencée il y a moins de 3 h (même conférence), ou None."""
    utc = utc or maintenant()
    s = lire_etat()[-1:] or [None]
    return s[0] if s[0] and utc - datetime.fromisoformat(s[0]["debut"]) < MEME_CONFERENCE else None


def en_direct(utc=None):
    """La conférence a-t-elle commencé (première déclaration tweetée, journal choisi) sans être finie ? Le passage principal
    retient alors les autres nouvelles. L'attente d'avant la conférence ne compte pas."""
    s = session_recente(utc)
    return bool(s and not s.get("fini") and s.get("journal"))


def apres_match(utc):
    """Un match de matchs.json a-t-il commencé il y a 1 h 30 à 4 h ? (fenêtre de la conférence d'après-match)"""
    from calendrier import lire_matchs
    try:
        matchs = lire_matchs()
    except (OSError, ValueError):
        return False
    return any(APRES_MATCH[0] <= utc - datetime.fromisoformat(m["debut"]) < APRES_MATCH[1] for m in matchs)


def debut_apres_match(utc):
    """Heure (UTC) de lancement du direct d'après-match si elle est passée depuis moins de 1 h 30, sinon None : fin réelle
    + 15 min, ou coup d'envoi + 2 h 30 sans fin vue par le suivi du match ; rien tant que le suivi du match n'a pas vu la fin.
    Heure de match fixée seulement."""
    from calendrier import lire_direct, lire_matchs
    try:
        matchs = lire_matchs()
    except (OSError, ValueError):
        return None
    direct = lire_direct()
    for m in matchs:
        if not m.get("heure_fixee"):
            continue
        coup_envoi, suivi = datetime.fromisoformat(m["debut"]), direct.get(m["debut"]) or {}
        if suivi and not suivi.get("fini") and utc < coup_envoi + MATCH_LONG:
            continue  # prolongation en cours
        t = datetime.fromisoformat(suivi["fin_a"]) + APRES_FIN if suivi.get("fin_a") else coup_envoi + APRES_DEBUT
        if t <= utc < t + ATTENTE_APRES:
            return t
    return None


def recap_attend_direct(utc=None):
    """Le récapitulatif d'après-match attend-il le direct ? Oui entre l'heure de lancement du direct (debut_apres_match) et la
    fin d'une session lancée depuis : 6 déc., le récapitulatif est parti à 17:31, avant le direct lancé à 17:33."""
    utc = utc or maintenant()
    t = debut_apres_match(utc)
    s = session_recente(utc)
    return bool(t and not (s and s.get("fini") and datetime.fromisoformat(s.get("debut") or "2000-01-01") >= t))


def en_salle_de_presse(lien, resume):
    """L'article rapporte-t-il la conférence (salle de presse), et non une interview télé d'après-match (Movistar, DAZN...) ?"""
    from generer_site import texte_complet
    texte = texte_complet({"lien": lien, "texte_flux": resume, "type": "conference"})
    return bool(re.search(r"rueda de prensa|sala de prensa|conferencia de prensa", plat(texte)))


RECENTE = timedelta(hours=30)  # deux conférences du même entraîneur sont espacées de 35 h au moins (après-match puis avant-match)


def conference_recente(utc):
    """Une conférence a-t-elle été tweetée depuis moins de 30 h (direct ou passage principal, étiquette « 🎙️ ») ? Une
    déclaration qui paraît alors en vient : 28 nov., un article d'AS tiré de la conférence de la veille a lancé un direct, et
    Claude, qui ne peut pas savoir la date, l'a tweetée comme du direct, tweet de fin compris, le jour du match."""
    if any(propres(x) and utc - datetime.fromisoformat(x["debut"]) < RECENTE for x in lire_etat()):
        return True
    import sqlite3
    from commun import DB_PATH, restaurer_base
    from threads import ENVOYES, connexion_posts, est_conference
    restaurer_base(DB_PATH)
    con = sqlite3.connect(DB_PATH)
    try:
        connexion_posts(con)
        lignes = con.execute(f"SELECT tweet FROM posts WHERE {ENVOYES} AND envoye >= ?",
                             ((utc - RECENTE).isoformat(timespec="seconds"),)).fetchall()
    except sqlite3.OperationalError:  # base vide (premier passage)
        lignes = []
    con.close()
    return any(est_conference(tw) for (tw,) in lignes)


# heure de la conférence annoncée dans le direct écrit d'AS : « que tendrá lugar alrededor de las 13:00 (franja peninsular) »
# (23 nov., première entrée, 3 h avant) ; pas d'heure le 27 nov. : la règle de l'entraînement reste le repli
# l'heure suit « rueda de prensa / comparecencia » dans la même phrase, ou « prevista / tendrá lugar » : jamais l'heure du match
# d'une autre phrase (« el partido del sábado a las 21:00 ») ; « Está prevista para alrededor de las 13:00 » (23 nov.)
HEURE_ANNONCEE = re.compile(r"(?:rueda de prensa|comparecencia)[^.]{0,120}?(?:alrededor de las|a partir de las|a las)\s*(\d{1,2})[:.](\d{2})"
                            r"|(?:previst[oa]|tendrá lugar)\s+(?:para\s+)?(?:alrededor de\s+)?(?:las\s+)?(\d{1,2})[:.](\d{2})", re.I)
APRES_ANNONCE = timedelta(hours=1)  # au-delà, l'heure annoncée ne sert plus (conférence retardée ou annonce fausse)


def heure_annoncee_as(utc):
    """Heure (UTC) de la conférence annoncée dans un direct écrit d'AS ouvert ces 12 dernières heures, ou None. Lecture simple
    seulement : appelée à chaque passage les jours de conférence, une page refusée ne coûte pas de Bright Data."""
    from commun import lire_page
    from threads import heure_madrid
    decalage = heure_madrid(utc) - utc  # heure de Madrid -> UTC (sans tzdata sous Windows)
    try:
        urls = list(dict.fromkeys(DIRECT_AS.findall(lire_page(LISTE_AS))))
    except OSError:
        return None
    for url in urls:
        try:
            entrees = entrees_direct(lire_page(url))
        except OSError:
            continue
        if not any(e[1] >= utc - VIEUX_DIRECT for e in entrees):
            continue  # direct d'une autre conférence
        for _, _, q, texte in reversed(entrees):  # la plus récente annonce d'abord
            m = HEURE_ANNONCEE.search(f"{q} {texte}")
            heure, minute = (int(m[1] or m[3]), int(m[2] or m[4])) if m else (99, 0)
            if heure < 24 and minute < 60:
                conf = heure_madrid(utc).replace(hour=heure, minute=minute, second=0, microsecond=0) - decalage
                if conf > utc - APRES_ANNONCE:
                    return conf
    return None


# match européen à l'extérieur (Arsenal le 9 déc.) : conférence au stade la veille, en général à l'heure du coup d'envoi ou un
# peu avant ; heure retenue 26 h avant le coup d'envoi : lancé 27 h 30 avant, attente jusqu'à 23 h 30 avant (+ 2 h 30)
# shortcut: règle UEFA générale, pas l'heure réelle ; l'heure annoncée par le direct d'AS la remplace quand elle existe
EUROPE_AVANT = timedelta(hours=26)


def conferences_europe():
    """Heures (UTC) retenues pour les conférences d'avant-match des matchs européens du Real à l'extérieur (matchs.json)."""
    from calendrier import lire_matchs
    try:
        matchs = lire_matchs()
    except (OSError, ValueError):
        return []
    return [datetime.fromisoformat(m["debut"]) - EUROPE_AVANT for m in matchs
            if m.get("heure_fixee") and "champions" in plat(m.get("competition") or "")
            and not m["match"].strip().startswith("Real Madrid")]


def a_lancer(utc=None, page=None):
    """Ce que le direct doit faire maintenant (le journal est toujours choisi à la première vraie déclaration) :
    "auto <heure UTC>" : conférence d'avant-match annoncée, entraînement dans moins de 1 h 30 (surveillé dès le lancement ;
    heure = celle de la conférence si le direct d'AS la donne, sinon celle de l'entraînement : attente jusqu'à + 2 h 30),
    ou conférence d'après-match, heure de debut_apres_match passée depuis moins de 1 h 30 ;
    "auto" : une déclaration vient de paraître (après un match : seulement si elle vient de la salle de presse) ; "" : rien.
    Une session finie sans aucun tweet (faux départ) n'empêche pas d'en lancer une autre ; une session qui a tweeté bloque le
    reste de la journée (heure de Madrid) : une seule conférence par jour. Seuls comptent les tweets du direct lui-même
    (propres). Une session pas finie bloque tant que GitHub ne confirme pas que son workflow est arrêté (run annulé ou
    planté : plus rien ne bloque ; gh illisible : on attend, un 2e direct lancé derrière le 1er republierait ses réponses).
    Match européen à l'extérieur : la conférence a lieu au stade la veille au soir (UEFA), pas après l'entraînement de
    Valdebebas : heure tirée du coup d'envoi (conferences_europe)."""
    from calendrier import URL, conferences, direct_actif
    from commun import lire_page
    from threads import heure_madrid
    utc = utc or maintenant()
    s = session_recente(utc)
    actif = direct_actif("conference_direct.yml", inconnu=None)
    if (s and propres(s)) or actif or (s and not s.get("fini") and actif is None):
        return ""
    fin = debut_apres_match(utc)
    if fin:  # après-match : lancé 15 min après la fin du match (2 h 30 après le coup d'envoi sans fin vue), il attend la conférence ;
        return f"auto {fin.isoformat()}"  # avant la règle du jour : 28 nov., une session du matin a bloqué l'après-match
    jour = heure_madrid(utc).date()
    if any(propres(x) and heure_madrid(datetime.fromisoformat(x["debut"])).date() == jour for x in lire_etat()):
        return ""
    try:
        prevues = conferences(page if page is not None else lire_page(URL), utc)
    except OSError as err:  # calendrier illisible : on garde la détection par les déclarations
        print(f"  ! calendrier du club illisible ({err})")
        prevues = []
    proches = sorted(h for h in prevues + conferences_europe() if utc < h <= utc + AVANCE)
    if proches:
        # toujours lancé avant l'entraînement : le calendrier le retire dès qu'il commence, attendre l'heure annoncée ferait
        # perdre la conférence ; l'heure donnée par le direct d'AS, si elle existe, cale seulement l'attente (heure + 2 h 30)
        return f"auto {(heure_annoncee_as(utc) or proches[0]).isoformat()}"
    salle = apres_match(utc)
    if not salle and conference_recente(utc):
        return ""
    vus = {lien for x in lire_etat() for lien in x.get("vus", [])}  # article republié avec une date fraîche (AS, 23 nov.)
    if any(d[2] not in vus and (not salle or en_salle_de_presse(d[2], d[3])) for j in FLUX for d in declarations(j, utc - FRAIS)):
        return "auto"
    return ""


PROMPT = """Tu écris en direct, pour le compte X « المدريديستا علاء » (supporters arabes du Real Madrid), un tweet sur une déclaration
de {nom} en conférence de presse, à partir de l'article ci-dessous.

Forme, en arabe :
ligne 1 : « 🎙️ مؤتمر {nom_ar} | » puis la déclaration forte que l'article met en avant, traduite fidèlement entre «».
ligne vide, puis la question du journaliste traduite exactement, si l'article la donne (sinon une phrase de contexte tirée de
l'article : le match, le sujet ; une question absente de l'article n'est jamais inventée).
ligne vide, puis la réponse complète de {nom} à cette question, traduite exactement entre «», sans la résumer ni la couper.
ligne vide, puis : #{hashtag} #ريال_مدريد
Pas de source, pas de média cité, pas de lien, aucun autre émoji, aucun fait absent de l'article. Pas de limite de longueur (tweet long).

Déjà publiés pendant cette conférence :
{deja}

Si l'article ne rapporte pas une déclaration de {nom} faite aujourd'hui en conférence de presse (en salle de presse : une
interview télé au bord du terrain ou en zone mixte, Movistar, DAZN, Real Madrid TV, n'en est pas une), réponds seulement HORS.
Si la déclaration mise en avant est la même qu'un tweet déjà publié, réponds seulement DOUBLON.
Sinon, réponds UNIQUEMENT avec le texte du tweet.

ARTICLE
Titre : {titre}
{texte}
"""


PROMPT_DIRECT = """Tu écris en direct, pour le compte X « المدريديستا علاء » (supporters arabes du Real Madrid), un tweet sur une
réponse donnée en conférence de presse du Real Madrid, d'après le direct écrit (AS ou Marca) ci-dessous.

Forme, en arabe :
ligne 1 : « 🎙️ مؤتمر <nom de l'orateur en arabe> | » puis la phrase la plus forte de la réponse, traduite fidèlement entre «».
ligne vide, puis la question du journaliste traduite exactement ; si le direct ne donne qu'un thème (« Thème : … »), une
courte ligne de contexte sur ce thème (عن إصابة ميندي...), jamais une question inventée.
ligne vide, puis la réponse complète traduite exactement entre «», sans la résumer ni la couper (les indications entre
parenthèses, rires ou pauses, peuvent être omises).
ligne vide, puis : #<nom de l'orateur en arabe, espaces remplacés par _> #ريال_مدريد
Pas de source, pas de média cité, pas de lien, aucun autre émoji, aucun fait absent du direct. Pas de limite de longueur.
Noms arabes connus : {noms}

L'orateur se déduit du fil : le direct annonce chaque orateur (« Y hasta aquí, Courtois. ¡LLEGA THE SPECIAL ONE! » : Mourinho
parle ensuite). Dernier orateur déjà publié : {dernier} ; si le fil n'annonce pas d'autre orateur depuis, c'est encore lui
qui répond (l'annonce peut être plus ancienne que le fil). Si tu ne peux pas savoir qui parle, ou si l'entrée n'est pas une réponse de la conférence (une interview télé,
Real Madrid TV, Movistar, DAZN, une chronique ou un commentaire du journaliste n'en sont pas), réponds seulement HORS.
Ligne 1 : jamais une phrase déjà mise en avant par un tweet ci-dessous (prends une autre phrase forte de la réponse) ; si la
réponse entière y est déjà, réponds seulement DOUBLON.
Sinon, réponds UNIQUEMENT avec le texte du tweet.

DÉJÀ PUBLIÉS PENDANT CETTE CONFÉRENCE :
{deja}

FIL DU DIRECT (entrées précédentes, de la plus ancienne à la plus récente) :
{fil}

ENTRÉE À TWEETER
Question : {question}
Réponse : {reponse}
"""


def tweet_direct(entree, fil, deja=()):
    """Tweet d'une réponse du direct écrit d'AS (question et réponse traduites, orateur déduit du fil), "HORS", ou "DOUBLON"
    (réponse déjà publiée, ex. par un article de la même conférence : deja = tweets de la session)."""
    noms = ", ".join(f"{k.capitalize()} = {v['nom']}" for k, v in CONFIG.get("personnes", {}).items()
                     if isinstance(v, dict) and v.get("nom"))
    fil = "\n".join(f"- {'Q : ' + q + ' / R : ' if q else ''}{t[:300]}" for _, _, q, t in fil) or "(début du direct)"
    # fil de 8 entrées : l'annonce de l'orateur (« ¡LLEGA THE SPECIAL ONE! ») peut en sortir pendant un long passage -> HORS
    dernier = (orateurs(deja) or ["(aucun)"])[-1]
    r = appeler_claude(PROMPT_DIRECT.format(noms=noms or "(aucun)", fil=fil, question=entree[2], reponse=entree[3][:6000],
                                            deja="\n---\n".join(deja) or "(aucun)", dernier=dernier),
                       CONFIG.get("modele_redaction", "sonnet"), "low").strip()
    return "HORS" if not r or r[:10].strip() == "HORS" else "DOUBLON" if r[:10].strip() == "DOUBLON" else r


def cle_reponse(texte):
    return re.sub(r"\W+", "", texte or "").lower()[:600]


def deja_traduite(texte, sources):
    """Cette réponse (texte espagnol) est-elle déjà passée, venue d'une autre source (direct d'AS, direct du match, bloc ou
    article de Marca) ? Vrai si 80 % de la plus courte des deux se retrouve dans l'autre (Marca n'en cite souvent qu'un
    morceau). Évite un appel à Claude et le doublon qu'il laisserait passer. Une réponse très courte (« Sí. ») ne compte pas."""
    from difflib import SequenceMatcher
    a = cle_reponse(texte)
    if len(a) < 40:
        return False
    for b in (b for b in sources if len(b) >= 40):
        commun = sum(x.size for x in SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks())
        if commun / min(len(a), len(b)) >= 0.8:
            return True
    return False


def orateurs(tweets):
    """Noms arabes des orateurs, dans l'ordre, d'après la 1re ligne des tweets (« 🎙️ مؤتمر كورتوا | ... »)."""
    return list(dict.fromkeys(m[1].strip() for t in tweets if (m := re.match(r"🎙️ مؤتمر (.+?)\s*\|", t))))


SUITE = """
CET ARTICLE A ÉTÉ COMPLÉTÉ depuis les tweets déjà publiés : ne prends pas la déclaration mise en avant par le titre, mais la
première réponse de {nom} en salle de presse qui n'est dans aucun tweet déjà publié (question et réponse comme ci-dessus).
S'il n'y en a aucune, réponds seulement DOUBLON.
"""


def tweet(titre, texte, deja, suite=False):
    """Texte du tweet, ou "DOUBLON" (déclaration déjà tweetée) ou "HORS" (pas une déclaration de la conférence : interview
    télé, vieille phrase... ; elle passe alors par le passage normal). suite=True : article relu, réponse suivante."""
    nom = CONFIG.get("entraineur", "mourinho")
    nom_ar = CONFIG.get("personnes", {}).get(nom, {}).get("nom", nom)
    prompt = PROMPT.replace("\nARTICLE\n", SUITE.format(nom=nom.capitalize()) + "\nARTICLE\n") if suite else PROMPT
    r = appeler_claude(prompt.format(nom=nom.capitalize(), nom_ar=nom_ar, hashtag=nom_ar.replace(" ", "_"), titre=titre,
                                     texte=texte[:12000], deja="\n---\n".join(deja) or "(aucun)"),
                       CONFIG.get("modele_redaction", "sonnet"), "low").strip()
    return "DOUBLON" if "DOUBLON" in r[:20] else "HORS" if not r or r[:10].strip() == "HORS" else r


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
    """Pousse conference.json dans le dépôt : le passage principal y voit le direct en cours et les articles déjà tweetés."""
    ETAT.write_text(json.dumps(etat, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    pousser(ETAT, message)


def deja_publies(depuis):
    """(liens, tweets) des conférences déjà parties par le passage principal (celui qui a lancé le direct a pu publier la
    première déclaration juste avant). Tweets : ceux de la conférence du Real seuls (« 🎙️ ») ; 5 déc., le « 🗣️ » de Terzic
    (conférence de l'Athletic) a passé pour la première déclaration : fin après 15 min de silence et journée bloquée."""
    import sqlite3
    from commun import DB_PATH, restaurer_base
    from threads import ENVOYES, connexion_posts, est_conference
    restaurer_base(DB_PATH)
    con = sqlite3.connect(DB_PATH)
    try:
        connexion_posts(con)
        lignes = con.execute(f"SELECT a.lien, t.tweet FROM posts t JOIN articles a ON a.id = t.article_id WHERE {ENVOYES}"
                             " AND a.mode = 'conference' AND t.envoye >= ?", (depuis.isoformat(timespec="seconds"),)).fetchall()
    except sqlite3.OperationalError:  # base vide (premier passage) : rien de publié
        lignes = []
    con.close()
    return [l for l, _ in lignes], [tw for _, tw in lignes if est_conference(tw)]


def suivre(journal, publier=True, dormir=time.sleep, horloge=None, sauvegarder=None, heure=None):
    """Lit chaque minute le direct écrit d'AS dès qu'il est listé (une réponse tweetée par minute, orateurs successifs compris),
    et, tant qu'il n'a rien tweeté, le flux de `journal` ("auto" : Marca et AS jusqu'à la première déclaration, puis ce
    journal seul), et tweete chaque nouvelle déclaration. heure (UTC) : entraînement annoncé avec conférence (surveillance dès
    le lancement, la conférence peut le précéder). Avant la première déclaration : attente jusqu'à 2 h 30 après
    l'entraînement (30 min pour un direct lancé sur un article) ; ensuite, jusqu'à 15 min sans déclaration (90 min au plus
    après la première), puis le tweet de fin. session["alerte"] : direct écrit d'AS qui avance sans déclaration reconnue."""
    import threads
    from generer_site import texte_complet
    horloge = horloge or maintenant
    # heure = fin d'un match (après-match) : 1 h 30 ; heure = entraînement (avant-match) : 2 h 30 ; lancé sur un article : 30 min
    attente = (ATTENTE_APRES if apres_match(heure) else ATTENTE) if heure else ATTENTE_DETECTION
    if publier:  # base et conference.json à jour après l'attente (le passage principal a pu publier entre-temps)
        subprocess.run(["git", "pull", "-q", "--rebase", "--autostash"], capture_output=True, timeout=60, cwd=BASE)
    etat = lire_etat()
    enregistrer = lambda message: (sauvegarder or (sauver if publier else (lambda e, m: None)))(etat, message)
    debut = horloge()
    limite = max((heure or debut) + attente, debut + ATTENTE_DETECTION)  # fin de l'attente de la première déclaration
    liens, tweets = deja_publies(debut - FRAIS)
    suivi = None if journal == "auto" else journal
    # liens : tweetés ou doublons (le passage principal les écarte) ; vus : tous ceux déjà lus, HORS compris
    # sessions précédentes de la même conférence (relance à la main, 2e direct lancé derrière le 1er) : leurs tweets, liens
    # publiés et réponses déjà passées servent aux doublons (deja_publies ne lit que la base du passage principal) ; pas leurs
    # « vus » : un article jugé HORS par un faux départ peut donner la conférence ensuite (AS, 2 déc. : 9 réponses)
    avant = [x for x in etat if timedelta(0) <= debut - datetime.fromisoformat(x["debut"]) < MEME_CONFERENCE]
    herites = list(dict.fromkeys(list(tweets) + [tw for x in avant for tw in propres(x)]))
    liens = list(dict.fromkeys(liens + [l for x in avant for l in x.get("liens", [])]))
    session = {"journal": suivi, "debut": debut.isoformat(timespec="seconds"), "liens": liens, "vus": list(liens),
               "tweets": herites, "herites": len(herites), "fini": False,  # tweets : hérités seuls au départ
               "sources": [k for x in avant for k in x.get("sources", [])]}
    etat.append(session)
    enregistrer(f"Conférence en direct : suivie sur {suivi}" if suivi else "Conférence en direct : attente de la conférence")
    # tweets hérités : la conférence a commencé seulement pour un direct lancé sur un article ; avec une heure (calendrier,
    # fin du match), ils servent aux doublons sans lancer les 15 min de silence (5 déc. : Terzic, 6 déc. : récapitulatif)
    premiere = derniere = debut if suivi or (tweets and not heure) else None
    lecture_as, a_rattraper, fin_as = None, False, False  # dernière lecture d'AS ; entrées encore à traiter ; fin annoncée
    apres, fin_marca = apres_match(debut), False  # après-match : fin du direct quand l'article de Marca est rattrapé

    def poster(titre, texte, images=()):
        """Tweet immédiat, avec sa photo s'il en a une ; il part sans elle si elle est refusée."""
        print(f"{horloge():%H:%M:%S} >> {titre[:40]}{'' if publier else ' (à blanc)'}{' + photo' if images else ''}")
        if not publier:
            return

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
        threads.publier_x("conference", texte, images[:1], par_typefully, relais=session.setdefault("relais", []))

    def suite(r, corps):
        """Réponse suivante d'un article relu, ou HORS (rien de nouveau : le texte actuel ne sera plus soumis à Claude)."""
        texte = tweet(r["titre"], corps, session["tweets"], suite=True)
        if texte in ("HORS", "DOUBLON"):  # DOUBLON compté comme HORS : il ne prolonge pas le direct
            r["long"] = len(corps)
            return "HORS"
        return texte

    try:
        while True:
            instant = horloge()
            if premiere is None and instant >= limite:
                print("Pas de déclaration : fin de l'attente")
                break
            if premiere is not None and (instant - derniere >= SILENCE or instant - premiere >= DUREE_MAX):
                break
            if fin_as and not a_rattraper:  # AS a annoncé la fin et toutes ses réponses sont traitées : pas 15 min de silence
                print(f"{instant:%H:%M:%S} fin de la conférence annoncée par AS : fin du direct")
                break
            # après-match : l'article de la conférence lié depuis le direct de Marca (conférence finie) et toutes ses réponses
            # rattrapées : le direct s'arrête sans attendre 15 min de silence, le récapitulatif part aussitôt
            if fin_marca and not a_rattraper:
                print(f"{instant:%H:%M:%S} conférence publiée en entier par Marca et rattrapée : fin du direct")
                break
            h = instant.strftime("%H:%M:%S")
            try:
                nouvelles = []
                try:  # direct écrit d'AS : une réponse par minute (rattrapage compris)
                    # conférence pas commencée : lecture toutes les 5 min (LECTURE_ATTENTE), puis chaque minute ; chaque minute aussi
                    # tant que la lecture précédente a laissé des entrées à traiter (« ¡SALE COURTOIS! », HORS, avant la 1re réponse)
                    lire_as = (premiere is not None or a_rattraper or lecture_as is None
                               or instant - lecture_as >= LECTURE_ATTENTE)
                    if lire_as:
                        lecture_as, a_rattraper = instant, False  # recalculé par les lectures ci-dessous
                    if lire_as and not session.get("direct_as"):
                        session["direct_as"] = trouver_direct_as(instant, session["vus"])
                    if lire_as and session["direct_as"]:
                        entrees = lire_direct(session["direct_as"])
                        # entrées de la séance (commentaires compris) : un direct qui avance sans réponse reconnue donne l'alerte
                        session["entrees"] = max(session.get("entrees", 0), sum(e[1] >= debut - FRAIS for e in entrees))
                        reponses = [e for e in entrees if e[2] and e[1] >= debut - FRAIS and e[0] not in session["vus"]
                                    and not FIN_AS.search(f"{e[2]} {e[3]}")]  # « ¡FINALIZA LA RUEDA DE PRENSA! » : pas une réponse
                        a_rattraper = len(reponses) > 1
                        fin_as = any(e[1] >= debut - FRAIS and FIN_AS.search(f"{e[2]} {e[3]}") for e in entrees)
                        nouvelles = [(e[1], e[2], e[0], e[3], "AS", lambda e=e: tweet_direct(e, [x for x in entrees if x[1] < e[1]][-8:],
                                                                                              session["tweets"]), "direct écrit d'AS")
                                     for e in reponses[:1]]
                except (OSError, ValueError, subprocess.SubprocessError) as err:  # les articles restent lus
                    print(f"{h} ! direct écrit d'AS illisible ({err!r})")
                # après-match : la conférence passe dans les directs du match de Marca et d'AS (2 déc.), au même rythme que le direct
                # écrit d'AS (toutes les 5 min avant la première déclaration) ; une entrée par minute, rattrapage compris
                if apres and lire_as:
                    try:
                        session["directs_match"] = session.get("directs_match") or directs_match(instant)
                        restantes = [x for x in entrees_conference_match(session["directs_match"], debut - FRAIS)
                                     if x[1][0] not in session["vus"]]
                        a_rattraper = a_rattraper or len(restantes) > 1
                        nouvelles += [(e[1], e[2] or e[3][:80], e[0], e[3], j, lambda e=e, fil=fil: tweet_direct(e, fil, session["tweets"]), f"direct du match ({j})")
                                      for j, e, fil in restantes[:1]]
                    except (OSError, ValueError, subprocess.SubprocessError) as err:
                        print(f"{h} ! directs du match illisibles ({err!r})")
                    # conférence déjà publiée d'un bloc par Marca (direct arrivé en retard, 6 déc.) : rattrapée une réponse par minute ;
                    # l'orateur est donné par le fil (sans lui, Claude répond HORS)
                    fil_marca = [("", None, "", f"Rueda de prensa de {CONFIG.get('entraineur', 'mourinho').capitalize()} tras el partido")]
                    try:
                        bloc, finie = reponses_bloc_marca(instant)
                        restantes = [e for e in bloc if e[1] >= debut - FRAIS and e[0] not in session["vus"]]
                        a_rattraper = a_rattraper or len(restantes) > 1
                        fin_marca = finie and len(restantes) <= 1
                        nouvelles += [(e[1], e[2][:80], e[0], e[3], "Marca", lambda e=e: tweet_direct(e, fil_marca, session["tweets"]), "conférence entière de Marca")
                                      for e in restantes[:1]]
                    except (OSError, ValueError, subprocess.SubprocessError) as err:
                        print(f"{h} ! conférence de Marca illisible ({err!r})")
                # articles de Marca et d'AS, aussi en repli tant que le direct écrit n'a rien tweeté (27 nov. : seule la page d'AS
                # était lue, son format avait changé, l'article de Marca de 10 h 31 n'a pas été vu)
                if not session.get("direct_ok"):
                    journaux = [session["journal"]] if session["journal"] else list(FLUX)
                    nouvelles += [d + (None, f"article ({d[4]})") for d in sorted(d + (j,) for j in journaux for d in declarations(j, debut - FRAIS)
                                                              if d[2] not in session["vus"])]
                    # article complété au fil de la conférence (AS après le PSV, 24 nov.) : relu chaque minute tant qu'il grandit,
                    # 15 min au plus sans changement (coût Bright Data quand la page est refusée)
                    for lien, r in session.get("relus", {}).items():
                        page = {"lien": lien, "texte_flux": "", "type": "conference"}
                        if (session["journal"] in (None, r["journal"]) and instant - datetime.fromisoformat(r["vu"]) < SILENCE
                                and len(corps := texte_complet(page)) > r["long"]):
                            r["vu"] = instant.isoformat(timespec="seconds")
                            r["image"] = page.get("image") or r.get("image", "")
                            nouvelles.append((instant, r["titre"], lien, "", r["journal"], lambda r=r, corps=corps: suite(r, corps), f"article relu ({r['journal']})"))
                if not nouvelles:  # signe de vie dans le journal du workflow
                    print(f"{h} en attente de la conférence (jusqu'à {limite:%H:%M} UTC)" if premiere is None else
                          f"{h} aucune nouvelle déclaration ({session['journal']}), fin dans "
                          f"{(SILENCE - (instant - derniere)).seconds // 60} min sans déclaration")
                for quand, titre, lien, resume, j, rediger, origine in nouvelles:
                    if session["journal"] and j != session["journal"] and not rediger:
                        continue  # journal choisi plus tôt dans cette même lecture (le direct écrit d'AS passe toujours)
                    session["vus"].append(lien)  # noté avant l'envoi : retenté une fois seulement (essais), jamais en boucle
                    try:
                        it = {"lien": lien, "texte_flux": resume, "type": "conference"}
                        if not rediger:
                            corps = texte_complet(it)
                            session.setdefault("relus", {})[lien] = {"titre": titre, "journal": j, "long": len(corps),
                                                                     "vu": instant.isoformat(timespec="seconds"), "image": it.get("image", "")}
                        # réponse d'un direct (resume = son texte espagnol) déjà passée par une autre source : sans Claude
                        if rediger and deja_traduite(resume, session.get("sources", [])):
                            texte = "DOUBLON"
                        else:
                            texte = rediger() if rediger else tweet(titre, corps, session["tweets"])
                        if rediger and texte != "HORS":
                            session.setdefault("sources", []).append(cle_reponse(resume))
                        if texte == "HORS":
                            print(f"{h} hors conférence, laissé au passage normal : {titre[:80]}")
                            continue
                        session["liens"].append(lien)
                        derniere = horloge()
                        if texte == "DOUBLON":
                            print(f"{h} doublon écarté : {titre[:80]}")
                            continue
                        if not session["journal"]:
                            session["journal"] = j
                            print(f"{h} conférence commencée : suivie sur {j}")
                        premiere = premiere or derniere
                        # photo : celles de la séance dans le direct écrit d'AS, une différente par tweet ; sinon celle de l'article, gardée
                        # aussi pour ses relectures (2 déc. : 10 tweets de l'article d'AS relu, tous sans photo)
                        image = it.get("image") or session.get("relus", {}).get(lien, {}).get("image", "")
                        photos = (photos_direct(PAGES.get(session["direct_as"], ""), debut - FRAIS)
                                  if re.fullmatch(r"[0-9a-f]{32}", lien) else [image] if image else [])
                        if not session["tweets"] and not session.get("annonce"):  # tweet de début (demande du 1er déc.)
                            session["annonce"] = True
                            poster("بداية المؤتمر", tweet_de_fin(horloge(), mot="بداية"), photos[:1])
                        poster(f"مؤتمر {titre[:80]}", texte, photos[len(session["tweets"]) % len(photos):][:1] if photos else [])
                        session["tweets"].append(texte)
                        session.setdefault("origines", []).append(origine)  # source de chaque tweet : les sources muettes seront retirées
                        if re.fullmatch(r"[0-9a-f]{32}", lien):  # entrée du direct écrit d'AS : il fonctionne, plus besoin du repli
                            session["direct_ok"] = True
                        print(f"{h} >> tweet{'' if publier else ' (à blanc)'} :\n   " + texte.replace("\n", "\n   "))
                        enregistrer(f"Conférence en direct : {len(session['tweets'])} déclaration(s)")
                    except (OSError, ValueError, KeyError, ErreurClaude, subprocess.SubprocessError) as err:
                        # Claude ou Typefully en échec : réponse retentée à la minute suivante, puis notée ratée (avant : perdue sans trace)
                        essais = session.setdefault("essais", {})
                        essais[lien] = essais.get(lien, 0) + 1
                        if essais[lien] < 2:
                            session["vus"].remove(lien)
                        else:
                            session.setdefault("rates", []).append(f"{titre[:80]} ({err!r})"[:300])
                        print(f"{h} ! {titre[:60]} : {err!r} ({'retenté' if essais[lien] < 2 else 'raté'})")
            except (OSError, ValueError, KeyError, ErreurClaude, subprocess.SubprocessError) as err:  # lecture ou envoi raté : minute suivante
                print(f"{h} ! {err!r} : réessayé dans {INTERVALLE} s")
            dormir(RATTRAPAGE if a_rattraper else INTERVALLE)  # retard à rattraper : réponse suivante sans attendre 1 min
        # 2 déc. : le seul tweet était celui du passage principal (deja_publies), et un tweet de fin est parti sans conférence suivie
        if propres(session):  # ce direct a tweeté la conférence : on annonce sa fin
            fin = tweet_de_fin(horloge(), orateurs(session["tweets"]))
            try:
                if publier:
                    threads.publier_x("conference", fin, typefully=lambda: threads.typefully_api("drafts", {
                        "draft_title": "نهاية المؤتمر", "publish_at": "now", "platforms": {"x": {"enabled": True, "posts": [{"text": fin}]}}}), relais=session.setdefault("relais", []))
                print(f">> tweet de fin{'' if publier else ' (à blanc)'} :\n   " + fin.replace("\n", "\n   "))
            except (OSError, KeyError) as err:
                print(f"! tweet de fin impossible ({err})")
        elif session.get("entrees", 0) >= 3:  # 27 nov. : 13 entrées dans la séance, 0 tweet, et le workflow finissait en succès
            session["alerte"] = (f"! ALERTE : le direct écrit d'AS a avancé ({session['entrees']} entrées) sans aucune déclaration "
                                 f"reconnue : format de la page changé ? {session['direct_as']}")
            print(session["alerte"])
    finally:  # run annulé (SIGTERM du workflow, Ctrl+C) ou planté : session finie quand même (2 déc. : « fini: false » restée)
        session["fini"] = True
        session["fin"] = horloge().isoformat(timespec="seconds")
        enregistrer(f"Conférence en direct : fin ({len(propres(session))} déclarations)")
    print(f"Fin du direct ({session['journal'] or 'aucun journal'}) : {len(session['tweets'])} tweet(s)"
          + "".join(f"\n  {n} × {o}" for o, n in Counter(session.get("origines", [])).most_common()))
    return session


ARCHIVE = BASE / "sortie" / "conference"  # artefact « pages-conference » du workflow (14 jours)
EMPREINTES = set()


def archiver(lire):
    """Lecteur de pages qui garde chaque page lue dans ARCHIVE, une fois par contenu (la page d'un direct ne change pas
    d'une minute à l'autre pendant l'attente) : les tests rejouent ensuite de vraies pages, pas des reconstructions faites
    après coup (6 déc.)."""
    import hashlib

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
    socket.setdefaulttimeout(30)  # feedparser n'a pas de délai : un flux muet bloquait le direct (jusqu'à 6 h) ou le passage
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))  # run annulé ou hors délai : le finally de suivre finit la session
    if sys.argv[1:2] == ["--a-lancer"]:
        import contextlib
        with contextlib.redirect_stdout(sys.stderr):  # seule la réponse va sur la sortie : le workflow la lit
            reponse = a_lancer()
        print(reponse)
    elif sys.argv[1:2] == ["--suivre"]:  # --suivre auto|Marca|AS [--heure <UTC>] [--a-blanc]
        a = sys.argv
        h = a[a.index("--heure") + 1] if "--heure" in a and a[a.index("--heure") + 1:] else ""
        import commun
        import generer_site  # importé par nom : texte_complet lit les articles avec sa propre référence
        commun.lire_page, commun.lire_page_secours = archiver(commun.lire_page), archiver(commun.lire_page_secours)
        generer_site.lire_page_secours = commun.lire_page_secours
        s = suivre(a[2], publier="--a-blanc" not in a, heure=datetime.fromisoformat(h) if h else None)
        # direct lancé à une heure (calendrier, fin du match) sans rien publier : conférence manquée (5 déc. : run vert)
        manquee = bool(h) and not propres(s) and "--a-blanc" not in a
        if s.get("alerte") or s.get("rates") or manquee:  # format d'AS changé, réponses ratées deux fois, conférence manquée
            print("\n".join(["! Réponses ratées :", *s["rates"]]) if s.get("rates") else "")
            print("! ALERTE : direct fini sans aucune déclaration publiée (conférence annulée, ou sources muettes ?)" if manquee else "")
            sys.exit(1)  # workflow en rouge : GitHub prévient le propriétaire du dépôt
