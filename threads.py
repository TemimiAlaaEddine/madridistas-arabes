"""Threads X (déposés dans Typefully) et publications sur la Page Facebook.

Le texte vient de l'article du site (déjà un résumé commenté) ; le média est cité en ligne 1, sans réponse avec le lien
de la source (supprimée le 6 déc.).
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

import calendrier
import pena
from onze import NOMS_EFFECTIF, avec_absents, lignes_des_postes
from commun import BASE, ouvrir, CONFIG, DOUBLON, ErreurClaude, NOMS_AR, detail, est_nouvelle, appeler_claude, appeler_json, extraire_json, lire_page, lire_wordpress, maintenant, normaliser_titre, plat, TIRAGE

LIMITE = 280
LIMITE_LONG = 25_000  # tweet long (X Premium, depuis le 22 nov. 2026) : chaque article donne un seul tweet, plus de thread
SECRETS = BASE / "secrets.json"  # token et chat sur le PC, hors git ; sur GitHub : variables d'environnement
URL = re.compile(r"https?://\S+")

# partagée par les tweets et les deux résumés du jour
NATIONALITE = ("Un média qui n'est pas espagnol est suivi de sa nationalité, accordée au féminin, partout où il est la source : "
               "غلوبو إسبورتي البرازيلية، ليكيب الفرنسية ; un média espagnol reste seul : ماركا.")

# règles communes : tweet écrit avec l'article (generer_site) ou après coup (decouper)
REGLES = """Un seul tweet long (X Premium), écrit comme un texte suivi, jamais comme une suite de tweets collés.

1. Début du tweet (ce qu'on lit avant « Afficher plus »), sur plusieurs lignes courtes, comme les comptes foot arabes les plus suivis :
- Ligne 1 : l'étiquette (un seul émoji, voir 4) et « | », puis la source suivie de « | », puis l'accroche. Source sans parenthèses, guillemets ni « بحسب » : ماركا pour une information, اسم الصحفي - ماركا si l'article porte « Journaliste : » (c'est lui qui l'a révélée), اسم الكاتب - ماركا pour une opinion, اسم المعلّق - راديو ماركا pour un avis donné à la radio ou à la télévision. NATIONALITE Certaines étiquettes n'en ont pas (voir 3). Accroche : 12 mots au plus, qui se lit comme un titre : le fait lui-même, un chiffre, une courte citation «» ou une vraie question. Ne commence jamais l'accroche par « يرى الصحفي... » ni « وفقًا لـ... ». Ex. : « 📰 خبر | ماركا | مبابي يعود إلى التدريبات الجماعية », « 🗞️ مقال مترجم | غيّيرمو راي - ماركا | هل أخطأ مورينيو مع غولر؟ ».
- Ligne vide, puis une ou deux phrases courtes : le détail qui donne envie de lire la suite (qui, quand, combien, pourquoi c'est important).

2. Suite du tweet : des paragraphes courts (deux ou trois lignes), séparés par une ligne vide, dans l'ordre logique du texte.
- Chaque paragraphe apporte une idée nouvelle : aucun ne redit l'accroche, la source ou une idée déjà écrite. Le tweet s'arrête quand le texte n'a plus rien de nouveau à dire, sans paragraphe final qui résume, quel que soit le mot qui l'introduit (والخلاصة، ويخلص إلى أن...). Avant de répondre, relis le tweet et supprime tout paragraphe dont l'idée est déjà dite plus haut, à commencer par le dernier.
- Un mot de liaison (لكن، في المقابل، لهذا) seulement quand le texte lui-même oppose ou relie les deux idées ; jamais pour passer à un autre sujet. La hiérarchie des faits est celle du texte : jamais « والأهم » ni « لكن الأهم » pour un fait que le texte ne présente pas comme le plus important.
- Les guillemets «» sont réservés aux mots que le texte cite lui-même, traduits fidèlement sans rien changer au sens (une coupe se marque « … ») ; garde ces citations. Une paraphrase, un discours indirect ou deux passages recollés s'écrivent sans guillemets (يرى براسين أن…). Aucune phrase ne reste en espagnol, en anglais ni en français, pas même un titre ou une citation.
- Une énumération (notes des joueurs, chiffres, noms) va à la ligne, chaque élément précédé de « ▪️ ».
- Voix : hors des «», tout est rapporté à la troisième personne, sur un ton neutre (ريال مدريد، الملكي، الفريق، مورينيو) : jamais « نحن »، « فريقنا » ni un verbe à la première personne du pluriel (نخرج), même pour un résultat, et jamais un avis du compte. Un avis reste celui de son auteur, désigné par son nom de famille ou une tournure (في نظره، يذهب أبعد من ذلك) : jamais « الكاتب » ni « الصحفي ».

3. Source : une seule, celle qui a révélé l'information ou porté l'avis. Si le texte dit qu'un média en cite un autre (« نقلت إي إس بي إن عن ليكيب »), ne garde que le média d'origine : ليكيب. Jamais de chaîne « نقلًا عن... عن... » ni deux médias pour la même information. Elle est donnée une seule fois, en ligne 1 : la suite ne la redit pas (pas de « بحسب ماركا » plus bas), sauf pour un élément venu d'un autre média.
Sans source (ligne 1 avec un seul « | », aucun média cité) : conférence de presse (« 🎙️ مؤتمر »), liste des convoqués (« 📝 القائمة »), toute déclaration autour d'un match (« 🗣️ » avant ou après, « 💬 بعد المباراة »), résultat (« ⏱️ نهاية المباراة »), composition officielle (« 📋 التشكيلة »), regroupements (« 🗞️ مقالات مترجمة » : chaque avis porte son auteur et son média dans le texte). Une interview hors match (« 🎤 مقابلة ») garde sa source : le média qui l'a obtenue.

4. Étiquette de la ligne 1 : la première de cette liste qui s'applique.
- « 🗞️ مقالات مترجمة | » puis l'accroche du sujet : article de « Type : opinion » qui regroupe les avis de plusieurs auteurs sur un même sujet ; chaque auteur garde, comme une opinion seule (voir 6), tous ses arguments, chiffres, exemples et citations clés, en autant de paragraphes qu'il faut ; son premier paragraphe commence par « ▪️ [nom] - [média]: », les suivants sans « ▪️ » (12 déc. : un paragraphe par auteur coupait trop).
- « 🗞️ مقال مترجم | [auteur] - [média] | » : tout autre article de « Type : opinion », quel que soit son sujet (jeu, mercato, stade, finances), et seulement ceux-là. Section debats : une vraie question en accroche, et le tweet finit, seul sur sa ligne avant les hashtags, par « ما رأيكم؟ 👇 ».
- « 📸 خارج الملعب | [média] | » : seulement un article de « Type : info légère » (vie d'un joueur ou du staff hors du terrain). Deux ou trois phrases : la scène, le détail qui fait sourire ou rêver, puis stop. Le ton est léger parce que la scène l'est : montre le prestige du joueur par ce qu'il fait, sans adjectif ni commentaire. Une rumeur est dite telle dès l'accroche.
- « ✅ رسميًا | ريال مدريد | » : décision du club lue sur son site officiel (prolongation, transfert, nomination, organisation) ; jamais pour un compte rendu.
- « 🔄 ميركاتو | » : section mercato, et toute information de transfert ou de prolongation quelle que soit la section.
- « 📄 بيان رسمي | ريال مدريد | » : communiqué lu sur le site officiel du club où il prend la parole sans rien décider (félicitations, condoléances, santé d'un dirigeant, réaction, mise au point).
- Décision ou communiqué du club lu dans un média : l'étiquette de son sujet, et ce média en source.
- « 📝 القائمة | » : tout article sur la liste des convoqués pour un match (forme en 5).
- « 📋 التشكيلة الرسمية أمام [adversaire en arabe] » : tout article qui donne le onze de départ choisi par le Real pour un match, annoncé par le club ou par un média, même s'il commente les choix (forme en 5).
- « ⏱️ نهاية المباراة | » : résultat d'un match de l'équipe première du Real, et seulement d'elle.
- « 🎙️ مؤتمر [nom] | » : conférence de presse de l'entraîneur ou d'un joueur du Real, et seulement du Real (forme en 5).
- « 💬 بعد المباراة | [nom]: «phrase forte» », puis le contexte : déclaration d'un joueur ou de l'entraîneur du Real après un match, hors conférence de presse (zone mixte, télévision : Movistar, DAZN, Real Madrid TV).
- « 🗣️ [club adverse en arabe] | [nom]: «phrase forte» », puis le contexte : déclaration de l'entraîneur ou d'un joueur de l'adversaire du Real, avant ou après le match, conférence de presse comprise (ex. « 🗣️ ألافيس | ... »).
- « 🗣️ [nom] | » : toute autre déclaration «» publique autour d'un match (avant ou après, télévision, zone mixte).
- « 🎤 مقابلة | [média] | [nom]: «phrase forte» », puis le contexte : interview accordée à un média en dehors d'un match (entretien, podcast, émission ; ex. « 🎤 مقابلة | إل باييس | ... »).
- « 🏥 إصابة | » blessure ; « 💪 عودة | » retour de blessure ; « 🏋️ تدريبات | » séance d'entraînement (qui revient, qui manque, ce qui a été travaillé).
- « 📊 رقم | » : information bâtie sur une statistique.
- Information sur le club : « 🏟️ برنابيو | » (stade), « 🏛️ الإدارة | » (direction, institutions) ou « 💶 مالية النادي | » (argent).
- « 😄 مزحة | » : canular avoué (28 décembre, 1er avril), jamais présenté comme une information ; le premier paragraphe explique la coutume au lecteur arabe, qui ne connaît que « كذبة أبريل » : le 28 décembre en est l'équivalent en Espagne, la presse y publie de fausses nouvelles pour rire.
- Sinon « 📰 خبر | ».

5. Formes particulières
- Liste des convoqués : une ligne d'accroche (le match, l'absent ou le retour notable), puis TOUS les convoqués que donne le texte, sans en omettre un, une ligne par poste commençant par « ▪️ » (▪️ الحراس: …، … puis الدفاع، الوسط، الهجوم), noms séparés par « ، », puis, seule sur sa ligne, « ▪️ الغائبون: » et les noms des absents séparés par « ، », sans commentaire ni raison (la raison va dans l'accroche ou le détail : la carte de la liste lit cette ligne). Absents : seulement les joueurs de l'équipe première que le texte dit absents, jamais un jeune du Castilla, même blessé, ni un nom déduit de la liste en 9. Jamais les chaînes qui diffusent le match ni l'heure du coup d'envoi.
- Composition officielle : ligne 1 seule et sans « | » (ex. « 📋 التشكيلة الرسمية أمام ريال سوسيداد »), ligne vide, puis les 11 titulaires que donne le texte, sans en omettre un, une ligne par poste : « ▪️ الحارس: … », « ▪️ الدفاع: … », « ▪️ الوسط: … », « ▪️ الهجوم: … », noms usuels courts (كورتوا, فالفيردي, أردا غولر) séparés par « ، », sans « و » ni commentaire. Rien d'autre avant les hashtags : ni accroche, ni contexte, ni remplaçants, ni heure du coup d'envoi.
- Une déclaration de conférence (direct de Marca ou d'AS : un article par déclaration) : « 🎙️ مؤتمر [nom] | » suivi de la question du journaliste traduite exactement si le texte la donne (sinon « عن [le sujet] »), ligne vide, la réponse traduite exactement entre «», puis les hashtags ; aucune phrase mise en avant.
- Conférence complète (le récapitulatif : page du site du club, ou article marqué « Mode : conférence complète ») : ligne 1 « 🎙️ مؤتمر [nom] | أبرز التصريحات: » puis la phrase la plus forte entre «», recopiée mot pour mot d'une des réponses du tweet et claire hors contexte, pour que le lecteur voie que c'est le récapitulatif et pas une déclaration seule ; ligne vide ; une phrase qui donne le moment (عشية مواجهة أرسنال، بعد التعادل أمام أتلتيك بلباو) et annonce les sujets abordés ; puis au moins 4 déclarations fortes, sans plafond, un paragraphe chacune : la question du journaliste traduite exactement telle que le texte la donne, puis la réponse traduite exactement entre «». Une question que le texte ne donne pas n'est jamais inventée, et la suite d'une même réponse reste sous sa question.
- Conférence de presse : « exactement » veut dire fidèle au sens de chaque phrase, rien d'ajouté, d'omis ni d'adouci, sans résumer ni couper ; pas mot à mot : les mots qu'un journaliste sportif arabe emploierait, jamais un calque de l'espagnol.

6. Longueur : pour une information, le début du tweet et un ou deux paragraphes au plus ; pour une opinion, sans limite fixe : suis l'article dans son ordre, du début à la fin, et rends chaque étape de son raisonnement sans en sauter une : chaque argument, chaque chiffre, chaque exemple (joueur, match, action) et les citations clés de l'auteur ; en général un tiers à la moitié de la longueur de l'original, jamais une poignée de paragraphes pour un long article, sans traduire phrase par phrase ni délayer ; pour une conférence, la forme en 5.

7. Hashtags : sur la dernière ligne du tweet, 2 au plus, séparés par une espace, choisis d'après le sujet :
- match précis (composition, résultat, avant-match, analyse) : celui du match, les deux équipes en arabe, l'équipe qui reçoit d'abord, mots reliés par « _ » (#ريال_مدريد_سيلتا_فيغو), puis la compétition (#الليغا, #دوري_أبطال_أوروبا, #كأس_الملك, #السوبر_الإسباني), ou #الكلاسيكو contre le Barça ;
- un joueur au centre (blessure, retour, déclaration, prolongation, transfert) : son nom usuel en arabe (#مبابي, #فينيسيوس, #بيلينغهام) puis #ريال_مدريد ;
- opinion (« 🗞️ »), sauf l'analyse d'un match précis : aucun hashtag, la ligne n'existe pas ;
- sinon : #ريال_مدريد seul.

8. Jamais : de lien, de numérotation (« 1/3 »), de hashtag ailleurs que sur la dernière ligne, d'intertitre « ## », d'émoji en dehors de ceux prévus ici, de point d'exclamation, d'exagération, ni de fait ou d'avis absent du texte.

9. Noms, partout (titre, texte, tweet, hashtag), toujours dans cette graphie, même si la source en emploie une autre : joueurs du Real : NOMS_EFFECTIF ; autres joueurs, journalistes et médias : NOMS_AR.""".replace("NOMS_EFFECTIF", NOMS_EFFECTIF).replace("NOMS_AR", NOMS_AR).replace("NATIONALITE", NATIONALITE)

PROMPT = """Tu prépares des tweets X (Twitter) en arabe pour le compte « المدريديستا علاء », à partir d'articles déjà rédigés pour son site.

Pour chaque article, écris le tweet :
{regles}

Réponds UNIQUEMENT avec un tableau JSON valide, sans texte avant ni après :
[{{"id": 12, "tweet": "..."}}]"""


def longueur(texte):
    """Longueur comptée par X : lien = 23, arabe et latin = 1, emoji et idéogrammes = 2."""
    texte = URL.sub("x" * 23, texte)
    return sum(1 if ord(c) <= 4351 or 8192 <= ord(c) <= 8205 or 8208 <= ord(c) <= 8223 or 8242 <= ord(c) <= 8247
               else 2 for c in texte)


def reglage(cle):
    local = json.loads(SECRETS.read_text(encoding="utf-8")) if SECRETS.exists() else {}
    return os.environ.get(cle.upper()) or local.get(cle) or CONFIG.get(cle)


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
    """(tweet, None) d'un article : le tweet long écrit par Claude, hashtags à la fin. Plus de réponse avec le crédit et le
    lien de la source, jugée inutile (6 déc.) : le média reste cité en ligne 1. None si le tweet est vide, n'est pas un
    texte, est trop long pour X ou garde une phrase non traduite."""
    tweet = tags_a_la_fin(tweet.strip()) if isinstance(tweet, str) else ""
    if not tweet or longueur(tweet) > LIMITE_LONG or NON_TRADUIT.search(re.sub(r"https?://\S+|#\S+", "", tweet)):
        return None
    return tweet, None


# 4 mots latins à la suite = phrase restée en espagnol (citation de Roncero, 7 déc.) ; 3 laisse passer « NH Collection Eurobuilding »
NON_TRADUIT = re.compile(r"[A-Za-zÀ-ÿ'’]+(?:[\s,.;:!?¿¡-]+[A-Za-zÀ-ÿ'’]+){3,}")


# étiquettes que « 🚨 عاجل » peut remplacer : « étiquette | source | accroche » ; les autres (📝, 📋, 🎙️, 💬…) commandent une forme
REMPLACABLES = ("📰", "🔄", "✅", "📄", "🏥", "💪")
LEGER = "📸"  # « 📸 خارج الملعب » : vie hors du terrain (21 déc.), seule ou dans « على هامش اليوم » (selection.leger_seul)


def etiquette_du_tri(con, a, tweet):
    """« 🚨 عاجل » à la place de l'étiquette du rédacteur quand le tri a vu une bascule (19 déc. : fin du dossier Endrick sortie
    en « 🔄 ميركاتو », la liste d'événements des REGLES ne la prévoyait pas) ; « 📸 خارج الملعب » à la place de « 📰 خبر » pour la vie hors du terrain.
    Le tri juge, le code pose l'étiquette."""
    from selection import jugement
    if not (tweet.startswith(REMPLACABLES) and SOURCE.match(tweet)):
        return tweet
    bascule, leger = jugement(con, a["lien"])
    nouvelle = "🚨 عاجل |" if bascule else f"{LEGER} خارج الملعب |" if leger and tweet.startswith("📰") else None
    return nouvelle + tweet.split("|", 1)[1] if nouvelle else tweet


def enregistrer_post(con, article_id, a, tweet):
    """Enregistre le tweet d'un article à envoyer ; False s'il est inutilisable (réécrit par decouper au passage suivant)."""
    pret = preparer(a, tweet)
    if pret:
        pret = etiquette_du_tri(con, a, pret[0]), pret[1]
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
    """« 📝 القائمة | » : liste des convoqués, sans source (choix de l'utilisateur, 2026-11-23), jointe à sa carte (cartes.image_liste)."""
    return tweet.lstrip().startswith("📝")


def liste_autre_match(a):
    """La liste de l'article a ne nomme pas, dans son titre d'origine ou son lien, l'adversaire du prochain match de matchs.json
    (19 déc. : la liste de l'AEK publiée avant le Deportivo, et la vraie bloquée en doublon). Sans calendrier : False."""
    from calendrier import GENERIQUES, adversaire_de, lire_matchs
    m = next((m for m in lire_matchs() if datetime.fromisoformat(m["debut"]) > maintenant()), None)
    mots = lambda x: set(re.findall(r"[a-z0-9]{2,}", plat(x)))  # noqa: E731
    return bool(m) and not (mots(adversaire_de(m["match"])) - GENERIQUES - {"madrid"}) & mots(f"{a['titre_original'] or ''} {a['lien'] or ''}")


def est_tirage(t, tweet):
    """Résultat d'un tirage au sort (« 🚨 », choix du 5 déc.) : texte seul tout de suite, puis la carte maison du tirage en
    2e post (carte_tirage, choix du 8 déc.)."""
    return tweet.lstrip().startswith("🚨") and ("sujet" in t.keys() and t["sujet"] == "tirage" or bool(TIRAGE.search(plat(" ".join(
        str(t[k] or "") for k in ("titre_original", "chapeau", "lien") if k in t.keys())))))  # sujet : signalé par le tri


def est_onze(tweet):
    """Composition officielle (« 📋 التشكيلة الرسمية أمام ... ») : les 11 noms en texte, puis la carte du terrain (carte_onze)."""
    return tweet.lstrip().startswith("📋")  # à l'émoji, réservé à la composition officielle : Claude peut mal écrire le texte


def est_avant_match(a, tweet):
    """Liste des convoqués ou composition officielle : seules publications de la Page qui portent la signature de la peña
    (pena.py), jamais une blessure ou un décès."""
    return "/convocatorias/" in (a["lien"] or "") or est_liste(tweet) or est_onze(tweet)


def est_apres_match(tweet):
    """Déclaration d'un joueur ou de l'entraîneur du Real après le match, hors conférence (« 💬 بعد المباراة | », choix du
    28 nov.) : jamais retenue par le direct de conférence."""
    return tweet.lstrip().startswith("💬")  # émoji propre (8 déc.) : « 🗣️ » est partagé avec les autres déclarations


def est_fin_match(tweet):
    # une par match : 28 nov., El Español puis Defensa Central (Claude : « NOUVEAU ») ; reconnue à l'émoji, pas au texte que
    # Claude peut mal écrire (6 déc. : « ⏱️ نهية المباراة » de VI pas vue, Cadena SER publiée 4 min après)
    return tweet.lstrip().startswith("⏱")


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
    return sum(bool(n) for noms in lignes_des_postes(tweet) for n in noms)


def connexion_posts(con):
    """Table posts : un tweet long par article ; reponse : ancien crédit avec le lien, vide depuis le 6 déc. typefully : id du brouillon ; envoye :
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
# « regroupé » : gardé pour « على هامش اليوم » de la nuit, compte comme publié pour les doublons (ENVOYES) mais pas comme tweet
PARTIS = f"{ENVOYES} AND statut != 'regroupé'"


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

{doublon}
Le nouveau apporte-t-il un fait nouveau (résultat d'un vote, d'un match, chiffre, décision, nouvelle déclaration) ou est-il un doublon ? La source est en première ligne.
Réponds par un seul mot : NOUVEAU ou DOUBLON."""


def meme_nouvelle(ancien, nouveau):
    """Arbitre de l'anti-doublon textuel : « نادال يدخل مجلس الإدارة » (avant le vote) ≠ « نادال ... بـ99,5% » (le résultat), bloqué à tort le 21 nov.
    Sans réponse de Claude : doublon, par prudence."""
    try:
        return "NOUVEAU" not in appeler_claude(PROMPT_DOUBLON.format(doublon=DOUBLON, ancien=ancien, nouveau=nouveau),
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
    sans_source = est_conference(tweet) or tweet.lstrip().startswith(("🗣️", "💬", "⏱️", "📋", "🗞️ مقالات", "📊"))  # regroupements : chaque avis porte son média (6 déc.)
    if not SOURCE.match(tweet.strip()) and not sans_source and not est_liste(tweet) and not est_compo(tweet):
        motifs.append("source absente")
    if tweet.lstrip().startswith("✅") and not officiel:  # 23 nov. : deux listes de la presse publiées « ✅ رسميًا »
        motifs.append("✅ رسميًا hors site du club")
    if tweet.lstrip().startswith("⭐"):  # « ⭐ » = module fanatique (fanatique.md), jamais dans une publication journalistique
        motifs.append("ton fanatique dans une publication journalistique")
    if APPATS.search(tweet):
        motifs.append("appel à l'engagement")
    recents = f"SELECT article_id, tweet FROM posts WHERE {ENVOYES} AND article_id != ?"
    if est_liste(tweet) and convoques(tweet) < 18:  # Foot Mercato, 23 nov. : 8 noms seulement ; la liste complète arrive plus tard
        return motifs + ["doublon : liste incomplète"]
    # une seule liste (publiée deux fois le 23 nov.) et une seule composition officielle (Managing Madrid et AS le 9 déc.) par match
    for meme, quoi in ((est_liste, "la liste"), (est_onze, "la composition")):
        if meme(tweet):
            deja = next((r[0] for r in con.execute(
                recents + " AND envoye >= strftime('%Y-%m-%dT%H:%M:%S', 'now', '-24 hours')", (article_id,)) if meme(r[1])), None)
            if deja:
                return motifs + [f"doublon de {quoi} de l'article {deja}"]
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
    blocs = [f"[id {a['id']}] Section : {a['section']}\nType : {'info' if est_nouvelle(a) else 'conference' if a['mode'] == 'conference' else 'opinion'}\nAuteur : {a['auteur_ar'] or a['auteur'] or 'inconnu'}\n"
             f"Média : {a['journal']}\nTitre : {a['titre']}\nTexte :\n{a['texte']}" for a in arts]
    try:
        reponses, _ = appeler_json("ARTICLES\n" + "\n\n".join(blocs), CONFIG.get("modele_redaction", "sonnet"),
                                   appel=appeler_claude, consigne=PROMPT.format(regles=REGLES), nom="tweets")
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
    """Texte de la publication Facebook, une seule langue : titre français puis la nouvelle racontée (lien bloqué au Canada, le
    post doit se suffire) ; l'anglais va en commentaire (anglais_facebook). "" pour les articles d'avant les titres traduits.
    ⚜️ reste en tête : performance.format_post reconnaît les nouvelles automatiques à ce signe."""
    fb = json.loads(a["titres_fb"]) if a["titres_fb"] else {}
    return "\n\n".join(x for x in (f"⚜️ {fb['fr']}" if fb.get("fr") else "", fb.get("resume_fr", "")) if x)


def anglais_facebook(fb):
    """Version anglaise, publiée en commentaire de la Page sous le post ("" sans titre anglais)."""
    return "\n\n".join(x for x in (f"🇬🇧 {fb['en']}", fb.get("resume_en", "")) if x) if fb.get("en") else ""


def source_facebook(a):
    """Celui qui a révélé l'information, comme sur X, puis le site où elle a été lue (« Source : Sport » sous une information de
    Mario Cortegana, 27 déc.) ; le journal seul quand l'information est à lui."""
    origine = json.loads(a["titres_fb"] or "{}").get("source", "")
    if not origine:
        return a["journal"]
    return origine if a["journal"].lower() in origine.lower() else f"{origine}, via {a['journal']}"


def post_facebook(a):
    """Publication Facebook à copier-coller (bouton du site) : texte français, puis le lien de la source."""
    titres = titres_facebook(a)
    return f"{titres}\n\n{a['lien']}" if titres else a["lien"]


PROBABLE = re.compile(r"alineaci[óo]n(es)? (probables?|posibles?)|posible (once|alineaci[óo]n)", re.I)  # composition probable
GRAPH = "https://graph.facebook.com/v23.0/"  # version de l'API Graph : Meta retire chaque version environ 2 ans après sa sortie


# ligne de page_facebook vraiment publiée : ni « avant » (articles d'avant la mise en service, jamais publiés : « avant » passait
# pour une date récente dans les comparaisons de texte, l'audit du 7 déc. les a pris pour des posts de la semaine), ni bloquée, ni
# écartée (« sans : … ») ; post vide = publié avant que le numéro soit gardé (mi-nov.). Seule définition, comme ENVOYES pour X.
PUBLIES_FB = "date != 'avant' AND coalesce(post, '') NOT LIKE 'bloqu%' AND coalesce(post, '') NOT LIKE 'sans%'"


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
    """Publie sur la Page Facebook les nouvelles récentes (pas les opinions) qui méritent un post seul sur X, avec titres traduits : image principale de l'article avec les
    titres FR/EN/ES et le nom du journal en légende, sinon titres en message et lien de la source en carte. Au plus max_threads par passage. Réglages : FACEBOOK_PAGE_TOKEN (jeton de la Page, permission
    pages_manage_posts) et FACEBOOK_PAGE_ID."""
    jeton, page = reglage("facebook_page_token"), reglage("facebook_page_id")
    if not jeton or not page:
        return 0  # pas encore configuré
    connexion_page(con)
    connexion_posts(con)
    signature = pena.signature_du_jour(con, calendrier.lire_matchs())  # recrutement peña : une par jour, avant un match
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
        ecrit = con.execute("SELECT tweet, statut FROM posts WHERE article_id = ?", (a["id"],)).fetchone()
        if ecrit and ecrit[1] == "regroupé":  # X, servi avant la Page, l'a jugée trop petite pour un post seul (159 posts sur 308, 14-26 déc.)
            con.execute("INSERT INTO page_facebook VALUES (?, ?, ?)", (a["id"], maintenant().isoformat(timespec="seconds"), "sans : petite nouvelle"))
            con.commit()
            continue
        if ("/convocatorias/" in (a["lien"] or "") or ecrit and est_liste(ecrit[0] or "")) and liste_autre_match(a):
            con.execute("INSERT INTO page_facebook VALUES (?, ?, ?)", (a["id"], maintenant().isoformat(timespec="seconds"),
                                                                       "bloqué : liste d'un autre match"))
            con.commit()
            continue
        if ecrit and (ecrit[0] or "").startswith(LEGER):  # vie hors du terrain : X seulement (21 déc.)
            con.execute("INSERT INTO page_facebook VALUES (?, ?, ?)", (a["id"], maintenant().isoformat(timespec="seconds"), "sans : hors du terrain"))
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
            f"SELECT id, titres_fb FROM articles WHERE id IN (SELECT article_id FROM page_facebook WHERE {PUBLIES_FB}"
            " AND date >= strftime('%Y-%m-%dT%H:%M:%S', 'now', ?))", (f"-{heures * 2} hours",))
            if proche(titre, normaliser_titre(json.loads(r[1] or "{}").get("fr", "")))), None)
        if double:  # même nouvelle déjà publiée (deux journaux, deux articles) : pas de second post
            print(f"  ! Page Facebook : article {a['id']} non publié, doublon de l'article {double}")
            con.execute("INSERT INTO page_facebook VALUES (?, ?, ?)",
                        (a["id"], maintenant().isoformat(timespec="seconds"), f"bloqué : doublon de {double}"))
            con.commit()
            continue
        # conférence du site du club : tout d'un coup, en français, l'anglais en commentaire
        texte = f"🎙️ {fb_titres.get('fr', '')}\n\n{fb_titres['conf_fr']}" if fb_titres.get("conf_fr") else titres_facebook(a)
        signe = signature and est_avant_match(a, ecrit[0] or "" if ecrit else "")
        if signe:
            texte = f"{texte}\n\n{signature}"
        if a["image"]:  # liens des médias bloqués au Canada (loi C-18) : photo de l'article + titres, retouchée à la main sur Facebook
            envoi, champs = "photos", {"url": a["image"], "caption": f"{texte}\n\nSource : {source_facebook(a)}"}
        else:
            envoi, champs = "feed", {"message": texte, "link": a["lien"]}
        try:
            try:
                fb = graph_publier(page, envoi, champs, jeton)
            except urllib.error.HTTPError as err:
                raison = detail(err)
                if envoi != "photos" or not image_refusee(raison):
                    raise OSError(f"{err} {raison}") from err
                # image refusée par Facebook : sans photo, titres et lien de la source ; avant, cet article restait en tête de
                # file et bloquait toute la Page (28 nov. : 5 h, 44 passages ; 6 déc. : 10 h, 118 passages, photo trop lourde)
                print(f"  ! Page Facebook : image de l'article {a['id']} refusée, publié sans photo")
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
        if signe:  # publiée : le plafond du jour est atteint, les publications suivantes n'en portent pas
            pena.noter_signature(con, post)
            signature = ""
        noter(con, "Page Facebook")
        anglais = f"🇬🇧 {fb_titres.get('en', '')}\n\n{fb_titres['conf_en']}" if fb_titres.get("conf_en") else anglais_facebook(fb_titres)
        if post and anglais:
            commenter(post, anglais, jeton)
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
    source = source_facebook(a)
    nom = a["auteur"] if source == a["journal"] else ""  # sinon la source nomme déjà le journaliste
    commenter(post, f"🔗 Source : {source}" + (f" ({nom})" if nom else "") + f"\n{a['lien']}", jeton)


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
Choisis de 3 à 5 sujets selon l'actualité, ceux qui comptent le plus pour un supporter (blessure, composition, résultat, transfert, polémique, opinion forte) ;
un sujet traité par plusieurs articles ne compte qu'une fois. Varie les médias : à importance comparable, préfère un sujet d'un
autre journal que les sujets déjà retenus, pour que le résumé ne cite pas toujours le même.
Un seul tweet long en arabe (X Premium) :
- Début : « 📌 حصاد ريال مدريد | » suivi de la date en arabe (ex. 17 نوفمبر), une ligne vide, une phrase qui annonce les sujets.
- Puis un paragraphe par sujet, du plus important au moins important, séparés par une ligne vide : « ▪️ » puis le fait ou l'avis en une ou deux phrases courtes, et la
  source entre parenthèses en fin de paragraphe : (ماركا) pour une information, (اسم الكاتب - ماركا) pour une opinion signée. {nationalite}
- Dernière ligne : « #ريال_مدريد ».
Pas de lien, aucun autre émoji ni hashtag, pas de point d'exclamation, aucun fait absent des articles.
Réponds UNIQUEMENT avec un tableau JSON, sans texte avant ni après : le tweet, puis les numéros de tous les articles de la liste qui
traitent des sujets retenus, même ceux que tu ne cites pas : ["...", [812, 815]]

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
  en fin de ligne : (ماركا). {nationalite} Un même fait une seule fois. Toutes les nouvelles de la liste jusqu'à 20 lignes ; au-delà, garde les 20
  qui intéressent le plus un supporter, en variant les sujets et les médias. La plus intéressante d'abord, celles d'un même joueur à la suite.
- Sans source, même si le tweet de la liste en donne une : une déclaration, et un fait public que tout supporter peut vérifier sans ce
  média (score, classement, calendrier, buteurs, cartons et suspensions qui en découlent, minutes, remplacements, compositions).
  La source reste pour ce qu'un média a révélé, calculé ou jugé (blessure, rumeur, coulisse, statistique avancée, avis) et en cas de doute.
- « [avant le match] » marque une nouvelle écrite avant un match du Real joué depuis ; le lecteur, lui, connaît le résultat. N'annonce
  jamais ce match comme à venir (ni enjeu, ni « s'il est averti », ni classement d'avant) : garde ce qui reste vrai après, au passé si
  besoin, et laisse de côté une nouvelle qui n'avait d'intérêt qu'avant le match (le tweet garde au moins une ligne).
  Ne devine pas ce qui s'est passé pendant le match.
- Dernière ligne : « #ريال_مدريد ».
Pas de lien, aucun autre émoji ni hashtag, pas de point d'exclamation, aucun fait absent de la liste.
Réponds UNIQUEMENT avec un tableau JSON qui contient ce seul tweet, sans texte avant ni après : ["..."]

ARTICLES
{articles}
"""
ACTUALIDAD = "/primer-equipo/actualidad/"  # rubrique fourre-tout du club (onze, tirages, propos des joueurs, arrivée au stade) : triée comme la presse
REGROUPABLES = ("📰", "📊", "🎤", "🔄", "🏟")  # étiquettes des petites nouvelles ; jamais 🚨 ✅ 🏥 💪 🗣️ 📝 📋 🎙️


def a_regrouper(con, t, tweet, nouvelle, motifs):
    """Petite nouvelle (note du tri <= "seuil_divers", 4 par défaut) : pas de post seul, elle attend « على هامش اليوم ».
    Le journaliste et l'étape passent avant la note (selection.part_seule).
    Une « 📸 » est jugée sur l'intérêt et la durée d'attente (selection.leger_seul), pas sur la note."""
    if tweet.startswith(LEGER):
        from selection import leger_seul
        return not motifs and not leger_seul(con, t["lien"], t["cree"])
    if not nouvelle or motifs or (est_officiel(t) and ACTUALIDAD not in t["lien"]) or not tweet.lstrip().startswith(REGROUPABLES):
        return False
    from selection import connexion_decisions
    connexion_decisions(con)
    note = con.execute("SELECT score, seule FROM decisions WHERE lien = ? ORDER BY date DESC LIMIT 1", (t["lien"],)).fetchone()
    if note and note[1] is not None:
        return not note[1]
    return bool(note and note[0] is not None and note[0] <= CONFIG.get("seuil_divers", 4))


def regroupement(con, utc, table, nom, sante, prompt, sujets, blocs, retient=False, apres=None):
    """Tweet du jour qui regroupe des sujets de la veille (« 📌 حصاد », « 📎 على هامش اليوم ») : au premier passage entre minuit et
    3 h (heure de Madrid), rédigé par Claude à partir de blocs(debut, fin), {article: ligne}, publié tout de suite (pas de lien).
    Une fois par jour. retient : les articles des sujets choisis sont notés dans articles_resumes. apres : table du tweet à attendre."""
    utc = utc or maintenant()
    madrid = heure_madrid(utc)
    if madrid.hour >= 3 or not reglage("typefully_api_key") or not CONFIG.get("typefully_social_set"):
        return 0
    jour = (madrid - timedelta(days=1)).date().isoformat()
    con.execute(f"CREATE TABLE IF NOT EXISTS {table} (jour TEXT PRIMARY KEY, typefully TEXT)")
    if con.execute(f"SELECT 1 FROM {table} WHERE jour = ?", (jour,)).fetchone():
        return 0
    if apres and not con.execute(f"SELECT 1 FROM {apres} WHERE jour = ?", (jour,)).fetchone():
        return 0
    # shortcut: les jours de changement d'heure, la fenêtre de la veille est décalée d'une heure ; sans effet sur le choix des sujets
    debut = datetime.fromisoformat(jour) - (madrid - utc)
    lignes = blocs(debut.isoformat(timespec="seconds"), (debut + timedelta(days=1)).isoformat(timespec="seconds"))
    if not lignes:
        con.execute(f"INSERT INTO {table} VALUES (?, 'vide')", (jour,))
        con.commit()
        return 0
    try:
        r = extraire_json(appeler_claude(prompt.format(nationalite=NATIONALITE, jour=jour, articles="\n".join(lignes.values())), CONFIG.get("modele_redaction", "sonnet")))
        tweet = tags_a_la_fin(r[0].strip())
        if not sujets[0] <= tweet.count("▪️") <= sujets[1] or longueur(tweet) > LIMITE_LONG:
            raise ValueError(f"{sante} inutilisable ({tweet.count('▪️')} sujets)")
        retenus = {int(n) for n in r[1]} & lignes.keys() if retient else ()
        if retient and not retenus:
            raise ValueError(f"{sante} sans numéros d'articles")
        ident = publier_x("resume", tweet, con=con, typefully=lambda: typefully_api("drafts", {
            "draft_title": f"{nom} {jour}", "publish_at": "now", "platforms": {"x": {"enabled": True, "posts": [{"text": tweet}]}}}))
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError, ErreurClaude) as err:  # repris au passage suivant, tant qu'on est avant 3 h
        raison = detail(err)
        print(f"  ! {sante} : envoi impossible ({err}) {raison}, repris au prochain passage")
        noter(con, sante, f"{err} {raison}")
        return 0
    con.execute(f"INSERT INTO {table} VALUES (?, ?)", (jour, ident))
    con.executemany("INSERT OR IGNORE INTO articles_resumes VALUES (?)", [(n,) for n in retenus])
    con.commit()
    noter(con, sante)
    return 1


def resume_du_jour(con, utc=None):
    """Thread « حصاد ريال مدريد » (pas « صحافة » : il était confondu avec les unes de presse) : 3 à 5 sujets de la veille,
    choisis par Claude parmi les articles du site."""
    def blocs(de, a):
        return {x["id"]: f"- n° {x['id']} [{x['section']}, {'information' if x['section'] == 'actus' or x['mode'] == 'info' else 'opinion'}] {x['titre']} : {x['chapeau']}"
                f" (média : {x['journal']} ; auteur : {x['auteur_ar'] or x['auteur'] or 'non signé'})"
                for x in con.execute("SELECT * FROM articles WHERE date >= ? AND date < ? ORDER BY date", (de, a)).fetchall()}
    con.execute("CREATE TABLE IF NOT EXISTS articles_resumes (article_id INTEGER PRIMARY KEY)")
    return regroupement(con, utc, "resumes", "حصاد ريال مدريد", "Résumé du jour", PROMPT_RESUME, (2, 5), blocs, retient=True)


def divers_du_jour(con, utc=None):
    """« 📎 على هامش اليوم » : les petites nouvelles de la veille mises de côté par a_regrouper (choix du 5 déc.), après minuit,
    une fois le « حصاد » parti : il choisit en premier, ses articles ne sont pas repris ici."""
    from calendrier import dernier_coup_envoi
    coup = dernier_coup_envoi(utc)
    coup = coup.isoformat(timespec="seconds") if coup else ""

    def blocs(de, a):
        return {n: f"- {'[avant le match] ' if quand < coup else ''}{tw}" for n, tw, quand in con.execute(
            "SELECT article_id, tweet, envoye FROM posts WHERE statut = 'regroupé' AND envoye >= ? AND envoye < ? "
            "AND article_id NOT IN (SELECT article_id FROM articles_resumes) ORDER BY envoye", (de, a)).fetchall()}
    return regroupement(con, utc, "divers", "على هامش اليوم", "Divers du jour", PROMPT_DIVERS, (1, 25), blocs, apres="resumes")  # 20 demandées, marge si Claude compte mal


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


FRONTPAGES = "https://www.frontpages.com/"  # à donner comme origine de ses images : sans elle, image floutée de remplacement (28 déc.)


def une_frontpages(code, jour):
    """Adresse de la grande image (1200 px) de la une du jour sur frontpages.com, ou None si elle n'y est pas encore. Elle y est
    vers 23 h 30 la veille (20 nov. 2026 : Marca à 23 h 37), contre 6 h 30 chez kiosko. La page cache l'adresse en base64 (atob) ;
    récupération autorisée explicitement par l'utilisateur le 20 nov. 2026."""
    try:
        date, url = lire_frontpages(lire_page(f"{FRONTPAGES}{code}/"))
    except OSError:
        return None
    return url if date == f"{jour:%d/%m/%Y}" else None  # sinon encore la une de la veille


def lire_frontpages(page):
    """(date de la une « jj/mm/aaaa », adresse de la grande image) lues dans une page de frontpages.com, None pour ce qui manque."""
    date, adresse = re.search(r'alt="Cover [^"]*?(\d{2}/\d{2}/\d{4})"', page), re.search(r"atob\('([A-Za-z0-9+/=]+)'\)", page)
    # adresse relative (/g/…) jusqu'au 17 déc. 2026, puis complète sur img.giornalone.it/g/…
    url = urllib.parse.urljoin(FRONTPAGES, base64.b64decode(adresse[1]).decode()) if adresse else ""
    return date[1] if date else None, url if urllib.parse.urlsplit(url).path.startswith("/g/") else None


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
        grande = une_frontpages(code, jour)
        url = grande or f"https://img.kiosko.net/{jour:%Y/%m/%d}/es/{code}.750.jpg"
        try:
            image = en_jpeg(telecharger_image(url, f"une-{code}", FRONTPAGES if grande else ""))  # kiosko : 404 tant que la une n'est pas sortie
            if u["titres"] is None:  # Claude ne lit chaque une qu'une fois, même si un envoi échoue ensuite
                fichier = BASE / f"une-{code}.jpg"
                fichier.write_bytes(image[1])
                prompt = PROMPT_UNE.format(fichier=fichier, nom=nom, jour=jour.isoformat(), personnes=", ".join(
                    f"{k} = {p['nom']}" for k, p in CONFIG.get("personnes", {}).items()))
                try:
                    reponse = appeler_claude(prompt, CONFIG.get("modele_redaction", "sonnet"), outils="Read")
                finally:
                    fichier.unlink(missing_ok=True)
                titres = [t for t in extraire_json(reponse) if isinstance(t, dict) and t.get("ar")]
                if not titres and reponse.strip("`json \n") != "[]":  # « image illisible, [] serait faux » n'est pas « rien sur le Real »
                    raise ValueError(f"une non lue : {reponse[:300]}")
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
                # Typefully pour un thread (Buffer ne publie ici qu'un tweet seul) et pour frontpages (Buffer va chercher l'image
                # lui-même, sans l'origine : il recevrait l'image floutée)
                ident = publier_x("une", tweets[0], [url], par_typefully, con) if len(tweets) == 1 and not grande else str(par_typefully()["id"])
                con.execute("UPDATE unes SET x = ? WHERE jour = ? AND journal = ?", (ident, *cle))
                con.commit()
                n += 1
            if reste_fb:
                # une langue par post : le français en légende, l'anglais en commentaire (l'espagnol est sur l'image)
                legende = f"📰 {nom} · la une du {jour.day} {MOIS_FR[jour.month - 1]}\n\n" + "\n".join(
                    f"▪️ {t['fr']}" for t in titres if t.get("fr"))
                fb = facebook_photo(page, jeton, image, legende)
                anglais = "\n".join(f"▪️ {t['en']}" for t in titres if t.get("en"))
                if fb.get("id") and anglais:
                    commenter(str(fb["id"]), f"🇬🇧 {nom} front page\n\n{anglais}", jeton)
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


def typefully_api(chemin, corps=None, methode=None):
    """Appelle l'API Typefully v2 (clé : TYPEFULLY_API_KEY, compte : "typefully_social_set" dans config.json) ; methode : "PATCH"
    pour modifier un brouillon (GET sans corps, POST avec)."""
    req = urllib.request.Request((TYPEFULLY.format(CONFIG["typefully_social_set"]) + chemin).rstrip("/"),
                                 json.dumps(corps).encode() if corps is not None else None,
                                 {"Authorization": f"Bearer {reglage('typefully_api_key')}", "Content-Type": "application/json"},
                                 method=methode)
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


def telecharger_image(url, article_id, lien=""):
    """Image principale de l'article source -> (nom de fichier, octets) ; ValueError si ce n'est pas une image de 5 Mo au plus
    (limite de X). `lien` : l'article, sans lequel Tribuna refuse ses photos (403, 27 déc.)."""
    with ouvrir(url, origine=lien) as r:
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


def images_thread(t):
    """Photo principale puis galerie (séances d'entraînement du club), sans doublon, au plus "max_images_tweet" (20 sur X
    depuis le 12 nov. 2026, essai via Typefully réussi le 18 nov.)."""
    galerie = json.loads((t["galerie"] if "galerie" in t.keys() else "") or "[]")
    urls, vues = [], set()
    for u in [t["image"], *galerie]:
        cle = (u or "").split("?")[0].rsplit("_", 1)[-1]  # même photo sous deux noms : ND_ENTRENAMIENTO_03_DB11662 = 13_DB11662
        if u and cle not in vues:
            vues.add(cle)
            urls.append(u)
    return urls[:CONFIG.get("max_images_tweet", 4)]


PROMPT_PHOTO = """Lis l'image {fichier}. Elle doit illustrer un tweet sur cet article de presse, qui parle du Real Madrid.
Journal : {journal}. Auteur : {auteur}. Titre : {titre}
Nom du fichier d'origine : {nom}
Article : {texte}

Juge ce que l'image met en évidence, pas la signature posée dessus. Elle convient si c'est le football, une personne ou un lieu dont
parle l'article, ou son sujet : photo ou visuel fait pour cette nouvelle. Elle ne convient pas si elle servirait à n'importe quel article
(logo de journal, bandeau de rubrique avec son nom ou un jour de la semaine), ou si c'est une capture de texte, le portrait de l'auteur de l'article, l'image d'une vidéo (bouton de lecture, journaliste qui parle face caméra chez lui ou en studio), ou une image sans rapport visible avec
l'article. Tu ne reconnais pas la personne : fie-toi au nom du fichier ; s'il ne dit rien non plus, elle convient.{reprise}
Réponds UNIQUEMENT en JSON : {{"montre": "5 mots", "convient": true ou false}}"""


REPRISE = """
Photo reprise d'un autre article : elle ne convient que si une seule personne est en évidence, dans un cadre de football (match,
entraînement, banc, conférence de presse), sans montage."""


def photo_convient(t, url):
    """Claude regarde la photo (22 déc. : logo de L'Équipe, bandeau de la revue de presse de La Galerna). Réponse illisible : gardée."""
    from PIL import Image
    fichier = BASE / f"photo-{t['article_id']}.jpg"
    try:
        with Image.open(io.BytesIO(telecharger_image(url, t["article_id"], t["lien"])[1])) as im:
            im = im.convert("RGB")
            im.thumbnail((512, 512))
            im.save(fichier, "JPEG")
        r = appeler_claude(PROMPT_PHOTO.format(
            fichier=fichier, journal=t["journal"], auteur=t["auteur"] or "inconnu", titre=t["titre_original"] or t["titre"],
            nom=urllib.parse.unquote(url.split("?")[0].rsplit("/", 1)[-1]), texte=(t["texte"] or "")[:1500],
            reprise=REPRISE if "reprise" in t.keys() else ""),
            CONFIG.get("modele_photo", "haiku"), outils="Read")
    finally:
        fichier.unlink(missing_ok=True)
    return not re.search(r'"convient"\s*:\s*false', r)


def photos_article(t):
    """Photos du corps de l'article, 3 au plus : journaux lus par l'API WordPress seulement ; [] pour les autres."""
    flux = next((f for f in CONFIG["flux"] if f.get("wordpress") and f["nom"] == t["journal"]), None)
    if not flux:
        return []
    slug = urllib.parse.urlsplit(t["lien"]).path.strip("/").rsplit("/", 1)[-1]
    return [m["url"] for p in lire_wordpress(f"{flux['url'].split('?')[0]}?slug={slug}") for m in p["media_content"]][:3]


def photo_choisie(t):
    """La photo principale si elle convient, sinon la première du corps qui convient, sinon "" (photo_joueur prend la suite).
    Claude ne répond pas : la photo principale est gardée, le tweet n'attend pas."""
    try:
        if t["image"] and photo_convient(t, t["image"]):
            return t["image"]
    except (OSError, ValueError) as err:  # image refusée par son site ou inutilisable (format, poids)
        print(f"  ! photo de l'article {t['article_id']} illisible ({err})")
    except ErreurClaude as err:
        print(f"  ! photo de l'article {t['article_id']} pas vérifiée ({err})")
        return t["image"]
    try:
        return next((u for u in photos_article(t) if u != t["image"] and photo_convient(t, u)), "")
    except (ErreurClaude, OSError, ValueError) as err:
        print(f"  ! photos du corps de l'article {t['article_id']} pas vérifiées ({err})")
        return ""


def photo_joueur(con, t, essais=3):
    """Photo d'un article des 30 derniers jours dont le titre nomme une personne du titre de `t`, et aucune autre du Real ; "" sinon
    (27 déc. : la couverture générée passait pour un tweet sans image). Une photo déjà reprise (deux articles) ne ressert pas."""
    cites = lambda titre: personnes_citees(re.sub(r"\W", " ", plat(titre)))  # noqa: E731 - « Dumfries: »
    titre = plat(t["titre_original"])
    recents = con.execute("SELECT image, titre_original, lien FROM articles WHERE image != '' AND date >= strftime('%Y-%m-%dT%H:%M:%S', 'now', '-30 days')"
                          " AND id != ? GROUP BY image HAVING count(*) = 1 ORDER BY date DESC", (t["article_id"],)).fetchall()
    # titres qui commencent par la personne d'abord : elle en est le sujet, donc sur la photo
    choix = [(titre.find(p), plat(a[1]).find(p), a) for p in cites(titre) for a in recents if cites(a[1]) == {p}]
    for _, _, (image, _, lien) in sorted(choix, key=lambda c: c[:2])[:essais]:
        try:
            if photo_convient({**dict(t), "lien": lien, "reprise": True}, image):
                return image
        except (OSError, ValueError) as err:
            print(f"  ! photo reprise pour l'article {t['article_id']} illisible ({err})")
        except ErreurClaude as err:
            print(f"  ! photo reprise pour l'article {t['article_id']} pas vérifiée ({err})")
            break
    return ""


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
        if "post" not in r:
            raise ValueError(r.get("message") or "post refusé par Buffer")
        if r["post"]["status"] == "error":  # Buffer relance seul (15 déc. : publié 2 s après, puis doublon par Typefully)
            raise BufferIncertain("Buffer : publication en erreur")
        return r["post"]
    except BufferIncertain:
        time.sleep(ATTENTE_BUFFER_INCERTAIN)  # le post peut paraître après la réponse
        post = deja_sur_buffer(texte)  # parti malgré tout : pas de doublon par Typefully
        if post:
            return post
        raise


ATTENTE_BUFFER_INCERTAIN = 20  # secondes ; relance de Buffer vue 2 s après l'erreur (15 déc.), 10x de marge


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
    """X refuse la publication immédiate d'un post qui contient un lien (403 de Typefully) : une éventuelle réponse est retirée
    (plus de réponse avec le lien depuis le 6 déc.). Retourne (textes, quand) ; si le tweet lui-même a un lien, tout
    part 2 minutes plus tard."""
    if URL.search(tweet):
        return [x for x in (tweet, reponse) if x], (datetime.now(timezone.utc) + timedelta(minutes=2)).isoformat(timespec="seconds")
    return [tweet], "now"


def orateur(tweet):
    """Qui parle, d'après l'étiquette du 1er tweet : « 🎙️ مؤتمر مورينيو | » et « 🗣️ مورينيو | » donnent « مورينيو »."""
    m = ETIQUETTE.match(tweet.strip())
    return re.sub(r"[^\w\s]", "", m[0]).replace("مؤتمر", "").strip() if m else ""


def medias_thread(t):
    """Identifiants Typefully des photos de l'article source (à remplacer dans Typefully avant la publication). Une photo refusée
    est passée ; les autres erreurs remontent à l'envoi du thread."""
    medias = []
    for i, url in enumerate(images_thread(t)):
        try:
            medias.append(typefully_image(*telecharger_image(url, f"{t['article_id']}-{i}", t["lien"] or "")))
        except (OSError, ValueError) as err:
            print(f"  ! Typefully : image de l'article refusée ({err})")
    return [m for m in medias if m]


def photo_trouvee(con, t):
    """Adresse de la photo d'un post « 📸 », ou None : il ne part jamais sans (choix du 22 déc.). Celle de la base si elle se
    télécharge, sinon celle de la page, relue (vidéo d'AS lue 4 min après sa mise en ligne, sans image ; elle y était le soir).
    Un essai par heure : AS refuse la lecture simple, chaque relecture coûte une requête Bright Data."""
    from commun import lire_page_secours, meta_article
    con.execute("CREATE TABLE IF NOT EXISTS essais_photo (article_id INTEGER PRIMARY KEY, date TEXT)")
    der = con.execute("SELECT date FROM essais_photo WHERE article_id = ?", (t["article_id"],)).fetchone()
    if der and maintenant() - datetime.fromisoformat(der[0]) < timedelta(hours=1):
        return None
    a = {"journal": t["journal"], "image": t["image"]}
    for relire in (False, True):
        try:
            if relire:
                a["image"] = meta_article(t["lien"], lire_page_secours(t["lien"], si_quota=True))["media_content"][0]["url"]
            telecharger_image(images_thread(a)[0], t["article_id"], t["lien"])
        except Exception as err:  # noqa: BLE001 - pas d'image, image inutilisable ou page illisible
            print(f"  ! photo de l'article {t['article_id']} introuvable ({err})")
            continue
        con.execute("UPDATE articles SET image = ? WHERE id = ?", (a["image"], t["article_id"]))
        con.commit()
        return a["image"]
    con.execute("INSERT OR REPLACE INTO essais_photo VALUES (?, ?)", (t["article_id"], maintenant().isoformat(timespec="seconds")))
    con.commit()
    return None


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


def vers_typefully(con, dossier):
    """Dépose les nouveaux tweets dans Typefully, avec la photo de l'article source (sinon une photo récente du joueur, sinon sans image), sans réponse : au prochain créneau libre de sa file (publiés seuls, le plus ancien d'abord) si "typefully_publish_at" vaut
    "next-free-slot" dans config.json, sinon en brouillons à publier à la main."""
    connexion_posts(con)
    if not reglage("typefully_api_key") or not CONFIG.get("typefully_social_set"):
        print("  ! Typefully : TYPEFULLY_API_KEY ou typefully_social_set manquant, dépôt ignoré")
        return 0
    carte_tirage(con)
    n, plafond, echec = 0, False, None
    import conference
    # conférence du Real : le direct est seul à publier ses réponses (décision 1 du 6 déc.) ; une réponse partie il y a moins
    # de 20 min retient les autres nouvelles (pas au milieu de la conférence) ; dès le lancement du direct, pas à sa 1re réponse
    # (17 déc. : opinion partie à 22 h 05, direct lancé à 21 h 56, 1re réponse à 22 h 04)
    session = conference.session_recente()
    direct = conference.en_direct() or bool(session and not session.get("fini"))
    retenir = opinions_retenues()
    from calendrier import dernier_coup_envoi
    coup = dernier_coup_envoi()
    quota_bas = quota_typefully_bas()
    from selection import jour_de_match, leger_seul
    deja_direct = conference.tweets_recents()  # réponses déjà tweetées par le direct : doublons
    couverts = conference.orateurs_couverts()
    for t in con.execute("SELECT t.article_id, t.tweet, t.reponse, t.date AS cree, a.* FROM posts t JOIN articles a ON a.id = t.article_id"
                         " WHERE t.typefully IS NULL"
                         " ORDER BY (t.tweet LIKE '📋%' AND a.lien LIKE 'https://www.realmadrid.com/%') DESC,"  # onze du club avant celui d'un média
                         " (a.section = 'actus' OR a.mode = 'info') DESC, t.article_id LIMIT ?", (CONFIG.get("max_threads", 10),)).fetchall():
        tweet, reponse = t["tweet"], t["reponse"]
        conf = t["mode"] == "conference" or est_conference(tweet)  # l'étiquette compte aussi : le tri a pu dire « info »
        # récapitulatif de conférence tiré d'un direct, Marca après le match, AS avant (choix du 28 nov.) : traité comme celui du club,
        # jamais laissé au direct ni écarté en doublon de ses déclarations ; il attend seulement la fin du direct
        # récapitulatif de conférence (tiré du registre du direct, ou ancien lien de Marca) : traité comme celui du club
        recap = bool(conference.RECAP.search(t["lien"] or ""))
        # conférence du Real seulement : « 🎙️ » ou l'entraîneur nommé ; l'adversaire (« 🗣️ ريال سوسيداد », Matarazzo, 1er déc.)
        # et les déclarations d'après-match (télé, zone mixte : « 💬 بعد المباراة ») partent comme des nouvelles
        du_real = est_conference(tweet) or CONFIG.get("entraineur", "mourinho") in plat(f"{t['titre_original'] if 'titre_original' in t.keys() else ''} {t['lien']}")
        # couverte par le direct, quel que soit le média : un orateur du direct nommé en 1re ligne (« مؤتمر مورينيو وكوكوريا »)
        couverte = any(n in tweet.strip().split("\n")[0] for n in couverts)
        if conf and du_real and couverte and not recap and not est_apres_match(tweet):
            print(f"  Typefully : article {t['article_id']} écarté (conférence : publiée par le direct)")
            ecarter(con, t["article_id"], "conférence : publiée par le direct")
            continue
        if direct and not est_officiel(t) and not est_liste(tweet) and not est_apres_match(tweet) and not recap:
            # la liste et les déclarations d'après-match (« 💬 بعد المباراة ») partent dès qu'elles sortent ; retenue, une
            # nouvelle part au premier passage 20 min après la dernière réponse de la conférence
            continue
        # une nouvelle part tout de suite ; une opinion attend le prochain créneau de la file (toutes les 5 min, 24 h sur 24)
        nouvelle = est_nouvelle(t)
        if retenir and not nouvelle:
            continue
        if quota_bas and not nouvelle:  # la réserve du mois va aux nouvelles, au direct et aux conférences
            if maintenant() - datetime.fromisoformat(t["cree"]) > timedelta(hours=24):  # pas de vieilles opinions au retour du quota
                ecarter(con, t["article_id"], "quota Typefully")
            continue
        if tweet.startswith(LEGER) and leger_seul(con, t["lien"], t["cree"]):  # sinon : a_regrouper
            photo = None if jour_de_match() else photo_trouvee(con, t)
            if not photo:
                continue  # attend la fin du jour de match ou une photo, 6 h au plus
            t = {**dict(t), "image": photo}
        # rédigée avant le coup d'envoi, retenue pendant le match : périmée, comme dans le plan (20 déc. : « 50 % de buts en plus
        # hors du Bernabéu » sorti après le 0-3 de Riazor)
        if not nouvelle and coup and datetime.fromisoformat(t["cree"]) < coup:
            print(f"  Typefully : article {t['article_id']} écarté (opinion d'avant le match)")
            ecarter(con, t["article_id"], "opinion d'avant le match")
            continue
        if not (est_officiel(t) or recap):  # « officiel » réservé au site du club : la presse passe en خبر au lieu d'être bloquée
            tweet = re.sub(r"^\s*✅\s*رسميًا\s*\|", "📰 خبر |", tweet)  # (arbitre désigné, Defensa Central, 1er déc.)
        motifs = controler_post(con, t["article_id"], tweet, est_officiel(t) or recap, deja_direct if conf else ())
        if est_liste(tweet) and liste_autre_match(t):  # brouillon signalé par la régie ; ne compte pas comme doublon (ENVOYES)
            motifs.append("liste d'un autre match")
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
        carte = None
        if est_onze(tweet) and not motifs:  # composition officielle (une par match, controler_post)
            import onze
            # les 11 noms partent tout de suite, la carte suit en 2e post (carte_onze, choix du 13 déc.). Le club fait foi ; un média
            # doit annoncer le onze comme officiel, dans les 80 min avant le match, avec des noms connus. Sinon : titre et carte ensemble
            club = est_officiel(t)
            sur = onze.onze_complet(tweet, club) and (club or (onze.CONFIRME.search(t["titre_original"] or "") and onze.prochain()))
            if not sur:
                print(f"  composition : article {t['article_id']} sans 11 noms sûrs, il attend la carte")
                carte = onze.image(dossier)
                if not carte and onze.attendre():
                    continue  # positions pas encore confirmées : repris au passage suivant ; au coup d'envoi, il part sans image
            if carte:  # titre seul : la carte dit tout (le texte de Claude dépassait la consigne, 705 caractères le 9 déc.)
                tweet = tweet.strip().split("\n")[0]
                con.execute("UPDATE posts SET tweet = ? WHERE article_id = ?", (tweet, t["article_id"]))
        elif est_liste(tweet) and not motifs:  # liste des convoqués : la carte maison part avec le texte (option A, 8 déc.)
            import cartes
            import onze
            postes, debut = cartes.liste_du_club(t["lien"]), cartes.prochain_match()  # postes None (journal, page illisible) : texte seul
            tweet = avec_absents(tweet, postes and cartes.presents(postes), debut and onze.raisons_absences(debut))
            con.execute("UPDATE posts SET tweet = ? WHERE article_id = ?", (tweet, t["article_id"]))
            if postes:
                carte = cartes.image_liste(postes, tweet, dossier)
        tirage = est_tirage(t, tweet)
        quand = CONFIG.get("typefully_publish_at_actus") if nouvelle else None
        sortie = None if nouvelle or motifs else heure_opinion(con)
        if sortie and sortie > maintenant():  # opinion précédente pas encore sortie : celle-ci attend son heure ici, pas dans
            continue  # Typefully (12 déc. : programmée à 8 h, sortie à 9 h 24 au milieu de la conférence, que le direct ne retient pas)
        if quand == "now" and not motifs and not (est_liste(tweet) or est_onze(tweet)) and con.execute(  # liste et onze n'attendent jamais
                "SELECT count(*) FROM posts WHERE statut = 'immédiat' AND envoye >= strftime('%Y-%m-%dT%H:%M:%S', 'now', '-1 hour')"
        ).fetchone()[0] >= CONFIG.get("max_publications_heure", 8):
            plafond = True  # reporté au passage suivant, sans être bloqué
            continue
        # photo vérifiée juste avant l'envoi ; pas celles du club, ni les graphiques et cartes, ni les photos déjà choisies (direct, 📸)
        if not (est_officiel(t) or est_liste(tweet) or est_onze(tweet) or est_compo(tweet) or tirage or tweet.startswith(LEGER)
                or "?joueur#" in (t["lien"] or "")):
            photo = photo_choisie(t) or photo_joueur(con, t)
            if photo != (t["image"] or ""):
                print(f"  photo de l'article {t['article_id']} remplacée : {photo or 'aucune, texte seul'}")
                t = {**dict(t), "image": photo}
                con.execute("UPDATE articles SET image = ? WHERE id = ?", (photo, t["article_id"]))
                con.commit()
        try:
            if quand == "now" and not motifs:
                textes, quand = publication_immediate(tweet, reponse)
            else:
                textes = [x for x in (tweet, reponse) if x]

            import notes
            tableau = None if motifs else notes.image(con, t["article_id"], dossier)  # notes des joueurs seulement
            if quand == "now" and not motifs:  # posts.tweet reste entier : details_urgents, anti-doublon et audit le relisent
                textes[0] = alerte_courte(tweet) or textes[0]

            def par_typefully():
                # liste et onze : avec leur carte maison (sans carte : texte seul, celle du onze suit, carte_onze) ; tirage : texte seul, sa carte suit (carte_tirage)
                if est_liste(tweet) or est_onze(tweet) or tirage:
                    medias = [m for m in [carte and typefully_image(carte.name, carte.read_bytes())] if m]
                else:
                    medias = medias_thread(t)
                    if tweet.startswith(LEGER) and not medias and not motifs:
                        raise ValueError("« 📸 » sans photo")  # repris au passage suivant
                    if image := tableau and typefully_image(tableau[0].name, tableau[0].read_bytes()):
                        medias, textes[0] = [image, *medias], tableau[1]  # tableau puis photo de l'article ; sinon la liste en texte
                posts = [{"text": x} for x in textes]
                if medias:
                    posts[0]["media_ids"] = medias
                titre = (f"⛔ {', '.join(motifs)} | " if motifs else "") + t["titre"]
                corps = {"draft_title": titre[:500], "platforms": {"x": {"enabled": True, "posts": posts}}}
                if not motifs and (quand or CONFIG.get("typefully_publish_at")):  # bloqué : simple brouillon, publié à la main
                    corps["publish_at"] = quand or CONFIG["typefully_publish_at"]
                return typefully_api("drafts", corps)
            categorie = ("liste" if est_liste(tweet) else "compo" if est_compo(tweet) else "conference" if conf
                         else "declaration" if tweet.lstrip().startswith(("🗣", "💬")) else "nouvelle" if nouvelle else None)
            urls = [] if est_liste(tweet) or est_onze(tweet) or tirage else images_thread(t)
            # Buffer : tweet seul publié tout de suite, avec les photos de l'article (Buffer va les chercher à leur adresse) ou sans
            # image ; une carte maison (liste, onze, notes) est sur le disque, sans adresse publique : Typefully
            if categorie and not motifs and quand == "now" and len(textes) == 1 and not (carte or tableau):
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
        if tableau:
            con.execute("UPDATE posts SET tweet = ? WHERE article_id = ?", (textes[0], t["article_id"]))
        con.execute("UPDATE posts SET typefully = ?, statut = ?, envoye = ? WHERE article_id = ?",
                    (ident, statut, maintenant().isoformat(timespec="seconds"), t["article_id"]))
        if sortie:
            con.execute("INSERT INTO heures_opinions VALUES (?)", (sortie.isoformat(timespec="seconds"),))
        con.commit()
        n += 1
    details_urgents(con)
    carte_onze(con, dossier)
    if plafond:
        print(f"  ! Typefully : plafond de {CONFIG.get('max_publications_heure', 8)} publications immédiates par heure atteint,"
              " la suite au prochain passage")
    if n or echec:  # panne seulement si rien n'est passé : un tweet refusé seul ne l'est pas
        noter(con, "Typefully", None if n else echec)
    return n


def alerte_courte(tweet):
    """Ligne 1 d'un « 🚨 عاجل » qui a des détails, sinon None. L'alerte part en deux tweets autonomes (choix du 29 déc.) : cette ligne,
    puis le tweet entier (details_urgents). Pas de fil : X refuse les réponses par l'API."""
    ligne, _, reste = tweet.strip().partition("\n")
    if not ligne.startswith("🚨") or not any(l.strip() and not LIGNE_TAGS.fullmatch(l.strip()) for l in reste.split("\n")):
        return None
    return ligne.strip()


DELAI_DETAILS = timedelta(minutes=2)  # entre l'alerte et ses détails (choix du 29 déc.)
ABANDON_DETAILS = timedelta(minutes=20)  # jamais publiés plus tard que ça après l'alerte


def details_urgents(con):
    """2e tweet d'une alerte partie seule en ligne 1 : le tweet entier, avec les mêmes images, programmé dans
    Typefully (les passages sont trop espacés pour ce délai), une fois (table visuels_tirage), repris en cas d'échec jusqu'à ABANDON_DETAILS."""
    con.execute("CREATE TABLE IF NOT EXISTS visuels_tirage (tweet_id TEXT PRIMARY KEY, typefully TEXT, envoye TEXT)")
    depuis = (maintenant() - ABANDON_DETAILS + DELAI_DETAILS).isoformat(timespec="seconds")
    for r in con.execute("SELECT p.article_id, p.tweet, a.* FROM posts p JOIN articles a ON a.id = p.article_id"
                         " WHERE p.statut = 'immédiat' AND p.envoye >= ? AND p.tweet LIKE '🚨%'"
                         " AND 'details-' || p.article_id NOT IN (SELECT tweet_id FROM visuels_tirage) ORDER BY p.envoye",
                         (depuis,)).fetchall():
        if not alerte_courte(r["tweet"]):
            continue
        try:
            medias = [] if est_tirage(r, r["tweet"]) else medias_thread(r)  # tirage : texte seul, comme son alerte, sa carte suit
            ident = str(typefully_api("drafts", {
                "draft_title": f"🚨 {r['titre']}"[:500], "publish_at": (datetime.now(timezone.utc) + DELAI_DETAILS).isoformat(timespec="seconds"),
                "platforms": {"x": {"enabled": True, "posts": [{"text": r["tweet"], **({"media_ids": medias} if medias else {})}]}}})["id"])
        except (OSError, KeyError, ValueError) as err:
            print(f"  ! détails de l'alerte {r['article_id']} non envoyés ({err}) {detail(err)}, repris au prochain passage")
            noter(con, "Détails d'une alerte 🚨", f"{err} {detail(err)}")
            continue
        con.execute("INSERT INTO visuels_tirage VALUES (?, ?, ?)", (f"details-{r['article_id']}", ident, maintenant().isoformat(timespec="seconds")))
        noter(con, "Détails d'une alerte 🚨")


def carte_onze(con, dossier):
    """2e post de la composition officielle (choix du 13 déc.) : la carte du terrain, une fois, dès que les positions sont confirmées
    et avant le coup d'envoi ; seulement si les noms sont partis en texte (« ▪️ » : avec sa carte, le post n'a que son titre)."""
    import onze
    if not onze.prochain():
        return
    depuis = (maintenant() - timedelta(hours=3)).isoformat(timespec="seconds")
    r = next((r for r in con.execute("SELECT article_id, tweet FROM posts WHERE statut IN ('immédiat', 'file') AND envoye >= ?"
                                     " ORDER BY envoye DESC", (depuis,)) if est_onze(r[1]) and "▪️" in r[1]), None)
    if not r or con.execute("SELECT 1 FROM visuels_tirage WHERE tweet_id = ?", (f"onze-{r[0]}",)).fetchone():
        return
    # titre différent du 1er post, avec le même adversaire
    titre = "📋 تشكيلة ريال مدريد على أرض الملعب" + "".join(r[1].strip().split("\n")[0].partition(" أمام ")[1:])
    publier_carte(con, f"onze-{r[0]}", lambda: onze.image(dossier), titre, "carte de la composition", attente=0)


TEXTE_TIRAGE = "🆚 منافس ريال مدريد في القرعة\n\n#ريال_مدريد"


def carte_tirage(con):
    """Cartes maison d'un tirage, après le tweet « 🚨 » (moins de 2 h) : la carte de l'adversaire en 2e post, toujours (choix
    du 8 déc.) ; puis, pour la Ligue des champions hors phase de ligue, le tableau jusqu'à la finale en 3e post (choix du
    8 déc. ; seulement quand FotMob a les 8 matchs des 8es avec le Real). Chacune une fois par tirage, une tentative par 10 min
    (l'adversaire doit être au calendrier FotMob du Real pour son blason)."""
    con.execute("CREATE TABLE IF NOT EXISTS visuels_tirage (tweet_id TEXT PRIMARY KEY, typefully TEXT, envoye TEXT)")
    con.execute("CREATE TABLE IF NOT EXISTS verif_convocation (cle TEXT PRIMARY KEY, dernier TEXT)")
    depuis = (maintenant() - timedelta(hours=2)).isoformat(timespec="seconds")
    r = next((r for r in con.execute(
        "SELECT p.article_id AS aid, p.tweet, a.* FROM posts p JOIN articles a ON a.id = p.article_id WHERE p.statut IN"
        " ('immédiat', 'file') AND p.envoye >= ? ORDER BY p.envoye DESC", (depuis,)) if est_tirage(r, r["tweet"])), None)
    if not r:
        return
    import tempfile
    import cartes
    fait = lambda cle: con.execute("SELECT 1 FROM visuels_tirage WHERE tweet_id = ?", (cle,)).fetchone()  # noqa: E731
    if not fait(f"carte-{r['aid']}"):
        publier_carte(con, f"carte-{r['aid']}", lambda: cartes.image_tirage(r["tweet"], tempfile.gettempdir()), TEXTE_TIRAGE, "🆚 carte du tirage")
    elif competition_tirage(r) == "Champions League" and not fait(f"tableau-{r['aid']}"):
        publier_carte(con, f"tableau-{r['aid']}", lambda: cartes.image_tableau(tempfile.gettempdir()), TEXTE_TABLEAU, "tableau jusqu'à la finale")


TEXTE_TABLEAU = "🗺️ طريق ريال مدريد إلى النهائي\n\n#ريال_مدريد #دوري_أبطال_أوروبا"


def publier_carte(con, cle, fabriquer, texte, titre, attente=10):
    """Post Typefully immédiat de la carte que `fabriquer` rend (PNG ou None), une fois (table visuels_tirage, clé `cle`),
    une tentative par `attente` minutes par carte (0 : à chaque passage)."""
    verif = cle.split("-")[0] + "_tirage"
    dernier = con.execute("SELECT dernier FROM verif_convocation WHERE cle = ?", (verif,)).fetchone()
    if dernier and dernier[0] > (maintenant() - timedelta(minutes=attente)).isoformat():
        return
    con.execute("INSERT OR REPLACE INTO verif_convocation VALUES (?, ?)", (verif, maintenant().isoformat(timespec="seconds")))
    con.commit()
    png = fabriquer()
    if not png:
        return
    try:
        media = typefully_image(png.name, png.read_bytes())
        if not media:
            raise ValueError("image pas prête")
        ident = typefully_api("drafts", {"draft_title": titre, "publish_at": "now", "platforms": {"x": {
            "enabled": True, "posts": [{"text": texte, "media_ids": [media]}]}}})["id"]
    except (OSError, KeyError, ValueError) as err:  # repris à la tentative suivante
        print(f"  ! Typefully : {titre} non envoyé ({err})")
        return
    con.execute("INSERT INTO visuels_tirage VALUES (?, ?, ?)", (cle, str(ident), maintenant().isoformat(timespec="seconds")))
    con.commit()
    print(f"  Typefully : {titre} publié")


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
        motif = f"{err} {detail(err)}"  # le corps de la réponse ne se lit qu'une fois
        print(f"  ! jour de match : envoi impossible ({motif}), repris au prochain passage")
        noter(con, "Jour de match", motif)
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


def competition_tirage(r):
    """Compétition d'un post de tirage (nom de COMPETITIONS_TIRAGE), None si inconnue ou en phase de ligue (8 adversaires)."""
    source = plat(" ".join(str(r[k] or "") for k in ("titre_original", "chapeau", "lien") if k in r.keys()))
    # le lien et les titres d'origine d'abord : notre tweet, rédigé, peut citer une autre compétition
    comp = next((c for texte in (source, r["tweet"]) for c, motif in COMPETITIONS_TIRAGE if re.search(motif, texte)), None)
    return None if PHASE_LIGUE.search(source + " " + r["tweet"]) else comp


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
        comp = competition_tirage(r)
        if comp:
            tirages.append((r, comp))
    return tirages


def suite_tirage(con, utc=None, page=None):
    """« 📅 تحدد الموعد » après le tweet « 🚨 » d'un tirage, dès que l'heure du match tiré est fixée sur la page calendrier
    du club (lue en entier, pas les 5 matchs de matchs.json), un post par match (aller et retour : deux), abandon au bout de
    3 semaines ; phase de ligue de la Ligue des champions exclue (choix de l'utilisateur du 6 déc.). Page lue au plus toutes les
    3 h, et seulement si un tirage attend sa suite. Tweet autonome : X interdit de publier des réponses par l'API (22 déc.). Retourne le nombre publié."""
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
        try:
            matchs = [m for m in calendrier.prochains(page, datetime.fromisoformat(r["envoye"]), n=100) if m.get("competition") == comp]
        except ValueError as err:
            print(f"  ! suite du tirage : {err}")
            return n
        if not matchs:
            continue  # match pas encore au calendrier du club
        groupe = [m for m in matchs if (m.get("journee"), m.get("tour")) == (matchs[0].get("journee"), matchs[0].get("tour"))][:2]  # aller, retour
        faits = {d for (d,) in con.execute("SELECT debut FROM suites_tirage WHERE article_id = ?", (r["id"],))}
        for m in [m for m in groupe if m["heure_fixee"] and m["debut"] not in faits and datetime.fromisoformat(m["debut"]) > utc]:
            try:
                tweet = texte_jour_de_match(m, noms_match(m), "📅 تحدد الموعد", date=True)
                ident = publier_x("nouvelle", tweet, con=con, typefully=lambda: typefully_api("drafts", {
                    "draft_title": f"تحدد الموعد {m['match']}", "publish_at": "now", "platforms": {"x": {"enabled": True, "posts": [{"text": tweet}]}}}))
            except (OSError, ValueError, KeyError, IndexError, AttributeError, ErreurClaude) as err:  # repris à la lecture suivante
                motif = f"{err} {detail(err)}"
                print(f"  ! suite du tirage : envoi impossible ({motif})")
                noter(con, "Suite du tirage", motif)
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
    suite = con.execute("SELECT typefully FROM visuels_tirage WHERE tweet_id = ?", (f"details-{article_id}",)).fetchone() if con.execute(
        "SELECT 1 FROM sqlite_master WHERE name = 'visuels_tirage'").fetchone() else None
    th = con.execute("SELECT typefully FROM posts WHERE article_id = ?", (article_id,)).fetchone()
    return lignes + adresse_x(con, th) + (adresse_x(con, suite) if suite else [])


def adresse_x(con, th):
    """Ligne à afficher pour un tweet à supprimer à la main ; th : (identifiant,) ou None."""
    lignes = []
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
