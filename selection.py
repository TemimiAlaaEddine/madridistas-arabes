"""Politique éditoriale (P2 de l'audit du 28 nov.) : plusieurs dimensions notées séparément, puis une décision selon la phase.

- notées par le tri (Claude, sur titre et chapeau), de 0 à 3 : importance, originalité (face à « déjà publié »), intérêt pour
  un supporter du Real, urgence ; et si l'information est confirmée ;
- calculée par le code : fiabilité de la source (1 = site du club, 2 = grande presse, 3 = par défaut, 4 = seconde main ;
  "niveaux_sources" dans config.json) ;
- décision : PUBLISH, IGNORE ou REVIEW (brouillon à relire), selon la phase de calendrier.phase().

Mode observation (28 nov.) : chaque décision est enregistrée dans la table `decisions` (motif
compris), le tri actuel décide seul de ce qui est publié. Comparer les deux pendant une semaine (python selection.py), calibrer, puis coder l'activation avec l'utilisateur.
"""
import math
import re
from datetime import datetime, timedelta

from calendrier import DUREE, LIVE, POST, PRE, SEMAINE
from commun import CONFIG, maintenant

NOTES = ("importance", "originalite", "interet", "urgence")


def fiabilite(it):
    if it.get("officiel"):
        return 1
    journal = it["source"].split(" - ")[0]
    niveaux = CONFIG.get("niveaux_sources", {})
    return next((int(n) for n, journaux in niveaux.items() if n.isdigit() and journal in journaux), 3)


def notes_valides(r):
    """Notes du tri bornées à 0..3 ; None si l'une manque ou n'est pas un nombre (décision impossible : REVIEW)."""
    try:
        return {k: max(0, min(3, int(r[k]))) for k in NOTES}
    except (KeyError, TypeError, ValueError):
        return None


def decider(type_, notes, fiab, phase, confirme=True):
    """(décision, motif). Règles volontairement lisibles, à calibrer sur la semaine d'observation."""
    if fiab == 1:
        return "PUBLISH", "site du club"
    if type_ == "conference":  # chaque déclaration part (choix du 28 nov.), l'anti-doublon écarte les répétitions
        return "PUBLISH", "conférence"
    if notes is None:
        return "REVIEW", "notes du tri absentes ou invalides"
    imp, ori, inte, urg = (notes[k] for k in NOTES)
    if phase == LIVE:  # pendant le match : seulement ce qui ne peut pas attendre
        return ("PUBLISH", "urgent pendant le match") if urg >= 2 or imp == 3 else ("IGNORE", "attend la fin du match")
    if type_ == "opinion":
        seuil = 1 if phase == POST else 2  # après un match, les analyses sont attendues
        if fiab == 4:
            return "IGNORE", "opinion de seconde main"
        if ori >= 2 and inte >= seuil:
            return "PUBLISH", f"opinion originale (originalité {ori}, intérêt {inte})"
        return "IGNORE", f"opinion peu originale ou peu utile (originalité {ori}, intérêt {inte})"
    # information
    if not confirme and fiab >= 3 and imp >= 2:
        return "REVIEW", "rumeur importante d'une source peu sûre"
    if ori == 0:
        return "IGNORE", "déjà publiée"
    seuil = 1 if phase == PRE else 2  # avant un match, les petites nouvelles (blessés, groupe) comptent
    if imp >= seuil or (inte >= 2 and ori >= 2):
        return "PUBLISH", f"information (importance {imp}, intérêt {inte})"
    return "IGNORE", f"information secondaire (importance {imp}, intérêt {inte})"


def connexion_decisions(con):
    con.execute("""CREATE TABLE IF NOT EXISTS decisions (id INTEGER PRIMARY KEY, date TEXT, phase TEXT, lien TEXT, journal TEXT,
        titre TEXT, type TEXT, importance INTEGER, originalite INTEGER, interet INTEGER, urgence INTEGER, confirme INTEGER,
        fiabilite INTEGER, decision TEXT, motif TEXT, actuel TEXT)""")
    if "score" not in {c[1] for c in con.execute("PRAGMA table_info(decisions)")}:  # note 0-10 des opinions (3 déc.)
        con.execute("ALTER TABLE decisions ADD COLUMN score INTEGER")


def score_valide(r):
    try:
        return max(0, min(10, int(r["score"])))
    except (KeyError, TypeError, ValueError):
        return None


def deja_gardes(con, liens, heures=6):
    """{lien: type} des articles de `liens` déjà gardés par le tri depuis `heures` (6 h : attente d'une page refusée,
    attente_page_heures) : ils reviennent à chaque passage tant que leur page est refusée (generer_site.a_reessayer) et ne
    repassent plus par le tri (Léo Lemaître, L'Équipe en 403 : 69 tris le 1er déc.). Sauf une opinion IGNORE : reportée
    pendant le match, elle doit être retriée."""
    connexion_decisions(con)
    depuis = (maintenant() - timedelta(hours=heures)).isoformat(timespec="seconds")
    derniere = {lien: (type_, decision) for lien, type_, decision in con.execute(
        "SELECT lien, type, decision FROM decisions WHERE actuel = 'garde' AND date >= ? ORDER BY id", (depuis,)) if lien in liens}
    return {lien: t for lien, (t, d) in derniere.items() if t and not (t == "opinion" and d == "IGNORE")}


def noter(con, gardes, ecartes, phase):
    """Enregistre la décision de chaque article trié (notes du tri dans it["_tri"]) ; actuel : ce que le tri actuel a fait
    (garde / ecarte), pour comparer pendant l'observation. Retourne {lien: décision}."""
    connexion_decisions(con)
    now = maintenant().isoformat(timespec="seconds")
    sortie = {}
    for it, actuel in [(it, "garde") for it in gardes] + [(it, "ecarte") for it in ecartes]:
        r = it.get("_tri") or {}
        notes, fiab = notes_valides(r), fiabilite(it)
        confirme = r.get("confirme") is not False
        if actuel == "ecarte":
            decision, motif = "IGNORE", "écarté par le tri"
        elif it.get("joueur"):  # interview d'après-match d'un joueur du Real : chacune part, comme la conférence (2 déc.)
            decision, motif = "PUBLISH", "déclaration d'un joueur après le match"
        else:
            decision, motif = decider(it.get("type"), notes, fiab, phase, confirme)
        if it.get("adversaire"):  # repère du tableau de bord (statut.envois) : un lien d'AS ne dit pas le club
            motif += f" · déclaration de l'adversaire ({it['adversaire']})"
        n = notes or {}
        con.execute("INSERT INTO decisions (date, phase, lien, journal, titre, type, importance, originalite, interet, urgence,"
                    " confirme, fiabilite, decision, motif, actuel, score) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (now, phase, it["lien"], it["source"].split(" - ")[0], it["titre"][:200], it.get("type"),
                     *(n.get(k) for k in NOTES), int(confirme), fiab, decision, motif, actuel, score_valide(r)))
        sortie[it["lien"]] = decision
    con.commit()
    return sortie


# --- plan des opinions, EN OBSERVATION (3 déc.) : moins de publications sans perdre de matière. Les opinions attendent dans
# une salle d'attente ; à heures fixes (selon le mode), les mieux notées (score 0-10) partent, dans la limite du jour ; les
# notes de match d'après-match font un seul post. Rien n'est publié : chaque choix est noté dans plan_opinions.
# Cible : 33 publications par jour EN MOYENNE (quota Typefully 1000/mois), donc ~28 en semaine et ~45 autour d'un match.
# shortcut: cibles et « autres attendus » mesurés du 25 nov. au 2 déc. (semaine ≈ 17, veille ≈ 37, jour de match ≈ 50 sans
# opinion), et le mode du moment vaut pour toute la journée ; à recalibrer au bilan
CIBLES = {SEMAINE: (28, 17), PRE: (45, 37), LIVE: (45, 50), POST: (45, 40)}  # mode -> (publications visées, autres attendus)
EXPIRATION = timedelta(hours=12)
NOTES_MATCH = re.compile(r"(?i)uno (a|por) uno|aprobados y suspensos|player ratings|\bratings\b|\bnotas\b|\bnotes\b|pagelle|calificaciones")


def pas_creneau(phase_, depuis_coup_envoi):
    """Heures entre deux heures fixes, None pendant le match (rien ne sort)."""
    if phase_ == LIVE:
        return None
    if phase_ == POST:
        return 1 if depuis_coup_envoi is not None and depuis_coup_envoi < DUREE + timedelta(hours=3) else 2
    return 2 if phase_ == PRE else 3


def connexion_plan(con):
    connexion_decisions(con)
    con.execute("CREATE TABLE IF NOT EXISTS creneaux (cle TEXT PRIMARY KEY, date TEXT, phase TEXT, cible INTEGER, autres INTEGER,"
                " budget INTEGER, attente INTEGER, choisis INTEGER)")
    con.execute("CREATE TABLE IF NOT EXISTS plan_opinions (id INTEGER PRIMARY KEY, lien TEXT, creneau TEXT, etat TEXT, score INTEGER, titre TEXT)")


def autres_publies(con, minuit):
    """Publications du jour (depuis `minuit`, UTC) qui ne sont pas des opinions : infos, direct, conférences, unes, résumé."""
    from calendrier import lire_direct
    from threads import ENVOYES
    import conference
    depuis, jour = minuit.isoformat(timespec="seconds"), (minuit + timedelta(hours=12)).date().isoformat()
    n = con.execute(f"SELECT count(*) FROM posts WHERE {ENVOYES} AND envoye >= ? AND article_id NOT IN "
                    "(SELECT id FROM articles WHERE section != 'actus' AND mode != 'info')", (depuis,)).fetchone()[0]
    for table, col in (("unes", "x"), ("resumes", "typefully")):
        n += con.execute(f"SELECT count(*) FROM {table} WHERE jour = ? AND {col} IS NOT NULL AND {col} NOT IN ('sans', 'vide', 'avant')",
                         (jour,)).fetchone()[0]
    try:
        n += sum(len(s.get("cles", [])) for d, s in lire_direct().items() if d >= depuis)
        n += sum(len(s.get("tweets", [])) for s in conference.lire_etat() if s["debut"] >= depuis)
    except (OSError, ValueError, KeyError):
        pass
    return n


def planifier(con, utc=None, autres=None):
    """Une heure fixe atteinte (une seule fois par heure fixe) : choisit les opinions qui partiraient. Retourne la clé de
    l'heure fixe traitée, ou None (pendant le match, ou heure fixe déjà traitée). `autres` : pour les tests."""
    from calendrier import dernier_coup_envoi, phase
    from threads import heure_madrid
    utc = utc or maintenant()
    connexion_plan(con)
    phase_ = phase(utc)
    debut = dernier_coup_envoi(utc)
    depuis_match = utc - debut if debut else None
    pas = pas_creneau(phase_, depuis_match)
    if pas is None:
        return None
    local = heure_madrid(utc)
    cle = f"{local:%Y-%m-%d} {local.hour // pas * pas:02d}h ({pas} h)"
    if con.execute("SELECT 1 FROM creneaux WHERE cle = ?", (cle,)).fetchone():
        return None
    minuit_local = local.replace(hour=0, minute=0, second=0, microsecond=0)
    minuit = utc - (local - minuit_local)

    vus = {l for (l,) in con.execute("SELECT lien FROM plan_opinions")}
    attente, expirees = [], []
    for lien, titre, ph, date, score in con.execute(
            "SELECT lien, titre, phase, date, score FROM decisions d WHERE id = (SELECT max(id) FROM decisions WHERE lien = d.lien)"
            " AND type = 'opinion' AND actuel = 'garde' AND date >= ? ORDER BY id", ((utc - 2 * EXPIRATION).isoformat(timespec="seconds"),)):
        if lien in vus:
            continue
        vieille = utc - datetime.fromisoformat(date) > EXPIRATION
        # changement de mode : périmée (un avant-papier après le coup d'envoi), sauf une opinion arrivée pendant le match
        if vieille or (ph != phase_ and not (ph == LIVE and phase_ == POST)):
            expirees.append((lien, score, titre))
        else:
            attente.append((lien, score, titre))
    # notes de match : un seul post vers 2 h après la fin du match ; avant, elles attendent
    notes = [o for o in attente if NOTES_MATCH.search(o[2] or "")] if phase_ == POST else []
    seules = sorted((o for o in attente if o not in notes), key=lambda o: -(o[1] if o[1] is not None else -1))
    groupe_pret = notes and depuis_match is not None and depuis_match >= DUREE + timedelta(hours=2)

    cible, attendus = CIBLES[phase_]
    deja = autres_publies(con, minuit) if autres is None else autres
    choisis_jour = con.execute("SELECT coalesce(sum(choisis), 0) FROM creneaux WHERE cle LIKE ?", (f"{local:%Y-%m-%d}%",)).fetchone()[0]
    budget_jour = cible - max(deja, attendus) - choisis_jour
    restants = math.ceil((24 - local.hour) / pas)
    budget = max(0, math.ceil(budget_jour / restants)) if budget_jour > 0 else 0
    choix = []
    if groupe_pret and budget:
        choix.append(("groupe", notes))
        budget -= 1
    choix += [("choisie", [o]) for o in seules[:budget]]

    now = utc.isoformat(timespec="seconds")
    for etat, lot in choix:
        con.executemany("INSERT INTO plan_opinions (lien, creneau, etat, score, titre) VALUES (?,?,?,?,?)",
                        [(l, cle, etat, s, t) for l, s, t in lot])
    con.executemany("INSERT INTO plan_opinions (lien, creneau, etat, score, titre) VALUES (?,?,'expirée',?,?)",
                    [(l, cle, s, t) for l, s, t in expirees])
    con.execute("INSERT INTO creneaux VALUES (?,?,?,?,?,?,?,?)", (cle, now, phase_, cible, deja, budget_jour, len(attente), len(choix)))
    con.commit()
    return cle


def rapport_plan(con, jours=3):
    """Bilan de l'observation du plan : par jour, opinions qui seraient parties (et notes groupées) contre opinions vraiment
    publiées ; puis le détail des heures fixes."""
    from threads import ENVOYES
    connexion_plan(con)
    depuis = (maintenant() - timedelta(days=jours)).isoformat(timespec="seconds")
    lignes = [f"Plan des opinions (observation), {jours} derniers jours", "",
              "Jour        Mode(s)                      Plan  Réel  Autres", ]
    reels = dict(con.execute(f"SELECT substr(envoye, 1, 10), count(*) FROM posts WHERE {ENVOYES} AND envoye >= ? AND article_id IN "
                             "(SELECT id FROM articles WHERE section != 'actus' AND mode != 'info') GROUP BY 1", (depuis,)).fetchall())
    for jour, modes, plan, autres in con.execute(
            "SELECT substr(cle, 1, 10), group_concat(DISTINCT phase), sum(choisis), max(autres) FROM creneaux WHERE date >= ? GROUP BY 1", (depuis,)):
        lignes.append(f"{jour}  {modes[:28]:28} {plan:5} {reels.get(jour, 0):5} {autres:6}")
    lignes += ["", "Heures fixes : attente → choisies (budget restant du jour)"]
    for cle, phase_, attente, choisis, budget in con.execute(
            "SELECT cle, phase, attente, choisis, budget FROM creneaux WHERE date >= ? ORDER BY date", (depuis,)):
        lignes.append(f"  {cle:22} {phase_:15} {attente:3} → {choisis} (budget {budget})")
        for etat, score, titre in con.execute("SELECT etat, score, titre FROM plan_opinions WHERE creneau = ? AND etat != 'expirée'", (cle,)):
            lignes.append(f"      {etat:8} {score if score is not None else '?':>2}/10  {(titre or '')[:80]}")
    return "\n".join(lignes)


def rapport(con, jours=7):
    """Bilan de l'observation : décisions par phase et par type, et désaccords avec le tri actuel (à calibrer)."""
    connexion_decisions(con)
    depuis = (maintenant() - timedelta(days=jours)).isoformat(timespec="seconds")
    lignes = [f"Décisions des {jours} derniers jours (mode observation)", ""]
    for phase_, type_, decision, nb in con.execute(
            "SELECT phase, type, decision, count(*) FROM decisions WHERE date >= ? AND actuel = 'garde'"
            " GROUP BY phase, type, decision ORDER BY phase, type, decision", (depuis,)):
        lignes.append(f"  {phase_:15} {type_ or '?':11} {decision:8} {nb}")
    lignes += ["", "Gardés par le tri actuel mais IGNORE ou REVIEW pour la sélection (les 40 derniers) :"]
    for journal, titre, decision, motif in con.execute(
            "SELECT journal, titre, decision, motif FROM decisions WHERE date >= ? AND actuel = 'garde' AND decision != 'PUBLISH'"
            " ORDER BY id DESC LIMIT 40", (depuis,)):
        lignes.append(f"  {decision:7} {journal} | {titre[:80]} ({motif})")
    return "\n".join(lignes)


if __name__ == "__main__":
    import sqlite3
    import sys
    from commun import DB_PATH, restaurer_base
    sys.stdout.reconfigure(encoding="utf-8")
    restaurer_base(DB_PATH)
    con = sqlite3.connect(DB_PATH)
    print(rapport_plan(con) if sys.argv[1:] == ["plan"] else rapport(con))  # python selection.py plan : bilan du plan des opinions
