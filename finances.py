"""Série annuelle sur les finances du club : détection des documents, puis placement des tweets validés sur les jours sans match.

    python finances.py detecter                              (workflow finances.yml : ouvre une issue, une seule fois par document)
    python finances.py programmer <fichiers.md> [--confirmer]    (sans --confirmer : montre les dates, n'envoie rien)
"""
import re
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

from calendrier import DUREE, URL as CALENDRIER, lire_matchs, prochains
from commun import BASE, lire_page, maintenant

ACTUALITE = "https://www.realmadrid.com/es-ES/noticias/club/actualidad"
COMPTES = "https://www.realmadrid.com/es-ES/el-club/transparencia/cuentas-anuales"
HEURES = (10, 17)  # UTC : deux tweets par jour au plus


def document(jour):
    """(titre de l'issue, page, motif du lien, dernier jour) du document attendu à cette date, sinon None. {an} : année de clôture."""
    an = jour.year
    if date(an, 7, 10) <= jour <= date(an, 8, 15):  # 17 juillet 2025, 28 juillet 2026
        return (f"Comptes {an} du club publiés : /finances juillet", ACTUALITE,
                rf'/es-ES/noticias/club/actualidad/(?=[^"#?]*(?:ejercicio|ebitda|ingresos|cuentas))[^"#?]*{an}[^"#?]*', date(an, 8, 15))
    if date(an, 11, 10) <= jour <= date(an, 12, 15):  # PDF du 17 novembre 2026
        return (f"Rapport économique {an} du club publié : /finances novembre", COMPTES,
                rf'/content/[^"#?]*Informe%20Econ[^"#?/]*{an}[^"#?/]*\.pdf', date(an, 12, 15))
    return None


def a_signaler(jour, page, notes):
    """(titre, texte) de l'issue à ouvrir, sinon None. `notes` : finances.md, qui nomme le rapport une fois traité. Les 3
    derniers jours (GitHub saute parfois un passage planifié), un document introuvable est signalé aussi."""
    titre, url, motif, fin = document(jour)
    if url == COMPTES and f"rapport économique {jour.year - 1}-{jour.year} du club" in notes:
        return None
    if lien := re.search(motif, page, re.I):
        return titre, f"En ligne : https://www.realmadrid.com{lien[0]}\n\nLance `/finances` dans Claude Code."
    if jour > fin - timedelta(days=3):
        return titre.replace("publiés", "introuvables").replace("publié", "introuvable"), f"Rien trouvé sur {url} : document en retard, renommé ou page changée. À chercher à la main."
    return None


def detecter(jour):
    if not document(jour):
        print("Hors période (10 juillet - 15 août, 10 novembre - 15 décembre) : rien à chercher.")
        return
    issue = a_signaler(jour, lire_page(document(jour)[1]), (BASE / "finances.md").read_text(encoding="utf-8"))
    if not issue:
        print("Rien de nouveau.")
        return
    gh = lambda *a: subprocess.run(["gh", "issue", *a], check=True, capture_output=True, text=True, encoding="utf-8").stdout
    if issue[0] in gh("list", "--state", "all", "--search", f'"{issue[0]}" in:title', "--json", "title", "--jq", ".[].title").splitlines():
        print("Déjà signalé.")
        return
    print(gh("create", "--title", issue[0], "--body", issue[1]))


def creneaux(n, utc, matchs, pris=()):
    """Les `n` premiers créneaux (UTC) libres après `utc` : ni dans les 24 h avant un match, ni dans les 24 h après sa fin (jour
    entier compté si l'heure n'est pas fixée). ValueError au-delà du dernier match connu : un match non annoncé pourrait y tomber."""
    plages = [(d - timedelta(hours=24), d + DUREE + timedelta(hours=24 if m.get("heure_fixee", True) else 48))
              for m in matchs for d in [datetime.fromisoformat(m["debut"])]]
    fin = max((b for _, b in plages), default=utc)
    libres, jour = [], datetime(utc.year, utc.month, utc.day)
    while len(libres) < n:
        if jour > fin:
            raise ValueError(f"{len(libres)} créneau(x) libre(s) pour {n} tweet(s) avant la fin du calendrier connu ({fin:%Y-%m-%d})")
        libres += [t for t in (jour + timedelta(hours=h) for h in HEURES) if utc + timedelta(hours=1) <= t < fin
                   and t not in pris and not any(a <= t < b for a, b in plages)]
        jour += timedelta(days=1)
    return libres[:n]


def lire_tweet(fichier):
    """(texte, images) d'un fichier de la série : le corps est entre les deux premiers « --- », images en « [photo: chemin] »."""
    corps = fichier.read_text(encoding="utf-8").split("\n---\n")[1]
    texte, images = corps.split("[photo:")[0].strip(), [BASE / x.strip() for x in re.findall(r"\[photo:([^\]]+)\]", corps)]
    if not texte or not images or not all(i.exists() for i in images):
        raise ValueError(f"{fichier.name} : texte ou image manquant")
    return texte, images


def deja_programme(fichier):
    """Envoi noté dans l'en-tête du fichier : Typefully ne liste que ses 50 derniers posts, soit quelques jours."""
    return "\nTypefully : " in fichier.read_text(encoding="utf-8").split("\n---\n")[0]


def noter(fichier, brouillon, quand):
    tete, reste = fichier.read_text(encoding="utf-8").split("\n---\n", 1)
    fichier.write_text(f"{tete.rstrip()}\n\nTypefully : {brouillon}, {quand:%Y-%m-%d %H:%M} UTC\n\n---\n{reste}", encoding="utf-8", newline="\n")


def programmer(fichiers, confirmer):
    import threads as t
    fichiers = sorted(map(Path, fichiers), key=lambda f: int(re.search(r"finances-(\d+)", f.stem)[1]))
    tweets = {f: lire_tweet(f) for f in fichiers}
    pris = {datetime.fromisoformat(d["scheduled_date"][:19]) for d in t.typefully_api("drafts?status=scheduled&limit=50")["results"]
            if (d.get("draft_title") or "").startswith("finances ")}
    a_faire = [f for f in fichiers if not deja_programme(f)]
    utc = maintenant()
    # page du club lue en direct : matchs.json n'est mis à jour que le lundi
    matchs = [m for m in lire_matchs() if datetime.fromisoformat(m["debut"]) <= utc] + prochains(lire_page(CALENDRIER), utc, 20)
    for f, quand in zip(a_faire, creneaux(len(a_faire), utc, matchs, pris)):
        print(f"{quand:%Y-%m-%d %H:%M} UTC  {f.name}")
        if not confirmer:
            continue
        texte, images = tweets[f]
        medias = [t.typefully_image(i.name, i.read_bytes()) for i in images]
        if not all(medias):
            raise SystemExit(f"{f.name} : image refusée, rien de programmé pour ce tweet ni les suivants")
        d = t.typefully_api("drafts", {"draft_title": f"finances {f.stem}", "publish_at": f"{quand.isoformat()}+00:00",
                                       "platforms": {"x": {"enabled": True, "posts": [{"text": texte, "media_ids": medias}]}}})
        noter(f, d["id"], quand)  # avant toute vérification : relancer la commande ne doit jamais publier deux fois
        post = t.typefully_api(f"drafts/{d['id']}")["platforms"]["x"]["posts"][0]
        print("  programmé" if post["text"].strip() == texte and len(post["media_ids"]) == len(medias) else "  ! À VÉRIFIER dans Typefully")
    if len(a_faire) < len(fichiers):
        print(f"{len(fichiers) - len(a_faire)} déjà programmé(s), laissé(s).")
    if a_faire and not confirmer:
        print("Rien envoyé. Ajoute --confirmer après l'accord de l'utilisateur.")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if sys.argv[1:] == ["detecter"]:
        detecter(maintenant().date())
    elif sys.argv[1:2] == ["programmer"] and (f := [a for a in sys.argv[2:] if a != "--confirmer"]):
        programmer(f, "--confirmer" in sys.argv)
    else:
        raise SystemExit(__doc__)
