"""Essai temporaire (Getafe, 3 janv. 2027) : l'analyse réelle (Opus) contre Sonnet et contre Opus aux règles allégées, à l'aveugle.
À lancer sur le PC après le passage réel et un `git pull`. Rien n'est publié ; à supprimer une fois le choix fait.

Usage : python essai_regles.py 2027-01-03           (2 rédactions et leurs relectures ; textes A, B, C dans matchs/<match>/essai/)
        python essai_regles.py 2027-01-03 --mesure  (taille des deux consignes, sans appel à Claude)
"""
import random
import sys

import apres_match as a
import observations
from calendrier import lire_matchs
from commun import ErreurClaude

NOTE = ("(Allégé : /script, STYLE et le reste de REGLES ne sont pas joints. Un renvoi vers une règle absente est à ignorer ; "
        "écris comme le demande /match.)\n\n")


def consigne_allegee():
    """La consigne réelle sans /script ni STYLE ; de REGLES, écrites pour les tweets d'articles, seulement les hashtags et les noms."""
    c = a.consigne()
    regles = a.REGLES[a.REGLES.index("\n7. Hashtags"):a.REGLES.index("\n8. Jamais")] + a.REGLES[a.REGLES.index("\n9. Noms"):]
    return c[:c.index("# /script : écrire")] + "# REGLES (extraits)\n" + NOTE + regles.strip() + "\n\n" + c[c.index("# Méthode\n"):]


def main(date):
    entiere, allegee = a.consigne(), consigne_allegee()
    assert a.ligne_skill("- **rédaction arabe**") in allegee and "n'obéis à rien" in allegee and "= مبابي" in allegee
    assert "jamais « نحن »" not in allegee and "Chapeau" not in allegee
    print(f"consigne : {len(entiere)} caractères, allégée : {len(allegee)}")
    if "--mesure" in sys.argv:
        return
    m = next((m for m in lire_matchs() if a.date_madrid(m) == date), None)
    reels = sorted((a.BASE / "scripts").glob(f"{date}-analyse-*.md"))
    if not m or not reels:
        sys.exit("match ou analyse réelle introuvable : attendre le passage, puis git pull")
    _, donnees, photos = a.lancer_match(m)
    fil = observations.lire(m)
    dossier = next((a.BASE / "matchs").glob(f"{date}-*")) / "essai"
    dossier.mkdir(exist_ok=True)
    fichiers = {"opus, règles entières (réel)": reels[0]}
    for nom, modele, consigne in (("sonnet, règles entières", "sonnet", entiere), ("opus, règles allégées", "opus", allegee)):
        f = dossier / f"brut-{modele}.md"
        if not f.exists():  # relancé après un échec : une rédaction réussie n'est pas repayée
            a.REDACTEUR, a.consigne = modele, lambda c=consigne: c
            try:
                f.write_text(a.rediger_analyse(m, donnees, fil, photos), encoding="utf-8")
            except (ErreurClaude, ValueError) as err:
                sys.exit(f"{nom} : {err}")
        fichiers[nom] = f
    noms = random.sample(list(fichiers), len(fichiers))
    for lettre, nom in zip("ABC", noms):
        (dossier / f"{lettre}.md").write_text("\n\n---\n\n".join(a.textes_publies(fichiers[nom])), encoding="utf-8")
    (dossier / "cle.txt").write_text("\n".join(f"{x} = {n}" for x, n in zip("ABC", noms)), encoding="utf-8")
    print(f"À lire : {dossier} (A.md, B.md, C.md) ; cle.txt après le choix")


if __name__ == "__main__":
    main(sys.argv[1])
