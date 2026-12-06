"""Threads X (déposés dans Typefully) et publications sur la Page Facebook.

Le texte vient de l'article du site (déjà un résumé commenté), le dernier tweet crédite le journaliste et le
journal avec le lien de la source (X affiche alors la carte de l'article, avec sa photo principale).
Réglages : clés dans secrets.json sur le PC (variables d'environnement sur GitHub), "max_threads" dans config.json (threads et publications au plus par passage).
"""
import base64
import io
import json
import os
import http.client
import re
import sqlite3
import unicodedata
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone

from difflib import SequenceMatcher

from commun import BASE, curl, ouvrir, CONFIG, ErreurClaude, detail, est_nouvelle, appeler_claude, appeler_json, extraire_json, lire_page, maintenant, normaliser_titre, plat, TIRAGE

LIMITE = 280
LIMITE_LONG = 25_000  # tweet long (X Premium, depuis le 22 nov. 2026) : chaque article donne un seul tweet, plus de thread
SECRETS = BASE / "secrets.json"  # token et chat sur le PC, hors git ; sur GitHub : variables d'environnement
URL = re.compile(r"https?://\S+")

# règles communes : tweet écrit avec l'article (generer_site) ou après coup (decouper)
REGLES = """Un seul tweet long (X Premium), écrit comme un texte suivi, jamais comme une suite de tweets collés :
- Début du tweet, ce qu'on lit avant « Afficher plus », écrit comme les comptes foot arabes les plus suivis, sur plusieurs lignes courtes :
  ligne 1 : UN émoji, son étiquette et « | » (liste plus bas), puis la source sans parenthèses ni « بحسب » ni guillemets, suivie de « | » (choix de l'utilisateur, 2026-12-02) : ماركا pour une information, اسم الكاتب - ماركا pour une opinion, اسم المعلّق - راديو ماركا pour un avis donné à la radio ou à la télévision ; puis une accroche de 12 mots au plus, qui se lit comme un titre : le fait lui-même, un chiffre, une courte citation «» ou une vraie question. Ex. : « 📰 خبر | ماركا | مبابي يعود إلى التدريبات الجماعية », « 🔥 نقاش | غيّيرمو راي - ماركا | هل أخطأ مورينيو مع غولر؟ ». Ne commence jamais l'accroche par « يرى الصحفي... » ni « وفقًا لـ... ».
  ligne vide, puis une ou deux phrases courtes : le détail qui donne envie de lire la suite (qui, quand, combien, pourquoi c'est important).
- Suite du tweet : des paragraphes courts (deux ou trois lignes), séparés par une ligne vide, qui s'enchaînent comme un raisonnement (لكن، في المقابل، والأهم، لهذا...) : chaque paragraphe prolonge le précédent, sans redire l'accroche ni la source. Fidèle au texte, en gardant ses citations «» telles quelles. Les guillemets «» sont réservés aux mots que le texte cite lui-même, recopiés sans changement (une coupe se marque « … ») : une paraphrase, un discours indirect ou deux passages recollés s'écrivent sans guillemets (يرى براسين أن…). Une énumération (notes des joueurs, chiffres, noms) va à la ligne, chaque élément précédé de « ▪️ ». L'avis reste attribué à son auteur, par son nom de famille ou une tournure (في نظره، يذهب أبعد من ذلك) : n'écris jamais « الكاتب » ni « الصحفي », et ne recite pas le journal. Le dernier paragraphe porte la conclusion ou la phrase la plus marquante.
- Dernière ligne du tweet : les hashtags (2 au plus, séparés par une espace), choisis d'après le sujet (choix de l'utilisateur, 2026-11-22) :
    match précis (composition, résultat, avant-match, analyse) : celui du match, les deux équipes en arabe, l'équipe qui reçoit d'abord, mots reliés par « _ » (#ريال_مدريد_سيلتا_فيغو), puis la compétition (#الليغا, #دوري_أبطال_أوروبا, #كأس_الملك, #السوبر_الإسباني), ou #الكلاسيكو contre le Barça ;
    un joueur au centre (blessure, retour, déclaration, prolongation, transfert) : son nom usuel en arabe (#مبابي, #فينيسيوس, #بيلينغهام) puis #ريال_مدريد ;
    opinion et débat (🔥 نقاش, chroniques, 🧠 قراءة hors match précis) : aucun hashtag, la ligne n'existe pas ;
    sinon : #ريال_مدريد seul.
- Étiquette de la ligne 1, selon le contenu :
  « 🚨 عاجل | » pour les événements clés de la saison (choix du 5 déc.) : tirage au sort d'une compétition du Real (adversaire connu), annonce officielle majeure (signature, départ ou prolongation d'un joueur de l'équipe première, changement d'entraîneur ou de président, sanction de plusieurs matchs), blessure grave, transfert conclu ; « ✅ رسميًا | » pour les autres annonces officielles du club ou de la fédération, moins importantes (accord, nomination, fondation, événement, communiqué mineur), jamais pour un compte rendu ; « 📝 القائمة | » tout article sur la liste des convoqués pour un match : une ligne d'accroche (le match, l'absent ou le retour notable), puis TOUS les convoqués que donne le texte, sans en omettre un, une ligne par poste commençant par « ▪️ » (▪️ الحراس: …، … puis الدفاع، الوسط، الهجوم), noms séparés par « ، », puis les absents en une ligne, jamais les chaînes qui diffusent le match ni l'heure du coup d'envoi (choix du 4 déc.) ; « 🏋️ تدريبات | » séance d'entraînement (qui revient, qui manque, ce qui a été travaillé) ; « 🏥 إصابة | » blessure, « 💪 عودة | » retour de blessure ; « 📋 التشكيلة الرسمية أمام [adversaire en arabe] » composition officielle, ligne 1 seule et sans « | » (ex. « 📋 التشكيلة الرسمية أمام ريال سوسيداد »), puis une accroche (le choix fort : un retour, un absent, une surprise) et une ou deux phrases de contexte, jamais la liste des joueurs (une image les montre à leur place) ni l'heure du coup d'envoi (choix du 4 déc.) ; « ⏱️ نهاية المباراة | » résultat ; « 🗣️ [nom] | » quand l'accroche est une déclaration «» publique autour d'un match (avant ou après, télé, zone mixte) ; « 🗣️ بعد المباراة | » déclaration d'un joueur ou de l'entraîneur du Real après un match, hors conférence de presse (zone mixte, télé : Movistar, DAZN, Real Madrid TV) : « 🗣️ بعد المباراة | [nom]: «phrase forte» », puis le contexte ; « 🗣️ [club adverse en arabe] | » déclaration de l'entraîneur ou d'un joueur de l'adversaire du Real, avant ou après le match : « 🗣️ ألافيس | [nom]: «phrase forte» », puis le contexte ; « 🎤 مقابلة | » interview accordée à un média en dehors d'un match (entretien, podcast, émission) : « 🎤 مقابلة | إل باييس | [nom]: «phrase forte» », puis le contexte ; « 🎙️ مؤتمر [nom] | » conférence de presse ; « 📊 رقم | » information bâtie sur une statistique ; sinon « 📰 خبر | » ;
  section mercato, et toute information de transfert ou de prolongation quelle que soit la section : « 🔄 ميركاتو | », et, seulement si le texte annonce un transfert ou une prolongation en cours (pas pour une analyse, un bilan ou une opération déjà conclue), juste après le détail et seul sur sa ligne, son stade d'après le texte : « 🟢 اتفاق » accord ou opération avancée, « 🟡 مفاوضات » contacts ou intérêt, « 🔴 شائعة » simple rumeur ;
  article qui regroupe les avis de plusieurs auteurs sur un même sujet (choix de l'utilisateur, 2026-12-03) : « 🗞️ ماذا تقول الصحافة؟ | » (choix du 6 déc.) puis l'accroche du sujet, puis un paragraphe par auteur commençant par « ▪️ [nom] - [média]: » ; notes des joueurs regroupées de plusieurs médias : « 📊 تقييمات اللاعبين | » puis le match, puis une ligne par joueur « ▪️ [joueur]: » suivie de ses notes avec le média de chacune ;
  section tactique : « 🧠 قراءة | » ; section club : « 🏟️ برنابيو | » (stade), « 🏛️ الإدارة | » (direction, institutions) ou « 💶 مالية النادي | » (argent) ;
  section debats et autres opinions : « 🔥 نقاش | » avec une vraie question en accroche, et le tweet finit, sur sa propre ligne avant les hashtags, par « ما رأيكم؟ 👇 ».
- Source : une seule, celle qui a révélé l'information ou porté l'avis. Si le texte dit qu'un média en cite un autre (« نقلت إي إس بي إن عن ليكيب »), ne garde que le média d'origine : ليكيب. La source est donnée une seule fois, en ligne 1 : la suite ne la redit pas (pas de « بحسب ماركا » plus bas), sauf pour une information venue d'un autre média. Jamais de chaîne « نقلًا عن... عن... » ni deux médias pour la même information. Exception : une conférence de presse (« 🎙️ مؤتمر »), la liste des convoqués (« 📝 القائمة »), toute déclaration autour d'un match (« 🗣️ », avant ou après le match), le résultat (« ⏱️ نهاية المباراة »), la composition officielle (« 📋 التشكيلة ») et les regroupements (« 🗞️ ماذا تقول الصحافة؟ », « 📊 تقييمات اللاعبين » : chaque avis ou note porte son auteur et son média dans le texte) n'ont aucune source : ligne 1 avec un seul « | », sans média cité (choix de l'utilisateur, 2026-11-23 et 2026-12-02). Une interview hors match (« 🎤 مقابلة ») garde sa source : le média qui l'a obtenue.
- Longueur : pour une information, le début du tweet et un ou deux paragraphes au plus ; pour une opinion, sans limite fixe (choix du 5 déc.) : autant de paragraphes qu'il faut pour garder tous les arguments, chiffres, exemples et citations clés de l'auteur, sans traduire phrase par phrase ni délayer ; pour une conférence de presse rapportée par Marca ou AS (le direct : un article par déclaration), seulement « 🎙️ مؤتمر [nom] | » et la déclaration forte que l'article met en avant entre «», ligne vide, la question du journaliste traduite exactement si le texte la donne (sinon une phrase de contexte : le match, le sujet), puis la réponse traduite exactement entre «», puis les hashtags ; pour la conférence complète (le récapitulatif : page du site du club, ou article marqué « Mode : conférence complète », tiré du direct de Marca ou d'AS), au moins 4 déclarations fortes et sans plafond, un paragraphe chacune : la question du journaliste traduite exactement telle que le texte la donne, puis la réponse traduite exactement entre «» ; une question que le texte ne donne pas n'est jamais inventée, et la suite d'une même réponse reste sous sa question. Conférence de presse (choix de l'utilisateur, 2026-11-23) : traduction exacte des questions et des réponses, sans les résumer ni les couper.
- Pas de lien, pas de numérotation (« 1/3 »), aucun hashtag en dehors de la dernière ligne, pas d'intertitre « ## », aucun émoji en dehors de ceux prévus ci-dessus.
- N'ajoute aucun fait ni avis absent du texte. Pas d'exagération ni de point d'exclamation."""

PROMPT = """Tu prépares des tweets X (Twitter) en arabe pour le compte « المدريديستا علاء », à partir d'articles déjà rédigés pour son site.

Pour chaque article, écris le tweet :
{regles}

Réponds UNIQUEMENT avec un tableau JSON valide, sans texte avant ni après :
[{{"id": 12, "tweet": "..."}}]

ARTICLES
{articles}
"""


def longueur(texte):
    """Longueur comptée par X : lien = 23, arabe et latin = 1, emoji et idéogrammes = 2."""
    texte = URL.sub("x" * 23, texte)
    return sum(1 if ord(c) <= 4351 or 8192 <= ord(c) <= 8205 or 8208 <= ord(c) <= 8223 or 8242 <= ord(c) <= 8247
               else 2 for c in texte)


def reglage(cle):
    local = json.loads(SECRETS.read_text(encoding="utf-8")) if SECRETS.exists() else {}
    return os.environ.get(cle.upper()) or local.get(cle) or CONFIG.get(cle)


def credit(a):
    nom = a["auteur_ar"] or a["auteur"]
    signe = f"✍️ {nom} | {a['journal']}" if nom else f"📰 {a['journal']}"
    return f"{signe}\n🔗 المصدر: {a['lien']}"


LIGNE_TAGS = re.compile(r"(#\w+\s*)+")


def tags_a_la_fin(texte):
    """Lignes faites seulement de hashtags déplacées à la fin du tweet long, sans doublon : garde-fou si Claude en laisse
    au milieu du texte (remarque de l'utilisateur, 2026-11-22)."""
    lignes = texte.split("\n")
    tags = [l.strip() for l in lignes if LIGNE_TAGS.fullmatch(l.strip())]
    if not tags:
        return texte
    corps = re.sub(r"\n{3,}", "\n\n", "\n".join(l for l in lignes if not LIGNE_TAGS.fullmatch(l.strip()))).strip()
    return corps + "\n\n" + " ".join(dict.fromkeys(" ".join(tags).split()))


def preparer(a, tweet):
    """(tweet, réponse) d'un article : le tweet long écrit par Claude, hashtags à la fin, et le crédit (avec le lien) publié
    en réponse, qui peut être retiré à l'envoi et ajouté à la main. Conférence de presse et liste : pas de source, donc pas
    de crédit (réponse None). None si le tweet est vide, n'est pas un texte ou est trop long pour X."""
    tweet = tags_a_la_fin(tweet.strip()) if isinstance(tweet, str) else ""
    if not tweet or longueur(tweet) > LIMITE_LONG or longueur(credit(a)) > LIMITE:
        return None
    return tweet, None if est_conference(tweet) or est_liste(tweet) else credit(a)


def enregistrer_post(con, article_id, a, tweet):
    """Enregistre le tweet d'un article à envoyer ; False s'il est inutilisable (réécrit par decouper au passage suivant)."""
    pret = preparer(a, tweet)
    if pret:
        con.execute("INSERT OR IGNORE INTO posts (article_id, tweet, reponse, statut, date) VALUES (?,?,?,?,?)",
                    (article_id, *pret, "a_envoyer", maintenant().isoformat(timespec="seconds")))
    return bool(pret)


def est_conference(tweet):
    return tweet.lstrip().startswith("🎙")  # étiquette « 🎙️ مؤتمر [nom] | » mise par Claude (REGLES)


def est_compo(tweet):
    """Composition probable (generer_site.enregistrer_compos) : sa source est dans la phrase (« حسب صحيفة «ماركا» »), et
    Marca et AS ont chacune la leur pour le même match (une par média, choix de l'utilisateur, 28 nov.)."""
    return tweet.lstrip().startswith("التشكيلة المتوقعة")


def est_liste(tweet):
    return tweet.lstrip().startswith("📝")  # « 📝 القائمة | » : liste des convoqués, sans source (choix de l'utilisateur, 2026-11-23)


def est_tirage(t, tweet):
    """Résultat d'un tirage au sort (« 🚨 », choix du 5 déc.) : texte seul tout de suite, puis le visuel de @realmadrid (visuel_tirage)."""
    return tweet.lstrip().startswith("🚨") and bool(TIRAGE.search(plat(" ".join(
        str(t[k] or "") for k in ("titre_original", "chapeau", "lien") if k in t.keys()))))


def est_onze(tweet):
    """Composition officielle (« 📋 التشكيلة الرسمية أمام ... ») : part avec l'image du terrain (onze.py) ; le visuel du club a
    son propre post (visuel_onze, choix de l'utilisateur du 4 déc.)."""
    return tweet.lstrip().startswith("📋 التشكيلة")


def est_apres_match(tweet):
    """Déclaration d'un joueur ou de l'entraîneur du Real après le match, hors conférence (« 🗣️ بعد المباراة | », choix du
    28 nov.) : jamais retenue par le direct de conférence."""
    return tweet.lstrip().startswith("🗣️ بعد المباراة")


def est_fin_match(tweet):
    return tweet.lstrip().startswith("⏱️ نهاية المباراة")  # une par match : 28 nov., El Español puis Defensa Central (Claude : « NOUVEAU »)


def fin_du_direct(con):
    """Le direct du match a-t-il publié la fin d'un match ces 24 dernières heures ? (suivi dédié : direct.json ; repli du
    passage principal : table tweets_match, clé « fin »)"""
    from calendrier import lire_direct
    depuis = maintenant() - timedelta(hours=24)
    if any("fin" in s.get("cles", []) and datetime.fromisoformat(s.get("fin_a") or d) >= depuis for d, s in lire_direct().items()):
        return True
    try:
        return bool(con.execute("SELECT 1 FROM tweets_match WHERE cle = 'fin' AND debut >= ?",
                                ((depuis - timedelta(hours=3)).isoformat(timespec="seconds"),)).fetchone())
    except sqlite3.OperationalError:  # table absente : jamais de direct par le passage principal
        return False


def convoques(tweet):
    """Noms des lignes de poste (« ▪️ الحراس: كورتوا، لونين ») : une liste complète en compte 18 à 26."""
    return sum(len([n for n in l.split(":", 1)[-1].split("،") if n.strip()])
               for l in tweet.splitlines() if l.startswith("▪️") and ":" in l)


def connexion_posts(con):
    """Table posts : un tweet long par article et sa réponse (crédit avec le lien). typefully : id du brouillon ; envoye :
    heure d'envoi (plafond de publications immédiates par heure)."""
    con.execute("CREATE TABLE IF NOT EXISTS posts (article_id INTEGER PRIMARY KEY, tweet TEXT, reponse TEXT, statut TEXT,"
                " date TEXT, typefully TEXT, envoye TEXT)")


def noter(con, envoi, erreur=None):
    """Suivi des échecs d'un envoi (Facebook, Typefully...) d'un passage à l'autre : erreur=None le remet à zéro."""
    con.execute("CREATE TABLE IF NOT EXISTS echecs (envoi TEXT PRIMARY KEY, n INTEGER, depuis TEXT, message TEXT, alerte INTEGER)")
    if erreur is None:
        con.execute("DELETE FROM echecs WHERE envoi = ?", (envoi,))
    else:
        con.execute("INSERT INTO echecs VALUES (?, 1, ?, ?, 0) ON CONFLICT (envoi) DO UPDATE SET n = n + 1, message = excluded.message",
                    (envoi, maintenant().isoformat(timespec="seconds"), str(erreur)[:300]))
    con.commit()


def alertes(con, seuil=3):
    """Envois en échec depuis au moins `seuil` passages, pas encore signalés : texte de l'issue d'alerte ("" si rien).
    Chaque panne n'est signalée qu'une fois ; elle peut l'être de nouveau après avoir été réparée."""
    con.execute("CREATE TABLE IF NOT EXISTS echecs (envoi TEXT PRIMARY KEY, n INTEGER, depuis TEXT, message TEXT, alerte INTEGER)")
    lignes = con.execute("SELECT * FROM echecs WHERE n >= ? AND alerte = 0", (seuil,)).fetchall()
    con.execute("UPDATE echecs SET alerte = 1 WHERE n >= ?", (seuil,))
    con.commit()
    return "\n".join(f"- **{r[0]}** : en échec depuis {r[1]} passages (depuis le {r[2]} UTC). Dernière erreur : `{r[3]}`" for r in lignes)


# contrôles avant envoi : les contenus partent sans relecture, ce qui échoue part en brouillon (X) ou n'est pas publié (Facebook)
APPATS = re.compile(r"ريتويت|رتويت|أعد التغريد|أعيدوا التغريد|تابعونا|تابع الحساب|فعّلوا التنبيهات")  # appel à l'engagement
SOURCE = re.compile(r"^[^|\n]{1,40}\|[^|\n]{2,80}\|")  # ligne 1 « étiquette | source | accroche » (choix du 2 déc.)
ETIQUETTE = re.compile(r"^[^|\n]{0,30}\|\s*")
ENVOYES = "typefully IS NOT NULL AND typefully != 'avant' AND statut NOT LIKE 'bloqu%'"


def accroche(texte):
    """Première ligne d'un tweet, sans l'étiquette (« 🚨 عاجل | ») ni la source (« ماركا | ») ni la ponctuation : ce qu'on
    compare entre deux tweets (la même nouvelle chez deux journaux doit rester un doublon)."""
    return normaliser_titre(texte.strip().split("\n")[0].rsplit("|", 1)[-1])


def personnes_citees(texte):
    """Joueurs nommés dans une accroche : nom de famille arabe (غولر pour أردا غولر) ou clé latine sans accents (guler)."""
    plat = unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode()
    return {k for k, p in CONFIG.get("personnes", {}).items()
            if normaliser_titre(p["nom"]).split()[-1] in texte.split() or k in plat.split()}


def proche(a, b):
    # moins de 4 mots : trop court pour juger (comme l'anti-doublon de generer_site) ; seuil mesuré sur 184 threads et 86 posts
    if len(a.split()) < 4 or len(b.split()) < 4:
        return False
    pa, pb = personnes_citees(a), personnes_citees(b)
    if pa and pb and not pa & pb:  # « تشواميني يمدد عقده... » ≠ « غولر يمدد عقده... » (bloqué à tort le 19 nov.)
        return False
    # lettres ET mots : en arabe, deux accroches sans rapport partagent beaucoup de lettres (ريال مدريد، فينيسيوس...)
    return (SequenceMatcher(None, a, b).ratio() >= CONFIG.get("seuil_doublon", 0.6)
            and SequenceMatcher(None, a.split(), b.split()).ratio() >= 0.4)


def est_officiel(a):
    return "://www.realmadrid.com/" in (a["lien"] or "")


PROMPT_DOUBLON = """Deux tweets d'un compte d'actualité du Real Madrid. Le premier est déjà publié.

Déjà publié :
{ancien}

Nouveau :
{nouveau}

Le nouveau apporte-t-il un fait nouveau (résultat d'un vote, d'un match, chiffre, décision, nouvelle déclaration) ou redit-il la même nouvelle ?
Réponds par un seul mot : NOUVEAU ou DOUBLON."""


def meme_nouvelle(ancien, nouveau):
    """Arbitre de l'anti-doublon textuel : « نادال يدخل مجلس الإدارة » (avant le vote) ≠ « نادال ... بـ99,5% » (le résultat), bloqué à tort le 21 nov.
    Sans réponse de Claude : doublon, par prudence."""
    try:
        return "NOUVEAU" not in appeler_claude(PROMPT_DOUBLON.format(ancien=ancien, nouveau=nouveau),
                                                CONFIG.get("modele_tri", "haiku"), "low").upper()
    except ErreurClaude:
        return True


def controler_post(con, article_id, tweet, officiel=False, direct=()):
    """Motifs de blocage d'un tweet avant envoi ([] : il peut partir). officiel : article du site du club, jamais un doublon
    (la confirmation officielle part même si la presse a donné la nouvelle avant, ex. Tchouaméni le 19 nov.). direct : tweets
    du direct de conférence, absents de la base : chaque déclaration est un tweet à part, une seule fois (choix du 28 nov.)."""
    motifs = []
    if longueur(tweet) > LIMITE_LONG:
        motifs.append("tweet trop long")
    # propos publics autour d'un match, score et composition officielle : rien à sourcer (choix du 2 déc.)
    sans_source = est_conference(tweet) or tweet.lstrip().startswith(("🗣️", "⏱️", "📋"))
    if not SOURCE.match(tweet.strip()) and not sans_source and not est_liste(tweet) and not est_compo(tweet):
        motifs.append("source absente")
    if tweet.lstrip().startswith("✅") and not officiel:  # 23 nov. : deux listes de la presse publiées « ✅ رسميًا »
        motifs.append("✅ رسميًا hors site du club")
    if tweet.lstrip().startswith("⭐"):  # « ⭐ » = module fanatique (fanatique.md), jamais dans une publication journalistique
        motifs.append("ton fanatique dans une publication journalistique")
    if APPATS.search(tweet):
        motifs.append("appel à l'engagement")
    recents = f"SELECT article_id, tweet FROM posts WHERE {ENVOYES} AND article_id != ?"
    if est_liste(tweet):  # une seule liste par match, la première COMPLÈTE (publiée deux fois le 23 nov.), même celle du club
        if convoques(tweet) < 18:  # Foot Mercato, 23 nov. : 8 noms seulement ; la liste complète arrive plus tard
            return motifs + ["doublon : liste incomplète"]
        deja = next((r[0] for r in con.execute(
            recents + " AND envoye >= strftime('%Y-%m-%dT%H:%M:%S', 'now', '-24 hours')", (article_id,)) if est_liste(r[1])), None)
        if deja:
            return motifs + [f"doublon de la liste de l'article {deja}"]
    if est_fin_match(tweet):
        deja = next((r[0] for r in con.execute(
            recents + " AND envoye >= strftime('%Y-%m-%dT%H:%M:%S', 'now', '-24 hours')", (article_id,)) if est_fin_match(r[1])), None)
        if deja:
            return motifs + [f"doublon de la fin de match de l'article {deja}"]
        if fin_du_direct(con):  # 28 nov. : « 🏁 نهاية المباراة » du direct à 21:55, El Español « ⏱️ » à 21:56
            return motifs + ["doublon de la fin de match du direct"]
    if est_compo(tweet):  # une par média : jamais doublon de l'autre journal
        return motifs
    nouvelle = accroche(tweet)
    anciens = [(f"tweet de l'article {r[0]}", r[1]) for r in con.execute(
        recents + " AND date >= strftime('%Y-%m-%dT%H:%M:%S', 'now', '-48 hours')", (article_id,))]
    for quoi, ancien in anciens + [("tweet du direct", x) for x in direct]:
        if not officiel and proche(nouvelle, accroche(ancien)) and meme_nouvelle(ancien, tweet):
            motifs.append(f"doublon du {quoi}")
            break
    return motifs


def decouper(con, heures=24):
    """Fait écrire par Claude le tweet des articles récents qui n'en ont pas encore. Retourne le nombre créé."""
    connexion_posts(con)
    arts = con.execute("SELECT * FROM articles WHERE id NOT IN (SELECT article_id FROM posts)"
                       " AND date >= strftime('%Y-%m-%dT%H:%M:%S', 'now', ?) ORDER BY (section = 'actus' OR mode = 'info') DESC, date DESC LIMIT ?",
                       (f"-{heures} hours", CONFIG.get("max_threads", 10))).fetchall()
    if not arts:
        return 0
    blocs = [f"[id {a['id']}] Section : {a['section']}\nAuteur : {a['auteur_ar'] or a['auteur'] or 'inconnu'}\n"
             f"Média : {a['journal']}\nTitre : {a['titre']}\nTexte :\n{a['texte']}" for a in arts]
    try:
        reponses, _ = appeler_json(PROMPT.format(regles=REGLES, articles="\n\n".join(blocs)), CONFIG.get("modele_redaction", "sonnet"),
                                   appel=appeler_claude)
    except (ValueError, ErreurClaude) as err:  # JSONDecodeError est un ValueError
        print(f"  ! tweets : pas de réponse utilisable ({err}), repris au prochain passage")
        return 0
    par_id = {a["id"]: a for a in arts}
    n = 0
    for r in reponses:
        a = par_id.get(r.get("id")) if isinstance(r, dict) else None
        n += bool(a) and enregistrer_post(con, a["id"], a, r.get("tweet"))  # sinon (trop long, absent) : réécrit au prochain passage
    con.commit()
    return n


def titres_facebook(a):
    """Titres FR/EN/ES de la publication Facebook ("" pour les articles d'avant les titres traduits)."""
    fb = json.loads(a["titres_fb"]) if a["titres_fb"] else {}
    return "\n".join(f"{d} {fb[k]}" for d, k in (("⚜️", "fr"), ("🇨🇦", "en"), ("🇪🇸", "es")) if fb.get(k))


def post_facebook(a):
    """Publication Facebook à copier-coller (bouton du site) : titres FR/EN/ES, puis le lien de la source."""
    titres = titres_facebook(a)
    return f"{titres}\n\n{a['lien']}" if titres else a["lien"]


PROBABLE = re.compile(r"alineaci[óo]n(es)? (probables?|posibles?)|posible (once|alineaci[óo]n)", re.I)  # composition probable
GRAPH = "https://graph.facebook.com/v23.0/"  # version de l'API Graph : Meta retire chaque version environ 2 ans après sa sortie


def connexion_page(con):
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name = 'page_facebook'").fetchone():
        con.execute("CREATE TABLE page_facebook (article_id INTEGER PRIMARY KEY, date TEXT)")
        con.execute("INSERT INTO page_facebook SELECT id, 'avant' FROM articles")  # 1er passage : seuls les articles à venir partent
        con.commit()
    try:  # numéro du post Facebook : statistiques, commentaires et retrait
        con.execute("ALTER TABLE page_facebook ADD COLUMN post TEXT")
        con.commit()
    except sqlite3.OperationalError:
        pass


def image_refusee(raison):
    """Refus de l'image elle-même par Facebook : 324 « Missing or invalid image file », 1366046 « Fichiers illisibles » (trop lourde)."""
    r = raison.replace(" ", "")
    return '"code":324' in r or '"error_subcode":1366046' in r


def vers_page(con, heures=24):
    """Publie sur la Page Facebook les nouvelles récentes (pas les opinions) avec titres traduits : image principale de l'article avec les
    titres FR/EN/ES et le nom du journal en légende, sinon titres en message et lien de la source en carte. Au plus max_threads par passage. Réglages : FACEBOOK_PAGE_TOKEN (jeton de la Page, permission
    pages_manage_posts) et FACEBOOK_PAGE_ID."""
    jeton, page = reglage("facebook_page_token"), reglage("facebook_page_id")
    if not jeton or not page:
        return 0  # pas encore configuré
    connexion_page(con)
    n = 0
    # la Page ne reçoit que les nouvelles : communiqués, actualités, compositions officielles et tout le mercato, chroniques
    # comprises (ni les autres opinions, ni les compositions probables)
    for a in con.execute("SELECT * FROM articles WHERE titres_fb != '' AND id NOT IN (SELECT article_id FROM page_facebook)"
                         " AND (section IN ('actus', 'mercato') OR mode = 'info')"
                         " AND date >= strftime('%Y-%m-%dT%H:%M:%S', 'now', ?) ORDER BY id LIMIT ?",
                         (f"-{heures} hours", CONFIG.get("max_threads", 10))).fetchall():
        if PROBABLE.search(a["titre_original"] or ""):  # noté : il n'occupe plus une place de la file à chaque passage
            con.execute("INSERT INTO page_facebook VALUES (?, ?, ?)", (a["id"], maintenant().isoformat(timespec="seconds"),
                                                                       "sans : composition probable"))
            con.commit()
            continue
        fb_titres = json.loads(a["titres_fb"])
        if conference_entraineur(con, a) and not est_officiel(a):  # la Page attend la page complète du site du club
            con.execute("INSERT INTO page_facebook VALUES (?, ?, ?)",
                        (a["id"], maintenant().isoformat(timespec="seconds"), "sans : conférence publiée depuis le site du club"))
            con.commit()
            continue
        titre = normaliser_titre(fb_titres.get("fr", ""))
        double = None if est_officiel(a) else next((r[0] for r in con.execute(
            "SELECT a.id, a.titres_fb FROM page_facebook p JOIN articles a ON a.id = p.article_id WHERE coalesce(p.post, '') NOT LIKE 'bloqu%'"
            " AND p.date >= strftime('%Y-%m-%dT%H:%M:%S', 'now', ?)", (f"-{heures * 2} hours",))
            if proche(titre, normaliser_titre(json.loads(r[1] or "{}").get("fr", "")))), None)
        if double:  # même nouvelle déjà publiée (deux journaux, deux articles) : pas de second post
            print(f"  ! Page Facebook : article {a['id']} non publié, doublon de l'article {double}")
            con.execute("INSERT INTO page_facebook VALUES (?, ?, ?)",
                        (a["id"], maintenant().isoformat(timespec="seconds"), f"bloqué : doublon de {double}"))
            con.commit()
            continue
        # conférence du site du club : tout d'un coup, en français, l'anglais en commentaire
        texte = f"🎙️ {fb_titres.get('fr', '')}\n\n{fb_titres['conf_fr']}" if fb_titres.get("conf_fr") else titres_facebook(a)
        if a["image"]:  # liens des médias bloqués au Canada (loi C-18) : photo de l'article + titres, retouchée à la main sur Facebook
            envoi, champs = "photos", {"url": a["image"], "caption": f"{texte}\n\nSource : {a['journal']}"}
        else:
            envoi, champs = "feed", {"message": texte, "link": a["lien"]}
        try:
            try:
                fb = graph_publier(page, envoi, champs, jeton)
            except urllib.error.HTTPError as err:
                raison = detail(err)
                if envoi != "photos" or not image_refusee(raison):
                    raise OSError(f"{err} {raison}") from err
                # image refusée par Facebook (trop lourde, ou qu'il n'arrive pas à lire) : téléchargée ici, réduite en JPEG
                # et envoyée en fichier ; sinon sans photo, titres et lien de la source. Avant, cet article restait en tête de
                # file et bloquait toute la Page (28 nov. : 5 h, 44 passages ; 6 déc. : 10 h, 118 passages, photo trop lourde)
                try:
                    fb = facebook_photo(page, jeton, image_reduite(telecharger_image(a["image"], a["id"])), champs["caption"])
                    print(f"  Page Facebook : image de l'article {a['id']} refusée, publiée réduite")
                except (OSError, ValueError) as err2:
                    print(f"  ! Page Facebook : image de l'article {a['id']} refusée ({err2}), publié sans photo")
                    envoi, champs = "feed", {"message": texte, "link": a["lien"]}
                    fb = graph_publier(page, envoi, champs, jeton)
        except OSError as err:  # réseau coupé, jeton refusé (HTTPError est un OSError) : repris au prochain passage
            # Facebook explique son refus dans le corps de la réponse (jeton expiré, permission manquante...)
            raison = detail(err)
            print(f"  ! Page Facebook : publication impossible ({err}) {raison}, reprise au prochain passage")
            noter(con, "Page Facebook", f"{err} {raison}")
            break
        post = str(fb.get("post_id") or fb.get("id") or "")
        con.execute("INSERT INTO page_facebook VALUES (?, ?, ?)", (a["id"], maintenant().isoformat(timespec="seconds"), post))
        con.commit()
        noter(con, "Page Facebook")
        if post and fb_titres.get("conf_en"):
            commenter(post, f"🇬🇧 {fb_titres.get('en', '')}\n\n{fb_titres['conf_en']}", jeton)
        if envoi == "photos" and post and CONFIG.get("facebook_lien_en_commentaire", True):
            commenter_source(post, a, jeton)
        n += 1
    return n


def graph_publier(page, envoi, champs, jeton):
    """POST sur la Page (photos ou feed) ; réponse de l'API Graph."""
    corps = urllib.parse.urlencode({**champs, "access_token": jeton}).encode()
    with urllib.request.urlopen(urllib.request.Request(f"{GRAPH}{page}/{envoi}", corps), timeout=60) as rep:
        return json.load(rep)


def commenter_source(post, a, jeton):
    """Lien de la source en commentaire de la Page sous un post photo (permission pages_manage_engagement). Le post est déjà
    publié : un échec est seulement signalé. Au Canada, Meta bloque aussi ces liens de médias (loi C-18) : ils ne servent
    qu'aux lecteurs hors du Canada ; "facebook_lien_en_commentaire": false dans config.json les arrête."""
    nom = a["auteur"] if a["auteur"] else ""
    commenter(post, f"🔗 Source : {a['journal']}" + (f" ({nom})" if nom else "") + f"\n{a['lien']}", jeton)


def commenter(post, texte, jeton):
    """Commentaire de la Page sous un de ses posts ; le post est déjà publié : un échec est seulement signalé."""
    corps = urllib.parse.urlencode({"message": texte, "access_token": jeton}).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(f"{GRAPH}{post}/comments", corps), timeout=60) as rep:
            json.load(rep)
    except OSError as err:
        raison = detail(err)
        print(f"  ! Page Facebook : commentaire non publié sous le post {post} ({err}) {raison}")


def conference_entraineur(con, a):
    """Conférence de presse de l'entraîneur ("entraineur" dans config.json, mourinho par défaut), d'après l'étiquette du 1er
    son tweet : le club la publie en entier sur son site, seule cette version va sur la Page Facebook."""
    nom = CONFIG.get("personnes", {}).get(CONFIG.get("entraineur", "mourinho"), {}).get("nom")
    r = con.execute("SELECT tweet FROM posts WHERE article_id = ?", (a["id"],)).fetchone() if a["mode"] == "conference" else None
    return bool(nom and r and orateur(r[0]) == nom)


PROMPT_RESUME = """Tu prépares pour le compte X « المدريديستا علاء » le résumé quotidien « حصاد ريال مدريد » du {jour}, à partir des articles
publiés ce jour-là sur son site (liste plus bas).
Choisis les 3 sujets qui comptent le plus pour un supporter (blessure, composition, résultat, transfert, polémique, opinion forte) ;
un sujet traité par plusieurs articles ne compte qu'une fois. Varie les médias : à importance comparable, préfère un sujet d'un
autre journal que les sujets déjà retenus, pour que le résumé ne cite pas trois fois le même.
Un seul tweet long en arabe (X Premium) :
- Début : « 📌 حصاد ريال مدريد | » suivi de la date en arabe (ex. 17 نوفمبر), une ligne vide, une phrase qui annonce les 3 sujets.
- Puis un paragraphe par sujet, séparés par une ligne vide : « ▪️ » puis le fait ou l'avis en une ou deux phrases courtes, et la
  source entre parenthèses en fin de paragraphe : (ماركا) pour une information, (اسم الكاتب - ماركا) pour une opinion signée.
- Dernière ligne : « #ريال_مدريد ».
Pas de lien, aucun autre émoji ni hashtag, pas de point d'exclamation, aucun fait absent des articles.
Réponds UNIQUEMENT avec un tableau JSON qui contient ce seul tweet, sans texte avant ni après : ["..."]

ARTICLES
{articles}
"""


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


PROMPT_DIVERS = """Tu prépares pour le compte X « المدريديستا علاء » la rubrique « على هامش اليوم » du {jour} : les petites
nouvelles de la journée (coulisses, anecdotes, petites déclarations, rumeurs secondaires) qui ne sont pas parties seules. Ce sont
nos propres tweets, liste plus bas.
Un seul tweet long en arabe (X Premium) :
- Début : « 📎 على هامش اليوم | » suivi de la date en arabe (ex. 17 نوفمبر), puis une ligne vide.
- Puis une ligne par nouvelle, séparées par une ligne vide : « ▪️ » puis le fait en une phrase courte, et la source entre parenthèses
  en fin de ligne : (ماركا) ; sans source pour une déclaration. Toutes les nouvelles de la liste, un même fait une seule fois.
- Dernière ligne : « #ريال_مدريد ».
Pas de lien, aucun autre émoji ni hashtag, pas de point d'exclamation, aucun fait absent de la liste.
Réponds UNIQUEMENT avec un tableau JSON qui contient ce seul tweet, sans texte avant ni après : ["..."]

ARTICLES
{articles}
"""
REGROUPABLES = ("📰", "📊", "🎤", "🔄", "🏟")  # étiquettes des petites nouvelles ; jamais 🚨 ✅ 🏥 💪 🗣️ 📝 📋 🎙️


def a_regrouper(con, t, tweet, nouvelle, motifs):
    """Petite nouvelle (note du tri <= "seuil_divers", 4 par défaut) : pas de post seul, elle attend « على هامش اليوم »."""
    if not nouvelle or motifs or est_officiel(t) or not tweet.lstrip().startswith(REGROUPABLES):
        return False
    try:
        note = con.execute("SELECT score FROM decisions WHERE lien = ? ORDER BY date DESC LIMIT 1", (t["lien"],)).fetchone()
    except sqlite3.OperationalError:  # base sans décisions du tri (neuve) : la nouvelle part seule
        return False
    return bool(note and note[0] is not None and note[0] <= CONFIG.get("seuil_divers", 4))


def regroupement(con, utc, table, nom, sante, prompt, sujets, blocs):
    """Tweet du jour qui regroupe des sujets de la veille (« 📌 حصاد », « 📎 على هامش اليوم ») : au premier passage entre minuit et
    3 h (heure de Madrid), rédigé par Claude à partir de blocs(debut, fin), publié tout de suite (pas de lien). Une fois par jour."""
    utc = utc or maintenant()
    madrid = heure_madrid(utc)
    if madrid.hour >= 3 or not reglage("typefully_api_key") or not CONFIG.get("typefully_social_set"):
        return 0
    jour = (madrid - timedelta(days=1)).date().isoformat()
    con.execute(f"CREATE TABLE IF NOT EXISTS {table} (jour TEXT PRIMARY KEY, typefully TEXT)")
    if con.execute(f"SELECT 1 FROM {table} WHERE jour = ?", (jour,)).fetchone():
        return 0
    # shortcut: les jours de changement d'heure, la fenêtre de la veille est décalée d'une heure ; sans effet sur le choix des sujets
    debut = datetime.fromisoformat(jour) - (madrid - utc)
    lignes = blocs(debut.isoformat(timespec="seconds"), (debut + timedelta(days=1)).isoformat(timespec="seconds"))
    if not lignes:
        con.execute(f"INSERT INTO {table} VALUES (?, 'vide')", (jour,))
        con.commit()
        return 0
    try:
        r = extraire_json(appeler_claude(prompt.format(jour=jour, articles="\n".join(lignes)), CONFIG.get("modele_redaction", "sonnet")))
        tweet = tags_a_la_fin(r[0].strip())
        if not sujets[0] <= tweet.count("▪️") <= sujets[1] or longueur(tweet) > LIMITE_LONG:
            raise ValueError(f"{sante} inutilisable ({tweet.count('▪️')} sujets)")
        ident = publier_x("resume", tweet, con=con, typefully=lambda: typefully_api("drafts", {
            "draft_title": f"{nom} {jour}", "publish_at": "now", "platforms": {"x": {"enabled": True, "posts": [{"text": tweet}]}}}))
    except (OSError, ValueError, KeyError, IndexError, AttributeError, ErreurClaude) as err:  # repris au passage suivant, tant qu'on est avant 3 h
        raison = detail(err)
        print(f"  ! {sante} : envoi impossible ({err}) {raison}, repris au prochain passage")
        noter(con, sante, f"{err} {raison}")
        return 0
    con.execute(f"INSERT INTO {table} VALUES (?, ?)", (jour, ident))
    con.commit()
    noter(con, sante)
    return 1


def resume_du_jour(con, utc=None):
    """Thread « حصاد ريال مدريد » (pas « صحافة » : il était confondu avec les unes de presse) : les 3 sujets de la veille,
    choisis par Claude parmi les articles du site."""
    def blocs(de, a):
        return [f"- [{x['section']}, {'information' if x['section'] == 'actus' or x['mode'] == 'info' else 'opinion'}] {x['titre']} : {x['chapeau']}"
                f" (média : {x['journal']} ; auteur : {x['auteur_ar'] or x['auteur'] or 'non signé'})"
                for x in con.execute("SELECT * FROM articles WHERE date >= ? AND date < ? ORDER BY date", (de, a)).fetchall()]
    return regroupement(con, utc, "resumes", "حصاد ريال مدريد", "Résumé du jour", PROMPT_RESUME, (2, 5), blocs)


def divers_du_jour(con, utc=None):
    """« 📎 على هامش اليوم » : les petites nouvelles de la veille mises de côté par a_regrouper (choix du 5 déc.), après minuit
    comme le « حصاد »."""
    def blocs(de, a):
        return [f"- {tw}" for (tw,) in con.execute("SELECT tweet FROM posts WHERE statut = 'regroupé' AND envoye >= ? AND envoye < ?"
                                                   " ORDER BY envoye", (de, a)).fetchall()]
    return regroupement(con, utc, "divers", "على هامش اليوم", "Divers du jour", PROMPT_DIVERS, (1, 20), blocs)


UNES = (("marca", "Marca", "ماركا"), ("as", "AS", "آس"))  # code kiosko.net, nom, nom arabe
JOURS_AR = ("الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد")
MOIS_AR = ("يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر")
MOIS_FR = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre")
PROMPT_UNE = """Lis le fichier {fichier} : la une du journal sportif espagnol {nom} du {jour}.
Relève les sujets qui concernent le Real Madrid (joueurs, entraîneur, club, matchs), du plus grand titre au plus petit, au plus 4.
Commence toujours par le titre imprimé en plus gros caractères s'il touche le Real Madrid, même quand c'est une personne extérieure
qui parle d'un joueur du Real (ex. l'entraîneur adverse : « Quisimos fichar a Diomande ») ; dans ce cas, dis qui parle.
Effectif du Real Madrid (clé latine = graphie arabe à reprendre telle quelle) : {personnes}.
Un nom imprimé proche d'un de ces noms est ce joueur (une lettre mal lue sur l'image : « DIAMANDE » est Diomande) : écris-le
correctement dans toutes les langues, avec sa graphie arabe de cette liste.
Pour chaque sujet, un seul élément : le titre tel qu'il est imprimé (avec son sous-titre seulement s'il est indispensable pour
comprendre), et sa traduction fidèle en arabe, en français et en anglais, noms propres dans leur graphie usuelle.
Réponds UNIQUEMENT avec un tableau JSON, sans texte avant ni après : [{{"es": "...", "ar": "...", "fr": "...", "en": "..."}}],
ou [] si la une ne parle pas du Real Madrid."""


def une_frontpages(code, jour):
    """Adresse de la grande image (1200 px) de la une du jour sur frontpages.com, ou None si elle n'y est pas encore. Elle y est
    vers 23 h 30 la veille (20 nov. 2026 : Marca à 23 h 37), contre 6 h 30 chez kiosko. La page cache l'adresse en base64 (atob) ;
    récupération autorisée explicitement par l'utilisateur le 20 nov. 2026."""
    try:
        date, url = lire_frontpages(lire_page(f"https://www.frontpages.com/{code}/"))
    except OSError:
        return None
    return url if date == f"{jour:%d/%m/%Y}" else None  # sinon encore la une de la veille


def lire_frontpages(page):
    """(date de la une « jj/mm/aaaa », adresse de la grande image) lues dans une page de frontpages.com, None pour ce qui manque."""
    date, adresse = re.search(r'alt="Cover [^"]*?(\d{2}/\d{2}/\d{4})"', page), re.search(r"atob\('([A-Za-z0-9+/=]+)'\)", page)
    chemin = base64.b64decode(adresse[1]).decode() if adresse else ""
    return date[1] if date else None, "https://www.frontpages.com" + chemin if chemin.startswith("/g/") else None


def en_jpeg(image):
    """(nom, octets) en JPEG : frontpages ne sert que du WebP, que Facebook n'accepte pas officiellement."""
    nom, contenu = image
    if nom.endswith(".jpg"):
        return image
    from PIL import Image  # importé ici : le workflow de la revue n'installe pas Pillow
    tampon = io.BytesIO()
    with Image.open(io.BytesIO(contenu)) as im:
        im.convert("RGB").save(tampon, "JPEG", quality=90)
    return nom.rsplit(".", 1)[0] + ".jpg", tampon.getvalue()


def image_reduite(image):
    """(nom, octets) en JPEG de 2048 px au plus, bien sous la limite de 4 Mo des photos Facebook (erreur 1366046)."""
    from PIL import Image
    tampon = io.BytesIO()
    with Image.open(io.BytesIO(image[1])) as im:
        im.thumbnail((2048, 2048))
        im.convert("RGB").save(tampon, "JPEG", quality=85)
    return image[0].rsplit(".", 1)[0] + ".jpg", tampon.getvalue()


def facebook_photo(page, jeton, image, legende):
    """Photo envoyée en fichier à la Page (multipart) : Facebook n'a pas à aller la chercher chez le kiosque."""
    b = uuid.uuid4().hex
    champs = b"".join(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
                      for k, v in (("caption", legende), ("access_token", jeton)))
    corps = (champs + f'--{b}\r\nContent-Disposition: form-data; name="source"; filename="{image[0]}"\r\n'
             f"Content-Type: image/jpeg\r\n\r\n".encode() + image[1] + f"\r\n--{b}--\r\n".encode())
    req = urllib.request.Request(f"{GRAPH}{page}/photos", corps, {"Content-Type": f"multipart/form-data; boundary={b}"})
    with urllib.request.urlopen(req, timeout=60) as rep:
        return json.load(rep)


def tweets_une(entete, lignes):
    """Titres d'une une répartis en thread : le 1er tweet (en-tête, image, hashtag) prend ce qui tient dans la limite de X,
    la suite va dans des réponses, sans retirer de titre."""
    tweets, courant = [], []
    texte = lambda l: entete + "\n".join(l) + "\n\n#ريال_مدريد" if not tweets else "\n".join(l)
    for ligne in lignes:
        if courant and longueur(texte(courant + [ligne])) > LIMITE_LONG:
            tweets.append(texte(courant))
            courant = []
        courant.append(ligne)
    return tweets + [texte(courant)]


def unes_du_jour(con, utc=None):
    """Unes de Marca et AS (frontpages.com, sinon kiosko.net), une publication par journal sur X (Typefully, tout de suite) et sur
    la Page Facebook, de 23 h la veille à midi (heure de Madrid) : Claude lit l'image et traduit les titres sur le Real Madrid.
    Une une sans le Real n'est pas publiée. Chaque envoi est noté à part (table unes) : un échec n'est repris que là où il a eu lieu."""
    madrid = heure_madrid(utc or maintenant())
    if 12 <= madrid.hour < 23 and not os.environ.get("FORCER_UNES"):  # FORCER_UNES : lancé à la main
        return 0
    jour = madrid.date() + timedelta(days=1 if madrid.hour >= 23 else 0)  # dès 23 h : la une du lendemain
    con.execute("CREATE TABLE IF NOT EXISTS unes (jour TEXT, journal TEXT, titres TEXT, x TEXT, facebook TEXT, PRIMARY KEY (jour, journal))")
    x_ok = reglage("typefully_api_key") and CONFIG.get("typefully_social_set")
    jeton, page = reglage("facebook_page_token"), reglage("facebook_page_id")
    n = 0
    for code, nom, nom_ar in UNES:
        cle = (jour.isoformat(), code)
        con.execute("INSERT OR IGNORE INTO unes (jour, journal) VALUES (?, ?)", cle)
        u = con.execute("SELECT * FROM unes WHERE jour = ? AND journal = ?", cle).fetchone()
        reste_x, reste_fb = x_ok and u["x"] is None, jeton and page and u["facebook"] is None
        if not (reste_x or reste_fb):
            continue
        url = une_frontpages(code, jour) or f"https://img.kiosko.net/{jour:%Y/%m/%d}/es/{code}.750.jpg"
        try:
            image = en_jpeg(telecharger_image(url, f"une-{code}"))  # kiosko : 404 tant que la une n'est pas sortie
            if u["titres"] is None:  # Claude ne lit chaque une qu'une fois, même si un envoi échoue ensuite
                fichier = BASE / f"une-{code}.jpg"
                fichier.write_bytes(image[1])
                try:
                    titres = extraire_json(appeler_claude(PROMPT_UNE.format(fichier=fichier, nom=nom, jour=jour.isoformat(), personnes=", ".join(
                        f"{k} = {p['nom']}" for k, p in CONFIG.get("personnes", {}).items())),
                                                          CONFIG.get("modele_redaction", "sonnet"), outils="Read"))
                finally:
                    fichier.unlink(missing_ok=True)
                titres = [t for t in titres if isinstance(t, dict) and t.get("ar")]
                con.execute("UPDATE unes SET titres = ? WHERE jour = ? AND journal = ?", (json.dumps(titres, ensure_ascii=False), *cle))
                con.commit()
            else:
                titres = json.loads(u["titres"])
            if not titres:  # pas de Real Madrid en une : rien à publier
                con.execute("UPDATE unes SET x = 'sans', facebook = 'sans' WHERE jour = ? AND journal = ?", cle)
                con.commit()
                continue
            if reste_x:
                tweets = tweets_une(f"📰 غلاف {nom_ar} | {JOURS_AR[jour.weekday()]} {jour.day} {MOIS_AR[jour.month - 1]}\n\n",
                                    [f"▪️ {t['ar']}" for t in titres])
                def par_typefully():
                    media = typefully_image(*image)
                    if not media:
                        raise ValueError("image pas prête dans Typefully")
                    posts = [{"text": tw} for tw in tweets]
                    posts[0]["media_ids"] = [media]
                    return typefully_api("drafts", {"draft_title": f"غلاف {nom_ar} {jour}", "publish_at": "now",
                                                    "platforms": {"x": {"enabled": True, "posts": posts}}})
                # une en plusieurs tweets (thread) : Typefully, Buffer ne publie ici qu'un tweet seul
                ident = publier_x("une", tweets[0], [url], par_typefully, con) if len(tweets) == 1 else str(par_typefully()["id"])
                con.execute("UPDATE unes SET x = ? WHERE jour = ? AND journal = ?", (ident, *cle))
                con.commit()
                n += 1
            if reste_fb:
                legende = f"📰 {nom} · la une du {jour.day} {MOIS_FR[jour.month - 1]}\n\n" + "\n\n".join(
                    "\n".join(f"{d} {t[k]}" for d, k in (("⚜️", "fr"), ("🇨🇦", "en"), ("🇪🇸", "es")) if t.get(k)) for t in titres)
                fb = facebook_photo(page, jeton, image, legende)
                con.execute("UPDATE unes SET facebook = ? WHERE jour = ? AND journal = ?", (str(fb.get("id", "ok")), *cle))
                con.commit()
                n += 1
            noter(con, f"Une de {nom}")
        except (OSError, ValueError, KeyError, ErreurClaude) as err:
            raison = detail(err)
            print(f"  ! une de {nom} : pas encore publiée ({err}) {raison}, reprise au prochain passage")
            if getattr(err, "code", None) != 404:  # 404 : la une n'est pas encore sortie, ce n'est pas une panne
                noter(con, f"Une de {nom}", f"{err} {raison}")
    return n


TYPEFULLY = "https://api.typefully.com/v2/social-sets/{}/"


def liens_x(con, max_appels=30):
    """Adresse sur X de chaque publication Typefully des 3 derniers jours (tweets des articles, résumés du jour, unes), relevée une fois
    publiée : elle servira à croiser l'export des statistiques de X (Premium) avec la base. Table liens_x."""
    con.execute("CREATE TABLE IF NOT EXISTS liens_x (typefully TEXT PRIMARY KEY, url TEXT, date TEXT)")
    if not reglage("typefully_api_key") or not CONFIG.get("typefully_social_set"):
        return 0
    connexion_posts(con)
    ids = [r[0] for r in con.execute(f"SELECT typefully FROM posts WHERE {ENVOYES} AND date >= strftime('%Y-%m-%dT%H:%M:%S', 'now', '-3 days')")]
    for table, colonne in (("resumes", "typefully"), ("unes", "x")):
        if con.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (table,)).fetchone():
            ids += [r[0] for r in con.execute(f"SELECT {colonne} FROM {table} WHERE jour >= date('now', '-3 days')"
                                              f" AND {colonne} IS NOT NULL AND {colonne} NOT IN ('sans', 'vide')")]
    deja = {r[0] for r in con.execute("SELECT typefully FROM liens_x")}
    n = 0
    # brouillons Typefully seuls (identifiant numérique) : « buffer:… » a son adresse notée à la publication (publier_x),
    # « regroupé » n'est pas un brouillon (« drafts/regroupé » plantait et bloquait le relevé, 6 déc.)
    for i in [i for i in dict.fromkeys(ids) if i not in deja and str(i).isdigit()][:max_appels]:
        try:
            d = typefully_api(f"drafts/{i}")
        except (OSError, ValueError) as err:  # sans gravité : repris au prochain passage
            print(f"  ! Typefully : adresse X du brouillon {i} illisible ({err})")
            break
        if d.get("status") == "published" and d.get("x_published_url"):
            con.execute("INSERT INTO liens_x VALUES (?, ?, ?)", (i, d["x_published_url"], d.get("published_at") or ""))
            n += 1
    con.commit()
    return n


def typefully_api(chemin, corps=None):
    """Appelle l'API Typefully v2 (clé : TYPEFULLY_API_KEY, compte : "typefully_social_set" dans config.json)."""
    req = urllib.request.Request((TYPEFULLY.format(CONFIG["typefully_social_set"]) + chemin).rstrip("/"),
                                 json.dumps(corps).encode() if corps is not None else None,
                                 {"Authorization": f"Bearer {reglage('typefully_api_key')}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as rep:
        return json.load(rep)


def quota_typefully_bas():
    """Publications Typefully restantes du mois au plus à "typefully_reserve" (config.json) : les opinions attendent alors le
    mois suivant (28 nov. 2026 : 152 restantes à 3 jours de la remise à zéro, pour 45 à 90 posts par jour). Compteur
    illisible : rien n'est retenu (l'envoi échouerait de toute façon si Typefully était en panne)."""
    reserve = CONFIG.get("typefully_reserve", 0)
    if not reserve:
        return False
    try:
        reste = (typefully_api("").get("publishing_quota") or {}).get("remaining")
    except (OSError, ValueError) as err:
        print(f"  ! Typefully : quota illisible ({err})")
        return False
    if reste is not None and reste <= reserve:
        print(f"  Typefully : {reste} publications restantes ce mois (réserve {reserve}), opinions retenues")
        return True
    return False


TYPES_IMAGE = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif"}


def telecharger_image(url, article_id):
    """Image principale de l'article source -> (nom de fichier, octets) ; ValueError si ce n'est pas une image de 5 Mo au plus
    (limite de X)."""
    with ouvrir(url) as r:
        ext = TYPES_IMAGE.get(r.headers.get_content_type())
        contenu = r.read(30_000_001)
    if ext and 5_000_000 < len(contenu) <= 30_000_000:  # ex. PNG de 8 Mo chez COPE : recompressé en JPEG
        from io import BytesIO
        from PIL import Image
        with Image.open(BytesIO(contenu)) as im:
            im.thumbnail((2048, 2048))
            tampon = BytesIO()
            im.convert("RGB").save(tampon, "JPEG", quality=85)
        contenu, ext = tampon.getvalue(), "jpg"
    if not ext or len(contenu) > 5_000_000:
        raise ValueError(f"image inutilisable ({url[:60]})")
    return f"article-{article_id}.{ext}", contenu


FIL_CLUB = "https://syndication.twitter.com/srv/timeline-profile/screen-name/realmadrid"


CONVOCADOS = ("convocados",)  # « ¡Nuestros convocados! »
ONZE = ("once", "alineación", "alineacion", "xi")  # post du onze de @realmadrid (« ¡Nuestro once! », « XI inicial »)


def du_mot(texte, mots):
    return any(re.search(rf"\b{m}\b", (texte or "").lower()) for m in mots)


def visuel_convocation(depuis, mots=CONVOCADOS):
    """(id du post, image) du dernier post de @realmadrid avec un des `mots` (« ¡Nuestros convocados! » par défaut) publié
    après `depuis` (UTC), sinon None.
    Lu sur la page publique d'intégration du fil (20 derniers posts, sans compte ni Bright Data, moins d'une seconde) :
    pas une API officielle, X peut la couper."""
    page = lire_page(FIL_CLUB)
    donnees = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', page, re.S)
    if not donnees:
        raise ValueError("fil du club illisible (page d'intégration de X changée ?)")
    limite = depuis.replace(tzinfo=timezone.utc)
    for e in json.loads(donnees.group(1))["props"]["pageProps"]["timeline"]["entries"]:
        tw = e.get("content", {}).get("tweet", {})
        medias = tw.get("extended_entities", tw.get("entities", {})).get("media", [])
        if (du_mot(tw.get("full_text") or tw.get("text"), mots) and medias
                and datetime.strptime(tw["created_at"], "%a %b %d %H:%M:%S %z %Y") >= limite):
            return tw["id_str"], medias[0]["media_url_https"] + "?name=orig"
    return None


def images_thread(t):
    """Photo principale puis galerie (séances d'entraînement du club), sans doublon, au plus "max_images_tweet" (20 sur X
    depuis le 12 nov. 2026, essai via Typefully réussi le 18 nov.). Journaux de "sources_couverture" : aucune (La Galerna,
    souvent la photo de l'auteur, 5 déc.) : la couverture générée les remplace."""
    if ("journal" in t.keys() and t["journal"]) in CONFIG.get("sources_couverture", []):
        return []
    galerie = json.loads((t["galerie"] if "galerie" in t.keys() else "") or "[]")
    urls, vues = [], set()
    for u in [t["image"], *galerie]:
        cle = (u or "").split("?")[0].rsplit("_", 1)[-1]  # même photo sous deux noms : ND_ENTRENAMIENTO_03_DB11662 = 13_DB11662
        if u and cle not in vues:
            vues.add(cle)
            urls.append(u)
    return urls[:CONFIG.get("max_images_tweet", 4)]


# --- Buffer (gratuit, relié au compte X le 3 déc.) : publications immédiates des catégories de "buffer_categories" (direct,
# conférences, déclarations, liste, compos, unes, résumé, nouvelles immédiates depuis le 4 déc.), hors quota Typefully ;
# Typefully reste le secours
BUFFER = "https://api.buffer.com"
CREER_BUFFER = """mutation($i: CreatePostInput!) { createPost(input: $i) {
  ... on PostActionSuccess { post { id status externalLink } } ... on MutationError { message } } }"""


QUOTA_BUFFER = {}  # dernier compteur lu dans les en-têtes de Buffer : {reste, total}


class BufferIncertain(Exception):
    """Buffer n'a pas répondu (délai, coupure) : le post est peut-être parti quand même."""


def buffer_api(requete, variables):
    req = urllib.request.Request(BUFFER, json.dumps({"query": requete, "variables": variables}).encode(),
                                 {"Authorization": f"Bearer {reglage('buffer_api_key')}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as rep:
            r = json.load(rep)
            if rep.headers.get("x-ratelimit-remaining"):  # requêtes restantes sur 30 jours glissants, données par chaque réponse
                QUOTA_BUFFER.update(reste=int(rep.headers["x-ratelimit-remaining"]), total=int(rep.headers.get("x-ratelimit-limit") or 1000))
    except urllib.error.HTTPError:  # réponse reçue (429, 401...) : rien n'est parti
        raise
    except OSError as err:
        raise BufferIncertain(str(err)) from err
    if r.get("errors"):
        raise ValueError(r["errors"][0].get("message", "erreur Buffer"))
    return r["data"]


def deja_sur_buffer(texte):
    """Post du même texte parmi les 10 derniers envoyés par Buffer, ou None."""
    d = buffer_api("query($o: OrganizationId!, $c: ChannelId!) { posts(first: 10, input: {organizationId: $o, filter: "
                   "{channelIds: [$c], status: [sent, sending]}}) { edges { node { id text externalLink } } } }",
                   {"o": CONFIG["buffer_organisation"], "c": CONFIG["buffer_canal"]})
    return next((e["node"] for e in d["posts"]["edges"] if (e["node"]["text"] or "").strip() == texte.strip()), None)


def publier_buffer(texte, images=()):
    """Publie tout de suite par Buffer (images : adresses publiques, Buffer va les chercher) ; retourne {id, externalLink}."""
    corps = {"channelId": CONFIG["buffer_canal"], "text": texte, "schedulingType": "automatic", "mode": "shareNow",
             "assets": [{"image": {"url": u}} for u in images]}
    try:
        r = buffer_api(CREER_BUFFER, {"i": corps})["createPost"]
    except BufferIncertain:
        post = deja_sur_buffer(texte)  # parti malgré la coupure : pas de doublon par Typefully
        if post:
            return post
        raise
    if "post" not in r:
        raise ValueError(r.get("message") or "post refusé par Buffer")
    if r["post"]["status"] == "error":
        raise ValueError("Buffer : publication en erreur")
    return r["post"]


def reste_buffer(con=None):
    """Requêtes Buffer restantes sur 30 jours : compteur de ce passage, sinon dernier relevé de etat_buffer (12 h au plus), sinon 1 000."""
    if QUOTA_BUFFER.get("reste") is None and con is not None:
        try:
            der = con.execute("SELECT reste FROM etat_buffer WHERE reste IS NOT NULL ORDER BY date DESC LIMIT 1").fetchone()
        except sqlite3.OperationalError:  # table pas encore créée
            der = None
        return der[0] if der else 1000
    return QUOTA_BUFFER.get("reste", 1000)


def publier_x(categorie, texte, images=(), typefully=None, con=None, relais=None):
    """Tweet seul publié tout de suite : par Buffer si `categorie` est dans "buffer_categories" (config.json), sinon (ou si
    Buffer échoue) par `typefully`, fonction sans argument qui publie et retourne le brouillon Typefully. Retourne l'identifiant
    à enregistrer : « buffer:<id> » ou celui du brouillon. `con` : l'adresse X du post Buffer est notée tout de suite (liens_x).
    Un relais par Typefully est noté pour la régie : table relais_buffer si `con`, sinon dans la liste `relais` (direct.json,
    conference.json, que le passage principal ne sauvegarde pas dans la base)."""
    # requêtes Buffer du mois presque épuisées (1 000 sur 30 jours, offre gratuite) : la marge va au direct, aux conférences, à la liste
    garde = categorie == "nouvelle" and reste_buffer(con) <= CONFIG.get("buffer_reserve", 0)
    if categorie in CONFIG.get("buffer_categories", []) and reglage("buffer_api_key") and CONFIG.get("buffer_canal") and not garde:
        try:
            post = publier_buffer(texte, images)
            ident = f"buffer:{post['id']}"
            if con is not None and post.get("externalLink"):
                con.execute("CREATE TABLE IF NOT EXISTS liens_x (typefully TEXT PRIMARY KEY, url TEXT, date TEXT)")
                con.execute("INSERT OR IGNORE INTO liens_x VALUES (?, ?, ?)", (ident, post["externalLink"], maintenant().isoformat(timespec="seconds")))
            return ident
        except (OSError, ValueError, KeyError, BufferIncertain) as err:
            print(f"  ! Buffer : {categorie} non publié ({err}) {detail(err)}, relais par Typefully")
            note = {"date": maintenant().isoformat(timespec="seconds"), "categorie": categorie, "erreur": str(err)[:200]}
            if con is not None:
                con.execute("CREATE TABLE IF NOT EXISTS relais_buffer (date TEXT, categorie TEXT, erreur TEXT)")
                con.execute("INSERT INTO relais_buffer VALUES (:date, :categorie, :erreur)", note)
            if relais is not None:
                relais.append(note)
    return str(typefully()["id"])


ETAT_BUFFER = 12  # heures entre deux lectures : la régie tourne à chaque passage (~140 par jour), Buffer n'en permet que 1 000 par mois


def etat_buffer(con, utc=None):
    """Note dans la table etat_buffer, au plus toutes les 12 h et en une requête : canal X connecté, posts envoyés depuis minuit
    (heure de Madrid, limite de 100 par jour), requêtes restantes sur 30 jours. Retourne True si Buffer a été lu."""
    if not (reglage("buffer_api_key") and CONFIG.get("buffer_canal")):
        return False
    utc = utc or maintenant()
    con.execute("CREATE TABLE IF NOT EXISTS etat_buffer (date TEXT, deconnecte INTEGER, envoyes INTEGER, reste INTEGER, total INTEGER, erreur TEXT)")
    der = con.execute("SELECT max(date) FROM etat_buffer").fetchone()[0]
    if der and datetime.fromisoformat(der) > utc - timedelta(hours=ETAT_BUFFER):
        return False
    madrid = heure_madrid(utc)
    minuit = utc - (madrid - madrid.replace(hour=0, minute=0, second=0, microsecond=0))
    ligne = [utc.isoformat(timespec="seconds"), None, None, None, None, None]
    try:
        d = buffer_api("query($o: OrganizationId!, $c: ChannelId!) { channel(input: {id: $c}) { isDisconnected isLocked } "
                       "posts(first: 100, input: {organizationId: $o, filter: {channelIds: [$c], status: [sent]}}) { edges { node { sentAt via } } } }",
                       {"o": CONFIG["buffer_organisation"], "c": CONFIG["buffer_canal"]})
        ligne[1] = int(bool(d["channel"]["isDisconnected"] or d["channel"]["isLocked"]))
        ligne[2] = sum(datetime.fromisoformat(e["node"]["sentAt"].replace("Z", "+00:00")).replace(tzinfo=None) >= minuit
                       for e in d["posts"]["edges"] if e["node"].get("sentAt") and e["node"].get("via") == "buffer")  # via "network" : tweet d'un autre outil (Typefully)
        ligne[3], ligne[4] = QUOTA_BUFFER.get("reste"), QUOTA_BUFFER.get("total")
    except (OSError, ValueError, KeyError, TypeError, BufferIncertain) as err:
        ligne[5] = f"{err} {detail(err)}"[:200]
    con.execute("INSERT INTO etat_buffer VALUES (?, ?, ?, ?, ?, ?)", ligne)
    con.execute("DELETE FROM etat_buffer WHERE date < ?", ((utc - timedelta(days=30)).isoformat(timespec="seconds"),))
    con.commit()
    return True


def typefully_image(nom, contenu):
    """Envoie une image ; retourne son media_id, ou None si elle n'est pas prête à temps."""
    m = typefully_api("media/upload", {"file_name": nom})
    url = urllib.parse.urlsplit(m["upload_url"])
    # PUT nu : l'URL signée refuse tout en-tête ajouté (urllib ajouterait un Content-Type)
    cnx = http.client.HTTPSConnection(url.netloc, timeout=60)
    cnx.request("PUT", f"{url.path}?{url.query}", contenu)
    if cnx.getresponse().status not in (200, 204):
        return None
    for _ in range(15):
        if typefully_api(f"media/{m['media_id']}").get("status") == "ready":
            return m["media_id"]
        time.sleep(2)
    return None


def publication_immediate(tweet, reponse):
    """X refuse la publication immédiate d'un post qui contient un lien (403 de Typefully) : la réponse (crédit + lien de la
    source) est retirée, l'auteur l'ajoute à la main sur X. Retourne (textes, quand) ; si le tweet lui-même a un lien, tout
    part 2 minutes plus tard."""
    if URL.search(tweet):
        return [x for x in (tweet, reponse) if x], (datetime.now(timezone.utc) + timedelta(minutes=2)).isoformat(timespec="seconds")
    return [tweet], "now"


def orateur(tweet):
    """Qui parle, d'après l'étiquette du 1er tweet : « 🎙️ مؤتمر مورينيو | » et « 🗣️ مورينيو | » donnent « مورينيو »."""
    m = ETIQUETTE.match(tweet.strip())
    return re.sub(r"[^\w\s]", "", m[0]).replace("مؤتمر", "").strip() if m else ""


DIRECT = ("Marca", "AS")  # conférence en direct : chaque article de ces journaux (une déclaration forte) devient un tweet


def medias_thread(t, couvertures, dossier_couv):
    """Identifiants Typefully des photos de l'article source (à remplacer dans Typefully avant la publication), sinon de sa
    couverture. Une photo refusée est passée ; les autres erreurs remontent à l'envoi du thread."""
    medias = []
    for i, url in enumerate(images_thread(t)):
        try:
            medias.append(typefully_image(*telecharger_image(url, f"{t['article_id']}-{i}")))
        except (OSError, ValueError) as err:
            print(f"  ! Typefully : image de l'article refusée ({err})")
    medias = [m for m in medias if m]
    if "?joueur#" in ((t["lien"] if "lien" in t.keys() else "") or ""):  # interview tirée d'un direct : sa photo, sinon rien, jamais la couverture (3 déc.)
        return medias
    couv = couvertures.get(t["article_id"])
    if not medias and not couv:  # pas de couverture d'avance pour un article avec image : faite à la demande
        from couvertures import generer_couvertures
        couv = generer_couvertures([t], dossier_couv.parent, menage=False).get(t["article_id"])
    if not medias and couv:
        medias = [m for m in [typefully_image(couv, (dossier_couv / couv).read_bytes())] if m]
    return medias


def ecarter(con, article_id, motif):
    """Tweet jamais déposé dans Typefully (« sans ») : rien à relire ni à supprimer à la main."""
    con.execute("UPDATE posts SET typefully = 'sans', statut = ?, envoye = ? WHERE article_id = ?",
                (f"bloqué : {motif}", maintenant().isoformat(timespec="seconds"), article_id))
    con.commit()


def opinions_retenues(utc=None):
    """Opinions retenues (pas envoyées à Typefully) : règle du plan, selection.au_repos."""
    from selection import au_repos
    return au_repos(utc)


def heure_opinion(con):
    """Heure de sortie d'une opinion (5 déc.) : ecart_opinions_minutes après la précédente si elle n'est pas encore sortie,
    sinon tout de suite (prochain créneau de la file). Deux opinions d'une même heure fixe ne sortent plus à 5 min d'écart."""
    con.execute("CREATE TABLE IF NOT EXISTS heures_opinions (quand TEXT)")
    derniere = con.execute("SELECT max(quand) FROM heures_opinions").fetchone()[0]
    suivante = datetime.fromisoformat(derniere) + timedelta(minutes=CONFIG.get("ecart_opinions_minutes", 0)) if derniere else None
    return suivante if suivante and suivante > maintenant() else maintenant()


def vers_typefully(con, couvertures, dossier_couv):
    """Dépose les nouveaux tweets dans Typefully, avec la photo de l'article source (sinon la couverture) et le crédit en
    réponse : au prochain créneau libre de sa file (publiés seuls, le plus ancien d'abord) si "typefully_publish_at" vaut
    "next-free-slot" dans config.json, sinon en brouillons à publier à la main."""
    connexion_posts(con)
    if not reglage("typefully_api_key") or not CONFIG.get("typefully_social_set"):
        print("  ! Typefully : TYPEFULLY_API_KEY ou typefully_social_set manquant, dépôt ignoré")
        return 0
    visuel_liste(con)  # le visuel du club d'abord : il sort avant la liste en texte
    visuel_onze(con)
    visuel_tirage(con)
    n, plafond, echec = 0, False, None
    import conference
    from calendrier import direct_actif
    session = conference.session_recente()
    suivie = session if session and session.get("journal") else None  # conférence commencée : journal choisi
    # direct lancé, conférence pas encore commencée (ou conference.json pas encore poussé) : seuls les articles de conférence
    # de Marca/AS lui sont laissés, les autres nouvelles partent
    attente = bool(session and not session.get("fini") and not session.get("journal")) or (
        (session is None or session.get("fini")) and direct_actif("conference_direct.yml"))
    direct = conference.en_direct()
    recap_retenu = direct or attente or conference.recap_attend_direct()  # le récapitulatif part après le direct
    retenir = opinions_retenues()
    hors = set(session.get("vus", [])) - set(session.get("liens", [])) if session else set()  # jugés hors conférence par le direct
    quota_bas = quota_typefully_bas()
    deja_direct = (session.get("tweets") or []) if session else []  # déclarations déjà tweetées par le direct
    for t in con.execute("SELECT t.article_id, t.tweet, t.reponse, t.date AS cree, a.* FROM posts t JOIN articles a ON a.id = t.article_id"
                         " WHERE t.typefully IS NULL ORDER BY (a.section = 'actus' OR a.mode = 'info') DESC, t.article_id LIMIT ?", (CONFIG.get("max_threads", 10),)).fetchall():
        tweet, reponse = t["tweet"], t["reponse"]
        conf = t["mode"] == "conference" or est_conference(tweet)  # l'étiquette compte aussi : le tri a pu dire « info »
        # récapitulatif de conférence tiré d'un direct, Marca après le match, AS avant (choix du 28 nov.) : traité comme celui du club,
        # jamais laissé au direct ni écarté en doublon de ses déclarations ; il attend seulement la fin du direct
        recap = bool(conference.RECAP.search(t["lien"] or ""))
        if recap and recap_retenu:
            continue
        # conférence suivie en direct (conference.py) : ses articles sont tweetés par le direct, l'autre journal est ignoré
        # conférence du Real seulement : « 🎙️ » ou l'entraîneur nommé ; l'adversaire (« 🗣️ ريال سوسيداد », Matarazzo, 1er déc.)
        # n'est jamais dans le direct, il part comme une nouvelle
        du_real = est_conference(tweet) or CONFIG.get("entraineur", "mourinho") in plat(f"{t['titre_original'] if 'titre_original' in t.keys() else ''} {t['lien']}")
        if (suivie or direct or attente) and conf and du_real and t["journal"] in DIRECT and t["lien"] not in hors and not recap:
            if (direct or attente) and (not suivie or (t["journal"] == suivie["journal"] and t["lien"] not in suivie["liens"])):
                continue  # le direct va le tweeter ; repris après le direct s'il l'a manqué
            if t["lien"] in suivie["liens"] or t["journal"] != suivie["journal"]:
                motif = "publiée en direct" if t["lien"] in suivie["liens"] else f"conférence suivie sur {suivie['journal']}"
                print(f"  Typefully : article {t['article_id']} écarté ({motif})")
                ecarter(con, t["article_id"], motif)
                continue
        elif direct and not est_officiel(t) and not est_liste(tweet) and not est_apres_match(tweet):
            # la liste et les déclarations d'après-match (« 🗣️ بعد المباراة ») partent dès qu'elles sortent
            # la conférence d'abord : la file Typefully publie toutes les 5 min, une nouvelle y sortirait au milieu du direct ;
            # retenue, elle part au premier passage après le direct (le récapitulatif du club attend, lui, sa page complète)
            continue
        # une nouvelle part tout de suite ; une opinion attend le prochain créneau de la file (toutes les 5 min, 24 h sur 24)
        nouvelle = est_nouvelle(t)
        if retenir and not nouvelle:
            continue
        if quota_bas and not nouvelle:  # la réserve du mois va aux nouvelles, au direct et aux conférences
            if maintenant() - datetime.fromisoformat(t["cree"]) > timedelta(hours=24):  # pas de vieilles opinions au retour du quota
                ecarter(con, t["article_id"], "quota Typefully")
            continue
        if not (est_officiel(t) or recap):  # « officiel » réservé au site du club : la presse passe en خبر au lieu d'être bloquée
            tweet = re.sub(r"^\s*✅\s*رسميًا\s*\|", "📰 خبر |", tweet)  # (arbitre désigné, Defensa Central, 1er déc.)
        motifs = controler_post(con, t["article_id"], tweet, est_officiel(t) or recap, deja_direct if conf else ())
        if est_compo(tweet) and not t["image"] and "\n" not in tweet.strip():  # ni graphique ni onze écrit : rien qu'un titre, écarté (5 déc.)
            print(f"  Typefully : article {t['article_id']} écarté (image de la composition introuvable)")
            ecarter(con, t["article_id"], "image de la composition introuvable")
            continue
        doublon = next((m for m in motifs if m.startswith("doublon")), None)
        if doublon:  # confirmé par Claude : pas de brouillon à supprimer à la main
            print(f"  Typefully : article {t['article_id']} écarté ({doublon})")
            ecarter(con, t["article_id"], doublon)
            continue
        if a_regrouper(con, t, tweet, nouvelle, motifs):  # compte comme publiée : la même nouvelle d'un autre média est un doublon
            con.execute("UPDATE posts SET typefully = 'regroupé', statut = 'regroupé', envoye = ? WHERE article_id = ?",
                        (maintenant().isoformat(timespec="seconds"), t["article_id"]))
            con.commit()
            print(f"  Typefully : article {t['article_id']} gardé pour « على هامش اليوم »")
            continue
        terrain = None  # composition officielle : le texte part avec l'image des titulaires à leur place (onze.py, choix du 4 déc.)
        if est_onze(tweet) and not motifs:
            import onze
            terrain = onze.image(dossier_couv)
            if not terrain and onze.attendre():
                continue  # positions pas encore confirmées : repris au passage suivant ; au coup d'envoi, il part sans image
        tirage = est_tirage(t, tweet)
        quand = CONFIG.get("typefully_publish_at_actus") if nouvelle else None
        sortie = None if nouvelle or motifs else heure_opinion(con)
        if sortie and sortie > maintenant():  # opinion précédente pas encore sortie : celle-ci attend son heure dans Typefully
            quand = sortie.replace(tzinfo=timezone.utc).isoformat(timespec="seconds")
        if quand == "now" and not motifs and not (est_liste(tweet) or est_onze(tweet)) and con.execute(  # liste et onze n'attendent jamais
                "SELECT count(*) FROM posts WHERE statut = 'immédiat' AND envoye >= strftime('%Y-%m-%dT%H:%M:%S', 'now', '-1 hour')"
        ).fetchone()[0] >= CONFIG.get("max_publications_heure", 8):
            plafond = True  # reporté au passage suivant, sans être bloqué
            continue
        try:
            if quand == "now" and not motifs:
                textes, quand = publication_immediate(tweet, reponse)
            else:
                textes = [x for x in (tweet, reponse) if x]

            def par_typefully():
                # la liste et le onze partent en texte seul ; le visuel du club a son propre post (visuel_liste, visuel_onze)
                if est_liste(tweet) or est_onze(tweet) or tirage:
                    medias = [m for m in [terrain and typefully_image(terrain.name, terrain.read_bytes())] if m]
                else:
                    medias = medias_thread(t, couvertures, dossier_couv)
                posts = [{"text": x} for x in textes]  # le crédit part en réponse au tweet
                if medias:
                    posts[0]["media_ids"] = medias
                titre = (f"⛔ {', '.join(motifs)} | " if motifs else "") + t["titre"]
                corps = {"draft_title": titre[:500], "platforms": {"x": {"enabled": True, "posts": posts}}}
                if not motifs and (quand or CONFIG.get("typefully_publish_at")):  # bloqué : simple brouillon, publié à la main
                    corps["publish_at"] = quand or CONFIG["typefully_publish_at"]
                return typefully_api("drafts", corps)
            categorie = ("liste" if est_liste(tweet) else "compo" if est_compo(tweet) else "conference" if conf
                         else "declaration" if tweet.lstrip().startswith("🗣") else "nouvelle" if nouvelle else None)
            urls = [] if est_liste(tweet) or est_onze(tweet) or tirage else images_thread(t)
            # Buffer : tweet seul publié tout de suite, avec les photos de l'article (Buffer va les chercher à leur adresse) ;
            # sans photo, Typefully fait une couverture sur le disque, sans adresse publique : Typefully (sauf liste, interview
            # tirée d'un direct, déclaration 🗣️ et conférence 🎙️, qui partent sans image par Buffer : choix du 3 déc., hors quota Typefully)
            if categorie and not motifs and quand == "now" and len(textes) == 1 and (
                    urls or est_liste(tweet) or tirage or (est_onze(tweet) and not terrain) or categorie in ("declaration", "conference") or "?joueur#" in (t["lien"] or "")):
                ident = publier_x(categorie, textes[0], urls, par_typefully, con)
            else:
                ident = str(par_typefully()["id"])
        except (OSError, KeyError, ValueError) as err:  # réseau, clé refusée... : repris au prochain passage
            # Typefully explique son refus dans le corps de la réponse ; un tweet refusé ne bloque plus les suivants
            raison = detail(err)
            print(f"  ! Typefully : envoi impossible pour l'article {t['article_id']} ({err}) {raison}, repris au prochain passage")
            echec = f"{err} {raison}"
            continue
        statut = f"bloqué : {', '.join(motifs)}" if motifs else ("immédiat" if quand == "now" else "file")
        if motifs:
            print(f"  ! Typefully : article {t['article_id']} mis en brouillon ({', '.join(motifs)})")
        con.execute("UPDATE posts SET typefully = ?, statut = ?, envoye = ? WHERE article_id = ?",
                    (ident, statut, maintenant().isoformat(timespec="seconds"), t["article_id"]))
        if sortie:
            con.execute("INSERT INTO heures_opinions VALUES (?)", (sortie.isoformat(timespec="seconds"),))
        con.commit()
        n += 1
    if plafond:
        print(f"  ! Typefully : plafond de {CONFIG.get('max_publications_heure', 8)} publications immédiates par heure atteint,"
              " la suite au prochain passage")
    if n or echec:  # panne seulement si rien n'est passé : un tweet refusé seul ne l'est pas
        noter(con, "Typefully", None if n else echec)
    return n


def bright_data_api(chemin, corps=None):
    """Appel à l'API Web Scraper de Bright Data."""
    options = ["-H", f"Authorization: Bearer {reglage('brightdata_api_token')}"]
    if corps is not None:
        options += ["-H", "Content-Type: application/json", "-d", json.dumps(corps)]
    return json.loads(curl(f"https://api.brightdata.com/datasets/v3/{chemin}", *options, delai=120))


def visuel_bright_data(depuis, mots=CONVOCADOS):
    """Secours de visuel_convocation quand X refuse sa page d'intégration : mêmes posts lus par Bright Data (1 à 2 min,
    une quinzaine de posts facturés). (id du post, image) ou None."""
    jour = maintenant()
    posts = bright_data_api(
        "scrape?dataset_id=gd_lwxkxvnf1cynvib9co&type=discover_new&discover_by=profile_url&format=json",
        {"input": [{"url": "https://x.com/realmadrid", "num_of_posts": 20, "start_date": f"{depuis:%Y-%m-%d}",
                    "end_date": f"{jour + timedelta(days=1):%Y-%m-%d}"}]})
    if isinstance(posts, dict):  # pas fini en 1 min : snapshot à attendre
        snap = posts["snapshot_id"]
        for _ in range(12):
            time.sleep(10)
            if bright_data_api(f"progress/{snap}").get("status") in ("ready", "failed"):
                break
        posts = bright_data_api(f"snapshot/{snap}?format=json")
    trouves = sorted((p for p in posts if isinstance(p, dict) and p.get("photos") and p.get("id")
                      and (p.get("date_posted") or "") >= depuis.isoformat()
                      and du_mot(p.get("description"), mots)), key=lambda p: p["date_posted"])
    return (str(trouves[-1]["id"]), trouves[-1]["photos"][0] + "?name=orig") if trouves else None


def fenetre_convocation(heures=72, maintenant=maintenant):
    """Début de la fenêtre où le club peut publier la convocation du prochain match de matchs.json : 72 h avant le coup
    d'envoi (Supercoupe à l'étranger : liste publiée avant le voyage, environ 48 h avant), jamais avant la fin du match
    précédent (coup d'envoi + 8 h, choix de l'utilisateur du 24 nov.). None hors fenêtre."""
    from calendrier import lire_matchs
    try:
        debuts = sorted(datetime.fromisoformat(m["debut"]) for m in lire_matchs())
    except (OSError, ValueError, KeyError):
        return None
    now = maintenant()
    prochain = next((d for d in debuts if d > now), None)
    if not prochain:
        return None
    debut = max([prochain - timedelta(hours=heures)] + [d + timedelta(hours=8) for d in debuts if d < prochain])
    return debut if now >= debut else None


def fenetre_onze(maintenant=maintenant):
    """Début de la recherche du visuel du onze : de 1 h 20 à 55 min avant le coup d'envoi d'un match de matchs.json (le club
    le publie vers 1 h avant ; choix de l'utilisateur du 4 déc.). None hors fenêtre."""
    from calendrier import lire_matchs
    try:
        debuts = [datetime.fromisoformat(m["debut"]) for m in lire_matchs()]
    except (OSError, ValueError, KeyError):
        return None
    now = maintenant()
    return next((d - timedelta(minutes=80) for d in debuts if d - timedelta(minutes=80) <= now <= d - timedelta(minutes=55)), None)


def visuel_club(con, table, cle, debut, mots, texte, categorie, minutes):
    """Post du visuel d'un post de @realmadrid (image du dernier post avec un des `mots`, publié après `debut`) avec la ligne
    `texte`, une fois par match (table `table`). Une vérification toutes les `minutes` au plus (0 : à chaque passage) : la page
    d'intégration de X, et Bright Data seulement si X refuse."""
    con.execute(f"CREATE TABLE IF NOT EXISTS {table} (tweet_id TEXT PRIMARY KEY, typefully TEXT, envoye TEXT)")
    if not debut or con.execute(f"SELECT 1 FROM {table} WHERE envoye >= ?", (debut.isoformat(),)).fetchone():
        return  # hors fenêtre, ou visuel de ce match déjà publié
    con.execute("CREATE TABLE IF NOT EXISTS verif_convocation (cle TEXT PRIMARY KEY, dernier TEXT)")
    dernier = con.execute("SELECT dernier FROM verif_convocation WHERE cle = ?", (cle,)).fetchone()
    if minutes and dernier and dernier[0] > (maintenant() - timedelta(minutes=minutes)).isoformat():
        return
    con.execute("INSERT OR REPLACE INTO verif_convocation VALUES (?, ?)", (cle, maintenant().isoformat(timespec="seconds")))
    con.commit()
    try:
        trouve = visuel_convocation(debut, mots)
    except (OSError, ValueError, KeyError) as err:  # refus de X (429) ou page changée : Bright Data en plan B
        print(f"  ! visuel du club ({cle}) : page d'intégration de X refusée ({err}), recherche par Bright Data")
        try:
            trouve = visuel_bright_data(debut, mots)
        except Exception as err2:  # noqa: BLE001 - Bright Data en panne ou quota épuisé : vérification suivante
            print(f"  ! visuel du club ({cle}) : Bright Data aussi en échec ({err2})")
            return
    if not trouve or con.execute(f"SELECT 1 FROM {table} WHERE tweet_id = ?", (trouve[0],)).fetchone():
        return

    def par_typefully():
        media = typefully_image(*telecharger_image(trouve[1], f"{cle}-{trouve[0]}"))
        if not media:  # image pas prête chez Typefully : sans elle, ce post n'a pas lieu d'être
            raise ValueError("image pas prête")
        return typefully_api("drafts", {"draft_title": f"{texte.splitlines()[0]} (visuel du club)", "publish_at": "now",
                                        "platforms": {"x": {"enabled": True, "posts": [{"text": texte, "media_ids": [media]}]}}})
    try:
        ident = publier_x(categorie, texte, [trouve[1]], par_typefully, con)
    except (OSError, KeyError, ValueError) as err:  # repris au passage suivant
        print(f"  ! Typefully : visuel du club ({cle}) non envoyé ({err})")
        return
    con.execute(f"INSERT INTO {table} VALUES (?, ?, ?)", (trouve[0], ident, maintenant().isoformat(timespec="seconds")))
    con.commit()
    print(f"  Typefully : visuel du club ({cle}) publié")


def visuel_liste(con):
    """Visuel « convocados » de @realmadrid avec une ligne, publié dès que le club le sort, une fois par match ; la liste en
    texte a son propre post (« 📝 القائمة »). Une vérification par quart d'heure (quelques minutes de retard ne gênent pas,
    choix de l'utilisateur du 24 nov. ; 14 min et non 15 : les passages dérivent de quelques secondes)."""
    con.execute("DROP TABLE IF EXISTS convocations")  # ancienne version (recherche par Bright Data, 23 nov.)
    con.execute("DROP TABLE IF EXISTS secours_convocation")
    con.execute("DROP TABLE IF EXISTS pause_x")  # versions du 24 nov. matin
    visuel_club(con, "visuels_convocation", "visuel", fenetre_convocation(), CONVOCADOS, "📋 قائمة ريال مدريد\n\n#ريال_مدريد", "liste", 14)


def visuel_onze(con):
    """Visuel du onze de @realmadrid avec une ligne, une fois par match ; la composition en texte a son propre post
    (« 📋 التشكيلة »). Vérifié à chaque passage de sa fenêtre courte (fenetre_onze) : le visuel ne doit pas arriver en retard."""
    visuel_club(con, "visuels_onze", "onze", fenetre_onze(), ONZE, "📋 التشكيلة الرسمية لريال مدريد\n\n#ريال_مدريد", "compo", 0)


ANNONCE_TIRAGE = "/el-real-madrid-conocera-"  # annonce du club le matin du tirage (« a partir de las 13:00 h », 4 déc.)


def heure_tirage(texte, publie):
    """Début du tirage en UTC, lu dans l'annonce du club (« a partir de las 13:00 h » : heure de Madrid, le jour de
    l'annonce), ou None."""
    m = re.search(r"\b([01]?\d|2[0-3])[:.]([0-5]\d) ?h\b", texte or "")
    if not m or not publie:
        return None
    utc = datetime.fromisoformat(publie).replace(tzinfo=None)
    decalage = heure_madrid(utc) - utc  # heure de Madrid -> UTC (sans tzdata sous Windows)
    return heure_madrid(utc).replace(hour=int(m[1]), minute=int(m[2]), second=0, microsecond=0) - decalage


def noter_heure_tirage(con, texte, publie):
    """Garde l'heure du tirage annoncée par le club : le visuel du club est cherché à partir d'elle (fenetre_tirage)."""
    debut = heure_tirage(texte, publie)
    con.execute("CREATE TABLE IF NOT EXISTS heures_tirage (debut TEXT PRIMARY KEY)")
    if debut:
        con.execute("INSERT OR IGNORE INTO heures_tirage VALUES (?)", (debut.isoformat(timespec="seconds"),))
        con.commit()
    return debut


def fenetre_tirage(con, maintenant=maintenant):
    """Début de la recherche du visuel du tirage, tant que le post « 🚨 » du tirage a moins de 2 h : l'heure du tirage
    annoncée par le club le matin (13:00 à Madrid, visuel du club à 13:26, le 4 déc.), sinon 1 h avant notre post (le club
    le sort souvent avant nous : 12:26 contre 12:30 pour sa page). Une heure annoncée après notre post (autre jour) est
    ignorée. None sans post du tirage."""
    depuis = (maintenant() - timedelta(hours=2)).isoformat(timespec="seconds")
    lignes = con.execute("SELECT p.envoye, p.tweet, a.* FROM posts p JOIN articles a ON a.id = p.article_id"
                         " WHERE p.statut IN ('immédiat', 'file') AND p.envoye >= ? ORDER BY p.envoye DESC", (depuis,)).fetchall()
    envoi = next((r["envoye"] for r in lignes if est_tirage(r, r["tweet"])), None)
    if not envoi:
        return None
    envoi = datetime.fromisoformat(envoi)
    con.execute("CREATE TABLE IF NOT EXISTS heures_tirage (debut TEXT PRIMARY KEY)")
    debut = con.execute("SELECT max(debut) FROM heures_tirage WHERE debut BETWEEN ? AND ?",
                        ((envoi - timedelta(hours=12)).isoformat(timespec="seconds"), envoi.isoformat(timespec="seconds"))).fetchone()[0]
    return datetime.fromisoformat(debut) if debut else envoi - timedelta(hours=1)


def visuel_tirage(con):
    """Visuel du tirage de @realmadrid (« 🆚 Nuestro rival será el @RealAvilaCF », 4 déc.) avec une ligne, après le post
    « 🚨 » en texte seul (choix de l'utilisateur du 5 déc.). Une vérification par 10 min : Bright Data si X refuse."""
    visuel_club(con, "visuels_tirage", "tirage", fenetre_tirage(con), ("rival",), "🆚 منافس ريال مدريد في القرعة\n\n#ريال_مدريد",
                "nouvelle", 10)


PROMPT_NOMS_MATCH = """Traduis en arabe chaque valeur de cet objet JSON (noms d'équipes, compétition, tour, stade), dans la
graphie que le public arabe du football utilise : Athletic Club -> أتلتيك بلباو, Real Sociedad -> ريال سوسيداد, La Liga -> الليغا,
UEFA Champions League -> دوري أبطال أوروبا, Copa del Rey -> كأس ملك إسبانيا, Octavos de final -> ثمن النهائي, San Mamés -> سان ماميس.
Réponds UNIQUEMENT avec un tableau JSON qui contient ce seul objet (mêmes clés, valeurs traduites), sans texte autour : [{{...}}]

{noms}
"""


def heures_arabes(utc):
    """(ville, heure locale) du coup d'envoi à Madrid et dans les capitales arabes (sans tzdata, absent sous Windows)."""
    def dernier(mois, jour):  # dernier jour de semaine `jour` (lundi 0) du mois, avril ou octobre
        d = datetime(utc.year, mois, 30 if mois == 4 else 31)
        return d - timedelta(days=(d.weekday() - jour) % 7)
    caire = 3 if dernier(4, 4) <= utc < dernier(10, 3) + timedelta(days=1) else 2  # heure d'été égyptienne (avril-octobre)
    # shortcut: le Maroc passe à UTC+0 pendant le ramadan, ignoré ; à ajouter si un match tombe pendant le ramadan
    return [("مدريد", heure_madrid(utc)), ("الدار البيضاء", utc + timedelta(hours=1)), ("الجزائر · تونس", utc + timedelta(hours=1)),
            ("القاهرة", utc + timedelta(hours=caire)), ("الرياض · بغداد", utc + timedelta(hours=3)), ("دبي", utc + timedelta(hours=4))]


JOURS_AR = ("الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد")
MOIS_AR = ("يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر")


def texte_jour_de_match(m, ar, titre="🗓️ يوم المباراة", date=False):
    """Fiche d'un match : compétition et journée, affiche, stade, (date,) heure à Madrid et dans les capitales arabes.
    « 🗓️ يوم المباراة » le jour du match ; « 📅 تحدد الموعد » avec la date pour la suite d'un tirage."""
    debut = datetime.fromisoformat(m["debut"])
    etape = f" - {ar['tour']}" if ar.get("tour") else f" - الجولة {m['journee']}" if m.get("journee") else ""
    lignes = [f"{titre} | {ar.get('competition') or 'ريال مدريد'}{etape}", "", f"{ar['domicile']} 🆚 {ar['exterieur']}"]
    if ar.get("stade"):
        lignes.append(f"🏟️ {ar['stade']}")
    jour = heure_madrid(debut).date()
    if date:
        lignes.append(f"🗓️ {JOURS_AR[jour.weekday()]} {jour.day} {MOIS_AR[jour.month - 1]}")
    lignes += ["", "⏰ توقيت المباراة:"] + [f"▪️ {v} {h:%H:%M}" + (f" ({JOURS_AR[h.weekday()]})" if h.date() != jour else "")
                                            for v, h in heures_arabes(debut)]  # après minuit : le jour est précisé
    return "\n".join(lignes + ["", "#ريال_مدريد"])


def noms_match(m):
    """Noms arabes des équipes, de la compétition, du tour et du stade d'un match du calendrier (modèle léger)."""
    domicile, _, exterieur = m["match"].partition(" vs ")
    noms = {k: v for k, v in {"domicile": domicile, "exterieur": exterieur, "competition": m.get("competition"),
                              "tour": m.get("tour"), "stade": m.get("stade")}.items() if v}
    ar = extraire_json(appeler_claude(PROMPT_NOMS_MATCH.format(noms=json.dumps(noms, ensure_ascii=False)), CONFIG.get("modele_tri", "haiku")))[0]
    if not isinstance(ar, dict) or not ar.get("domicile") or not ar.get("exterieur"):
        raise ValueError(f"noms illisibles ({str(ar)[:80]})")
    return ar


def jour_de_match(con, utc=None):
    """« 🗓️ يوم المباراة » au premier passage à partir de 6 h (heure de Madrid) le jour d'un match de matchs.json à l'heure
    fixée, une fois par match (choix de l'utilisateur du 5 déc. : une seule publication, en texte : le visuel du club sort
    vers 10 h 30). Noms traduits par le modèle léger ; publié tout de suite."""
    from calendrier import lire_matchs
    utc = utc or maintenant()
    madrid = heure_madrid(utc)
    if not 6 <= madrid.hour < 12 or not reglage("typefully_api_key") or not CONFIG.get("typefully_social_set"):
        return 0
    m = next((m for m in lire_matchs() if m.get("heure_fixee") and datetime.fromisoformat(m["debut"]) > utc
              and heure_madrid(datetime.fromisoformat(m["debut"])).date() == madrid.date()), None)
    con.execute("CREATE TABLE IF NOT EXISTS jours_match (debut TEXT PRIMARY KEY, typefully TEXT)")
    if not m or con.execute("SELECT 1 FROM jours_match WHERE debut = ?", (m["debut"],)).fetchone():
        return 0
    try:
        tweet = texte_jour_de_match(m, noms_match(m))
        ident = publier_x("nouvelle", tweet, con=con, typefully=lambda: typefully_api("drafts", {
            "draft_title": f"يوم المباراة {m['match']}", "publish_at": "now", "platforms": {"x": {"enabled": True, "posts": [{"text": tweet}]}}}))
    except (OSError, ValueError, KeyError, IndexError, AttributeError, ErreurClaude) as err:  # repris au passage suivant, jusqu'à midi
        print(f"  ! jour de match : envoi impossible ({err}) {detail(err)}, repris au prochain passage")
        noter(con, "Jour de match", f"{err} {detail(err)}")
        return 0
    con.execute("INSERT INTO jours_match VALUES (?, ?)", (m["debut"], ident))
    con.commit()
    noter(con, "Jour de match")
    return 1


# compétition d'un tirage, d'après le lien et les titres (texte passé par plat) ou notre tweet en arabe ; copa del rey avant supercopa
COMPETITIONS_TIRAGE = (("Copa del Rey", r"copa[ -]del[ -]rey|كأس (ال)?ملك"), ("Champions League", r"champions|أبطال أوروبا|دوري الأبطال"),
                       ("Supercopa de España", r"supercopa|السوبر"))
PHASE_LIGUE = re.compile(r"fase[ -](de[ -])?liga|league[ -]phase|phase[ -]de[ -]ligue|مرحلة الدوري")  # 8 adversaires d'un coup : pas de suite
ATTENTE_SUITE = timedelta(weeks=3)
SUITE_DEPUIS = "2026-12-06T00:00:00"  # tirages d'avant la mise en service terminés (Ávila : pas de suite, choix du 6 déc.)


def tirages_en_attente(con, utc, fenetre=ATTENTE_SUITE):
    """[(post du tirage, compétition)] : tweets « 🚨 » de tirage envoyés dans la `fenetre` (et après SUITE_DEPUIS), à une
    compétition reconnue, hors phase de ligue, sans suite terminée. Lu par suite_tirage et par le tableau de bord."""
    con.execute("CREATE TABLE IF NOT EXISTS suites_tirage (article_id INTEGER, debut TEXT, typefully TEXT, PRIMARY KEY (article_id, debut))")
    cur = con.cursor()
    cur.row_factory = sqlite3.Row  # le tableau de bord ouvre la base sans row_factory
    lignes = cur.execute("SELECT p.envoye, p.tweet, p.typefully AS ident, a.* FROM posts p JOIN articles a ON a.id = p.article_id"
                         " WHERE p.statut IN ('immédiat', 'file') AND p.envoye >= ? ORDER BY p.envoye",
                         (max((utc - fenetre).isoformat(timespec="seconds"), SUITE_DEPUIS),)).fetchall()
    finis = {r[0] for r in con.execute("SELECT article_id FROM suites_tirage WHERE debut = 'fini'")}
    tirages = []
    for r in lignes:
        if r["id"] in finis or not est_tirage(r, r["tweet"]):
            continue
        source = plat(" ".join(str(r[k] or "") for k in ("titre_original", "chapeau", "lien")))
        # le lien et les titres d'origine d'abord : notre tweet, rédigé, peut citer une autre compétition
        comp = next((c for texte in (source, r["tweet"]) for c, motif in COMPETITIONS_TIRAGE if re.search(motif, texte)), None)
        if comp and not PHASE_LIGUE.search(source + " " + r["tweet"]):
            tirages.append((r, comp))
    return tirages


def suite_tirage(con, utc=None, page=None):
    """« 📅 تحدد الموعد » en réponse au tweet « 🚨 » d'un tirage, dès que l'heure du match tiré est fixée sur la page calendrier
    du club (lue en entier, pas les 5 matchs de matchs.json), un post par match (aller et retour : deux), abandon au bout de
    3 semaines ; phase de ligue de la Ligue des champions exclue (choix de l'utilisateur du 6 déc.). Page lue au plus toutes les
    3 h, et seulement si un tirage attend sa suite. Réponse par Typefully (Buffer ne sait pas répondre). Retourne le nombre publié."""
    import calendrier
    utc = utc or maintenant()
    tirages = tirages_en_attente(con, utc)
    if not tirages or not reglage("typefully_api_key") or not CONFIG.get("typefully_social_set"):
        return 0
    if page is None:
        con.execute("CREATE TABLE IF NOT EXISTS verif_convocation (cle TEXT PRIMARY KEY, dernier TEXT)")
        dernier = con.execute("SELECT dernier FROM verif_convocation WHERE cle = 'suite_tirage'").fetchone()
        if dernier and dernier[0] > (utc - timedelta(hours=3)).isoformat():
            return 0
        con.execute("INSERT OR REPLACE INTO verif_convocation VALUES ('suite_tirage', ?)", (utc.isoformat(timespec="seconds"),))
        con.commit()
        try:
            page = lire_page(calendrier.URL)
        except OSError as err:
            print(f"  ! suite du tirage : calendrier du club illisible ({err})")
            return 0
    n = 0
    for r, comp in tirages:
        matchs = [m for m in calendrier.prochains(page, datetime.fromisoformat(r["envoye"]), n=100) if m.get("competition") == comp]
        if not matchs:
            continue  # match pas encore au calendrier du club
        groupe = [m for m in matchs if (m.get("journee"), m.get("tour")) == (matchs[0].get("journee"), matchs[0].get("tour"))][:2]  # aller, retour
        faits = {d for (d,) in con.execute("SELECT debut FROM suites_tirage WHERE article_id = ?", (r["id"],))}
        url = con.execute("SELECT url FROM liens_x WHERE typefully = ?", (r["ident"],)).fetchone()
        for m in [m for m in groupe if m["heure_fixee"] and m["debut"] not in faits and datetime.fromisoformat(m["debut"]) > utc]:
            if not url:
                print(f"  suite du tirage : adresse X du tweet du tirage (article {r['id']}) pas encore relevée, repris plus tard")
                break
            try:
                tweet = texte_jour_de_match(m, noms_match(m), "📅 تحدد الموعد", date=True)
                ident = str(typefully_api("drafts", {"draft_title": f"تحدد الموعد {m['match']}", "publish_at": "now", "platforms": {"x": {
                    "enabled": True, "posts": [{"text": tweet}], "settings": {"reply_to_url": url[0]}}}})["id"])
            except (OSError, ValueError, KeyError, IndexError, AttributeError, ErreurClaude) as err:  # repris à la lecture suivante
                print(f"  ! suite du tirage : envoi impossible ({err}) {detail(err)}")
                noter(con, "Suite du tirage", f"{err} {detail(err)}")
                break
            con.execute("INSERT INTO suites_tirage VALUES (?, ?, ?)", (r["id"], m["debut"], ident))
            faits.add(m["debut"])
            n += 1
            noter(con, "Suite du tirage")
        if faits and all(m["debut"] in faits for m in groupe):  # tous les matchs vus sont annoncés : plus de lecture pour ce tirage
            con.execute("INSERT OR IGNORE INTO suites_tirage VALUES (?, 'fini', NULL)", (r["id"],))
        con.commit()
    return n


def graph_lire(chemin, **params):
    with urllib.request.urlopen(GRAPH + chemin + "?" + urllib.parse.urlencode(params), timeout=60) as rep:
        return json.load(rep)


def jeton_permanent(app_id, app_secret, jeton_court, page):
    """Jeton de Page qui n'expire pas, à partir d'un jeton utilisateur de courte durée (celui de l'Explorateur de l'API
    Graph, valable 1 à 2 heures) : il est échangé contre un jeton utilisateur de 60 jours, dont les jetons de Page
    sont permanents. Vérifie qu'il n'expire pas et qu'il a le droit de publier."""
    long = graph_lire("oauth/access_token", grant_type="fb_exchange_token", client_id=app_id, client_secret=app_secret,
                      fb_exchange_token=jeton_court)["access_token"]
    pages = {str(p["id"]): p for p in graph_lire("me/accounts", fields="id,name,access_token", limit=100, access_token=long)["data"]}
    if str(page) not in pages:
        raise ValueError(f"la Page {page} n'est pas gérée par ce compte (Pages trouvées : {', '.join(pages) or 'aucune'})")
    jeton = pages[str(page)]["access_token"]
    infos = graph_lire("debug_token", input_token=jeton, access_token=f"{app_id}|{app_secret}")["data"]
    if infos.get("expires_at") or "pages_manage_posts" not in infos.get("scopes", []):
        raise ValueError(f"jeton inutilisable : expire le {infos.get('expires_at')}, permissions {infos.get('scopes')}")
    return jeton, pages[str(page)]["name"]


def retirer(con, article_id):
    """Retire la publication d'un article : supprime le post de la Page Facebook et donne l'adresse du tweet X à supprimer
    à la main (Typefully ne supprime pas un tweet déjà publié). Retourne les lignes à afficher."""
    lignes = []
    connexion_page(con)
    fb = con.execute("SELECT post FROM page_facebook WHERE article_id = ?", (article_id,)).fetchone()
    if fb and fb[0] and not fb[0].startswith("bloqu"):
        req = urllib.request.Request(f"{GRAPH}{fb[0]}?" + urllib.parse.urlencode({"access_token": reglage("facebook_page_token")}),
                                     method="DELETE")
        with urllib.request.urlopen(req, timeout=60) as rep:
            lignes.append(f"Facebook : post {fb[0]} supprimé ({json.load(rep)})")
    else:
        lignes.append("Facebook : aucun post connu pour cet article (publié avant l'enregistrement des numéros, ou jamais publié)")
    connexion_posts(con)
    th = con.execute("SELECT typefully FROM posts WHERE article_id = ?", (article_id,)).fetchone()
    if th and th[0] and th[0].startswith("buffer:"):  # publié par Buffer : adresse notée à la publication
        url = con.execute("SELECT url FROM liens_x WHERE typefully = ?", (th[0],)).fetchone() if con.execute(
            "SELECT 1 FROM sqlite_master WHERE name = 'liens_x'").fetchone() else None
        lignes.append(f"X : à supprimer à la main : {url[0] if url else 'publié par Buffer (' + th[0] + '), adresse inconnue'}")
    elif th and th[0] and th[0] != "avant":
        d = typefully_api(f"drafts/{th[0]}")
        lignes.append(f"X : à supprimer à la main : {d.get('x_published_url') or 'pas encore publié, brouillon Typefully ' + th[0]}")
    else:
        lignes.append("X : aucun tweet connu pour cet article")
    return lignes


if __name__ == "__main__":  # python threads.py : renouvelle le jeton de la Page Facebook (voir LISEZMOI.md)
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    if sys.argv[1:2] == ["--retirer"]:  # python threads.py --retirer <numéro d'article>
        from commun import DB_PATH, restaurer_base
        restaurer_base(DB_PATH)
        base = sqlite3.connect(DB_PATH)
        try:
            print("\n".join(retirer(base, int(sys.argv[2]))))
        except (IndexError, ValueError):
            sys.exit("Usage : python threads.py --retirer <numéro d'article>")
        except OSError as err:
            sys.exit(f"Échec : {err} {err.read().decode('utf-8', 'replace')[:300] if hasattr(err, 'read') else ''}")
        sys.exit(0)
    local = json.loads(SECRETS.read_text(encoding="utf-8")) if SECRETS.exists() else {}
    manque = [k for k in ("facebook_app_id", "facebook_app_secret", "facebook_user_token", "facebook_page_id") if not local.get(k)]
    if manque:
        sys.exit(f"À ajouter dans secrets.json : {', '.join(manque)}")
    try:
        jeton, nom = jeton_permanent(local["facebook_app_id"], local["facebook_app_secret"], local["facebook_user_token"],
                                     local["facebook_page_id"])
    except urllib.error.HTTPError as err:
        sys.exit(f"Facebook a refusé : {err.read().decode('utf-8', 'replace')[:400]}")
    except (OSError, KeyError, ValueError) as err:
        sys.exit(f"Échec : {err}")
    local["facebook_page_token"] = jeton
    del local["facebook_user_token"]  # jeton de courte durée : il ne sert plus
    SECRETS.write_text(json.dumps(local, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Jeton permanent de la Page « {nom} » enregistré dans secrets.json.")
