"""Tests de P2 : phases du calendrier, politique éditoriale (selection.py), relance JSON (commun.appeler_json)."""
import json
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

import calendrier as cal
import commun
import generer_site as g
import selection as s

sys.stdout.reconfigure(encoding="utf-8")

# phases : une seule à la fois, d'après matchs.json et direct.json
with tempfile.TemporaryDirectory() as tmp:
    vrai = (cal.FICHIER, cal.lire_direct)
    cal.FICHIER = Path(tmp) / "matchs.json"
    cal.FICHIER.write_text(json.dumps([{"match": "Real Madrid vs Alavés", "debut": "2026-11-28T20:00:00", "heure_fixee": True},
                                       {"match": "Real Sociedad vs Real Madrid", "debut": "2026-12-02T18:00:00", "heure_fixee": False}]),
                           encoding="utf-8")
    cal.lire_direct = lambda: {}
    try:
        assert cal.phase(datetime(2026, 11, 26, 12)) == cal.SEMAINE
        assert cal.phase(datetime(2026, 11, 27, 21)) == cal.PRE
        assert cal.phase(datetime(2026, 11, 28, 21)) == cal.LIVE
        assert cal.phase(datetime(2026, 11, 29, 1)) == cal.POST and cal.phase(datetime(2026, 11, 29, 22, 29)) == cal.POST
        assert cal.phase(datetime(2026, 11, 30, 12)) == cal.SEMAINE
        assert cal.phase(datetime(2026, 12, 2, 18, 30)) == cal.POST, "heure non fixée : jamais LIVE"
        # match du dimanche disparu du calendrier du lundi : encore connu par direct.json
        cal.FICHIER.write_text("[]", encoding="utf-8")
        cal.lire_direct = lambda: {"2026-11-28T20:00:00": {"fini": True}}
        assert cal.phase(datetime(2026, 11, 29, 9)) == cal.POST
        # vraie fin vue par le suivi (14 déc.) : l'après-match commence là, et non 2 h 30 après le coup d'envoi ; coup d'envoi à
        # 21 h 30 à Madrid : avec 2 h 30, la fin tombait à minuit pile (division par zéro dans le plafond du soir)
        cal.FICHIER.write_text(json.dumps([{"match": "Real Madrid vs X", "debut": "2026-12-17T20:30:00", "heure_fixee": True}]), encoding="utf-8")
        cal.lire_direct = lambda: {"2026-12-17T20:30:00": {"cles": ["début"], "fini": False}}
        assert cal.phase(datetime(2026, 12, 17, 22, 30)) == cal.LIVE and cal.match_en_cours(datetime(2026, 12, 17, 22, 30))
        # prolongation et tirs au but : tant que le suivi n'a pas vu la fin, le match dure, jusqu'à 3 h 15 (au-delà, suivi en panne)
        assert cal.phase(datetime(2026, 12, 17, 23, 10)) == cal.LIVE and cal.match_en_cours(datetime(2026, 12, 17, 23, 10))
        assert cal.phase(datetime(2026, 12, 17, 23, 45)) == cal.POST and not cal.match_en_cours(datetime(2026, 12, 17, 23, 45))
        cal.lire_direct = lambda: {}
        assert [cal.phase(datetime(2026, 12, 17, 22, 59)), cal.phase(datetime(2026, 12, 17, 23))] == [cal.LIVE, cal.POST], "sans suivi : 2 h 30"
        cal.lire_direct = lambda: {"2026-12-17T20:30:00": {"fini": True, "fin_a": "2026-12-17T22:26:00"}}
        assert cal.phase(datetime(2026, 12, 17, 22, 25)) == cal.LIVE and cal.phase(datetime(2026, 12, 17, 22, 26)) == cal.POST
        assert not cal.match_en_cours(datetime(2026, 12, 17, 22, 30)), "la critique n'est plus écartée par le tri"
        _cf = sqlite3.connect(":memory:")
        s.connexion_plan(_cf)
        assert s.plafond_du_moment(_cf, datetime(2026, 12, 17, 22, 30))[1:] == (0, 1), "33 min avant minuit : une seule opinion"
    finally:
        cal.FICHIER, cal.lire_direct = vrai
print("OK phases")

# jour des canulars, chaque année, à l'heure de Madrid : consigne ce jour-là et le lendemain ; seules les infos à 🚨 parues ce jour-là attendent
for _an in (2026, 2027, 2031):
    assert [cal.jour_des_canulars(datetime(_an, *d)) for d in ((12, 27, 22, 59), (12, 27, 23), (12, 28, 22, 59), (12, 28, 23), (4, 1, 12))] == [False, True, True, False, True]
    assert ["CANULARS" in cal.contexte_du_jour(datetime(_an, *d)) for d in ((12, 27, 12), (12, 28, 12), (12, 29, 12), (12, 30, 12))] == [False, True, True, False]
with tempfile.TemporaryDirectory() as tmp:
    _db, _connexion = Path(tmp) / "t.db", g.connexion
    g.connexion = lambda: _connexion(_db)
    try:
        _i = lambda lien, publie="2026-12-28T10:00:00", bascule=True, **k: {
            "lien": lien, "cle": lien, "source": "Marca", "titre": lien, "type": "info", "publie": publie,
            "_tri": {"importance": 3, "originalite": 3, "interet": 3, "urgence": 1, "confirme": True, "etape": 4, "bascule": bascule}, **k}
        _lot = [_i("bombe"), _i("sans date", None), _i("veille", "2026-12-27T20:00:00"), _i("petite", bascule=False), _i("club", officiel=True)]
        g.marquer_vus([], _db)  # crée la table, comme la collecte
        _c = g.connexion()
        s.noter(_c, _lot, [], cal.SEMAINE)
        for _x in _lot:
            del _x["_tri"]  # repris sans tri au passage suivant : le jugement vient de la base
        assert [x["lien"] for x in g.a_verifier_demain(_lot, datetime(2026, 12, 28, 12))] == ["bombe", "sans date"]
        assert g.a_verifier_demain(_lot, datetime(2026, 12, 28, 23, 1)) == [], "minuit passé à Madrid : relues et rédigées"
        _liens = lambda items, *d: [x["lien"] for x in g.reprendre(items, datetime(2026, 12, *d))]
        assert _liens(_lot, 28, 15) == ["veille", "petite", "club"], "en attente : pas retriées dans la journée"
        assert _liens([], 28, 23, 1) == ["bombe", "sans date"], "sorties du flux : reprises de la base après minuit"
        assert _liens(_lot[:1], 28, 23, 1) == ["bombe", "sans date"], "encore dans le flux : une seule fois"
        _c.execute("INSERT INTO vus VALUES ('bombe', '', '')")
        _c.commit()
        assert _liens([], 28, 23, 15) == ["sans date"], "rédigée : ne revient plus"
        # article laissé sans suite un jour ordinaire (page refusée, Claude en panne) : repris tout de suite, 24 h au plus, comme la collecte
        g.mettre_en_attente([_i("reportée"), _i("bombe")], datetime(2026, 12, 30, 12))
        assert _liens([], 30, 12, 5) == ["reportée"], "sortie de son flux ; « bombe » est finie, « sans date » trop vieille"
        assert _liens([_i("reportée")], 30, 12, 5) == ["reportée"], "encore dans son flux : une seule fois"
        assert _liens([], 31, 12, 1) == []
        _c.close()
    finally:
        g.connexion = _connexion
print("OK jour des canulars")

# fiabilité calculée par le code, jamais par le modèle
assert s.fiabilite({"officiel": True, "source": "Real Madrid CF"}) == 1
assert s.fiabilite({"source": "Marca - Opinion"}) == 2 and s.fiabilite({"source": "Defensa Central"}) == 3  # jugé comme les autres (1er déc.)
assert s.fiabilite({"source": "Foot Mercato"}) == 3
assert s.notes_valides({"importance": "2", "originalite": 9, "interet": -1, "urgence": 0}) == \
    {"importance": 2, "originalite": 3, "interet": 0, "urgence": 0}
assert s.notes_valides({"importance": 2}) is None
print("OK fiabilité et notes")

# décisions
n = lambda imp=1, ori=1, inte=1, urg=0: {"importance": imp, "originalite": ori, "interet": inte, "urgence": urg}
assert s.decider("info", None, 1, cal.SEMAINE)[0] == "PUBLISH", "site du club"
assert s.decider("conference", None, 2, cal.SEMAINE)[0] == "PUBLISH", "chaque déclaration part"
assert s.decider("info", None, 2, cal.SEMAINE)[0] == "REVIEW", "notes absentes : relecture"
assert s.decider("info", n(imp=1, urg=1), 2, cal.LIVE)[0] == "IGNORE" and s.decider("info", n(urg=3), 2, cal.LIVE)[0] == "PUBLISH"
assert s.decider("opinion", n(ori=2, inte=2), 2, cal.SEMAINE)[0] == "PUBLISH"
# 3 déc. : plus d'opinions en semaine et après le match, moins avant, aucune pendant le match
assert s.decider("opinion", n(ori=1, inte=2), 2, cal.SEMAINE)[0] == "PUBLISH" and s.decider("opinion", n(ori=1, inte=2), 2, cal.POST)[0] == "PUBLISH"
assert s.decider("opinion", n(ori=1, inte=2), 2, cal.PRE)[0] == "IGNORE" and s.decider("opinion", n(ori=2, inte=2), 2, cal.PRE)[0] == "PUBLISH"
assert s.decider("opinion", n(ori=1, inte=1), 2, cal.SEMAINE)[0] == "IGNORE", "opinion qui n'apporte rien"
assert s.decider("opinion", n(ori=0, inte=3), 2, cal.SEMAINE)[0] == "IGNORE", "redite"
assert s.decider("opinion", n(ori=3, inte=3, urg=3, imp=3), 2, cal.LIVE)[0] == "IGNORE", "aucune opinion pendant le match"
assert s.decider("opinion", n(ori=2, inte=1), 2, cal.POST)[0] == "PUBLISH", "après un match, les analyses sont attendues"
assert s.decider("opinion", n(ori=3, inte=3), 4, cal.SEMAINE)[0] == "IGNORE", "seconde main"
assert s.decider("info", n(imp=2), 3, cal.SEMAINE, confirme=False)[0] == "REVIEW", "rumeur importante, source peu sûre"
assert s.decider("info", n(imp=3, ori=0), 2, cal.SEMAINE)[0] == "IGNORE", "déjà publiée"
assert s.decider("info", n(imp=1), 2, cal.SEMAINE)[0] == "IGNORE" and s.decider("info", n(imp=1), 2, cal.PRE)[0] == "PUBLISH"
print("OK décisions")

# trace : une ligne par article trié, notes, fiabilité, décision et ce que le tri actuel a fait
con = sqlite3.connect(":memory:")
gardes = [{"lien": "a", "source": "Marca", "titre": "T", "type": "opinion", "_tri": {**n(ori=2, inte=2), "confirme": True}},
          {"lien": "b", "source": "AS", "titre": "U", "type": "info", "_tri": {"importance": "?"}}]
ecartes = [{"lien": "c", "source": "Foot Mercato", "titre": "V"}]
assert s.noter(con, gardes, ecartes, cal.SEMAINE) == {"a": "PUBLISH", "b": "REVIEW", "c": "IGNORE"}
lignes = con.execute("SELECT lien, fiabilite, originalite, decision, actuel, motif FROM decisions ORDER BY lien").fetchall()
assert lignes[0][:5] == ("a", 2, 2, "PUBLISH", "garde") and lignes[2][3:5] == ("IGNORE", "ecarte") and lignes[1][2] is None
print("OK trace des décisions")
# déjà gardés (page refusée, Léo Lemaître 1er déc.) : repris sans nouveau tri ; écarté par le tri ou opinion IGNORE : retriés
s.noter(con, [{"lien": "d", "source": "Marca", "titre": "W", "type": "opinion", "_tri": n(ori=1, inte=1)}], [], cal.LIVE)
assert s.deja_gardes(con, {"a", "b", "c", "d", "z"}) == {"a": "opinion", "b": "info"}
print("OK déjà triés")
# interview d'après-match d'un joueur (2 déc.) : part quelles que soient les notes ; adversaire : repère dans le motif
assert s.noter(con, [{"lien": "j", "source": "AS", "titre": "X", "type": "info", "joueur": True, "_tri": n(imp=0, inte=0)},
                     {"lien": "k", "source": "AS", "titre": "Y", "type": "info", "adversaire": "Athletic Club", "_tri": n(imp=2)}],
               [], cal.POST) == {"j": "PUBLISH", "k": "PUBLISH"}
assert "déclaration de l'adversaire (Athletic Club)" in con.execute("SELECT motif FROM decisions WHERE lien = 'k'").fetchone()[0]
print("OK déclarations d'après-match")
# 3 déc. : déclaration de l'adversaire et blessure d'un joueur du Real publiées quelles que soient les notes
assert s.noter(con, [{"lien": "adv", "source": "AS", "titre": "Matarazzo", "type": "info", "adversaire": "Real Sociedad", "_tri": n(imp=1)},
                     {"lien": "bl", "source": "Marca", "titre": "Konaté, baja", "type": "info", "_tri": {**n(imp=1), "blessure": True, "score": 6}},
                     {"lien": "an", "source": "AS", "titre": "Özil", "type": "info", "_tri": {**n(imp=0), "blessure": False, "score": 2}}],
               [], cal.SEMAINE) == {"adv": "PUBLISH", "bl": "PUBLISH", "an": "IGNORE"}
assert con.execute("SELECT motif FROM decisions WHERE lien = 'adv'").fetchone()[0] == "toujours publiée · déclaration de l'adversaire (Real Sociedad)"
assert con.execute("SELECT score FROM decisions WHERE lien = 'bl'").fetchone()[0] == 6, "note 0-10 des infos gardée"
s.noter(con, [{"lien": "gr", "source": "AS", "titre": "Z", "type": "opinion",
               "_tri": {**n(ori=2, inte=2), "grille": {"these": 2, "matiere": 1, "angle": 2, "actualite": 1, "apport": 0}}}], [], cal.SEMAINE)
assert con.execute("SELECT score, grille FROM decisions WHERE lien = 'gr'").fetchone() == (6, "21210"), "détail de la grille gardé"
print("OK adversaire et blessures")
# verdict de la rédaction (13 déc.) : raison du rejet gardée ; propos du Real pris pour l'adversaire : plus compté comme lui
s.noter(con, [{"lien": x, "source": "AS", "titre": x, "type": "info", "adversaire": "Osasuna", "_tri": n(imp=1)} for x in ("r1", "r2", "r3")], [], cal.PRE)
s.noter_redaction(con, [{"lien": x, "adversaire": "Osasuna"} for x in ("r1", "r2", "r3")],
                  [{"id": 1, "ecarte": "ancien joueur"}, {"id": 2, "titre": "ع", "adversaire": False}, {"id": 3, "titre": "ع", "adversaire": True}, {"id": 9}])
_mo = dict(con.execute("SELECT lien, motif FROM decisions WHERE lien IN ('r1', 'r2', 'r3')"))
assert _mo["r1"].endswith("déclaration de l'adversaire (Osasuna) · écarté à la rédaction : ancien joueur"), _mo
assert "déclaration de l'adversaire" not in _mo["r2"] and _mo["r3"].endswith("déclaration de l'adversaire (Osasuna)"), _mo
print("OK verdict de la rédaction")

# relance JSON : une seule, avec l'erreur ; échec après relance = ValueError (pas de boucle de passage en passage)
appels = []
reponses = iter(["désolé", '[{"id": 1}]'])
assert commun.appeler_json("P", appel=lambda p, *a: (appels.append(p), next(reponses))[1])[0] == [{"id": 1}]
assert len(appels) == 2 and "ILLISIBLE" in appels[1]
appels.clear()
try:
    commun.appeler_json("P", appel=lambda p, *a: (appels.append(p), '{"pas": "un tableau"}')[1])
    raise AssertionError("aurait dû échouer")
except ValueError:
    assert len(appels) == 2
# tri : notes rattachées aux articles gardés ; illisible après relance : None (le passage ne rédige rien)
g.appeler_claude = lambda p, *a: '[{"id": 1, "type": "info", "importance": 2, "originalite": 1, "interet": 2, "urgence": 0, "confirme": false}]'
gardes, ecartes = g.trier([{"titre": "Fichaje", "resume": "", "source": "AS", "lien": "x"}])
# 19 déc. : bascule jugée par le tri, « 🚨 عاجل » posé par le code
import threads as _t
_b = lambda lien, **k: {"lien": lien, "source": "ge.globo", "titre": lien, "type": "info", "_tri": {**n(imp=2), **k}}
_con = sqlite3.connect(":memory:")
s.noter(_con, [_b("oui", bascule=True), _b("rumeur", bascule=True, confirme=False), _b("non", bascule=False), _b("tirage", tirage=True)], [], cal.SEMAINE)
assert [s.jugement(_con, x)[0] for x in ("oui", "rumeur", "non", "tirage", "inconnu")] == [True, False, False, True, False]
_e = lambda lien, tweet: _t.etiquette_du_tri(_con, {"lien": lien}, tweet)
assert _e("oui", "🔄 ميركاتو | غلوبو | بقاء إندريك\n\nنص | نص") == "🚨 عاجل | غلوبو | بقاء إندريك\n\nنص | نص"
assert _e("oui", "😄 مزحة | ماركا | خبر") == "😄 مزحة | ماركا | خبر", "canular avoué : jamais 🚨"
assert "😄" not in _t.REGROUPABLES and "😄 مزحة" in _t.REGLES
assert _e("non", "🔄 ميركاتو | غلوبو | خبر") == "🔄 ميركاتو | غلوبو | خبر"
assert _e("oui", "📝 القائمة | خبر") == "📝 القائمة | خبر" and _e("oui", "💬 بعد المباراة | إندريك: «x»").startswith("💬")
# 26 déc. : fiabilité par journaliste, dans son domaine et selon l'étape ; 🚨 = dossier majeur qui bouge (tri) et info solide (code)
_j = lambda nom, etape, domaine=True, **k: {"journaliste": nom, "etape": s.ETAPES.index(etape), "domaine": domaine, "score": 4, **k}
assert [s.part_seule(_j("Matteo Moretto", e)) for e in ("intérêt", "accord", "pronostic")] == [1, 1, 0]
assert [s.part_seule(_j("Florian Plettenberg", e)) for e in ("intérêt", "négociation", "pronostic")] == [0, 1, 0]
assert s.part_seule(_j("Matteo Moretto", "fait", score=2)) is None, "anecdote : règle ordinaire"
assert s.part_seule(_j("Florian Plettenberg", "accord", domaine=False)) is None and s.part_seule(_j(None, "intérêt")) is None and s.part_seule({}) is None
assert s.fiabilite({"source": "Defensa Central", "_tri": _j("Matteo Moretto", "intérêt")}) == 2
s.noter(_con, [_b("accord", bascule=True, confirme=False, **_j("Matteo Moretto", "accord")), _b("intérêt", bascule=True, **_j("Matteo Moretto", "intérêt")),
               _b("offre", bascule=True, confirme=False, **_j("Matteo Moretto", "négociation")), _b("offre niveau 2", bascule=True, **_j("Florian Plettenberg", "négociation")),
               _b("accord niveau 2", bascule=True, confirme=False, **_j("Florian Plettenberg", "accord")), _b("offre presse", bascule=True, **_j(None, "négociation")),
               _b("accord presse", bascule=True, **_j(None, "accord")),
               _b("confirmation", bascule=False, **_j("Fabrizio Romano", "accord")), _b("intérêt seul", bascule=False, **_j("Fabrizio Romano", "intérêt")),
               _b("prix", bascule=False, **_j("Fabrizio Romano", "fait")), _b("confirmation niveau 2", bascule=False, **_j("Florian Plettenberg", "accord")),
               _b("konur", bascule=True, confirme=True, **_j("Ekrem Konur", "accord", False)), _b("pari", bascule=True, confirme=True, **_j(None, "pronostic"))], [], cal.SEMAINE)
assert [s.jugement(_con, x)[0] for x in ("accord", "offre", "accord niveau 2", "accord presse", "confirmation")] == [True] * 5
assert not any(s.jugement(_con, x)[0] for x in ("intérêt", "offre niveau 2", "offre presse", "konur", "pari", "intérêt seul", "prix", "confirmation niveau 2"))
assert _con.execute("SELECT motif FROM decisions WHERE lien = 'accord'").fetchone()[0].endswith("· Matteo Moretto (accord)")
# 29 déc. : Romano annonce l'accord de Bellingham sur son canal en créditant José Félix Díaz (niveau 2) : son annonce, donc 🚨
_r = lambda nom, etape, **k: {**_j(nom, etape), "canal": "Fabrizio Romano", **k}
s.noter(_con, [_b("relais", bascule=False, **_r("José Félix Díaz", "accord")), _b("relais sans nom", bascule=False, **_r(None, "négociation", domaine=False)),
               _b("relais intérêt", bascule=False, **_r("José Félix Díaz", "intérêt")), _b("relais prix", bascule=False, **_r(None, "fait", domaine=False)),
               _b("relais konur", bascule=False, **_r("Ekrem Konur", "accord")), _b("sans canal", bascule=False, **_j("José Félix Díaz", "accord"))], [], cal.SEMAINE)
assert [s.jugement(_con, x)[0] for x in ("relais", "relais sans nom", "relais intérêt", "relais prix", "relais konur", "sans canal")] == [True, True, False, False, False, False]
_p = lambda nom: g.construire_prompt([{"source": "Fabrizio Romano", "auteur": "", "titre": "T", "texte": "x", "type": "info", "_tri": _r(nom, "accord")}])
assert "Journaliste : José Félix Díaz\n" in _p("José Félix Díaz") and "Journaliste :" not in _p(None)
# 28 déc. : une seule définition des stades, dans le tri ; plus dans les tweets (29 déc. : du bruit)
assert "LISTE_STADES" not in g.PROMPT_TRI + g.CONSIGNE and all(f"{i} {nom} ({sens})" in g.PROMPT_TRI for i, (nom, sens) in enumerate(commun.STADES.items()))
assert not any(x in g.CONSIGNE for x in ("🟢", "🟡", "⚪", "🔴"))
assert "- Matteo Moretto : clubs espagnols" in g.PROMPT_TRI.format() and "LISTE_JOURNALISTES" not in g.PROMPT_TRI
_p = g.construire_prompt([{"source": "Marca - Radio", "auteur": "", "titre": "T", "texte": "x", "type": "info", "_tri": _j("Matteo Moretto", "intérêt")}])
assert "Journaliste : Matteo Moretto\n" in _p
_radio = next(f for f in commun.CONFIG["flux"] if f["nom"] == "Marca - Radio")
assert commun.garde(_radio, "Matteo Moretto: Olise", "Real Madrid", "", ["real madrid"]) and not commun.garde(_radio, "Debate Vinicius", "Real Madrid", "", ["real madrid"])
_dc = next(f for f in commun.CONFIG["flux"] if f["nom"] == "Defensa Central")
assert commun.garde(_dc, "Di Marzio, periodista italiano, anuncia una reunión", "Real Madrid", "", ["real madrid"])
assert not commun.garde(_dc, "Fulano, periodista: \"Vinicius debe salir\"", "Real Madrid", "", ["real madrid"])
_rech, _pit = commun.flux_journalistes()[0], ("El Racing negocia la cesión de Pitarch", "El Real Madrid negocia. Según informa Mario Cortegana", "", ["real madrid"])
assert commun.garde(_rech, *_pit) and not commun.garde(_radio, *_pit), "nommé dans le chapeau : la recherche seulement"
assert not commun.garde(_rech, "James vuelve", "James Rodríguez, ex del Real Madrid", "", ["real madrid"]), "nom complet exigé"
assert s.rang({"etape": 0}) == 0 and s.rang({"etape": "negociacion"}) == s.rang({"etape": 9}) == s.rang({}) == 4
# collecte par journaliste : recherche Bing News à tour de rôle, canal Telegram de Romano, auteur du flux dit au tri
from types import SimpleNamespace
_v = commun.feedparser.parse, commun.lire_page, commun.time.time
try:
    _noms = []
    for _k in range(5):
        commun.time.time = lambda: _k * 300 + 7
        _noms += [f["nom"].removeprefix("Recherche - ") for f in commun.flux_journalistes()]
    assert sorted(_noms) == sorted(commun.JOURNALISTES), "chacun une fois en cinq passages"
    commun.feedparser.parse = lambda u: SimpleNamespace(entries=[
        {"title": "Matteo Moretto: Olise", "link": "http://www.bing.com/news/apiclick.aspx?url=https%3a%2f%2fwww.dazn.com%2fa&c=1", "news_source": "DAZN", "published_parsed": (2026, 12, 26, 13, 5, 0, 5, 360, 0)},
        {"title": "Romano: x", "link": "http://www.bing.com/news/apiclick.aspx?url=https%3a%2f%2fwww.fichajes.net%2fb", "published_parsed": None}])
    _r = commun.lire_recherche("u")
    assert [(e["link"], e["source"]["title"], e["published_parsed"][:5]) for e in _r] == [("https://www.dazn.com/a", "DAZN", (2026, 12, 26, 21, 5))], _r
    commun.lire_page = lambda u: ('<div data-post="Romano/7"><div class="tgme_widget_message_text js" dir="auto">🚨 <b>Real Madrid</b> bid <a>https://t.co/x</a><br/>— Fabrizio Romano (<a>@FabrizioRomano</a>) Dec 25, 2026</div>'
                                  '<time datetime="2026-12-26T08:03:00+00:00" class="time">08:03</time></div><div data-post="Romano/8">photo seule</div>'
                                  '<div data-post="Romano/9"><div class="tgme_widget_message_text">Real b</div><i class="link_preview_image" style="background-image:url(\'https://cdn/p.jpg?a=1&amp;b=2\');"></i><time datetime="2026-12-26T08:03:00+00:00" class="time"></time></div>'
                                  '<div data-post="Romano/10"><div class="tgme_widget_message_text">Real c</div><i class="link_preview_right_image" style="background-image:url(\'https://cdn/yt.jpg\')"></i><time datetime="2026-12-26T08:03:00+00:00" class="time"></time></div>')
    _tg = commun.lire_telegram("u")
    assert [(e["link"], commun.nettoyer(e["title"])) for e in _tg] == [("https://t.me/Romano/7", "🚨 Real Madrid bid"), ("https://t.me/Romano/9", "Real b"), ("https://t.me/Romano/10", "Real c")]
    assert [e["media_content"] for e in _tg] == [[], [{"url": "https://cdn/p.jpg?a=1&b=2"}], []], "photo du tweet cité, pas la vignette YouTube"
    _ft = next(f for f in commun.CONFIG["flux"] if f.get("telegram"))
    assert commun.garde(_ft, "Real Madrid bid", "", "", ["real madrid"]) and not commun.garde(_ft, "Dumfries: “Real Madrid called”", "", "", ["real madrid"])
finally:
    commun.feedparser.parse, commun.lire_page, commun.time.time = _v
_vus = []
_vc, g.appeler_claude = g.appeler_claude, lambda p, *a: (_vus.append(p), "[]")[1]
g.trier([{"titre": "T", "resume": "", "source": "The Athletic - Mario Cortegana", "auteur": "Mario Cortegana", "lien": "x"}])
g.appeler_claude = _vc
assert "The Athletic, article de Mario Cortegana :" in _vus[0]
assert "Journaliste :" not in g.construire_prompt([{"source": "Fabrizio Romano", "auteur": "Fabrizio Romano", "titre": "T", "texte": "x", "type": "info", "_tri": _j("Fabrizio Romano", "accord")}])
print("OK journalistes")
# « 📸 خارج الملعب » (22 déc.) : seule dès son arrivée si l'intérêt est de 2 ou plus, avec photo, jamais le jour d'un match
s.noter(_con, [_b("jet", leger=True, interet=3), _b("les deux", leger=True, bascule=True), _b("fade", leger=True, interet=1)], [], cal.SEMAINE)
assert _e("jet", "📰 خبر | بوبليك | مبابي وحكيمي") == "📸 خارج الملعب | بوبليك | مبابي وحكيمي"
assert _e("les deux", "📰 خبر | آس | x").startswith("🚨") and _e("non", "📰 خبر | آس | x").startswith("📰")
import threads as _th
_dt, _cree = s.datetime.fromisoformat, "2026-12-22T10:00:00"
assert s.leger_seul(_con, "jet", _cree, _dt("2026-12-22T16:00:00")) and not s.leger_seul(_con, "jet", _cree, _dt("2026-12-22T16:01:00")), "6 h"
assert not s.leger_seul(_con, "fade", _cree, _dt("2026-12-22T10:01:00")), "intérêt 1"
_vrais = s.prochain_coup_envoi, cal.dernier_coup_envoi
s.prochain_coup_envoi, cal.dernier_coup_envoi = lambda utc: _dt("2026-12-23T20:00:00"), lambda utc: _dt("2026-12-20T20:00:00")
assert not s.jour_de_match(_dt("2026-12-22T22:59:00")) and s.jour_de_match(_dt("2026-12-22T23:01:00")), "minuit à Madrid"
assert s.jour_de_match(_dt("2026-12-20T22:30:00")) and not s.jour_de_match(_dt("2026-12-20T23:01:00")), "soir du match"
s.prochain_coup_envoi, cal.dernier_coup_envoi = _vrais
_maintenant = s.maintenant().isoformat(timespec="seconds")
_r = lambda lien, cree, motifs=(): _th.a_regrouper(_con, {"lien": lien, "cree": cree}, "📸 خارج الملعب | x | y", True, list(motifs))
assert not _r("jet", _maintenant) and _r("jet", "2026-12-01T10:00:00") and _r("fade", _maintenant), "sinon « على هامش اليوم »"
assert not _r("fade", _maintenant, ["source absente"])
# jamais sans photo : page relue si elle manque, un essai par heure ; jamais la couverture
_con.execute("CREATE TABLE articles (id INTEGER, image TEXT)")
_con.executemany("INSERT INTO articles VALUES (?, NULL)", [(1,), (2,), (3,)])
_vrais_ph = commun.lire_page_secours, _th.telecharger_image
_lues, _bonne = [], "https://img.as/b.png?a=1&width=1472"
def _telecharge(url, i, lien=""):
    if url != _bonne:
        raise ValueError("image inutilisable")
    return "a.png", b""
commun.lire_page_secours, _th.telecharger_image = (lambda url, **k: _lues.append(url) or _page), _telecharge
_ph = lambda i, image="", journal="AS": _th.photo_trouvee(_con, {"article_id": i, "lien": "https://as/x", "journal": journal, "image": image})
_page = "<p>sans image</p>"
assert _ph(1) is None and _ph(1) is None and len(_lues) == 1, "un essai par heure"
_page = '<meta property="og:image" content="https://img.as/b.png?a=1&amp;width=1472"/>'
_con.execute("UPDATE essais_photo SET date = '2026-12-01T10:00:00'")
assert _ph(1) == _bonne == _con.execute("SELECT image FROM articles WHERE id = 1").fetchone()[0] and len(_lues) == 2
assert _ph(2, _bonne) == _bonne and len(_lues) == 2, "photo en base : page pas relue"
assert _ph(2, "https://ge/None") == _bonne, "image cassée en base : celle de la page"
assert _th.medias_thread({"article_id": 1, "tweet": "📸 خارج الملعب | x", "journal": "AS", "lien": "https://as/x", "image": "https://ge/None", "galerie": "[]"}) == []
commun.lire_page_secours, _th.telecharger_image = _vrais_ph
print("OK hors du terrain")
assert gardes[0]["_tri"]["importance"] == 2 and gardes[0]["_tri"]["confirme"] is False
g.appeler_claude = lambda p, *a: "désolé"
assert g.trier([{"titre": "Fichaje", "resume": "", "source": "AS", "lien": "x"}]) is None
g.appeler_claude = commun.appeler_claude
print("OK relance JSON")
r = s.rapport(con)
assert "observation" in r and "REVIEW  AS | U (notes du tri absentes ou invalides)" in r, r
print("OK rapport")

# plan des opinions (observation, 3 déc.) : heures fixes selon le mode, les mieux notées d'abord
assert s.score_valide({"score": "12"}) == 10 and s.score_valide({}) is None
assert s.pas_creneau(cal.SEMAINE, None) == 3 and s.pas_creneau(cal.PRE, None) == 2 and s.pas_creneau(cal.LIVE, None) is None
assert s.pas_creneau(cal.POST, timedelta(hours=4)) == 1 and s.pas_creneau(cal.POST, timedelta(hours=8)) == 2
# part des opinions : quota restant moins les autres publications prévues selon le type de chaque jour restant
from datetime import date as _date
_j = _date(2026, 12, 5)
_moy = {"match": 50, "veille": 30, "lendemain": 25, "semaine": 15}
assert [s.type_jour(_j + timedelta(days=k), {_date(2026, 12, 6)}) for k in range(4)] == ["veille", "match", "lendemain", "semaine"]
# veille + match + lendemain + semaine = 120 prévues ; 200 - 120 = 80 pour 4 jours entiers -> 20 aujourd'hui
assert s.part_opinions(200, 0, _moy, {_date(2026, 12, 6)}, _j, 0, 4) == (80, 20)
assert s.part_opinions(200, 40, _moy, {_date(2026, 12, 6)}, _j, 0, 4) == (110, 27.5), "veille déjà au-delà de sa moyenne"
assert s.part_opinions(100, 0, _moy, {_date(2026, 12, 6)}, _j, 0, 4)[1] == 0, "les jours de match mangent tout"
import conference as _conf
with tempfile.TemporaryDirectory() as tmp:
    vrai = (cal.FICHIER, cal.lire_direct, _conf.lire_etat)
    cal.FICHIER = Path(tmp) / "matchs.json"
    cal.FICHIER.write_text(json.dumps([{"match": "Real Sociedad vs Real Madrid", "debut": "2026-12-02T20:00:00", "heure_fixee": True}]),
                           encoding="utf-8")
    cal.lire_direct = lambda: {}
    _conf.lire_etat = lambda: []
    try:
        assert cal.dernier_coup_envoi(datetime(2026, 12, 3)) == datetime(2026, 12, 2, 20) and cal.dernier_coup_envoi(datetime(2026, 12, 1)) is None
        cp = sqlite3.connect(":memory:")
        cp.executescript("CREATE TABLE posts (article_id INTEGER, tweet TEXT, statut TEXT, typefully TEXT, envoye TEXT);"
                         "CREATE TABLE articles (id INTEGER, section TEXT, mode TEXT); CREATE TABLE unes (jour TEXT, x TEXT);"
                         "CREATE TABLE resumes (jour TEXT, typefully TEXT)")
        reserve = commun.CONFIG.get("typefully_reserve", 0)
        op = lambda lien, score, titre="T": {"lien": lien, "source": "AS", "titre": titre, "type": "opinion", "_tri": {**n(ori=2, inte=2), "score": score}}
        s.CONFIG["plafond_opinions"] = {"WEEK_MODE": 6, "POST_MATCH_24H": 8, "PRE_MATCH_24H": 3}  # plafonds du test, pas ceux de config.json
        # semaine, 11 h à Madrid : le quota en permettrait 3, le plafond (6 sur 6 h-minuit) en permet 2 à l'heure fixe de 9 h
        s.noter(cp, [op("a", 8), op("b", 3), op("c", None), op("d", 6)], [], cal.SEMAINE)
        s.noter(cp, [{**op("z", 10), "_tri": {**n(ori=1, inte=1), "score": 10}}], [], cal.SEMAINE)  # écartée par la sélection : jamais choisie
        s.mettre_en_attente(cp, [op(l, 0) for l in "abcd"])
        assert s.planifier(cp, datetime(2026, 11, 30, 10), autres=10, quota=reserve + 15) == "2026-11-30 09h (3 h)"
        assert [l for (l,) in cp.execute("SELECT lien FROM plan_opinions WHERE etat = 'choisie' ORDER BY id")] == ["a", "d"]
        assert [it["lien"] for it in s.choisies(cp, "2026-11-30 09h (3 h)")] == ["a", "d"], "articles entiers, à rédiger"
        # seul un groupe du plan porte « groupe » : la rédaction ne fusionne que lui (6 déc.)
        cp.execute("INSERT INTO plan_opinions (lien, creneau, etat) VALUES ('g1', 'k', 'groupe'), ('g2', 'k', 'groupe'), ('s1', 'k', 'choisie')")
        s.mettre_en_attente(cp, [op("g1", 7), op("g2", 7), op("s1", 7)])
        assert [(it["lien"], it.get("groupe")) for it in s.choisies(cp, "k")] == [("g1", ""), ("g2", ""), ("s1", None)]
        assert {l for (l,) in cp.execute("SELECT lien FROM attente_opinions")} == {"b", "c"}, "les choisies quittent l'attente"
        # page refusée : la choisie « a » revient en attente, reprise au passage suivant sans heure fixe, une seule fois
        s.mettre_en_attente(cp, [op("a", 8)])
        assert [(it["lien"], it["plan"]) for it in s.reprises(cp)] == [("a", True)] and s.reprises(cp) == [], "reprise une fois"
        assert {l for (l,) in cp.execute("SELECT lien FROM attente_opinions")} == {"b", "c"}, "b et c attendent toujours leur heure fixe"
        assert s.planifier(cp, datetime(2026, 11, 30, 10, 30), autres=10, quota=reserve + 15) is None, "une seule fois par heure fixe"
        assert s.planifier(cp, datetime(2026, 11, 30, 4), autres=10, quota=reserve + 15) is None, "5 h à Madrid : la nuit"
        assert s.planifier(cp, datetime(2026, 12, 2, 20, 30), autres=0, quota=reserve + 15) is None, "rien pendant le match"
        # après-match : l'opinion du match (3 déc.) et l'avant-papier expirent ; les notes des joueurs sont à part (notes.py)
        s.noter(cp, [op("pre", 9)], [], cal.PRE)
        s.noter(cp, [op("live", 7)], [], cal.LIVE)
        s.noter(cp, [op("n1", 5)], [], cal.POST)
        s.mettre_en_attente(cp, [op(l, 0) for l in ("pre", "live", "n1")])
        _note = lambda lien, source: {**op(lien, None), "source": source, "type": "notes"}
        assert s.noter(cp, [_note("m", "Marca - Real Madrid"), _note("as", "AS")], [], cal.LIVE) == {"m": "PUBLISH", "as": "IGNORE"}, "même en match"
        import threads as _th
        assert _th.opinions_retenues(datetime(2026, 12, 2, 21)) and not _th.opinions_retenues(datetime(2026, 12, 2, 16)), "match"
        assert not _th.opinions_retenues(datetime(2026, 12, 2, 22, 40)), "soir du match : opinions jusqu'à minuit (5 déc.)"
        assert _th.opinions_retenues(datetime(2026, 11, 30, 4)) and not _th.opinions_retenues(datetime(2026, 12, 3, 5, 10)), "nuit ; lendemain 6 h"
        assert s.planifier(cp, datetime(2026, 12, 2, 22, 40), autres=0, quota=reserve + 100) == "2026-12-02 23h (1 h)", "soir du match"
        # jour de match : avant le coup d'envoi (21 h à Madrid), rythme de l'avant-match jusqu'à 3 h avant (9 déc.), 8 de la fin du match à minuit
        _cv = sqlite3.connect(":memory:")
        s.connexion_plan(_cv)
        s.CONFIG["fenetre_avant_match_heures"] = 3
        _pre = round(s.CONFIG["plafond_opinions"]["PRE_MATCH_24H"] * 12 / 18)  # 6 h-18 h sur 6 h-minuit
        assert s.plafond_du_moment(_cv, datetime(2026, 12, 2, 10)) == (_pre, 0, round(_pre / 2)), "11 h : au prorata de 6 h à 18 h"
        assert s.plafond_du_moment(_cv, datetime(2026, 12, 2, 16, 30))[2] == _pre, "17 h 30 : tout le plafond débloqué avant la fenêtre"
        assert s.plafond_du_moment(_cv, datetime(2026, 12, 2, 17, 30)) is None, "18 h 30 : place au match"
        assert _th.opinions_retenues(datetime(2026, 12, 2, 17)) and not _th.opinions_retenues(datetime(2026, 12, 2, 16, 59)), "3 h avant"
        assert s.planifier(cp, datetime(2026, 12, 2, 17, 30), autres=0, quota=reserve + 100) is None, "aucune heure fixe dans la fenêtre"
        assert s.veille_du_coup_envoi(datetime(2026, 12, 2, 17)) == datetime(2026, 12, 2, 20)
        s.CONFIG["ecart_opinions_minutes"] = 0
        assert s.plafond_du_moment(_cv, datetime(2026, 12, 2, 22, 40)) == (8, 0, 8), "soir du match, sans écart"
        s.CONFIG["ecart_opinions_minutes"] = 40  # fin comptée à 23 h 30 : une seule avant minuit, le reste le lendemain
        assert s.plafond_du_moment(_cv, datetime(2026, 12, 2, 22, 40)) == (1, 0, 1), "match tardif"
        assert s.plafond_du_moment(_cv, datetime(2026, 12, 3, 9))[0] == s.CONFIG["plafond_opinions"]["POST_MATCH_24H"], "lendemain"
        assert cal.phase(datetime(2026, 12, 3, 22, 45)) == "WEEK_MODE" and s.plafond_du_moment(_cv, datetime(2026, 12, 3, 22, 45))[0] == \
            s.CONFIG["plafond_opinions"]["POST_MATCH_24H"], "lendemain soir passé en semaine : le plafond de l'après-match tient (7 déc.)"
        assert s.plafond_du_moment(_cv, datetime(2026, 12, 2, 21)) is None, "pendant le match"
        # espacement (5 déc.) : la 2e opinion sort 1 h après la 1re si celle-ci n'est pas encore sortie
        _maint = _th.maintenant
        try:
            _th.CONFIG["ecart_opinions_minutes"] = 60  # écart du test, pas celui de config.json
            _th.maintenant = lambda: datetime(2026, 12, 5, 12)
            assert _th.heure_opinion(cp) == datetime(2026, 12, 5, 12), "aucune opinion en attente : tout de suite"
            cp.execute("INSERT INTO heures_opinions VALUES ('2026-12-05T11:50:00')")
            assert _th.heure_opinion(cp) == datetime(2026, 12, 5, 12, 50)
            cp.execute("INSERT INTO heures_opinions VALUES ('2026-12-05T12:50:00')")
            assert _th.heure_opinion(cp) == datetime(2026, 12, 5, 13, 50), "à la chaîne"
            _th.maintenant = lambda: datetime(2026, 12, 5, 15)
            assert _th.heure_opinion(cp) == datetime(2026, 12, 5, 15), "la précédente est sortie"
        finally:
            _th.maintenant = _maint
        assert s.planifier(cp, datetime(2026, 12, 2, 23, 10), autres=0, quota=reserve + 100) is None, "la nuit : rien (3 déc.)"
        assert s.planifier(cp, datetime(2026, 12, 3, 5, 10), autres=0, quota=reserve + 100) == "2026-12-03 06h (2 h)", "première à 6 h"
        etats = dict(cp.execute("SELECT lien, etat FROM plan_opinions WHERE lien IN ('pre', 'live', 'c')"))
        assert etats == {"pre": "expirée", "c": "expirée"}, etats
        assert not cp.execute("SELECT 1 FROM plan_opinions WHERE lien IN ('m', 'as')").fetchone(), "les notes ne passent pas par le plan"
        # 7 déc. : une opinion de la semaine n'expire plus au passage en avant-match (match du 2 déc. à 21 h, Madrid)
        _ce = sqlite3.connect(":memory:")
        _ce.executescript("CREATE TABLE posts (article_id INTEGER, tweet TEXT, statut TEXT, typefully TEXT, envoye TEXT);"
                          "CREATE TABLE articles (id INTEGER, section TEXT, mode TEXT)")
        s.connexion_plan(_ce)
        _ce.execute("INSERT INTO decisions (date, phase, lien, journal, titre, type, decision, actuel, score) VALUES"
                    " ('2026-12-01T19:00:00', 'WEEK_MODE', 'w', 'AS', 'Semaine', 'opinion', 'PUBLISH', 'garde', 7)")
        _ce.execute("INSERT INTO attente_opinions VALUES ('w', '2026-12-01T19:00:00', '{}')")
        assert s.planifier(_ce, datetime(2026, 12, 2, 7, 10), autres=0, quota=reserve + 100), "heure fixe de l'avant-match"
        assert dict(_ce.execute("SELECT lien, etat FROM plan_opinions")) == {"w": "choisie"}, "semaine -> avant-match : pas périmée"
    finally:
        cal.FICHIER, cal.lire_direct, _conf.lire_etat = vrai
print("OK plan des opinions")

# calendrier : les matchs passés depuis moins de 3 jours restent dans matchs.json à la revue du lundi (avant : perdus)
import calendrier as _calr
_nouveaux = [{"match": "A vs Real Madrid", "debut": "2026-12-06T15:15:00", "heure_fixee": True}]
_anciens = [{"match": "Real Madrid vs X", "debut": "2026-11-28T20:00:00"}, {"match": "Real Sociedad vs Real Madrid", "debut": "2026-12-02T18:00:00"},
            {"match": "A vs Real Madrid", "debut": "2026-12-06T15:15:00", "heure_fixee": False}]
_ecrits = _calr.avec_recents(_nouveaux, _anciens, datetime(2026, 12, 3, 6))
assert [m["debut"] for m in _ecrits] == ["2026-12-02T18:00:00", "2026-12-06T15:15:00"] and _ecrits[1]["heure_fixee"], _ecrits
print("OK matchs récents gardés")

# barème du 5 déc. : grille de 5 critères additionnés, seuil de la grille, diversité des journaux, regroupement par sujet
assert s.score_valide({"grille": {"these": 2, "matiere": 2, "angle": 1, "actualite": 2, "apport": 1}, "score": 3}) == 8, "la grille l'emporte"
assert s.score_valide({"grille": {"these": 5, "matiere": 2, "angle": 0, "actualite": 0, "apport": 0}}) == 4, "critère borné à 2"
assert s.score_valide({"grille": {"these": 2}, "score": 6}) == 6, "grille incomplète : le score"
assert s.grille_texte({"grille": {"these": 2, "matiere": 5, "angle": 1, "actualite": 0, "apport": 1}}) == "22101", "détail borné à 2"
assert s.grille_texte({"grille": {"these": 2}}) is None and s.grille_texte({"score": 6}) is None
_n = {"importance": 1, "originalite": 1, "interet": 2, "urgence": 0}
s.CONFIG["seuil_opinion"] = 4
assert s.decider("opinion", _n, 3, cal.SEMAINE, score=7)[0] == "PUBLISH", "un 7/10 passe même avec originalité 1"
assert s.decider("opinion", _n, 3, cal.SEMAINE, score=3)[0] == "IGNORE"
assert [s.decider("opinion", None, 3, cal.SEMAINE, score=x)[0] for x in (1, 5, None)] == ["IGNORE", "PUBLISH", "REVIEW"], "notes du tri absentes : la note sur le texte décide (La Galerna, 23 déc.)"
assert s.decider("opinion", _n, 3, cal.SEMAINE)[0] == "PUBLISH", "sans grille : l'ancienne règle"
assert s.decider("opinion", _n, 3, cal.LIVE, score=9)[0] == "IGNORE", "jamais pendant le match"
_cd = sqlite3.connect(":memory:")
s.connexion_plan(_cd)
_cd.execute("INSERT INTO creneaux (cle, date, choisis) VALUES ('k', '2026-12-05T08:00:00', 1)")
_cd.execute("INSERT INTO plan_opinions (lien, creneau, etat) VALUES ('dc0', 'k', 'choisie')")
_cd.execute("INSERT INTO decisions (lien, journal, sujet) VALUES ('dc0', 'Defensa Central', 'mourinho et le gato')")
_seules = [("dc1", 6, "A", "x", "Defensa Central"), ("gal", 6, "B", "y", "La Galerna"), ("abc", 5, "C", "mourinho et le gato", "ABC")]
_choix = s.choisir(_cd, _seules, 1, datetime(2026, 12, 5, 5))
assert _choix == [("choisie", [_seules[1]])], "2e opinion de Defensa Central aujourd'hui : -1, La Galerna passe devant"
_seules = [("a1", 7, "A", "güler titulaire", "AS"), ("m1", 5, "B", "güler titulaire", "Marca"), ("z", 6, "C", None, "ABC"),
           ("g1", 4, "D", "güler titulaire", "La Galerna"), ("g2", 3, "E", "güler titulaire", "COPE")]
_choix = s.choisir(_cd, _seules, 2, datetime(2026, 12, 5, 5))
assert _choix == [("groupe", [_seules[0], _seules[1], _seules[3]]), ("choisie", [_seules[2]])], _choix
assert s.sujets_publies(_cd, datetime(2026, 12, 5, 12)) == {"mourinho et le gato": 1}
_cd.execute("INSERT INTO creneaux (cle, date, choisis) VALUES ('k2', '2026-12-05T10:00:00', 1)")
_cd.executemany("INSERT INTO plan_opinions (lien, creneau, etat) VALUES (?, 'k2', 'groupe')", [("g0",), ("g9",)])
_cd.executemany("INSERT INTO decisions (lien, journal, sujet) VALUES (?, 'AS', 'mourinho et le gato')", [("g0",), ("g9",)])
assert s.sujets_publies(_cd, datetime(2026, 12, 5, 12)) == {"mourinho et le gato": 2}, "un regroupement compte pour un post (7 déc.)"
assert s.sujets_en_cours(_cd, datetime(2026, 12, 5, 12)) == ["mourinho et le gato"]
print("OK barème des opinions")
import threads as _thi
_vrais_p = (_thi.photo_convient, _thi.photos_article, _thi.telecharger_image, _thi.appeler_claude)
_a = {"article_id": 1, "journal": "La Galerna", "auteur": "", "titre": "ت", "titre_original": "T", "texte": "ن", "lien": "https://g/x/", "image": "logo"}
_corps = ["logo", "texte", "vini"]
_thi.photos_article = lambda t: _corps
_thi.photo_convient = lambda t, u: u in ("une", "vini")
assert _thi.photo_choisie({**_a, "image": "une"}) == "une"
assert _thi.photo_choisie(_a) == "vini" == _thi.photo_choisie({**_a, "image": None}), "sinon la première du corps qui convient"
_corps = []
assert _thi.photo_choisie(_a) == "", "sinon photo_joueur"
def _panne(t, u):
    raise commun.ErreurClaude("quota")
_thi.photo_convient = _panne
assert _thi.photo_choisie(_a) == "logo", "Claude en panne : photo principale gardée, tweet pas bloqué"
def _refusee(t, u):
    raise OSError("403")
_thi.photo_convient = _refusee
assert _thi.photo_choisie(_a) == "", "photo refusée par son site : on cherche ailleurs"
# photo récente du joueur (27 déc.) : seul du Real nommé dans le titre, titres qui commencent par lui d'abord, 30 jours, jamais deux fois
_cp = sqlite3.connect(":memory:")
_cp.execute("CREATE TABLE articles (id INTEGER, date TEXT, lien TEXT, titre_original TEXT, image TEXT)")
_cp.executemany("INSERT INTO articles VALUES (?, strftime('%Y-%m-%dT%H:%M:%S', 'now', ?), 'https://m.es/a', ?, ?)", [
    (1, "-0 days", "Dumfries will not leave; same for Güler", ""), (2, "-1 days", "Courtois supera a Dumfries", "duo"),
    (3, "-2 days", "El Madrid y Dumfries", "milieu"), (4, "-9 days", "Dumfries: “Juego menos”", "debut"),
    (5, "-40 days", "Dumfries marca", "vieille"), (6, "-3 days", "Dumfries vuelve", "reprise"), (7, "-1 days", "Otra noticia", "reprise"),
    (8, "-1 days", "Güler brilla", "guler")])
_vues, _tj = [], {"article_id": 1, "titre_original": "Dumfries will not leave; same for Güler", "lien": "x"}
_thi.photo_convient = lambda t, u: _vues.append((u, t["lien"])) or u == "guler"
assert _thi.photo_joueur(_cp, _tj) == "guler" and _vues == [(u, "https://m.es/a") for u in ("debut", "milieu", "guler")], _vues
assert _thi.photo_joueur(_cp, {**_tj, "titre_original": "El boomerang"}) == ""
_thi.photo_convient = _panne
assert _thi.photo_joueur(_cp, _tj) == "", "Claude en panne : texte seul"
_thi.photo_convient, _thi.photos_article = _vrais_p[:2]
assert _thi.photos_article({**_a, "journal": "AS"}) == [], "corps lu seulement par l'API WordPress"
from io import BytesIO as _BytesIO
from PIL import Image as _Image
_tampon = _BytesIO()
_Image.new("RGB", (900, 600)).save(_tampon, "PNG")
_thi.telecharger_image = lambda url, i, lien="": ("a.png", _tampon.getvalue())
for _rep, _attendu in (('```json {"montre": "logo", "convient": false}```', False), ('{"convient": true}', True), ("désolé", True)):
    _thi.appeler_claude = lambda p, *a, **k: _rep
    assert _thi.photo_convient(_a, "https://g/a.png") is _attendu
_prompts = []
_thi.appeler_claude = lambda p, *a, **k: _prompts.append(p) or "{}"
_thi.photo_convient(_a, "https://g/a.png"), _thi.photo_convient({**_a, "reprise": True}, "https://g/a.png")
assert [_thi.REPRISE in p for p in _prompts] == [False, True], "photo d'un autre article : contrôle plus strict"
assert not (commun.BASE / "photo-1.jpg").exists()
_thi.photo_convient, _thi.photos_article, _thi.telecharger_image, _thi.appeler_claude = _vrais_p
print("OK photo vérifiée par Claude")
