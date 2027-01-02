"""Vérification rapide du tableau de bord : python test_statut.py (panne, quota à 90 %, journée calme, secrets masqués)."""
import re
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import calendrier
import conference
import statut as s

sys.stdout.reconfigure(encoding="utf-8")
# jamais les vrais conference.json et direct.json : leurs notes « relais » (16 déc.) ajoutaient une alerte Buffer au test
conference.lire_etat = lambda: []
calendrier.lire_direct = lambda: {}
UTC = datetime(2026, 11, 23, 17, 0)  # 18 h à Madrid
RIEN = Path("inexistant")


def run(minutes_avant, conclusion="success"):
    t = s.iso(UTC - timedelta(minutes=minutes_avant)) + "Z"
    return {"status": "completed", "conclusion": conclusion, "created_at": t, "updated_at": t, "html_url": "https://github.com/x/actions/runs/1"}


def base():
    con = sqlite3.connect(":memory:")  # tables absentes : chaque compteur vaut 0, comme une base neuve
    con.execute("CREATE TABLE unes (jour TEXT, journal TEXT, x TEXT, facebook TEXT)")
    con.executemany("INSERT INTO unes VALUES ('2026-11-23', ?, 'sans', 'sans')", [("marca",), ("as",)])  # unes sans le Real : pas d'alerte
    con.execute("CREATE TABLE resumes (jour TEXT, typefully TEXT)")
    con.execute("INSERT INTO resumes VALUES ('2026-11-22', '123')")
    con.execute("CREATE TABLE divers (jour TEXT, typefully TEXT)")
    con.execute("INSERT INTO divers VALUES ('2026-11-22', 'vide')")  # aucune petite nouvelle : pas d'alerte
    return con


def rendre(passages, quota, sante=None, **kw):
    d = s.donnees(base(), UTC, passages, scripts=RIEN, rangement=RIEN, quota=quota, brouillons=set(), sante=sante, **kw)
    return d, s.page(d)


SANTE_OK = {"numero": 17, "url": "https://github.com/x/issues/17", "date": "", "lignes": [("ok", "Jeton Facebook valide (Page « P »).")]}

# 1. panne : dernier passage vieux de 2 h
d, html = rendre([run(120)], (300, 1000, 400, False), SANTE_OK)
assert d["alertes"][0]["niveau"] == "panne" and "Aucun passage depuis 120 min" in d["alertes"][0]["quoi"], d["alertes"]
assert 'class="etat-global e-bloque"' in html and "Panne en cours" in html
assert "Rien à traiter" not in html
assert f'class="badge b-panne" id="badge" data-n="{len(d["alertes"])}">' in html

# 2. quota projeté à 90 %
d, html = rendre([run(5)], (810, 1000, 900, True), SANTE_OK)
q = [a for a in d["alertes"] if "Quota Typefully projeté à 90 %" in a["quoi"]]
assert q and q[0]["niveau"] == "surveiller", d["alertes"]
assert "Ça tourne · 1 point à regarder" in html and "r-surveiller" in html

# 3. journée calme : rien à traiter, bandeau vert
d, html = rendre([run(15), run(5)], (300, 1000, 400, False), SANTE_OK)
assert d["alertes"] == [], d["alertes"]
assert "Rien à traiter" in html and 'class="etat-global e-ok"' in html and ">Tout tourne<" in html
assert 'id="badge" data-n="0" hidden>' in html

# pages « Le projet » et « Architecture » : écrites à côté de la régie, liées entre elles, ancres existantes, rien vers claude.ai
_sortie = s.SORTIE
with tempfile.TemporaryDirectory() as _tmp:
    s.SORTIE = Path(_tmp) / "statut"
    try:
        s.ecrire(d)
        _pages = {f.name: f.read_text(encoding="utf-8") for f in s.SORTIE.iterdir()}
    finally:
        s.SORTIE = _sortie
assert set(_pages) == {"index.html", "projet.html", "architecture.html"}, set(_pages)
assert all(f'href="{f}"' in _pages["index.html"] for f in ("projet.html", "architecture.html"))
for _nom, _h in _pages.items():
    assert "claude.ai" not in _h, _nom
    for _cible, _ancre in re.findall(r'href="([a-z]+\.html)?(?:#([\w-]+))?"', _h):
        assert (_cible or _nom) in _pages and (not _ancre or f'id="{_ancre}"' in _pages[_cible or _nom]), (_nom, _cible, _ancre)
for _nom in ("projet.html", "architecture.html"):
    _h = _pages[_nom]
    assert "État au 25 décembre 2026" in _h and 'href="index.html"' in _h and 'id="theme"' in _h, _nom
    assert {"projet.html": "architecture.html", "architecture.html": "projet.html"}[_nom] in _h
    assert "peña officielle" not in _h.lower() and "/50" not in _h and "150 publications" not in _h, _nom
import pena  # noqa: E402
assert f'href="{pena.GROUPE}"' in _pages["projet.html"]  # même lien que la signature de recrutement
# réglages relus dans config.json au moment de générer
_reserve = s.CONFIG["typefully_reserve"]
s.CONFIG["typefully_reserve"] = 77
assert all("77 publications" in s.page_publique(f) for f in ("projet.html", "architecture.html"))
s.CONFIG["typefully_reserve"] = _reserve
print("test_statut pages publiques : OK")
assert "un passage toutes les ~10 min" in html  # rythme mesuré, pas écrit à la main

# 3 bis. « 📎 على هامش اليوم » pas parti cette nuit : alerte et agent au repos
_b = base()
_b.execute("DELETE FROM divers")
d = s.donnees(_b, UTC, [run(15), run(5)], scripts=RIEN, rangement=RIEN, quota=(300, 1000, 400, False), brouillons=set(), sante=SANTE_OK)
assert [a["quoi"] for a in d["alertes"]] == ["Le post « 📎 على هامش اليوم » n'est pas parti cette nuit."], d["alertes"]
_ag = next(a for g in [d["agents"]] for a in (g if isinstance(g, list) else [x for v in g.values() for x in v]) if a["id"] == "divers")
assert dict(_ag["rangs"])["Aujourd'hui"] == "pas publié cette nuit"

# 3 ter. « 🗓️ يوم المباراة » : jour de match à 18 h à Madrid sans post de 6 h -> alerte ; publié -> rien
import calendrier as _cal
import json as _json
import tempfile as _tmp
with _tmp.TemporaryDirectory() as _d:
    _fichier, _cal.FICHIER = _cal.FICHIER, Path(_d) / "matchs.json"
    _cal.FICHIER.write_text(_json.dumps([{"match": "Real Madrid vs Girona", "debut": "2026-11-23T20:00:00", "heure_fixee": True}]), encoding="utf-8")
    try:
        _b = base()
        d = s.donnees(_b, UTC, [run(15), run(5)], scripts=RIEN, rangement=RIEN, quota=(300, 1000, 400, False), brouillons=set(), sante=SANTE_OK)
        assert [a["quoi"] for a in d["alertes"]] == ["Le post « 🗓️ يوم المباراة » n'est pas parti ce matin (Real Madrid vs Girona)."], d["alertes"]
        assert d["alertes"][0]["pourquoi"] == "Il n'est plus tenté après midi."
        _b.execute("CREATE TABLE jours_match (debut TEXT PRIMARY KEY, typefully TEXT)")
        _b.execute("INSERT INTO jours_match VALUES ('2026-11-23T20:00:00', 'buffer:1')")
        d = s.donnees(_b, UTC, [run(15), run(5)], scripts=RIEN, rangement=RIEN, quota=(300, 1000, 400, False), brouillons=set(), sante=SANTE_OK)
        assert d["alertes"] == [], d["alertes"]
        _jm = next(a for a in d["agents"] if a["id"] == "jour_match")
        assert dict(_jm["rangs"]) == {"Dernier": "publié le 23/11 (Real Madrid vs Girona)", "Aujourd'hui": "publié sur X (Real Madrid vs Girona)"}
        _matin = datetime(2026, 11, 23, 4, 30)  # 5 h 30 à Madrid : prévu, pas d'alerte
        assert s.jour_de_match(base(), _matin, s.heure_madrid(_matin))[0] == "prévu à 6 h (heure de Madrid)"
    finally:
        _cal.FICHIER = _fichier

# 3 quater. suite du tirage : tirage abandonné il y a 2 jours -> une alerte
import threads as _t
_depuis, _t.SUITE_DEPUIS = _t.SUITE_DEPUIS, ""
try:
    _b = base()  # sans row_factory, comme le vrai tableau de bord
    _b.execute("CREATE TABLE articles (id INTEGER PRIMARY KEY, titre_original TEXT, chapeau TEXT, lien TEXT)")
    _b.execute("CREATE TABLE posts (article_id INTEGER, tweet TEXT, statut TEXT, envoye TEXT, typefully TEXT, date TEXT)")
    _b.executemany("INSERT INTO articles VALUES (?, '', '', ?)", [(1, "https://www.realmadrid.com/x/sorteo-16avos-copa-del-rey"),
                                                                 (2, "https://www.realmadrid.com/x/sorteo-octavos-champions")])
    _b.executemany("INSERT INTO posts VALUES (?, ?, 'immédiat', ?, ?, ?)", [
        (1, "🚨 عاجل | ريال مدريد | ريال أبيلا منافس ريال مدريد", "2026-11-23T10:00:00", "buffer:1", "2026-11-23T10:00:00"),
        (2, "🚨 عاجل | ريال مدريد | بنفيكا في ثمن النهائي", "2026-10-31T10:00:00", "buffer:2", "2026-10-31T10:00:00")])
    d = s.donnees(_b, UTC, [run(15), run(5)], scripts=RIEN, rangement=RIEN, quota=(300, 1000, 400, False), brouillons=set(), sante=SANTE_OK)
    _q = [a["quoi"] for a in d["alertes"]]
    assert "Suite du tirage abandonnée après 3 semaines (بنفيكا في ثمن النهائي)." in _q, _q
    _st = next(a for a in d["agents"] if a["id"] == "suite_tirage")
    assert dict(_st["rangs"]) == {"En attente": "ريال أبيلا منافس ريال مدريد (Copa del Rey)", "Au total": "0 tweet publié"}, _st["rangs"]
    _b.execute("INSERT INTO suites_tirage VALUES (2, 'fini', NULL)")
    d = s.donnees(_b, UTC, [run(15), run(5)], scripts=RIEN, rangement=RIEN, quota=(300, 1000, 400, False), brouillons=set(), sante=SANTE_OK)
    assert not [a for a in d["alertes"] if "Suite du tirage" in a["quoi"]], d["alertes"]
finally:
    _t.SUITE_DEPUIS = _depuis

# 3 ter. « regroupé » (gardé pour على هامش اليوم) : contrôlé, mais pas compté comme tweet envoyé ; c'est un des articles collectés
_b = base()
_b.execute("CREATE TABLE articles (id INTEGER PRIMARY KEY, date TEXT, section TEXT, journal TEXT)")
_b.executemany("INSERT INTO articles VALUES (?, ?, 'actus', 'AS')", [(i, s.iso(UTC)) for i in (1, 2, 4)])
_b.execute("CREATE TABLE posts (article_id INTEGER, tweet TEXT, statut TEXT, envoye TEXT, typefully TEXT, date TEXT)")
_b.executemany("INSERT INTO posts VALUES (?, '📰 x', ?, ?, ?, ?)", [(1, "immédiat", s.iso(UTC), "buffer:1", s.iso(UTC)), (2, "regroupé", s.iso(UTC), "regroupé", s.iso(UTC))])
d = s.donnees(_b, UTC + timedelta(minutes=1), [run(5)], scripts=RIEN, rangement=RIEN, quota=(300, 1000, 400, False), brouillons=set(), sante=SANTE_OK)
assert next(k for k in d["kpi"] if k["nom"] == "Tweets X")["valeur"] == "1", d["kpi"]
assert next((k["valeur"], k["detail"]) for k in d["kpi"] if k["nom"] == "Articles collectés") == ("3", "1 gardé pour « \u2068على هامش اليوم\u2069 »")
assert sum(d["graphes"]["par_jour"][s.GARDES]) == 1 and sum(d["graphes"]["par_jour"]["Articles à tweeter"]) == 2 and sum(d["graphes"]["par_jour"]["Tweets d'articles"]) == 1
_ag = {a["id"]: dict(a["rangs"])["Aujourd'hui"] for a in d["agents"] if a["id"] in ("editeur_x", "controleur")}
assert "gardé" not in dict(next(a for a in d["agents"] if a["id"] == "editeur_x")["rangs"])["Hier"]  # rien de gardé : pas de mention
assert _ag["editeur_x"] == "1 tweet envoyé, dont 1 publié(s) tout de suite · 1 gardé pour « \u2068على هامش اليوم\u2069 »" and _ag["controleur"].startswith("2 tweets contrôlés"), _ag

# 3 quater. total sur X : articles + autres (liens_x hors articles, direct, conférences), un relais par Typefully compté une seule fois
_b.execute("CREATE TABLE liens_x (typefully TEXT PRIMARY KEY, url TEXT, date TEXT)")
_b.executemany("INSERT INTO liens_x VALUES (?, '', ?)", [("buffer:1", s.iso(UTC)), ("77", s.iso(UTC) + ".123Z"), ("78", s.iso(UTC) + ".123Z")])
_dir = {s.iso(UTC): {"cles": ["début", "fin"], "reperes": [[s.iso(UTC), "début", "0-0"], [s.iso(UTC), "fin", "0-0"]], "relais": [{}]},
        "2026-10-01T20:00:00": {"cles": ["début"]}}
s.noter_autres_tweets(_b, _dir, [{"debut": s.iso(UTC), "tweets": ["a", "b"], "annonce": True, "tweet_fin": True}])
assert s.compter(_b, *s.SERIES[s.AUTRES][:2], UTC, UTC + timedelta(seconds=1)) == 2 + 1 + 4
import conference as _cf, calendrier as _cal
_lus, _cf.lire_etat, _cal.lire_direct = (_cf.lire_etat, _cal.lire_direct), lambda: [], lambda: {}
try:
    d = s.donnees(_b, UTC + timedelta(minutes=1), [run(5)], scripts=RIEN, rangement=RIEN, quota=(300, 1000, 400, False), brouillons=set(), sante=SANTE_OK)
finally:
    _cf.lire_etat, _cal.lire_direct = _lus
_k = next(k for k in d["kpi"] if k["nom"] == "Tweets X")
assert _k["valeur"] == "3" and _k["detail"].startswith("1 d'articles · 2 autres"), _k
_b.execute("INSERT INTO posts VALUES (3, '📰 y', 'file', ?, '9', ?)", (s.iso(UTC + timedelta(minutes=5)), s.iso(UTC)))  # programmé : pas encore parti
_cf.lire_etat, _cal.lire_direct = lambda: [], lambda: {}
try:
    d = s.donnees(_b, UTC + timedelta(minutes=1), [run(5)], scripts=RIEN, rangement=RIEN, quota=(300, 1000, 400, False), brouillons=set(), sante=SANTE_OK)
finally:
    _cf.lire_etat, _cal.lire_direct = _lus
_k = next(k for k in d["kpi"] if k["nom"] == "Tweets X")
assert _k["valeur"] == "3" and _k["detail"].startswith("1 d'articles · 2 autres"), _k

# 4. API indisponibles : la page le dit au lieu d'afficher des zéros
d, html = rendre([], None, None, github_ok=False, indispo=["Quota Typefully : donnée indisponible, l'API Typefully a répondu « 401 »."])
assert "donnée indisponible" in html and "Données indisponibles" in html
assert "Quota Typefully illisible" in html

# 5. santé du lundi en échec → alerte « important » et agent bloqué
mauvais = dict(SANTE_OK, lignes=[("ko", "Jeton Facebook refusé (HTTP Error 400). À renouveler")])
d, html = rendre([run(5)], (300, 1000, 400, False), mauvais)
assert d["alertes"][0]["niveau"] == "important" and next(a for a in d["agents"] if a["id"] == "sante")["etat"] == "bloque"
d, _ = rendre([run(5)], (300, 1000, 400, False), dict(mauvais, ouverte=False))  # issue fermée : plus d'alerte
assert not any("Santé technique du lundi" in a["titre"] for a in d["alertes"]), d["alertes"]
# quota du rapport d'un autre mois : ligne cachée (le compteur Typefully est repassé à zéro le 1er) ; même mois : gardée
_q = dict(SANTE_OK, lignes=[("alerte", "Quota Typefully : 903 publications sur 1000 ce mois-ci")])
_ag = lambda d: str(next(a for a in d["agents"] if a["id"] == "sante"))
assert "903" not in _ag(rendre([run(5)], (300, 1000, 400, False), dict(_q, date="2026-10-26T18:21:00Z"))[0])
assert "903" in _ag(rendre([run(5)], (300, 1000, 400, False), dict(_q, date="2026-11-16T18:21:00Z"))[0])

# 6. aucun jeton sur la page, même dans un message d'erreur
assert s.masquer("HTTP 400 https://graph.facebook.com/me?access_token=EAABsecret123&fields=id") == "HTTP 400 https://graph.facebook.com/me?access_token=…&fields=id"
assert "EAAB" not in s.masquer("jeton EAABwzLixnjYBO" + "x" * 40)
assert "1234567890ab" not in s.masquer("'-H', 'Authorization: Bearer 12345678-aaaa-bbbb-cccc-1234567890ab', '-d'")  # clé de 36 caractères
assert not re.search(r"Bearer|access_token=[^…]", html)

# 7. section santé de l'issue du lundi lue
assert s.sante_issue("## Santé technique\n\n- ✅ ok\n- ❌ **Jeton** refusé\n\n## Suite\n- ✅ hors section") == [("ok", "ok"), ("ko", "Jeton refusé")]

# 8. conférence de presse superposée à la phase dans le badge
import conference
vrai_etat, T = conference.lire_etat, datetime(2026, 11, 28, 22, 45)
try:
    conference.lire_etat = lambda: [{"journal": None, "debut": "2026-11-28T22:40:00", "fini": False}]
    assert s.conference_du_moment(T) == "attendue"
    conference.lire_etat = lambda: [{"journal": "AS", "debut": "2026-11-28T22:40:00", "fini": False}]
    assert s.conference_du_moment(T) == "en direct"
    conference.lire_etat = lambda: [{"journal": "AS", "debut": "2026-11-28T22:40:00", "fini": True}]
    assert s.conference_du_moment(T) is None
    # relance après la conférence (12 déc.) : ses réponses sont au registre, rien n'est « attendu »
    conference.lire_etat = lambda: [{"conference": "c", "journal": "AS", "debut": "2026-11-28T20:00:00", "fini": True,
                                     "reponses": [{"publiee": "2026-11-28T20:10:00"}]},
                                    {"conference": "c", "journal": None, "debut": "2026-11-28T22:40:00", "fini": False}]
    assert s.conference_du_moment(T) is None
    # faux départ fini à vide pendant que le vrai direct tourne : en cours, pas raté ; raté seulement une fois la conférence passée
    _faux = [{"debut": "2026-11-28T06:31:00", "fini": True}, {"debut": "2026-11-28T08:21:00", "fini": False}]
    assert s.conf_etape("Conf", _faux, "avenir", "x")["etat"] == "avenir"
    assert s.conf_etape("Conf", _faux[:1], "avenir", "x")["etat"] == "avenir"
    assert s.conf_etape("Conf", _faux[:1], "rate", "x")["etat"] == "rate"
finally:
    conference.lire_etat = vrai_etat
assert "CONFÉRENCE DE PRESSE" in s.phase_html(("POST_MATCH_24H", "Real Madrid vs Alavés"), "en direct")
assert "CONFÉRENCE" not in s.phase_html(("POST_MATCH_24H", "Real Madrid vs Alavés"))

# 9. conférence d'après-match sans récapitulatif 2 h après la fin du match : alerte (28 nov.)
import calendrier
import tempfile
vrais_cal = (calendrier.FICHIER, calendrier.lire_direct)
with tempfile.TemporaryDirectory() as tmp:
    try:
        calendrier.FICHIER = Path(tmp) / "matchs.json"
        calendrier.FICHIER.write_text('[{"match": "Real Madrid vs Alavés", "debut": "2026-11-28T20:00:00", "heure_fixee": true}]',
                                      encoding="utf-8")
        calendrier.lire_direct = lambda: {"2026-11-28T20:00:00": {"fin_a": "2026-11-28T21:55:37"}}
        c9 = sqlite3.connect(":memory:")
        c9.execute("CREATE TABLE articles (lien TEXT, date TEXT)")
        assert s.conference_manquee(c9, datetime(2026, 11, 28, 23, 0)) is None, "1 h après la fin : trop tôt"
        assert s.conference_manquee(c9, datetime(2026, 11, 29, 0, 0)) == "Real Madrid vs Alavés"
        c9.execute("INSERT INTO articles VALUES ('https://www.marca.com/x-directo.html#link-8193', '2026-11-28T22:29:19')")
        assert s.conference_manquee(c9, datetime(2026, 11, 29, 0, 0)) is None, "récapitulatif de Marca en base"
        assert s.conference_manquee(c9, datetime(2026, 11, 30, 0, 0)) is None, "plus de 24 h : plus d'alerte"
    finally:
        calendrier.FICHIER, calendrier.lire_direct = vrais_cal

# 10. carte « Match » (avant, pendant, après) et agenda des 48 h, sur des données injectées
import json
c10 = sqlite3.connect(":memory:")
c10.execute("CREATE TABLE articles (id INTEGER PRIMARY KEY, journal TEXT, lien TEXT, date TEXT, titre_original TEXT, texte TEXT)")
c10.execute("CREATE TABLE posts (article_id INTEGER, tweet TEXT, statut TEXT, date TEXT, typefully TEXT, envoye TEXT)")
c10.execute("CREATE TABLE decisions (lien TEXT, motif TEXT, date TEXT)")  # AS : adversaire repéré par le motif du tri, pas par le lien
c10.execute("INSERT INTO decisions VALUES ('https://as.com/matarazzo', 'information (importance 2, intérêt 2) · déclaration de l''adversaire (Alavés)', '2026-11-28T23:00:00')")
for i, (journal, lien, date, tweet, envoye) in enumerate([
        ("AS", "https://as.com/liste", "2026-11-27T12:40:00", "📝 القائمة | 23 لاعبًا", "2026-11-27T12:44:13"),
        ("Marca", "https://www.marca.com/futbol/alaves/2026/11/28/quique.html", "2026-11-28T23:09:44", "🗣️ ألافيس | كيكي: «...»", "2026-11-28T23:15:00"),
        ("Marca", "https://www.marca.com/x-directo.html#link-8193", "2026-11-28T22:29:19", "🎙️ مؤتمر مورينيو | «...»", "2026-11-28T22:40:00"),
        ("AS", "https://as.com/matarazzo", "2026-11-28T23:00:00", "🗣️ ألافيس | «...»", "2026-11-28T23:05:00"),
        ("AS", "https://as.com/valverde", "2026-11-28T22:20:00", "💬 بعد المباراة | فالفيردي: «...»", "2026-11-28T22:25:00"),
        # autre média (flux ordinaire) : l'entraîneur adverse compte, même mal étiqueté ; Mourinho qui nomme Alavés, non
        ("Foot Mercato", "https://www.footmercato.net/a1-coudet", "2026-11-28T23:20:00", "🎙️ مؤتمر كوديت | «...»", "2026-11-28T23:25:00"),
        ("Foot Mercato", "https://www.footmercato.net/a2-mourinho", "2026-11-28T23:30:00", "🗣️ مورينيو | «...»", "2026-11-28T23:35:00")], 1):
    c10.execute("INSERT INTO articles VALUES (?, ?, ?, ?, ?, ?)", (i, journal, lien, date, "Coudet (Alavés) : ..." if "footmercato" in lien else None,
                                                                   "victoire contre Alavés" if "footmercato" in lien else None))
    c10.execute("INSERT INTO posts VALUES (?, ?, 'immédiat', ?, '1', ?)", (i, tweet, date, envoye))
_m = [{"match": "Real Madrid vs Alavés", "debut": "2026-11-28T20:00:00", "heure_fixee": True},
      {"match": "Real Sociedad vs Real Madrid", "debut": "2026-12-02T18:00:00", "heure_fixee": True}]
_sessions = [{"journal": "Marca", "debut": "2026-11-28T22:10:00", "tweets": ["a", "b"], "fini": True}]
_direct = {"2026-11-28T20:00:00": {"cles": ["début", "but:1", "but:2", "rouge:3", "var:4", "changement:5+6", "fin"], "fin_a": "2026-11-28T21:55:37"}}
_suivi = {"Real Madrid vs Alavés | 2026-11-28": {"fait": True, "essais": 1, "resultat": "4 tweets ici",
          "joueurs": {"fait": True, "essais": 1, "resultat": "5 tweets joueurs là"}}}
_c = s.carte_match(c10, datetime(2026, 11, 29, 1, 0), _sessions, _direct, _suivi, _m)
_etat = {x["nom"]: (x["etat"], x["detail"]) for p in ("avant", "pendant", "apres") for x in _c[p]}
assert _c["match"] == "Real Madrid vs Alavés" and _c["quand"] == "samedi 28/11 à 21:00", _c
assert _etat["Liste des convoqués"][0] == "ok" and "Visuel du club (convoqués)" not in _etat
assert _etat["Compositions probables"] == ("sans", "aucune") and _etat["Conférence d'avant-match"][0] == "sans"
assert _etat["Direct du match"] == ("ok", "7 tweets : 2 buts, 1 carton rouge, 1 décision VAR, 2 changements"), _etat["Direct du match"]
assert _etat["Fin du match"] == ("ok", "à 22:55")
assert _etat["Conférence d'après-match"] == ("ok", "2 déclarations (Marca), direct à 23:10")
assert _etat["Récapitulatif d'après-match"] == ("ok", "Marca, publié à 23:40, 44 min après la fin du match"), _etat["Récapitulatif d'après-match"]
assert _etat["Déclarations des joueurs"] == ("ok", "1 tweet") and _etat["Déclarations de l'adversaire"] == ("ok", "3 tweets")
assert _etat["Analyse"] == ("ok", "4 tweets ici") and _etat["Tweets joueurs"] == ("ok", "5 tweets joueurs là"), "le résultat noté par l'étape, tel quel"
# rien d'envoyé avant le match : « aucune trouvée », ou celles que la rédaction a écartées, avec la raison (13 déc.)
_adv = lambda: s.etape_adversaire(c10, _m[0], datetime(2026, 11, 26, 20), datetime(2026, 11, 28, 20))["detail"]  # noqa: E731
assert _adv() == "aucune trouvée", _adv()
c10.execute("INSERT INTO decisions VALUES ('r', 'toujours publiée · déclaration de l''adversaire (Alavés) · écarté à la rédaction : ancien joueur', '2026-11-28T10:00:00')")
assert _adv() == "aucune publiée, 1 écartée à la rédaction (ancien joueur)", _adv()
# ratés : une action, et un bouton de commande (issue préremplie) pour ce qui se relance
_par_nom = lambda c: {x["nom"]: x for p in ("avant", "pendant", "apres") for x in c[p]}  # noqa: E731
_x = _par_nom(s.carte_match(c10, datetime(2026, 11, 28, 23, 0), [], _direct, {}, _m))["Conférence d'après-match"]
assert _x["etat"] == "rate" and _x["bouton"][0] == "Lancer le direct de conférence", _x
assert "title=Relancer%20%3A%20conf%C3%A9rence" in _x["bouton"][1] and "heure%3A%202026-11-28T22%3A10%3A37" in _x["bouton"][1], _x["bouton"][1]
_x = _par_nom(s.carte_match(c10, datetime(2026, 11, 29, 1, 0), [], _direct, {}, _m))["Conférence d'après-match"]
assert _x["etat"] == "rate" and not _x["bouton"] and _x["action"].startswith("Trop tard"), "plus de 3 h après la fin"
_x = _par_nom(s.carte_match(c10, datetime(2026, 11, 28, 20, 40), [], {}, {}, _m))["Direct du match"]
assert _x["etat"] == "rate" and "Relancer%20%3A%20match" in _x["bouton"][1] and "debut%3A%202026-11-28T20%3A00%3A00" in _x["bouton"][1]
_x = _par_nom(s.carte_match(c10, datetime(2026, 11, 28, 22, 15), [], _direct, {}, _m))["Analyse"]
assert _x["bouton"][0] == "Ouvrir le fil du match" and "écrite vers 02:00" in _x["detail"] and "Observations%20%3A%20Real%20Madrid%20vs%20Alav%C3%A9s%20%7C%202026-11-28" in _x["bouton"][1]
_x = _par_nom(s.carte_match(c10, datetime(2026, 11, 29, 1, 0), [], _direct,
                            {"Real Madrid vs Alavés | 2026-11-28": {"fait": False, "essais": 3, "resultat": "! délai"}}, _m))["Analyse"]
assert _x["etat"] == "rate" and _x["bouton"][0] == "Relancer" and "match%3A%20Real%20Madrid" in _x["bouton"][1]
assert 'class="bouton"' in s.match_html(s.carte_match(c10, datetime(2026, 11, 28, 23, 0), [], _direct, {}, _m), [])
# seuils : direct du match muet raté 10 min après le coup d'envoi ; conférence non lancée ratée 30 min après la fin
assert _par_nom(s.carte_match(c10, datetime(2026, 11, 28, 20, 5), [], {}, {}, _m))["Direct du match"]["etat"] == "avenir"
assert _par_nom(s.carte_match(c10, datetime(2026, 11, 28, 22, 20), [], _direct, {}, _m))["Conférence d'après-match"]["etat"] == "avenir"
assert _par_nom(s.carte_match(c10, datetime(2026, 11, 28, 22, 27), [], _direct, {}, _m))["Conférence d'après-match"]["etat"] == "rate"
# prolongation, tirs au but : fin pas encore vue 2 h 40 après le coup d'envoi, la conférence n'est pas ratée ; à 3 h 15, le suivi est en panne
_en_cours = {"2026-11-28T20:00:00": {"cles": ["début", "but:1", "mi-temps"], "fini": False}}
assert [_par_nom(s.carte_match(c10, datetime(2026, 11, 28, *_h), [], _en_cours, {}, _m))["Conférence d'après-match"]["etat"]
        for _h in ((22, 40), (23, 15))] == ["avenir", "rate"]

# 13. alertes des ratés du jour de match (alertes_match.py) : une issue par raté rattrapable, une seule fois, fermée une fois rattrapé
import alertes_match as am
_carte = s.carte_match(c10, datetime(2026, 11, 28, 22, 40), [], _direct, {}, _m)  # 28 nov. : conférence pas lancée
_al = am.rates(_carte, "proprio")
assert len(_al) == 1 and _al[0][0] == "Raté : Conférence d'après-match — Real Madrid vs Alavés (samedi 28/11 à 21:00)", _al
assert _al[0][1].startswith("@proprio **Conférence d'après-match**") and "Relancer%20%3A%20conf%C3%A9rence" in _al[0][1]
assert am.rates(s.carte_match(c10, datetime(2026, 11, 29, 1, 0), _sessions, _direct, _suivi, _m)) == [], "tout va bien : aucune alerte"
# tweets joueurs refusés par GitHub : alerte avec la raison et le bouton (1er janv. : l'étape se disait faite)
_refus = {"Real Madrid vs Alavés | 2026-11-28": {"fait": False, "essais": 0, "joueurs": {"fait": False, "essais": 1, "resultat": "! HTTP 502"}}}
_al = am.rates(s.carte_match(c10, datetime(2026, 11, 28, 22, 40), _sessions, _direct, _refus, _m))
assert len(_al) == 1 and "Tweets joueurs" in _al[0][0] and "HTTP 502" in _al[0][1] and "Relancer%20%3A%20analyse" in _al[0][1], _al
_run = am.subprocess.run
am.subprocess.run = lambda cmd, **_: am.subprocess.CompletedProcess(cmd, 1, "", "HTTP 502\n")
try:
    am.gh("issue", "comment", "7", "--body", "tout le tweet")
    raise AssertionError("refus de GitHub passé sous silence")
except OSError as err:
    assert str(err) == "gh issue comment : HTTP 502", err
finally:
    am.subprocess.run = _run
# conférence d'avant-match : ratée 22 h avant le coup d'envoi sans déclaration du direct lui-même (5 déc. : seul le tweet
# hérité de Terzic, carte « ok ») ; une issue part, avec le lien des conférences du club
_herite = [{"journal": None, "debut": "2026-12-01T13:31:00", "tweets": ["🎙️ x"], "herites": 1, "fini": True}]
_av = lambda utc, sess: next(x for x in s.carte_match(c10, utc, sess, {}, {}, _m)["avant"] if x["nom"] == "Conférence d'avant-match")
assert _av(datetime(2026, 12, 1, 10, 0), [])["etat"] == "avenir", "32 h avant : encore à venir"
_x = _av(datetime(2026, 12, 1, 21, 0), _herite)
assert _x["etat"] == "rate" and _x.get("alerte") and _x["lien"][1].endswith("ruedas-de-prensa"), _x
_al = am.rates(s.carte_match(c10, datetime(2026, 12, 1, 21, 0), _herite, {}, {}, _m))
assert any("Conférence d'avant-match" in t and "ruedas-de-prensa" in corps for t, corps in _al), _al
assert _av(datetime(2026, 12, 1, 21, 0), [dict(_herite[0], tweets=["🎙️ x", "🎙️ y"])])["etat"] == "ok", "une déclaration du direct"
_ouv, _fer = [], []
o, f = am.synchroniser(_al, [], lambda t, c: _ouv.append(t), lambda n: _fer.append(n))
assert o == [_al[0][0]] and _ouv == [_al[0][0]] and not f
o, f = am.synchroniser(_al, [(7, _al[0][0], "CLOSED")], lambda t, c: _ouv.append(t), lambda n: _fer.append(n))
assert not o and len(_ouv) == 1, "déjà ouverte une fois (même fermée) : jamais deux fois"
o, f = am.synchroniser([], [(7, _al[0][0], "OPEN"), (8, "Alerte : envoi en échec", "OPEN")], lambda t, c: _ouv.append(t), lambda n: _fer.append(n))
assert _fer == [7] and f == [_al[0][0]], "rattrapée : fermée ; les autres issues ne sont pas touchées"
# avant le match suivant : tout est « à venir »
_c = s.carte_match(c10, datetime(2026, 12, 1, 12, 0), [], {}, {}, _m)
assert _c["match"] == "Real Sociedad vs Real Madrid" and all(x["etat"] in ("avenir", "sans") for p in ("avant", "pendant", "apres") for x in _c[p])
# conférence d'après-match jamais lancée (28 nov., avant la correction) : ratée
_c = s.carte_match(c10, datetime(2026, 11, 29, 1, 0), [], _direct, _suivi, _m)
assert [x["etat"] for x in _c["apres"] if x["nom"] == "Conférence d'après-match"] == ["rate"]
# agenda : direct, coup d'envoi, conférences, analyse, revue du lundi, quota
_ag = [q for _, q in s.agenda(datetime(2026, 12, 1, 12, 0), _m)]
assert "Direct du match lancé" not in _ag and "Coup d'envoi et direct : Real Sociedad vs Real Madrid" in _ag, _ag
assert "Tweets joueurs (postés dans le fil du match, à publier dans l'ordre)" in _ag, _ag
assert "Quota Typefully remis à zéro" not in _ag and len(s.agenda(datetime(2026, 11, 29, 6, 0), [])) == 2, "revue du lundi et quota"
_html = s.match_html(s.carte_match(c10, datetime(2026, 11, 29, 1, 0), _sessions, _direct, _suivi, _m),
                     s.agenda(datetime(2026, 12, 1, 12, 0), _m))
assert 'id="match"' in _html and 'id="agenda"' in _html and "Real Sociedad vs Real Madrid" in _html

# 11. coûts : tuile Bright Data (compteur officiel) et appels à Claude (compteur du projet, écrit à la fin du programme)
import commun
_t = s.tuile_bright_data((12, 600, 5000), datetime(2026, 11, 15, 12, 0))
assert _t["valeur"] == "600/5000" and "aujourd'hui : 12" in _t["comparaison"] and "~1200 en fin de mois (24 %)" in _t["comparaison"] and "$" not in _t["comparaison"], _t
assert s.tuile_bright_data((0, 4200, 5000), datetime(2026, 11, 28, 12, 0))["repere"] == "surveiller"
assert s.tuile_bright_data(None, datetime(2026, 11, 28))["valeur"] == "donnée indisponible"
with tempfile.TemporaryDirectory() as tmp:
    base = Path(tmp) / "a.db"
    sqlite3.connect(base).close()
    commun.APPELS.clear()
    commun.APPELS.update({("2026-11-29T09", "sonnet"): [3, 30000, 900], ("2026-11-28T09", "sonnet"): [2, 1000, 10]})
    commun.enregistrer_appels(base)
    commun.APPELS[("2026-11-29T09", "sonnet")] = [1, 5000, 100]  # passage suivant, même heure : additionné
    commun.enregistrer_appels(base)
    assert not commun.APPELS
    c11 = sqlite3.connect(base)
    assert c11.execute("SELECT appels, entree FROM appels_claude WHERE heure = '2026-11-29T09'").fetchone() == (4, 35000)
    _t = s.tuile_claude(c11, datetime(2026, 11, 29, 10, 0), datetime(2026, 11, 28, 23, 0))
    assert _t["valeur"] == "4" and "hier à la même heure : 2" in _t["comparaison"] and "35 k tokens lus" in _t["comparaison"], _t
    c11.close()
assert s.tuile_claude(sqlite3.connect(":memory:"), datetime(2026, 11, 29, 10, 0), datetime(2026, 11, 28, 23, 0))["valeur"] == "0"
# quota Claude : nuit à Montréal (6-9 h UTC en décembre) = projet seul : +6 % pour 1,20 $, soit 5 % par $ ;
# dans la fenêtre en cours, le projet a dépensé 2 $ (~10 %) sur 40 % utilisés par tout le compte
with tempfile.TemporaryDirectory() as tmp:
    base = Path(tmp) / "a.db"
    sqlite3.connect(base).close()
    fin5, fin7 = int(datetime(2026, 12, 12, 17, tzinfo=timezone.utc).timestamp()), int(datetime(2026, 12, 15, tzinfo=timezone.utc).timestamp())
    nuit5 = int(datetime(2026, 12, 12, 10, tzinfo=timezone.utc).timestamp())
    commun.QUOTA[:] = [("2026-12-12T06:00:00", 0.02, nuit5, 0.10, fin7, 0.4), ("2026-12-12T07:00:00", 0.04, nuit5, 0.10, fin7, 0.4),
                       ("2026-12-12T08:00:00", 0.08, nuit5, 0.10, fin7, 0.4), ("2026-12-12T09:00:00", 0.08, nuit5, 0.11, fin7, 0),
                       ("2026-12-12T13:00:00", 0.30, fin5, 0.15, fin7, 1.5), ("2026-12-12T14:00:00", 0.40, fin5, 0.18, fin7, 0.5)]
    _maintenant, commun.maintenant = commun.maintenant, lambda: datetime(2026, 12, 12, 14, 30)  # la purge à 14 jours suit l'horloge
    commun.enregistrer_appels(base)
    commun.maintenant = _maintenant
    assert not commun.QUOTA
    c12 = sqlite3.connect(base)
    _t = s.tuile_quota_claude(c12, datetime(2026, 12, 12, 14, 30))
    assert _t["valeur"] == "40 % sur 5 h" and "dont le projet : ~10 %" in _t["comparaison"] and "semaine : 18 %" in _t["comparaison"], _t
    assert _t["repere"] == "normal"
    assert s.tuile_quota_claude(c12, datetime(2026, 12, 12, 17, 5))["valeur"] == "0 % sur 5 h", "fenêtre remise à zéro"
    c12.close()
assert s.tuile_quota_claude(sqlite3.connect(":memory:"), datetime(2026, 12, 12))["valeur"] == "donnée indisponible"
# téléphone : sections secondaires repliables (dépliées sur ordinateur), lien d'aide qui déplie sa section
assert html.count('<details class="replie"') == 5 and "details.replie" in s.JS
assert "matchMedia('(max-width:640px)')" in s.JS
# trois zones, badge des alertes ; toute ancre mène quelque part ; rechargement par script (position gardée), meta refresh sans script seulement
assert re.findall('<section class="zone" id="([^"]+)">', html) == [z for z, *_ in s.ZONES] == ["maintenant", "chiffres", "systeme"]
_ids = re.findall(r' id="([^"]+)"', html)
assert len(_ids) == len(set(_ids)), [i for i in _ids if _ids.count(i) > 1]
assert not (_perdues := set(re.findall(r'href="#([^"]+)"', html)) - set(_ids)), _perdues
assert html.count("http-equiv") == 1 and '<noscript><meta http-equiv="refresh"' in html

# 12. contenu publié par type, écarté par motif, sélection en observation (7 jours)
assert s.type_tweet("🗞️ مقال مترجم | x") in s.OPINIONS and s.type_tweet("🗞️ مقالات مترجمة | x") in s.OPINIONS
assert s.type_tweet("🧠 قراءة | x") == "Lecture (opinion)" and s.type_tweet("🗣️ بيلينغهام | «...»") == "Déclaration"
assert s.type_tweet("💬 بعد المباراة | فالفيردي: «...»") == "Après-match (joueurs)" and s.type_tweet("🎙️ مؤتمر كورتوا | «»") == "Conférence"
assert s.type_tweet("📋 التشكيلة الرسمية أمام ريال سوسيداد\n\nن") == "Composition officielle"
assert s.type_tweet("📋 التشكلة الرسمية أمام ألافيس") == "Composition officielle" and s.type_tweet("🎙️ موتمر كورتوا | x") == "Conférence" and s.type_tweet("💬 بعد المبارة | x") == "Après-match (joueurs)"  # étiquette mal écrite
assert s.type_tweet("التشكيلة المتوقعة لريال مدريد") == "Composition probable" and s.type_tweet("🆕 جديد | x") == "🆕 جديد"
assert s.motif_court("bloqué : doublon du thread de l'article 813") == "doublon du thread"
assert s.motif_court("bloqué : quota Typefully") == "quota Typefully"
c12 = sqlite3.connect(":memory:")
c12.execute("CREATE TABLE posts (article_id INTEGER, tweet TEXT, statut TEXT, date TEXT, typefully TEXT, envoye TEXT)")
c12.execute("CREATE TABLE decisions (date TEXT, phase TEXT, decision TEXT)")
_now = datetime(2026, 11, 29, 12, 0)
for i, (tw, st) in enumerate([("🧠 قراءة | a", "file"), ("🔥 نقاش | b", "file"), ("📰 خبر | c", "immédiat"),
                              ("📰 خبر | d", "bloqué : doublon du tweet de l'article 4"), ("📰 خبر | e", "bloqué : doublon du tweet de l'article 9")]):
    c12.execute("INSERT INTO posts VALUES (?, ?, ?, '2026-11-28T10:00:00', ?, '2026-11-28T10:05:00')",
                (i, tw, st, "sans" if st.startswith("bloqué") else "1"))
c12.executemany("INSERT INTO decisions VALUES ('2026-11-28T10:00:00', 'POST_MATCH_24H', ?)", [("PUBLISH",), ("IGNORE",), ("IGNORE",)])
c12.execute("CREATE TABLE unes (jour TEXT, journal TEXT, titres TEXT, x TEXT, facebook TEXT)")
c12.executemany("INSERT INTO unes VALUES (?, ?, '[]', ?, NULL)", [("2026-11-28", "marca", "31"), ("2026-11-28", "as", "sans"),
                                                                   ("2026-11-27", "marca", "29"), ("2026-11-10", "as", "12")])
c12.execute("CREATE TABLE resumes (jour TEXT, typefully TEXT)")
c12.executemany("INSERT INTO resumes VALUES (?, ?)", [("2026-11-28", "40"), ("2026-11-27", "vide")])
_ct = s.contenu(c12, _now, {"2026-11-28T20:00:00": {"cles": ["début", "but:1", "fin"]}}, [{"debut": "2026-11-28T22:10:00", "tweets": ["x"]}])
assert _ct["total"] == 3 and _ct["opinions"] == 2 and ("Direct du match", 3) in _ct["types"] and ("Conférence en direct", 1) in _ct["types"], _ct
assert _ct["ecartes"] == [("doublon du tweet", 2)] and _ct["decisions"] == {"POST_MATCH_24H": {"PUBLISH": 1, "IGNORE": 2}}
assert ("Unes de Marca et AS", 2) in _ct["types"] and ("Résumé du jour", 1) in _ct["types"], "sans le Real, vide ou trop vieux : pas compté"
_h = s.contenu_html(_ct)
assert 'id="contenu"' in _h and "3 tweets publiés en 7 jours, dont 2 opinions (67 %)" in _h and "<th>POST_MATCH_24H</th><td>1</td><td>0</td><td>2</td>" in _h
assert "les unes et le résumé du jour" in _h
assert "active pour les opinions, en observation pour les infos" in _h

# 13. opinions écartées par la sélection (48 h) : dernière décision par lien, opinions gardées par le tri seulement
c13 = sqlite3.connect(":memory:")
c13.execute("CREATE TABLE decisions (id INTEGER PRIMARY KEY, date TEXT, lien TEXT, journal TEXT, titre TEXT, type TEXT, decision TEXT, motif TEXT, actuel TEXT)")
c13.executemany("INSERT INTO decisions (date, lien, journal, titre, type, decision, motif, actuel) VALUES (?,?,?,?,?,?,?,?)", [
    ("2026-12-02T10:00:00", "u1", "AS", "Opinion faible", "opinion", "IGNORE", "opinion peu originale (originalité 1, intérêt 2)", "garde"),
    ("2026-12-02T10:00:00", "u2", "Marca", "Reportée", "opinion", "IGNORE", "attend la fin du match", "garde"),
    ("2026-12-02T12:00:00", "u2", "Marca", "Reportée", "opinion", "PUBLISH", "opinion originale", "garde"),  # retriée puis publiée
    ("2026-12-02T10:00:00", "u3", "AS", "Info", "info", "IGNORE", "déjà publiée", "garde"),
    ("2026-12-02T10:00:00", "u4", "AS", "Écartée par le tri", "opinion", "IGNORE", "écarté par le tri", "ecarte"),
    ("2026-11-29T10:00:00", "u5", "AS", "Trop vieille", "opinion", "IGNORE", "x", "garde")])
_oe = s.opinions_ecartees(c13, "2026-11-30T12:00:00")
assert [o["lien"] for o in _oe] == ["u1"], _oe
_h13 = s.ecartees_html(_oe)
assert 'id="ecartees"' in _h13 and 'href="u1"' in _h13 and "originalité 1, intérêt 2" in _h13 and "Voir 1 opinion écartée" in _h13 and "refusées par la sélection 1" in _h13
assert "Aucune opinion écartée" in s.ecartees_html([])
import sqlite3 as _sq
_cp = _sq.connect(":memory:")
_cp.execute("CREATE TABLE articles (id INTEGER PRIMARY KEY, journal TEXT, titre TEXT, titre_original TEXT, lien TEXT)")
_cp.execute("CREATE TABLE posts (article_id INTEGER PRIMARY KEY, tweet TEXT, statut TEXT, date TEXT, typefully TEXT, envoye TEXT)")
_cp.executemany("INSERT INTO articles VALUES (?,?,?,?,?)", [(1, "AS", "رأي", "Opinión", "p1"), (2, "AS", "خبر", "Noticia", "p2"),
                                                              (3, "AS", "قديم", "Vieja", "p3")])
_cp.executemany("INSERT INTO posts VALUES (?,?,?,?,?,?)", [(1, "🧠 قراءة | نص", "ok", "", "t1", "2026-12-02T11:00:00"),
                                                            (2, "📰 خبر | نص", "ok", "", "t2", "2026-12-02T11:00:00"),
                                                            (3, "🧠 قراءة | نص", "ok", "", "t3", "2026-11-29T11:00:00")])
_op = s.opinions_publiees(_cp, "2026-11-30T12:00:00")
assert [o["lien"] for o in _op] == ["p1"] and _op[0]["titre"] == "Opinión", _op
_h = s.ecartees_html(_oe, _op)
assert "<b>1</b> publiées" in _h and 'href="p1"' in _h and "🧠" in _h and "Aucune opinion publiée" in s.ecartees_html(_oe), _h
assert "plafond <b>2/6 en 24 h (semaine)</b>" in s.ecartees_html(_oe, _op, "2/6 en 24 h (semaine)")

from datetime import datetime as _dt
from commun import heure_montreal as _hm
assert _hm(_dt(2026, 12, 1, 4, 59)) == _dt(2026, 11, 30, 23, 59) and _hm(_dt(2026, 7, 1, 4)) == _dt(2026, 7, 1, 0), "UTC-5 l'hiver, UTC-4 l'été"
assert _hm(_dt(2026, 3, 8, 6, 59)).hour == 1 and _hm(_dt(2026, 3, 8, 7)).hour == 3 and _hm(_dt(2026, 11, 1, 6)).hour == 1, "changements d'heure"
print("test_statut : OK")

# plan des opinions (3 déc.) : choisies du jour, salle d'attente, nouveaux formats comptés comme opinions
con = sqlite3.connect(":memory:")
con.execute("CREATE TABLE creneaux (cle TEXT PRIMARY KEY, date TEXT, phase TEXT, cible INTEGER, autres INTEGER, budget INTEGER, attente INTEGER, choisis INTEGER)")
con.executemany("INSERT INTO creneaux (cle, choisis) VALUES (?, ?)", [("2026-11-23 06h (3 h)", 1), ("2026-11-23 09h (3 h)", 2), ("2026-11-22 18h (3 h)", 1)])
con.execute("CREATE TABLE attente_opinions (lien TEXT PRIMARY KEY, date TEXT, item TEXT)")
con.executemany("INSERT INTO attente_opinions VALUES (?, ?, '{}')", [("a", s.iso(UTC - timedelta(hours=1))), ("b", s.iso(UTC - timedelta(hours=30)))])
plan = s.plan_opinions(con, UTC, s.heure_madrid(UTC))
assert plan["id"] == "plan" and "3 opinions choisies" in str(plan) and "1 opinion choisie" in str(plan) and "1 en attente" in str(plan), plan
_pl = s.CONFIG["plafond_opinions"]  # plafonds de config.json (relevés le 7 déc.)
assert f"{_pl['WEEK_MODE']} en semaine · {_pl['POST_MATCH_24H']} après un match · {_pl['PRE_MATCH_24H']} avant" in str(plan) and plan["plafond"], plan
assert s.type_tweet("📊 تقييمات اللاعبين | ريال مدريد") in s.OPINIONS and s.type_tweet("🗞️ الصحافة | مبابي") in s.OPINIONS and s.type_tweet("🗞️ ماذا تقول الصحافة؟ | غولر") in s.OPINIONS and s.type_tweet("🗞️ آراء الصحافة | غولر") in s.OPINIONS
print("test_statut plan : OK")

# opinions perdues (choisies, jamais rédigées) et expirées : carte des écartées, tuile et alerte
c = sqlite3.connect(":memory:")
c.execute("CREATE TABLE creneaux (cle TEXT PRIMARY KEY, date TEXT, phase TEXT, cible INTEGER, autres INTEGER, budget INTEGER, attente INTEGER, choisis INTEGER)")
c.execute("CREATE TABLE plan_opinions (id INTEGER PRIMARY KEY, lien TEXT, creneau TEXT, etat TEXT, score INTEGER, titre TEXT)")
c.execute("CREATE TABLE articles (id INTEGER PRIMARY KEY, lien TEXT)")
c.execute("CREATE TABLE attente_opinions (lien TEXT PRIMARY KEY, date TEXT, item TEXT)")  # créée avec plan_opinions (selection.connexion_plan)
c.execute("CREATE TABLE decisions (id INTEGER PRIMARY KEY, date TEXT, lien TEXT, journal TEXT, titre TEXT, type TEXT, decision TEXT, motif TEXT, actuel TEXT)")
_U = datetime(2026, 12, 5, 12, 0)
c.executemany("INSERT INTO creneaux (cle, date, choisis) VALUES (?, ?, ?)", [
    ("2026-12-05 09h (3 h)", "2026-12-05T08:00:00", 2),   # p1 rédigée, p2 fusionnée : rien de perdu
    ("2026-12-05 12h (3 h)", "2026-12-05T10:55:00", 1),   # p3 jamais rédigée : perdue
    ("2026-12-05 13h (3 h)", "2026-12-05T11:50:00", 1),   # trop récente : le passage rédige peut-être encore
    ("2026-12-03 09h (3 h)", "2026-12-03T08:00:00", 1)])  # avant l'activation du plan : ignorée
c.executemany("INSERT INTO plan_opinions (lien, creneau, etat, score, titre) VALUES (?,?,?,?,?)", [
    ("p1", "2026-12-05 09h (3 h)", "groupe", 7, "Notes AS"), ("p2", "2026-12-05 09h (3 h)", "groupe", 6, "Notes Marca"),
    ("p3", "2026-12-05 12h (3 h)", "choisie", 8, "Perdue"), ("p4", "2026-12-05 13h (3 h)", "choisie", 8, "En cours"),
    ("p5", "2026-12-03 09h (3 h)", "choisie", 8, "Observation"), ("p6", "2026-12-05 09h (3 h)", "expirée", 4, "Trop vieille")])
c.execute("INSERT INTO articles (lien) VALUES ('p1')")
c.execute("INSERT INTO decisions (date, lien, journal, titre, type, decision, motif, actuel) VALUES ('2026-12-05T02:00:00', 'p3', 'AS', 'Perdue', 'opinion', 'PUBLISH', 'x', 'garde')")
_p = s.opinions_perdues(c, _U)
assert [o["lien"] for o in _p] == ["p3"] and _p[0]["journal"] == "AS" and "heure fixe 12h" in _p[0]["motif"], _p
_oe = s.opinions_ecartees(c, s.iso(_U - timedelta(hours=48)), _p)
assert [o["lien"] for o in _oe] == ["p3", "p6"] and "expirée en salle d'attente (note 4/10)" == _oe[1]["motif"], _oe
_t = s.plan_opinions(c, _U, s.heure_madrid(_U), _p)
assert _t["etat"] == "attente" and "1 opinion choisie(s) jamais rédigée(s)" in str(_t), _t
print("test_statut perdues : OK")

# opinion choisie puis rejetée par une rédaction lisible : notée, plus comptée comme perdue
import selection as _sel
_sel.noter_rejetees(c, ["p3", "p1"])  # p1 a un article : rien à noter
assert s.opinions_perdues(c, _U) == [], s.opinions_perdues(c, _U)
_oe = s.opinions_ecartees(c, s.iso(_U - timedelta(hours=48)))
assert [(o["lien"], o["motif"][:20]) for o in _oe] == [("p3", "choisie, rejetée ou "), ("p6", "expirée en salle d'a")], _oe
print("test_statut rejetées : OK")

# opinion choisie revenue en attente (page refusée) : réessayée, pas perdue
c.execute("DELETE FROM plan_opinions WHERE etat = 'rejetée'")
c.execute("INSERT INTO attente_opinions VALUES ('p3', '2026-12-05T11:00:00', '{}')")
assert s.opinions_perdues(c, _U) == [], s.opinions_perdues(c, _U)
print("test_statut page refusée : OK")

# carte Peña : compteur, signature, prochain rendez-vous, aperçu (lecture seule, événement non confirmé invisible)
_cp = sqlite3.connect(":memory:")
_cp.execute("CREATE TABLE pena_signature (jour TEXT PRIMARY KEY, post TEXT)")
_cp.execute("INSERT INTO pena_signature VALUES ('2026-12-24', '111_222')")
_utc_pena = datetime(2026, 12, 25, 20, 0)  # 15 h à Montréal
_match_pena = [{"match": "Real Madrid vs Séville", "debut": "2026-12-27T20:00:00", "heure_fixee": True}]
_compteur = {"fondateurs": 9, "premium": "9/10", "objectif": 50}
_ev_lask = [{"adversaire": "LASK", "date": "2027-01-19", "type": "en_ligne"}]
_pena = s.pena_regie(_cp, _utc_pena, _match_pena, _ev_lask, _compteur)
assert _pena["etat"] == "attente" and "9 fondateurs engagés, 9/10 Premium, objectif 50 membres" == _pena["compteur"], _pena
assert "LASK, le 19/01/2027 (dans 25 jours) : en ligne, dans le groupe." == _pena["rendez_vous"], _pena
assert "9 fondateurs engagés" in _pena["apercu"] and "Conca" not in _pena["apercu"], _pena["apercu"]
_html_pena = s.pena_html(_pena)
assert "Objectif 2027" in _html_pena and "24/12" in _html_pena and "Aperçu de la prochaine signature" in _html_pena, _html_pena
_cp.execute("INSERT INTO pena_signature VALUES ('2026-12-25', '333_444')")
_pena = s.pena_regie(_cp, _utc_pena, _match_pena, _ev_lask, _compteur)
assert _pena["etat"] == "partie" and _pena["lien"] == "https://www.facebook.com/333_444" and not _pena["apercu"], _pena
_pena = s.pena_regie(sqlite3.connect(":memory:"), _utc_pena, [], [], _compteur)  # table absente, aucun événement
assert _pena["etat"] == "aucune" and _pena["historique"] == [] and "Aucun événement" in _pena["rendez_vous"], _pena
_ev_confirme = [{"adversaire": "Betis", "date": "2026-12-20", "type": "confirme", "lieu": "Passé"},
                {"adversaire": "Betis", "date": "2027-01-24", "type": "confirme", "lieu": "Café Conca d'Oro"}]
_pena = s.pena_regie(_cp, _utc_pena, [], _ev_confirme, _compteur)
assert "Betis, le 24/01/2027 (dans 30 jours) : au Café Conca d'Oro." == _pena["rendez_vous"], _pena
_ev_meme_jour = [dict(_ev_lask[0]), {**_ev_lask[0], "adversaire": "Betis"}]  # même date : le premier du fichier, sans planter
_pena = s.pena_regie(_cp, _utc_pena, [], _ev_meme_jour, _compteur)
assert _pena["rendez_vous"].startswith("LASK, le 19/01/2027"), _pena
print("test_statut peña : OK")

# carte Bilan : relue dans l'issue du lundi (formats réels des bilans de décembre 2026), tendance 4 bilans
_corps_bilan = """## Tableau de bord Facebook

Semaine du 14/12 au 21/12 (heure UTC), comparée à la semaine d'avant.

| Indicateur | Semaine | Semaine d'avant | Évolution |
|---|---|---|---|
| Abonnés | 1 234 | | |
| Publications | 90 | 80 | +12% |
| Vues de la Page | 12 345 | 10 000 | +23% |
| Interactions des lecteurs | 456 | 500 | -9% |

Vues médianes par post : 87. Interactions médianes par post : 3.

**Les 3 posts les plus vus**
- 999 vues, 40 interactions : [Le post Facebook](https://www.facebook.com/123)

## Bilan X (API, sans export manuel)

300 posts lus dans Buffer (métriques rafraîchies une fois par jour).

| Indicateur | Semaine | Semaine d'avant | Évolution |
|---|---|---|---|
| Publications | 210 | 200 | +5% |
| Vues | 98 765 | 90 000 | +10% |
| Interactions | 1 111 | 1 000 | +11% |

Vues médianes par post (semaine) : 210. Interactions médianes : 2.

| Section | Posts | Vues (médiane) | Interactions (médiane) |
|---|---|---|---|
| actus | 200 | 33 | 0 |

| Journal source | Posts | Vues (médiane) | Interactions (médiane) |
|---|---|---|---|
| Defensa Central | 173 | 41.5 | 0 |

| Source à type égal | Posts | Écart de vues |
|---|---|---|
| Trivela | 10 | +120 % |
| AS | 64 | -3 % |
| La Galerna | 19 | -45 % |

| Heure de Madrid | Posts | Vues (médiane) | Interactions (médiane) |
|---|---|---|---|
| soir (18-24 h) | 166 | 38.5 | 0 |

**Les 5 posts les plus vus (28 jours)**
- 5 000 vues, 90 interactions (Nouvelle) : [Le tweet](https://x.com/i/status/42)
"""
_rapport = lambda n, date, corps: {"number": n, "html_url": f"https://github.com/x/y/issues/{n}",  # noqa: E731
                                   "created_at": date, "body": corps}
_bilan = s.bilan_regie([_rapport(12, "2026-12-28T06:00:00Z", _corps_bilan),
                        _rapport(11, "2026-12-21T06:00:00Z", _corps_bilan.replace("98 765", "80 000").replace("12 345", "9 000"))])
assert _bilan["x"]["lignes"][1] == ("Vues", "98 765", "90 000", "+10%"), _bilan
assert _bilan["facebook"]["abonnes"] == "1 234", _bilan  # ligne du tableau, avant 2027
assert _bilan["facebook"]["medianes"] == ("87", "3") and _bilan["x"]["top"][1] == "https://x.com/i/status/42", _bilan
assert _bilan["tendance"] == [("21/12", 80000, 9000), ("28/12", 98765, 12345)], _bilan["tendance"]
_html_bilan = s.bilan_html(_bilan)
assert "Bilan de la semaine" in _html_bilan and "98 765" in _html_bilan and "Vues X, 4 derniers bilans" in _html_bilan, _html_bilan
assert "Le post Facebook" in _html_bilan and "issue n° 12" in _html_bilan, _html_bilan
# volet absent d'un bilan : comblé par la « semaine d'avant » du suivant, sauf si un lundi manque entre les deux
_sans = _corps_bilan.split("## Bilan X")[0]
_comble = lambda jour: s.bilan_regie([_rapport(12, "2026-12-28T06:00:00Z", _corps_bilan), _rapport(11, f"2026-12-{jour}T06:00:00Z", _sans)])  # noqa: E731
assert _comble("21")["tendance"][0] == ("21/12", 90000, 12345) and "Vues X, 4 derniers bilans" in s.bilan_html(_comble("21")), _comble("21")
assert _comble("14")["tendance"][0] == ("14/12", None, 12345), _comble("14")
# de bout en bout : le tableau commun écrit par performance.py pour les deux réseaux est relu tel quel par la régie
import performance  # noqa: E402
_posts = [{"vues": 1500, "interactions": 3}] * 2
_semaine = "\n".join(performance.semaine_contre_semaine(_posts, _posts[:1], 12345, 2171))
_neuf = s.bilan_regie([_rapport(13, "2027-01-04T06:00:00Z", f"## Tableau de bord Facebook\n\n{_semaine}\n\nAbonnés : 1\u202f234.\n\n## Bilan X (API)\n\n{_semaine}\n")])
_lu = [("Publications", "2", "1", "+100%"), ("Vues", "12\u202f345", "2\u202f171", "+469%"), ("Interactions", "6", "3", "+100%")]
assert _neuf["x"]["lignes"] == _neuf["facebook"]["lignes"] == _lu and _neuf["tendance"] == [("04/01", 12345, 12345)], _neuf
assert _neuf["x"]["medianes"] == _neuf["facebook"]["medianes"] == ("1\u202f500", "3"), _neuf
assert (_neuf["x"]["abonnes"], _neuf["facebook"]["abonnes"]) == ("", "1\u202f234") and "<dt>Abonnés</dt><dd>1\u202f234</dd>" in s.bilan_html(_neuf), _neuf
# bilan d'avant l'API Buffer : pas de section X, la carte le dit sans planter ; corps vide ou absent non plus
_sans_x = s.bilan_regie([_rapport(10, "2026-12-21T06:00:00Z", _corps_bilan.split("## Bilan X")[0])])
assert _sans_x["x"]["lignes"] == [] and "premier essai" in s.bilan_html(_sans_x), _sans_x
assert s.bilan_regie([]) is None and s.bilan_html(None) == ""
_vide = s.bilan_regie([_rapport(9, "2026-12-14T06:00:00Z", None)])
assert "Donnée indisponible" in s.bilan_html(_vide), _vide
# revue relancée le même jour : un seul point, le plus récent, et toujours 4 jours distincts
_relance = s.bilan_regie([_rapport(n, f"2026-12-{j}T{h}:00:00Z", _corps_bilan.replace("12 345", str(n)))
                          for n, j, h in ((6, 28, "06"), (5, 21, "06"), (4, 15, "06"), (3, "07", "22"), (2, "07", "18"), (1, "01", "06"))])
assert [(t[0], t[2]) for t in _relance["tendance"]] == [("07/12", 3), ("15/12", 4), ("21/12", 5), ("28/12", 6)], _relance["tendance"]


# lire_github ne demande que les issues du workflow : celle d'un inconnu au même titre n'atteint jamais la régie
def _api_issues(chemin):
    if not chemin.startswith("issues?state=all"):
        return [] if chemin.startswith("issues") else {"workflow_runs": [], "workflows": []}
    lot = [("inconnu", 99)] + [("github-actions%5Bbot%5D", n) for n in (12, 11)]
    return [{**_rapport(n, f"2026-12-{n + 10}T06:00:00Z", _corps_bilan), "title": "Revue des sources du jour", "state": "open"}
            for auteur, n in lot if "creator=" not in chemin or f"creator={auteur}&" in chemin]


_api_vraie, s.api = s.api, _api_issues
try:
    *_, _sante_gh, _bilan_gh, _erreur_gh = s.lire_github(UTC)
finally:
    s.api = _api_vraie
assert _erreur_gh is None and _sante_gh["numero"] == _bilan_gh["numero"] == 12 and len(_bilan_gh["tendance"]) == 2, (_erreur_gh, _bilan_gh)
# écart de vues par source, à type égal : seul ce tableau est lu ; sans bilan, carte inchangée
assert _bilan["x"]["sources"] == {"Trivela": 120, "AS": -3, "La Galerna": -45} and _bilan["facebook"]["sources"] == {}, _bilan["x"]["sources"]
_b = sqlite3.connect(":memory:")
_b.execute("CREATE TABLE articles (id INTEGER PRIMARY KEY, date TEXT, section TEXT, journal TEXT)")
_b.executemany("INSERT INTO articles (date, section, journal) VALUES (?, 'actus', ?)", [(s.iso(UTC), j) for j in ("AS", "La Galerna", "COPE")])
for _bs, _attendu in ((_bilan, ["<em>normal</em>", "<em>−45 %</em>", "<em>–</em>", "moins de 10 tweets"]), (None, [])):
    _h = s.graphiques(s.donnees(_b, UTC + timedelta(minutes=1), [run(5)], scripts=RIEN, rangement=RIEN, quota=(300, 1000, 400, False), brouillons=set(),
                                sante=SANTE_OK, bilan_semaine=_bs)["graphes"])
    assert all(x in _h for x in _attendu) and ("<em>" in _h) == bool(_bs), _h[-1500:]
print("test_statut bilan : OK")

# carte Match : compte à rebours seulement avant un match à heure fixée, temps en cours, raté gardé ouvert sur téléphone
_m_h = [{"match": "Real Madrid vs Getafe", "debut": "2027-01-03T15:15:00", "heure_fixee": True}]
_vide_bd = sqlite3.connect(":memory:")
_carte_a = lambda utc, m=_m_h: s.carte_match(_vide_bd, utc, [], {}, {}, m)  # noqa: E731
_c = _carte_a(datetime(2027, 1, 2, 12, 0))
assert _c["temps"] == "avant" and _c["montreal"] == "10:15" and 'data-debut="2027-01-03T15:15:00Z"' in s.match_html(_c, []), _c
assert "data-debut" not in (_h := s.match_html(_carte_a(datetime(2027, 1, 2, 12, 0), [{**_m_h[0], "heure_fixee": False}]), [])) and "heure pas encore fixée" in _h
_c = _carte_a(datetime(2027, 1, 3, 16, 0))
assert _c["temps"] == "pendant" and "data-debut" not in (_h := s.match_html(_c, [])) and re.search('id="t-pendant" open data-garder', _h), _h
assert _carte_a(datetime(2027, 1, 3, 19, 0))["temps"] == "apres"
# jauge : orange dès 80 % (même seuil que l'alerte), barre bornée à 100 % ; anneau de la Peña sur le Premium, jamais sur l'objectif
assert "chaud" in s.jauge("mois", 60, 80) and "chaud" not in s.jauge("mois", 60, 79) and "--q:100%" in s.jauge("mois", 91, 113)
assert 'aria-label="9 Premium sur 10"' in _html_pena and "/50" not in _html_pena and "J−25" in _html_pena, _html_pena
assert s.pena_html(s.pena_regie(sqlite3.connect(":memory:"), _utc_pena, [], [], {}))  # compteur absent : la carte sort quand même
print("test_statut héros, jauges : OK")
# graphiques tactiles : valeur portée par chaque barre, donnée absente sans valeur ; écarts du bilan verts, rouges ou neutres
_h = s.colonnes(["21/12", "28/12"], {"Vues": [None, 12345]}, 1, "r", "v", 2)
assert 'class="s2" data-v="12345"' in _h and _h.count("data-v") == 1 and "futur" in _h and "12\u202f345" in _h, _h
assert "r-hausse" in s.ecart("+12%") and "r-baisse" in s.ecart("-9%") and "r-evolution" in s.ecart("0%") and "r-evolution" in s.ecart("+0%") and s.ecart("") == ""
assert "r-hausse" in _html_bilan and "r-baisse" in _html_bilan
# série empilée : même barre que la précédente, sa teinte claire, échelle sur la somme ; les suivantes gardent leur couleur
_h = s.colonnes(["a"] * 5, {"Articles": [5] * 5, "Tweets": [6] * 5, "Gardés": [4] * 4 + [None], "FB": [1] * 5}, 1, "r", "v", empilees=("Gardés",))
assert '<span class="tas"><i class="s2" data-v="6" style="height:60.0%"></i><i class="s2b" data-v="4" style="height:40.0%"></i></span><i class="s3"' in _h, _h
assert _h.count('class="tas"') == 5 and 'data-serie="s2b"' in _h and "<th>Gardés</th>" in _h and '<span class="max">10</span>' in _h
assert "tas" not in s.colonnes(["a", "b"], {"Vues": [1, 2]}, 1, "r", "v")
assert s.accorder(1, "Tweets X") == "1 tweet X" and s.accorder(0, "Articles collectés") == "0 article collecté" and s.accorder(2, s.GARDES) == "2 gardés pour « \u2068على هامش اليوم\u2069 »"
print("test_statut graphiques : OK")
