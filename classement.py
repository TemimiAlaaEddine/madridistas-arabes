"""Exercice de classement des opinions (7 déc.) : chaque jour, 3 opinions de la veille que l'utilisateur classe de 1 à 3 (/classement),
pendant 14 jours. Les classements (classements.json) sont donnés au tri comme exemples de ses préférences (generer_site.trier).

python classement.py               : trios des jours pas encore classés (veille comprise)
python classement.py 2026-12-07 B A C : enregistre le classement du jour, du préféré au moins aimé
"""
import json
import sqlite3
import sys
from datetime import date, datetime, timedelta

from commun import BASE
from selection import NOTES_MATCH

FICHIER = BASE / "classements.json"
DEBUT, JOURS = date(2026, 12, 7), 14


def lire():
    try:
        return json.loads(FICHIER.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def trio(con, jour):
    """3 opinions notées avec la grille et retenues le `jour` (6 h-minuit à Madrid), de journaux différents : la mieux notée des
    publiées, la mieux notée des non publiées, puis la moins bien notée ; [] s'il n'y en a pas trois."""
    from threads import heure_madrid
    six = datetime.combine(jour, datetime.min.time()) + timedelta(hours=6)
    debut = six - (heure_madrid(six) - six)  # 6 h à Madrid, en UTC
    fin = debut + timedelta(hours=18)
    publiees = {l for (l,) in con.execute("SELECT lien FROM plan_opinions WHERE etat IN ('choisie', 'groupe')")}
    ops = con.execute("SELECT lien, journal, titre, score FROM decisions WHERE type = 'opinion' AND actuel = 'garde'"
                      " AND decision = 'PUBLISH' AND score IS NOT NULL AND date >= ? AND date < ? ORDER BY score DESC, id",
                      (debut.isoformat(timespec="seconds"), fin.isoformat(timespec="seconds"))).fetchall()
    ops = [o for o in ops if not NOTES_MATCH.search(o[2] or "")]  # notes des joueurs : pas une opinion à juger
    vus, choix = set(), []
    for filtre in (lambda o: o[0] in publiees, lambda o: o[0] not in publiees, lambda o: True):
        pool = [o for o in ops if filtre(o) and o[1] not in {c[1] for c in choix} and o[0] not in vus]
        if len(choix) == 2:
            pool = pool[::-1]  # la moins bien notée
        if pool:
            choix.append(pool[0])
            vus.add(pool[0][0])
    return [{"lien": l, "journal": j, "titre": t, "score": s, "publiee": l in publiees} for l, j, t, s in choix] if len(choix) == 3 else []


def a_classer(con, aujourdhui):
    faits = {c["jour"] for c in lire()}
    jours = [DEBUT + timedelta(days=i) for i in range(JOURS)]
    return [(j, t) for j in jours if j < aujourdhui and j.isoformat() not in faits and (t := trio(con, j))]


def enregistrer(con, jour, ordre):
    t = trio(con, jour)
    if not t or sorted(ordre) != ["A", "B", "C"]:
        raise SystemExit("classement attendu : un jour qui a son trio, puis les trois lettres A, B, C, du préféré au moins aimé")
    tous = [c for c in lire() if c["jour"] != jour.isoformat()] + [{"jour": jour.isoformat(), "ordre": [t["ABC".index(x)] for x in ordre]}]
    FICHIER.write_text(json.dumps(sorted(tous, key=lambda c: c["jour"]), ensure_ascii=False, indent=1), encoding="utf-8")


def exemples(n=14):
    """Texte des derniers classements pour le prompt du tri ; vide s'il n'y en a pas."""
    lignes = [" > ".join(f"{o['journal']}, « {o['titre']} »" for o in c["ordre"]) for c in lire()[-n:]]
    return ("Classements de l'utilisateur (du préféré au moins aimé ; note la grille pour respecter cet ordre) :\n"
            + "\n".join(f"- {l}" for l in lignes) + "\n") if lignes else ""


if __name__ == "__main__":
    from commun import DB_PATH, restaurer_base
    from threads import heure_madrid
    from commun import maintenant
    sys.stdout.reconfigure(encoding="utf-8")
    restaurer_base(DB_PATH)
    con = sqlite3.connect(DB_PATH)
    if len(sys.argv) == 5:
        enregistrer(con, date.fromisoformat(sys.argv[1]), [x.upper() for x in sys.argv[2:]])
        print(f"Classement du {sys.argv[1]} enregistré ({len(lire())} sur {JOURS}).")
    else:
        restants = a_classer(con, heure_madrid(maintenant()).date())
        print(f"{len(lire())} classement(s) sur {JOURS} ; à classer : {len(restants)}")
        for j, t in restants:
            print(f"\n{j}")
            for lettre, o in zip("ABC", t):
                print(f"  {lettre}. {o['journal']} | {o['titre']}\n     {o['lien']}")
