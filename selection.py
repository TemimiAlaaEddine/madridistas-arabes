"""Politique éditoriale (P2 de l'audit du 28 nov.) : plusieurs dimensions notées séparément, puis une décision selon la phase.

- notées par le tri (Claude, sur titre et chapeau), de 0 à 3 : importance, originalité (face à « déjà publié »), intérêt pour
  un supporter du Real, urgence ; et si l'information est confirmée ;
- calculée par le code : fiabilité de la source (1 = site du club, 2 = grande presse, 3 = par défaut, 4 = seconde main ;
  "niveaux_sources" dans config.json) ;
- décision : PUBLISH, IGNORE ou REVIEW (brouillon à relire), selon la phase de calendrier.phase().

Mode observation (28 nov.) : chaque décision est enregistrée dans la table `decisions` (motif
compris), le tri actuel décide seul de ce qui est publié. Comparer les deux pendant une semaine (python selection.py), calibrer, puis coder l'activation avec l'utilisateur.
"""
import json
import math
from datetime import datetime, timedelta

from calendrier import DUREE, LIVE, POST, PRE
from commun import CONFIG, JOURNALISTES, NOUVELLE_SQL, STADES, maintenant

NOTES = ("importance", "originalite", "interet", "urgence")


PEU_FIABLES = CONFIG.get("journalistes", {}).get("peu_fiables", [])
ETAPES = (*STADES, "fait")  # de la moins à la plus solide ; le tri donne le numéro (en mots, il écrivait parfois « negociacion »)


def niveau_journaliste(r):
    """Niveau (1 ou 2) du journaliste qui a révélé l'info, quel que soit le média qui le cite ; None s'il n'est pas dans la
    liste ou s'il parle hors de son domaine. Le tri donne le nom, le code donne le niveau. Sur un transfert ou un contrat, ce
    qu'un journaliste de niveau 1 publie sur son propre canal est son annonce, même s'il en crédite un autre."""
    if JOURNALISTES.get(r.get("canal")) == 1 and rang(r) < ETAPES.index("fait"):
        return 1
    return JOURNALISTES.get(r.get("journaliste")) if r.get("domaine") is True else None


def rang(r):
    """Place de l'info dans ETAPES ; absente ou illisible : un fait, jugé comme avant par le tri."""
    return r["etape"] if r.get("etape") in range(len(ETAPES)) else ETAPES.index("fait")


def annonce_de_transfert(r):
    """Étape d'un transfert ou d'un contrat annoncée par un journaliste de niveau 1 : une nouvelle en soi, même si un autre
    l'a déjà donnée. Elle n'est donc pas un doublon (commun.DOUBLON) et fait bouger le dossier (« bascule »)."""
    return niveau_journaliste(r) == 1 and rang(r) < ETAPES.index("fait")


def solide(r):
    """L'info est-elle assez solide pour « 🚨 عاجل » ? Un journaliste de niveau 1 suffit dès les négociations, de niveau 2 dès
    l'accord ; sans eux, il faut un accord ou un fait que le tri juge confirmé. L'enjeu, lui, est jugé par le tri (« bascule »),
    sauf annonce_de_transfert."""
    if r.get("journaliste") in PEU_FIABLES:
        return False
    niveau = niveau_journaliste(r)
    return bool(niveau and rang(r) > niveau) or (rang(r) >= ETAPES.index("accord") and r.get("confirme") is not False)


def part_seule(r):
    """1 : l'info mérite son propre tweet (une étape avant « solide ») ; 0 : elle va dans « على هامش اليوم » ; None : sa note
    décide (threads.a_regrouper), comme pour une anecdote."""
    niveau = niveau_journaliste(r)
    if rang(r) == 0:
        return 0
    return int(rang(r) >= niveau) if niveau and (score_valide(r) or 0) > 2 else None


def fiabilite(it):
    if it.get("officiel"):
        return 1
    if niveau_journaliste(it.get("_tri") or {}):
        return 2
    journal = it["source"].split(" - ")[0]
    niveaux = CONFIG.get("niveaux_sources", {})
    return next((int(n) for n, journaux in niveaux.items() if n.isdigit() and journal in journaux), 3)


def notes_valides(r):
    """Notes du tri bornées à 0..3 ; None si l'une manque ou n'est pas un nombre (décision impossible : REVIEW)."""
    try:
        return {k: max(0, min(3, int(r[k]))) for k in NOTES}
    except (KeyError, TypeError, ValueError):
        return None


def decider(type_, notes, fiab, phase, confirme=True, score=None):
    """(décision, motif). Règles volontairement lisibles, à calibrer sur la semaine d'observation. `score` : note 0-10."""
    if fiab == 1:
        return "PUBLISH", "site du club"
    if type_ == "conference":  # chaque déclaration part (choix du 28 nov.), l'anti-doublon écarte les répétitions
        return "PUBLISH", "conférence"
    if type_ == "opinion" and phase == LIVE:  # aucune opinion pendant le match (3 déc.) : souvent sur la 1re mi-temps, écartée
        return "IGNORE", "opinion pendant le match"
    if type_ == "opinion":
        if fiab == 4:
            return "IGNORE", "opinion de seconde main"
        seuil = CONFIG.get("seuil_opinion")
        if score is not None and seuil is not None:  # 5 déc. : la note de la grille décide (l'ancienne règle écartait des 7/10)
            return ("PUBLISH", f"opinion notée {score}/10") if score >= seuil else ("IGNORE", f"opinion notée {score}/10 (seuil {seuil})")
    if notes is None:
        return "REVIEW", "notes du tri absentes ou invalides"
    imp, ori, inte, urg = (notes[k] for k in NOTES)
    if phase == LIVE:  # pendant le match : seulement ce qui ne peut pas attendre
        return ("PUBLISH", "urgent pendant le match") if urg >= 2 or imp == 3 else ("IGNORE", "attend la fin du match")
    if type_ == "opinion":
        # 3 déc. : plus d'opinions en semaine et après le match (le plafond du mode limite), moins avant le match
        if (ori >= 2 and inte >= 2) or (phase != PRE and min(ori, inte) >= 1 and ori + inte >= 3):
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
    colonnes = {c[1] for c in con.execute("PRAGMA table_info(decisions)")}
    if "score" not in colonnes:  # note 0-10 des opinions (3 déc.)
        con.execute("ALTER TABLE decisions ADD COLUMN score INTEGER")
    if "sujet" not in colonnes:  # sujet précis d'une opinion (5 déc.) : regroupement et sujets déjà publiés
        con.execute("ALTER TABLE decisions ADD COLUMN sujet TEXT")
    if "grille" not in colonnes:  # détail de la grille d'une opinion (7 déc.) : départager les égalités au bilan du classement
        con.execute("ALTER TABLE decisions ADD COLUMN grille TEXT")
    if "bascule" not in colonnes:  # 19 déc. : info qui change un dossier majeur, seule source de « 🚨 عاجل » (threads.etiquette_du_tri)
        con.execute("ALTER TABLE decisions ADD COLUMN bascule INTEGER")
    if "leger" not in colonnes:  # 21 déc. : vie hors du terrain, seule source de « 📸 خارج الملعب » (threads.etiquette_du_tri)
        con.execute("ALTER TABLE decisions ADD COLUMN leger INTEGER")
    if "seule" not in colonnes:  # 26 déc. : tweet seul ou résumé selon le journaliste et l'étape (part_seule)
        con.execute("ALTER TABLE decisions ADD COLUMN seule INTEGER")


GRILLE = ("these", "matiere", "angle", "actualite", "apport")  # barème des opinions (generer_site.PROMPT_OPINIONS), 0-2 chacun ; 5e critère « débat » avant le 22 déc.


def score_valide(r):
    """Note 0-10 : pour une opinion, somme de sa grille ; sinon (info, grille absente) le score donné par le tri."""
    grille = r.get("grille")
    if isinstance(grille, dict):
        try:
            return sum(max(0, min(2, int(grille[k]))) for k in GRILLE)
        except (KeyError, TypeError, ValueError):
            pass
    try:
        return max(0, min(10, int(r["score"])))
    except (KeyError, TypeError, ValueError):
        return None


def grille_texte(r):
    """Grille d'une opinion en 5 chiffres dans l'ordre de GRILLE (ex. « 21211 ») ; None si absente ou incomplète."""
    try:
        return "".join(str(max(0, min(2, int(r["grille"][k])))) for k in GRILLE)
    except (KeyError, TypeError, ValueError):
        return None


def deja_gardes(con, liens, heures=6):
    """{lien: type} des articles de `liens` déjà gardés par le tri depuis `heures` (6 h : attente d'une page refusée,
    attente_page_heures) : ils reviennent à chaque passage tant que leur page est refusée (generer_site.a_reessayer) et ne
    repassent plus par le tri (Léo Lemaître, L'Équipe en 403 : 69 tris le 1er déc.). Sauf une opinion IGNORE (jamais reprise)."""
    connexion_decisions(con)
    depuis = (maintenant() - timedelta(hours=heures)).isoformat(timespec="seconds")
    derniere = {lien: (type_, decision) for lien, type_, decision in con.execute(
        "SELECT lien, type, decision FROM decisions WHERE actuel = 'garde' AND date >= ? ORDER BY id", (depuis,)) if lien in liens}
    return {lien: t for lien, (t, d) in derniere.items() if t and not (t == "opinion" and d == "IGNORE")}


def jugement(con, lien):
    """(bascule, leger) : le tri a-t-il jugé que cette info change un dossier majeur, ou qu'elle porte sur la vie hors du terrain ?
    Lu en base : vaut aussi pour un article repris sans tri."""
    connexion_decisions(con)
    r = con.execute("SELECT bascule, leger FROM decisions WHERE lien = ? ORDER BY id DESC LIMIT 1", (lien,)).fetchone()
    return (bool(r[0]), bool(r[1])) if r else (False, False)


# « 📸 خارج الملعب » (règles du 22 déc.) : part seule dès son arrivée si l'intérêt est de 2 ou plus, jamais le jour d'un match ; sinon,
# ou encore sans photo après 6 h, elle va dans « على هامش اليوم ». Pas de blocage après un nul ou une défaite (choix de l'utilisateur).
LEGER_ATTENTE = timedelta(hours=6)


def leger_seul(con, lien, cree, utc=None):
    """L'info « 📸 » mérite-t-elle encore un post seul ? Non : « على هامش اليوم » (threads.a_regrouper)."""
    connexion_decisions(con)
    r = con.execute("SELECT interet FROM decisions WHERE lien = ? ORDER BY id DESC LIMIT 1", (lien,)).fetchone()
    return bool(r) and (r[0] or 0) >= 2 and (utc or maintenant()) - datetime.fromisoformat(cree) <= LEGER_ATTENTE


def jour_de_match(utc=None):
    """Un match du Real a-t-il lieu aujourd'hui, de minuit à minuit à Madrid ?"""
    from calendrier import dernier_coup_envoi
    from threads import heure_madrid
    utc = utc or maintenant()
    return any(m and heure_madrid(m).date() == heure_madrid(utc).date() for m in (prochain_coup_envoi(utc), dernier_coup_envoi(utc)))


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
        elif it.get("type") == "notes":  # rattachées au match, pas à la phase (14 déc.) : ni score d'opinion ni expiration
            import notes as notes_joueurs
            decision, motif = ("PUBLISH", "notes des joueurs, post du lendemain") if notes_joueurs.retenu(it) else ("IGNORE", "notes sans chiffre sur 10")
        elif it.get("joueur"):  # interview d'après-match d'un joueur du Real : chacune part, comme la conférence (2 déc.)
            decision, motif = "PUBLISH", "déclaration d'un joueur après le match"
        elif it.get("adversaire"):  # déclaration de l'adversaire : chacune part, quelles que soient les notes (choix du 3 déc.)
            decision, motif = "PUBLISH", "toujours publiée"
        elif it.get("type") == "info" and r.get("blessure") is True:  # Konaté noté importance 1 et écarté (1er déc.) : choix du 3 déc.
            decision, motif = "PUBLISH", "blessure, absence ou retour d'un joueur du Real"
        elif it.get("type") == "info" and r.get("leger") is True:
            decision, motif = "PUBLISH", "hors du terrain (leger_seul)"
        else:
            decision, motif = decider(it.get("type"), notes, fiab, phase, confirme, score_valide(r) if it.get("type") == "opinion" else None)
        if it.get("adversaire"):  # repère du tableau de bord (statut.envois) : un lien d'AS ne dit pas le club
            motif += f" · déclaration de l'adversaire ({it['adversaire']})"
        if it.get("type") == "info" and r.get("journaliste") in (*JOURNALISTES, *PEU_FIABLES):  # trace, pour juger la liste
            motif += f" · {r['journaliste']} ({ETAPES[rang(r)]}{'' if r.get('domaine') is True else ', hors domaine'})"
        n = notes or {}
        con.execute("INSERT INTO decisions (date, phase, lien, journal, titre, type, importance, originalite, interet, urgence,"
                    " confirme, fiabilite, decision, motif, actuel, score, sujet, grille, bascule, leger, seule) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (now, phase, it["lien"], it["source"].split(" - ")[0], it["titre"][:200], it.get("type"),
                     *(n.get(k) for k in NOTES), int(confirme), fiab, decision, motif, actuel, score_valide(r),
                     str(r.get("sujet") or "").strip().lower()[:60] or None, grille_texte(r),
                     int(it.get("type") == "info" and solide(r) and (r.get("bascule") is True or r.get("tirage") is True or annonce_de_transfert(r))),
                     int(it.get("type") == "info" and r.get("leger") is True),
                     part_seule(r) if it.get("type") == "info" else None))
        sortie[it["lien"]] = decision
    con.commit()
    return sortie


# --- plan des opinions, ACTIF depuis le 3 déc. : moins de publications sans perdre de matière. Les opinions retenues attendent
# dans une salle d'attente (attente_opinions) ; à heures fixes (selon le mode, de 6 h à minuit), les mieux notées (score 0-10)
# sont rédigées et publiées, dans la limite du plafond du mode (notes des joueurs : à part, notes.py).
# Limite calculée, jamais fixée (choix du 3 déc.) : quota Typefully restant du mois, moins la réserve, moins les autres
# publications prévues pour chaque jour restant selon son type (match, veille, lendemain, semaine ; moyennes mesurées sur
# l'historique) ; le reste est la part des opinions, répartie sur les jours restants. Un jour de match chargé se paie donc
# sur les jours de semaine. Conférence et direct restent tels quels (refus des paquets, 3 déc.).
EXPIRATION = timedelta(hours=24)  # 16 h avant le 23 déc. : la nuit sans publication faisait expirer des opinions alors que des places restaient libres le midi
DEBUT_JOUR = 6  # aucune opinion de minuit à 6 h, heure de Madrid (3 déc.)
HISTORIQUE = 21  # jours de mesure des autres publications par type de jour


def pas_creneau(phase_, depuis_coup_envoi):
    """Heures entre deux heures fixes, None pendant le match (rien ne sort)."""
    if phase_ == LIVE:
        return None
    if phase_ == POST:
        return 1 if depuis_coup_envoi is not None and depuis_coup_envoi < DUREE + timedelta(hours=3) else 2
    return 2 if phase_ == PRE else 3


def prochain_coup_envoi(utc):
    """Coup d'envoi (UTC) du prochain match de matchs.json, ou None."""
    from calendrier import lire_matchs
    try:
        return min((d for d in (datetime.fromisoformat(m["debut"]) for m in lire_matchs() if m.get("debut")) if d > utc), default=None)
    except (OSError, ValueError):
        return None


def veille_du_coup_envoi(utc):
    """Dans la fenêtre laissée au match (fenetre_avant_match_heures avant le coup d'envoi, 9 déc.) : le prochain coup d'envoi, sinon None."""
    envoi, fenetre = prochain_coup_envoi(utc), CONFIG.get("fenetre_avant_match_heures")
    return envoi if envoi and fenetre is not None and envoi - utc <= timedelta(hours=fenetre) else None


def au_repos(utc=None):
    """Aucune opinion pendant le match ni la nuit (minuit-DEBUT_JOUR, heure de Madrid) : choix du 3 déc. ; depuis le 5 déc., le
    soir du match n'est plus au repos (opinions d'après-match jusqu'à minuit) ; depuis le 9 déc., les heures avant le coup
    d'envoi le sont (veille_du_coup_envoi : place à l'actualité du match). Seule copie de la règle : plan, envoi à Typefully
    (threads) et régie (statut)."""
    from calendrier import phase
    from threads import heure_madrid
    utc = utc or maintenant()
    return phase(utc) == LIVE or heure_madrid(utc).hour < DEBUT_JOUR or veille_du_coup_envoi(utc) is not None


def plafond_du_moment(con, utc):
    """(plafond, opinions déjà choisies, opinions permises à l'heure fixe en cours) ou None (repos, mode sans plafond). Plafond
    du mode compté sur la journée (depuis DEBUT_JOUR, tous modes) et débloqué au prorata de 6 h à minuit (5 déc.). Jour de
    match : avant le coup d'envoi, rythme de l'avant-match jusqu'à fenetre_avant_match_heures avant lui, plafond réduit à la
    part de la journée (6 h-minuit) qui précède cette fenêtre (9 déc. : un plafond fixe de 4 donnait 1 opinion toutes les 4 h
    pour un match à 21 h, 31 en attente) ; après, plafond_jour_match « apres » de la fin du match (fin_match) à minuit, compté
    depuis le coup d'envoi. Seule copie du calcul : plan et régie (statut)."""
    from calendrier import dernier_coup_envoi, fin_match, phase
    from threads import heure_madrid
    phase_, debut = phase(utc), dernier_coup_envoi(utc)
    pas = pas_creneau(phase_, utc - debut if debut else None)
    plafond = CONFIG.get("plafond_opinions", {}).get(phase_)
    if pas is None or plafond is None or au_repos(utc):
        return None
    local = heure_madrid(utc)
    minuit = utc - (local - local.replace(hour=0, minute=0, second=0, microsecond=0))
    depuis = ouverture = minuit + timedelta(hours=DEBUT_JOUR)
    fermeture = minuit + timedelta(days=1)
    # 7 déc. : passage en semaine à 18 h, plafond de 10 déjà dépassé par les 11 de l'après-match -> soirée vide ; le plafond du matin tient
    plafond = max(plafond, CONFIG.get("plafond_opinions", {}).get(phase(ouverture)) or 0)
    jour_match = CONFIG.get("plafond_jour_match", {})
    if phase_ == PRE:
        envoi = prochain_coup_envoi(utc)
        if envoi and ouverture < envoi < fermeture:  # au_repos garantit que la fenêtre n'est pas encore ouverte
            limite = envoi - timedelta(hours=CONFIG.get("fenetre_avant_match_heures", 0))
            plafond = round(plafond * (limite - ouverture) / (fermeture - ouverture))
            fermeture = limite
    elif phase_ == POST and debut and debut >= ouverture and "apres" in jour_match:  # soir du match
        plafond, depuis, ouverture = jour_match["apres"], debut, fin_match(debut)
        ecart = CONFIG.get("ecart_opinions_minutes")
        if ecart:  # match tardif : seulement ce qui sort avant minuit, espacé ; le reste attend le lendemain 6 h (plafond après-match)
            plafond = min(plafond, 1 + int((fermeture - ouverture) / timedelta(minutes=ecart)))
    choisis = con.execute("SELECT coalesce(sum(choisis), 0) FROM creneaux WHERE date >= ?",
                          (depuis.isoformat(timespec="seconds"),)).fetchone()[0]
    fin_creneau = minuit + timedelta(hours=heure_fixe(local.hour, pas) + pas)
    part = (fin_creneau - ouverture) / (fermeture - ouverture)
    return plafond, choisis, round(plafond * min(1, max(0, part)))


def heure_fixe(heure, pas):
    """Heure fixe en cours à `heure` (heure de Madrid), comptée depuis DEBUT_JOUR : 6, 9, 12… en semaine (pas de 3 h)."""
    return DEBUT_JOUR + (heure - DEBUT_JOUR) // pas * pas


def connexion_plan(con):
    connexion_decisions(con)
    con.execute("CREATE TABLE IF NOT EXISTS creneaux (cle TEXT PRIMARY KEY, date TEXT, phase TEXT, cible INTEGER, autres INTEGER,"
                " budget INTEGER, attente INTEGER, choisis INTEGER)")
    con.execute("CREATE TABLE IF NOT EXISTS plan_opinions (id INTEGER PRIMARY KEY, lien TEXT, creneau TEXT, etat TEXT, score INTEGER, titre TEXT)")
    con.execute("CREATE TABLE IF NOT EXISTS attente_opinions (lien TEXT PRIMARY KEY, date TEXT, item TEXT)")


def mettre_en_attente(con, items):
    """Opinions retenues par la sélection, gardées entières (flux, notes du tri) pour être rédigées à l'heure fixe qui les choisit."""
    connexion_plan(con)
    now = maintenant()
    con.executemany("INSERT OR REPLACE INTO attente_opinions VALUES (?,?,?)",
                    [(it["lien"], now.isoformat(timespec="seconds"), json.dumps(it, ensure_ascii=False, default=str)) for it in items])
    con.execute("DELETE FROM attente_opinions WHERE date < ?", ((now - 3 * EXPIRATION).isoformat(timespec="seconds"),))
    con.commit()


POSTS_PAR_SUJET = 4  # 7 déc. : sujets larges (le débat) ; 4 posts en 24 h (avec 2, la polémique d'arbitrage du 7 déc. tombait à 11 tweets)


def sujets_publies(con, utc, heures=24):
    """Counter {sujet: posts} des opinions choisies (seules ou regroupées) depuis `heures`, un post par heure fixe et par sujet :
    une opinion en attente sur un sujet qui a déjà POSTS_PAR_SUJET posts est écartée."""
    from collections import Counter
    connexion_plan(con)
    return Counter(s for s, _ in set(con.execute(
        "SELECT (SELECT sujet FROM decisions WHERE lien = p.lien ORDER BY id DESC LIMIT 1), p.creneau FROM plan_opinions p"
        " JOIN creneaux c ON c.cle = p.creneau WHERE p.etat IN ('choisie', 'groupe') AND c.date >= ?",
        ((utc - timedelta(hours=heures)).isoformat(timespec="seconds"),))) if s)


def sujets_en_cours(con, utc=None):
    """Sujets donnés au tri (5 déc.) pour qu'il reprenne le même libellé : opinions en attente et sujets publiés en 24 h."""
    utc = utc or maintenant()
    attente = {s for (s,) in con.execute(
        "SELECT (SELECT sujet FROM decisions WHERE lien = a.lien ORDER BY id DESC LIMIT 1) FROM attente_opinions a") if s}
    return sorted(attente | set(sujets_publies(con, utc)))


def choisies(con, cle):
    """Articles choisis à l'heure fixe `cle`, sujets groupés d'abord (même lot : fusionnés en un post)."""
    lignes = con.execute("SELECT p.lien, p.etat, a.item, (SELECT sujet FROM decisions WHERE lien = p.lien ORDER BY id DESC LIMIT 1)"
                         " FROM plan_opinions p JOIN attente_opinions a ON a.lien = p.lien"
                         " WHERE p.creneau = ? AND p.etat IN ('groupe', 'choisie') ORDER BY p.etat = 'choisie', p.id", (cle,)).fetchall()
    con.execute("DELETE FROM attente_opinions WHERE lien IN (SELECT lien FROM plan_opinions WHERE creneau = ?)", (cle,))
    con.commit()
    # shortcut: une rédaction en panne perd les choisies de l'heure fixe (signalé par la régie) ; à reprendre si ça arrive souvent
    # groupe : seule marque qui autorise la rédaction à fusionner (6 déc. : deux opinions sans rapport fusionnées à 19 h et 22 h)
    sortie = []
    for _, etat, item, sujet in lignes:
        it = {**json.loads(item), "plan": True}
        if etat == "groupe":
            it["groupe"] = sujet or ""
        sortie.append(it)
    return sortie


def reprises(con):
    """Opinions déjà choisies remises en attente (page refusée : generer_site.traiter_lot) : reprises à chaque passage, sans
    attendre une heure fixe ni repasser par le plafond (déjà comptées), jusqu'à ce que la page soit lue ou que l'attente de
    page (attente_page_heures) soit finie : alors rédigées avec le flux."""
    connexion_plan(con)
    lignes = con.execute("SELECT lien, item FROM attente_opinions WHERE lien IN"
                         " (SELECT lien FROM plan_opinions WHERE etat IN ('groupe', 'choisie'))").fetchall()
    con.executemany("DELETE FROM attente_opinions WHERE lien = ?", [(l,) for l, _ in lignes])
    con.commit()
    return [{**json.loads(item), "plan": True} for _, item in lignes]


ECARTE_REDACTION = " · écarté à la rédaction : "


def noter_redaction(con, lot, reponses):
    """Complète le motif de la décision avec ce que la rédaction a conclu en lisant l'article : écarté et pourquoi (13 déc. :
    Ramis retenu par le tri, puis rien, sans trace), ou propos de quelqu'un du Real pris pour l'adversaire (Mourinho, 12 déc.)."""
    connexion_decisions(con)
    for r in reponses:
        i = r.get("id")
        if not isinstance(i, int) or not 1 <= i <= len(lot):
            continue
        it = lot[i - 1]
        if r.get("ecarte"):
            con.execute("UPDATE decisions SET motif = motif || ? WHERE lien = ?", (ECARTE_REDACTION + str(r["ecarte"])[:120], it["lien"]))
        elif it.get("adversaire") and r.get("adversaire") is False:  # ne compte plus comme l'adversaire dans la régie
            con.execute("UPDATE decisions SET motif = replace(motif, 'déclaration de l''adversaire', 'propos du Real, flux de l''adversaire')"
                        " WHERE lien = ?", (it["lien"],))
    con.commit()


def noter_rejetees(con, liens):
    """Opinions choisies seules (pas les notes groupées, faites pour être fusionnées) qu'une rédaction lisible n'a pas gardées :
    rejetées par Claude (hors sujet…) ou fusionnées avec une autre. Notées « rejetée » pour que la régie ne les compte pas
    comme perdues (rédaction en panne)."""
    connexion_plan(con)
    marques = ",".join("?" * len(liens))
    con.execute("INSERT INTO plan_opinions (lien, creneau, etat, score, titre) SELECT lien, creneau, 'rejetée', score, titre"
                f" FROM plan_opinions WHERE etat = 'choisie' AND lien IN ({marques}) AND lien NOT IN (SELECT lien FROM articles)", list(liens))
    con.commit()


OPINION = f"article_id IN (SELECT id FROM articles WHERE NOT {NOUVELLE_SQL})"  # commun.est_nouvelle


def directs_et_sessions():
    """(direct.json, sessions de conférence), lus une fois ; vides si illisibles."""
    from calendrier import lire_direct
    import conference
    try:
        return lire_direct(), conference.lire_etat()
    except (OSError, ValueError):
        return {}, []


# début des tweets de chaque catégorie publiée par Buffer (threads.publier_x) : hors quota Typefully, donc pas comptés
PREFIXES_BUFFER = {"liste": ("📝",), "compo": ("التشكيلة المتوقعة",), "conference": ("🎙",), "declaration": ("🗣", "💬")}


def autres_publies(con, debut, fin, direct=None, sessions=None):
    """Publications Typefully entre `debut` et `fin` (UTC, un jour de Madrid) qui ne sont pas des opinions : infos, direct,
    conférences, unes, résumé du jour ; sans les catégories passées par Buffer ("buffer_categories"), historique compris, puisque
    c'est l'avenir qu'on estime."""
    from threads import ENVOYES
    if direct is None:
        direct, sessions = directs_et_sessions()
    buffer = set(CONFIG.get("buffer_categories", []))
    de, a, jour = debut.isoformat(timespec="seconds"), fin.isoformat(timespec="seconds"), (debut + timedelta(hours=12)).date().isoformat()
    sauf = "".join(f" AND coalesce(tweet, '') NOT LIKE '{p}%'" for c, ps in PREFIXES_BUFFER.items() if c in buffer
                   for p in ps)
    if "nouvelle" in buffer:  # nouvelle publiée tout de suite = celle que Buffer prend (threads.publier_x)
        sauf += " AND statut != 'immédiat'"
    sauf += " AND statut != 'regroupé'"  # dans « على هامش اليوم », compté avec le résumé
    n = con.execute(f"SELECT count(*) FROM posts WHERE {ENVOYES} AND envoye >= ? AND envoye < ? AND NOT {OPINION}{sauf}", (de, a)).fetchone()[0]
    for table, col, cat in (("unes", "x", "une"), ("resumes", "typefully", "resume"), ("divers", "typefully", "resume")):
        if cat not in buffer and con.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (table,)).fetchone():
            n += con.execute(f"SELECT count(*) FROM {table} WHERE jour = ? AND {col} IS NOT NULL AND {col} NOT IN ('sans', 'vide', 'avant')",
                             (jour,)).fetchone()[0]
    if "direct" not in buffer:
        n += sum(len(s.get("cles", [])) for d, s in direct.items() if de <= d < a)
    if "conference" not in buffer:
        n += sum(len(s.get("tweets", [])) for s in sessions if de <= s.get("debut", "") < a)
    return n


def jours_de_match():
    """Dates (heure de Madrid) des matchs connus : matchs.json (à venir) et direct.json (suivis)."""
    from calendrier import lire_direct, lire_matchs
    from threads import heure_madrid
    try:
        debuts = [m["debut"] for m in lire_matchs()]
    except (OSError, ValueError):
        debuts = []
    return {heure_madrid(datetime.fromisoformat(d)).date() for d in [*debuts, *lire_direct()]}


def type_jour(jour, matchs):
    if jour in matchs:
        return "match"
    if jour + timedelta(days=1) in matchs:
        return "veille"
    return "lendemain" if jour - timedelta(days=1) in matchs else "semaine"


def moyennes_autres(con, minuit, aujourdhui, matchs):
    """Autres publications par type de jour, en moyenne sur les HISTORIQUE derniers jours (jours sans aucune donnée ignorés).
    Un type jamais vu prend la moyenne de tous les jours."""
    direct, sessions = directs_et_sessions()
    par_type = {}
    for k in range(1, HISTORIQUE + 1):
        n = autres_publies(con, minuit - timedelta(days=k), minuit - timedelta(days=k - 1), direct, sessions)
        if n:
            par_type.setdefault(type_jour(aujourdhui - timedelta(days=k), matchs), []).append(n)
    tous = [n for ns in par_type.values() for n in ns]
    defaut = sum(tous) / len(tous) if tous else 0
    return {t: (sum(par_type[t]) / len(par_type[t]) if par_type.get(t) else defaut) for t in ("match", "veille", "lendemain", "semaine")}


def quota_restant():
    """Quota Typefully restant du mois (plan actif depuis le 3 déc. : plus de correction d'observation)."""
    from threads import typefully_api
    reste = (typefully_api("").get("publishing_quota") or {}).get("remaining")
    if reste is None:
        raise ValueError("quota Typefully illisible")
    return reste


def part_opinions(reste, deja, moyennes, matchs, aujourdhui, heure, jours_restants):
    """(enveloppe des opinions jusqu'à la fin du mois, part qui reste pour aujourd'hui). `reste` : quota restant moins la
    réserve ; `deja` : autres publications déjà parties aujourd'hui ; la journée en cours compte au prorata des heures restantes."""
    prevues = max(0, moyennes[type_jour(aujourdhui, matchs)] - deja)
    prevues += sum(moyennes[type_jour(aujourdhui + timedelta(days=k), matchs)] for k in range(1, jours_restants))
    enveloppe = reste - prevues
    fraction = (24 - heure) / 24
    return enveloppe, max(0, enveloppe * fraction / (jours_restants - 1 + fraction))


def choisir(con, seules, budget, debut_jour):
    """[(état, lot)] des opinions choisies à une heure fixe (5 déc.). `seules` : (lien, score, titre, sujet, journal), les mieux
    notées d'abord. Malus de diversité : la 2e opinion d'un journal dans la journée perd 1 point, les suivantes 2. Une opinion
    choisie emmène jusqu'à 2 autres opinions en attente sur le même sujet : un seul post « 🗞️ مقالات مترجمة » (même lot de rédaction)."""
    from collections import Counter
    par_journal = Counter(j for (j,) in con.execute(
        "SELECT (SELECT journal FROM decisions WHERE lien = p.lien ORDER BY id DESC LIMIT 1) FROM plan_opinions p"
        " JOIN creneaux c ON c.cle = p.creneau WHERE p.etat = 'choisie' AND c.date >= ?", (debut_jour.isoformat(timespec="seconds"),)))
    restantes, choix = list(seules), []
    while budget > 0 and restantes:
        # max garde la première à égalité : la mieux notée, puis la plus ancienne
        meilleure = max(restantes, key=lambda o: (o[1] if o[1] is not None else -1) - min(par_journal[o[4]], 2))
        memes = [o for o in restantes if o is not meilleure and meilleure[3] and o[3] == meilleure[3]][:2]
        choix.append(("groupe" if memes else "choisie", [meilleure, *memes]))
        restantes = [o for o in restantes if o is not meilleure and o not in memes]
        par_journal[meilleure[4]] += 1
        budget -= 1
    return choix


def planifier(con, utc=None, autres=None, quota=None):
    """Une heure fixe atteinte (une seule fois par heure fixe) : choisit les opinions à rédiger et publier. Retourne la clé de
    l'heure fixe traitée, ou None (pendant le match, ou heure fixe déjà traitée). `autres`, `quota` : pour les tests."""
    import calendar
    from calendrier import dernier_coup_envoi, phase
    from threads import heure_madrid, heure_montreal
    utc = utc or maintenant()
    connexion_plan(con)
    phase_ = phase(utc)
    debut = dernier_coup_envoi(utc)
    depuis_match = utc - debut if debut else None
    pas = pas_creneau(phase_, depuis_match)
    local = heure_madrid(utc)
    if pas is None or au_repos(utc):
        return None
    h = heure_fixe(local.hour, pas)
    cle = f"{local:%Y-%m-%d} {h:02d}h ({pas} h)"
    if con.execute("SELECT 1 FROM creneaux WHERE cle = ?", (cle,)).fetchone():
        return None
    minuit_local = local.replace(hour=0, minute=0, second=0, microsecond=0)
    minuit = utc - (local - minuit_local)

    vus = {l for (l,) in con.execute("SELECT lien FROM plan_opinions")}
    publies = sujets_publies(con, utc)
    attente, expirees, traites = [], [], []
    for lien, titre, ph, date, score, sujet, journal in con.execute(
            "SELECT lien, titre, phase, date, score, sujet, journal FROM decisions d WHERE id = (SELECT max(id) FROM decisions WHERE lien = d.lien)"
            " AND type = 'opinion' AND actuel = 'garde' AND decision IN ('PUBLISH', 'REVIEW') AND date >= ?"
            " AND lien IN (SELECT lien FROM attente_opinions) ORDER BY id", ((utc - 2 * EXPIRATION).isoformat(timespec="seconds"),)):
        if lien in vus:
            continue
        vieille = utc - datetime.fromisoformat(date) > EXPIRATION
        # changement de mode : périmée (un avant-papier après le coup d'envoi, une opinion de la mi-temps après le match) ; depuis le
        # 7 déc., seulement en passant à l'après-match (semaine -> avant-match : 32 opinions perdues le 5 déc. sans raison)
        if vieille or (ph != phase_ and phase_ == POST):
            expirees.append((lien, score, titre, sujet, journal))
        elif sujet and publies[sujet] >= POSTS_PAR_SUJET:  # sujet déjà publié en 24 h (5 déc.), POSTS_PAR_SUJET fois depuis le 7 déc.
            # shortcut: deux posts du même sujet à la même heure fixe comptent pour un ; rare (le 2e lot regroupe déjà le sujet)
            traites.append((lien, score, titre, sujet, journal))
        else:
            attente.append((lien, score, titre, sujet, journal))
    seules = sorted(attente, key=lambda o: -(o[1] if o[1] is not None else -1))

    aujourdhui, matchs = local.date(), jours_de_match()
    reste = (quota_restant() if quota is None else quota) - CONFIG.get("typefully_reserve", 0)
    deja = autres_publies(con, minuit, minuit + timedelta(days=1)) if autres is None else autres
    mtl = heure_montreal(utc)  # le mois du quota suit l'heure de Montréal
    jours_restants = calendar.monthrange(mtl.year, mtl.month)[1] - mtl.day + 1
    enveloppe, part = part_opinions(reste, deja, moyennes_autres(con, minuit, aujourdhui, matchs), matchs, aujourdhui,
                                    local.hour, jours_restants)
    restants = math.ceil((24 - local.hour) / pas)
    budget = math.ceil(round(part / restants, 6)) if part >= 0.5 else 0  # moins d'une demi-opinion : rien ; round : 15,000…02 -> 15
    plafond = plafond_du_moment(con, utc)
    if plafond:  # le quota reste la limite dure
        _, choisis, permis = plafond
        budget = min(budget, max(0, permis - choisis))
    choix = choisir(con, seules, budget, minuit + timedelta(hours=DEBUT_JOUR))

    now = utc.isoformat(timespec="seconds")
    for etat, lot in choix:
        con.executemany("INSERT INTO plan_opinions (lien, creneau, etat, score, titre) VALUES (?,?,?,?,?)",
                        [(l, cle, etat, s, t) for l, s, t, *_ in lot])
    for etat, lot in (("expirée", expirees), ("sujet publié", traites)):
        con.executemany("INSERT INTO plan_opinions (lien, creneau, etat, score, titre) VALUES (?,?,?,?,?)",
                        [(l, cle, etat, s, t) for l, s, t, *_ in lot])
    # cible : enveloppe des opinions jusqu'à la fin du mois ; budget : part restante du jour
    con.execute("INSERT INTO creneaux VALUES (?,?,?,?,?,?,?,?)", (cle, now, phase_, round(enveloppe), deja, round(part), len(attente), len(choix)))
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
    reels = dict(con.execute(f"SELECT substr(envoye, 1, 10), count(*) FROM posts WHERE {ENVOYES} AND envoye >= ? AND {OPINION} GROUP BY 1", (depuis,)).fetchall())
    for jour, modes, plan, autres in con.execute(
            "SELECT substr(cle, 1, 10), group_concat(DISTINCT phase), sum(choisis), max(autres) FROM creneaux WHERE date >= ? GROUP BY 1", (depuis,)):
        lignes.append(f"{jour}  {modes[:28]:28} {plan:5} {reels.get(jour, 0):5} {autres:6}")
    lignes += ["", "Heures fixes : attente → choisies (part restante du jour, enveloppe des opinions jusqu'à la fin du mois)"]
    for cle, phase_, attente, choisis, budget, enveloppe in con.execute(
            "SELECT cle, phase, attente, choisis, budget, cible FROM creneaux WHERE date >= ? ORDER BY date", (depuis,)):
        lignes.append(f"  {cle:22} {phase_:15} {attente:3} → {choisis} (part du jour {budget}, enveloppe {enveloppe})")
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
