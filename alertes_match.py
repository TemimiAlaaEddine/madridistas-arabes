"""Alertes des ratés du jour de match (passage principal, après chaque passage) : chaque étape « ratée » de la carte « Match »
du tableau de bord qui se rattrape (elle a un bouton : direct de conférence pas lancé 30 min après la fin du match, direct du
match muet, tweets joueurs ou analyse en échec) ouvre une issue GitHub, une seule fois : l'utilisateur la reçoit par e-mail et dans l'application
GitHub, avec le lien du bouton. Rattrapée, l'issue se ferme seule. Demande du 29 nov. : le 28, l'utilisateur a remarqué lui-même,
37 min après la fin du match, que la conférence n'était pas sortie.

    python alertes_match.py   (GH_TOKEN : droit d'écrire les issues)
"""
import json
import os
import sqlite3
import subprocess
import sys

from commun import DB_PATH, maintenant, restaurer_base

PREFIXE = "Raté : "
TABLEAU = "https://temimialaaeddine.github.io/madridistas-arabes/#match"


def rates(carte, proprietaire=None):
    """[(titre de l'issue, corps)] des étapes ratées qui se rattrapent (elles ont un bouton). proprietaire : compte GitHub
    mentionné en tête, pour une notification sûre (e-mail, application)."""
    if not carte:
        return []
    mention = f"@{proprietaire} " if proprietaire else ""
    sortie = []
    for x in (x for p in ("avant", "pendant", "apres") for x in carte[p]):
        # alerte : raté sans bouton qu'il faut quand même signaler (conférence d'avant-match manquée, 5 déc.)
        if x["etat"] == "rate" and (x.get("bouton") or x.get("alerte")):
            suite = (f"👉 [{x['bouton'][0]}]({x['bouton'][1]}) — ouvre l'issue de commande, puis clique « Submit new issue »."
                     if x.get("bouton") else f"👉 [{x['lien'][0]}]({x['lien'][1]})" if x.get("lien") else "")
            corps = (f"{mention}**{x['nom']}** ({carte['match']}, {carte['quand']}, heure de Madrid) : {x['detail']}.\n\n"
                     f"Ton action : {x.get('action') or ''}\n\n{suite}\n\nTableau de bord : {TABLEAU}\n\n"
                     "Cette issue se ferme seule quand le raté est rattrapé.")
            sortie.append((f"{PREFIXE}{x['nom']} — {carte['match']} ({carte['quand']})", corps))
    return sortie


def gh(*args):
    """Sortie de la commande ; refus : OSError avec la raison de GitHub, sans la commande, qui contient tout le texte à poster."""
    r = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8")
    if r.returncode:
        raise OSError(f"gh {' '.join(args[:2])} : {r.stderr.strip()}")
    return r.stdout


def synchroniser(attendues, existantes, ouvrir, fermer):
    """Ouvre les alertes pas encore ouvertes (jamais deux fois la même, même fermée), ferme les ouvertes rattrapées.
    existantes : [(numéro, titre, état « OPEN »/« CLOSED »)]. Renvoie (ouvertes, fermées)."""
    titres = {t for _, t, _ in existantes}
    ouvertes = [ouvrir(t, c) or t for t, c in attendues if t not in titres]
    voulues = {t for t, _ in attendues}
    fermees = [fermer(n) or t for n, t, etat in existantes if etat == "OPEN" and t.startswith(PREFIXE) and t not in voulues]
    return ouvertes, fermees


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    import statut
    restaurer_base(DB_PATH)
    con = sqlite3.connect(DB_PATH)
    attendues = rates(statut.carte_match(con, maintenant()), os.environ.get("GITHUB_REPOSITORY_OWNER"))
    con.close()
    try:
        existantes = [(i["number"], i["title"], i["state"]) for i in json.loads(gh(
            "issue", "list", "--state", "all", "--search", f'"{PREFIXE.strip()}" in:title', "--limit", "50",
            "--json", "number,title,state"))]
        ouvertes, fermees = synchroniser(
            attendues, existantes,
            lambda t, c: gh("issue", "create", "--title", t, "--body", c),
            lambda n: gh("issue", "close", str(n), "--comment",
                         "✅ L'étape n'est plus en échec sur la carte « Match » : rattrapée, ou la carte est passée au match suivant."))
    except (OSError, ValueError) as err:
        sys.exit(f"! alertes du jour de match impossibles ({err})")
    print(f"Alertes du jour de match : {len(attendues)} raté(s) à rattraper, {len(ouvertes)} issue(s) ouverte(s), {len(fermees)} fermée(s)")
