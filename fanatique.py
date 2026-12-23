"""Contrôle du module fanatique (P3 de l'audit du 28 nov.) : chaque chiffre d'un tweet de supporter doit venir des données que
l'agent a lues (règles de ton dans fanatique.md). Un chiffre introuvable n'empêche rien : le brouillon Typefully porte
« ⛔ chiffres à vérifier » dans son titre, et c'est l'utilisateur qui publie.

Référence, recalculée hors ligne depuis matchs/<dossier>/ (aucune requête) : la lecture du match en 6 étapes (bascules.py),
l'évaluation par poste (postes.py, du match et de la saison de chaque joueur cité), le résumé Opta de FotMob ; plus les
faits validés (connaissance.md) et l'histoire du club (histoire.md), que le ton fanatique invoque.

    python fanatique.py <fichier de tweets> <dossier du match>     (utilisé par /joueur et /match sur le PC)
    python fanatique.py <fichier de l'analyse>                     (paragraphes trop chargés en chiffres, /match)
"""
import json
import re
import subprocess
import sys
from pathlib import Path

from commun import BASE, CONFIG

CHIFFRES_AR = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫", "01234567890123456789.")
NOMBRE = re.compile(r"\d+(?:[.,]\d+)?")


def nombres(texte):
    """Nombres d'un texte (chiffres arabes ou latins, virgule ou point décimal), en chaînes normalisées « 3.4 »."""
    return [n.replace(",", ".") for n in NOMBRE.findall((texte or "").translate(CHIFFRES_AR))]


def present(n, reference):
    """n (« 78 », « 0.56 ») figure-t-il dans la référence, arrondi à sa précision (0.5634 -> 0.56), ou en pourcentage d'un
    ratio (0.78 -> 78) ?"""
    d = len(n.split(".")[1]) if "." in n else 0
    v = float(n)
    return any(round(r, d) == v or round(r * 100, d) == v for r in reference)


def a_verifier(tweet, reference):
    """Chiffres du tweet absents de la référence (hashtags exclus), dans l'ordre, sans doublon."""
    corps = re.sub(r"#\S+", "", tweet)
    return list(dict.fromkeys(n for n in nombres(corps) if not present(n, reference)))


UNITE = r"(?:واحد|اثن|ثلاث|أربع|خمس|ست|سبع|ثماني|تسع|عشر)\w*"
RAPPORT = re.compile(rf"{UNITE}(?: عشر\w*)? من {UNITE}")  # « تسعة من اثني عشر » : deux nombres en lettres
REPERE = re.compile(r"\d+-\d+|الدقيق\w+ (?:ال)?\d+(?: و\d+)?|\d+ (?:دقيقة|دقائق)|الدقائق (?:الـ?)?\d+")  # score, minute, durée : ils situent, ils ne prouvent rien


def trop_de_chiffres(texte, maxi=2):
    """[(nombre de chiffres, paragraphe)] des paragraphes d'une analyse qui en montrent plus de deux (une comparaison) ; listes
    « ▪️ », scores, minutes et durées exclus. Constat du 14 déc. : jusqu'à neuf dans un paragraphe malgré la règle."""
    trop = []
    for t in tweets_du_fichier(texte):
        for p in re.split(r"\n\s*\n", t):
            s = REPERE.sub("", p)
            n = len(nombres(s)) + 2 * len(RAPPORT.findall(s))
            if n > maxi and "▪️" not in p:
                trop.append((n, p.strip()))
    return trop


def blocs(texte):
    """Blocs de tweets d'un fichier de scripts/ (forme de /match et /joueur) : après le premier « --- », avant la première
    section « ## »."""
    return [b.strip() for b in texte.split("\n## ")[0].split("\n---\n")[1:] if b.strip()]


def tweets_du_fichier(texte):
    """Tweets d'un fichier de scripts/ (voir blocs), sans les lignes « [photo: …] » ni « [graphique: …] » ; un seul tweet
    accepté (/joueur)."""
    return [re.sub(r"(?m)^\[(?:photo|graphique):[^\]]*\]\s*$", "", b).strip() for b in blocs(texte)]


def sortie(*cmd):
    r = subprocess.run([sys.executable, *cmd], cwd=BASE, capture_output=True, text=True, encoding="utf-8", timeout=300)
    return r.stdout


def joueurs_cites(tweets):
    """Clés de config « personnes » des joueurs cités en hashtag (« #غولر » -> guler)."""
    noms = {p["nom"].split()[-1]: k for k, p in CONFIG.get("personnes", {}).items()}
    return list(dict.fromkeys(noms[h] for t in tweets for h in re.findall(r"#(\S+)", t) if h in noms))


SANS = re.compile(r"coord|location|id$|timestamp|seconds|color|slug|code$", re.I)  # positions et identifiants : pas des stats


def valeurs(objet, cle=""):
    """Nombres d'un JSON Sofascore (stats d'équipe, de chaque joueur, xG et xGOT des tirs), sans positions ni identifiants :
    les tweets citent l'xG d'un tir (Bellingham contre le Celta : 0.08, carte des tirs)."""
    if SANS.search(cle):
        return
    if isinstance(objet, dict):
        for k, v in objet.items():
            yield from valeurs(v, k)
    elif isinstance(objet, list):
        for v in objet:
            yield from valeurs(v, cle)
    elif isinstance(objet, (int, float)) and not isinstance(objet, bool):
        yield float(objet)


def reference(dossier, tweets):
    """Ensemble des nombres que l'agent a pu lire pour ce match et ces joueurs."""
    dossier = Path(dossier)
    sofa = set(valeurs(json.loads((dossier / "sofascore.json").read_text(encoding="utf-8")))) if (dossier / "sofascore.json").exists() else set()
    textes = [sortie("bascules.py", str(dossier)), sortie("postes.py", str(dossier))]
    textes += [sortie("postes.py", "--joueur", k) for k in joueurs_cites(tweets)]  # saison du joueur
    if (dossier / "fotmob.json").exists():
        import fotmob
        textes.append("\n".join(fotmob.resumer(json.loads((dossier / "fotmob.json").read_text(encoding="utf-8")))))
    for f in ("connaissance.md", "histoire.md"):
        if (BASE / f).exists():
            textes.append((BASE / f).read_text(encoding="utf-8"))
    return sofa | {float(n) for t in textes for n in nombres(t)}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) == 2:
        trop = trop_de_chiffres(Path(sys.argv[1]).read_text(encoding="utf-8"))
        print("\n\n".join(f"⛔ {n} chiffres | {p}" for n, p in trop) or "OK")
        sys.exit()
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    tweets = tweets_du_fichier(Path(sys.argv[1]).read_text(encoding="utf-8"))
    if not tweets:
        sys.exit("Aucun tweet lu (forme attendue : titre, contexte, « --- », puis les tweets séparés par « --- »).")
    ref = reference(sys.argv[2], tweets)
    for t in tweets:
        manque = a_verifier(t, ref)
        print(f"{'⛔ ' + ', '.join(manque) if manque else 'OK'} | {t.splitlines()[0][:80]}")
