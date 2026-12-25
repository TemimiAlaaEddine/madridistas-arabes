"""Tests du recrutement peña (pena.py) : trois cas d'événement, plafond d'une signature par jour, heures."""
import sqlite3
import sys
from datetime import datetime, timedelta

import pena
import threads as t

sys.stdout.reconfigure(encoding="utf-8")

MATCH = {"match": "Real Madrid vs LASK", "debut": "2027-01-19T20:00:00", "heure_fixee": True}
COMPTEUR = {"fondateurs": 8, "premium": "8/10", "objectif": 50}
AVANT = datetime(2027, 1, 18, 15, 0)  # veille du match, dans la fenêtre de 72 h

# cas en ligne : rendez-vous dans le groupe, sans lieu, heures de Montréal et de Madrid
con = sqlite3.connect(":memory:")
sig = pena.signature_du_jour(con, [MATCH], utc=AVANT,
                             evenements=[{"date": "2027-01-19", "adversaire": "LASK", "type": "en_ligne"}])
assert "en ligne, dans le groupe" in sig and "Café" not in sig, sig
assert "mardi 19 à 15 h 00 à Montréal (mardi 19 à 21 h 00 à Madrid)" in sig, sig
assert "8 fondateurs engagés, 8/10 Premium, objectif 50 membres" in sig, sig
assert pena.GROUPE in sig and "peña officielle 2027" in sig, sig
print("OK cas en ligne")

# plafond : une signature par jour (heure de Montréal), la suivante le lendemain
pena.noter_signature(con, "123", utc=AVANT)
assert pena.signature_du_jour(con, [MATCH], utc=AVANT, evenements=[]) == "", "déjà partie aujourd'hui"
lendemain = datetime(2027, 1, 19, 15, 0)
assert pena.signature_du_jour(con, [MATCH], utc=lendemain, evenements=[]) != "", "nouveau jour, nouvelle signature"
print("OK plafond d'une par jour")

# cas aucun événement (défaut) : heure et invitation seulement, aucun lieu, pas de « ensemble »
sig = pena.texte_signature(MATCH, datetime(2027, 1, 19, 20, 0), None, COMPTEUR)
assert sig.startswith("⚪ Real Madrid vs LASK") and "ensemble" not in sig and "retrouve" not in sig, sig
print("OK cas aucun événement")

# cas confirmé : le lieu validé paraît ; sans lieu, on retombe sur le cas par défaut
debut = datetime(2027, 1, 24, 20, 0)
betis = {"match": "Real Madrid vs Betis", "debut": "2027-01-24T20:00:00", "heure_fixee": True}
sig = pena.texte_signature(betis, debut, {"type": "confirme", "lieu": "Café Conca d'Oro"}, COMPTEUR)
assert "on se retrouve au Café Conca d'Oro" in sig, sig
sig = pena.texte_signature(betis, debut, {"type": "confirme"}, COMPTEUR)
assert "retrouve" not in sig, "confirmé sans lieu : jamais de lieu inventé"
print("OK cas confirmé")

# hors fenêtre ou heure non fixée : pas de signature
loin = datetime(2027, 1, 10, 15, 0)
assert pena.signature_du_jour(sqlite3.connect(":memory:"), [MATCH], utc=loin, evenements=[]) == ""
sans_heure = dict(MATCH, heure_fixee=False)
assert pena.signature_du_jour(sqlite3.connect(":memory:"), [sans_heure], utc=AVANT, evenements=[]) == ""
coup_envoi = datetime(2027, 1, 19, 20, 0)
assert pena.signature_du_jour(sqlite3.connect(":memory:"), [MATCH], utc=coup_envoi, evenements=[]) == "", "match commencé"
print("OK fenêtre et heure fixée")

# le fichier d'événements réel se lit et contient le LASK en ligne, pas le Betis non confirmé
evenements = pena.lire_evenements()
assert pena.evenement_pour(MATCH, evenements)["type"] == "en_ligne"
assert pena.evenement_pour(betis, evenements) is None, "Betis non confirmé : invisible"
print("OK fichier d'événements")

# sur la Page : une blessure publiée d'abord ne porte rien, la liste des convoqués porte la signature, la composition du même jour non
con = sqlite3.connect(":memory:")
con.row_factory = sqlite3.Row
con.execute("CREATE TABLE articles (id INTEGER PRIMARY KEY, lien, titre_original, titres_fb, section, mode, date, image, journal, auteur)")
t.connexion_page(con)
t.connexion_posts(con)
maintenant = t.maintenant()
for i, (titre, tweet) in enumerate([("Blessure grave", "🚑 إصابة"), ("La liste", "📝 القائمة"), ("Le onze", "📋 التشكيلة")], 1):
    con.execute("INSERT INTO articles VALUES (?, ?, 'LASK', ?, 'actus', 'info', ?, '', 'AS', '')",
                (i, f"https://ex.com/{i}", '{"fr": "%s"}' % titre, maintenant.isoformat(timespec="seconds")))
    con.execute("INSERT INTO posts (article_id, tweet) VALUES (?, ?)", (i, tweet))
demain = dict(MATCH, debut=(maintenant + timedelta(hours=24)).isoformat(timespec="seconds"))
envois = []
t.CONFIG.update(facebook_page_token="j", facebook_page_id="42")
t.calendrier.lire_matchs = lambda: [demain]
t.graph_publier = lambda page, envoi, champs, jeton: envois.append(champs["message"]) or {"id": f"42_{len(envois)}"}
assert t.vers_page(con) == 3, envois
assert [pena.GROUPE in e for e in envois] == [False, True, False], envois
print("OK publications de match seulement")
print("test_pena : OK")
