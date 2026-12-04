"""Relecture des pages refusées par Bright Data (commun.lire_page_secours) : python test_commun.py"""
import sys
import tempfile
import urllib.error
from pathlib import Path

import commun
import match

sys.stdout.reconfigure(encoding="utf-8")
vrais = (commun.lire_page, match.bright_data, commun.DB_PATH)
appels = []


def refus(code):
    def lire(u):
        raise urllib.error.HTTPError(u, code, "x", None, None)
    return lire


with tempfile.TemporaryDirectory() as d:
    try:
        commun.DB_PATH = Path(d) / "t.db"
        commun._quota_bright[:] = [True]
        match.bright_data = lambda u: appels.append(u) or "page BD"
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
        commun._quota_bright[:], match.bright_data = [True], vide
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
        commun.lire_page, match.bright_data, commun.DB_PATH = vrais
        commun._quota_bright.clear()
print("test_commun : OK")
