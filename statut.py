"""Tableau de bord de l'équipe d'agents : alertes classées par gravité, chiffres comparés à hier, graphiques, « daily » de
chaque agent et aide. Lit la base, l'historique GitHub Actions, l'issue du lundi, l'API Typefully et l'état de Buffer noté par le passage principal, sans appel à Claude.
Publié sur GitHub Pages après chaque passage.

    python statut.py        → statut/index.html, projet.html et architecture.html
"""
import json
import os
import re
import sqlite3
import subprocess
import sys
import urllib.request
from collections import Counter
from datetime import datetime, time, timedelta, timezone
from string import Template

from calendrier import LIVE, POST, PRE, phase_et_match
from commun import BASE, CONFIG, DB_PATH, GABARITS, e, maintenant, milliers, plat, restaurer_base
from performance import MIN_POSTS
from threads import ENVOYES, PARTIS, PUBLIES_FB, connexion_posts, heure_madrid, heure_montreal

SORTIE = BASE / "statut"
DEPOT = os.environ.get("GITHUB_REPOSITORY", "TemimiAlaaEddine/madridistas-arabes")
GH = f"https://github.com/{DEPOT}"
RUBRIQUES = {"actus": "Actus", "tactique": "Tactique", "mercato": "Mercato", "club": "Club", "debats": "Débats"}
JOURNAUX = {"marca": "Marca", "as": "AS"}
JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
PUBLIENT = [("mise_a_jour.yml", "Mise à jour du site et threads"), ("suivi_direct.yml", "Suivi du match en direct"),
            ("conference_direct.yml", "Conférence de presse en direct"), ("apres_match.yml", "Analyse d'après-match")]
ECART_NORMAL = 25  # % : en dessous, l'écart de vues d'une source ne veut rien dire (environ 35 vues par tweet)
SILENCE_MAX = 40  # min sans passage avant l'alerte « panne » (les passages tournent toutes les ~6 à 10 min)


def iso(d):
    return d.isoformat(timespec="seconds")


def hm(utc):
    """« 23/11 à 18 h 42 », heure de Madrid."""
    m = heure_madrid(utc)
    return f"{m:%d/%m} à {m:%H} h {m:%M}"


MASQUE = re.compile(r"(access_token|token|key|secret|password)=[^&\s\"'<>]+|\b[A-Za-z0-9_\-]{40,}\b|(?<=Bearer )[^\s\"',]+", re.I)


def masquer(texte):
    """Messages d'erreur affichés sur une page publique : aucun jeton ni clé, même collés dans une adresse."""
    return MASQUE.sub(lambda m: f"{m.group(1)}=…" if m.group(1) else "…", texte or "")


def api(chemin):
    """GET sur l'API GitHub (jeton facultatif : le dépôt est public)."""
    entetes = {"Accept": "application/vnd.github+json", "User-Agent": "statut-madridistas"}
    if os.environ.get("GH_TOKEN"):
        entetes["Authorization"] = "Bearer " + os.environ["GH_TOKEN"]
    with urllib.request.urlopen(urllib.request.Request(f"https://api.github.com/repos/{DEPOT}/{chemin}", headers=entetes), timeout=20) as r:
        return json.load(r)


ECHECS = ("failure", "timed_out", "startup_failure")


def alertes_workflows(workflows, derniers):
    """Blocages du Veilleur hors passages : fichier de workflow invalide (GitHub lui donne alors son chemin pour nom) et
    dernier run en échec des autres workflows. Un run « push » d'un workflow redevenu valide est l'ancien fichier
    invalide, déjà réparé (aucun workflow du dépôt ne se déclenche sur un push). derniers = {id: [runs, du plus récent]}."""
    alertes = []
    for wf in workflows:
        if wf["name"] == wf["path"]:
            alertes.append(f"fichier de workflow invalide : {wf['path']} (voir le courriel de GitHub)")
            continue
        if wf["path"].endswith(("mise_a_jour.yml", "revue_sources.yml")):
            continue  # passages : bilan du Veilleur ; revue : fiches du lundi
        run = next((r for r in derniers.get(wf["id"], []) if r.get("event") != "push" and r.get("status") == "completed"), None)
        if run and run.get("conclusion") in ECHECS:
            alertes.append(f"workflow « {wf['name']} » en échec ({run['created_at'][:16].replace('T', ' ')} UTC) : voir l'onglet Actions")
    return alertes


def revues_ouvertes(issues):
    """Issues « Revue des sources » encore ouvertes : décisions à cocher (puis commentaire /appliquer)."""
    return [{"numero": i["number"], "titre": i["title"], "url": i["html_url"],
             "a_decider": len(re.findall(r"^\s*- \[[ xX]\] (?:Retirer le flux|Ajouter le flux|Ajouter la graphie|Corriger la publication) `", i.get("body") or "", re.M))}
            for i in issues if i["title"].startswith("Revue des sources") and "pull_request" not in i]


def sante_issue(corps):
    """Lignes de la section « Santé technique » (sante.py) du dernier rapport du lundi : [(ok|alerte|ko|info, texte)]."""
    m = re.search(r"^## Santé technique\s*$(.*?)(?=^## |\Z)", corps or "", re.M | re.S)
    sortie = []
    for ligne in (m.group(1).splitlines() if m else []):
        ligne = ligne.strip()
        if ligne.startswith("- "):
            etat = "ko" if "❌" in ligne else "alerte" if "⚠️" in ligne else "ok" if "✅" in ligne else "info"
            sortie.append((etat, masquer(re.sub(r"[*`]|❌|⚠️|✅", "", ligne[2:]).strip())))
    return sortie


def _section_issue(corps, titre):
    m = re.search(rf"^## {re.escape(titre)}[^\n]*\n(.*?)(?=^## |\Z)", corps or "", re.M | re.S)
    return m.group(1) if m else ""


def _bilan_section(texte):
    """Tableau « Indicateur | Semaine | Semaine d'avant | Évolution » d'une section du bilan du lundi, médianes et
    post le plus vu. Parseur défensif : section absente ou format changé -> lignes vides et note, jamais d'exception
    (la régie ne doit pas planter pour un bilan illisible)."""
    lignes = []
    for nom, semaine, avant, evolution in re.findall(r"^\|\s*([^|]+?)\s*\|\s*([^|]*?)\s*\|\s*([^|]*?)\s*\|\s*([^|]*?)\s*\|$", texte, re.M):
        # seuls les indicateurs du premier tableau : les classements qui suivent ont la même forme
        if nom in ("Publications", "Vues", "Vues de la Page", "Interactions", "Interactions des lecteurs"):
            lignes.append((nom, semaine, avant, evolution))
    medianes = re.search(r"Vues médianes par post(?: \(semaine\))? : ([\d\s.,]+)\. Interactions médianes(?: par post)? : ([\d\s.,]+)\.", texte)
    abonnes = re.search(r"^(?:\| )?Abonnés(?: :| \|) (\d[\d\s]*?)(?:\.| \|)", texte, re.M)  # « | Abonnés | » : bilans d'avant 2027
    top = re.search(r"^- (.+? interactions)\b.*? : \[(.*)\]\((https?://[^)]*)\)$", texte, re.M)
    table = re.search(r"^\| Source à type égal \|.*\n\|[-|]+\n((?:\|.*\n?)*)", texte, re.M)  # stats_api.sources_a_type_egal
    sources = {nom: int(v) for nom, v in re.findall(r"^\| (.+?) \| \d+ \| ([+-]\d+) % \|", table[1] if table else "", re.M)}
    note = next((masquer(l.strip()) for l in texte.splitlines()
                 if l.strip().startswith(("⚠️", "❌", "Jeton ou Page absent", "Aucun post lu"))), "")
    return {"lignes": lignes, "abonnes": abonnes.group(1) if abonnes else "", "medianes": (medianes.group(1), medianes.group(2)) if medianes else None,
            "top": (top.group(2), top.group(3), top.group(1)) if top else None, "note": note, "sources": sources}


def bilan_issue(corps):
    """Volets Facebook (performance.py) et X (stats_api.py) du bilan du lundi, relus dans l'issue : la régie est
    régénérée à chaque passage, elle ne peut pas appeler Buffer à chaque fois (quota de requêtes)."""
    return {"facebook": _bilan_section(_section_issue(corps, "Tableau de bord Facebook")),
            "x": _bilan_section(_section_issue(corps, "Bilan X"))}


def _vues_semaine(volet, colonne=1):
    """Vues de la semaine (colonne 1) ou de la semaine d'avant (colonne 2)."""
    for ligne in volet["lignes"]:
        if ligne[0].startswith("Vues"):
            try:
                return int(re.sub(r"\s", "", ligne[colonne]))
            except ValueError:
                return None
    return None


def bilan_regie(rapports):
    """Carte « Bilan de la semaine » : dernier bilan du lundi (X et Facebook) et tendance des vues sur les
    4 derniers bilans — les décisions se prennent sur 4 semaines, pas une. rapports : issues, de la plus récente
    à la plus ancienne, comme l'API GitHub les donne."""
    if not rapports:
        return None
    dernier = rapports[0]
    par_jour = {}
    for r in rapports:  # revue relancée le même jour (7 déc.) : seule la plus récente compte
        par_jour.setdefault(r["created_at"][:10], r)
    tendance, suivant = [], None
    for jour, r in list(par_jour.items())[:4]:
        b = bilan_issue(r.get("body"))
        # volet absent ce lundi-là : le bilan suivant, une semaine après, donne ses vues en « semaine d'avant »
        voisin = suivant and 5 <= (datetime.fromisoformat(suivant[0]) - datetime.fromisoformat(jour)).days <= 9
        vues = [v if (v := _vues_semaine(b[c])) is not None or not voisin else _vues_semaine(suivant[1][c], 2) for c in ("x", "facebook")]
        tendance.insert(0, (jour[8:10] + "/" + jour[5:7], *vues))
        suivant = (jour, b)
    return {"numero": dernier["number"], "url": dernier["html_url"], "date": dernier["created_at"],
            **bilan_issue(dernier.get("body")), "tendance": tendance}


def lire_github(depuis):
    """Passages du workflow depuis `depuis` (UTC), dernière revue du lundi, alertes des autres workflows, revues ouvertes et
    dernier rapport du lundi (santé) ; vides si l'API ne répond pas, avec la raison dans `erreur`."""
    passages, revue, alertes, revues, sante, bilan, erreur = [], None, [], [], None, None, None
    try:
        # sans le filtre « created » de l'API : il passe par un index en retard (~1 h 30 le 2 déc.), d'où une fausse « panne »
        borne = f"{depuis:%Y-%m-%dT%H:%M:%SZ}"
        for page in range(1, 11):  # 2 jours à un passage toutes les 5 min ≈ 6 pages
            lot = api(f"actions/workflows/mise_a_jour.yml/runs?per_page=100&page={page}")["workflow_runs"]
            passages += [p for p in lot if p["created_at"] >= borne]
            if len(lot) < 100 or lot[-1]["created_at"] < borne:
                break
        revue = (api("actions/workflows/revue_sources.yml/runs?per_page=1")["workflow_runs"] or [None])[0]
        workflows = api("actions/workflows?per_page=100")["workflows"]
        derniers = {wf["id"]: api(f"actions/workflows/{wf['id']}/runs?per_page=5")["workflow_runs"] for wf in workflows
                    if not wf["path"].endswith(("mise_a_jour.yml", "revue_sources.yml"))}
        alertes = alertes_workflows(workflows, derniers)
        revues = revues_ouvertes(api("issues?state=open&per_page=50"))
        # dépôt public : seules les issues du workflow, jamais celle d'un inconnu au même titre ; 100 pour couvrir 4 lundis
        rapports = [i for i in api("issues?state=all&creator=github-actions%5Bbot%5D&per_page=100")
                    if i["title"].startswith("Revue des sources") and "pull_request" not in i]
        if rapports:
            rapport = rapports[0]
            sante = {"numero": rapport["number"], "url": rapport["html_url"], "date": rapport["created_at"], "ouverte": rapport["state"] == "open", "lignes": sante_issue(rapport.get("body"))}
            bilan = bilan_regie(rapports)
    except (OSError, ValueError, KeyError) as err:
        erreur = masquer(str(err))
        print(f"  ! statut : API GitHub injoignable ({erreur}), tableau sans les passages")
    return passages, revue, alertes, revues, sante, bilan, erreur


def compter(con, table, col, a, b, cond="1"):
    try:
        return con.execute(f"SELECT count(*) FROM {table} WHERE {col} >= ? AND {col} < ? AND {cond}", (iso(a), iso(b))).fetchone()[0]
    except sqlite3.OperationalError:  # table créée au premier usage
        return 0


def lignes(con, sql, *params):
    try:
        return con.execute(sql, params).fetchall()
    except sqlite3.OperationalError:
        return []


def pluriel(n, mot, participe=""):
    s = "s" if n > 1 else ""
    return f"{n} {mot}{s}" + (f" {participe}{s}" if participe else "")


def accorder(n, nom):
    """Nom de série (SERIES, au pluriel) accordé avec son nombre : « 1 tweet X », « 3 articles collectés »."""
    nom = nom[0].lower() + nom[1:]
    return f"{n} {nom if n > 1 else re.sub(r's\b', '', nom)}"


# marche à suivre affichée sur la fiche d'un agent « Bloqué » ou « T'attend »
MARCHES = {
    "collecteur": "Le système réessaie à chaque passage. Si rien n'est repéré pendant des heures, la revue du lundi dira quels flux ne répondent plus.",
    "redacteur": "Le système réessaie à chaque passage. Au 3e échec de suite, une issue « Alerte : envoi en échec » s'ouvre avec l'erreur : lis-la dans l'onglet Actions.",
    "controleur": "Ouvre la liste « Tweets bloqués » (zone Chiffres) : pour chaque brouillon encore dans Typefully, publie-le, corrige-le ou supprime-le.",
    "editeur_x": "Le système réessaie à chaque passage. Si ça dure : regarde les tuiles « Quota Typefully » (quota épuisé ?) et « Buffer » (compte X déconnecté ?), puis l'erreur dans l'onglet Actions.",
    "facebook": "Le système réessaie à chaque passage. Si l'erreur parle du jeton : renouvelle-le (python threads.py sur le PC, puis gh secret set FACEBOOK_PAGE_TOKEN, voir LISEZMOI).",
    "plan": "Ouvre la liste « Opinions écartées » : lance /script sur le lien d'une opinion qui méritait d'être publiée. Si ça se répète, lis le journal du passage de l'heure fixe (onglet Actions) : Claude indisponible ou réponse illisible.",
    "resume": "Le résumé n'est tenté qu'entre minuit et 3 h et n'est pas rattrapé : si tu y tiens, rédige-le avec /script.",
    "suite_tirage": "Si l'heure du match est connue, publie « 📅 تحدد الموعد » à la main ; sinon le post "
                    "« 🗓️ يوم المباراة » prendra le relais le jour du match.",
    "jour_match": "Lis l'erreur du passage dans l'onglet Actions. Le système réessaie jusqu'à midi (heure de Madrid) ; après, "
                  "publie-le à la main si tu y tiens (heure du match à Madrid et dans les capitales arabes).",
    "divers": "« على هامش اليوم » n'est tenté qu'entre minuit et 3 h et n'est pas rattrapé : ses petites nouvelles sont perdues "
              "pour X. Si ça se répète, lis l'erreur du passage de 0 h-3 h dans l'onglet Actions.",
    "unes": "Si tu veux les publier : onglet Actions → « Mise à jour du site et threads » → Run workflow, case « Publier tout de suite les unes ».",
    "archiviste": "Rien : les adresses manquantes sont relevées aux passages suivants.",
    "veilleur": "Ouvre l'onglet Actions et clique sur le dernier passage rouge pour lire l'erreur. S'il n'y a plus aucun passage : vérifie la tâche sur cron-job.org.",
    "sources": "Va dans « À faire » : ouvre l'issue, coche ce que tu acceptes, puis commente /appliquer.",
    "sante": "Lis la section « Santé technique » de l'issue du lundi : chaque ligne ❌ dit quoi faire.",
}


def agent(id_, emoji, nom, role, equipe, rangs, blocages=(), attente=(), actif=True, lien=None):
    etat = "bloque" if blocages else "attente" if attente else "demande" if equipe == "demande" else "ok" if actif else "repos"
    marche = MARCHES.get(id_, "Ouvre l'onglet Actions pour lire la dernière erreur.") if etat in ("bloque", "attente") else None
    if etat in ("bloque", "attente") and id_ in ("performance", "audit"):
        marche = "Relance la revue : onglet Actions → « Revue des sources » → Run workflow."
    return {"id": id_, "emoji": emoji, "nom": nom, "role": role, "equipe": equipe, "rangs": rangs,
            "blocages": list(blocages) + list(attente), "etat": etat, "marche": marche, "lien": lien}


GARDES = "Gardés pour « \u2068على هامش اليوم\u2069 »"  # arabe isolé : sinon le nombre qui suit change de place
AUTRES = "Autres tweets"
REGROUPES = f"id IN (SELECT article_id FROM posts WHERE {ENVOYES} AND NOT ({PARTIS}))"
SERIES = {  # nom : (table, colonne de date, condition)
    "Articles à tweeter": ("articles", "date", f"NOT {REGROUPES}"),
    GARDES: ("articles", "date", REGROUPES),  # à l'heure de collecte : les deux font toujours le total des articles
    "Tweets d'articles": ("posts", "coalesce(envoye, date)", PARTIS),
    AUTRES: ("autres_tweets", "date", "1"),  # noter_autres_tweets
    "Posts Facebook": ("page_facebook", "date", PUBLIES_FB),
}
PILES = {"Articles collectés": ["Articles à tweeter", GARDES], "Tweets X": ["Tweets d'articles", AUTRES],  # tuile = barre : séries
         "Posts Facebook": ["Posts Facebook"]}
EMPILEES = [nom for series in PILES.values() for nom in series[1:]]



def noter_autres_tweets(con, direct=None, sessions=None):
    """Table temporaire autres_tweets (date) : tout ce qui est parti sur X sans venir d'un article. liens_x (unes, résumés, vidéos,
    finances, analyses), plus le direct du match et les conférences, tenus à part. Un tweet de ces deux-là relayé par Typefully
    est déjà dans liens_x : retiré de leur compte. Un tweet écrit à la main dans X n'est connu nulle part."""
    import conference
    from calendrier import lire_direct
    dates = [d for d, in lignes(con, f"SELECT substr(date, 1, 19) FROM liens_x WHERE typefully NOT IN (SELECT typefully FROM posts WHERE {PARTIS})")]
    for debut, s in (lire_direct() if direct is None else direct).items():
        moments = [r[0] for r in s.get("reperes", [])] or [debut] * len(s.get("cles", []))
        dates += moments[len(s.get("relais", [])):]
    for s in conference.lire_etat() if sessions is None else sessions:  # heure de chaque tweet inconnue : celle du début
        n = len(conference.propres(s)) + bool(s.get("annonce")) + bool(s.get("tweet_fin")) - len(s.get("relais", []))
        dates += [s["debut"]] * n
    con.execute("DROP TABLE IF EXISTS temp.autres_tweets")
    con.execute("CREATE TEMP TABLE autres_tweets (date TEXT)")
    con.executemany("INSERT INTO autres_tweets VALUES (?)", [(d,) for d in dates])


# règle du Contrôleur (statut « bloqué : … ») → explication en clair
REGLES = [("conférence", "conférence de presse déjà publiée en direct : un 2e tweet ferait doublon"),
          ("en direct", "conférence de presse déjà publiée en direct : un 2e tweet ferait doublon"),
          ("doublon", "même nouvelle qu'un tweet déjà envoyé dans les 48 h"),
          ("autre match", "la liste ne nomme pas l'adversaire du prochain match : à publier à la main si c'est une erreur"),
          ("trop long", "le tweet dépasse la longueur permise"),
          ("source absente", "le tweet ne cite pas sa source"),
          ("engagement", "formule d'appel à l'engagement (« likez », « partagez »…)"),
          ("exclamation", "ton exagéré ou point d'exclamation")]


def expliquer(statut):
    regle = statut.split(":", 1)[-1].strip()
    sens = [t for cle, t in REGLES if cle in regle]
    return regle, (sens[0] if sens else "règle du contrôle qualité")


def suite_tirage(con, utc):
    """(en attente, publiées, alertes) de la suite du tirage (threads.suite_tirage) : tirages qui attendent leur tweet,
    tirage abandonné (3 semaines) dans les 7 derniers jours."""
    import threads
    titre = lambda r: r["tweet"].strip().split("\n")[0].rsplit("|", 1)[-1].strip()  # noqa: E731
    try:
        attente = threads.tirages_en_attente(con, utc)
        vieux = [r for r, _ in threads.tirages_en_attente(con, utc, threads.ATTENTE_SUITE + timedelta(days=7))
                 if datetime.fromisoformat(r["envoye"]) < utc - threads.ATTENTE_SUITE]
    except sqlite3.OperationalError:  # base sans posts ni articles (neuve)
        attente, vieux = [], []
    publiees = lignes(con, "SELECT count(*) FROM suites_tirage WHERE debut != 'fini' AND typefully IS NOT NULL")
    alertes = [alerte("surveiller", f"Suite du tirage abandonnée après 3 semaines ({titre(r)}).",
                      "L'heure du match n'a pas été fixée à temps sur le calendrier du club, ou l'envoi a échoué.", MARCHES["suite_tirage"])
               for r in vieux]
    en_attente = " · ".join(f"{titre(r)} ({c})" for r, c in attente) or "aucun tirage en attente"
    return en_attente, pluriel(publiees[0][0] if publiees else 0, "tweet", "publié"), alertes


def jour_de_match(con, utc, madrid):
    """(aujourd'hui, dernier, match du jour non publié ou None) pour le post « 🗓️ يوم المباراة » (threads.jour_de_match)."""
    from calendrier import lire_matchs
    try:
        matchs = lire_matchs()
    except (OSError, ValueError):
        matchs = []
    noms = {m["debut"]: m["match"] for m in matchs}
    publies = {d for (d,) in lignes(con, "SELECT debut FROM jours_match WHERE typefully IS NOT NULL")}
    dernier = max(publies, default=None)
    dernier = f"publié le {heure_madrid(datetime.fromisoformat(dernier)):%d/%m}" + (f" ({noms[dernier]})" if dernier in noms else "") if dernier else None
    m = next((m for m in matchs if m.get("heure_fixee") and heure_madrid(datetime.fromisoformat(m["debut"])).date() == madrid.date()), None)
    if not m:
        return "pas de match aujourd'hui", dernier, None
    if m["debut"] in publies:
        return f"publié sur X ({m['match']})", dernier, None
    if madrid.hour < 6:
        return "prévu à 6 h (heure de Madrid)", dernier, None
    return ("pas encore parti (nouvel essai jusqu'à midi)" if madrid.hour < 12 else "pas publié ce matin"), dernier, m["match"]


def conference_manquee(con, utc):
    """Match fini depuis 2 à 24 h (fin vue par le suivi du match, sinon coup d'envoi + 2 h) sans récapitulatif de la conférence
    d'après-match en base (direct du match de Marca ou page /ruedas-de-prensa/ du club, publié après le coup d'envoi) : nom du
    match, sinon None. 28 nov. : l'utilisateur a dû remarquer lui-même que la conférence n'était pas sortie."""
    from calendrier import lire_direct, lire_matchs
    try:
        matchs, direct = lire_matchs(), lire_direct()
    except (OSError, ValueError):
        return None
    for m in matchs:
        debut = datetime.fromisoformat(m["debut"])
        suivi = direct.get(m["debut"]) or {}
        fin = datetime.fromisoformat(suivi["fin_a"]) if suivi.get("fin_a") else debut + timedelta(hours=2)
        if not m.get("heure_fixee") or not timedelta(hours=2) <= utc - fin < timedelta(hours=24):
            continue
        if not lignes(con, "SELECT 1 FROM articles WHERE (lien LIKE '%-directo.html#link-%' OR lien LIKE '%#rueda-de-prensa'"
                           " OR lien LIKE '%/ruedas-de-prensa/%')"
                           " AND date >= ?", debut.isoformat(timespec="seconds")):
            return m["match"]
    return None


def alerte(niveau, quoi, pourquoi, action, lien=None, texte_lien=None):
    return {"niveau": niveau, "quoi": quoi, "pourquoi": pourquoi, "action": action, "lien": lien, "texte_lien": texte_lien}


NIVEAUX = {"panne": "Panne", "important": "Important", "surveiller": "À surveiller", "decision": "Décision"}


def repere(val, mediane):
    # shortcut: seuil fixe (moins de la moitié de la médiane des 7 jours précédents à la même heure), à ajuster si fausses alertes
    return "surveiller" if mediane >= 4 and val < mediane / 2 else "normal"


def donnees(con, utc, passages=(), revue=None, scripts=BASE / "scripts", rangement=BASE / "faits.json",
            alertes_gh=(), revues=(), quota=None, brouillons=None, sante=None, indispo=(), github_ok=True, calendrier_club=None,
            bright=None, bilan_semaine=None):  # pas « bilan » : donnees a déjà une fonction locale de ce nom
    dec = heure_madrid(utc) - utc
    madrid = utc + dec
    j0 = datetime.combine(madrid.date(), time()) - dec  # minuit à Madrid, en UTC
    hier, demain = j0 - timedelta(days=1), j0 + timedelta(days=1)
    pannes = {r[0]: r for r in lignes(con, "SELECT envoi, n, depuis, message FROM echecs")}
    indispo = list(indispo)
    alertes = []

    def panne(envoi):
        p = pannes.get(envoi)
        return [f"{envoi} en échec depuis {p[1]} passages : {masquer(p[3])[:140]}"] if p else []

    def deux(table, col, cond="1"):
        return compter(con, table, col, hier, j0, cond), compter(con, table, col, j0, demain, cond)

    # --- pipeline automatique
    vh, va = deux("vus", "date")
    ah, aa = deux("articles", "date")
    rubriques = lignes(con, "SELECT section, count(*) FROM articles WHERE date >= ? AND date < ? GROUP BY 1 ORDER BY 2 DESC", iso(j0), iso(demain))
    fh, fa = deux("faits", "date")
    dernier_rangement = json.loads(rangement.read_text(encoding="utf-8")) if rangement.exists() else None  # écrit par faits.py
    th, ta = deux("posts", "coalesce(envoye, date)", ENVOYES)  # contrôlés, regroupés compris
    ph, pa = deux(*SERIES["Tweets d'articles"])
    noter_autres_tweets(con)
    gardes = lambda n: f" · {accorder(n, GARDES)}" if n else ""  # noqa: E731
    gardes_h, gardes_a = map(gardes, deux(*SERIES[GARDES]))
    imm = compter(con, "posts", "coalesce(envoye, date)", j0, demain, "statut = 'immédiat'")
    bh, ba = deux("posts", "date", "statut LIKE 'bloqu%'")

    # tweets bloqués des 48 h : seuls ceux déposés en brouillon et encore dans Typefully t'attendent (brouillons = ids encore
    # en brouillon, None si illisible) ; « sans » (doublon, conférence déjà publiée) n'est jamais parti, rien à relire
    bloques, depuis48 = [], iso(utc - timedelta(hours=48))
    for date, statut, tf, journal, titre, lien in lignes(
            con, "SELECT t.date, t.statut, t.typefully, a.journal, a.titre, a.lien FROM posts t LEFT JOIN articles a ON a.id = t.article_id "
                 "WHERE t.date >= ? AND t.statut LIKE 'bloqu%' ORDER BY t.date DESC", depuis48) or lignes(  # sans titre ni lien : comptés quand même
            con, "SELECT date, statut, typefully, NULL, NULL, NULL FROM posts WHERE date >= ? AND statut LIKE 'bloqu%' ORDER BY date DESC", depuis48):
        regle, sens = expliquer(statut)
        if str(tf or "").isdigit():
            relire = brouillons is None or int(tf) in brouillons
            action = ("À relire : brouillon dans Typefully (publie, corrige ou supprime)" if brouillons is not None and relire else
                      "À vérifier dans Typefully (liste des brouillons illisible)" if relire else "Rien : brouillon déjà publié ou supprimé")
        else:
            relire, action = False, "Rien : jamais envoyé, aucun brouillon"
        bloques.append({"quand": hm(datetime.fromisoformat(date)), "journal": journal or "?", "titre": titre or "", "lien": lien,
                        "regle": regle, "sens": sens, "action": action, "relire": relire})
    b48 = sum(b["relire"] for b in bloques)
    perdues = opinions_perdues(con, utc)
    ecartees = opinions_ecartees(con, depuis48, perdues)
    publiees = opinions_publiees(con, depuis48)

    pfh, pfa = deux("page_facebook", "date", PUBLIES_FB)  # « publiés » : ni bloqués ni écartés (« sans : … »)
    xh, xa = deux("liens_x", "date")

    def resume(jour, table="resumes", vide="rien à résumer (aucun article la veille)"):
        r = lignes(con, f"SELECT typefully FROM {table} WHERE jour = ?", jour.isoformat())
        if not r:
            return None
        return vide if r[0][0] == "vide" else "publié sur X"
    r_auj, r_hier = resume(madrid.date() - timedelta(days=1)), resume(madrid.date() - timedelta(days=2))
    r_auj = r_auj or ("prévu entre minuit et 3 h (heure de Madrid)" if madrid.hour < 3 else "pas publié cette nuit")
    jm_auj, jm_dernier, jm_manque = jour_de_match(con, utc, madrid)
    st_attente, st_publiees, st_alertes = suite_tirage(con, utc)
    sans_divers = "rien à regrouper (aucune petite nouvelle la veille)"
    d_auj, d_hier = (resume(madrid.date() - timedelta(days=k), "divers", sans_divers) for k in (1, 2))
    d_auj = d_auj or ("prévu entre minuit et 3 h (heure de Madrid)" if madrid.hour < 3 else "pas publié cette nuit")

    ok = lambda v: v not in (None, "sans", "vide")  # noqa: E731

    def unes(jour):
        r = lignes(con, "SELECT journal, x, facebook FROM unes WHERE jour = ? ORDER BY journal DESC", jour.isoformat())
        return ", ".join(f"{JOURNAUX.get(j, j)} : " + ("sans le Real, non publiée" if x == "sans" else
                         " + ".join(n for n, v in (("X", x), ("Facebook", fb)) if ok(v)) or "en cours") for j, x, fb in r) or "aucune"
    u_auj = unes(madrid.date())
    u_auj = u_auj if u_auj != "aucune" or madrid.hour < 6 else "aucune une publiée"
    unes_rows = lignes(con, "SELECT x FROM unes WHERE jour = ?", madrid.date().isoformat())

    fini = [p for p in passages if p.get("status") == "completed"]
    p_auj = [p for p in fini if p["created_at"] >= iso(j0)]
    p_hier = [p for p in fini if iso(hier) <= p["created_at"] < iso(j0)]
    p_hier_meme = [p for p in p_hier if p["created_at"] < iso(utc - timedelta(days=1))]
    rates = [p for p in p_auj if p.get("conclusion") != "success"]
    dernier = max((p["updated_at"] for p in fini), default=None)
    silence = (utc - datetime.fromisoformat(dernier.rstrip("Z"))).total_seconds() / 60 if dernier else None
    dernier_fini = max(fini, key=lambda p: p["updated_at"], default=None)
    debuts = sorted(datetime.fromisoformat(p["created_at"].rstrip("Z")) for p in passages if p["created_at"] >= iso(j0))
    ecarts = sorted((b - a).total_seconds() / 60 for a, b in zip(debuts, debuts[1:]))
    rythme = round(ecarts[len(ecarts) // 2]) if ecarts else None

    def bilan(lot):
        ok_ = sum(p.get("conclusion") == "success" for p in lot)
        return f"{pluriel(len(lot), 'passage')}, {ok_} réussi{'s' if ok_ > 1 else ''}" if lot else "historique indisponible"

    detail_rub = ", ".join(f"{n} {RUBRIQUES.get(s, s).lower()}" for s, n in rubriques)
    lien_bloques = ("Voir les tweets bloqués", "#bloques") if bloques else None
    agents = [
        agent("collecteur", "📡", "Collecteur", "Lit les flux RSS, sitemaps et sites WordPress des journaux", "pipeline",
              [("Hier", pluriel(vh, "article", "repéré") + " dans les flux"), ("Aujourd'hui", pluriel(va, "article", "repéré"))],
              actif=va > 0),
        agent("redacteur", "✍️", "Rédacteur", "Trie et rédige en arabe le résumé commenté de chaque article (Claude)", "pipeline",
              [("Hier", pluriel(ah, "article", "rédigé")), ("Aujourd'hui", pluriel(aa, "article", "rédigé") + (f" ({detail_rub})" if detail_rub else ""))],
              panne("Claude (rédaction)"), actif=aa > 0),
        agent("memoire", "🧠", "Mémoire", "Note les faits durables de chaque article, les contrôle et les range une fois par jour dans connaissance.md", "pipeline",
              [("Hier", pluriel(fh, "fait", "noté")), ("Aujourd'hui", pluriel(fa, "fait", "noté"))],
              actif=fa > 0, lien=("Voir le dernier rangement", "#faits") if dernier_rangement else None),
        agent("controleur", "🛡️", "Contrôleur qualité", "Vérifie chaque tweet avant l'envoi : longueur, source, ton, doublons", "pipeline",
              [("Hier", pluriel(th + bh, "tweet", "contrôlé") + f", {bh} bloqué(s)"), ("Aujourd'hui", pluriel(ta + ba, "tweet", "contrôlé") + f", {ba} bloqué(s)")],
              attente=[f"{pluriel(b48, 'tweet')} mis en brouillon à relire dans Typefully (48 h)"] if b48 else [], actif=ta + ba > 0, lien=lien_bloques),
        agent("editeur_x", "𝕏", "Éditeur X", "Écrit le tweet de chaque article et le publie : Typefully, ou Buffer pour les tweets seuls de la liste, des compos et des déclarations", "pipeline",
              [("Hier", pluriel(ph, "tweet", "envoyé") + gardes_h), ("Aujourd'hui", pluriel(pa, "tweet", "envoyé") + f", dont {imm} publié(s) tout de suite" + gardes_a)],
              panne("Typefully"), actif=pa > 0),
        (plan := plan_opinions(con, utc, madrid, perdues)),
        agent("facebook", "📘", "Éditeur Facebook", "Publie les nouvelles sur la Page en français, anglais et espagnol", "pipeline",
              [("Hier", pluriel(pfh, "post", "publié")), ("Aujourd'hui", pluriel(pfa, "post", "publié"))],
              panne("Page Facebook"), actif=pfa > 0),
        agent("resume", "📌", "Résumé du jour", "Tweet « حصاد ريال مدريد » : 3 à 5 sujets de la veille, après minuit, publié par Buffer", "pipeline",
              [("Hier", r_hier or "aucune trace"), ("Aujourd'hui", r_auj)], panne("Résumé du jour"), actif=r_auj == "publié sur X"),
        agent("divers", "📎", "على هامش اليوم", "Tweet des petites nouvelles de la veille (note du tri 4 ou moins), après minuit, publié par Buffer",
              "pipeline", [("Hier", d_hier or "aucune trace"), ("Aujourd'hui", d_auj)], panne("Divers du jour"), actif=d_auj == "publié sur X"),
        agent("jour_match", "🗓️", "يوم المباراة", "Tweet du jour de match à 6 h (Madrid) : compétition, stade, heure à Madrid et dans les "
              "capitales arabes, publié par Buffer", "pipeline", [("Dernier", jm_dernier or "aucune trace"), ("Aujourd'hui", jm_auj)],
              panne("Jour de match"), actif=jm_auj.startswith("publié")),
        agent("suite_tirage", "📅", "Suite du tirage", "Tweet « 📅 تحدد الموعد » après un tirage, dès que l'heure du match est "
              "fixée (calendrier du club, toutes les 3 h), publié par Buffer", "pipeline",
              [("En attente", st_attente), ("Au total", st_publiees)], panne("Suite du tirage"), actif=st_attente != "aucun tirage en attente"),
        agent("unes", "📰", "Revue des unes", "Traduit et publie les unes de Marca et AS, entre minuit et midi, par Typefully (image de kiosko : Buffer)", "pipeline",
              [("Hier", unes(madrid.date() - timedelta(days=1))), ("Aujourd'hui", u_auj)], actif="X" in u_auj),
        agent("archiviste", "🔗", "Archiviste X", "Relève l'adresse X de chaque publication, pour les statistiques", "pipeline",
              [("Hier", pluriel(xh, "adresse", "relevée")), ("Aujourd'hui", pluriel(xa, "adresse", "relevée"))], actif=xa > 0),
        agent("veilleur", "🚨", "Veilleur", "Suit les passages et tous les workflows ; issue au 3e échec de suite", "pipeline",
              [("Hier", bilan(p_hier)), ("Aujourd'hui", bilan(p_auj))],
              ([pluriel(len(rates), "passage") + " en échec aujourd'hui"] if rates else [])
              + ([f"aucun passage depuis {round(silence)} min : vérifier cron-job.org"] if silence and silence > SILENCE_MAX else [])
              + [f"{p[0]} en échec depuis {p[1]} passages" for p in pannes.values()] + list(alertes_gh), actif=bool(p_auj)),
    ]

    # --- revue du lundi (un workflow, quatre rapports dans une issue)
    lundi = (madrid.date() + timedelta(days=(7 - madrid.weekday()) % 7 or 7)).strftime("%d/%m")
    if revue:
        quand = datetime.fromisoformat(revue["created_at"].rstrip("Z")) + dec
        reussi = revue.get("conclusion") == "success"
        dernier_rapport = f"{JOURS[quand.weekday()]} {quand:%d/%m} à {quand:%H:%M}, " + ("réussi" if reussi else f"« {revue.get('conclusion') or 'en cours'} »")
    else:
        reussi, dernier_rapport = True, "historique indisponible"
    lignes_sante = (sante or {}).get("lignes", [])
    if (sante or {}).get("date") and f"{datetime.fromisoformat(sante['date'].rstrip('Z')) + dec:%Y-%m}" != f"{madrid:%Y-%m}":
        # quota du mois du rapport : faux après le 1er (le 3 déc., « 903 sur 1000 » de novembre) ; la tuile Typefully a le vrai
        lignes_sante = [(et, t) for et, t in lignes_sante if "Quota Typefully" not in t]
    lien_rapport = (f"Lire le rapport (issue n° {sante['numero']})", sante["url"]) if sante else None
    for id_, emoji, nom, role in [("sources", "🧭", "Revue des sources", "Santé des flux, rendement, sources à ajouter ou retirer"),
                                  ("performance", "📊", "Analyste Facebook", "Semaine comparée, posts par format et par heure"),
                                  ("audit", "⚖️", "Auditeur", "Relit 20 publications tirées au hasard face à leur article"),
                                  ("sante", "🩺", "Santé technique", "Jeton Facebook, quota Typefully, compte X dans Buffer, pannes en cours")]:
        en_attente = [f"issue n° {r['numero']} : " + (f"{pluriel(r['a_decider'], 'décision')} à cocher, puis commente /appliquer" if r["a_decider"]
                       else "ouverte sans décision à cocher, à fermer une fois lue") for r in revues] if id_ == "sources" else []
        bloc = [] if reussi else ["dernier rapport en échec : voir l'onglet Actions"]
        rangs = [("Dernier rapport", dernier_rapport), ("Prochain", f"lundi {lundi}, 7 h (Madrid)")]
        if id_ == "sante":  # le vrai résultat des contrôles, pas seulement la réussite du workflow
            bloc += [t for et, t in lignes_sante if et == "ko"]
            en_attente = [t for et, t in lignes_sante if et == "alerte"]
            rangs.append(("Contrôles", f"{sum(et == 'ok' for et, _ in lignes_sante)} OK sur {len(lignes_sante)}" if lignes_sante else
                          "donnée indisponible (section introuvable dans l'issue du lundi)"))
        agents.append(agent(id_, emoji, nom, role, "lundi", rangs, bloc, attente=en_attente, lien=lien_rapport))

    # --- équipe à la demande (Claude Code)
    textes = sorted(scripts.glob("*.md")) if scripts.exists() else []
    sans_trace = "pas d'historique (cet agent ne garde pas de trace)"
    for id_, emoji, nom, role, derniere, appel in [
        ("sujets", "🎯", "Rédacteur en chef", "Les 3 sujets du jour qui méritent ton avis", sans_trace, "/sujets"),
        ("moderation", "💬", "Community manager", "Commentaires Facebook sans réponse, réponses proposées", sans_trace, "/moderation"),
        ("angles", "♟️", "Analyste tactique", "3 angles d'analyse sourcés à développer", sans_trace, "/angles <sujet>"),
        ("script", "📝", "Plume d'analyse", "Threads et articles d'opinion, avec leurs sources",
         f"{textes[-1].stem} ({pluriel(len(textes), 'texte')} au total)" if textes else "aucun texte", "/script thread sur <sujet>"),
    ]:
        agents.append(agent(id_, emoji, nom, role, "demande", [("Dernière production", derniere), ("Pour l'appeler", appel)]))

    # --- alertes « À traiter maintenant »
    wf = f"{GH}/actions/workflows/mise_a_jour.yml"
    if not github_ok:
        indispo.append("Passages, workflows et issues : donnée indisponible, l'API GitHub n'a pas répondu au moment de la génération.")
    elif dernier is None:
        alertes.append(alerte("panne", "Aucun passage terminé dans les 2 derniers jours.", "Plus rien n'est collecté ni publié.",
                              "Vérifie la tâche sur cron-job.org, puis lance un passage : « Run workflow ».", wf, "Ouvrir le workflow"))
    elif silence > SILENCE_MAX:
        alertes.append(alerte("panne", f"Aucun passage depuis {round(silence)} min (dernier le {hm(datetime.fromisoformat(dernier.rstrip('Z')))}).",
                              "Plus rien n'est collecté ni publié tant que les passages ne reprennent pas.",
                              "Vérifie la tâche sur cron-job.org, puis lance un passage à la main : « Run workflow ».", wf, "Ouvrir le workflow"))
    if dernier_fini and dernier_fini.get("conclusion") != "success":
        alertes.append(alerte("panne", "Le dernier passage a échoué.", "Si les suivants échouent aussi, rien n'est publié.",
                              "Rien dans l'immédiat, le système réessaie au passage suivant. Si ça se répète, lis l'erreur.",
                              dernier_fini.get("html_url"), "Lire l'erreur"))
    # un échec isolé suivi d'un succès n'est pas une alerte : il reste compté dans le KPI « Passages réussis »
    for envoi, n, depuis, msg in pannes.values():
        alertes.append(alerte("panne", f"{envoi} : envoi en échec depuis {pluriel(n, 'passage')} ({masquer(msg)[:120]}).",
                              "Les publications de ce canal ne partent pas.",
                              "Rien, le système réessaie à chaque passage." if n < 3 else
                              "Une issue « Alerte : envoi en échec » est ouverte : lis l'erreur et la marche à suivre.",
                              f"{GH}/issues?q=is%3Aopen+Alerte" if n >= 3 else None, "Voir les alertes" if n >= 3 else None))
    for a in alertes_gh:
        alertes.append(alerte("important", a[0].upper() + a[1:] + ".", "Ce workflow ne fait plus son travail (direct, analyse ou faits).",
                              "Ouvre l'onglet Actions et lis l'erreur du dernier lancement en rouge.", f"{GH}/actions", "Onglet Actions"))
    if quota:
        utilise, total, projection, _ = quota
        pct = round(projection / total * 100) if total else 0
        if pct >= 80:
            alertes.append(alerte("important" if pct >= 100 else "surveiller",
                                  f"Quota Typefully projeté à {pct} % : {utilise}/{total} publications, ~{projection} en fin de mois au rythme actuel.",
                                  f"Au-delà de {total}, Typefully n'accepte plus de publication jusqu'au 1er du mois suivant.",
                                  "Décide si on ralentit les envois (seuil de la sélection), si on confie d'autres catégories à Buffer, ou si tu passes à une offre supérieure.",
                                  "https://typefully.com", "Ouvrir Typefully"))
    else:
        alertes.append(alerte("surveiller", "Quota Typefully illisible.", "La clé Typefully est peut-être refusée : sans elle, les infos, les opinions et les threads ne partent plus (Buffer continue pour le direct, les conférences, la liste, les compos, les unes et le résumé).",
                              "Si la tuile « Threads X » continue de monter, rien à faire. Sinon, renouvelle la clé TYPEFULLY_API_KEY."))
    for et, texte in lignes_sante if (sante or {}).get("ouverte", True) else ():  # issue fermée = alerte lue, plus d'alerte
        if et in ("ko", "alerte"):
            alertes.append(alerte("important" if et == "ko" else "surveiller", f"Santé technique du lundi : {texte}",
                                  "Contrôle hebdomadaire de sante.py (jeton, quota, pages du club, unes).",
                                  "Suis l'indication de la ligne ; elle sera revérifiée lundi prochain.", sante["url"], "Lire l'issue"))
    if b48:
        alertes.append(alerte("surveiller", f"{pluriel(b48, 'tweet')} bloqué(s) par le contrôle qualité attend(ent) en brouillon dans Typefully.",
                              "Ils ne partiront pas tant que tu ne les publies pas.", "Relis-les : publie, corrige ou supprime.",
                              "#bloques", "Voir lesquels"))
    mur = lignes(con, "SELECT count(*) FROM mur_marca WHERE date >= ?", iso(utc - timedelta(hours=24)))  # generer_site.noter_mur
    if mur and mur[0][0]:
        alertes.append(alerte("surveiller", f"{pluriel(mur[0][0], 'chronique')} de Marca coupée(s) par le mur d'inscription en 24 h.",
                              "Le cookie du compte Marca manque ou a expiré : le tri ne lit que le début de ces opinions.",
                              "Reconnecte-toi sur marca.com, copie la valeur du cookie REGMARCA (F12, Réseau, en-tête Cookie) "
                              "et remplace le secret MARCA_COOKIE par « REGMARCA=<valeur> ».",
                              f"{GH}/settings/secrets/actions", "Ouvrir les secrets"))
    if madrid.hour >= 12 and not any(ok(x) for (x,) in unes_rows) and not (unes_rows and all(x == "sans" for (x,) in unes_rows)):
        alertes.append(alerte("surveiller", "Aucune une de Marca ou AS publiée aujourd'hui.", "La fenêtre des unes (minuit-midi) est passée.",
                              MARCHES["unes"], wf, "Ouvrir le workflow"))
    if manquee := conference_manquee(con, utc):
        alertes.append(alerte("surveiller", f"Pas de récapitulatif de la conférence d'après-match ({manquee}).",
                              "Ni le direct du match de Marca ni le site du club ne l'ont donnée 2 h après la fin du match.",
                              "Regarde le journal du passage et du direct de conférence ; publie-la à la main si besoin.",
                              f"{GH}/actions/workflows/conference_direct.yml",
                              "Ouvrir le direct de conférence"))
    if madrid.hour >= 3 and r_auj == "pas publié cette nuit":
        alertes.append(alerte("surveiller", "Le résumé du jour « حصاد ريال مدريد » n'est pas parti cette nuit.",
                              "Il n'est tenté qu'entre minuit et 3 h et n'est pas rattrapé.", MARCHES["resume"]))
    alertes += st_alertes
    if jm_manque and madrid.hour >= 7:
        alertes.append(alerte("surveiller", f"Le post « 🗓️ يوم المباراة » n'est pas parti ce matin ({jm_manque}).",
                              "Le système réessaie jusqu'à midi (heure de Madrid)." if madrid.hour < 12 else "Il n'est plus tenté après midi.",
                              MARCHES["jour_match"]))
    if madrid.hour >= 3 and d_auj == "pas publié cette nuit":
        alertes.append(alerte("surveiller", "Le post « 📎 على هامش اليوم » n'est pas parti cette nuit.",
                              "Les petites nouvelles d'hier ne sont pas parties seules : sans lui, elles ne sont pas sur X.",
                              MARCHES["divers"]))
    for r in revues:
        alertes.append(alerte("decision", f"Revue des sources (issue n° {r['numero']}) : " +
                              (f"{pluriel(r['a_decider'], 'décision')} à prendre." if r["a_decider"] else "à lire puis fermer."),
                              "Les sources ajoutées ou retirées changent ce que le Collecteur lit.", "Suis les étapes de la section « À faire ».",
                              "#a-faire", "Voir les étapes"))
    if perdues:
        alertes.append(alerte("surveiller", f"{pluriel(len(perdues), 'opinion')} choisie(s) par le plan jamais rédigée(s) (48 h).",
                              "Une opinion choisie quitte la salle d'attente : si sa rédaction échoue, elle n'est pas reprise.",
                              MARCHES["plan"], "#ecartees", "Voir la liste"))
    alertes.sort(key=lambda a: list(NIVEAUX).index(a["niveau"]))
    indispo.append("Expiration du jeton Facebook : donnée indisponible. Le jeton n'est pas transmis au tableau de bord (workflows inchangés) ; "
                   "la revue du lundi vérifie seulement qu'il fonctionne" + next((f" : « {t} »" for _, t in lignes_sante if "Facebook" in t), "") + ".")
    if github_ok and not sante:
        indispo.append("Santé technique : donnée indisponible, aucune issue « Revue des sources » trouvée.")

    # --- chiffres : aujourd'hui jusqu'à maintenant, face à hier à la même heure et aux 7 jours précédents
    kpi = []
    for (nom, series), cle in zip(PILES.items(), ("articles", "posts", "facebook")):
        parts, *avant = [[compter(con, t, c, j0 - timedelta(days=k), utc - timedelta(days=k), w) for t, c, w in map(SERIES.get, series)]
                         for k in range(8)]
        val, prec = sum(parts), [sum(a) for a in avant]
        med = sorted(prec)[3]
        kpi.append({"nom": nom, "valeur": str(val), "comparaison": f"hier à la même heure : {prec[0]} · habituel : {med}",
                    "evolution": val - prec[0], "repere": repere(val, med), "aide": None, "cle": cle, "series": series,
                    "detail": {"articles": accorder(parts[-1], GARDES),
                               "posts": f"{parts[0]} d'articles · {pluriel(parts[-1], 'autre')} (unes, résumés, vidéos, match…)"}.get(cle)})  # peu de tweets : presse calme ou panne ?
    if github_ok:
        okh = sum(p.get("conclusion") == "success" for p in p_hier_meme)
        kpi.append({"nom": "Passages réussis", "valeur": f"{len(p_auj) - len(rates)}/{len(p_auj)}" if p_auj else "0",
                    "comparaison": f"hier à la même heure : {okh}/{len(p_hier_meme)}" + (f" · un toutes les ~{rythme} min" if rythme else ""),
                    "repere": "surveiller" if rates or not p_auj or (silence or 0) > SILENCE_MAX else "normal", "aide": "g-passage", "cle": "passages"})
    else:
        kpi.append({"nom": "Passages réussis", "valeur": "donnée indisponible", "comparaison": "l'API GitHub n'a pas répondu",
                    "repere": None, "aide": "g-passage", "cle": "passages"})
    if quota:
        utilise, total, projection, _ = quota
        pct = round(projection / total * 100) if total else 0
        kpi.append({"nom": "Quota Typefully", "valeur": f"{utilise}/{total}",
                    "comparaison": f"~{projection} en fin de mois ({pct} %) · comparaison avec hier indisponible : Typefully ne donne que le total du mois",
                    "jauges": [("mois", round(utilise / total * 100) if total else 0, pct)], "repere": "surveiller" if pct >= 80 else "normal", "aide": "g-quota", "cle": "quota"})
    else:
        kpi.append({"nom": "Quota Typefully", "valeur": "donnée indisponible", "comparaison": "l'API Typefully n'a pas répondu",
                    "repere": None, "aide": "g-quota", "cle": "quota"})
    tuile, a_buffer = buffer_regie(con, utc)
    if tuile:
        kpi.append(tuile)
    alertes.extend(a_buffer)
    kpi.append(tuile_bright_data(bright, madrid))
    kpi.append(tuile_claude(con, utc, j0))
    kpi.append(tuile_quota_claude(con, utc))

    # --- graphiques
    semaine = iso(j0 - timedelta(days=6))
    graphes = {
        "jours": [(madrid.date() - timedelta(days=k)).strftime("%d/%m") for k in range(13, -1, -1)],
        "par_jour": {nom: [compter(con, t, c, j0 - timedelta(days=k), j0 - timedelta(days=k - 1), w) for k in range(13, -1, -1)]
                     for nom, (t, c, w) in SERIES.items()},
        "par_heure": {nom: [compter(con, t, c, j0 + timedelta(hours=h), j0 + timedelta(hours=h + 1), w) if h <= madrid.hour else None for h in range(24)]
                      for nom, (t, c, w) in SERIES.items()},
        "heure": madrid.hour,
        "rubriques": [(RUBRIQUES.get(s, s), n) for s, n in lignes(con, "SELECT section, count(*) FROM articles WHERE date >= ? GROUP BY 1 ORDER BY 2 DESC", semaine)],
        "journaux": lignes(con, "SELECT journal, count(*) FROM articles WHERE date >= ? GROUP BY 1 ORDER BY 2 DESC LIMIT 8", semaine),
        "ecarts": {nom: "normal" if abs(v) <= ECART_NORMAL else f"{v:+d} %".replace("-", "−")
                   for nom, v in (bilan_semaine["x"]["sources"] if bilan_semaine else {}).items()},
    }
    return {"genere": iso(utc) + "Z", "genere_txt": hm(utc), "dernier_passage": dernier,
            "dernier_txt": hm(datetime.fromisoformat(dernier.rstrip("Z"))) if dernier else "donnée indisponible",
            "rythme": rythme, "kpi": kpi, "agents": agents, "graphes": graphes, "rangement": dernier_rangement, "revues": list(revues),
            "alertes": alertes, "bloques": bloques, "ecartees": ecartees, "publiees": publiees, "plafond": plan.get("plafond"), "indispo": [masquer(i) for i in indispo], "phase": phase_et_match(utc), "conference": conference_du_moment(utc),
            "match": carte_match(con, utc), "agenda": agenda(utc, calendrier_club=calendrier_club), "pena": pena_regie(con, utc),
            "bilan": bilan_semaine,
            "contenu": contenu(con, utc)}


def tuile_bright_data(bright, madrid):
    """Tuile du quota gratuit de Bright Data : compteur officiel de l'API (match.usage_bright_data : aujourd'hui, mois, quota,
    pot commun du compte), projeté en fin de mois comme celui de Typefully ; le direct du match, les conférences et leurs
    replis le consomment. Au-delà du quota, le compte est suspendu : match.bright_data s'arrête à 90 %."""
    if not bright:
        return {"nom": "Quota Bright Data", "valeur": "donnée indisponible", "comparaison": "l'API Bright Data n'a pas répondu",
                "repere": None, "aide": "g-bright", "cle": "bright"}
    jour, mois, quota = bright
    fin_mois = (madrid.replace(day=1) + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    projection = round(mois / madrid.day * fin_mois.day) if madrid.day else mois
    pct = round(projection / quota * 100) if quota else 0
    return {"nom": "Quota Bright Data", "valeur": f"{mois}/{quota}",
            "comparaison": f"aujourd'hui : {jour} · ~{projection} en fin de mois ({pct} %) · gratuit, requêtes refusées au-delà",
            "jauges": [("mois", round(mois / quota * 100) if quota else 0, pct)], "repere": "surveiller" if pct >= 80 else "normal", "aide": "g-bright", "cle": "bright"}


def relais_buffer(con, depuis, direct=None, sessions=None):
    """Publications de Buffer reprises par Typefully depuis `depuis` (UTC) : table relais_buffer (passage principal) et listes
    « relais » de direct.json et conference.json (direct et conférences, hors base) ; [(date, catégorie, erreur)]."""
    from calendrier import lire_direct
    import conference
    try:
        direct = direct if direct is not None else lire_direct()
        sessions = sessions if sessions is not None else conference.lire_etat()
    except (OSError, ValueError):
        direct, sessions = {}, []
    notes = [n for s in [*direct.values(), *sessions] if isinstance(s, dict) for n in s.get("relais", [])]
    d = iso(depuis)
    return sorted([(n["date"], n["categorie"], n.get("erreur", "")) for n in notes if n.get("date", "") >= d]
                  + list(lignes(con, "SELECT date, categorie, erreur FROM relais_buffer WHERE date >= ?", d)), reverse=True)


def buffer_regie(con, utc, direct=None, sessions=None):
    """(tuile, alertes) de Buffer : dernier état noté par le passage principal (threads.etat_buffer, au plus toutes les 12 h)
    et relais par Typefully des 48 h. Rien si Buffer n'est pas configuré."""
    if not CONFIG.get("buffer_canal"):
        return None, []
    etat = lignes(con, "SELECT date, deconnecte, envoyes, reste, total, erreur FROM etat_buffer ORDER BY date DESC LIMIT 1")
    relais = relais_buffer(con, utc - timedelta(hours=48), direct, sessions)
    alertes, lien = [], ("https://publish.buffer.com", "Ouvrir Buffer")
    if relais:
        cats = ", ".join(sorted({c for _, c, _ in relais}))
        alertes.append(alerte("surveiller", f"{pluriel(len(relais), 'publication')} de Buffer reprise(s) par Typefully en 48 h ({cats}).",
                              f"Elles sont parties quand même, mais sur le quota Typefully. Dernière erreur : {relais[0][2][:120]}",
                              "Rien si c'est isolé. Si ça se répète : vérifie la clé BUFFER_API_KEY et le canal X dans Buffer.", *lien))
    if not etat:
        return {"nom": "Buffer", "valeur": "donnée indisponible", "comparaison": "pas encore lu par le passage principal (toutes les 12 h)",
                "repere": None, "aide": "g-buffer", "cle": "buffer"}, alertes
    date, deconnecte, envoyes, reste, total, erreur = etat[0]
    lu = f"lu à {hm(datetime.fromisoformat(date))}"
    if erreur:
        alertes.append(alerte("surveiller", "Buffer illisible au dernier contrôle.", f"La clé est peut-être refusée ({erreur[:120]}) : "
                              "chaque publication passerait alors par Typefully.", "Vérifie la clé BUFFER_API_KEY (secret GitHub).", *lien))
        return {"nom": "Buffer", "valeur": "donnée indisponible", "comparaison": f"Buffer n'a pas répondu ({lu})",
                "repere": "surveiller", "aide": "g-buffer", "cle": "buffer"}, alertes
    if deconnecte:
        alertes.append(alerte("important", "Le compte X est déconnecté dans Buffer.", "Le direct, les conférences, la liste, les compos, "
                              "les unes et le résumé passent par Typefully et consomment son quota.", "Reconnecte le canal X dans Buffer.", *lien))
    bas = bool(total) and reste is not None and reste < total * 0.2
    if bas:
        alertes.append(alerte("surveiller", f"Plus que {reste} requêtes Buffer sur {total} (30 jours glissants).",
                              "À zéro, Buffer refuse tout et Typefully prend le relais.", "Rien à faire : le compteur se reconstitue jour après jour.", *lien))
    return {"nom": "Buffer", "valeur": f"{envoyes}/100 aujourd'hui",
            "comparaison": f"requêtes restantes : {reste if reste is not None else '?'}/{total or 1000} sur 30 jours · "
                           f"{len(relais)} relais par Typefully en 48 h · {lu}",
            "jauges": [("posts du jour", round(envoyes or 0), None)]
            + ([("requêtes, 30 jours", round((1 - reste / total) * 100), None)] if total and reste is not None else []),
            "repere": "surveiller" if deconnecte or bas or relais else "normal", "aide": "g-buffer", "cle": "buffer"}, alertes


def tuile_claude(con, utc, j0):
    """Tuile des appels à Claude depuis minuit (heure de Madrid), comparés à hier à la même heure ; tokens lus et répartition
    par modèle. Table appels_claude (commun.enregistrer_appels) : seuls les appels du passage principal y arrivent (les
    directs de conférence et l'analyse d'après-match ne sauvegardent pas la base ; l'analyse a sa consommation dans la carte « Match »)."""
    h = lambda d: d.strftime("%Y-%m-%dT%H")  # noqa: E731
    auj = lignes(con, "SELECT modele, sum(appels), sum(entree) FROM appels_claude WHERE heure >= ? GROUP BY 1 ORDER BY 2 DESC", h(j0))
    hier = lignes(con, "SELECT sum(appels) FROM appels_claude WHERE heure >= ? AND heure <= ?", h(j0 - timedelta(days=1)),
                  h(utc - timedelta(days=1)))
    n = sum(r[1] for r in auj)
    jetons = sum(r[2] for r in auj)
    modeles = ", ".join(f"{m} {a}" for m, a, _ in auj)
    return {"nom": "Appels à Claude", "valeur": str(n),
            "comparaison": f"hier à la même heure : {(hier[0][0] if hier else 0) or 0} · {jetons // 1000} k tokens lus"
                           + (f" · {modeles}" if modeles else "") + " · passage principal seulement",
            "repere": "normal", "aide": "g-claude", "cle": "claude"}


NUIT_MONTREAL = 5  # de minuit à 5 h à Montréal, seul le projet utilise le compte Claude : sert à caler l'estimation


def tuile_quota_claude(con, utc):
    """Limite du compte Claude (fenêtre de 5 h et semaine), lue à chaque appel du passage principal (table quota_claude), et
    part estimée du projet : % de la limite par $ mesuré la nuit à Montréal (hausse de la limite / coût des appels du
    projet), appliqué au coût du projet dans la fenêtre en cours. Directs de conférence et après-match hors compte."""
    rows = lignes(con, "SELECT heure, cinq, cinq_fin, sept, sept_fin, cout FROM quota_claude WHERE heure >= ? ORDER BY heure",
                  iso(utc - timedelta(days=7)))
    if not rows:
        return {"nom": "Quota Claude", "valeur": "donnée indisponible", "comparaison": "aucun appel noté depuis 7 jours",
                "repere": None, "aide": "g-quota-claude", "cle": "quota_claude"}
    nuit = [heure_montreal(datetime.fromisoformat(r[0])).hour < NUIT_MONTREAL for r in rows]
    fin_de = lambda sec: datetime.fromtimestamp(sec, timezone.utc).replace(tzinfo=None)  # noqa: E731

    def fenetre(i, duree):
        """(part du compte en %, part estimée du projet en % ou None, fin de la fenêtre en UTC)."""
        fin = fin_de(rows[-1][i + 1])
        if utc >= fin:  # remise à zéro depuis le dernier appel
            return 0, 0, fin
        hausse = cout = 0
        for (a, b), na, nb in zip(zip(rows, rows[1:]), nuit, nuit[1:]):
            if na and nb and a[i + 1] == b[i + 1]:  # deux appels de la même nuit, même fenêtre
                hausse, cout = hausse + b[i] - a[i], cout + a[5]
        projet = sum(r[5] for r in rows if datetime.fromisoformat(r[0]) >= fin - duree)
        # calage sur au moins 0,50 $ de nuit : en dessous, les paliers de 1 % de la limite faussent le rapport
        return round(rows[-1][i] * 100), round(hausse / cout * projet * 100) if cout >= 0.5 else None, fin

    c, pc, fc = fenetre(1, timedelta(hours=5))
    s, ps, _ = fenetre(3, timedelta(days=7))
    est = lambda p: f"~{p} %" if p is not None else "en calage"  # noqa: E731
    return {"nom": "Quota Claude", "valeur": f"{c} % sur 5 h",
            "comparaison": f"compte entier, remis à zéro le {hm(fc)} · dont le projet : {est(pc)} · semaine : {s} %, dont le projet : "
                           f"{est(ps)} · le reste est pour tes séances à la main",
            "jauges": [("5 h", c, None), ("semaine", s, None)], "repere": "surveiller" if max(c, s) >= 80 else "normal", "aide": "g-quota-claude", "cle": "quota_claude"}


def conference_du_moment(utc):
    """« en direct » (première déclaration tweetée), « attendue » (direct lancé, conférence pas commencée) ou None, d'après
    conference.json, poussé par le direct dès son lancement."""
    import conference
    s = conference.session_recente(utc)
    if not s or s.get("fini"):
        return None
    if s.get("journal") or conference.en_direct(utc):
        return "en direct"
    # relance après la conférence (12 déc.) : elle a déjà ses réponses, rien n'est attendu
    return None if conference.registre_de(conference.lire_etat(), s.get("conference")) else "attendue"


# phase éditoriale (calendrier.phase_et_match) : libellé affiché, préposition devant le match
PHASES = {LIVE: ("match en cours", ""), POST: ("après-match (24 h)", "après "), PRE: ("avant-match (24 h)", "avant ")}


def phase_html(ph, conf=None):
    """Badge de la phase du moment, dans le bandeau du haut ; conf : conférence de presse superposée à la phase."""
    nom, match = ph or ("WEEK_MODE", None)
    libelle, prep = PHASES.get(nom, ("semaine normale", ""))
    detail = f" · {e(prep)}<bdi>{e(match)}</bdi>" if match else ""
    conf_html = f' · <b class="ph-conf">CONFÉRENCE DE PRESSE</b> <small>({e(conf)})</small>' if conf else ""
    return (f'<p class="phase ph-{nom.lower()}">Phase {q("g-phase", "phase")} : <b>{e(nom)}</b> '
            f'<small>({e(libelle)}{detail})</small>{conf_html}</p>')


ETATS = {"ok": "Actif", "attente": "T'attend", "bloque": "Bloqué", "repos": "Au repos", "demande": "Sur demande"}


def equipes(rythme):
    return {"pipeline": ("⚙️ Pipeline automatique", f"un passage toutes les ~{rythme} min aujourd'hui (mesuré), sur GitHub Actions"
                         if rythme else "rythme des passages indisponible (historique GitHub illisible)"),
            "lundi": ("📅 Revue du lundi", "chaque lundi à 7 h, en issue GitHub"),
            "demande": ("🧑‍💻 Équipe à la demande", "dans Claude Code, quand tu l'appelles")}


def q(ancre, sujet):
    """Pastille « ? » qui mène à la définition du glossaire."""
    return f'<a class="q" href="#{ancre}" aria-label="Aide : {e(sujet)}" title="{e(sujet)} : voir le glossaire">?</a>'


def a_faire(revues):
    """Section « À faire » : revues du lundi à décider (lien vers l'issue, pas à pas)."""
    if not revues:
        return ""
    appliquer = f"{GH}/actions/workflows/appliquer_revue.yml"

    def revue(r):
        lien = f'<a href="{e(r["url"])}" target="_blank" rel="noopener">issue n° {r["numero"]}</a>'
        if not r["a_decider"]:
            etapes = (f"<li>Ouvre l'{lien} et lis le rapport.</li><li>Il n'y a pas de case à cocher (revue d'avant les cases) : "
                      "applique à la main ce qui te convient, puis ferme l'issue (bouton « Close issue » en bas).</li>")
        else:
            etapes = (f"<li>Ouvre l'{lien} (sur GitHub, connecté avec ton compte ; ça marche aussi dans l'appli GitHub du téléphone).</li>"
                      "<li>Chaque case est une proposition : <b>retirer un flux</b> (source qui ne donne plus rien), <b>ajouter un flux</b> "
                      "(nouvelle source repérée), <b>ajouter une graphie</b> (écriture arabe d'un nom) ou <b>corriger une publication</b> "
                      "(écart relevé par l'Auditeur). Le rapport juste au-dessus dit pourquoi.</li>"
                      "<li>Coche directement dans l'issue ce que tu acceptes. Ce que tu laisses décoché est ignoré.</li>"
                      f"<li>En bas de l'issue, écris le commentaire <code>/appliquer</code> {q('g-appliquer', '/appliquer')} puis clique sur « Comment ». "
                      "Seul ton compte GitHub peut le faire.</li>"
                      f"<li><b>Ensuite</b> : le workflow « <a href=\"{appliquer}\" target=\"_blank\" rel=\"noopener\">Appliquer la revue des sources</a> » "
                      "modifie <code>config.json</code> (flux et graphies), l'enregistre et ferme l'issue avec le résumé des changements (1 à 2 min). "
                      "Ils comptent dès le passage suivant. Les corrections de publications cochées ne sont pas faites automatiquement : "
                      "le résumé les liste, à corriger à la main sur X ou Facebook. En cas d'erreur, l'issue reste ouverte avec un message.</li>")
        decide = pluriel(r["a_decider"], "décision") if r["a_decider"] else "à lire"
        return (f'<li class="revue"><b>🧭 {e(r["titre"])}</b> <span>({decide})</span><ol class="etapes">{etapes}</ol>'
                f'<a class="bouton" href="{e(r["url"])}" target="_blank" rel="noopener">Ouvrir l’issue n° {r["numero"]} →</a></li>')
    return (f'<section class="carte a-faire" id="a-faire"><h2>À faire</h2><h3>Revue des sources {q("g-issue", "issue")}</h3>'
            f'<ul class="revues">{"".join(revue(r) for r in revues)}</ul></section>')


def rangement_html(r):
    """Dernier rangement des faits (faits.py), replié : rien à valider."""
    if not r:
        return ""
    listes = "".join(f'<h3>{nom}</h3><ul>{"".join(f"<li>{e(t)}</li>" for t in r[cle])}</ul>'
                     for nom, cle in (("Rangés dans connaissance.md", "ranges"), ("Écartés", "ecartes")) if r[cle])
    return (f'<section class="carte" id="faits"><h2>Mémoire {q("g-faits", "table des faits")} <small>dernier rangement : {e(hm(datetime.fromisoformat(r["date"])))}</small></h2>'
            f'<details><summary>{pluriel(len(r["ranges"]), "fait", "rangé")}, {pluriel(len(r["ecartes"]), "écarté")}</summary>{listes}</details></section>')


def zone_alertes(alertes, indispo):
    perimee = ('<li class="alerte n-panne" id="alerte-perimee" hidden><span class="niveau">Panne</span><div><b>Données périmées : le pipeline '
               "s'est peut-être arrêté.</b><p>Cette page n'a pas été régénérée depuis plus de 30 min, alors qu'elle l'est après chaque passage.</p>"
               '<p class="action">À faire : ouvre l\'onglet Actions ; s\'il n\'y a aucun passage récent, vérifie cron-job.org puis « Run workflow ».</p>'
               f'<a href="{GH}/actions/workflows/mise_a_jour.yml" target="_blank" rel="noopener">Ouvrir le workflow →</a></div></li>')

    def li(a):
        lien = ""
        if a["lien"]:
            externe = "" if a["lien"].startswith("#") else ' target="_blank" rel="noopener"'
            lien = f'<a href="{e(a["lien"])}"{externe}>{e(a["texte_lien"] or "Ouvrir")} →</a>'
        return (f'<li class="alerte n-{a["niveau"]}"><span class="niveau">{NIVEAUX[a["niveau"]]}</span><div><b>{e(a["quoi"])}</b>'
                f'<p>{e(a["pourquoi"])}</p><p class="action">À faire : {e(a["action"])}</p>{lien}</div></li>')
    calme = ('<p class="calme" id="calme">✅ <b>Rien à traiter.</b> Tout ce que la page peut vérifier est normal. '
             'Elle se met à jour après chaque passage.</p>') if not alertes else ""
    titre = f"À traiter maintenant <small>{pluriel(len(alertes), 'point')}, du plus grave au moins grave</small>" if alertes else "À traiter maintenant"
    manque = ("<details class=\"indispo\" id=\"d-indispo\"><summary>Données indisponibles ({})</summary><ul>{}</ul></details>".format(
        len(indispo), "".join(f"<li>{e(i)}</li>" for i in indispo))) if indispo else ""
    return f'<section class="carte traiter" id="traiter"><h2>{titre}</h2><ul class="alertes">{perimee}{"".join(li(a) for a in alertes)}</ul>{calme}{manque}</section>'


def bloques_html(bloques):
    if not bloques:
        return ('<section class="carte" id="bloques"><h2>Tweets bloqués {} <small>48 h</small></h2>'
                '<p class="aide">Aucun tweet bloqué par le contrôle qualité ces dernières 48 h.</p></section>').format(q("g-controle", "contrôle qualité"))
    rangs = "".join(
        f'<tr><td>{e(b["quand"])}</td><td>{e(b["journal"])}</td><td><bdi dir="rtl">'
        + (f'<a href="{e(b["lien"])}" target="_blank" rel="noopener">{e(b["titre"])}</a>' if b["lien"] else e(b["titre"]))
        + f'</bdi></td><td><b>{e(b["regle"])}</b><br><small>{e(b["sens"])}</small></td>'
          f'<td class="{"a-relire" if b["relire"] else ""}">{e(b["action"])}</td></tr>' for b in bloques)
    a_relire = sum(b["relire"] for b in bloques)
    resume = (f"{pluriel(a_relire, 'tweet')} t'attend{'ent' if a_relire > 1 else ''} dans Typefully." if a_relire else
              "Aucune action de ta part : ces tweets n'ont jamais été envoyés.")
    return (f'<section class="carte" id="bloques"><h2>Tweets bloqués {q("g-controle", "contrôle qualité")} <small>48 h · {len(bloques)}</small></h2>'
            f'<p class="aide">{resume}</p><div class="defile"><table><thead><tr><th>Quand</th><th>Source</th><th>Article</th><th>Règle</th>'
            f'<th>Ton action</th></tr></thead><tbody>{rangs}</tbody></table></div></section>')


def opinions_ecartees(con, depuis, perdues=()):
    """Opinions jamais publiées (48 h), les plus récentes d'abord : refusées par la sélection (active depuis le 1er déc.,
    dernière décision par lien ; pendant le match, toujours refusées), expirées en salle d'attente sans être choisies (plan,
    3 déc. : plus de 24 h ou changement de mode), choisies puis rejetées ou fusionnées par la rédaction, et `perdues` (choisies, jamais rédigées : opinions_perdues)."""
    refusees = [{"date": date, "journal": journal or "?", "titre": titre or "", "lien": lien, "motif": motif or "", "cat": "refusées par la sélection"}
                for date, journal, titre, lien, motif in lignes(
                    con, "SELECT date, journal, titre, lien, motif FROM decisions d WHERE id = (SELECT max(id) FROM decisions WHERE lien = d.lien)"
                         " AND type = 'opinion' AND actuel = 'garde' AND decision = 'IGNORE' AND date >= ?", depuis)]
    motifs = {"expirée": "expirée en salle d'attente", "rejetée": "choisie, rejetée ou fusionnée par la rédaction", "sujet publié": "sujet déjà publié en 24 h"}
    cats = {"expirée": "expirées en attente", "rejetée": "rejetées par la rédaction", "sujet publié": "sujet déjà publié"}
    expirees = [{"date": date, "journal": journal or "?", "titre": titre or "", "lien": lien, "cat": cats[etat],
                 "motif": motifs[etat] + (f" (note {score}/10)" if score is not None else "")}
                for lien, etat, date, titre, score, journal in lignes(
                    con, "SELECT p.lien, p.etat, max(c.date), p.titre, p.score, (SELECT journal FROM decisions WHERE lien = p.lien ORDER BY id DESC LIMIT 1)"
                         " FROM plan_opinions p JOIN creneaux c ON c.cle = p.creneau WHERE p.etat IN ('expirée', 'rejetée', 'sujet publié') AND c.date >= ?"
                         " GROUP BY p.lien, p.etat",
                    max(depuis, PLAN_ACTIF))]
    toutes = sorted(refusees + expirees + [dict(o, cat="jamais rédigées") for o in perdues], key=lambda o: o["date"], reverse=True)
    return [dict(o, quand=hm(datetime.fromisoformat(o["date"]))) for o in toutes]


def opinions_publiees(con, depuis):
    """Opinions publiées (48 h), les plus récentes d'abord, à comparer aux écartées (demande du 4 déc.)."""
    rangs = [{"quand": hm(datetime.fromisoformat(envoye)), "journal": journal or "?", "titre": titre or "", "lien": lien or "", "type": type_tweet(tweet)}
             for envoye, journal, titre, lien, tweet in lignes(
                 con, f"SELECT t.envoye, a.journal, coalesce(a.titre_original, a.titre), a.lien, t.tweet FROM posts t JOIN articles a"
                      f" ON a.id = t.article_id WHERE {ENVOYES} AND t.envoye >= ? ORDER BY t.envoye DESC", depuis) if tweet]
    return [r for r in rangs if r["type"] in OPINIONS]


def ecartees_html(ecartees, publiees=(), plafond=None):
    """Bandeau de 3 chiffres, écartées résumées par motif, listes repliées (demande du 4 déc. : carte trop chargée)."""
    titre = f'Opinions publiées et écartées {q("g-selection", "sélection")} {q("g-plan", "plan des opinions")} <small>48 h</small>'
    chiffres = (f'<p class="chiffres-op"><span><b>{len(publiees)}</b> publiées</span><span><b>{len(ecartees)}</b> écartées</span>'
                + (f'<span>plafond <b>{e(plafond)}</b></span>' if plafond else "") + "</p>")
    motifs = Counter(o.get("cat", "autres") for o in ecartees)
    resume = ('<p class="aide">Écartées : ' + " · ".join(f"{e(c)} {n}" for c, n in motifs.most_common()) + "</p>") if motifs else ""

    def liste(rangs, quoi, derniere):
        if not rangs:
            return f'<p class="vide">Aucune opinion {quoi} ces dernières 48 h.</p>'
        corps = "".join(
            f'<tr><td class="nowrap">{e(o["quand"])}<br><small>{e(o["journal"])}</small></td><td><bdi>'
            + (f'<a href="{e(o["lien"])}" target="_blank" rel="noopener">{e(o["titre"])}</a>' if o["lien"] else e(o["titre"]))
            + f'</bdi></td><td>{derniere(o)}</td></tr>' for o in rangs)
        return (f'<details id="d-{plat(quoi)}"><summary>Voir {pluriel(len(rangs), "opinion", quoi)}</summary><div class="defile"><table><tbody>{corps}</tbody></table></div></details>')

    icone = lambda o: f'<span title="{e(o["type"])}" aria-label="{e(o["type"])}">{ICONES.get(o["type"], "•")}</span>'
    return (f'<section class="carte" id="ecartees"><h2>{titre}</h2>{chiffres}{resume}'
            + liste(publiees, "publiée", icone) + liste(ecartees, "écartée", lambda o: f'<small>{e(o["motif"])}</small>')
            + '<p class="aide">Rien à faire, sauf si une opinion écartée méritait d’être publiée : lance /script sur son lien.</p></section>')


def colonnes(etiquettes, series, pas, resume, vide, premier=1, empilees=()):
    """Graphique en colonnes groupées, en HTML ; le script ajoute les valeurs au survol, au toucher et aux flèches, et change la
    légende en boutons de série. Le tableau des chiffres sert de version accessible. premier : couleur de la première série.
    empilees : séries posées sur la précédente au lieu d'avoir leur barre (couleur s1b, s2b)."""
    valeurs = [x for v in series.values() for x in v if x is not None]
    if not any(valeurs):
        return f'<p class="vide">{e(vide)}</p>'
    piles, cles, n = [], {}, premier - 1  # piles : noms des séries de chaque barre ; cles : classe de couleur de chaque série
    for nom in series:
        if nom in empilees:
            piles[-1].append(nom)
            cles[nom] = f"s{n}b"
        else:
            n += 1
            piles.append([nom])
            cles[nom] = f"s{n}"
    m = max(sum(series[nom][k] or 0 for nom in p) for p in piles for k in range(len(etiquettes)))

    def barre(nom, k):
        v = series[nom][k]
        if v is None:
            return '<i class="futur"></i>'
        return f'<i class="{cles[nom]}" data-v="{v}" style="height:{v / m * 100:.1f}%">{f"<b>{milliers(v)}</b>" if len(etiquettes) <= 4 else ""}</i>'

    def pile(p, k):
        barres_ = "".join(barre(nom, k) for nom in p)
        return f'<span class="tas">{barres_}</span>' if len(p) > 1 else barres_

    cols = "".join(
        f'<div class="col" data-nom="{e(lab)}"><div class="pile">' + "".join(pile(p, k) for p in piles)
        + f'</div><small>{e(lab) if k % pas == 0 else ""}</small></div>' for k, lab in enumerate(etiquettes))
    legende = "".join(f'<span data-serie="{c}"><i class="{c}"></i>{e(nom)}</span>' for nom, c in cles.items())
    tete = "".join(f"<th>{e(lab)}</th>" for lab in etiquettes)
    corps = "".join(f"<tr><th>{e(nom)}</th>" + "".join(f"<td>{'' if x is None else milliers(x)}</td>" for x in v) + "</tr>" for nom, v in series.items())
    return (f'<p class="resume">{e(resume)}</p><div class="graphe"><div class="legende-g"{" hidden" if len(series) == 1 else ""}>{legende}</div>'
            f'<div class="colonnes{" peu" if len(etiquettes) <= 4 else ""}" role="img" aria-label="{e(resume)}"><span class="max">{milliers(m)}</span>{cols}</div></div>'
            f'<details><summary>Voir les chiffres</summary><div class="defile"><table><thead><tr><th></th>{tete}</tr></thead>'
            f'<tbody>{corps}</tbody></table></div></details>')


def barres(rangs, vide, notes=None):
    """Barres horizontales ; notes : {nom: texte}, en colonne de plus (« – » si le nom n'y est pas)."""
    if not rangs:
        return f'<p class="vide">{e(vide)}</p>'
    m = max(n for _, n in rangs) or 1
    colonne = lambda l: f'<em>{e(notes.get(l, "–"))}</em>' if notes else ""  # noqa: E731
    return (f'<ul class="barres{" avec-notes" if notes else ""}">'
            + "".join(f'<li><span>{e(str(l))}</span><i style="--p:{n / m * 100:.0f}%"></i><b>{n}</b>{colonne(l)}</li>' for l, n in rangs)
            + "</ul>")


def graphiques(g):
    h = g["heure"]

    def totaux(valeurs):
        """« 31 articles collectés (dont 16 gardés …), 18 tweets X (dont 3 autres tweets), 10 posts Facebook » : les chiffres des tuiles."""
        sommes = {nom: sum(x or 0 for x in v) for nom, v in valeurs.items()}
        return ", ".join(accorder(sum(sommes[s] for s in series), nom) + (f" (dont {accorder(sommes[series[1]], series[1])})" if series[1:] else "")
                         for nom, series in PILES.items())

    pointe = max(range(24), key=lambda k: sum(v[k] or 0 for v in g["par_heure"].values()))
    resume_h = (f"Aujourd'hui jusqu'à {h} h : " + totaux(g["par_heure"])
                + (f". Heure la plus chargée : {pointe} h." if any(x for v in g["par_heure"].values() for x in v) else "."))
    resume_j = "Sur 14 jours : " + totaux(g["par_jour"]) + "."
    return ('<div class="graphes">'
            '<section class="carte"><h2>Aujourd\'hui, heure par heure <small>heure de Madrid</small></h2>'
            + colonnes([f"{k} h" for k in range(24)], g["par_heure"], 3, resume_h, "Rien de collecté ni publié depuis minuit (heure de Madrid).", empilees=EMPILEES)
            + '</section><section class="carte"><h2>14 derniers jours</h2>'
            + colonnes(g["jours"], g["par_jour"], 2, resume_j, "Aucune donnée sur 14 jours : base vide ou illisible.", empilees=EMPILEES)
            + '</section><section class="carte"><h2>Rubriques <small>articles collectés, 7 jours</small></h2>'
            + barres(g["rubriques"], "Aucun article rédigé ces 7 derniers jours.")
            + '</section><section class="carte"><h2>Sources les plus reprises <small>articles collectés par journal, 7 jours</small></h2>'
            + barres(g["journaux"], "Aucun article rédigé ces 7 derniers jours.", g["ecarts"])
            + ('<p class="aide">À droite : vues par tweet sur X, comparées aux tweets du même type (opinion ou nouvelle), toutes sources confondues. '
               f"« normal » : à {ECART_NORMAL} % près. « – » : moins de {MIN_POSTS} tweets, trop peu pour conclure. Mis à jour le lundi, sur 28 jours.</p>"
               if g["ecarts"] else "") + "</section></div>")


PROBLEME = """<section class="carte" id="probleme"><h2>En cas de problème</h2>
<h3>Suspendre toutes les publications</h3>
<ol class="etapes"><li>Ouvre chacun des 4 workflows qui publient : {liens}.</li>
<li>Sur chaque page, bouton « ··· » en haut à droite → <b>Disable workflow</b>. Plus rien ne part à partir du passage suivant.</li>
<li>Les threads déjà <b>programmés</b> dans Typefully partent quand même : retire-les de la file dans <a href="https://typefully.com" target="_blank" rel="noopener">Typefully</a>. Rien n'attend dans Buffer : il publie tout de suite.</li>
<li>Pendant la pause, cron-job.org signalera des erreurs : c'est attendu.</li></ol>
<h3>Relancer</h3>
<ol class="etapes"><li>Sur les mêmes pages : <b>Enable workflow</b>.</li>
<li>Sur « Mise à jour du site et threads » : <b>Run workflow</b> pour un passage tout de suite.</li>
<li>Vérifie que la tâche est toujours active sur cron-job.org, puis que « Dernier passage », en haut de la zone Maintenant, indique moins de 10 min.</li></ol>
<h3>À quoi se fier</h3>
<ol class="etapes"><li><a href="{gh}/actions" target="_blank" rel="noopener">L'onglet Actions</a> {qa} : la référence. Chaque passage y est vert (réussi) ou rouge (échec, avec l'erreur).</li>
<li><a href="{gh}/issues" target="_blank" rel="noopener">Les issues</a> : « Alerte : envoi en échec » s'ouvre au 3e échec de suite d'un canal ; l'issue du lundi contient la santé technique.</li>
<li>Cette page : régénérée après chaque passage. Si elle a plus de 30 min, elle passe d'elle-même en alerte « Données périmées ».</li></ol></section>"""

GLOSSAIRE = [
    ("g-phase", "Phase", "Le moment du calendrier qui règle les priorités éditoriales, une seule à la fois : LIVE_MATCH (du coup d'envoi à la fin vue par le suivi du match, sinon 2 h 30 après), POST_MATCH_24H (les 24 h qui suivent), PRE_MATCH_24H (les 24 h avant un match), sinon WEEK_MODE. Les conférences et les compositions se superposent à la phase : quand le direct de conférence tourne, le badge ajoute « CONFÉRENCE DE PRESSE » (attendue, puis en direct dès la première déclaration tweetée). Calculée d'après le calendrier du club (matchs.json). Elle décide des opinions (sélection, heures fixes, plafond : voir Plan des opinions) ; pour les infos, elle sert encore seulement à noter les décisions de selection.py."),
    ("g-passage", "Passage", "Un tour complet du pipeline : lire les journaux, rédiger, contrôler, publier. Lancé automatiquement par cron-job.org sur GitHub Actions, toutes les quelques minutes (le rythme mesuré est affiché dans l'organigramme)."),
    ("g-quota", "Quota Typefully", "Nombre de publications que l'offre Typefully autorise par mois (lu dans l'API Typefully). La projection prolonge le rythme du mois jusqu'au dernier jour. Au-delà du quota, plus aucune publication n'est acceptée avant le 1er du mois suivant, à minuit heure de Montréal (le mois du quota suit cette heure). Ce qui part par Buffer n'y compte pas, sauf les relais (voir Buffer) ; en décembre, la projection reste haute quelques jours, car le rythme compte les jours d'avant Buffer (3 déc.)."),
    ("g-buffer", "Buffer", "Second outil de publication sur X, gratuit, en service depuis le 3 décembre : direct du match, conférences, déclarations, liste des convoqués, compositions, unes, résumé du jour et nouvelles publiées tout de suite (depuis le 4 décembre) partent par Buffer, hors quota Typefully. Si Buffer échoue, Typefully publie à sa place (« relais », compté sur son quota). Limites : 100 posts par jour sur le compte X, et 1 000 requêtes par 30 jours glissants pour l'API gratuite (compteur donné par Buffer). L'état est relu par le passage principal toutes les 12 h au plus, pour ménager ces requêtes. Un post parti par Buffer se retire à la main sur X."),
    ("g-selection", "Sélection", "Politique éditoriale (selection.py) : pour chaque article gardé, le tri note importance, originalité, intérêt, urgence et confirmation ; le code ajoute la fiabilité de la source et décide Publier, À relire ou Ignorer selon la phase. Active pour les opinions depuis le 1er décembre : une opinion « Ignorer » n'est pas rédigée (liste « Opinions écartées ») ; une opinion retenue part en salle d'attente (voir Plan des opinions). Une opinion arrivée pendant le match est toujours écartée. Pour les infos, elle reste en observation : ces chiffres servent à calibrer les seuils (bilan prévu vers le 7 décembre, `python selection.py`)."),
    ("g-plan", "Plan des opinions", f"Actif depuis le 3 décembre (selection.py) : les opinions retenues attendent en salle d'attente ; à chaque heure fixe, de 6 h à minuit (heure de Madrid), les mieux notées sur 10 sont rédigées et publiées. Heures fixes toutes les 3 h en semaine, toutes les 2 h avant et après un match. Plafond par mode, réparti sur la journée : {CONFIG['plafond_opinions']['WEEK_MODE']} en semaine, {CONFIG['plafond_opinions']['POST_MATCH_24H']} après un match, {CONFIG['plafond_opinions']['PRE_MATCH_24H']} avant ; le quota Typefully (moins une réserve de {CONFIG['typefully_reserve']}) reste la limite dure. Rien pendant le match, dans les {CONFIG['fenetre_avant_match_heures']} h avant le coup d'envoi ni la nuit (minuit-6 h). Une opinion qui attend plus de 24 h, ou dont le mode a changé, expire. Les avis de plusieurs auteurs sur un même sujet font un seul post « 🗞️ الصحافة », les notes des joueurs sont à part : un tableau en image avec la note de chaque journal et la moyenne, le lendemain du match à partir de 6 h (notes.py)."),
    ("g-bright", "Quota Bright Data", "Requêtes du mois sur l'offre gratuite de Bright Data : 5 000 par mois, pot commun du compte (toutes les zones Web Unlocker et SERP ; compteur officiel, lu dans son API : il compte tous les workflows). Le direct du match (Sofascore), les directs de conférence et les pages refusées par un site (403) en consomment : une page d'article n'est relue qu'une fois, et plus du tout quand la projection du mois dépasse 80 % (commun.lire_page_secours). La projection prolonge le rythme du mois ; une issue GitHub est ouverte au-delà de 80 %. Rien n'est facturé : au-delà de 5 000, les requêtes de Bright Data échouent jusqu'au 1er du mois suivant : le direct du match s'arrêterait. Aucun produit payant de Bright Data n'est utilisé."),
    ("g-claude", "Appels à Claude", "Appels faits par le passage principal depuis minuit (heure de Madrid) : tri, rédaction, découpage en threads, contrôles. Compteur du projet (l'abonnement Claude n'a pas d'API d'usage) ; les directs de conférence et l'analyse d'après-match n'y figurent pas. Utile pour repérer un passage qui s'emballe."),
    ("g-quota-claude", "Quota Claude", "Part de la limite de l'abonnement Claude déjà utilisée, pour tout le compte : passages du site et tes séances à la main (Claude Code, /match…) partagent la même limite, sur une fenêtre de 5 h et sur la semaine. Lue par le passage principal à chaque appel à Claude. La part du projet est une estimation : la nuit à Montréal (minuit-5 h), seul le site utilise le compte, ce qui mesure combien de % de la limite coûte 1 $ de ses appels ; ce rapport est appliqué à ce qu'il a dépensé dans la fenêtre en cours. Une séance à la main pendant ces heures gonfle l'estimation. Les directs de conférence et l'après-match (~0,5 $ par match) n'y figurent pas. À 100 %, Claude refuse tout jusqu'à la remise à zéro : le site ne rédige plus et tes séances s'arrêtent."),
    ("g-rss", "Flux RSS", "La liste des derniers articles qu'un journal publie dans un format lisible par une machine. Le Collecteur la lit à chaque passage."),
    ("g-sitemap", "Sitemap", "Le plan du site qu'un journal publie pour les moteurs de recherche. Il sert à trouver les nouveaux articles quand le journal n'a pas de flux RSS."),
    ("g-actions", "GitHub Actions", "Les machines de GitHub qui exécutent le pipeline. L'onglet « Actions » du dépôt montre chaque lancement : vert = réussi, rouge = échec."),
    ("g-issue", "Issue", "Une fiche de discussion sur GitHub. Le système en ouvre une chaque lundi (revue des sources) et en cas de panne qui dure (3 échecs de suite)."),
    ("g-faits", "Table des faits", "Les faits durables (blessures, contrats, records) que la Mémoire relève dans les articles. Une fois par jour, Claude les compare à leur article et à connaissance.md, puis les range dans ce fichier ou les écarte (faux ou déjà connus). Les agents relisent ce fichier pour ne pas se tromper."),
    ("g-pena", "Peña", "Le recrutement pour la Peña Madridista de Montréal (Objectif 2027) : une signature par jour au plus, ajoutée à la liste des convoqués ou à la composition officielle sur la Page Facebook quand un match est à moins de 72 h. Le compteur vient de « pena_compteur » dans config.json, mis à jour à la main ; le cas d'événement (confirmé avec lieu, en ligne seulement, ou aucun) vient d'evenements_pena.json. Un événement non confirmé reste absent de ce fichier, donc invisible ici comme sur la Page."),
    ("g-bilan", "Bilan de la semaine", "Le bilan d'audience du lundi, relu dans l'issue « Revue des sources » (la régie ne peut pas appeler Buffer à chaque passage : son quota de requêtes sert à publier) : X par l'API Buffer, qui voit tous les posts du compte, Facebook par les statistiques de la Page. Les vues X additionnent celles des posts, les vues Facebook sont celles de toute la Page ; les interactions X comptent aussi les clics, celles de Facebook seulement les lecteurs. Semaine contre semaine d'avant, médianes par post, post le plus vu, et tendance des vues sur les 4 derniers bilans — les décisions se prennent sur 4 semaines, pas une. Le détail et les classements restent dans l'issue."),
    ("g-controle", "Contrôle qualité", "Les règles vérifiées avant chaque tweet : longueur, source citée, pas d'appel à l'engagement, pas de doublon d'un tweet des 48 h ni d'une déclaration déjà tweetée en direct, ✅ réservé au site du club."),
    ("g-sujets", "/sujets", "Dans Claude Code (ouvert dans le dossier du projet) : les 3 sujets du jour qui méritent ta prise de position, plus les doublons et écarts de ton repérés."),
    ("g-moderation", "/moderation", "Dans Claude Code : lit les commentaires Facebook sans réponse et propose pour chacun une action et une réponse."),
    ("g-angles", "/angles", "Dans Claude Code : 3 angles d'analyse tactique sourcés sur un sujet, à développer ensuite."),
    ("g-script", "/script", "Dans Claude Code : rédige un thread X ou une publication Facebook d'analyse ou d'opinion, à partir de la base d'articles."),
    ("g-appliquer", "/appliquer", "Commentaire à écrire sous l'issue « Revue des sources » sur GitHub (pas dans Claude Code) : applique à config.json les flux et graphies cochés, liste les corrections de publications à faire à la main, et ferme l'issue. Seul ton compte peut le faire."),
]


MODES = {"WEEK_MODE": "semaine", "POST_MATCH_24H": "après-match", "PRE_MATCH_24H": "avant-match"}
PLAN_ACTIF = "2026-12-04T02:17:00"  # plan des opinions actif (UTC) : avant, les heures fixes n'étaient qu'observées


def opinions_perdues(con, utc):
    """Opinions choisies à une heure fixe (48 h, depuis l'activation) dont l'heure fixe n'a produit aucun article : la
    salle d'attente les a rendues (selection.choisies), et la rédaction n'a jamais répondu (Claude en panne, réponse illisible).
    Une opinion rejetée ou fusionnée par une rédaction lisible est notée « rejetée » (selection.noter_rejetees) : pas perdue.
    Une opinion revenue en attente (page refusée, selection.reprises) n'est pas perdue non plus : elle sera réessayée.
    Par heure fixe et non par lien : une fusion ne garde qu'un lien sur plusieurs. 30 min de battement : la rédaction se fait
    dans le passage de l'heure fixe."""
    depuis = max(iso(utc - timedelta(hours=48)), PLAN_ACTIF)
    lots = {}
    for cle, date, lien, titre, journal, ecrit in lignes(
            con, "SELECT c.cle, c.date, p.lien, p.titre, (SELECT journal FROM decisions WHERE lien = p.lien ORDER BY id DESC LIMIT 1),"
                 " EXISTS (SELECT 1 FROM articles WHERE lien = p.lien) OR EXISTS (SELECT 1 FROM plan_opinions r WHERE r.lien = p.lien"
                 " AND r.etat = 'rejetée') OR EXISTS (SELECT 1 FROM attente_opinions WHERE lien = p.lien) FROM plan_opinions p JOIN creneaux c ON c.cle = p.creneau"
                 " WHERE p.etat IN ('choisie', 'groupe') AND c.date >= ? AND c.date < ? ORDER BY c.date",
            depuis, iso(utc - timedelta(minutes=30))):
        lots.setdefault(cle, []).append((date, lien, titre, journal, ecrit))
    return [{"quand": hm(datetime.fromisoformat(date)), "date": date, "journal": journal or "?", "titre": titre or "", "lien": lien,
             "motif": f"choisie à l'heure fixe {cle[11:14]}, jamais rédigée"}
            for cle, lot in lots.items() if not any(ecrit for *_, ecrit in lot) for date, lien, titre, journal, _ in lot]


def plan_opinions(con, utc, madrid, perdues=()):
    """Tuile du plan des opinions (actif depuis le 3 déc.) : choisies par jour, salle d'attente, prochaine heure fixe ou raison
    du repos (match, nuit). Sans elle, une journée sans opinion ressemble à une panne."""
    from calendrier import dernier_coup_envoi, phase
    from selection import DEBUT_JOUR, EXPIRATION, heure_fixe, pas_creneau, plafond_du_moment, veille_du_coup_envoi
    from threads import opinions_retenues
    phase_, debut = phase(utc), dernier_coup_envoi(utc)

    def choisies(jour):  # la clé d'une heure fixe commence par la date de Madrid
        return (lignes(con, "SELECT coalesce(sum(choisis), 0) FROM creneaux WHERE substr(cle, 1, 10) = ?", jour.isoformat()) or [(0,)])[0][0]
    attente = (lignes(con, "SELECT count(*) FROM attente_opinions WHERE date >= ?", iso(utc - EXPIRATION)) or [(0,)])[0][0]
    repos = opinions_retenues(utc)
    if repos:
        prochaine = (f"au repos (match en cours), reprise demain {DEBUT_JOUR} h" if phase_ == LIVE else
                     "au repos (place au match avant le coup d'envoi), reprise après le match" if veille_du_coup_envoi(utc) else
                     f"au repos (nuit), reprise à {DEBUT_JOUR} h")
    pas = pas_creneau(phase_, utc - debut if debut else None)
    if not repos:
        h = heure_fixe(madrid.hour, pas) + pas
        prochaine = f"prochaine heure fixe : {h} h" if h < 24 else f"prochaine heure fixe : demain {DEBUT_JOUR} h"
    plafonds, jour_match = CONFIG.get("plafond_opinions", {}), CONFIG.get("plafond_jour_match", {})
    regle = (f"{plafonds.get('WEEK_MODE')} en semaine · {plafonds.get('POST_MATCH_24H')} après un match · "
             f"{plafonds.get('PRE_MATCH_24H')} avant · jour de match : rythme de l'avant-match jusqu'à "
             f"{CONFIG.get('fenetre_avant_match_heures')} h avant le coup d'envoi, "
             f"{jour_match.get('apres')} après le match · 0 pendant le match et la nuit")
    try:
        plafond = None if repos else plafond_du_moment(con, utc)  # même calcul que le plan
    except sqlite3.OperationalError:
        plafond = None
    if not plafond:
        mode, compteur = "0 maintenant (repos)", "repos (0)"
    else:
        cap, pris, permis = plafond
        mode = f"mode {phase_} : {pris}/{cap}, {permis} permise(s) à cette heure"
        compteur = f"{pris}/{cap} ({MODES.get(phase_, phase_)})"
    auj = pluriel(choisies(madrid.date()), "opinion", "choisie")
    tuile = agent("plan", "🗓️", "Plan des opinions", "Garde les opinions retenues en salle d'attente ; à heures fixes (6 h-minuit), "
                 "fait rédiger les mieux notées dans le plafond du mode", "pipeline",
                 [("Hier", pluriel(choisies(madrid.date() - timedelta(days=1)), "opinion", "choisie")),
                  ("Aujourd'hui", f"{auj} · {attente} en attente · {prochaine}"),
                  ("Plafond", f"{regle} · {mode}")],
                 attente=[f"{pluriel(len(perdues), 'opinion')} choisie(s) jamais rédigée(s) (48 h)"] if perdues else [],
                 actif=not repos, lien=("Voir la liste", "#ecartees") if perdues else None)
    return dict(tuile, plafond=compteur)  # repris dans la carte des opinions publiées et écartées


# --- contenu publié par type (point 4, 29 nov.) : le mélange réel du compte, ce qui a été écarté, la sélection en observation
TYPES = {"🗞️ مقال مترجم": "Opinion traduite", "🗞️ مقالات مترجمة": "Revue de presse (opinions)",
         "🗞️ رأي مترجم": "Opinion traduite", "🗞️ آراء مترجمة": "Revue de presse (opinions)",
         "🧠 قراءة": "Lecture (opinion)", "🔥 نقاش": "Débat (opinion)", "📰 خبر": "Nouvelle", "🔄 ميركاتو": "Mercato",
         "📊 رقم": "Statistique", "🎙️ مؤتمر": "Conférence", "🏟️ برنابيو": "Bernabéu", "🏛️ الإدارة": "Direction du club",
         "🏋️ تدريبات": "Entraînement", "✅ رسميًا": "Officiel", "📄 بيان رسمي": "Communiqué du club", "💶 مالية النادي": "Finances", "⏱️ نهاية المباراة": "Fin de match (presse)",
         "💬 بعد المباراة": "Après-match (joueurs)", "🗣️": "Déclaration", "🎤 مقابلة": "Interview", "📋 التشكيلة": "Composition officielle",
         "🏥 إصابة": "Blessure", "💪 عودة": "Retour de blessure", "📝 القائمة": "Liste des convoqués", "🚨 عاجل": "Urgent",
         "التشكيلة المتوقعة": "Composition probable", "🗞️ الصحافة": "Revue de presse (opinions)", "🗞️ آراء الصحافة": "Revue de presse (opinions)", "🗞️ ماذا تقول الصحافة؟": "Revue de presse (opinions)", "📊 تقييمات اللاعبين": "Notes des joueurs"}
ICONES = {v: k.split()[0] for k, v in TYPES.items()}  # « Lecture (opinion) » -> 🧠
OPINIONS = {"Opinion traduite", "Lecture (opinion)", "Débat (opinion)", "Revue de presse (opinions)", "Notes des joueurs"}


def type_tweet(tweet):
    """Type lisible d'un 1er tweet d'après son étiquette (« 🗣️ بيلينغهام | » -> Déclaration, « 🎙️ مؤتمر كورتوا | » ->
    Conférence) ; étiquette brute si elle est inconnue."""
    t = tweet.strip()
    if t.startswith("التشكيلة المتوقعة"):
        return TYPES["التشكيلة المتوقعة"]
    if t.startswith("📋"):  # « 📋 التشكيلة الرسمية أمام ... » sans « | » depuis le 4 déc.
        return TYPES["📋 التشكيلة"]
    etiquette = (re.match(r"(.{1,30}?)\s*\|", t) or [None, t[:20]])[1].strip()
    if etiquette.startswith("🎙"):
        etiquette = "🎙️ مؤتمر"
    elif etiquette.startswith("💬"):
        etiquette = "💬 بعد المباراة"
    elif etiquette.startswith("🗣️"):
        etiquette = "🗣️"
    return TYPES.get(etiquette, etiquette)


def motif_court(statut):
    """« bloqué : doublon du thread de l'article 813 » -> « doublon du thread » (motifs regroupés, sans les numéros)."""
    m = statut.split(":", 1)[-1].strip()
    return re.split(r" de l'article| \(|\s\d", m)[0].strip() or m


def contenu(con, utc, direct=None, sessions=None):
    """Publications des 7 derniers jours par type (tweets des articles envoyés, plus ceux des directs de match et de conférence, les
    unes de Marca et AS et le résumé du jour),
    ce qui a été écarté ou bloqué (par motif), et les décisions de la sélection en observation (par phase)."""
    from calendrier import lire_direct
    depuis = utc - timedelta(days=7)
    types = Counter(type_tweet(tw) for (tw,) in lignes(
        con, f"SELECT tweet FROM posts WHERE {PARTIS} AND envoye >= ?", iso(depuis)) if tw)
    try:
        import conference
        direct = direct if direct is not None else lire_direct()
        sessions = sessions if sessions is not None else conference.lire_etat()
    except (OSError, ValueError):
        direct, sessions = direct or {}, sessions or []
    live = sum(len(s.get("cles", [])) for d, s in direct.items() if datetime.fromisoformat(d) >= depuis)
    from conference import propres  # tweets hérités du passage principal : déjà comptés dans la base
    conf = sum(len(propres(s)) for s in sessions if datetime.fromisoformat(s["debut"]) >= depuis)
    publie = "NOT IN ('sans', 'vide', 'avant')"  # « sans » : une sans le Real ; « vide » : résumé sans sujet
    unes = lignes(con, f"SELECT count(*) FROM unes WHERE jour >= ? AND x IS NOT NULL AND x {publie}", depuis.date().isoformat())
    resumes = lignes(con, f"SELECT count(*) FROM resumes WHERE jour >= ? AND typefully IS NOT NULL AND typefully {publie}",
                     depuis.date().isoformat())
    divers = lignes(con, f"SELECT count(*) FROM divers WHERE jour >= ? AND typefully IS NOT NULL AND typefully {publie}",
                    depuis.date().isoformat())
    jours = lignes(con, "SELECT count(*) FROM jours_match WHERE debut >= ? AND typefully IS NOT NULL", iso(depuis))
    autres = (("Direct du match", live), ("Conférence en direct", conf), ("Unes de Marca et AS", unes[0][0] if unes else 0),
              ("Résumé du jour", resumes[0][0] if resumes else 0), ("على هامش اليوم", divers[0][0] if divers else 0),
              ("يوم المباراة", jours[0][0] if jours else 0))
    rangs = types.most_common() + [(nom, n) for nom, n in autres if n]
    ecartes = Counter(motif_court(st) for (st,) in lignes(con, "SELECT statut FROM posts WHERE statut LIKE 'bloqu%' AND date >= ?", iso(depuis)))
    decisions = {}
    for phase, decision, n in lignes(con, "SELECT phase, decision, count(*) FROM decisions WHERE date >= ? GROUP BY 1, 2", iso(depuis)):
        decisions.setdefault(phase, {})[decision] = n
    opinions = sum(n for nom, n in types.items() if nom in OPINIONS)
    return {"types": sorted(rangs, key=lambda r: -r[1]), "opinions": opinions, "total": sum(types.values()),
            "ecartes": ecartes.most_common(), "decisions": decisions}


def contenu_html(c):
    if not c:
        return ""
    resume = (f"{c['total']} tweets publiés en 7 jours, dont {c['opinions']} opinions "
              f"({round(c['opinions'] / c['total'] * 100) if c['total'] else 0} %) ; en plus, les tweets des directs, les unes et le résumé du jour.")
    phases = sorted(c["decisions"])
    table = ("<div class=\"defile\"><table><thead><tr><th>Phase</th><th>Publier</th><th>À relire</th><th>Ignorer</th></tr></thead><tbody>"
             + "".join(f"<tr><th>{e(p)}</th>" + "".join(f"<td>{c['decisions'][p].get(k, 0)}</td>" for k in ("PUBLISH", "REVIEW", "IGNORE"))
                       + "</tr>" for p in phases) + "</tbody></table></div>") if phases else '<p class="vide">Aucune décision notée ces 7 jours.</p>'
    return ('<div class="graphes contenu">'
            f'<section class="carte" id="contenu"><h2>Contenu publié <small>par type, 7 jours</small></h2><p class="resume">{e(resume)}</p>'
            + barres(c["types"], "Rien de publié ces 7 derniers jours.") + "</section>"
            '<section class="carte"><h2>Écarté ou bloqué <small>par motif, 7 jours</small></h2>'
            + barres(c["ecartes"], "Rien d'écarté ni de bloqué ces 7 derniers jours.")
            + f'<h3>Sélection {q("g-selection", "sélection")} <small>active pour les opinions, en observation pour les infos</small></h3>{table}</section></div>')


# --- carte « Match » et agenda (demande du 29 nov. : le 28 nov., l'utilisateur a dû demander où était la conférence)
ETAPES = {"ok": ("e-ok", "fait", "✓"), "avenir": ("e-demande", "à venir", ""), "rate": ("e-bloque", "raté", "!"), "sans": ("e-repos", "rien", "–")}
TEMPS = (("Avant", "avant"), ("Pendant", "pendant"), ("Après", "apres"))


def etape(etat, nom, detail="", action=None, lien=None, bouton=None):
    """Étape de la carte « Match » ; action : ce que l'utilisateur peut faire (raté) ; lien : (texte, url) ;
    bouton : (texte, url d'une issue de commande préremplie, exécutée par commandes.yml)."""
    return {"etat": etat, "nom": nom, "detail": detail, "action": action, "lien": lien, "bouton": bouton}


def commande(texte, titre, corps=""):
    """Bouton qui ouvre une issue de commande préremplie (commandes.py) : il suffit de cliquer « Submit new issue »."""
    from urllib.parse import quote
    return texte, f"{GH}/issues/new?title={quote(titre)}&body={quote(corps)}"


def envois(con, motif, debut, fin):
    """Tweets envoyés entre debut et fin qui commencent par motif : [(heure d'envoi, journal)]."""
    sql = (f"SELECT t.envoye, a.journal FROM posts t JOIN articles a ON a.id = t.article_id WHERE {ENVOYES}"
           f" AND t.tweet LIKE ? AND t.envoye >= ? AND t.envoye < ? ORDER BY t.envoye")
    return [(datetime.fromisoformat(r[0]), r[1]) for r in lignes(con, sql, f'{motif}%', iso(debut), iso(fin))]


def envois_adversaire(con, m, debut, fin):
    """Déclarations de l'adversaire envoyées entre debut et fin : [(heure d'envoi, journal)]. Rubrique Marca de l'adversaire ou
    motif du tri (AS, dont les liens ne disent pas le club), et toute déclaration (« 🗣️ », « 🎙️ ») d'un autre média dont l'article nomme l'adversaire et dont
    l'orateur n'est pas du Real : Arteta par Foot Mercato (8 déc.) passait par le flux ordinaire et la régie disait « aucune »."""
    from onze import JOUEURS_AR
    from threads import orateur
    rubrique = rubrique_adversaire(m)
    club = rubrique.split("/")[-2].replace("-", " ")
    real = set(JOUEURS_AR.values()) | {p["nom"] for p in CONFIG.get("personnes", {}).values() if p.get("nom")}
    marque = "(a.lien LIKE ? OR a.lien IN (SELECT lien FROM decisions WHERE motif LIKE '%déclaration de l''adversaire%'))"
    sql = (f"SELECT t.envoye, a.journal, t.tweet, {marque}, coalesce(a.titre_original, '') || ' ' || a.lien || ' ' || coalesce(a.texte, '')"
           f" FROM posts t JOIN articles a ON a.id = t.article_id WHERE {ENVOYES} AND t.envoye >= ? AND t.envoye < ? ORDER BY t.envoye")
    garde = lambda tw, texte: (tw.lstrip().startswith(("🗣", "🎙")) and club in plat(texte)  # noqa: E731
                               and (qui := orateur(tw)) and qui != "بعد المباراة" and not any(n in qui for n in real))
    return [(datetime.fromisoformat(r[0]), r[1]) for r in lignes(con, sql, rubrique, iso(debut), iso(fin)) if r[3] or garde(r[2], r[4])]


def etape_adversaire(con, m, debut, fin):
    """Étape « Déclarations de l'adversaire » : tweets envoyés, sinon « aucune trouvée » ou combien la rédaction en a écarté."""
    from selection import ECARTE_REDACTION
    if adv := envois_adversaire(con, m, debut, fin):
        return etape("ok", "Déclarations de l'adversaire", pluriel(len(adv), "tweet"))
    motifs = [r[0].split(ECARTE_REDACTION, 1)[1] for r in lignes(
        con, "SELECT motif FROM decisions WHERE motif LIKE '%déclaration de l''adversaire%' AND motif LIKE ? AND date >= ? AND date < ?",
        f"%{ECARTE_REDACTION}%", iso(debut), iso(fin))]
    return etape("sans", "Déclarations de l'adversaire",
                 f"aucune publiée, {pluriel(len(motifs), 'écartée')} à la rédaction ({' ; '.join(motifs)})" if motifs else "aucune trouvée")


def rubrique_adversaire(m):
    """« %marca.com/futbol/alaves/% » : articles de la rubrique de l'adversaire chez Marca (generer_site.declarations_adversaire),
    d'après le flux Marca trouvé par la revue du lundi (matchs.json), sinon le nom du club."""
    club = next((x.strip() for x in m["match"].split(" vs ") if x.strip() != "Real Madrid"), "")
    slug = (m.get("flux") or {}).get("Marca", "").rsplit("/", 1)[-1].removesuffix(".xml") or plat(club).replace(" ", "-")
    return f"%marca.com/futbol/{slug}/%"


def carte_match(con, utc, sessions=None, direct=None, suivi=None, matchs=None):
    """Le match du moment (fini depuis moins de 26 h 30, sinon le prochain) et l'état de chaque étape, de l'avant à l'après :
    convoqués, compositions probables, conférences et récapitulatifs, adversaire, direct, joueurs, analyse. None sans match.
    Données déjà là : matchs.json, direct.json, conference.json, suivi_matchs.json et la base (aucune requête)."""
    from urllib.parse import quote
    import apres_match
    from calendrier import lire_direct, lire_matchs
    try:
        import conference
        matchs = matchs if matchs is not None else lire_matchs()
        sessions = sessions if sessions is not None else conference.lire_etat()
        direct = direct if direct is not None else lire_direct()
        suivi = suivi if suivi is not None else json.loads((BASE / "suivi_matchs.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    ko = lambda m: datetime.fromisoformat(m["debut"])  # noqa: E731
    recents = [m for m in matchs if timedelta(0) <= utc - ko(m) < timedelta(hours=26, minutes=30)]
    prochains = sorted((m for m in matchs if ko(m) > utc), key=ko)
    m = (recents or prochains or [None])[-1 if recents else 0]
    if not m:
        return None
    k, avenir = ko(m), utc < ko(m)
    hmm = lambda d: f"{heure_madrid(d):%H:%M}"  # noqa: E731

    avant = []
    club_conv = ("Page « convocatorias » du club", "https://www.realmadrid.com/es-ES/noticias/futbol/primer-equipo/convocatorias")
    liste = envois(con, "📝", k - timedelta(hours=72), k)
    avant.append(etape("ok", "Liste des convoqués", f"publiée le {hm(liste[0][0])}") if liste
                 else etape("avenir", "Liste des convoqués", "cherchée dans les 72 h avant le match") if avenir
                 else etape("rate", "Liste des convoqués", "pas publiée", "La publier à la main depuis la page du club, si elle compte encore.", club_conv))
    compos = envois(con, "التشكيلة المتوقعة", k - timedelta(hours=48), k)
    avant.append(etape("ok", "Compositions probables", ", ".join(dict.fromkeys(j for _, j in compos))) if compos
                 else etape("avenir" if avenir else "sans", "Compositions probables", "Marca et AS, dès leur publication" if avenir else "aucune"))
    conf_av = [s for s in sessions if k - timedelta(hours=48) <= datetime.fromisoformat(s["debut"]) < k - timedelta(minutes=30)]
    # 22 h avant le coup d'envoi, la conférence d'avant-match est passée (25 h avant pour un match européen à l'extérieur) :
    # sans déclaration publiée par le direct, c'est raté et une issue part (alertes_match) ; 5 déc. : vue par l'utilisateur
    passee = avenir and utc >= k - timedelta(hours=22)
    etat_av = conf_etape("Conférence d'avant-match", conf_av, "rate" if passee else "avenir" if avenir else "sans", "selon le calendrier du club")
    if passee and etat_av["etat"] == "rate":
        etat_av.update(alerte=True, action="Trop tard pour le direct : vérifie que le récapitulatif (direct d'AS, sinon le club) "
                                           "est parti, sinon publie-le à la main ; regarde le journal du direct pour la cause.",
                       lien=("Conférences du club", "https://www.realmadrid.com/es-ES/noticias/futbol/primer-equipo/ruedas-de-prensa"))
    avant.append(etat_av)
    avant.append(recap_etape(con, "Récapitulatif d'avant-match", k - timedelta(hours=48), k, None, "avenir" if avenir else "sans"))
    avant.append(etape_adversaire(con, m, k - timedelta(hours=48), k))

    pendant = []
    d = direct.get(m["debut"]) or {}
    cles = d.get("cles", []) or [r[0] for r in lignes(con, "SELECT cle FROM tweets_match WHERE debut = ?", m["debut"])]
    if cles:
        # un tweet de changements groupés (« changement:a+b ») compte chaque joueur remplacé
        compte = Counter(c.split(":")[0] for c in cles for _ in c.split("+"))
        noms = (("but", "but", "buts"), ("rouge", "carton rouge", "cartons rouges"), ("var", "décision VAR", "décisions VAR"),
                ("penalty", "penalty manqué", "penaltys manqués"), ("changement", "changement", "changements"))
        detail = ", ".join(f"{compte[c]} {p if compte[c] > 1 else s}" for c, s, p in noms if compte[c])
        pendant.append(etape("ok", "Direct du match", f"{pluriel(len(cles), 'tweet')}" + (f" : {detail}" if detail else "")))
    elif avenir or utc < k + timedelta(minutes=10):  # 1er tweet à la 1re minute : pas de raté (ni d'alerte) avant 10 min
        pendant.append(etape("avenir", "Direct du match", f"en attente du coup d'envoi ({hmm(k)})"))
    elif utc < k + timedelta(hours=2, minutes=30):  # match encore en cours : le suivi peut repartir
        pendant.append(etape("rate", "Direct du match", "aucun tweet", "Relancer le suivi : les faits déjà passés sont rattrapés, rien ne part deux fois.",
                             bouton=commande("Relancer le suivi du match", "Relancer : match", f"debut: {m['debut']}")))
    else:
        pendant.append(etape("rate", "Direct du match", "aucun tweet", "Trop tard pour le direct : rien à faire, l'analyse couvre le match."))
    fin_a = datetime.fromisoformat(d["fin_a"]) if d.get("fin_a") else None
    pendant.append(etape("ok", "Fin du match", f"à {hmm(fin_a)}" if fin_a else "publiée par le direct") if fin_a or "fin" in cles
                   else etape("avenir", "Fin du match", "vue par le direct") if utc < k + timedelta(hours=3)
                   else etape("rate", "Fin du match", "pas vue par le direct",
                              "Rien à faire : la conférence d'après-match se cale alors sur le coup d'envoi + 2 h 30."))

    apres = []
    fin = fin_a or k + timedelta(hours=2)
    conf_ap = [s for s in sessions if k + timedelta(hours=1, minutes=30) <= datetime.fromisoformat(s["debut"]) < k + timedelta(hours=5)]
    # direct lancé à la fin du match : rien 30 min après la fin, c'est raté (et une alerte part, alertes_match.py)
    etat_conf = conf_etape("Conférence d'après-match", conf_ap, "avenir" if utc < fin + timedelta(minutes=30) else "rate",
                           f"direct lancé vers {hmm(fin + timedelta(minutes=15))}")
    if etat_conf["etat"] == "rate" and not conf_ap and utc < fin + timedelta(hours=3):  # pas lancé (28 nov.) : encore temps
        etat_conf.update(action="Lancer le direct : il attend la conférence 1 h 30 et rattrape les réponses déjà publiées.",
                         bouton=commande("Lancer le direct de conférence", "Relancer : conférence",
                                         f"heure: {iso(fin + timedelta(minutes=15))}"))
    elif etat_conf["etat"] == "rate" and conf_ap:
        etat_conf.update(action="Rien à relancer : le récapitulatif (Marca, sinon le club) couvrira la conférence.",
                         lien=("Journal du direct de conférence", f"{GH}/actions/workflows/conference_direct.yml"))
    elif etat_conf["etat"] == "rate":
        etat_conf.update(action="Trop tard pour le direct : le récapitulatif (Marca, sinon le club) couvre la conférence.")
    apres.append(etat_conf)
    recap = recap_etape(con, "Récapitulatif d'après-match", k + timedelta(hours=1, minutes=30), k + timedelta(hours=26), fin,
                        "avenir" if utc < fin + timedelta(hours=2) else "rate")
    if recap["etat"] == "rate":
        recap.update(action="Le publier à la main depuis la page de conférence du club.",
                     lien=("Conférences du club", "https://www.realmadrid.com/es-ES/noticias/futbol/primer-equipo/ruedas-de-prensa"))
    apres.append(recap)
    joueurs = envois(con, "💬", k, k + timedelta(hours=26))
    apres.append(etape("ok" if joueurs else "sans", "Déclarations des joueurs", pluriel(len(joueurs), "tweet") if joueurs else "aucune"))
    apres.append(etape_adversaire(con, m, k, k + timedelta(hours=26)))
    cle = f"{m['match']} | {m['debut'][:10]}"
    s = suivi.get(cle) or {}
    analyse = apres_match.moment(m)
    relance = {"lien": ("Journal de l'après-match", f"{GH}/actions/workflows/apres_match.yml"),
               "bouton": commande("Relancer", "Relancer : analyse", f"match: {cle}")}

    def conso_de(e):  # consommation (apres_match.noter_depense) ; coût estimé au tarif API, pas facturé
        c = e.get("claude")
        return f" · Claude : {c.get('lus', 0) // 1000} k tokens lus, {c.get('tours', 0)} tours, ~{c.get('cout_usd', 0)} $" if c else ""
    j = s.get("joueurs") or {}
    if j.get("fait"):
        apres.append(etape("ok", "Tweets joueurs", f"{masquer(j['resultat'])} dans Typefully, à relire et publier dans l'ordre" + conso_de(j)))
    elif j.get("essais"):
        apres.append(etape("rate", "Tweets joueurs", f"{j['essais']} essai(s) : {masquer(j.get('resultat', ''))[:120]}{conso_de(j)}",
                           "Relancer (essais remis à zéro).", **relance))
    elif not s.get("fait"):  # analyse faite sans cette étape : match d'avant le 19 déc.
        apres.append(etape("avenir", "Tweets joueurs", f"écrits vers {hmm(apres_match.moment_joueurs(m))}, en brouillon Typefully"))
    conso = conso_de(s)
    if s.get("fait"):
        apres.append(etape("ok", "Analyse", "en brouillon dans Typefully, à relire et publier" + conso))
    elif s.get("essais"):
        apres.append(etape("rate", "Analyse", f"{s['essais']} essai(s) : {masquer(s.get('resultat', ''))[:120]}{conso}",
                           "Relancer l'analyse (essais remis à zéro).", **relance))
    elif k - timedelta(hours=24) <= utc < analyse:  # fil ouvert 24 h avant (observations.py), lu juste avant l'analyse
        apres.append(etape("avenir", "Analyse", f"écrite vers {hmm(analyse)}, en brouillon Typefully",
                           f"Tes questions avant le match, tes observations pendant, ta réponse après : dans le fil, avant {hmm(analyse)}.",
                           bouton=("Ouvrir le fil du match", f"{GH}/issues?q=" + quote(f'is:issue in:title "Observations : {cle}"'))))
    else:
        apres.append(etape("avenir", "Analyse", f"écrite vers {hmm(analyse)}, en brouillon Typefully"))
    mtl = heure_montreal(k)
    return {"match": m["match"], "quand": f"{JOURS[heure_madrid(k).weekday()]} {heure_madrid(k):%d/%m} à {hmm(k)}",
            "debut": iso(k) + "Z" if m.get("heure_fixee") else None,  # heure provisoire : pas de compte à rebours
            "montreal": (f"{mtl:%d/%m} à " if mtl.date() != heure_madrid(k).date() else "") + f"{mtl:%H:%M}",
            "temps": "avant" if avenir else "apres" if fin_a or "fin" in cles or utc >= k + timedelta(hours=3) else "pendant",
            "avant": avant, "pendant": pendant, "apres": apres}


def conf_etape(nom, sessions, sinon, detail_sinon):
    """État d'une conférence d'après les sessions du direct (conference.json) : seuls ses propres tweets comptent (5 déc. :
    le tweet de Terzic hérité du passage principal affichait « ok » pour une conférence manquée)."""
    from conference import propres
    tweets = [x for s in sessions for x in propres(s)]
    if tweets:
        s = next(s for s in sessions if propres(s))
        return etape("ok", nom, f"{pluriel(len(tweets), 'déclaration')} ({s.get('journal') or '?'}), direct à "
                                f"{heure_madrid(datetime.fromisoformat(s['debut'])):%H:%M}")
    if any(not s.get("fini") for s in sessions):
        return etape("avenir", nom, "direct en cours")
    if sessions and sinon == "rate":  # 12 déc. : un faux départ fini à vide n'est pas un raté tant que la conférence peut venir
        return etape("rate", nom, "direct lancé, aucune déclaration publiée")
    return etape(sinon, nom, detail_sinon if sinon == "avenir" else "pas de direct lancé" if sinon == "rate" else "aucune")


def recap_etape(con, nom, debut, fin, fin_match, sinon):
    """Récapitulatif de conférence en base (direct de Marca ou d'AS, page du club) entre debut et fin, et son envoi sur X."""
    r = lignes(con, "SELECT a.lien, a.journal, t.envoye FROM articles a LEFT JOIN posts t ON t.article_id = a.id"
                    " WHERE (a.lien LIKE '%-directo.html#link-%' OR a.lien LIKE '%#rueda-de-prensa' OR a.lien LIKE '%/ruedas-de-prensa/%')"
                    " AND a.date >= ? AND a.date < ? ORDER BY a.date LIMIT 1", iso(debut), iso(fin))
    if not r:
        return etape(sinon, nom, "Marca après le match, AS avant ; le club en repli" if sinon == "avenir" else "aucun")
    lien, journal, envoye = r[0]
    source = "club" if "/ruedas-de-prensa/" in lien else journal
    if not envoye:
        return etape("avenir", nom, f"{source} : rédigé, pas encore publié")
    quand = datetime.fromisoformat(envoye)
    delai = f", {round((quand - fin_match).total_seconds() / 60)} min après la fin du match" if fin_match else ""
    return etape("ok", nom, f"{source}, publié à {heure_madrid(quand):%H:%M}{delai}")


def agenda(utc, matchs=None, calendrier_club=None):
    """Ce que le système fera seul dans les 48 h : [(heure UTC, quoi)], dans l'ordre. calendrier_club : page du calendrier du
    club (conférences d'avant-match annoncées) ou None si illisible."""
    import apres_match
    from calendrier import conferences, lire_matchs
    try:
        matchs = matchs if matchs is not None else lire_matchs()
    except (OSError, ValueError):
        matchs = []
    fin, evts = utc + timedelta(hours=48), []
    for m in matchs:
        k = datetime.fromisoformat(m["debut"])
        if utc < apres_match.moment(m) and k - timedelta(hours=72) < fin:
            evts += [(k - timedelta(hours=72), f"Liste des convoqués cherchée ({m['match']})"),
                     (k, f"Coup d'envoi et direct : {m['match']}" + ("" if m.get("heure_fixee") else " (heure pas encore fixée)")),
                     (k + timedelta(hours=2, minutes=10), "Conférence d'après-match : direct lancé à la fin du match"),
                     (apres_match.moment_joueurs(m), "Tweets joueurs (brouillons Typefully)"),
                     (apres_match.moment(m), "Analyse d'après-match (brouillon Typefully)")]
    try:
        for h in conferences(calendrier_club, utc) if calendrier_club else []:
            evts += [(h - timedelta(hours=1, minutes=30), "Conférence d'avant-match : direct lancé au plus tard ici (dès qu'un direct écrit de Marca ou d'AS ouvre)"),
                     (h, "Conférence de presse annoncée par le club (heure de l'événement au calendrier)")]
    except (ValueError, KeyError):
        pass
    madrid = heure_madrid(utc)
    lundi = (madrid + timedelta(days=(7 - madrid.weekday()) % 7)).replace(hour=7, minute=0, second=0, microsecond=0)
    evts.append((lundi - (heure_madrid(lundi) - lundi), "Revue des sources du lundi (issue GitHub)"))
    mtl = heure_montreal(utc)
    debut_mois = (mtl.replace(day=1) + timedelta(days=32)).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    evts.append((debut_mois - (heure_montreal(debut_mois) - debut_mois), "Quota Typefully remis à zéro (minuit à Montréal)"))
    return sorted((h, quoi) for h, quoi in evts if utc <= h < fin)


def match_html(c, evts):
    if not c and not evts:
        return ""
    def suite(x):  # ce que l'utilisateur peut faire : action, lien, bouton de commande (issue préremplie)
        lien = f' <a href="{e(x["lien"][1])}" target="_blank" rel="noopener">{e(x["lien"][0])}</a>' if x.get("lien") else ""
        bouton = (f'<a class="bouton" href="{e(x["bouton"][1])}" target="_blank" rel="noopener">{e(x["bouton"][0])}</a>'
                  if x.get("bouton") else "")
        return (f'<small class="action">Ton action : {e(x["action"])}{lien}</small>' if x.get("action") else "") + bouton

    puce = lambda etat: f'<i class="puce" role="img" aria-label="{ETAPES[etat][1]}">{ETAPES[etat][2]}</i>'  # noqa: E731

    def frise(rang, titre, k):
        """Un temps de la frise : passé, en cours (or) ou à venir, avec ce qui est fait ; mène à ses étapes."""
        faits, rates = (sum(x["etat"] == etat for x in c[k]) for etat in ("ok", "rate"))
        ici = [cle for _, cle in TEMPS].index(c["temps"])
        alerte_rates = f" · {pluriel(rates, 'raté')}" if rates else ""
        return (f'<li class="{"passe" if rang < ici else "ici" if rang == ici else ""}"><a href="#t-{k}"{" aria-current=step" if rang == ici else ""}><i></i><b>{titre}</b>'
                f'<small>{faits}/{len(c[k])} faits{alerte_rates}</small></a></li>')

    def temps(titre, k):
        garder = " data-garder" if k == c["temps"] or any(x["etat"] == "rate" for x in c[k]) else ""  # reste ouvert sur téléphone
        etapes = "".join(f'<li class="{ETAPES[x["etat"]][0]}">{puce(x["etat"])}<span><b>{e(x["nom"])}</b>'
                         f'<small>{e(x["detail"])}</small>{suite(x)}</span></li>' for x in c[k])
        return f'<details class="temps replie" id="t-{k}" open{garder}><summary>{titre}</summary><ul>{etapes}</ul></details>'
    carte = ""
    if c:
        equipes_m = " <i>vs</i> ".join(f"<bdi>{e(x)}</bdi>" for x in c["match"].split(" vs "))
        heures = f'<b>{e(c["quand"])}</b> à Madrid · <b>{e(c["montreal"])}</b> à Montréal' if c["debut"] else f'{e(c["quand"].split(" à ")[0])} · heure pas encore fixée'
        rebours = (f'<div class="rebours js-seul" data-debut="{c["debut"]}" role="timer" aria-label="Temps restant avant le coup d\'envoi" hidden>'
                   + "".join(f"<span><b></b><small>{u}</small></span>" for u in ("jours", "heures", "min", "sec")) + "</div>") if c["debut"] and c["temps"] == "avant" else ""
        carte = (f'<section class="heros" id="match"><div class="affiche"><div><p class="sur" id="sur-match">'
                 f'{ {"avant": "Prochain match", "pendant": "Match en cours", "apres": "Dernier match"}[c["temps"]] }</p>'
                 f'<h2>{equipes_m}</h2><p class="heures">{heures}</p></div>{rebours}</div>'
                 f'<ol class="frise">{"".join(frise(r, *x) for r, x in enumerate(TEMPS))}</ol>'
                 f'<div class="temps-liste">{"".join(temps(*x) for x in TEMPS)}</div>'
                 '<p class="legende">' + "".join(f'<span class="{v[0]}">{puce(k)}{v[1]}</span>' for k, v in ETAPES.items()) + "</p></section>")
    jours = lambda h: f"{JOURS[heure_madrid(h).weekday()]} {heure_madrid(h):%d/%m %H:%M}"  # noqa: E731
    ag = (f'<section class="carte" id="agenda"><h2>Agenda <small>48 prochaines heures · heure de Madrid</small></h2><ul class="agenda">'
          + "".join(f"<li><time>{e(jours(h))}</time> {e(quoi)}</li>" for h, quoi in evts) + "</ul></section>") if evts else ""
    return f'<div class="{"match-agenda" if carte and ag else "seul"}">{carte}{ag}</div>'


def pena_regie(con, utc, matchs=None, evenements=None, compteur=None):
    """Carte « Peña » : compteur, signature du jour et des 7 derniers jours, prochain cas d'événement, aperçu.
    Lecture seule, données déjà là (config.json, evenements_pena.json, table pena_signature) : aucun appel.
    La régie est publique : seuls les événements du fichier sont montrés, un événement non confirmé reste invisible."""
    import pena
    if matchs is None:
        from calendrier import lire_matchs
        matchs = lire_matchs()
    evenements = pena.lire_evenements() if evenements is None else evenements
    compteur = CONFIG.get("pena_compteur", {}) if compteur is None else compteur
    jour = heure_montreal(utc).date()
    historique = lignes(con, "SELECT jour, post FROM pena_signature WHERE jour >= ? ORDER BY jour DESC",
                        (jour - timedelta(days=6)).isoformat())
    partie = next((post for j, post in historique if j == jour.isoformat()), None)
    trouve = pena.prochain_match(matchs, utc)
    apercu = ""
    if partie is not None:
        etat, detail = "partie", "Signature partie aujourd'hui sur la Page (plafond du jour atteint)."
    elif trouve:
        match, debut = trouve
        etat = "attente"
        detail = (f"Signature en attente pour {match['match']} : elle paraîtra sur la liste des convoqués "
                  "ou la composition officielle.")
        apercu = pena.texte_signature(match, debut, pena.evenement_pour(match, evenements), compteur)
    else:
        etat, detail = "aucune", "Aucune signature prévue : pas de match à moins de 72 h."
    # prochain rendez-vous du fichier (confirmé ou en ligne) ; absent du fichier = aucun événement, rien à montrer
    rendez_vous = "Aucun événement dans evenements_pena.json : heure de Montréal et invitation seulement."
    futurs, jours = [], None
    for ev in evenements:
        try:
            date_ev = datetime.fromisoformat(str(ev.get("date"))).date()
        except ValueError:
            continue
        if date_ev >= utc.date() and (ev.get("type") == "en_ligne" or (ev.get("type") == "confirme" and ev.get("lieu"))):
            futurs.append((date_ev, ev))
    if futurs:
        date_ev, ev = min(futurs, key=lambda f: f[0])
        jours = (date_ev - jour).days
        quand = "aujourd'hui" if jours <= 0 else "demain" if jours == 1 else f"dans {jours} jours"
        cas = f"au {ev['lieu']}" if ev.get("type") == "confirme" else "en ligne, dans le groupe"
        rendez_vous = f"{ev.get('adversaire', '?')}, le {date_ev:%d/%m/%Y} ({quand}) : {cas}."
    return {"compteur": (f"{compteur.get('fondateurs', '?')} fondateurs engagés, {compteur.get('premium', '?')} Premium, "
                         f"objectif {compteur.get('objectif', '?')} membres") if compteur else "compteur absent de config.json",
            "chiffres": compteur, "jours": jours, "etat": etat, "detail": detail, "lien": f"https://www.facebook.com/{partie}" if partie else "",
            "historique": historique, "rendez_vous": rendez_vous, "apercu": apercu, "groupe": pena.GROUPE}


def pena_html(p):
    if not p:
        return ""
    historique = "".join(f'<span class="jeton">{j[8:10]}/{j[5:7]}</span>' for j, _ in p["historique"]) or "aucune"
    lien = (f' <a href="{e(p["lien"])}" target="_blank" rel="noopener">Voir la publication →</a>' if p["lien"] else "")
    apercu = (f'<details class="apercu-pena" id="d-apercu"><summary>Aperçu de la prochaine signature</summary>'
              f'<p class="apercu">{e(p["apercu"])}</p></details>') if p["apercu"] else ""
    c = p["chiffres"]
    premium = re.fullmatch(r"(\d+)\s*/\s*([1-9]\d*)", str(c.get("premium")))
    anneau = (f'<svg class="anneau" viewBox="0 0 100 100" role="img" aria-label="{premium[1]} Premium sur {premium[2]}"><circle cx="50" cy="50" r="42"/>'
              f'<circle class="part" cx="50" cy="50" r="42" pathLength="{premium[2]}" stroke-dasharray="{premium[1]} {premium[2]}"/>'
              f'<text x="50" y="54">{premium[1]}/{premium[2]}</text><text class="mini" x="50" y="69">Premium</text></svg>') if premium else ""
    chiffres = (f'<div class="pena-chiffres">{anneau}<p><b>{e(str(c.get("fondateurs", "?")))}</b>fondateurs engagés</p>'
                f'<p><b>{e(str(c.get("objectif", "?")))}</b>membres, l\'objectif 2027</p></div>') if c else f'<p class="vide">{e(p["compteur"])}</p>'
    jours = p["jours"]
    j_moins = "" if jours is None else f'<b class="j-moins">{"Aujourd’hui" if jours <= 0 else "Demain" if jours == 1 else f"J−{jours}"}</b> '
    return (f'<section class="carte pena" id="pena"><h2>Peña {q("g-pena", "peña")} '
            f'<small>Objectif 2027 · recrutement sur la Page · <a href="{e(p["groupe"])}" target="_blank" rel="noopener">le groupe →</a></small></h2>'
            f'<div class="pena-corps">{chiffres}<dl>'
            f'<div class="rang"><dt>Prochain rendez-vous</dt><dd>{j_moins}{e(p["rendez_vous"])}</dd></div>'
            f'<div class="rang"><dt>Signature</dt><dd>{e(p["detail"])}{lien}</dd></div>'
            f'<div class="rang"><dt>7 derniers jours</dt><dd>{historique}</dd></div>'
            f'</dl></div>{apercu}</section>')


def courbe(valeurs):
    """Mini-courbe des 14 derniers jours d'une tuile ; le jour en cours, incomplet, est en pointillé."""
    m = max(valeurs) or 1
    points = [f"{k * 100 / (len(valeurs) - 1):.1f},{38 - v / m * 34:.1f}" for k, v in enumerate(valeurs)]
    return (f'<svg class="courbe" viewBox="0 0 100 40" preserveAspectRatio="none" role="img" aria-label="14 derniers jours : {", ".join(map(str, valeurs))}">'
            f'<polygon points="0,40 {" ".join(points[:-1])} {points[-2].split(",")[0]},40"/><polyline points="{" ".join(points[:-1])}"/>'
            f'<polyline class="jour" points="{" ".join(points[-2:])}"/></svg>')


def jauge(nom, pct, projection):
    """Barre d'un quota : plein = consommé, hachuré = projection de fin de mois ; orange dès 80 %, comme les alertes."""
    suite = f" · fin de mois ~{projection} %" if projection is not None else ""
    chaud = " chaud" if max(pct, projection or 0) >= 80 else ""
    return (f'<div class="jauge{chaud}"><p><span>{e(nom)}</span><span><b>{pct} %</b>{suite}</span></p>'
            f'<div style="--p:{min(pct, 100)}%;--q:{min(max(projection or 0, pct), 100)}%"></div></div>')


def ecart(evolution):
    """Pastille d'une évolution (« +12% ») : verte en hausse, rouge en baisse, neutre sinon."""
    sens = 0 if not re.search("[1-9]", evolution) else -1 if evolution[0] in "-−" else 1 if evolution[0] == "+" else 0
    return f'<span class="repere {("r-evolution", "r-hausse", "r-baisse")[sens]}">{("", "▲ ", "▼ ")[sens]}{e(evolution)}</span>' if evolution else ""


def bilan_html(b):
    if not b:
        return ""
    def volet(titre, v, absent, periode_top):
        if not v["lignes"]:
            return f'<h3>{titre}</h3><p class="vide">{e(v["note"] or absent)}</p>'
        rangs = "".join(f'<div class="mesure"><dt>{e(nom)}</dt><dd><b>{e(semaine)}</b>'
                        + (f'{ecart(evolution)}<small>semaine d\'avant : {e(avant)}</small>' if avant else "") + "</dd></div>"
                        for nom, semaine, avant, evolution in v["lignes"])
        # le bilan X n'a pas d'abonnés : en ligne à part, les deux volets gardent les trois mêmes cases
        abonnes = f'<div class="rang"><dt>Abonnés</dt><dd>{e(v["abonnes"])}</dd></div>' if v["abonnes"] else ""
        medianes = (f'<div class="rang"><dt>Médianes par post</dt><dd>{e(v["medianes"][0])} vues, '
                    f'{e(v["medianes"][1])} interactions</dd></div>') if v["medianes"] else ""
        top = (f'<div class="rang"><dt>Post le plus vu ({periode_top})</dt><dd>{e(v["top"][2])} : '
               f'<a href="{e(v["top"][1])}" target="_blank" rel="noopener">{e(v["top"][0])}</a></dd></div>') if v["top"] else ""
        return f'<h3>{titre}</h3><dl class="mesures">{rangs}</dl><dl>{abonnes}{medianes}{top}</dl>'
    tendance = ""
    for nom, idx in (("Vues X, 4 derniers bilans", 1), ("Vues Facebook, 4 derniers bilans", 2)):
        points = [(t[0], t[idx]) for t in b["tendance"] if t[idx] is not None]
        if len(points) >= 2:
            (j0, avant), (j1, dernier) = points[-2:]
            pastille = ecart(f"{(dernier - avant) / avant * 100:+.0f} %") if avant else ""
            tendance += (f"<div><h3>{nom} {pastille}</h3>"
                         + colonnes([t[0] for t in b["tendance"]], {"Vues": [t[idx] for t in b["tendance"]]}, 1,
                                    f"{milliers(dernier)} vues la semaine arrêtée au {j1}, {milliers(avant)} celle arrêtée au {j0}.", "Aucune vue relevée.", idx + 1) + "</div>")
    if tendance:
        tendance = f'<div class="tendances">{tendance}</div>'
    if not tendance:
        tendance = '<p class="vide">Tendance sur 4 bilans : elle se remplira lundi après lundi.</p>'
    date = b["date"][8:10] + "/" + b["date"][5:7] + "/" + b["date"][:4]
    return (f'<section class="carte" id="bilan"><h2>Bilan de la semaine {q("g-bilan", "bilan")} '
            f'<small>du {date} · <a href="{e(b["url"])}" target="_blank" rel="noopener">issue n° {b["numero"]} →</a></small></h2>'
            + volet("X", b["x"], "Pas encore de bilan X dans l'issue du lundi : premier essai au prochain bilan.", "28 jours")
            + volet("Facebook", b["facebook"], "Donnée indisponible dans l'issue du lundi, voir l'issue.", "semaine")
            + tendance
            + '<p class="vide">Décisions sur 4 semaines, pas une ; le détail et les classements sont dans l\'issue.</p></section>')


def onglet(lien, nom, trace, attributs="", badge=""):
    return f'<a href="{lien}"{attributs}><svg viewBox="0 0 24 24" aria-hidden="true"><path d="{trace}"/></svg><span>{nom}</span>{badge}</a>'


def tete(titre, nav, aide_nav, css="", meta=""):
    """Début commun à la régie et aux pages publiques : <head>, bandeau, onglets et bouton clair / sombre."""
    return f"""<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
{meta}<meta name="robots" content="noindex"><title>{titre}</title>
<link rel="icon" href="data:image/svg+xml,<svg xmlns=%22http://www.w3.org/2000/svg%22 viewBox=%220 0 100 100%22><text y=%22.9em%22 font-size=%2290%22>⚽</text></svg>">
<style>{CSS}{css}</style><script>{JS_TETE}</script></head><body>
<header class="haut"><div class="haut-in"><h1>{titre} <bdi>المدريديستا علاء</bdi></h1>
<nav class="nav" aria-label="{aide_nav}">{nav}</nav>
<button type="button" id="theme" class="js-seul" aria-label="Changer de thème : clair ou sombre" title="Clair / sombre"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8.5"/><path class="plein" d="M12 3.5a8.5 8.5 0 0 1 0 17z"/></svg></button></div></header>"""


ETAT_PAGES = "25 décembre 2026"  # à changer en relisant gabarits/projet.html et gabarits/architecture.html
PAGES = [("index.html", "Régie", "M4 19a8 8 0 1 1 16 0M12 19l4-6"), ("projet.html", "Le projet", "M5 4h10l4 4v12H5zM9 12h6M9 16h6"),
         ("architecture.html", "Architecture", "M9 3h6v5H9zM3 16h6v5H3zM15 16h6v5h-6zM12 8v4M6 16v-4h12v4")]


def page_publique(fichier):
    """« Le projet » ou « Architecture » : gabarit du dépôt, avec quotas, plafonds et compteurs relus dans config.json."""
    from pena import GROUPE
    compteur, plafonds = CONFIG.get("pena_compteur", {}), CONFIG["plafond_opinions"]
    contenu = Template((GABARITS / fichier).read_text(encoding="utf-8")).substitute(
        etat=ETAT_PAGES, gh=GH, groupe=GROUPE, flux=len(CONFIG["flux"]), reserve=CONFIG["typefully_reserve"], buffer_reserve=CONFIG["buffer_reserve"],
        bright=milliers(CONFIG["brightdata_quota_mois"]), ecart=CONFIG["ecart_opinions_minutes"], pause=CONFIG["fenetre_avant_match_heures"],
        plafond_semaine=plafonds["WEEK_MODE"], plafond_avant=plafonds["PRE_MATCH_24H"], plafond_apres=plafonds["POST_MATCH_24H"],
        **{k: e(str(compteur.get(k, "?"))) for k in ("fondateurs", "premium", "objectif")})
    nav = "".join(onglet(f, nom, trace, ' aria-current="page"' if f == fichier else "") for f, nom, trace in PAGES)
    titre = next(nom for f, nom, _ in PAGES if f == fichier)
    autre = next((f, nom) for f, nom, _ in PAGES[1:] if f != fichier)
    return f"""{tete(titre, nav, "Pages du projet", (GABARITS / "pages.css").read_text(encoding="utf-8"))}
<main>
{contenu}</main>
<footer><p class="raccourcis"><a href="index.html">← Retour à la régie</a><a href="{autre[0]}">{autre[1]} →</a></p>
État au {ETAT_PAGES} · quotas, plafonds et compteurs relus dans <code>config.json</code> à chaque passage</footer>
<script>{JS_THEME}</script></body></html>"""


def page(d):
    agents = d["agents"]
    eq = equipes(d.get("rythme"))
    par_equipe = {k: [a for a in agents if a["equipe"] == k] for k in eq}
    niveaux = [a["niveau"] for a in d["alertes"]]
    if "panne" in niveaux:
        humeur = ("bloque", f"Panne en cours · {pluriel(len(niveaux), 'point')} à traiter")
    elif niveaux:
        humeur = ("attente", f"Ça tourne · {pluriel(len(niveaux), 'point')} à regarder")
    else:
        humeur = ("ok", "Tout tourne")

    def tuile(k):
        aide = q(k["aide"], k["nom"]) if k["aide"] else ""
        rep = f'<span class="repere r-{k["repere"]}">{"normal" if k["repere"] == "normal" else "à surveiller"}</span>' if k["repere"] else ""
        gros = re.match(r"\d+", k["valeur"])  # le chiffre en grand, le reste (« /1000 », « % sur 5 h ») en petit
        valeur = f'<strong>{gros[0]}<small>{e(k["valeur"][gros.end():])}</small></strong>' if gros else f'<strong class="muet">{e(k["valeur"])}</strong>'
        ev = k.get("evolution")
        evolution = "" if ev is None else f'<span class="repere r-evolution">{f"{'▲' if ev > 0 else '▼'} {ev:+d} sur hier" if ev else "= comme hier"}</span>'
        serie = [sum(v) for v in zip(*(d["graphes"]["par_jour"][s] for s in k.get("series", ())))]
        return (f'<div class="kpi"><span class="kpi-nom">{e(k["nom"])} {aide}</span>{valeur}<span class="reperes">{evolution}{rep}</span>'
                f'{courbe(serie) if serie else ""}{"".join(jauge(*x) for x in k.get("jauges", ()))}{f'<span class="delta">{e(k["detail"])}</span>' if k.get("detail") else ""}<span class="delta">{e(k["comparaison"])}</span></div>')

    def tuiles(*cles):
        return f'<div class="kpis">{"".join(tuile(k) for k in kpi if k["cle"] in cles)}</div>'

    fiche_sante = next(a for a in agents if a["id"] == "sante")
    rangs_sante = dict(fiche_sante["rangs"])
    lu = not rangs_sante["Contrôles"].startswith("donnée")
    kpi = d["kpi"] + [{"nom": "Contrôles du lundi", "valeur": rangs_sante["Contrôles"] if lu else "donnée indisponible",
                       "comparaison": f"dernier rapport : {rangs_sante['Dernier rapport']} · prochain : {rangs_sante['Prochain']}",
                       "repere": ("surveiller" if fiche_sante["blocages"] else "normal") if lu else None, "aide": None, "cle": "controles"}]

    noeud = lambda a: (f'<a class="noeud e-{a["etat"]}" href="#{a["id"]}" title="{e(a["role"])}"><span class="em">{a["emoji"]}</span>'  # noqa: E731
                       f'<span>{e(a["nom"])}</span><i class="point" aria-label="{ETATS[a["etat"]]}"></i></a>')
    organi = "".join(f'<div class="branche"><div class="equipe-titre"><b>{t}</b><small>{e(s)}</small></div>'
                     f'<div class="noeuds">{"".join(noeud(a) for a in par_equipe[k])}</div></div>' for k, (t, s) in eq.items())

    def fiche(a):
        rangs = "".join(f'<div class="rang"><dt>{e(l)}</dt><dd>{e(t)}</dd></div>' for l, t in a["rangs"])
        bloc = "".join(f"<li>{e(b)}</li>" for b in a["blocages"]) or "<li class=rien>Aucun</li>"
        marche = f'<p class="marche"><b>Que faire :</b> {e(a["marche"])}</p>' if a["marche"] else ""
        lien = ""
        if a["lien"]:
            externe = "" if a["lien"][1].startswith("#") else ' target="_blank" rel="noopener"'
            lien = f'<a class="lire" href="{e(a["lien"][1])}"{externe}>{e(a["lien"][0])} →</a>'
        return (f'<article class="fiche e-{a["etat"]}" id="{a["id"]}"><header><span class="em">{a["emoji"]}</span><div><h3>{e(a["nom"])}</h3>'
                f'<p>{e(a["role"])}</p></div><span class="pastille">{ETATS[a["etat"]]}</span></header><dl>{rangs}</dl>'
                f'<div class="blocages"><span>Blocages</span><ul>{bloc}</ul></div>{marche}{lien}</article>')
    daily = "".join(f'<section class="equipe"><h2>{t} <small>{e(s)}</small></h2><div class="fiches">{"".join(fiche(a) for a in par_equipe[k])}</div></section>'
                    for k, (t, s) in eq.items())
    liens_wf = ", ".join(f'<a href="{GH}/actions/workflows/{f}" target="_blank" rel="noopener">{e(n)}</a>' for f, n in PUBLIENT)
    glossaire = "".join(f'<div id="{i}"><dt>{e(t)}</dt><dd>{e(x)}</dd></div>' for i, t, x in GLOSSAIRE)
    commandes = " · ".join(f'<a href="#g-{c}">/{c}</a>' for c in ("sujets", "moderation", "angles", "script"))
    n = len(niveaux)
    badge = (f'<b class="badge{" b-panne" if "panne" in niveaux else ""}" id="badge" data-n="{n}"{"" if n else " hidden"}>{n}'
             f'<span class="lu"> alerte{"s" if n > 1 else ""} en cours</span></b>')
    nav = "".join(onglet(f"#{z}", nom, trace, badge=badge if z == "maintenant" else "") for z, nom, trace in ZONES)
    actualiser = '<noscript><meta http-equiv="refresh" content="300"></noscript>'
    return f"""{tete("Régie", nav, "Zones de la régie", meta=actualiser)}
<main>
<section class="zone" id="maintenant"><h2 class="zone-titre">Maintenant</h2>
<div class="etat-global e-{humeur[0]}" id="bandeau" data-genere="{d['genere']}" role="status">
<p class="humeur"><i class="point"></i><a href="#traiter" id="humeur">{e(humeur[1])}</a></p>
{phase_html(d.get("phase"), d.get("conference"))}
<p class="horaires">Dernier passage {q('g-passage', 'passage')} : <b>{e(d['dernier_txt'])}</b> <span data-age="{d['dernier_passage'] or ''}"></span> ·
page mise à jour : <b>{e(d['genere_txt'])}</b> <span data-age="{d['genere']}"></span> <small>heure de Madrid</small></p>
<noscript><p class="horaires">Sans JavaScript, la page ne calcule pas son ancienneté : si la mise à jour a plus de 30 min, le pipeline s'est peut-être arrêté.</p></noscript></div>
{zone_alertes(d["alertes"], d.get("indispo", []))}
{match_html(d.get("match"), d.get("agenda", []))}
{a_faire(d.get("revues", []))}
{pena_html(d.get("pena"))}
</section>
<section class="zone" id="chiffres"><h2 class="zone-titre">Chiffres</h2>
{tuiles("articles", "posts", "facebook")}
<p class="note-kpi">Chiffres d'aujourd'hui depuis minuit (heure de Madrid), comparés à hier à la même heure et à l'habituel (médiane des 7 jours précédents à la même heure).
« À surveiller » : moins de la moitié de l'habituel.</p>
{bilan_html(d.get("bilan"))}
{graphiques(d["graphes"])}
<details class="replie" id="d-contenu" open><summary>Contenu publié <small>par type, écarté, sélection</small></summary>
{contenu_html(d.get("contenu"))}
</details>
<details class="replie" id="d-opinions" open><summary>Opinions, tweets bloqués et mémoire</summary>
{ecartees_html(d.get("ecartees", []), d.get("publiees", []), d.get("plafond"))}
{bloques_html(d.get("bloques", []))}
{rangement_html(d.get("rangement"))}
</details>
</section>
<section class="zone" id="systeme"><h2 class="zone-titre">Système</h2>
<p class="raccourcis"><a href="#probleme">En cas de problème</a><a href="#glossaire">Aide et glossaire</a><a href="projet.html">Le projet →</a><a href="architecture.html">Architecture →</a></p>
<h2 id="etat-sante">Santé <small>passages du jour, contrôles du lundi</small></h2>
{tuiles("passages", "controles")}
<h2 id="quotas">Quotas <small>à surveiller dès que la projection atteint 80 %</small></h2>
{tuiles("quota", "bright", "buffer", "quota_claude", "claude")}
<details class="replie" id="d-equipe" open><summary>Organigramme et daily de l'équipe</summary>
<section class="carte"><h2>Organigramme</h2><div class="organi"><div class="chef">👤 <b>Toi</b><small>rédacteur en chef · tu décides et tu publies</small></div>
<div class="branches">{organi}</div></div>
<p class="legende">{"".join(f'<span class="e-{k}"><i class="point"></i>{v}</span>' for k, v in ETATS.items())}</p></section>
<h2 class="titre-daily">Daily de l'équipe <small>hier · aujourd'hui · blocages</small></h2>
{daily}
</details>
<details class="replie" id="d-probleme" open><summary>En cas de problème</summary>
{PROBLEME.format(liens=liens_wf, gh=GH, qa=q('g-actions', 'GitHub Actions'))}
</details>
<details class="replie" id="aide-replie" open><summary>Aide et glossaire</summary>
<section class="carte" id="glossaire"><h2>Aide</h2><p class="aide">Commandes : {commandes} · <a href="#g-appliquer">/appliquer</a></p><dl class="glossaire">{glossaire}</dl></section>
</details>
</section>
</main>
<footer>Généré par <code>statut.py</code> après chaque passage · données : base <code>articles.sql</code>, GitHub Actions, issue du lundi et API Typefully (Buffer lu par le passage principal) · sans appel à Claude</footer>
<script>{JS}</script></body></html>"""


# zones de la page : (ancre, nom, tracé de l'icône)
ZONES = [("maintenant", "Maintenant", "M13 2 4 14h7l-1 8 9-12h-7z"), ("chiffres", "Chiffres", "M5 20v-7M12 20V4M19 20v-11"),
         ("systeme", "Système", "M4 7h9M19 7h1M4 17h1M11 17h9M16 4v6M8 14v6")]

CSS = """
:root{color-scheme:light dark;--fond:light-dark(#f4f6fa,#0a0f1e);--carte:light-dark(#fff,#121a31);--texte:light-dark(#0f1b3d,#eef1f9);
--doux:light-dark(#56617f,#a7b2cf);--bord:light-dark(#e4e8f1,#27325a);--or:light-dark(#86660c,#e3c062);--bleu:light-dark(#2456c4,#8db0ff);
--vert:light-dark(#116631,#4ade80);--ambre:light-dark(#974405,#fbbf24);--jaune:light-dark(#7f5200,#facc15);--rouge:light-dark(#c81e1e,#f98080);
--gris:light-dark(#5b6782,#8593b3);--ciel:light-dark(#0369a1,#38bdf8);--s1:light-dark(#b58200,#c0922a);--s2:light-dark(#2456c4,#4f83ea);--s3:light-dark(#c2477f,#d0608f);
--nuit:#0b1738;--dore:#e3c062;--ombre:0 1px 2px light-dark(rgba(15,27,61,.05),transparent),0 10px 30px light-dark(rgba(15,27,61,.06),transparent)}
:root[data-theme="light"]{color-scheme:light}:root[data-theme="dark"]{color-scheme:dark}
*{box-sizing:border-box}html{scroll-behavior:smooth;scroll-padding-top:84px;-webkit-text-size-adjust:100%}
body{margin:0;overflow-x:clip;background:var(--fond);color:var(--texte);font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
a{color:var(--bleu)}:focus-visible{outline:3px solid var(--bleu);outline-offset:2px;border-radius:6px}
.lu{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
h1,h2,h3{margin:0;line-height:1.25}h2{font-size:18px;letter-spacing:-.01em}h2 small,.equipe-titre small{color:var(--doux);font-weight:400;font-size:13px;letter-spacing:0;margin-inline-start:6px}
.haut{position:sticky;top:0;z-index:20;background:var(--nuit);color:#fff;border-bottom:3px solid #c9a227}
.haut :focus-visible{outline-color:var(--dore)}
.haut-in{max-width:1200px;margin:0 auto;padding:10px 16px;display:flex;align-items:center;gap:20px}
.haut h1{font-size:24px;font-weight:800;letter-spacing:-.02em;flex:1;min-width:0}.haut h1 bdi{font-size:15px;font-weight:500;letter-spacing:0;color:var(--dore);margin-inline-start:8px}
.nav{display:flex;gap:4px}.nav a{position:relative;display:flex;align-items:center;gap:8px;min-height:44px;padding:0 16px;border-radius:12px;color:#c9d2ea;font-weight:600;text-decoration:none}
.nav a:hover{color:#fff;background:rgba(255,255,255,.08)}.nav a[aria-current]{color:var(--nuit);background:#fff}
.haut svg{width:20px;height:20px;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}.haut svg .plein{fill:currentColor}
.badge{min-width:20px;height:20px;padding:0 6px;border-radius:999px;background:var(--dore);color:var(--nuit);font-size:12px;line-height:20px;text-align:center;font-variant-numeric:tabular-nums}
.badge.b-panne{background:#c81e1e;color:#fff}.badge[hidden]{display:none}
#theme{width:44px;height:44px;display:grid;place-items:center;border:0;border-radius:12px;background:none;color:#fff;cursor:pointer}#theme:hover{background:rgba(255,255,255,.08)}
html:not([data-zone]) .js-seul{display:none!important}
html[data-zone] .zone-titre{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
.zone-titre{font-size:26px;font-weight:800}
html[data-zone=maintenant] .zone:not(#maintenant),html[data-zone=chiffres] .zone:not(#chiffres),html[data-zone=systeme] .zone:not(#systeme){display:none}
main{max-width:1200px;margin:0 auto;padding:24px 16px 40px;display:grid;grid-template-columns:minmax(0,1fr);gap:40px}
.zone{display:grid;grid-template-columns:minmax(0,1fr);gap:22px;position:relative;min-width:0}
.etat-global{display:flex;flex-wrap:wrap;align-items:center;gap:8px 18px}.etat-global p{margin:0}
.humeur{display:flex;align-items:center;gap:12px;font-weight:800;font-size:26px;letter-spacing:-.02em}.humeur .point{width:14px;height:14px}
.humeur a{color:inherit;text-decoration:none}.humeur a:hover{text-decoration:underline}.horaires{font-size:13px;color:var(--doux);flex-basis:100%}
.phase{font-size:13px;padding:5px 12px;border-radius:999px;background:var(--carte);box-shadow:var(--ombre)}
.ph-live_match,.ph-pre_match_24h,.ph-post_match_24h{color:#fff}.ph-live_match{background:#b32d20}.ph-pre_match_24h{background:#7d5110}.ph-post_match_24h{background:#28643f}
.phase .q{color:inherit}.ph-conf{padding:1px 8px;border-radius:999px;background:#5b3a8c;color:#fff}
.carte,.fiche,.kpi{background:var(--carte);border-radius:18px;box-shadow:var(--ombre)}.carte{padding:22px;min-width:0}
.carte h3{font-size:15px;margin:18px 0 6px}
.raccourcis{display:flex;flex-wrap:wrap;gap:8px;margin:0}.raccourcis a{display:inline-flex;align-items:center;min-height:40px;padding:0 14px;border-radius:999px;background:var(--carte);box-shadow:var(--ombre);font-size:14px;font-weight:600;text-decoration:none}
.q{position:relative;display:inline-grid;place-items:center;width:20px;height:20px;border-radius:50%;border:1px solid currentColor;font-size:12px;font-weight:700;letter-spacing:0;
text-decoration:none;color:var(--bleu);vertical-align:middle;line-height:1}.q::after{content:"";position:absolute;inset:-11px}
summary,.alerte a,.lire{min-height:40px}
.alertes{list-style:none;margin:12px 0 0;padding:0;display:grid;gap:10px}
.alerte{display:grid;grid-template-columns:110px 1fr;gap:12px;padding:14px 16px;border-radius:14px;background:color-mix(in srgb,var(--c) 7%,var(--fond))}
.alerte[hidden]{display:none}.alerte p{margin:3px 0 0;color:var(--doux);font-size:14px}.alerte .action{color:var(--texte)}
.alerte a{display:inline-flex;align-items:center;font-weight:600;font-size:14px}
.niveau{font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:.03em;color:var(--c)}
.n-panne{--c:var(--rouge)}.n-important{--c:var(--ambre)}.n-surveiller{--c:var(--jaune)}.n-decision{--c:var(--bleu)}
.calme{margin:10px 0 0;padding:14px;border-radius:10px;background:color-mix(in srgb,var(--vert) 12%,transparent);font-size:15px}
.indispo{margin-top:12px;font-size:14px;color:var(--doux)}.indispo summary{cursor:pointer;padding:9px 0}.indispo ul{margin:6px 0 0;padding-inline-start:20px}
.match-agenda{display:grid;grid-template-columns:minmax(0,3fr) minmax(0,1fr);gap:22px}
.heros{background:radial-gradient(120% 90% at 100% 0,#1d3a80,transparent 60%),var(--nuit);color:#fff;border-radius:22px;padding:28px;min-width:0;box-shadow:var(--ombre)}
.heros :focus-visible{outline-color:var(--dore)}.heros a{color:var(--dore)}
.affiche{display:flex;flex-wrap:wrap;gap:20px;justify-content:space-between;align-items:center}.affiche p{margin:0}
.sur{color:var(--dore);font-size:13px;font-weight:700}.heros h2{font-size:34px;font-weight:800;letter-spacing:-.03em;margin:4px 0 6px;text-wrap:balance}.heros h2 i{font-style:normal;font-size:.55em;font-weight:600;color:var(--dore);letter-spacing:0}
.heures{color:#c9d2ea}.heures b{color:#fff}
.rebours{display:flex;gap:8px}.rebours[hidden]{display:none}.rebours span{display:grid;justify-items:center;width:70px;padding:10px 0 8px;border-radius:14px;background:rgba(255,255,255,.09)}
.rebours b{font-size:32px;font-weight:800;line-height:1.1;letter-spacing:-.02em;font-variant-numeric:tabular-nums}.rebours small{font-size:12px;color:#c9d2ea}
.frise{list-style:none;margin:28px 0 0;padding:0;display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:0 18px}
.frise a{position:relative;display:grid;padding-top:24px;min-height:40px;color:#c9d2ea;text-decoration:none}.frise i{position:absolute;top:2px;left:0;width:16px;height:16px;border-radius:50%;border:2px solid #6277b3;background:var(--nuit)}
.frise a::before{content:"";position:absolute;top:9px;left:0;right:-18px;height:2px;background:#33457e}.frise li:last-child a::before{right:0}
.frise .passe a::before{background:var(--dore)}.frise .passe i{border-color:var(--dore)}.frise .ici i{background:var(--dore);border-color:var(--dore);box-shadow:0 0 0 5px rgba(227,192,98,.25)}
.frise b{font-size:16px;color:#fff}.frise .ici b{color:var(--dore)}.frise small{font-size:13px}
.temps-liste{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:18px;margin-top:12px;align-items:start}
.temps ul{list-style:none;margin:0!important;padding:0;display:grid;gap:8px}.temps li{display:flex;gap:10px;align-items:flex-start;padding:9px 12px;border-radius:14px;background:rgba(255,255,255,.07)}
.temps li.e-bloque{background:rgba(249,128,128,.16)}.temps li span{display:grid;min-width:0;font-size:14px;line-height:1.35}.temps li small{color:#c9d2ea;font-size:13px;overflow-wrap:anywhere}.temps small.action{color:#fff;margin-top:4px}
.puce{flex:none;display:grid;place-items:center;width:18px;height:18px;border-radius:50%;border:2px solid var(--c);background:var(--c);color:var(--nuit);font:800 12px/1 system-ui,sans-serif}
.heros .e-ok{--c:#4ade80}.heros .e-demande{--c:#8db0ff}.heros .e-demande .puce{background:none}.heros .e-bloque{--c:#f98080}.heros .e-repos{--c:#8593b3}.heros .legende{color:#c9d2ea;justify-content:flex-start}
.heros .bouton{justify-self:start;background:var(--dore);color:var(--nuit)}
.agenda{list-style:none;margin:0;padding:0}.agenda li{padding:10px 0;border-top:1px solid var(--bord);font-size:14px}.agenda li:first-child{border:0}
.agenda time{display:block;font-weight:600;font-size:13px;color:var(--doux)}
@media (max-width:1000px){.match-agenda{grid-template-columns:minmax(0,1fr)}}
.pena-corps{display:grid;grid-template-columns:auto minmax(0,1fr);gap:16px 44px;align-items:center;margin-top:14px}.pena-corps dl{margin:0;gap:12px}
.pena-chiffres{display:flex;align-items:center;gap:26px}.pena-chiffres p{margin:0;max-width:110px;color:var(--doux);font-size:13px;line-height:1.35}.pena-chiffres p b{display:block;font-size:38px;font-weight:800;letter-spacing:-.03em;line-height:1.1;color:var(--texte)}
.anneau{width:128px;height:128px;flex:none}.anneau circle{fill:none;stroke:var(--bord);stroke-width:10}.anneau .part{stroke:light-dark(#c9a227,#e3c062);transform:rotate(-90deg);transform-origin:center}
.anneau text{text-anchor:middle;font-size:23px;font-weight:800;fill:var(--texte)}.anneau .mini{font-size:10.5px;font-weight:600;fill:var(--doux)}
.jeton,.j-moins{display:inline-block;padding:1px 10px;border-radius:999px;font-size:13px;font-weight:700}.jeton{background:var(--fond);margin-inline-end:6px}.j-moins{background:var(--nuit);color:var(--dore)}
details.replie{margin:0;min-width:0}details.replie>:not(summary){margin:0 0 22px}details.replie>:not(summary):last-child{margin-bottom:0}
details.replie>summary{cursor:pointer;list-style:none;font-weight:700;font-size:18px;padding:12px 4px}
details.replie>summary::-webkit-details-marker{display:none}details.replie>summary::before{content:"▸ ";color:var(--doux)}
details.replie[open]>summary::before{content:"▾ "}details.replie>summary small{font-weight:400;color:var(--doux);font-size:13px}
@media (min-width:641px){details.replie>summary{display:none}}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(210px,100%),1fr));gap:16px}
.kpi{padding:18px 20px;display:flex;flex-direction:column;gap:6px;min-width:0}.kpi-nom{color:var(--doux);font-size:14px;font-weight:600}
.kpi strong{font-size:38px;font-weight:800;letter-spacing:-.03em;line-height:1.05;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}.kpi strong small{font-size:17px;font-weight:600;letter-spacing:0;color:var(--doux)}.kpi strong.muet{font-size:18px;letter-spacing:0;color:var(--doux)}.delta{font-size:12px;color:var(--doux)}
.repere{align-self:flex-start;font-size:12px;font-weight:700;padding:1px 8px;border-radius:999px}
.r-normal{color:var(--vert);background:color-mix(in srgb,var(--vert) 14%,transparent)}
.r-surveiller{color:var(--ambre);background:color-mix(in srgb,var(--ambre) 16%,transparent)}
.reperes{display:flex;flex-wrap:wrap;gap:6px}.r-evolution{color:var(--texte);background:var(--fond)}
.courbe{width:100%;height:44px;margin-top:4px;overflow:visible}.courbe polyline{fill:none;stroke:#c9a227;stroke-width:2;vector-effect:non-scaling-stroke;stroke-linejoin:round}.courbe .jour{stroke-dasharray:3 4}.courbe polygon{fill:#c9a227;opacity:.13}
.jauge{--c:var(--bleu);margin-top:4px}.jauge.chaud{--c:light-dark(#d9680c,#fb923c)}.jauge p{display:flex;flex-wrap:wrap;justify-content:space-between;gap:0 8px;margin:0 0 4px;font-size:12px;color:var(--doux)}.jauge p b{color:var(--texte)}
.jauge>div{height:12px;border-radius:999px;background:linear-gradient(var(--c),var(--c)) 0/var(--p) 100% no-repeat,repeating-linear-gradient(-45deg,var(--c) 0 2px,transparent 2px 6px) 0/var(--q) 100% no-repeat,var(--fond);box-shadow:inset 0 0 0 1px var(--bord)}
.note-kpi{margin:-10px 0 0;color:var(--doux);font-size:13px}
.point{display:inline-block;width:10px;height:10px;border-radius:50%;background:var(--c,var(--gris));flex:none}
.e-ok{--c:var(--vert)}.e-attente{--c:var(--ambre)}.e-bloque{--c:var(--rouge)}.e-repos{--c:var(--gris)}.e-demande{--c:var(--ciel)}
.e-ok .point,.e-bloque .point{box-shadow:0 0 0 0 var(--c);animation:pouls 2s infinite}
@keyframes pouls{70%{box-shadow:0 0 0 7px transparent}100%{box-shadow:0 0 0 0 transparent}}
@media (prefers-reduced-motion:reduce){.point{animation:none!important}.pile i,.noeud{transition:none}html{scroll-behavior:auto}}
.organi{display:flex;flex-direction:column;align-items:center;margin-top:14px}
.chef{background:linear-gradient(135deg,#c9a227,#e6c35c);color:#14213d;padding:10px 20px;border-radius:12px;text-align:center;font-size:16px}
.chef small{display:block;font-size:12px;opacity:.8}
.branches{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px;width:100%;margin-top:28px;position:relative}
.branches::before{content:"";position:absolute;top:-14px;left:16.66%;right:16.66%;border-top:2px solid var(--bord)}
.organi>.chef{position:relative}.organi>.chef::after{content:"";position:absolute;left:50%;top:100%;height:14px;border-left:2px solid var(--bord)}
.branche{position:relative;border:1px solid var(--bord);border-radius:14px;padding:12px}
.branche::before{content:"";position:absolute;left:50%;top:-15px;height:14px;border-left:2px solid var(--bord)}
.equipe-titre{text-align:center;margin-bottom:10px}.equipe-titre small{display:block;margin:0}
.noeuds{display:grid;gap:6px}
.noeud{display:flex;align-items:center;gap:8px;min-height:40px;padding:7px 10px;border-radius:10px;background:var(--fond);color:inherit;text-decoration:none;
border-inline-start:3px solid var(--c);transition:transform .15s}.noeud:hover,.noeud:focus-visible{transform:translateX(3px)}
.noeud span:nth-child(2){flex:1}.em{font-size:18px;width:24px;text-align:center}
.legende{display:flex;flex-wrap:wrap;gap:14px;justify-content:center;color:var(--doux);font-size:13px;margin:14px 0 0}
.legende span{display:flex;align-items:center;gap:6px}
.graphes{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:20px}
.chiffres-op{display:flex;flex-wrap:wrap;gap:6px 22px;margin:6px 0 4px;font-size:15px}.chiffres-op b{font-size:22px;margin-right:4px}.nowrap{white-space:nowrap}
.resume{margin:6px 0 8px;color:var(--doux);font-size:14px}.vide{color:var(--doux);font-size:14px;margin:10px 0 0}
.legende-g{display:flex;flex-wrap:wrap;gap:8px;font-size:13px;color:var(--doux)}.legende-g[hidden]{display:none}.legende-g span{display:flex;align-items:center;gap:5px;padding-right:6px}
.legende-g button{display:flex;align-items:center;gap:7px;min-height:40px;padding:0 14px;border:1px solid var(--bord);border-radius:999px;background:var(--fond);color:var(--texte);font:inherit;font-weight:600;cursor:pointer}
.legende-g button[aria-pressed=false]{background:none;color:var(--doux);text-decoration:line-through}.legende-g button[aria-pressed=false] i{opacity:.3}
.legende-g i{width:10px;height:10px;border-radius:3px;display:inline-block}
.s1{background:var(--s1)}.s2{background:var(--s2)}.s3{background:var(--s3)}.s1b{background:color-mix(in srgb,var(--s1) 42%,var(--carte))}.s2b{background:light-dark(#0f8a7e,#2fb9a8)}
.graphe{position:relative}.colonnes{position:relative;display:flex;gap:2px;height:210px;touch-action:pan-y;margin-top:10px;padding-top:16px;border-bottom:1px solid var(--bord)}
.colonnes .max{position:absolute;top:-4px;left:0;font-size:11px;color:var(--doux)}
.col{flex:1;display:flex;flex-direction:column;min-width:0}
.pile{flex:1;display:flex;align-items:flex-end;gap:1px}.pile i{flex:1;min-height:0;border-radius:3px 3px 0 0;transition:height .25s}.pile i[hidden]{display:none}.col.vise{background:color-mix(in srgb,var(--texte) 9%,transparent);border-radius:6px 6px 0 0}
.tas{flex:1;height:100%;display:flex;flex-direction:column-reverse}.pile .tas i{flex:none}.pile .tas .futur{flex:1;height:auto}
.tas i:has(+i:not([hidden])){border-radius:0}.tas:not(:has(i:not([hidden]))){display:none}
.pile i.futur{height:100%;background:repeating-linear-gradient(-45deg,transparent 0 3px,var(--bord) 3px 4px);opacity:.5}
.colonnes.peu{gap:14px;height:150px;padding-top:22px}.peu .max{display:none}.peu .pile{justify-content:center}.peu .pile i{position:relative;max-width:56px}.peu .pile b{position:absolute;bottom:100%;left:50%;transform:translateX(-50%);font:700 12px/1.6 system-ui,sans-serif;font-variant-numeric:tabular-nums}.peu .col small{text-align:center}
.bulle{position:absolute;z-index:5;top:0;pointer-events:none;padding:8px 12px;border-radius:12px;background:#0b1738;color:#fff;font-size:13px;line-height:1.6;white-space:nowrap;box-shadow:0 0 0 1px #33457e,0 8px 24px rgba(0,0,0,.3)}
.bulle b{display:block}.bulle i{display:inline-block;width:9px;height:9px;border-radius:3px;margin-right:6px}.bulle:empty{display:none}
.tendances{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(300px,100%),1fr));gap:4px 32px}.tendances details{margin-top:26px;font-size:13px}.tendances summary{cursor:pointer;color:var(--bleu);padding:9px 0}
.mesures{grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:14px}.mesure dd{display:grid;justify-items:start;gap:4px}.mesure dd b{font-size:28px;font-weight:800;letter-spacing:-.03em;line-height:1.15;font-variant-numeric:tabular-nums}.mesure small{color:var(--doux)}
.r-hausse{color:var(--vert);background:color-mix(in srgb,var(--vert) 14%,transparent)}.r-baisse{color:var(--rouge);background:color-mix(in srgb,var(--rouge) 14%,transparent)}
.col small{height:16px;margin-bottom:-18px;font-size:10px;color:var(--doux);white-space:nowrap;overflow:visible}
.graphes details{margin-top:26px;font-size:13px}.graphes summary,.carte>details>summary{cursor:pointer;color:var(--bleu);padding:9px 0}
.defile{overflow-x:auto;max-width:100%}table{border-collapse:collapse;font-size:13px;margin-top:8px;width:100%}
th,td{padding:5px 8px;border-bottom:1px solid var(--bord);text-align:start;vertical-align:top}thead th{color:var(--doux);font-weight:600}
td.a-relire{color:var(--ambre);font-weight:600}
.barres{list-style:none;margin:12px 0 0;padding:0;display:grid;gap:8px}
.barres li{display:grid;grid-template-columns:minmax(90px,38%) 1fr 36px;gap:8px;align-items:center;font-size:14px}
.barres span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.barres i{height:14px;width:var(--p);min-width:2px;background:var(--bleu);border-radius:4px}.barres b{text-align:end}.barres em{text-align:end;font-style:normal;color:var(--doux);white-space:nowrap}
.barres.avec-notes li{grid-template-columns:minmax(90px,38%) 1fr 36px 64px}
.titre-daily{font-size:20px;margin-top:8px}
.equipe h2{margin-bottom:10px}.fiches{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(300px,100%),1fr));gap:14px}
.fiche{padding:18px 20px}.fiche:target{outline:2px solid var(--or)}
.fiche header{display:flex;gap:10px;align-items:flex-start}.fiche header div{flex:1}.fiche h3{font-size:16px}
.fiche header p{margin:2px 0 0;color:var(--doux);font-size:13px}
.pastille{font-size:12px;font-weight:600;padding:3px 9px;border-radius:999px;color:var(--c);background:color-mix(in srgb,var(--c) 14%,transparent);white-space:nowrap}
dl{margin:12px 0 0;display:grid;gap:8px}.rang{display:grid;grid-template-columns:120px 1fr;gap:8px}dt{color:var(--doux);font-size:13px}dd{margin:0}
.blocages{margin-top:10px;padding-top:10px;border-top:1px solid var(--bord);display:grid;grid-template-columns:120px 1fr;gap:8px}
.blocages span{color:var(--doux);font-size:13px}.blocages ul{margin:0;padding:0;list-style:none}.blocages li{color:var(--c)}
.blocages li.rien{color:var(--doux)}.marche{margin:10px 0 0;font-size:14px;padding:8px 10px;border-radius:8px;background:var(--fond)}
.lire{display:inline-flex;align-items:center;font-size:14px;font-weight:600}
.revues{list-style:none;margin:8px 0 0;padding:0;display:grid;gap:8px}
.revue{padding:12px 14px;border-radius:9px;background:var(--fond);}.revue>span{color:var(--doux)}
.etapes{margin:8px 0 0;padding-inline-start:22px;display:grid;gap:6px;font-size:14px}
.bouton{display:inline-flex;align-items:center;min-height:40px;margin-top:10px;padding:8px 16px;border-radius:10px;background:#2456c4;color:#fff;text-decoration:none;font-weight:600}
.aide{color:var(--doux);font-size:14px;margin:6px 0 12px}
.glossaire{grid-template-columns:repeat(auto-fill,minmax(min(320px,100%),1fr));gap:10px}
.apercu-pena{margin-top:12px}.apercu-pena summary{font-weight:600;font-size:14px}
.apercu{white-space:pre-line;margin:8px 0 0;padding:10px 12px;border-radius:9px;background:var(--fond);font-size:14px;overflow-wrap:anywhere}
.glossaire div{padding:10px 12px;border-radius:9px;background:var(--fond);scroll-margin-top:16px}.glossaire div:target{outline:2px solid var(--or)}
.glossaire dt{color:var(--texte);font-weight:700;font-size:14px}.glossaire dd{font-size:14px;color:var(--doux)}
footer{text-align:center;color:var(--doux);font-size:13px;padding:0 16px 30px;max-width:1200px;margin:0 auto}
@media (max-width:800px){.branches,.graphes{grid-template-columns:minmax(0,1fr)}.branches::before,.branche::before{display:none}
.rang,.blocages,.alerte{grid-template-columns:1fr;gap:2px}}
@media (max-width:640px){#bloques table,#bloques tbody,#bloques tr,#bloques td{display:block}#bloques thead{display:none}
#bloques tr{padding:8px 0;border-bottom:1px solid var(--bord)}#bloques td{border:0;padding:2px 0}
html{scroll-padding-top:16px}.haut{position:static}.haut-in{padding:8px 16px}main{padding:16px 12px 24px}.zone{gap:16px}.carte{padding:18px 16px}
.nav{position:fixed;z-index:20;inset:auto 0 0;gap:0;background:var(--nuit);border-top:1px solid #2a3a6b;padding:4px 8px calc(4px + env(safe-area-inset-bottom))}
.nav a{flex:1;flex-direction:column;justify-content:center;gap:2px;min-height:54px;padding:0;font-size:12px}
.nav a[aria-current],.nav a[aria-current]:hover{color:var(--dore);background:rgba(255,255,255,.08)}.nav .badge{position:absolute;top:3px;left:calc(50% + 8px)}
body{padding-bottom:calc(66px + env(safe-area-inset-bottom))}.humeur{font-size:22px}.note-kpi{font-size:12px}
.kpis{grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}.kpis>:last-child:nth-child(odd){grid-column:1/-1}.kpi{padding:14px}.kpi strong{font-size:30px}.kpi .delta{font-size:12px}
details.replie{border-top:1px solid var(--bord)}
.heros{padding:20px 16px;border-radius:18px}.heros h2{font-size:27px}.rebours{width:100%}.rebours span{flex:1;width:auto}.rebours b{font-size:27px}.frise{gap:0 10px;margin-top:22px}.frise a::before{right:-10px}
.temps-liste{grid-template-columns:minmax(0,1fr);gap:0}details.temps{border-color:#33457e}details.temps>summary{font-size:16px;padding:10px 2px}details.temps>summary::before{color:var(--dore)}details.temps[open]{padding-bottom:12px}
.pena-corps{grid-template-columns:minmax(0,1fr)}.pena-chiffres{gap:18px}.anneau{width:112px;height:112px}}
"""

# avant l'affichage : thème choisi et zone ouverte, pour qu'aucune autre n'apparaisse un instant ; sans script, data-zone manque et tout reste visible
JS_TETE = """
function memo(ou,cle,v){try{return v===undefined?window[ou].getItem(cle):window[ou].setItem(cle,v)}catch{return null}}
const H=document.documentElement,theme=memo('localStorage','regie-theme');if(theme)H.dataset.theme=theme;
// page rechargée (toute seule ou à la main) : on rend la zone, la position, les volets et les cases comme ils étaient
const avant=(performance.getEntriesByType('navigation')[0]||{}).type==='reload'?JSON.parse(memo('sessionStorage','regie')||'null'):null;
H.dataset.zone=avant?avant.zone:({'#chiffres':'chiffres','#systeme':'systeme'})[location.hash]||'maintenant';
"""

JS_THEME = """
document.getElementById('theme').onclick=()=>{const t=H.dataset.theme||(matchMedia('(prefers-color-scheme:dark)').matches?'dark':'light');
H.dataset.theme=t==='dark'?'light':'dark';memo('localStorage','regie-theme',H.dataset.theme);};
"""

JS = JS_THEME + """
const petit=matchMedia('(max-width:640px)').matches,tous=(s,r=document)=>[...r.querySelectorAll(s)];
if(petit)tous('details.replie:not([data-garder])').forEach(d=>d.removeAttribute('open'));
function zone(z){H.dataset.zone=z;tous('.nav a').forEach(a=>a.hash==='#'+z?a.setAttribute('aria-current','true'):a.removeAttribute('aria-current'));}
function ouvrir(){const c=location.hash&&document.getElementById(location.hash.slice(1)),z=c&&c.closest('.zone');if(!z)return;
zone(z.id);if(c===z)return scrollTo({top:0,behavior:'instant'});
for(let d=c.closest('details');d;d=d.parentElement.closest('details'))d.open=true;c.scrollIntoView();}
addEventListener('hashchange',ouvrir);zone(H.dataset.zone);
if(avant){tous('details[id]').forEach(d=>d.open=avant.ouverts.includes(d.id)||(!petit&&d.matches('.replie')));
tous('input[name=fait]').forEach(c=>c.checked=!avant.faux.includes(c.value));
scrollTo({top:avant.y,behavior:'instant'});}else ouvrir();
addEventListener('pagehide',()=>memo('sessionStorage','regie',JSON.stringify({zone:H.dataset.zone,y:scrollY,
ouverts:tous('details[id][open]').map(d=>d.id),faux:tous('input[name=fait]:not(:checked)').map(c=>c.value),series:[...masquees]})));
setInterval(()=>{if(!document.hidden&&navigator.onLine)location.reload();},300000);
// graphiques : valeurs au survol, au toucher et aux flèches ; légende en boutons de série, échelle recalculée
const masquees=new Set(avant&&avant.series||[]),dessins=[];
tous('.graphe').forEach(g=>{const z=g.querySelector('.colonnes'),cols=tous('.col',z),leg=g.querySelector('.legende-g'),noms={};
const bulle=g.appendChild(document.createElement('div'));bulle.className='bulle';bulle.setAttribute('aria-live','polite');let ici=-1;
const cacher=()=>{ici=-1;bulle.textContent='';cols.forEach(c=>c.classList.remove('vise'));};
function viser(k){if(k===ici)return;cacher();ici=k;const c=cols[k];c.classList.add('vise');
bulle.append(Object.assign(document.createElement('b'),{textContent:c.dataset.nom}));
tous('.pile i:not([hidden])',c).forEach((b,i)=>{const s=b.classList[0],l=document.createElement('div'),p=document.createElement('i');
if(s==='futur'){if(!i)bulle.append('pas de donnée');return;}p.className=s;l.append(p,noms[s]+' : '+(+b.dataset.v).toLocaleString('fr'));bulle.append(l);});
const x=c.offsetLeft+c.offsetWidth/2,w=bulle.offsetWidth;bulle.style.top=z.offsetTop+'px';
bulle.style.left=Math.max(0,x+12+w>g.offsetWidth?x-12-w:x+12)+'px';}
const sous=ev=>{const r=z.getBoundingClientRect();viser(Math.min(cols.length-1,Math.max(0,Math.floor((ev.clientX-r.left)/r.width*cols.length))));};
z.addEventListener('pointermove',sous);z.addEventListener('pointerdown',sous);
z.addEventListener('pointerleave',ev=>{if(ev.pointerType==='mouse')cacher();});
document.addEventListener('pointerdown',ev=>{if(!z.contains(ev.target))cacher();});
z.tabIndex=0;z.addEventListener('blur',cacher);z.addEventListener('keydown',ev=>{const d={ArrowLeft:-1,ArrowRight:1}[ev.key];
if(d){ev.preventDefault();viser(Math.min(cols.length-1,Math.max(0,ici<0?(d>0?0:cols.length-1):ici+d)));}else if(ev.key==='Escape')cacher();});
const boutons=tous('[data-serie]',leg).map(s=>{noms[s.dataset.serie]=s.textContent;if(leg.hidden)return null;
const b=document.createElement('button');b.type='button';b.dataset.serie=s.dataset.serie;b.append(...s.childNodes);s.replaceWith(b);
b.onclick=()=>{const c=b.dataset.serie;masquees.has(c)?masquees.delete(c):masquees.add(c);
if(boutons.every(x=>masquees.has(x.dataset.serie)))masquees.clear();dessins.forEach(f=>f());};return b;}).filter(Boolean);
if(boutons.length){const dessiner=()=>{cacher();boutons.forEach(b=>b.setAttribute('aria-pressed',!masquees.has(b.dataset.serie)));
const m=Math.max(1,...tous('.pile>*',z).map(p=>(p.matches('.tas')?[...p.children]:[p]).reduce((t,i)=>t+(masquees.has(i.classList[0])?0:+i.dataset.v||0),0)));z.querySelector('.max').textContent=m;
cols.forEach(c=>tous('.pile i',c).forEach((i,n)=>{i.hidden=masquees.has(boutons[n].dataset.serie);if(i.dataset.v)i.style.height=i.dataset.v/m*100+'%';}));};
dessins.push(dessiner);dessiner();}});
const R=document.querySelector('[data-debut]');
function rebours(){const s=Math.floor((new Date(R.dataset.debut)-Date.now())/1000);R.hidden=s<0;
if(s<0){document.getElementById('sur-match').textContent="C'est l'heure du coup d'envoi";return;}
[s/86400,s/3600%24,s/60%60,s%60].forEach((v,i)=>R.children[i].firstChild.textContent=String(Math.floor(v)).padStart(2,'0'));}
if(R){rebours();setInterval(rebours,1000);}
function age(){const now=Date.now();
document.querySelectorAll('[data-age]').forEach(s=>{const v=s.dataset.age;if(!v)return;
const m=Math.round((now-new Date(v.endsWith('Z')?v:v+'Z'))/60000);
s.textContent=m<1?"(à l'instant)":m<60?`(il y a ${m} min)`:`(il y a ${Math.floor(m/60)} h ${String(m%60).padStart(2,'0')})`;});
const b=document.getElementById('bandeau');
if((now-new Date(b.dataset.genere))/60000>30){b.className='etat-global e-bloque';
document.getElementById('humeur').textContent="Données périmées : le pipeline s'est peut-être arrêté";
document.getElementById('alerte-perimee').hidden=false;const c=document.getElementById('calme');if(c)c.hidden=true;
const p=document.getElementById('badge');p.hidden=false;p.classList.add('b-panne');p.firstChild.textContent=+p.dataset.n+1;}}
age();setInterval(age,30000);
// retour sur un onglet resté ouvert (mobile surtout) : page de plus de 10 min rechargée plutôt qu'affichée « périmée »
addEventListener('visibilitychange',()=>{if(!document.hidden&&(Date.now()-new Date(document.getElementById('bandeau').dataset.genere))/60000>10)location.reload();});
"""


def ecrire(d):
    SORTIE.mkdir(exist_ok=True)
    (SORTIE / "index.html").write_text(page(d), encoding="utf-8")
    for fichier, *_ in PAGES[1:]:
        (SORTIE / fichier).write_text(page_publique(fichier), encoding="utf-8")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    restaurer_base(DB_PATH)
    utc = maintenant()
    passages, revue, alertes, revues, sante, bilan, erreur_gh = lire_github(utc - timedelta(days=2))
    indispo = []
    try:
        import sante as sante_mod
        quota = sante_mod.quota_typefully()
    except (OSError, ValueError) as err:  # clé absente ou refusée : tuile « donnée indisponible », le tableau de bord sort quand même
        print(f"! quota Typefully illisible ({err})")
        indispo.append(f"Quota Typefully : donnée indisponible, l'API Typefully a répondu « {err} ».")
        quota = None
    try:
        from threads import typefully_api
        # shortcut: 50 brouillons lus au plus, paginer si la file de brouillons grossit
        brouillons = {b["id"] for b in typefully_api("drafts?status=draft&limit=50").get("results", [])}
    except (OSError, ValueError) as err:  # illisible : chaque bloqué déposé en brouillon est compté « à vérifier »
        print(f"! brouillons Typefully illisibles ({err})")
        indispo.append(f"Brouillons Typefully : liste illisible ({err}), les tweets bloqués en brouillon sont marqués « à vérifier ».")
        brouillons = None
    if erreur_gh:
        indispo.append(f"API GitHub : {erreur_gh}.")
    try:  # conférences d'avant-match annoncées, pour l'agenda (lecture simple, gratuite)
        from calendrier import URL
        from commun import lire_page
        calendrier_club = lire_page(URL)
    except OSError as err:
        indispo.append(f"Calendrier du club illisible ({err}) : l'agenda n'a pas les conférences d'avant-match.")
        calendrier_club = None
    try:  # compteur officiel de Bright Data (clé BRIGHTDATA_API_TOKEN du job)
        import match
        bright = match.usage_bright_data()
    except (ImportError, OSError, ValueError, KeyError, StopIteration, subprocess.SubprocessError) as err:
        print(f"! compteur Bright Data illisible ({err})")
        indispo.append(f"Quota Bright Data : donnée indisponible ({err}).")
        bright = None
    con = sqlite3.connect(DB_PATH)
    connexion_posts(con)  # base pas encore convertie par le passage principal : table posts
    d = donnees(con, utc, passages, revue, alertes_gh=alertes, revues=revues, quota=quota, brouillons=brouillons,
                sante=sante, indispo=indispo, github_ok=erreur_gh is None, calendrier_club=calendrier_club, bright=bright,
                bilan_semaine=bilan)
    con.close()
    ecrire(d)
    print(f"Tableau de bord : {SORTIE / 'index.html'}")


if __name__ == "__main__":
    main()
