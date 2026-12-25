"""Recrutement pour la Peña Madridista de Montréal, dans les publications Facebook de match.

Une signature par jour au plus, ajoutée à la première publication de la Page quand le prochain
match est à moins de 72 h : heure de Montréal (et de Madrid), invitation au groupe, compteur
« Objectif 2027 ». Trois cas, décidés par evenements_pena.json, tenu à la main :
- événement confirmé (lieu validé) : on dit où se retrouver ;
- rendez-vous en ligne seulement : on invite à suivre dans le groupe, sans lieu ;
- aucun événement (défaut, match absent du fichier) : heure et invitation seulement,
  jamais de lieu inventé ni de « on regarde ensemble ».
Un événement prévu mais non confirmé reste absent du fichier, donc invisible publiquement.
Le compteur vient d'une seule source : « pena_compteur » dans config.json.
"""
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from commun import BASE, CONFIG, plat

FICHIER_EVENEMENTS = BASE / "evenements_pena.json"
GROUPE = "https://www.facebook.com/groups/976198346957995/"
MONTREAL = ZoneInfo("America/Toronto")
MADRID = ZoneInfo("Europe/Madrid")
FENETRE = timedelta(hours=72)  # la signature paraît dans les 3 jours avant le match
JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]


def lire_evenements():
    """Événements peña du fichier tenu à la main ; [] s'il est absent ou illisible (défaut : aucun événement)."""
    try:
        donnees = json.loads(FICHIER_EVENEMENTS.read_text(encoding="utf-8"))
        return [e for e in donnees.get("evenements", []) if isinstance(e, dict)]
    except (OSError, ValueError, AttributeError):
        return []


def prochain_match(matchs, utc):
    """Prochain match à heure fixée, commencé depuis moins de 3 h ou à moins de FENETRE ; None sinon."""
    for m in matchs:
        try:
            debut = datetime.fromisoformat(m["debut"]).replace(tzinfo=timezone.utc)
        except (KeyError, TypeError, ValueError):
            continue
        if m.get("heure_fixee") and utc - timedelta(hours=3) <= debut <= utc + FENETRE:
            return m, debut
    return None


def evenement_pour(match, evenements):
    """Événement du fichier pour ce match (date du coup d'envoi UTC et adversaire nommé), ou None."""
    adversaire = plat(match["match"].replace("Real Madrid", "").replace(" vs ", " ")).strip()
    for e in evenements:
        if e.get("date") == match["debut"][:10] and plat(str(e.get("adversaire", ""))) in adversaire:
            return e
    return None


def _heure(debut_utc, fuseau):
    locale = debut_utc.astimezone(fuseau)
    return f"{JOURS[locale.weekday()]} {locale.day} à {locale.hour} h {locale.minute:02d}"


def texte_signature(match, debut_utc, evenement, compteur=None):
    """Signature de recrutement du jour, selon le cas d'événement. Jamais « peña officielle » avant la reconnaissance."""
    compteur = compteur if compteur is not None else CONFIG.get("pena_compteur", {})
    heures = f"Coup d'envoi {_heure(debut_utc, MONTREAL)} à Montréal ({_heure(debut_utc, MADRID)} à Madrid)."
    cas = (evenement or {}).get("type")
    if cas == "confirme" and evenement.get("lieu"):
        ouverture = f"📍 {match['match']} : on se retrouve au {evenement['lieu']}. {heures}"
    elif cas == "en_ligne":
        ouverture = f"💻 {match['match']} : on suit le match ensemble en ligne, dans le groupe. {heures}"
    else:  # aucun événement : le défaut, et la majorité des matchs
        ouverture = f"⚪ {match['match']} — {heures}"
    lignes = [ouverture,
              "Madridista à Montréal ? Rejoins le groupe de la Peña Madridista de Montréal, "
              "en route vers notre peña officielle 2027 :"]
    if compteur:
        lignes.append(f"{compteur.get('fondateurs', '?')} fondateurs engagés, {compteur.get('premium', '?')} Premium, "
                      f"objectif {compteur.get('objectif', '?')} membres. ¡Hala Madrid !")
    lignes.append(GROUPE)
    return "\n".join(lignes)


def signature_du_jour(con, matchs, utc=None, evenements=None):
    """Signature à ajouter à la prochaine publication Facebook, ou "" si déjà partie aujourd'hui (heure de
    Montréal) ou si aucun match n'est dans la fenêtre. N'écrit rien : noter_signature après publication réussie."""
    utc = utc or datetime.now(timezone.utc)
    trouve = prochain_match(matchs, utc)
    if not trouve:
        return ""
    con.execute("CREATE TABLE IF NOT EXISTS pena_signature (jour TEXT PRIMARY KEY, post TEXT)")
    jour = utc.astimezone(MONTREAL).date().isoformat()
    if con.execute("SELECT 1 FROM pena_signature WHERE jour = ?", (jour,)).fetchone():
        return ""
    match, debut = trouve
    return texte_signature(match, debut, evenement_pour(match, evenements if evenements is not None else lire_evenements()))


def noter_signature(con, post, utc=None):
    """Note la signature du jour comme publiée (plafond : une par jour, heure de Montréal)."""
    utc = utc or datetime.now(timezone.utc)
    con.execute("CREATE TABLE IF NOT EXISTS pena_signature (jour TEXT PRIMARY KEY, post TEXT)")
    con.execute("INSERT OR IGNORE INTO pena_signature VALUES (?, ?)",
                (utc.astimezone(MONTREAL).date().isoformat(), str(post or "")))
    con.commit()
