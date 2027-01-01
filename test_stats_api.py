"""Tests des stats X par API (stats_api.py) : lecture de Buffer, arrêt de la pagination, bilan, pannes signalées."""
import sqlite3
import sys
from datetime import datetime, timedelta

import stats_api

sys.stdout.reconfigure(encoding="utf-8")

FIN = datetime(2027, 1, 4, 6, 0)  # lundi


def noeud(numero, date, texte="📰 خبر | ماركا | titre", **metriques):
    """Post dans la forme réelle de Buffer (relevée le 26 déc. 2026)."""
    return {"cursor": str(numero), "node": {
        "id": f"b{numero}", "text": texte, "externalLink": f"https://x.com/126629344/status/{numero}", "dueAt": date,
        "metrics": [{"type": k, "value": v} for k, v in metriques.items()]}}


# lecture : métriques additionnées, post trop vieux écarté, pages suivantes plus lues dès qu'une page est entièrement trop vieille
PAGES = [
    [noeud(111, "2027-01-03T10:00:00.000Z", impressions=700, reactions=38, comments=5, reposts=9, clicks=2, engagementRate=7.71)],
    [noeud(222, "2026-12-10T10:00:00.000Z", impressions=50), noeud(888, "2026-11-02T10:00:00.000Z")],
    [noeud(999, "2026-11-01T10:00:00.000Z")],
    [noeud(1000, "2026-10-01T10:00:00.000Z")],
]
appels = []


def faux_buffer(requete, variables):
    appels.append(variables["apres"])
    i = len(appels) - 1
    return {"posts": {"edges": PAGES[i], "pageInfo": {"hasNextPage": i < len(PAGES) - 1, "endCursor": f"page{i + 1}"}}}


lus = stats_api.posts_buffer(FIN - timedelta(days=28), appel=faux_buffer)
assert [p["id"] for p in lus] == ["111", "222"], lus
assert lus[0]["vues"] == 700 and lus[0]["interactions"] == 54, "engagementRate n'est pas une interaction"
assert appels == [None, "page1", "page2"], appels
print("OK lecture Buffer")

# bilan : post relié à la base, et post inconnu de la base classé à l'heure donnée par Buffer
con = sqlite3.connect(":memory:")
con.row_factory = sqlite3.Row
con.execute("CREATE TABLE liens_x (typefully TEXT PRIMARY KEY, url TEXT, date TEXT)")
con.execute("CREATE TABLE articles (id INTEGER PRIMARY KEY, section TEXT, mode TEXT, journal TEXT)")
con.execute("CREATE TABLE posts (article_id INTEGER, typefully TEXT)")
con.execute("INSERT INTO liens_x VALUES ('42', 'https://x.com/compte/status/111', '2027-01-03T10:00:00')")
con.execute("INSERT INTO articles VALUES (1, 'actus', 'info', 'Marca')")
con.execute("INSERT INTO posts VALUES (1, '42')")
texte = stats_api.bilan(FIN, con=con, lire=lambda depuis: lus)
assert "2 posts lus dans Buffer" in texte and "| Nouvelle | 1 |" in texte and "| Vues | 700 | 0 |" in texte, texte
assert "matin (7-12 h) | 2 |" in texte and "heure inconnue" not in texte, texte
# à type égal : B ne donne que des opinions, aussi vues que celles de A -> écart nul malgré une médiane brute plus haute ; C trop maigre
_p = lambda j, genre, vues, n: [{"journal": j, "type": genre, "vues": vues}] * n  # noqa: E731
_t = stats_api.sources_a_type_egal(_p("A", "Opinion", 40, 10) + _p("A", "Nouvelle", 20, 30) + _p("B", "Opinion", 40, 12) + _p("C", "Opinion", 90, 9)
                                   + _p("D", "Nouvelle", 10, 10) + _p("—", "Autre", 500, 20))
assert _t[2:] == ["| A | 40 | +0 % |", "| B | 12 | +0 % |", "| D | 10 | -50 % |"], _t
print("OK bilan")


# Buffer en panne : signalé, jamais une exception
def en_panne(depuis):
    raise OSError("429")


assert "⚠️ Buffer : 429" in stats_api.bilan(FIN, con=con, lire=en_panne)
print("OK panne signalée")
print("test_stats_api : OK")
