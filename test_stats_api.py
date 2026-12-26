"""Tests des stats X par API (stats_api.py) : lecture défensive, dédoublonnage, recoupement, bilan partiel."""
import sqlite3
import sys
from datetime import datetime, timedelta

import stats_api

sys.stdout.reconfigure(encoding="utf-8")

FIN = datetime(2027, 1, 4, 6, 0)  # lundi

# Typefully : forme défensive, pagination, identifiant depuis l'URL si l'id n'est pas numérique
pages = [
    {"count": 2, "results": [
        {"id": "abc", "url": "https://x.com/compte/status/111", "text": "📰 خبر | ماركا | titre",
         "published_at": "2027-01-03T10:00:00Z", "impressions": 1000, "likes": 40, "comments": 5,
         "shares": 10, "saves": 8, "profile_clicks": 3}]},
    {"count": 2, "results": [
        {"x_post_id": 222, "text": "⭐ أداء | notes", "published_at": "2026-12-30T22:00:00Z",
         "metrics": {"impressions": 500, "engagements": 60}}]},
]
appels = []
def faux_typefully(chemin):
    appels.append(chemin)
    return pages[len(appels) - 1] if len(appels) <= 2 else {"count": 2, "results": []}
# limit=100 : une seule page suffit ici, on simule la pagination par un count plus grand que la page
pages[0] = {"count": 101, "results": pages[0]["results"] * 100}
lus = stats_api.posts_typefully(FIN - timedelta(days=28), FIN, appel=faux_typefully)
assert lus[0]["id"] == "111" and lus[0]["vues"] == 1000 and lus[0]["interactions"] == 66, lus[0]
assert any(p["id"] == "222" and p["interactions"] == 60 for p in lus)
print("OK lecture Typefully")

# Buffer : métriques normalisées, post trop vieux écarté
def faux_buffer(requete, variables):
    return {"posts": {"edges": [
        {"cursor": "a", "node": {"id": "b1", "text": "📰 خبر | ماركا | titre",
                                 "externalLink": "https://x.com/compte/status/111",
                                 "dueAt": "2027-01-03T10:00:00Z",
                                 "metrics": [{"type": "impressions", "value": 700},
                                             {"type": "reactions", "value": 38},
                                             {"type": "comments", "value": 5},
                                             {"type": "reposts", "value": 9}]}},
        {"cursor": "b", "node": {"id": "b2", "text": "vieux", "externalLink": "https://x.com/compte/status/999",
                                 "dueAt": "2026-11-01T10:00:00Z", "metrics": []}}],
        "pageInfo": {"hasNextPage": False, "endCursor": "b"}}}
lus_b = stats_api.posts_buffer(FIN - timedelta(days=28), appel=faux_buffer)
assert len(lus_b) == 1 and lus_b[0]["vues"] == 700 and lus_b[0]["interactions"] == 52, lus_b
print("OK lecture Buffer")

# fusion : Typefully d'abord, écart de vues signalé, trou bouché par Buffer
tf = [{"id": "111", "texte": "t", "date": FIN, "vues": 1000, "interactions": 66, "abonnements": 0, "source": "Typefully"}]
bf = [dict(tf[0], vues=700, source="Buffer"),
      {"id": "333", "texte": "direct", "date": FIN, "vues": 2000, "interactions": 90, "abonnements": 0, "source": "Buffer"}]
ps, communs, ecarts = stats_api.fusionner(tf, bf)
assert len(ps) == 2 and communs == 1 and ecarts == 1, (ps, communs, ecarts)
assert next(p for p in ps if p["id"] == "111")["vues"] == 1000
print("OK fusion et recoupement")

# bilan complet sur base factice, puis bilan partiel quand Buffer tombe
con = sqlite3.connect(":memory:")
con.row_factory = sqlite3.Row
con.execute("CREATE TABLE liens_x (typefully TEXT PRIMARY KEY, url TEXT, date TEXT)")
con.execute("CREATE TABLE articles (id INTEGER PRIMARY KEY, section TEXT, mode TEXT, journal TEXT)")
con.execute("CREATE TABLE posts (article_id INTEGER, typefully TEXT)")
con.execute("INSERT INTO liens_x VALUES ('42', 'https://x.com/compte/status/111', '2027-01-03T10:00:00')")
con.execute("INSERT INTO articles VALUES (1, 'actus', 'info', 'Marca')")
con.execute("INSERT INTO posts VALUES (1, '42')")
texte = stats_api.bilan(FIN, con=con,
                        lire_typefully=lambda d, f: [dict(tf[0], date=datetime(2027, 1, 3, 10),
                                                          texte="📰 خبر | ماركا | titre")],
                        lire_buffer=lambda d: bf)
assert "Bilan X (API" in texte and "1 posts vus des deux côtés" in texte and "Nouvelle" in texte, texte

def buffer_tombe(depuis):
    raise OSError("429")
texte = stats_api.bilan(FIN, con=con,
                        lire_typefully=lambda d, f: [dict(tf[0], date=datetime(2027, 1, 3, 10),
                                                          texte="📰 خبر | ماركا | titre")],
                        lire_buffer=buffer_tombe)
assert "⚠️ Buffer" in texte and "bilan partiel" in texte, texte
print("OK bilan et bilan partiel")
print("test_stats_api : OK")
