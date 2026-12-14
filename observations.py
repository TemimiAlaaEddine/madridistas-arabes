"""Fil des observations d'un match (demande du 14 déc. : le bouton du tableau de bord n'avait servi qu'une fois en quatre matchs) :
une issue GitHub « Observations : <match> | <date> » s'ouvre au coup d'envoi et mentionne l'utilisateur (notification de
l'application GitHub) ; il y écrit des commentaires pendant le match. À la fin, une question lui demande son avis en une
phrase. apres_match.py lit le fil juste avant l'analyse, puis le ferme. Rien n'est recopié ailleurs : un commentaire corrigé
ou supprimé avant l'analyse l'est aussi pour elle.

    python observations.py                     (passage principal : ouvre le fil, pose la question ; GH_TOKEN, écriture des issues)
    python observations.py --date AAAA-MM-JJ   (affiche les notes du match de ce jour, pour /match lancé à la main)
"""
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta

import apres_match
from alertes_match import gh
from calendrier import fin_match, lire_direct
from commun import maintenant

MARQUE = "<!-- question finale -->"  # reconnaît la question déjà posée
OUVERTURE = ("@{proprietaire} Le match commence : écris ici ce que tu vois, un commentaire par idée (la dictée du clavier suffit). "
             "La minute et le score sont ajoutés tout seuls.\n\nL'analyse part 5 h après le coup d'envoi ; jusque-là, tu peux "
             "ajouter, corriger ou supprimer une note. Ce fil est public.")
QUESTION = (MARQUE + "\n@{proprietaire} C'est fini. Deux questions pour l'analyse :\n\n1. Ton avis sur le match, en une phrase ? "
            "Il devient la thèse.\n2. Un joueur dont le travail ne se voit pas dans les chiffres ?")


def titre(m):
    return f"Observations : {apres_match.cle(m)}"


def proprietaire():
    return os.environ.get("GITHUB_REPOSITORY_OWNER") or gh("repo", "view", "--json", "owner", "-q", ".owner.login").strip()


def trouver(m):
    """Le fil du match (numéro, auteur, corps, commentaires), ou None. Liste simple : l'index de recherche de GitHub a du retard."""
    for i in json.loads(gh("issue", "list", "--state", "all", "--limit", "100", "--json", "number,title")):
        if i["title"] == titre(m):
            return json.loads(gh("issue", "view", str(i["number"]), "--json", "number,author,body,createdAt,comments"))
    return None


def situer(quand, m, suivi):
    """« 1re mi-temps, vers la 38e, score 0-0 » : moment du match où une note est écrite, d'après les repères du direct
    ([heure UTC, clé du tweet, score] dans direct.json) ; sans eux, les minutes depuis le coup d'envoi prévu."""
    debut = datetime.fromisoformat(m["debut"])
    if quand < debut:
        return "avant le match"
    reperes = [(datetime.fromisoformat(h), cle, score) for h, cle, score in suivi.get("reperes", [])]
    if not reperes:
        return f"{(quand - debut).seconds // 60} min après le coup d'envoi prévu"
    heures = {cle: h for h, cle, _ in reperes}
    score = next((s for h, _, s in reversed(reperes) if h <= quand), "0-0")
    pause = heures.get("mi-temps")
    reprise = heures.get("reprise") or (pause and pause + timedelta(minutes=16))  # pas de tweet de reprise si un but le précède
    if pause and quand >= reprise:
        ou = f"2e mi-temps, vers la {46 + (quand - reprise).seconds // 60}e"
    elif pause and quand >= pause:
        ou = "mi-temps"
    else:
        ou = f"1re mi-temps, vers la {1 + max(quand - heures.get('début', debut), timedelta(0)).seconds // 60}e"
    return f"{ou}, score {score}"


def mettre_en_forme(fil, m, suivi, auteur):
    """Texte donné à Claude : les notes du match, chacune avec son moment, puis l'avis donné après la fin ; "" sans note.
    Seuls les messages de `auteur` comptent : le dépôt est public, n'importe qui peut commenter."""
    fin = fin_match(datetime.fromisoformat(m["debut"]))
    pendant, apres = [], []
    for c in [fil, *fil["comments"]]:
        texte = (c["body"] or "").strip()
        if (c.get("author") or {}).get("login") != auteur or not texte:
            continue
        quand = datetime.fromisoformat(c["createdAt"].rstrip("Z"))
        if quand >= fin:
            apres.append(f"- {texte}")
        else:
            pendant.append(f"- [{situer(quand, m, suivi)}] {texte}")
    blocs = [("Notes prises pendant le match (score : équipe qui reçoit d'abord) :", pendant), ("Avis donné après la fin du match :", apres)]
    return "\n\n".join("\n".join([t, *lignes]) for t, lignes in blocs if lignes)


def lire(m):
    """Les observations de l'utilisateur sur ce match, ou "". Erreur de gh : laissée à l'appelant."""
    fil = trouver(m)
    return mettre_en_forme(fil, m, lire_direct().get(m["debut"], {}), proprietaire()) if fil else ""


def fermer(m, lues):
    """Ferme le fil une fois l'analyse écrite ; jamais bloquant, elle est déjà déposée."""
    try:
        fil = trouver(m)
        if fil:
            gh("issue", "close", str(fil["number"]), "--comment", "✅ Analyse écrite "
               + ("avec tes observations" if lues else "sans observation de ta part")
               + ", en brouillon dans Typefully. Une note ajoutée maintenant n'y figurera pas.")
    except (subprocess.CalledProcessError, OSError, ValueError) as err:
        print(f"! fil des observations pas fermé ({err})")


def passage(utc):
    """Ouvre le fil du match commencé, puis y pose la question finale, une seule fois chacun, tant que l'analyse n'est pas partie."""
    matchs, suivi = apres_match.charger()
    for m in matchs:
        debut = datetime.fromisoformat(m["debut"])
        if not m["heure_fixee"] or not debut <= utc < apres_match.moment(m) or suivi.get(apres_match.cle(m), {}).get("essais"):
            continue
        fil = trouver(m)
        if not fil:
            gh("issue", "create", "--title", titre(m), "--body", OUVERTURE.format(proprietaire=proprietaire()))
            print(f"Observations : fil ouvert ({m['match']})")
        elif utc >= fin_match(debut) and not any(MARQUE in c["body"] for c in fil["comments"]):
            gh("issue", "comment", str(fil["number"]), "--body", QUESTION.format(proprietaire=proprietaire()))
            print(f"Observations : question finale posée ({m['match']})")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        if sys.argv[1:2] == ["--date"]:
            m = next((m for m in apres_match.charger()[0] if apres_match.date_madrid(m) == sys.argv[2]), None)
            print(m and lire(m) or "Aucune observation pour ce match.")
        else:
            passage(maintenant())
    except (subprocess.CalledProcessError, OSError, ValueError) as err:
        sys.exit(f"! fil des observations impossible ({err})")
