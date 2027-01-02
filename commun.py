"""Fonctions communes : collecte RSS, déduplication, base des articles déjà vus, appel à Claude (abonnement,
via Claude Code en mode `claude -p`), copie texte de la base et sauvegarde dans le dépôt, identité du site (nom, rubriques, pays).
Utilisé par generer_site.py, couvertures.py, threads.py et connaissance.py."""
import atexit
import calendar
import html
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import traceback
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from pathlib import Path

try:
    import feedparser
except ImportError:
    sys.exit("Module manquant. Lance : pip install feedparser")

BASE = Path(__file__).resolve().parent
CONFIG = json.loads((BASE / "config.json").read_text(encoding="utf-8"))
DB_PATH = BASE / "articles.db"
DUMP = BASE / "articles.sql"  # copie texte de articles.db, versionnée dans git : un passage n'y ajoute que ses lignes
SECRETS = BASE / "secrets.json"  # token et chat sur le PC, hors git ; sur GitHub : variables d'environnement
OUT = BASE / "sortie"
OUT.mkdir(exist_ok=True)
GABARITS = BASE / "gabarits"  # CSS et JS du site et des couvertures

# identité du site, partagée par les pages (generer_site) et les couvertures
NOM_SITE = "المدريديستا علاء"

SECTIONS = {"actus": "أخبار", "tactique": "تحليلات تكتيكية", "mercato": "سوق الانتقالات", "club": "النادي والأعمال", "debats": "نقاشات"}
PAYS = {
    "es": "الصحافة الإسبانية", "gb": "الصحافة الإنجليزية", "fr": "الصحافة الفرنسية", "us": "الصحافة الأمريكية",
    "de": "الصحافة الألمانية", "it": "الصحافة الإيطالية", "pt": "الصحافة البرتغالية", "nl": "الصحافة الهولندية",
    "be": "الصحافة البلجيكية", "br": "الصحافة البرازيلية", "uy": "الصحافة الأوروغويانية", "tr": "الصحافة التركية",
    "ma": "الصحافة المغربية", "ci": "الصحافة الإيفوارية",
}


NOUVELLE_SQL = "(section = 'actus' OR mode = 'info')"  # même règle qu'est_nouvelle, pour une requête sur articles


def est_nouvelle(article):
    """Nouvelle (part tout de suite, hors plan des opinions) ou opinion : seule règle du projet (envoi, plan, statistiques X)."""
    return article["section"] == "actus" or article["mode"] == "info"


def maintenant():
    """Heure UTC, comme le « now » de SQLite auquel les dates de la base sont comparées (sur un PC, l'heure locale
    décalait de plusieurs heures les fenêtres « dernières 24 h »)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def heure_madrid(utc):
    """Heure de Madrid depuis l'heure UTC (sans tzdata, absent de Python sous Windows) : heure d'été européenne du dernier
    dimanche de mars au dernier dimanche d'octobre, à 1 h UTC."""
    def dernier_dimanche(mois):
        d = datetime(utc.year, mois, 31, 1)
        return d - timedelta(days=(d.weekday() + 1) % 7)
    return utc + timedelta(hours=2 if dernier_dimanche(3) <= utc < dernier_dimanche(10) else 1)


def heure_montreal(utc):
    """Heure de Montréal depuis l'heure UTC (sans tzdata) : heure d'été du 2e dimanche de mars (2 h locale, 7 h UTC) au
    1er dimanche de novembre (2 h locale, 6 h UTC). Le quota Typefully est remis à zéro le 1er du mois à minuit, à Montréal."""
    def dimanche(mois, rang, h):
        d = datetime(utc.year, mois, 1, h)
        return d + timedelta(days=(6 - d.weekday()) % 7 + 7 * (rang - 1))
    return utc - timedelta(hours=4 if dimanche(3, 2, 7) <= utc < dimanche(11, 1, 6) else 5)


def reglage(cle):
    local = json.loads(SECRETS.read_text(encoding="utf-8")) if SECRETS.exists() else {}
    return os.environ.get(cle.upper()) or local.get(cle) or CONFIG.get(cle)


def e(t):
    return html.escape(t or "")


TIRAGE = re.compile(r"\bsorteo|\bdraw\b|tirage au sort|\bcruces\b")  # tirage au sort (texte passé par plat)


def milliers(n):
    """Nombre à lire, dans la régie comme dans l'issue du lundi : 2 171, 34.5."""
    return f"{n:,.10g}".replace(",", "\u202f")


def plat(texte):
    """Minuscules ASCII sans accents (« José » -> « jose ») ; les lettres non latines disparaissent."""
    return unicodedata.normalize("NFKD", texte or "").encode("ascii", "ignore").decode().lower()


# ---------- base de données (articles déjà traités) ----------
def db(chemin=DB_PATH):
    con = sqlite3.connect(chemin)
    con.execute("CREATE TABLE IF NOT EXISTS vus (cle TEXT PRIMARY KEY, titre TEXT, date TEXT)")
    return con


def deja_vu(con, cle):
    return con.execute("SELECT 1 FROM vus WHERE cle=?", (cle,)).fetchone() is not None


def marquer_vus(items, chemin=DB_PATH):
    con = db(chemin)
    now = maintenant().isoformat(timespec="seconds")
    for it in items:
        con.execute("INSERT OR IGNORE INTO vus VALUES (?,?,?)", (it["cle"], it["titre"], now))
    con.commit()
    con.close()


def restaurer_base(chemin, dump=DUMP):
    """Reconstruit la base depuis sa copie texte quand celle-ci est plus récente (sur GitHub, ou après un git pull)."""
    if not dump.exists() or (chemin.exists() and chemin.stat().st_mtime >= dump.stat().st_mtime):
        return False
    tmp = chemin.with_suffix(".tmp")  # la base en place n'est remplacée qu'une fois la copie relue en entier
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    con.executescript(dump.read_text(encoding="utf-8"))
    con.close()
    tmp.replace(chemin)
    return True


def sauvegarder_base(chemin, dump=DUMP):
    """Écrit la copie texte de la base (à faire avant le commit) ; rien si la base n'existe pas, pour ne pas écraser la copie."""
    if not chemin.exists():
        return False
    con = sqlite3.connect(chemin)
    dump.write_text("\n".join(con.iterdump()) + "\n", encoding="utf-8", newline="\n")  # même fichier sous Windows et Linux
    con.close()
    return True


def pousser(message, *fichiers, prioritaire=False, essais=3):
    """Enregistre ces fichiers dans le dépôt ; False si c'est impossible. Seul endroit qui le fasse : les directs l'appellent, les
    workflows passent par « python commun.py --pousser ». Plusieurs essais : un autre envoi passé devant (14 déc.) ou GitHub injoignable
    3 secondes (18 déc.) a fait perdre l'état d'un passage, et le suivant republie alors ce qu'il avait publié. prioritaire : en cas de
    conflit, cette version l'emporte."""
    def git(*args):
        r = subprocess.run(["git", *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, cwd=BASE)
        if r.returncode:
            raise OSError(f"git {args[0]} : {r.stderr.strip()}")
        return r.stdout
    try:
        git("add", *fichiers)
        if git("diff", "--cached", "--name-only"):
            git("commit", "-q", "-m", message)
        for i in range(essais):
            time.sleep(5 * i)
            try:
                git("pull", "-q", "--rebase", "--autostash", *(["-X", "theirs"] if prioritaire else []))
                git("push", "-q")
                return True
            except (OSError, subprocess.SubprocessError) as err:
                print(f"  ! essai {i + 1} sur {essais} : {err}")
                subprocess.run(["git", "rebase", "--abort"], capture_output=True, cwd=BASE)  # rebase raté : dépôt remis d'aplomb
    except (OSError, subprocess.SubprocessError) as err:
        print(f"  ! {err}")
    print(f"  ! pas enregistré dans le dépôt : {message}")
    return False


# ---------- collecte ----------
def nettoyer(texte, limite=400):
    texte = re.sub(r"<[^>]+>", " ", texte or "")
    texte = html.unescape(re.sub(r"\s+", " ", texte)).strip()
    return texte[:limite]


def normaliser_titre(t):
    return re.sub(r"[^\w\s]", "", t.lower()).strip()


def ouvrir(url, timeout=30, origine=""):
    """Réponse HTTP d'une page lue avec un User-Agent de navigateur (à utiliser dans un « with »). marca.com : avec le compte
    de l'utilisateur (secret MARCA_COOKIE, « REGMARCA=… » suffit), les chroniques réservées aux inscrits sont lues en entier
    (choix du 9 déc. : Relaño coupé après 2 paragraphes, noté sur son début). `origine` : page d'où vient la demande, envoyée
    en Referer, réduite à son site (un lien avec des accents ferait échouer la requête)."""
    morceaux = urllib.parse.urlsplit(url)
    if morceaux.scheme not in ("http", "https"):  # un lien de flux « file:// » lirait un fichier de la machine
        raise urllib.error.URLError(f"adresse refusée : {url[:60]}")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    if origine:
        req.add_header("Referer", urllib.parse.urljoin(origine, "/"))
    hote = morceaux.hostname or ""
    if os.environ.get("MARCA_COOKIE") and morceaux.scheme == "https" and (hote == "marca.com" or hote.endswith(".marca.com")):
        # non redirigé : le cookie ne suit pas une redirection vers un autre site (les articles Marca ne redirigent pas, 20 déc.)
        req.add_unredirected_header("Cookie", os.environ["MARCA_COOKIE"].strip())
    return urllib.request.urlopen(req, timeout=timeout)


MUR_MARCA = "Quieres seguir leyendo"  # chronique Marca coupée par le mur d'inscription : sans compte, ou cookie expiré


def curl(url, *options, delai=60):
    """Octets d'une adresse lue par curl (sur ce PC, Python refuse certains certificats, dont celui d'api.brightdata.com),
    sans console ouverte ; subprocess.CalledProcessError si curl échoue (-f : statut HTTP d'erreur compris), sans la commande :
    elle porte la clé Bright Data, et l'erreur finit sur le tableau de bord public ou dans le dépôt."""
    try:
        return subprocess.run(["curl", "-s", "-f", "--proto", "=http,https", "-m", str(delai), *options, url], capture_output=True,
                              check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except subprocess.CalledProcessError as err:
        raise subprocess.CalledProcessError(err.returncode, f"curl {urllib.parse.urlsplit(url).hostname}") from None


def lire_sitemap(url):
    """Sitemap Google News (site sans flux RSS, ex. realmadrid.com) -> entrées au format de feedparser."""
    ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9", "n": "http://www.google.com/schemas/sitemap-news/0.9"}
    with ouvrir(url) as r:
        racine = ET.fromstring(r.read())
    entrees = []
    for u in racine.findall("s:url", ns):
        date = u.findtext("n:news/n:publication_date", "", ns)
        entrees.append({"title": u.findtext("n:news/n:title", "", ns), "link": u.findtext("s:loc", "", ns),
                        "published_parsed": datetime.fromisoformat(date.replace("Z", "+00:00")).utctimetuple() if date else None})
    return entrees


def photos_wordpress(contenu):
    """Photos en largeur du corps d'un article (unes de journaux, en hauteur, et écussons carrés écartés)."""
    photos = []
    for img in re.findall(r"<img[^>]*>", contenu):
        a = dict(re.findall(r'\s(src|width|height)="([^"]*)"', img))
        if (re.search(r"\.(jpe?g|png|webp)$", a.get("src", ""), re.I) and a.get("width", "").isdigit() and a.get("height", "").isdigit()
                and int(a["width"]) >= 600 and int(a["width"]) > int(a["height"])):
            photos.append(html.unescape(a["src"]))
    return photos


def lire_wordpress(url):
    """API REST WordPress (site au flux RSS coupé, ex. La Galerna) -> entrées au format de feedparser."""
    with ouvrir(url) as r:
        posts = json.load(r)
    return [{"title": p["title"]["rendered"], "link": p["link"],
             "published_parsed": time.strptime(p["date_gmt"], "%Y-%m-%dT%H:%M:%S"),  # date_gmt : en UTC, comme feedparser
             "summary": p.get("excerpt", {}).get("rendered", ""),
             "media_content": [{"url": u} for u in photos_wordpress(p.get("content", {}).get("rendered", ""))],
             "content": [{"value": p.get("content", {}).get("rendered", "")}]} for p in posts]


def liens_page(page, filtre, jours=2):
    """Liens d'articles d'une page de rubrique de realmadrid.com : rubriques voulues, date du lien (…-19-11-2026) récente."""
    liens, limite = [], datetime.now(timezone.utc).date().toordinal() - jours
    for chemin in dict.fromkeys(re.findall(r'href="(/[a-z]{2}-[A-Z]{2}/noticias/[^"#?]+)"', page)):
        d = re.search(r"-(\d{2})-(\d{2})-(\d{4})$", chemin)
        if d and any(f in chemin for f in filtre) and datetime(int(d[3]), int(d[2]), int(d[1])).toordinal() >= limite:
            liens.append("https://www.realmadrid.com" + chemin)
    return liens


def meta_article(lien, page):
    """Entrée au format de feedparser depuis les balises d'une page d'article (og:title, datePublished, og:image)."""
    meta = lambda nom: html.unescape((re.search(rf'<meta property="og:{nom}" content="([^"]*)"', page) or [None, ""])[1])
    date = re.search(r'"datePublished":"([^"]+)"', page)
    return {"title": meta("title"), "link": lien, "summary": meta("description"),
            "media_content": [{"url": meta("image")}] if meta("image") else [],
            "published_parsed": datetime.fromisoformat(date[1].replace("Z", "+00:00")).utctimetuple() if date else None}


def lire_pages(flux):
    """Pages de rubriques du site du club : leur sitemap n'est régénéré que par à-coups (communiqué Güler vu 10 h après sa
    mise en ligne le 18 nov., Tchouaméni 35 min le 19), alors que ces pages sont à jour. Seuls les liens récents sont ouverts."""
    liens = list(dict.fromkeys(l for p in flux["pages"] for l in liens_page(lire_page(p), flux.get("filtre_lien", ["/"]))))
    return [meta_article(l, lire_page(l)) for l in liens]


def lire_page(url):
    with ouvrir(url, 20) as r:
        return r.read().decode(r.headers.get_content_charset() or "utf-8", "replace")  # ex. presse turque en windows-1254


_mois_bright = []


def bright_data(url):
    # dépasser les crédits gratuits suspend le compte (9 déc.) ; compteur lu une fois par processus, un match en coûte ~230
    if not _mois_bright:
        try:
            _mois_bright.append(usage_bright_data()[1])
        except Exception as err:  # noqa: BLE001 - compteur illisible : on lit quand même (direct), sans plafond ; Bright Data puise alors dans le solde
            print(f"  ! compteur Bright Data illisible ({err})")
            _mois_bright.append(0)
    if _mois_bright[0] >= 0.9 * CONFIG.get("brightdata_quota_mois", 5000):
        raise ValueError(f"Bright Data : plafond atteint ({_mois_bright[0]} requêtes ce mois-ci), lecture refusée pour {url}")
    # une ligne par requête, avec le code qui la demande (18 déc. : 2 710 requêtes en décembre, dont une part sans trace)
    appelant = next((f"{Path(f.filename).stem}.{f.name}" for f in reversed(traceback.extract_stack()[:-1])
                     if f.name not in ("bright_data", "sofascore", "lire_page_secours", "lu")), "?")
    print(f"  [Bright Data] {appelant} : {url[:90]}", file=sys.stderr, flush=True)  # stderr : des workflows lisent stdout
    corps = json.dumps({"zone": "mcp_unlocker", "url": url, "format": "raw"})
    page = curl("https://api.brightdata.com/request", "-H", f"Authorization: Bearer {reglage('brightdata_api_token')}",
                "-H", "Content-Type: application/json", "-d", corps, delai=180)
    if not page.strip():  # page refusée par le site : Bright Data répond 200 avec un corps vide
        raise ValueError(f"Bright Data : réponse vide pour {url}")
    return page.decode("utf-8", "replace")


def usage_bright_data():
    """(requêtes d'aujourd'hui, requêtes du mois, quota) de l'offre gratuite de Bright Data, d'après son API (compteur officiel :
    il compte tous les workflows et les requêtes faites hors du projet). Les 5 000 requêtes par mois (config.json
    « brightdata_quota_mois ») sont un pot commun au compte : toutes les zones Web Unlocker et SERP comptent, pas seulement
    mcp_unlocker. Au-delà, le solde passe en négatif et le compte est suspendu (9 déc.) : bright_data s'arrête à 90 %.
    Le Web Scraper API puise aussi dans ce pot sans apparaître ici : ne pas le réutiliser."""
    requetes = lambda p: (p or {}).get("reqs_unblocker", 0) + (p or {}).get("reqs_serp", 0)
    entete = ("-H", f"Authorization: Bearer {reglage('brightdata_api_token')}")
    jour = mois = 0
    for z in json.loads(curl("https://api.brightdata.com/zone/get_active_zones", *entete)):
        if z.get("type") not in ("unblocker", "serp"):
            continue
        cout = next(iter(json.loads(curl(f"https://api.brightdata.com/zone/cost?zone={z['name']}", *entete)).values()))
        jour += requetes(cout.get("back_d0"))  # aujourd'hui
        mois += requetes(cout.get("back_m0"))  # mois en cours
    return jour, mois, CONFIG.get("brightdata_quota_mois", 5000)


REFUS = (401, 403, 429)  # le site refuse la lecture (325 refus en 4 jours, fin nov. : tous des 403) ; 404, 500, délai : pas de relecture
_quota_bright = []


def quota_bright_ok():
    """Projection du mois sous le seuil de relecture (config.json « brightdata_seuil_relecture », 80 % par défaut) du quota
    Bright Data (compteur officiel, lu une fois par processus) ; vrai s'il est illisible."""
    if not _quota_bright:
        try:
            _, mois, quota = usage_bright_data()
            now = datetime.now(timezone.utc)
            seuil = CONFIG.get("brightdata_seuil_relecture", 0.8)
            _quota_bright.append(mois / now.day * calendar.monthrange(now.year, now.month)[1] < seuil * quota)
        except Exception as err:  # noqa: BLE001 - compteur illisible : la relecture reste permise, la régie le signale
            print(f"  ! quota Bright Data illisible ({err}) : relectures permises")
            _quota_bright.append(True)
    return _quota_bright[0]


def lire_page_secours(url, une_fois=False, si_quota=False):
    """Page lue simplement (gratuit) ; refusée par le site (REFUS), relue par Bright Data (payant), seule règle du projet.
    `une_fois` (pages d'articles, redemandées à chaque passage tant qu'elles sont refusées : 69 essais pour un article de
    L'Équipe fin nov.) : une seule relecture par lien, notée dans la table relus_bright, et seulement si le quota du mois le
    permet ; sinon l'erreur d'origine remonte. `si_quota` (directs du match pour les déclarations des joueurs, 18 déc.) :
    à chaque refus, seulement si le quota du mois le permet. Sans l'un ni l'autre (direct de conférence) : toujours.
    Bright Data en échec : ValueError (réponse vide) ou subprocess.CalledProcessError."""
    try:
        return lire_page(url)
    except urllib.error.HTTPError as err:
        if err.code not in REFUS or (si_quota and not quota_bright_ok()):
            raise
        if not une_fois:
            return bright_data(url)
        con = sqlite3.connect(DB_PATH, timeout=30)  # appelée depuis plusieurs fils (generer_site.traiter_lot)
        try:
            con.execute("CREATE TABLE IF NOT EXISTS relus_bright (lien TEXT PRIMARY KEY, date TEXT, ok INTEGER)")
            if con.execute("SELECT 1 FROM relus_bright WHERE lien = ?", (url,)).fetchone() or not quota_bright_ok():
                raise
            con.execute("INSERT INTO relus_bright VALUES (?, ?, 0)", (url, maintenant().isoformat(timespec="seconds")))
            con.execute("DELETE FROM relus_bright WHERE date < ?", ((maintenant() - timedelta(days=7)).isoformat(timespec="seconds"),))
            con.commit()
            page = bright_data(url)
            con.execute("UPDATE relus_bright SET ok = 1 WHERE lien = ?", (url,))
            con.commit()
            print(f"  page refusée ({err.code}), relue par Bright Data : {url[:70]}")
            return page
        finally:
            con.close()


JOURNALISTES = {nom: int(n) for n, noms in CONFIG.get("journalistes", {}).items() if n.isdigit() for nom in noms}  # {nom: niveau}
# graphies arabes fixées hors effectif du Real (onze.NOMS_EFFECTIF), pour les consignes : y inscrire un nom dont la graphie varie
NOMS_AR = "، ".join(f"{nom.split(' - ')[0]} = {ar}" for nom, ar in CONFIG.get("noms_ar", {}).items())
NIVEAU_1 = [nom for nom, niveau in JOURNALISTES.items() if niveau == 1]
# seule définition du doublon : tri et rédaction (generer_site), contrôle avant envoi (threads)
DOUBLON = ("Un doublon redonne le même fait ou les mêmes propos. Sur un transfert ou un contrat, qui l'annonce fait partie de la nouvelle : "
           f"l'annonce d'un journaliste de niveau 1 ({', '.join(NIVEAU_1)}) n'est un doublon que de sa propre annonce, au même stade "
           "du dossier, quel que soit le média qui la reprend.")
# seule définition des stades d'un transfert ou d'un contrat, du moins au plus solide : {stade: définition}, pour le tri
# (generer_site) ; plus affiché dans les tweets (29 déc. : du bruit). 28 déc. : « accord ou opération avancée » mettait « 🟢 اتفاق » sur des dossiers non conclus
STADES = {
    "pronostic": "quelqu'un prédit ou parie, sans rien révéler",
    "intérêt": "un club suit un joueur, se renseigne ou prend un simple contact, un joueur connaît cet intérêt",
    "négociation": "offre faite, discussions engagées sur un transfert ou un contrat, même tout près d'aboutir",
    "accord": "accord déjà trouvé entre les parties, décision prise",
}
# shortcut: reconnus au nom de famille (« Di Marzio, periodista… ») ; un homonyme passe aussi, le tri le juge
CITE_JOURNALISTE = re.compile("|".join(re.escape(nom.split(" ", 1)[1]) for nom in JOURNALISTES) or r"(?!)")


def flux_journalistes():
    """Une recherche Bing News par journaliste de config.json : l'inscrire dans la liste suffit à le suivre, où qu'il s'exprime
    (Moretto chez DAZN, sans flux, 26 déc.). Seuls les articles qui nomment un journaliste de la liste entrent (garde) ; les flux directs passent avant.
    Un cinquième de la liste par tranche de 5 min, un passage : dix recherches à la fois revenaient en partie vides."""
    tour = int(time.time() // 300) % 5
    return [{"nom": f"Recherche - {nom}", "recherche": True, "exclure_titre": ".", "url": "https://www.bing.com/news/search?" + urllib.parse.urlencode(
        {"q": f'"{nom}" "Real Madrid"', "format": "rss", "qft": 'sortbydate="1"', "mkt": "es-ES", "setlang": "es"})} for nom in list(JOURNALISTES)[tour::5]]


def lire_recherche(url):
    """Résultats de Bing News -> entrées au format de feedparser, avec l'adresse et le nom du média, sans les sites peu fiables."""
    entrees = []
    for e in feedparser.parse(url).entries:
        lien = urllib.parse.parse_qs(urllib.parse.urlsplit(e.get("link", "")).query).get("url", [e.get("link", "")])[0]
        hote = (urllib.parse.urlsplit(lien).hostname or "").removeprefix("www.")
        if not any(hote.startswith(nom.lower()) for nom in CONFIG.get("journalistes", {}).get("peu_fiables", [])):
            date = e.get("published_parsed")
            # shortcut: dite GMT, en fait heure de Seattle (8 h d'écart mesurées sur DAZN, 26 déc.) ; 1 h de trop l'été, à revoir si l'heure compte
            entrees.append({**e, "link": lien, "source": {"title": e.get("news_source") or hote}, "published_parsed": date and (datetime(*date[:6]) + timedelta(hours=8)).utctimetuple()})
    return entrees


def lire_telegram(url):
    """Page publique d'un canal Telegram -> entrées au format de feedparser : le message est tout le texte,
    sans les liens t.co ni la signature d'un tweet recopié (« — Fabrizio Romano (@…) Dec 25, 2026 »). Image : la photo du message,
    sinon celle du tweet cité ; pas la vignette d'une vidéo YouTube (link_preview_right_image)."""
    entrees = []
    for bloc in lire_page(url).split('data-post="')[1:]:
        texte = re.search(r'tgme_widget_message_text[^>]*>(.*?)</div>', bloc, re.S)
        date = re.search(r'<time[^>]*datetime="([^"]+)"[^>]*class="time"', bloc)
        image = re.search(r"(?:message_photo_wrap|link_preview_image)[^>]*background-image:url\('([^']+)'", bloc)
        if texte and date:
            message = re.sub(r"\s*— [^—]*\(\s*@.*$|https://t\.co/\S+", "", nettoyer(texte[1], 20000)).strip()
            entrees.append({"title": message, "summary": message, "link": "https://t.me/" + bloc.split('"', 1)[0],
                            "media_content": [{"url": html.unescape(image[1])}] if image else [],
                            "published_parsed": datetime.fromisoformat(date[1]).utctimetuple()})
    return entrees


def lire_flux(flux):
    """Entrées d'un flux (RSS, sitemap ou API WordPress), ou l'erreur rencontrée."""
    try:
        entrees = (lire_sitemap(flux["url"]) if flux.get("sitemap") else lire_wordpress(flux["url"]) if flux.get("wordpress")
                   else lire_recherche(flux["url"]) if flux.get("recherche") else lire_telegram(flux["url"]) if flux.get("telegram")
                   else feedparser.parse(flux["url"]).entries)
    except Exception as err:  # noqa: BLE001 - un flux en panne ne bloque pas les autres
        entrees = err
    if flux.get("pages"):
        try:  # pages en premier : titre, chapeau et image en plus ; le sitemap reste le repli si elles tombent
            pages = lire_pages(flux)
            vus = {e["link"] for e in pages}
            return pages + [e for e in (entrees if isinstance(entrees, list) else []) if e["link"] not in vus]
        except Exception as err:  # noqa: BLE001
            print(f"  ! {flux['nom']} : pages illisibles ({err}), sitemap seul")
    return entrees


def garde(flux, titre, resume, lien, mots):
    """Article qui parle du Real : rubriques voulues d'un site (filtre_lien), tout pour un site consacré au Real
    (que_le_real), sinon un mot-clé dans le titre ou le chapeau ; jamais un titre visé par "exclure_titre" (expression
    régulière du flux), sauf s'il nomme un journaliste fiable : ce qu'il révèle n'est pas un propos de plateau. Dans la recherche
    par journaliste, son nom complet dans le chapeau suffit (« Según informa Mario Cortegana », prêt de Pitarch raté le 26 déc.).
    Sert à la collecte et à la revue des sources."""
    cite = CITE_JOURNALISTE.search(titre) or flux.get("recherche") and any(nom in resume for nom in JOURNALISTES)
    if flux.get("exclure_titre") and re.search(flux["exclure_titre"], titre, re.I) and not cite:
        return False
    if flux.get("filtre_lien"):  # site du club : tout parle du Real, on ne garde que les rubriques voulues
        return any(f in lien for f in flux["filtre_lien"])
    return bool(flux.get("que_le_real") or any(m in (titre + " " + resume).lower() for m in mots))


def collecter(chemin=DB_PATH, age_max_heures=24):
    mots = [m.lower() for m in CONFIG["mots_cles"]]
    age_max = age_max_heures * 3600
    con = db(chemin)
    trouves, tous = [], CONFIG["flux"] + flux_journalistes()
    socket.setdefaulttimeout(30)  # feedparser n'a pas de délai : un flux muet bloquait tout le passage
    with ThreadPoolExecutor(8) as ex:  # flux lus en même temps, traités ensuite dans l'ordre de config.json
        lus = list(ex.map(lire_flux, tous))
    for flux, entrees in zip(tous, lus):
        if isinstance(entrees, Exception):
            print(f"  ! {flux['nom']} : erreur ({entrees})")
            continue
        if not entrees:
            print(f"  ! {flux['nom']} : aucun article (flux indisponible ou URL à vérifier)")
            continue
        n = 0
        for e in entrees:
            titre = nettoyer(e.get("title", ""), 300)
            lien = e.get("link", "")
            if not titre or not lien.startswith(("http://", "https://")):  # ni « javascript: » ni « file: » venus d'un flux
                continue
            pub = e.get("published_parsed") or e.get("updated_parsed")
            if pub and time.time() - calendar.timegm(pub) > age_max:  # pub est en UTC
                continue
            resume = nettoyer(e.get("summary", ""))
            if not garde(flux, titre, resume, lien, mots):
                continue
            cle = lien
            if deja_vu(con, cle):
                continue
            if flux.get("sitemap"):  # sa date est celle de la dernière retouche : liste de l'AEK (3 nov.) publiée le 19 déc. ; la page a la vraie
                try:
                    parue = meta_article(lien, lire_page(lien))["published_parsed"]
                except Exception as err:  # noqa: BLE001 - date invérifiable : repris au passage suivant
                    print(f"  ! {flux['nom']} : date de {lien} illisible ({err})")
                    continue
                if parue and time.time() - calendar.timegm(parue) > age_max:
                    continue
            source = (e.get("source") or {}).get("title") or flux["nom"]
            auteur = nettoyer(e.get("author", ""), 80) or flux.get("auteur", "")
            contenu = (e.get("content") or [{}])[0].get("value", "")
            texte_flux = nettoyer(max(e.get("summary", ""), contenu, key=len), 20000)
            # image du flux : repli quand la page de l'article refuse d'être lue (AS, HLN...)
            image = ((e.get("media_content") or e.get("media_thumbnail") or [{}])[0].get("url")
                     or next((l.get("href") for l in e.get("links", []) if str(l.get("type", "")).startswith("image")), "") or "")
            trouves.append({"cle": cle, "titre": titre, "resume": resume, "source": source, "lien": lien, "auteur": auteur,
                            "texte_flux": texte_flux, "rubriques": [t.get("term") or "" for t in e.get("tags", [])], "image": image if image.startswith(("http://", "https://")) else "",
                            "extrait": flux.get("telegram", False), "pays": flux.get("pays"), "autorise": flux.get("autorisation", False),
                            "opinion": flux.get("opinion", False), "officiel": flux.get("officiel", False),
                            "publie": datetime.fromtimestamp(calendar.timegm(pub), timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds") if pub else None})
            n += 1
        print(f"  {flux['nom']} : {n} nouveau(x)")
    con.close()
    return trouves


def dedoublonner(items, seuil=0.72):
    """Retire les titres quasi identiques dans le lot (même info, plusieurs médias) ; la source officielle l'emporte."""
    gardes, retires, uniques = [], [], {}
    for it in sorted(items, key=lambda it: not it.get("officiel")):  # tri stable : l'ordre de config.json reste sinon
        # même lien dans deux flux (AS) : pris pour son propre doublon, il était marqué comme vu et ne revenait plus une fois reporté
        uniques.setdefault(it["lien"], it)
    for it in uniques.values():
        nt = normaliser_titre(it["titre"])
        if any(SequenceMatcher(None, nt, normaliser_titre(g["titre"])).ratio() > seuil for g in gardes):
            retires.append(it)  # marqué comme vu, mais pas envoyé à Claude
        else:
            gardes.append(it)
    return gardes, retires


# ---------- Claude ----------
def detail(err):
    """Explication jointe par l'API à son refus (corps de la réponse HTTP : jeton expiré, permission, texte refusé), sinon ""."""
    return err.read().decode("utf-8", "replace")[:300] if hasattr(err, "read") else ""


class ErreurClaude(RuntimeError):
    """Claude n'a pas répondu (quota, jeton expiré, délai dépassé) : le passage continue sans rédaction."""


def appeler_claude(prompt, modele=None, effort=None, outils="", consigne="", nom=None, cache=True):
    """Réponse de Claude. outils="Read" : lecture d'une image (une du jour). consigne : instructions fixes du prompt, envoyées
    en consigne système, que Claude relit depuis son cache d'un appel à l'autre (10 fois moins cher qu'en message, mesuré le
    10 déc.) ; prompt : ce qui change à chaque appel (articles, état du match). nom : étiquette du compteur par prompt,
    par défaut le fichier et la fonction qui appellent (« conference.traduire »). cache=False : un long appel unique, que rien ne
    relira ; Claude Code met sinon tout le prompt en cache pour une heure, au double du prix d'une lecture simple."""
    exe = shutil.which("claude")
    if not exe:
        sys.exit("Claude Code introuvable. Installe-le et connecte-toi à ton compte (lance `claude` une fois).")
    # mode allégé : sans outils, plugins, MCP ni réglages, Claude Code n'ajoute que sa courte consigne de base (~50 000 sinon).
    # Consigne AJOUTÉE à la sienne (--append) et non à sa place : en remplacement, Claude Code ne la met pas en cache (mesuré
    # le 10 déc. : 3 165 tokens relus, 4 650 réécrits à chaque tri ; ajoutée : 4 428 relus, 1 556 écrits). Ses sections propres
    # à la machine (dossier, git) passent dans le message, après la partie en cache. Fichier : la consigne de la rédaction
    # approche la limite de 32 767 caractères d'une ligne de commande Windows.
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".txt", delete=False) as f:
        f.write("Tu es un rédacteur. Réponds strictement au format demandé." + (f"\n\n{consigne}" if consigne else ""))
    cmd = [exe, "-p", "--output-format", "stream-json", "--verbose", "--tools", outils, "--strict-mcp-config", "--setting-sources", "",
           "--no-session-persistence", "--append-system-prompt-file", f.name, "--exclude-dynamic-system-prompt-sections"]
    cmd += ["--model", modele] if modele else []
    cmd += ["--effort", effort] if effort else []
    try:
        r = subprocess.run(
            cmd, input=prompt, capture_output=True, text=True, encoding="utf-8",
            timeout=CONFIG.get("delai_claude_secondes", 600), env=None if cache else {**os.environ, "DISABLE_PROMPT_CACHING": "1"},
        )
    except subprocess.TimeoutExpired as err:
        raise ErreurClaude(f"pas de réponse en {err.timeout:.0f} s") from err
    finally:
        os.unlink(f.name)
    # une ligne JSON par événement : la limite du compte (avant l'appel), les messages, puis le résultat
    evts = []
    for ligne in r.stdout.splitlines():
        try:
            evts.append(json.loads(ligne))
        except ValueError:
            pass
    sortie = next((v for v in reversed(evts) if v.get("type") == "result"), None)
    noter_quota(evts, sortie)
    if r.returncode != 0:  # le texte du résultat dit la vraie cause (« limite atteinte… ») ; les compteurs du JSON, non
        raise ErreurClaude(f"code {r.returncode} : {str((sortie or {}).get('result') or (r.stderr or r.stdout).strip())[:500]}")
    if sortie is None:
        raise ErreurClaude(f"sortie illisible : {r.stdout[:200]}")
    u = sortie.get("usage", {})
    entree = u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0) + u.get("cache_read_input_tokens", 0)
    print(f"  (Claude {modele or 'défaut'} : {entree} tokens lus, {u.get('output_tokens', 0)} écrits)")
    a = APPELS.setdefault((maintenant().strftime("%Y-%m-%dT%H"), modele or "défaut"), [0, 0, 0])
    a[0], a[1], a[2] = a[0] + 1, a[1] + entree, a[2] + u.get("output_tokens", 0)
    p = PAR_PROMPT.setdefault((maintenant().strftime("%Y-%m-%d"), nom or appelant()), [0, 0, 0, 0, 0, 0.0])
    for i, v in enumerate((1, u.get("input_tokens", 0), u.get("cache_read_input_tokens", 0), u.get("cache_creation_input_tokens", 0),
                           u.get("output_tokens", 0), sortie.get("total_cost_usd", 0))):
        p[i] += v
    return sortie.get("result", "")


def noter_quota(evts, sortie):
    """Part de la limite du compte Claude déjà utilisée (tout le compte : passages et séances à la main), lue avant l'appel,
    avec le coût de l'appel : le tableau de bord en déduit la part du projet (statut.tuile_quota_claude)."""
    info = next((v.get("rate_limit_info") or {} for v in evts if v.get("type") == "rate_limit_event"), {})
    f = info.get("unifiedWindows") or {}
    cinq, sept = f.get("five_hour") or {}, f.get("seven_day") or {}
    if None not in (cinq.get("utilization"), cinq.get("resetsAt"), sept.get("utilization"), sept.get("resetsAt")):
        QUOTA.append((maintenant().isoformat(timespec="seconds"), cinq["utilization"], cinq["resetsAt"], sept["utilization"],
                      sept["resetsAt"], (sortie or {}).get("total_cost_usd", 0)))


def appelant():
    """« fichier.fonction » du premier appelant hors de ce module (appeler_json passe par ici)."""
    f = sys._getframe(1)
    while f.f_globals.get("__name__") == __name__:
        f = f.f_back
    return f"{Path(f.f_code.co_filename).stem}.{f.f_code.co_name}"


# appels à Claude de ce programme, par heure UTC et modèle : [appels, tokens lus, tokens écrits] ; écrits dans la base à la
# fin du programme (le passage principal la sauvegarde à l'étape suivante : le tableau de bord les compte). Pas d'API d'usage
# pour l'abonnement Claude : c'est le seul compteur.
APPELS = {}
# les mêmes par jour UTC et prompt : [appels, entrée hors cache, lus du cache, écrits au cache, sortie, coût au tarif API en $]
PAR_PROMPT = {}
# un par appel : (heure UTC, part de la fenêtre de 5 h utilisée, sa fin en secondes Unix, idem sur 7 jours, coût de l'appel en $)
QUOTA = []


@atexit.register
def enregistrer_appels(chemin=None):
    """Ajoute APPELS à la table appels_claude de la base (jamais bloquant : un compteur perdu ne casse rien)."""
    chemin = chemin or DB_PATH
    if not (APPELS or PAR_PROMPT or QUOTA) or not chemin.exists():
        return
    try:
        con = sqlite3.connect(chemin, timeout=30)
        con.execute("CREATE TABLE IF NOT EXISTS appels_claude (heure TEXT, modele TEXT, appels INTEGER, entree INTEGER, sortie INTEGER,"
                    " PRIMARY KEY (heure, modele))")
        for (heure, modele), (n, entree, sortie) in APPELS.items():
            con.execute("INSERT INTO appels_claude VALUES (?, ?, ?, ?, ?) ON CONFLICT (heure, modele) DO UPDATE SET"
                        " appels = appels + excluded.appels, entree = entree + excluded.entree, sortie = sortie + excluded.sortie",
                        (heure, modele, n, entree, sortie))
        con.execute("CREATE TABLE IF NOT EXISTS appels_prompts (jour TEXT, prompt TEXT, appels INTEGER, entree INTEGER, cache_lu INTEGER,"
                    " cache_ecrit INTEGER, sortie INTEGER, cout_usd REAL, PRIMARY KEY (jour, prompt))")
        for (jour, nom), v in PAR_PROMPT.items():
            con.execute("INSERT INTO appels_prompts VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (jour, prompt) DO UPDATE SET"
                        " appels = appels + excluded.appels, entree = entree + excluded.entree, cache_lu = cache_lu + excluded.cache_lu,"
                        " cache_ecrit = cache_ecrit + excluded.cache_ecrit, sortie = sortie + excluded.sortie,"
                        " cout_usd = cout_usd + excluded.cout_usd", (jour, nom, *v))
        con.execute("CREATE TABLE IF NOT EXISTS quota_claude (heure TEXT, cinq REAL, cinq_fin INTEGER, sept REAL, sept_fin INTEGER,"
                    " cout REAL)")
        con.executemany("INSERT INTO quota_claude VALUES (?, ?, ?, ?, ?, ?)", QUOTA)
        con.execute("DELETE FROM quota_claude WHERE heure < ?", ((maintenant() - timedelta(days=14)).isoformat(),))
        con.commit()
        con.close()
        APPELS.clear()
        PAR_PROMPT.clear()
        QUOTA.clear()
    except sqlite3.Error as err:
        print(f"  ! compteur des appels à Claude non enregistré ({err})")


def extraire_json(texte):
    debut, fin = texte.find("["), texte.rfind("]")
    if debut == -1 or fin == -1:
        raise ValueError("Aucun tableau JSON trouvé dans la réponse de Claude.")
    sortie = json.loads(texte[debut:fin + 1])
    if not isinstance(sortie, list):
        raise ValueError("La réponse n'est pas un tableau JSON.")
    return sortie


def appeler_json(prompt, modele=None, effort=None, appel=None, consigne="", nom=None, **options):
    """Tableau JSON demandé à Claude, avec UNE relance qui lui donne l'erreur (audit du 28 nov. : une réponse illisible
    renvoyait le lot à Claude à chaque passage). (tableau, réponse brute) ; ValueError si la relance échoue aussi.
    appel : l'appeler_claude du module appelant (les tests le remplacent là) ; consigne, nom, options (cache) : voir appeler_claude."""
    appel = appel or appeler_claude
    reponse = appel(prompt, modele, effort, "", consigne, nom, **options)  # positionnels : les doublures des tests prennent *a
    try:
        return extraire_json(reponse), reponse
    except ValueError as err:  # JSONDecodeError en est un
        print(f"  ! réponse illisible ({err}), une relance")
        reponse = appel(f"{prompt}\n\nTA RÉPONSE PRÉCÉDENTE ÉTAIT ILLISIBLE ({err}). Réponds UNIQUEMENT avec le tableau "
                        "JSON demandé, valide, sans texte avant ni après, sans bloc de code.", modele, effort, "", consigne, nom, **options)
        try:
            return extraire_json(reponse), reponse
        except ValueError as err2:
            raise ValueError(f"{err2} (après relance) ; réponse : {reponse[:300]}") from err2


if __name__ == "__main__" and sys.argv[1:2] == ["--pousser"]:  # workflows : aucun envoi suivant ne rattrapera celui-ci, donc plus d'essais
    sys.exit(not pousser(*(a for a in sys.argv[2:] if a != "--prioritaire"), prioritaire="--prioritaire" in sys.argv, essais=6))
