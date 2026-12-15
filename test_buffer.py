"""Tests de la publication par Buffer (threads.publier_x), avec un faux Buffer : jamais d'appel réel."""
import sqlite3
import sys
import urllib.error
from datetime import datetime

import selection
import threads as t
t.opinions_retenues = lambda utc=None: False  # retenue de nuit (3 déc.) : testée dans test_selection, pas selon l'heure

sys.stdout.reconfigure(encoding="utf-8")
vrai_api, vrai_reglage = t.buffer_api, t.reglage
t.reglage = lambda cle: "cle-test" if cle == "buffer_api_key" else None
t.CONFIG.update(buffer_categories=["direct", "liste"], buffer_canal="canal", buffer_organisation="org")
appels, typefully = [], []
par_typefully = lambda: typefully.append(1) or {"id": 77}


def faux(reponses):
    """Faux buffer_api : chaque appel prend la réponse suivante (exception levée, ou données renvoyées)."""
    it = iter(reponses)

    def api(requete, variables):
        appels.append(requete.split("(")[0].strip())
        r = next(it)
        if isinstance(r, Exception):
            raise r
        return r
    return api


try:
    con = sqlite3.connect(":memory:")
    # 1. publié par Buffer : identifiant « buffer: », adresse X notée tout de suite, Typefully jamais appelé
    t.buffer_api = faux([{"createPost": {"post": {"id": "b1", "status": "sent", "externalLink": "https://x.com/u/status/1"}}}])
    assert t.publier_x("direct", "⚽ هدف", typefully=par_typefully, con=con) == "buffer:b1" and not typefully
    assert con.execute("SELECT url FROM liens_x WHERE typefully = 'buffer:b1'").fetchone()[0] == "https://x.com/u/status/1"
    # 2. Buffer refuse (limite, image introuvable, 429) : Typefully prend le relais
    t.buffer_api = faux([{"createPost": {"message": "Failed to fetch image dimensions: Not Found"}}])
    assert t.publier_x("liste", "📝 القائمة", ["https://x/img.jpg"], par_typefully) == "77" and len(typefully) == 1
    t.buffer_api = faux([urllib.error.HTTPError("https://api.buffer.com", 429, "Too Many Requests", {}, None)])
    assert t.publier_x("direct", "⚽", typefully=par_typefully) == "77" and len(typefully) == 2
    t.ATTENTE_BUFFER_INCERTAIN = 0
    # 3. coupure réseau mais le post est parti : retrouvé dans Buffer, pas de doublon par Typefully
    appels.clear()
    t.buffer_api = faux([t.BufferIncertain("timed out"),
                         {"posts": {"edges": [{"node": {"id": "x", "text": "autre"}}, {"node": {"id": "b2", "text": "⚽ هدف ثانٍ \n"}}]}}])
    assert t.publier_x("direct", "⚽ هدف ثانٍ", typefully=par_typefully) == "buffer:b2" and len(typefully) == 2
    assert appels == ["mutation", "query"]
    # 4. coupure réseau et rien dans Buffer : Typefully
    t.buffer_api = faux([t.BufferIncertain("timed out"), {"posts": {"edges": []}}])
    assert t.publier_x("direct", "⚽ 3", typefully=par_typefully) == "77" and len(typefully) == 3
    # 4 bis. statut « error » : incertain comme une coupure (Buffer relance seul, 15 déc.)
    t.buffer_api = faux([{"createPost": {"post": {"id": "e1", "status": "error"}}}, {"posts": {"edges": [{"node": {"id": "b4", "text": "📰 هالاند"}}]}}])
    assert t.publier_x("direct", "📰 هالاند", typefully=par_typefully) == "buffer:b4" and len(typefully) == 3
    t.buffer_api = faux([{"createPost": {"post": {"id": "e2", "status": "error"}}}, {"posts": {"edges": []}}])
    assert t.publier_x("direct", "📰 هالاند", typefully=par_typefully) == "77" and len(typefully) == 4
    typefully.pop()  # les compteurs des cas suivants restent ceux d'origine
    # 5. catégorie non confiée à Buffer, ou pas de clé : Typefully directement
    t.buffer_api = faux([])
    assert t.publier_x("une", "📰", typefully=par_typefully) == "77" and len(typefully) == 4
    t.reglage = lambda cle: None
    assert t.publier_x("direct", "⚽", typefully=par_typefully) == "77" and len(typefully) == 5
    # 6. nouvelle : Buffer tant qu'il reste plus de "buffer_reserve" requêtes (compteur du passage, sinon dernier relevé)
    t.reglage = lambda cle: "cle-test" if cle == "buffer_api_key" else None
    t.CONFIG.update(buffer_categories=["nouvelle"], buffer_reserve=100)
    t.buffer_api = faux([{"createPost": {"post": {"id": "n1", "status": "sent"}}}])
    t.QUOTA_BUFFER.clear()
    assert t.publier_x("nouvelle", "📰 خبر", typefully=par_typefully) == "buffer:n1" and len(typefully) == 5
    t.QUOTA_BUFFER.update(reste=100, total=1000)
    assert t.publier_x("nouvelle", "📰 خبر", typefully=par_typefully) == "77" and len(typefully) == 6
    t.QUOTA_BUFFER.clear()
    con.execute("CREATE TABLE etat_buffer (date TEXT, deconnecte INTEGER, envoyes INTEGER, reste INTEGER, total INTEGER, erreur TEXT)")
    con.execute("INSERT INTO etat_buffer VALUES ('2026-12-04T10:00:00', 0, 3, 80, 1000, NULL)")
    assert t.publier_x("nouvelle", "📰 خبر", typefully=par_typefully, con=con) == "77" and len(typefully) == 7
    t.buffer_api = faux([{"createPost": {"post": {"id": "d1", "status": "sent"}}}])
    t.CONFIG["buffer_categories"] = ["nouvelle", "direct"]
    assert t.publier_x("direct", "⚽", typefully=par_typefully, con=con) == "buffer:d1"  # la réserve sert au direct
    con.execute("DROP TABLE etat_buffer")
    t.QUOTA_BUFFER.clear()
    print("OK publication par Buffer, relais Typefully")

    # calcul des opinions : ce qui passe par Buffer ne consomme pas le quota Typefully
    c = sqlite3.connect(":memory:")
    c.executescript("CREATE TABLE posts (article_id INTEGER, tweet TEXT, statut TEXT, typefully TEXT, envoye TEXT);"
                    "CREATE TABLE articles (id INTEGER, section TEXT, mode TEXT); CREATE TABLE unes (jour TEXT, x TEXT);"
                    "CREATE TABLE resumes (jour TEXT, typefully TEXT)")
    c.executemany("INSERT INTO posts VALUES (?, ?, 'immédiat', '1', '2026-12-05T10:00:00')",
                  [(1, "📰 خبر | x"), (2, "📝 القائمة | x"), (3, "💬 بعد المباراة | x")])
    c.execute("INSERT INTO unes VALUES ('2026-12-05', '12')")
    direct = {"2026-12-05T15:00:00": {"cles": ["début", "fin"]}}
    j = (datetime(2026, 12, 5), datetime(2026, 12, 6))
    t.CONFIG["buffer_categories"] = ["liste", "direct", "une"]
    assert selection.autres_publies(c, *j, direct, []) == 2, "l'info et la déclaration ; ni la liste, ni la une, ni le direct"
    t.CONFIG["buffer_categories"] = ["liste", "direct", "une", "declaration", "nouvelle"]
    assert selection.autres_publies(c, *j, direct, []) == 0, "l'info immédiate est partie par Buffer"
    t.CONFIG["buffer_categories"] = []
    assert selection.autres_publies(c, *j, direct, []) == 6
    print("OK opinions : catégories Buffer hors quota")

    # relais noté pour la régie : dans la base (passage principal) ou dans la liste du direct / de la conférence
    t.reglage = lambda cle: "cle-test" if cle == "buffer_api_key" else None
    t.CONFIG["buffer_categories"] = ["direct"]
    t.buffer_api = faux([ValueError("post refusé"), ValueError("refusé"), {"createPost": {"post": {"id": "b3", "status": "sent"}}}])
    t.publier_x("direct", "⚽", typefully=par_typefully, con=con)
    notes = []
    t.publier_x("direct", "⚽", typefully=par_typefully, relais=notes)
    t.publier_x("direct", "⚽ 4", typefully=par_typefully, relais=notes)  # parti par Buffer : rien de noté
    assert con.execute("SELECT categorie, erreur FROM relais_buffer").fetchall() == [("direct", "post refusé")]
    assert [n["erreur"] for n in notes] == ["refusé"]
    print("OK relais notés")

    # état de Buffer : une requête au plus toutes les 12 h ; posts comptés depuis minuit à Madrid
    utc = datetime(2026, 12, 6, 12)
    t.QUOTA_BUFFER.update(reste=150, total=1000)
    t.buffer_api = faux([{"channel": {"isDisconnected": False, "isLocked": False}, "posts": {"edges": [
        {"node": {"sentAt": "2026-12-06T10:00:00.000Z", "via": "buffer"}}, {"node": {"sentAt": "2026-12-05T23:30:00.000Z", "via": "buffer"}},  # 00 h 30 à Madrid
        {"node": {"sentAt": "2026-12-05T22:00:00Z", "via": "buffer"}},
        {"node": {"sentAt": "2026-12-06T11:00:00Z", "via": "network"}}]}}])  # tweet publié par Typefully : pas compté
    assert t.etat_buffer(con, utc) and not t.etat_buffer(con, utc.replace(hour=15))  # 2e lecture : faux() lèverait StopIteration
    assert con.execute("SELECT deconnecte, envoyes, reste FROM etat_buffer").fetchone() == (0, 2, 150)
    import statut
    con.execute("UPDATE relais_buffer SET date = '2026-12-06T08:00:00'")  # date fixe : maintenant() rendait le test dépendant du jour
    tuile, alertes = statut.buffer_regie(con, utc, {"m": {"relais": [{"date": "2026-12-06T09:00:00", "categorie": "direct", "erreur": "e"}]}}, [])
    assert tuile["valeur"] == "2/100 aujourd'hui" and tuile["repere"] == "surveiller", tuile
    assert [a["quoi"][:20] for a in alertes] == ["2 publications de Bu", "Plus que 150 requête"], alertes
    t.buffer_api = faux([{"channel": {"isDisconnected": True, "isLocked": False}, "posts": {"edges": []}}])
    t.etat_buffer(con, datetime(2026, 12, 7, 1))
    _, alertes = statut.buffer_regie(con, datetime(2026, 12, 7, 1), {}, [])
    assert any("déconnecté" in a["quoi"] for a in alertes)
    print("OK état de Buffer dans la régie")
finally:
    t.buffer_api, t.reglage = vrai_api, vrai_reglage
print("test_buffer : OK")
