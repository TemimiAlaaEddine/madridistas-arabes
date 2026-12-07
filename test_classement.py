"""Exercice de classement des opinions (7 déc.) : trio du jour, enregistrement, exemples donnés au tri."""
import sqlite3
import sys
import tempfile
from datetime import date
from pathlib import Path

import classement as c
import selection as s

sys.stdout.reconfigure(encoding="utf-8")
con = sqlite3.connect(":memory:")
s.connexion_plan(con)
ops = [("a", "Marca", "Thèse forte", 9, "11:00"), ("b", "AS", "Inédite", 8, "12:00"), ("c", "Marca", "Même journal", 3, "13:00"),
       ("d", "ABC", "Faible", 4, "14:00"), ("e", "SER", "Player Ratings: X 1-1 Real", 2, "15:00"), ("f", "El País", "Veille", 2, "04:00")]
for lien, journal, titre, score, h in ops:
    con.execute("INSERT INTO decisions (date, lien, journal, titre, type, decision, actuel, score) VALUES (?,?,?,?,'opinion','PUBLISH','garde',?)",
                (f"2026-12-07T{h}:00", lien, journal, titre, score))
con.execute("INSERT INTO plan_opinions (lien, creneau, etat) VALUES ('a', 'x', 'choisie')")
t = c.trio(con, date(2026, 12, 7))
assert [o["lien"] for o in t] == ["a", "b", "d"], t  # publiée la mieux notée, non publiée la mieux notée, la plus faible d'un autre journal
assert c.trio(con, date(2026, 12, 8)) == [], "pas trois opinions : pas de trio"

with tempfile.TemporaryDirectory() as tmp:
    c.FICHIER = Path(tmp) / "classements.json"
    assert c.exemples() == ""
    c.enregistrer(con, date(2026, 12, 7), ["B", "A", "C"])
    assert [o["lien"] for o in c.lire()[0]["ordre"]] == ["b", "a", "d"]
    assert "AS, « Inédite » > Marca, « Thèse forte » > ABC, « Faible »" in c.exemples()
    assert c.a_classer(con, date(2026, 12, 8)) == [], "jour déjà classé"
    try:
        c.enregistrer(con, date(2026, 12, 7), ["A", "A", "C"])
        raise AssertionError("lettres invalides acceptées")
    except SystemExit:
        pass
print("OK classement des opinions")
