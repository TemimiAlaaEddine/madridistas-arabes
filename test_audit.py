"""Échantillon de l'audit de conformité : seuls les posts Facebook vraiment publiés (7 déc. : les articles marqués « avant »,
jamais publiés, passaient pour des posts de la semaine)."""
import json
import sqlite3
import sys

import audit
import threads as t
from commun import maintenant

sys.stdout.reconfigure(encoding="utf-8")
con = sqlite3.connect(":memory:")
con.row_factory = sqlite3.Row
con.execute("CREATE TABLE articles (id INTEGER PRIMARY KEY, journal TEXT, auteur TEXT, auteur_ar TEXT, section TEXT, texte TEXT,"
            " image TEXT, lien TEXT, titres_fb TEXT)")
t.connexion_page(con)  # table vide à sa création : aucun article « avant »
recent = maintenant().isoformat(timespec="seconds")
etats = {1: ("avant", None), 2: (recent, "sans : composition probable"), 3: (recent, "bloqué : doublon de 9"), 4: (recent, "42_7")}
for i, (date, post) in etats.items():
    con.execute("INSERT INTO articles VALUES (?, 'AS', '', '', 'actus', 'x', '', ?, ?)", (i, f"https://as.com/{i}", json.dumps({"fr": f"Titre {i}"})))
    con.execute("INSERT INTO page_facebook VALUES (?, ?, ?)", (i, date, post))
facebook = [p for p in audit.echantillon(con, 1) if p.startswith("[Facebook")]
assert len(facebook) == 1 and "article 4]" in facebook[0], facebook
assert [r[0] for r in con.execute(f"SELECT article_id FROM page_facebook WHERE {t.PUBLIES_FB}")] == [4]
print("OK audit : posts Facebook publiés seulement")
