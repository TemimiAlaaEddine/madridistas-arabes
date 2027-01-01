"""Relecture des pages refusées par Bright Data (commun.lire_page_secours), sauvegarde dans le dépôt (commun.pousser) : python test_commun.py"""
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
from pathlib import Path

import commun

sys.stdout.reconfigure(encoding="utf-8")
vrais = (commun.lire_page, commun.bright_data, commun.DB_PATH)
appels = []


def refus(code):
    def lire(u):
        raise urllib.error.HTTPError(u, code, "x", None, None)
    return lire


with tempfile.TemporaryDirectory() as d:
    try:
        commun.DB_PATH = Path(d) / "t.db"
        commun._quota_bright[:] = [True]
        commun.bright_data = lambda u: appels.append(u) or "page BD"
        commun.lire_page = lambda u: "page simple"
        assert commun.lire_page_secours("u0", une_fois=True) == "page simple" and appels == [], "lecture simple : gratuite"
        commun.lire_page = refus(403)
        assert commun.lire_page_secours("u1", une_fois=True) == "page BD" and appels == ["u1"]
        try:  # article déjà relu une fois : l'erreur d'origine remonte, pas de 2e requête payante
            commun.lire_page_secours("u1", une_fois=True)
            raise AssertionError("2e relecture")
        except urllib.error.HTTPError as err:
            assert err.code == 403 and appels == ["u1"]
        assert commun.lire_page_secours("u1") == "page BD" and appels == ["u1", "u1"], "direct : toujours relu"
        commun.lire_page = refus(404)
        try:  # page introuvable : pas un refus, pas de Bright Data
            commun.lire_page_secours("u2")
            raise AssertionError("404 relue")
        except urllib.error.HTTPError as err:
            assert err.code == 404 and len(appels) == 2
        commun.lire_page, commun._quota_bright[:] = refus(403), [False]
        try:  # quota projeté au-delà de 80 % : plus de relecture d'article
            commun.lire_page_secours("u3", une_fois=True)
            raise AssertionError("quota ignoré")
        except urllib.error.HTTPError:
            assert len(appels) == 2
        def vide(u):
            raise ValueError("réponse vide")
        commun._quota_bright[:], commun.bright_data = [True], vide
        try:  # Bright Data en échec : noté comme essayé (ok = 0), jamais réessayé
            commun.lire_page_secours("u4", une_fois=True)
            raise AssertionError("échec avalé")
        except ValueError:
            pass
        import sqlite3
        con = sqlite3.connect(commun.DB_PATH)
        assert dict(con.execute("SELECT lien, ok FROM relus_bright")) == {"u1": 1, "u4": 0}
        con.close()
    finally:
        commun.lire_page, commun.bright_data, commun.DB_PATH = vrais
        commun._quota_bright.clear()
print("OK relecture par Bright Data")

# sauvegarde, sur de vrais dépôts Git : « ici » enregistre pendant qu'un autre envoi part d'« ailleurs »
with tempfile.TemporaryDirectory() as d:
    d = Path(d)

    def git(ou, *args):
        return subprocess.run(["git", *args], cwd=d / ou, capture_output=True, text=True, encoding="utf-8", check=True).stdout

    def envoyer(fichier, texte):
        git("ailleurs", "pull", "-q", "--rebase")
        (d / "ailleurs" / fichier).write_text(texte)
        git("ailleurs", "add", "."), git("ailleurs", "commit", "-qm", "autre"), git("ailleurs", "push", "-q")

    def depot(fichier):
        return git("depot.git", "show", f"main:{fichier}")

    def devance(cmd, **options):  # l'autre envoi arrive entre la mise à jour et l'envoi, une fois
        if cmd[:2] == ["git", "push"] and options["cwd"] == d / "ici" and passes:
            envoyer("autre.txt", passes.pop())
        return vrais[0](cmd, **options)

    git("", "init", "-q", "--bare", "-b", "main", "depot.git")
    for nom in ("ailleurs", "ici"):
        git("", "clone", "-q", "depot.git", nom)
        git(nom, "config", "user.name", "t"), git(nom, "config", "user.email", "t@t")
        if nom == "ailleurs":
            for f in ("commun.py", "config.json"):
                shutil.copy(commun.BASE / f, d / nom)
            git(nom, "add", "."), git(nom, "commit", "-qm", "base"), git(nom, "push", "-q", "origin", "HEAD")
    etat, attentes, passes = d / "ici" / "etat.json", [], ["1"]
    vrais = (subprocess.run, time.sleep, commun.BASE)
    try:
        subprocess.run, time.sleep, commun.BASE = devance, attentes.append, d / "ici"
        etat.write_text("1")
        assert commun.pousser("un", etat) and (depot("etat.json"), depot("autre.txt"), attentes) == ("1", "1", [0, 5]), "devancé : 2e essai"
        git("ici", "remote", "set-url", "origin", str(d / "absent.git"))
        etat.write_text("2")
        assert commun.pousser("deux", etat, essais=1) is False and depot("etat.json") == "1", "GitHub injoignable"
        git("ici", "remote", "set-url", "origin", str(d / "depot.git"))
        assert commun.pousser("rien de neuf", etat) and depot("etat.json") == "2", "GitHub revenu : l'envoi en retard part"
        envoyer("etat.json", "ailleurs")
        etat.write_text("3")
        assert commun.pousser("trois", etat, essais=1) is False and etat.read_text() == "3", "conflit : refusé, et le fichier reste lisible"
        assert commun.pousser("trois", etat, prioritaire=True) and depot("etat.json") == "3", "conflit : cette version l'emporte"
    finally:
        subprocess.run, time.sleep, commun.BASE = vrais
    # la commande des workflows : fichiers et dossiers, et un échec qui fait échouer l'étape
    commande = lambda *args: subprocess.run([sys.executable, "commun.py", "--pousser", *args], cwd=d / "ici", capture_output=True).returncode  # noqa: E731
    (d / "ici" / "scripts").mkdir()
    etat.write_text("4"), (d / "ici" / "scripts" / "a.md").write_text("a")
    assert commande("--prioritaire", "quatre : match", "etat.json", "scripts") == 0 and (depot("etat.json"), depot("scripts/a.md")) == ("4", "a")
    assert git("depot.git", "log", "-1", "--format=%s", "main").strip() == "quatre : match" and commande("cinq", "absent.json") == 1
a_la_main = [f.name for f in (commun.BASE / ".github" / "workflows").glob("*.yml") if "git push" in f.read_text(encoding="utf-8")]
assert not a_la_main, f"sauvegarde à faire par commun.py --pousser : {a_la_main}"
print("OK sauvegarde dans le dépôt")
