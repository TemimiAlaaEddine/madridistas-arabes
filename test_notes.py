"""Tests des notes des joueurs (notes.py) : lecture des pages, contrôle du relevé, ordre par poste, un seul post par match."""
import json
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

import calendrier
import generer_site as g
import notes as n

sys.stdout.reconfigure(encoding="utf-8")

# Marca : le joueur en légende de photo, la note dans un paragraphe court (écartés par le lecteur des articles)
MARCA = """<nav>menu</nav><script>Courtois: 9</script><figure><img alt="Courtois."><figcaption><div><span>Courtois.</span></div></figcaption></figure>
<p>PRIMERA PARTE: Sin trabajo.</p><p><strong>NOTA DEL PRIMER TIEMPO: 5</strong></p><p>SEGUNDA PARTE: Tres sustos.</p><p><strong>NOTA FINAL: 6</strong></p>"""
texte = n.texte_page(MARCA)
assert texte.split("\n") == ["Courtois.", "PRIMERA PARTE: Sin trabajo.", "NOTA DEL PRIMER TIEMPO: 5", "SEGUNDA PARTE: Tres sustos.", "NOTA FINAL: 6"], texte

# relevé de Claude : joueur connu, 0 à 10, chiffre écrit dans l'article
assert n.valides({"كورتوا": 6, "مبابي": 7.5, "فالفيردي": 8, "ساكا": 6, "هاوسن": "7"}, "Courtois: 6\nMbappé: 7,5") == {"كورتوا": 6, "مبابي": 7.5}
assert n.oublies({}, "Marc Cucurella — 7.5. Bien\nCourtois: 6\n- Arda Güler (6,5) : oui\nMbappé marque (12e)\nMbappé: MH") == ["كورتوا", "كوكوريا", "أردا غولر"]
assert (n.arrondi(8.25), n.arrondi(8.0), n.arrondi(7.75)) == ("8.3", "8", "7.8")

# moyenne, un joueur par ligne dans l'ordre des postes, noté par un seul média écarté, désaccord le plus grand
EQUIPE = [["كورتوا"], ["فالفيردي", "روديغر", "هاوسن", "كاريراس"], ["أردا غولر", "بيلينغهام"], ["مبابي", "إندريك", "إسبي"]]
MM = {"كورتوا": 7, "فالفيردي": 8.5, "روديغر": 7.5, "هاوسن": 8, "كاريراس": 8, "أردا غولر": 9.5, "بيلينغهام": 9, "مبابي": 9, "إندريك": 6.5}
DC = {"كورتوا": 6, "فالفيردي": 7.5, "روديغر": 6.5, "هاوسن": 7, "كاريراس": 7.5, "أردا غولر": 7.5, "بيلينغهام": 7.5, "مبابي": 7.5}
t = n.tweet("ريال مدريد 5-0 أوساسونا", "#الليغا", EQUIPE, {"Managing Madrid": MM, "Defensa Central": DC})
assert t.startswith("📊 تقييمات اللاعبين | ريال مدريد 5-0 أوساسونا\n\nأردا غولر الأعلى تقييمًا في الصحافة\n\n▪️ كورتوا: 6.5\n\n▪️ فالفيردي: 8\n▪️ روديغر: 7\n▪️ هاوسن: 7.5\n▪️ كاريراس: 7.8\n\n▪️ أردا غولر: 8.5\n▪️ بيلينغهام: 8.3\n\n▪️ مبابي: 8.3\n\nأكبر"), t
assert "إندريك" not in t and "أكبر خلاف حول أردا غولر: 9.5 في مانيجينغ مدريد و7.5 في" in t and t.endswith("#الليغا")
seul = n.tweet("X", "#x", EQUIPE, {"Managing Madrid": MM})
assert "إندريك: 6.5" in seul and "الأعلى تقييمًا في مانيجينغ مدريد" in seul and "خلاف" not in seul, seul
assert n.tweet("X", "#x", EQUIPE, {"Managing Madrid": {"مبابي": 9}}) is None, "relevé incomplet"

# poste tenu dans le match (Sofascore), titulaires puis remplaçants dans chaque ligne
import match
_vrais = (calendrier.evenement, match.sofascore)
_j = lambda nom, poste: {"player": {"name": nom}, "position": poste}
calendrier.evenement = lambda debut: {"id": 1, "status": {"type": "finished"}, "homeTeam": {"id": calendrier.SOFA_EQUIPE, "name": "Real Madrid"},
                                      "awayTeam": {"id": 9, "name": "X", "fieldTranslations": {"nameTranslation": {"ar": "إكس"}}},
                                      "homeScore": {"current": 2}, "awayScore": {"current": 1}}
match.sofascore = lambda chemin: {"home": {"players": [_j("Thibaut Courtois", "G"), _j("Federico Valverde", "D"), _j("Arda Güler", "M"),
                                                       _j("Kylian Mbappé", "F"), _j("Ferland Mendy", "D")]}}
try:
    titre, _, lignes = n.entete("2026-12-17T20:00:00")
    assert titre == "ريال مدريد 2-1 إكس" and lignes == [["كورتوا"], ["فالفيردي", "ميندي"], ["أردا غولر"], ["مبابي"]], lignes
finally:
    calendrier.evenement, match.sofascore = _vrais

# un seul post, le lendemain à partir de 6 h ; Marca arrivé avant le coup d'envoi compte, un article du match d'avant non
vrais = (calendrier.dernier_coup_envoi, n.relever, n.entete, n.maintenant)
try:
    with tempfile.TemporaryDirectory() as d:
        con = g.connexion(Path(d) / "t.db")
        calendrier.dernier_coup_envoi = lambda utc=None: datetime(2026, 12, 17, 20)
        n.entete = lambda debut: ("X 0-1 ريال مدريد", "#x", EQUIPE)
        for quand, lien, media in ((datetime(2026, 12, 16, 9), "vieux", "Marca"), (datetime(2026, 12, 17, 19, 20), "marca", "Marca - Real Madrid"),
                                   (datetime(2026, 12, 18, 3), "mm", "Managing Madrid")):
            n.maintenant = lambda quand=quand: quand
            n.mettre_en_attente(con, [{"lien": lien, "source": media, "titre": "Notas", "pays": "es"}])
        lus, echec = [], [True]

        def relever(items, strict):
            lus.append(([it["lien"] for it in items], strict))
            if echec.pop() if echec else False:
                raise ValueError("joueurs oubliés")
            return {"Marca": DC, "Managing Madrid": MM}
        n.relever = relever
        assert n.publier(con, datetime(2026, 12, 17, 22, 40)) == 0 and not lus, "soir du match : on attend"
        assert n.publier(con, datetime(2026, 12, 18, 4, 30)) == 0 and not lus, "5 h 30 à Madrid"
        assert n.publier(con, datetime(2026, 12, 18, 5, 5)) == 0 and n.publier(con, datetime(2026, 12, 18, 5, 10)) == 1, "2e essai"
        assert lus == [(["marca", "mm"], True), (["marca", "mm"], False)], lus
        assert n.publier(con, datetime(2026, 12, 18, 5, 15)) == 0 and len(lus) == 2, "une seule fois"
        a, p = con.execute("SELECT * FROM articles").fetchone(), con.execute("SELECT * FROM posts").fetchone()
        assert a["lien"] == "marca" and not g.threads.est_nouvelle(a) and p["statut"] == "a_envoyer" and p["tweet"].startswith("📊")
        assert g.threads.controler_post(con, a["id"], p["tweet"]) == []
        con.close()
finally:
    calendrier.dernier_coup_envoi, n.relever, n.entete, n.maintenant = vrais

# le tri rend le type « notes », même dans une rubrique d'opinion
_appel, g.appeler_claude = g.appeler_claude, lambda *a, **k: json.dumps([{"id": 1, "type": "notes"}, {"id": 2, "type": "notes"}])
try:
    gardes, _ = g.trier([{"lien": l, "titre": "Uno a uno", "resume": "", "source": "Marca", **o} for l, o in (("a", {}), ("b", {"opinion": True}))])
    assert [it["type"] for it in gardes] == ["notes", "notes"]
finally:
    g.appeler_claude = _appel
print("OK notes des joueurs")
