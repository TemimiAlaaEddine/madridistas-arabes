"""Vérification rapide : python test_whoscored.py"""
import json
import sys

import whoscored as w

sys.stdout.reconfigure(encoding="utf-8")  # console Windows : l'arabe fait échouer print

donnees = {"score": "0 : 3", "home": {"name": "Valencia", "formations": [{"formationName": "532", "startMinuteExpanded": 0}, {"formationName": "4411", "startMinuteExpanded": 49}, {"formationName": "4411", "startMinuteExpanded": 62}], "players": []},
           "away": {"name": "Real Madrid", "formations": [{"formationName": "4231", "startMinuteExpanded": 0}], "players": [
               {"name": "Arda Güler", "position": "AMR", "isFirstEleven": True,
                "stats": {"ratings": {"0": 6.0, "36": 8.1, "95": 9.2}, "passesKey": {"10": 1.0, "40": 2.0},
                          "passesTotal": {"5": 44.0}, "passesAccurate": {"5": 38.0}}},
               {"name": "Lunin", "position": "Sub", "isFirstEleven": False, "stats": {}},
           ]}}
html = f"<script>require.config.params['args'] = {{ matchCentreData: {json.dumps(donnees)}, matchId: 1 }};</script>"

d = w.lire(html)
assert d["away"]["formations"][0]["formationName"] == "4231"
js = list(w.joueurs(d["away"]))
assert len(js) == 1, "le remplaçant non entré est ignoré"
assert js[0]["note"] == 9.2, "note de la dernière minute, pas la plus haute clé en texte"
assert js[0]["passes_cles"] == 3 and js[0]["passes"] == "38/44" and js[0]["tirs"] == 0
import contextlib, io
sortie = io.StringIO()
with contextlib.redirect_stdout(sortie):
    w.afficher(d)
assert "532 (dès 0e) -> 4411 (dès 49e)" + chr(10) in sortie.getvalue(), "remplacement sans changement de système ignoré"
# le score dit comment le match s'est fini (Atlético-Real du 12 mars 2025 : WhoScored écrit « 1 : 0* »)
for champs, attendu in (({"score": "0 : 3", "etScore": "", "pkScore": ""}, "0 : 3"),
                        ({"score": "4 : 4*", "etScore": "4 : 4", "pkScore": ""}, "4 : 4 après prolongation"),
                        ({"score": "1 : 0*", "etScore": "1 : 0", "pkScore": "2 : 4"}, "1 : 0 après prolongation, tirs au but 2 : 4")):
    assert w.lire("matchCentreData: " + json.dumps(champs))["score"] == attendu
print("OK")
