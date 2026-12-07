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
ops = [("a", "Marca", "Thèse forte", 7, "21212", "11:00"), ("b", "AS", "Inédite", 7, "12122", "12:00"),
       ("c", "Marca", "Même journal", 7, "21212", "13:00"), ("d", "ABC", "Faible", 7, "21212", "14:00"),
       ("g", "Relevo", "Haut mais seul", 9, None, "09:00"), ("h", "El Mundo", "Même note, toutes publiées", 5, None, "10:00"),
       ("i", "COPE", "Même note, toutes publiées", 5, None, "10:30"), ("j", "Onda Cero", "Même note, toutes publiées", 5, None, "10:45"),
       ("e", "SER", "Player Ratings: X 1-1 Real", 7, None, "15:00"), ("f", "El País", "Veille", 7, None, "04:00")]
for lien, journal, titre, score, grille, h in ops:
    con.execute("INSERT INTO decisions (date, lien, journal, titre, type, decision, actuel, score, grille) VALUES (?,?,?,?,'opinion','PUBLISH','garde',?,?)",
                (f"2026-12-07T{h}:00", lien, journal, titre, score, grille))
con.executemany("INSERT INTO plan_opinions (lien, creneau, etat) VALUES (?, 'x', 'choisie')", [("a",), ("h",), ("i",), ("j",)])
t = c.trio(con, date(2026, 12, 7))
# même note, publiées et non publiées mêlées (le 5 n'est fait que de publiées), un seul Marca ; notes des joueurs et veille exclues
assert [o["lien"] for o in t] == ["a", "b", "d"] and t[1]["grille"] == "12122", t
con.execute("UPDATE plan_opinions SET etat = 'x' WHERE lien = 'a'")
assert {o["lien"] for o in c.trio(con, date(2026, 12, 7))} == {"a", "b", "d"}, "sans coupure : la note la plus haute à égalité"
con.execute("UPDATE plan_opinions SET etat = 'choisie' WHERE lien = 'a'")
c2 = sqlite3.connect(":memory:")
s.connexion_plan(c2)
c2.executemany("INSERT INTO decisions (date, lien, journal, titre, type, decision, actuel, score) VALUES (?,?,?,'T','opinion','PUBLISH','garde',?)",
               [("2026-12-07T10:00:00", "x", "AS", 9), ("2026-12-07T10:00:00", "y", "ABC", 6), ("2026-12-07T10:00:00", "z", "SER", 5),
                ("2026-12-07T10:00:00", "w", "COPE", 2)])
assert [o["lien"] for o in c.trio(c2, date(2026, 12, 7))] == ["x", "y", "z"], "pas d'égalité : les notes les plus proches"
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
