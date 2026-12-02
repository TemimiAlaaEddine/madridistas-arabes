"""Commandes du tableau de bord (workflow commandes.yml) : une issue ouverte par le propriétaire du dépôt, préparée par un bouton
de la carte « Match » (statut.py), est exécutée aussitôt. Demande du 29 nov. : un raté doit pouvoir se rattraper en un clic, et
l'utilisateur veut pouvoir donner ses observations avant l'écriture de l'analyse d'après-match.

  « Relancer : conférence »  corps « heure: <UTC ISO> »  -> direct de conférence (conference_direct.yml, journal auto)
  « Relancer : match »       corps « debut: <UTC ISO> »  -> suivi du match en direct (suivi_direct.yml)
  « Relancer : analyse »     corps « match: <clé> »      -> essais remis à zéro dans suivi_matchs.json, puis apres_match.yml
  « Observations : <clé> »   corps = le texte            -> ajouté (avec l'heure) dans suivi_matchs.json, donné à Claude avant l'analyse

Titre et corps arrivent par l'environnement (TITRE, CORPS), jamais dans une commande shell ; chaque paramètre est vérifié
(format, match connu) avant de lancer quoi que ce soit. Le résumé (sortie standard) devient le commentaire de fermeture.
"""
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone

from commun import BASE

SUIVI = BASE / "suivi_matchs.json"
ISO = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d)?$")
MAX_OBSERVATIONS = 3000


def parametre(corps, nom):
    """Valeur de la ligne « nom: valeur » du corps de l'issue, ou None."""
    m = re.search(rf"(?mi)^\s*{nom}\s*:\s*(.+?)\s*$", corps or "")
    return m[1] if m else None


def lancer(*args):
    subprocess.run(["gh", "workflow", "run", *args], check=True, capture_output=True, text=True)


def lire_suivi():
    return json.loads(SUIVI.read_text(encoding="utf-8")) if SUIVI.exists() else {}


def ecrire_suivi(suivi):
    SUIVI.write_text(json.dumps(suivi, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def cles_connues():
    """Clés des matchs (« Real Madrid vs Alavés | 2026-11-28 », celles de apres_match.cle) de matchs.json et du suivi."""
    import apres_match
    matchs, suivi = apres_match.charger()
    return {apres_match.cle(m) for m in matchs} | set(suivi)


def executer(titre, corps, lanceur=lancer):
    """Exécute la commande ; renvoie le résumé. ValueError : commande refusée (rien n'est lancé ni modifié)."""
    titre = (titre or "").strip()
    if titre == "Relancer : conférence":
        heure = parametre(corps, "heure")
        if not heure or not ISO.match(heure):
            raise ValueError("heure manquante ou mal formée (attendu : heure: 2026-11-28T22:10:00)")
        lanceur("conference_direct.yml", "-f", "journal=auto", "-f", f"heure={heure}")
        return f"✅ Direct de conférence lancé (attente de la conférence à partir de {heure} UTC)."
    if titre == "Relancer : match":
        debut = parametre(corps, "debut")
        if not debut or not ISO.match(debut):
            raise ValueError("coup d'envoi manquant ou mal formé (attendu : debut: 2026-12-02T18:00:00)")
        lanceur("suivi_direct.yml", "-f", f"debut={debut}")
        return f"✅ Suivi du match relancé (coup d'envoi {debut} UTC) : les tweets déjà partis ne repartent pas."
    if titre == "Relancer : analyse":
        cle = parametre(corps, "match")
        if cle not in cles_connues():
            raise ValueError(f"match inconnu : {cle!r}")
        suivi = lire_suivi()
        s = suivi.setdefault(cle, {"fait": False, "essais": 0})
        if s.get("fait"):
            raise ValueError("l'analyse de ce match est déjà faite : rien relancé (pas de doublon)")
        s["essais"] = 0
        s.pop("dernier", None)
        ecrire_suivi(suivi)
        lanceur("apres_match.yml")
        return f"✅ Analyse relancée pour {cle} (essais remis à zéro)."
    if titre.startswith("Observations : "):
        cle = titre[len("Observations : "):].strip()
        if cle not in cles_connues():
            raise ValueError(f"match inconnu : {cle!r}")
        texte = (corps or "").strip()
        if not texte:
            raise ValueError("observations vides")
        suivi = lire_suivi()
        s = suivi.setdefault(cle, {"fait": False, "essais": 0})
        # chaque envoi s'ajoute aux précédents (bouton « Compléter mes observations »), heure UTC devant
        note = f"[{datetime.now(timezone.utc):%H:%M} UTC] {texte}"
        s["observations"] = "\n\n".join(filter(None, [s.get("observations"), note]))[:MAX_OBSERVATIONS]
        ecrire_suivi(suivi)
        if s.get("fait") or s.get("essais"):
            return (f"⚠️ Observations notées pour {cle}, mais l'analyse est déjà {'écrite' if s.get('fait') else 'en cours'} : "
                    "elles n'y figureront pas.")
        return f"✅ Observations notées pour {cle} : l'analyse en tiendra compte (brouillon Typefully, à relire et publier)."
    raise ValueError(f"commande inconnue : {titre!r}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        print(executer(os.environ.get("TITRE", ""), os.environ.get("CORPS", "")))
    except (ValueError, subprocess.CalledProcessError) as err:
        print(f"❌ Commande refusée : {err}")
        sys.exit(1)
