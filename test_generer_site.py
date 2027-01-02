"""Vérification rapide : python test_generer_site.py"""
import contextlib
import base64
import io
import json
import sys
import tempfile
import urllib.parse
from pathlib import Path

import commun
import conference
import couvertures
import generer_site as g

conference.lire_etat = lambda: []  # jamais le vrai conference.json : un direct en cours retient les threads (28 nov.)
import threads as _t
_t.CONFIG["typefully_reserve"] = 0  # pas de lecture du quota Typefully dans les tests (testé à part)
_t.opinions_retenues = lambda utc=None: False  # retenue de nuit et du soir de match (3 déc.) : testée à part, pas selon l'heure du test
_t.CONFIG["buffer_categories"] = []  # jamais de vraie publication par Buffer dans les tests (vraie clé dans secrets.json)

PHOTO_CONVIENT, _t.photo_convient = _t.photo_convient, lambda t, url: True  # pas de vrai appel à Claude (testé dans test_selection)

sys.stdout.reconfigure(encoding="utf-8")


couvertures.EDGE = None  # pas de rendu d'images par Edge dans les tests (lent)

items = [
    {"lien": "https://ex.com/1", "titre": "Mourinho encuentra el equilibrio", "auteur": "Jesús Gallego",
     "source": "AS - Opinion", "pays": "es", "autorise": False},
    {"lien": "https://ex.com/2", "titre": "Autre", "auteur": "X", "source": "Marca", "pays": None, "autorise": True},
]
reponses = [
    {"id": 1, "section": "tactique", "titre": "مورينيو <يجد> التوازن", "chapeau": "ج", "texte": "فقرة 1\n\nفقرة 2",
     "auteur_ar": "خيسوس غاييغو", "personnes": ["mourinho", "inconnu"], "sujet": "mourinho"},
    {"id": 2, "section": "nimporte", "titre": "ت", "texte": "ن"},  # section inconnue -> debats
    {"id": 9, "titre": "hors limites", "texte": "x"},  # id invalide -> ignoré
    {"id": 1, "titre": "", "texte": "x"},  # titre vide -> ignoré
]

with tempfile.TemporaryDirectory() as tmp:
    db, site = Path(tmp) / "a.db", Path(tmp) / "site"
    assert g.enregistrer(reponses, items, db) == 2
    assert g.enregistrer(reponses, items, db) == 0  # même lien : pas de doublon
    con = g.connexion(db); lignes = [tuple(r) for r in con.execute("SELECT section, personnes, mode FROM articles ORDER BY id")]; con.close()
    assert lignes == [("tactique", '["mourinho"]', "resume"), ("debats", "[]", "traduction")], lignes
print("OK")

# alternance des pays : la presse étrangère n'attend pas derrière l'espagnole
lot = [{"pays": "es", "n": 1}, {"pays": "es", "n": 2}, {"pays": "es", "n": 3}, {"pays": "gb", "n": 4}, {"pays": "br", "n": 5}]
assert [x["n"] for x in g.alterner_pays(lot)] == [1, 4, 5, 2, 3]

# article sans auteur dans le flux : nom trouvé par Claude, sinon aucun
with tempfile.TemporaryDirectory() as tmp:
    db, site = Path(tmp) / "a.db", Path(tmp) / "site"
    sans = [{"lien": "https://ex.com/3", "titre": "T", "auteur": "", "source": "ge.globo", "pays": "br"},
            {"lien": "https://ex.com/4", "titre": "T2", "auteur": "", "source": "ge.globo", "pays": "br"}]
    assert g.enregistrer([{"id": 1, "titre": "ع", "texte": "ن", "auteur": "Martín Fernandez", "auteur_ar": "م"},
                          {"id": 2, "titre": "ع2", "texte": "ن2"}], sans, db) == 2
    con = g.connexion(db); lignes = [tuple(r) for r in con.execute("SELECT auteur FROM articles ORDER BY id")]; con.close()
    assert lignes == [("Martín Fernandez",), ("",)], lignes
print("OK alternance + auteur")

# rubriques d'opinion d'abord
lot = [{"pays": "es", "n": 1}, {"pays": "gb", "n": 2, "opinion": True}, {"pays": "es", "n": 3, "opinion": True}]
assert [x["n"] for x in g.ordonner(lot)] == [2, 3, 1]
assert [x["n"] for x in g.ordonner(lot + [{"n": 4, "officiel": True}])] == [4, 2, 3, 1]
# même info dans la presse et sur le site du club : le communiqué officiel est gardé, même arrivé après
gardes, retires = g.dedoublonner([{"lien": "presse", "titre": "Renovación de Arda Güler hasta 2032"},
                                  {"lien": "club", "titre": "Comunicado oficial: renovación de Arda Güler hasta 2032", "officiel": True}])
assert [x.get("officiel") for x in gardes] == [True] and len(retires) == 1
print("OK priorité officiel + opinion")

# avis d'un commentateur rapporté par un journaliste (Radio Marca)
with tempfile.TemporaryDirectory() as tmp:
    db, site = Path(tmp) / "a.db", Path(tmp) / "site"
    radio = [{"lien": "https://ex.com/5", "titre": "David Sánchez pincha la euforia", "auteur": "AINHOA SÁNCHEZ",
              "source": "Marca - Opinion", "pays": "es"}]
    assert g.enregistrer([{"id": 1, "titre": "ع", "texte": "ن", "auteur": "David Sánchez", "auteur_ar": "دافيد سانشيث",
                           "via": "راديو ماركا"}], radio, db) == 1
    con = g.connexion(db); lignes = [tuple(r) for r in con.execute("SELECT auteur, via, rapporteur FROM articles")]; con.close()
    assert lignes == [("David Sánchez", "راديو ماركا", "AINHOA SÁNCHEZ")], lignes
print("OK commentateur radio")

# anti-doublon : les actualités récentes sont données à Claude
with tempfile.TemporaryDirectory() as tmp:
    db, site = Path(tmp) / "a.db", Path(tmp) / "site"
    g.enregistrer([{"id": 1, "section": "actus", "titre": "إصابة كورتوا", "texte": "ن"}],
                  [{"lien": "https://ex.com/c", "titre": "Courtois lesionado", "auteur": "", "source": "Marca", "pays": "es"}], db)
    deja = g.deja_publies(db)
    assert deja == ["Courtois lesionado (إصابة كورتوا)"]  # le titre arabe dit la nouvelle (« ¡Rodrygo por sorpresa! », 11 déc.)
    assert "- Courtois lesionado" in g.construire_prompt([], deja)
    assert "(aucune)" in g.construire_prompt([])
    # jours précédents en fin de consigne (cache de Claude), titres du jour dans le message : rien de perdu, rien en double
    g.enregistrer([{"id": 1, "section": "actus", "titre": "أمس", "texte": "ن"}],
                  [{"lien": "https://ex.com/h", "titre": "Ayer", "auteur": "", "source": "Marca", "pays": "es"}], db)
    con = g.connexion(db)
    con.execute("UPDATE articles SET date = datetime('now', '-1 day') WHERE lien = 'https://ex.com/h'")
    con.commit(); con.close()
    assert g.deja_publies(db, veille=True) == ["Ayer (أمس)"] and g.deja_publies(db, veille=False) == deja
    assert sorted(g.deja_publies(db)) == sorted(["Ayer (أمس)", *deja])
    # qui a annoncé l'info, même repris par un autre média : sans lui, l'annonce de Romano serait un doublon de celle d'AS (28 déc.)
    for n, (source, fb) in enumerate((("Sport", {"fr": "Prêt", "source": "Mario Cortegana (The Athletic)"}), ("Fabrizio Romano", {}))):
        g.enregistrer([{"id": 1, "section": "actus", "titre": f"خبر{n}", "texte": "ن", "titres_fb": fb}],
                      [{"lien": f"https://ex.com/j{n}", "titre": f"T{n}", "auteur": "", "source": source, "pays": "es"}], db)
    assert g.deja_publies(db)[-2:] == ["T0 (خبر0) [Mario Cortegana]", "T1 (خبر1) [Fabrizio Romano]"]
    # même titre arabe qu'AS : gardé pour un niveau 1 sur un transfert, écarté pour les autres et pour un simple fait
    essai = lambda n, tri: g.enregistrer([{"id": 1, "section": "actus", "titre": "اتفاق كامل على إعارة بيتارش إلى راسينغ", "texte": "ن"}],  # noqa: E731
                                         [{"lien": f"https://ex.com/p{n}", "titre": "P", "auteur": "", "source": "AS", "pays": "es", "_tri": tri}], db)
    romano = {"journaliste": "Fabrizio Romano", "domaine": True, "etape": 3}
    assert [essai(0, {}), essai(1, {}), essai(2, romano), essai(3, {**romano, "etape": 4}), essai(4, {**romano, "journaliste": "Arancha Rodríguez"})] == [1, 0, 1, 0, 0]
    assert all(g.DOUBLON in p for p in (g.PROMPT_TRI.format(), g.CONSIGNE)) and "{doublon}" in g.threads.PROMPT_DOUBLON
print("OK anti-doublon")

# deux séances du club consécutives avant le même adversaire : pas un doublon (1er déc. écartée à 81 % comme celle de la veille)
with tempfile.TemporaryDirectory() as tmp:
    db = Path(tmp) / "a.db"
    _seance = lambda jour: [{"lien": f"https://www.realmadrid.com/es-ES/noticias/futbol/primer-equipo/entrenamientos/el-equipo-se-esta-entrenando-{jour}-12-2026",
                             "titre": "El equipo se está entrenando", "auteur": "", "source": "Real Madrid CF (site officiel)", "pays": "es", "officiel": True}]
    assert g.enregistrer([{"id": 1, "section": "actus", "titre": "ريال مدريد يواصل تحضيراته لمواجهة ريال سوسيداد في أنويتا", "texte": "ن"}], _seance("30"), db) == 1
    assert g.enregistrer([{"id": 1, "section": "actus", "titre": "الميرينغي يختتم تحضيراته لمواجهة ريال سوسيداد في أنويتا", "texte": "ن"}], _seance("01"), db) == 1
    # la presse sur la même séance reste un doublon de la page du club
    assert g.enregistrer([{"id": 1, "section": "actus", "titre": "الميرينغي يختتم تحضيراته لمواجهة ريال سوسيداد في أنويتا", "texte": "ن"}],
                         [{"lien": "https://ex.com/s", "titre": "T", "auteur": "", "source": "Marca", "pays": "es"}], db) == 0
print("OK séances du club")

# vidéo donnée comme image (AS, 7 déc. : Buffer refusait le .mp4) : pas enregistrée ; une vraie photo l'est
with tempfile.TemporaryDirectory() as tmp:
    db = Path(tmp) / "a.db"
    _it = lambda lien, img: [{"lien": lien, "titre": "T", "auteur": "", "source": "AS", "pays": "es", "image": img}]
    g.enregistrer([{"id": 1, "section": "actus", "titre": "عنوان أول عن الفيديو", "texte": "ن"}], _it("https://ex.com/v", "https://ex.com/v_1200.mp4"), db)
    g.enregistrer([{"id": 1, "section": "actus", "titre": "خبر آخر مختلف تماما", "texte": "ن"}], _it("https://ex.com/p", "https://ex.com/p.jpeg?w=1"), db)
    _con = __import__("sqlite3").connect(db)
    _images = dict(_con.execute("SELECT lien, image FROM articles"))
    _con.close()
    assert _images == {"https://ex.com/v": "", "https://ex.com/p": "https://ex.com/p.jpeg?w=1"}
print("OK image vidéo")

# date enregistrée = date de publication de l'article d'origine
with tempfile.TemporaryDirectory() as tmp:
    db, site = Path(tmp) / "a.db", Path(tmp) / "site"
    g.enregistrer([{"id": 1, "titre": "ع", "texte": "ن"}],
                  [{"lien": "https://ex.com/d", "titre": "T", "auteur": "A", "source": "AS", "pays": "es",
                    "publie": "2026-10-25T21:30:00"}], db)
    con = g.connexion(db); lignes = [tuple(r) for r in con.execute("SELECT date FROM articles")]; con.close()
    assert lignes == [("2026-10-25T21:30:00",)], lignes
print("OK date d'origine")

# chiffres clés
assert g.chiffres_valides([{"valeur": "100", "libelle": "هدف"}, {"valeur": "61,3%", "libelle": "دقة"}, {"x": 1}]) == \
    [{"valeur": "100", "libelle": "هدف"}, {"valeur": "61,3%", "libelle": "دقة"}]
assert g.chiffres_valides([{"valeur": "100", "libelle": "هدف"}]) == [] and g.chiffres_valides("n'importe quoi") == []
assert g.chiffres_valides([{"valeur": "30 مليون دولار سنويًا", "libelle": "x"}, {"valeur": "1", "libelle": "y"}]) == []  # pas de valeur coupée
print("OK valeurs longues")

# directs commentés écartés avant Claude ; la composition officielle, elle, passe
assert g.est_direct({"titre": "Racing de Santander - Real Madrid, en directo: cómo va el partido", "lien": "https://abc.es/x"})
assert g.est_direct({"titre": "Barcelona 1-2 Real Madrid: El Clásico – as it happened", "lien": "https://x"})
assert g.est_direct({"titre": "Match", "lien": "https://www.theguardian.com/football/live/2026/oct/25/x"})
assert not g.est_direct({"titre": "Alineación oficial del Real Madrid ante el Racing", "lien": "https://www.marca.com/a.html"})
assert not g.est_direct({"titre": "Lizarazu señala dónde se le escapó a Mbappé el Balón de Oro", "lien": "https://www.marca.com/b.html"})
# le « déjà publié » couvre toutes les sections (doublon Lizarazu : deux articles d'opinion)
with tempfile.TemporaryDirectory() as tmp:
    db = Path(tmp) / "a.db"
    g.enregistrer([{"id": 1, "section": "debats", "titre": "ليزارازو ينتقد مبابي", "texte": "ن"}],
                  [{"lien": "https://ex.com/l", "titre": "Lizarazu recadre Mbappé", "auteur": "", "source": "Foot Mercato", "pays": "fr"}], db)
    assert g.deja_publies(db) == ["Lizarazu recadre Mbappé (ليزارازو ينتقد مبابي)"]
print("OK directs et doublons d'opinion")

# threads X : longueur comptée comme X, un seul tweet long sans réponse (ni crédit ni lien), refusé au-delà du tweet long
import sqlite3
import threads as t
TELECHARGER = t.telecharger_image  # vraie fonction : des tests plus bas la remplacent sans la remettre
import onze as _onze
_onze.image, _onze.attendre = (lambda *a, **k: None), (lambda *a: False)  # ni de lecture de FotMob
_onze.raisons_absences = lambda debut: None  # ni de Sofascore
import cartes as _cartes
_cartes.liste_du_club = _cartes.image_liste = _cartes.image_tirage = _cartes.image_tableau = lambda *a, **k: None  # ni des cartes maison (page du club, FotMob, Claude, Edge)
assert t.longueur("ريال مدريد") == 10 and t.longueur("https://www.marca.com/" + "x" * 200) == 23 and t.longueur("🔥") == 2
art = {"auteur_ar": "خوانما كاستانيو", "auteur": "Juanma Castaño", "journal": "Marca", "lien": "https://marca.com/a"}
tw, rep = t.preparer(art, "  فكرة أولى\n\nفكرة ثانية ")
assert tw == "فكرة أولى\n\nفكرة ثانية" and rep is None  # plus de réponse avec le lien (6 déc.)
assert t.preparer(art, "🔄 ميركاتو | ماركا | أ\n\nتفصيل\n#مبابي #ريال_مدريد\n\nب #هاشتاغ_داخل_الجملة\n\nج")[0] == \
    "🔄 ميركاتو | ماركا | أ\n\nتفصيل\n\nب #هاشتاغ_داخل_الجملة\n\nج\n\n#مبابي #ريال_مدريد", "tags à la fin du tweet long"
assert t.tags_a_la_fin("أ\n\n#ريال_مدريد\n\nب\n#ريال_مدريد") == "أ\n\nب\n\n#ريال_مدريد" and t.tags_a_la_fin("أ") == "أ"
assert t.preparer(art, "ب" * 290) is not None  # au-delà de 280 : tweet long
assert t.preparer(art, "ب" * (t.LIMITE_LONG + 1)) is None and t.preparer(art, "") is None
assert t.preparer(art, ["أ", "ب"]) is None, "une liste (ancien format thread) est refusée, pas recollée"
# citation restée en espagnol (Roncero, 7 déc.) : réécrite ; un nom propre latin de 3 mots, un lien et des hashtags passent
assert t.preparer(art, "🔥 نقاش | رونسيرو | سؤال\n\nيؤكد: «Te puedo sacar diez jugadas del Barça».") is None
assert t.preparer(art, "📰 خبر | ماركا | الفريق في فندق NH Collection Eurobuilding\n\nhttps://as.com/a-b-c-d #Real_Madrid_CF #Hala_Madrid") is not None
with tempfile.TemporaryDirectory() as tmp:
    db = Path(tmp) / "a.db"
    g.enregistrer([{"id": 1, "section": "debats", "titre": "ع", "texte": "ن"}],
                  [{"lien": "https://ex.com/t", "titre": "T", "auteur": "", "source": "Marca", "pays": "es"}], db)
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row
    t.appeler_claude = lambda prompt, *a: '[{"id": 1, "tweet": "فكرة"}, {"id": 99, "tweet": "x"}]'
    assert t.decouper(con) == 1 and t.decouper(con) == 0  # id inconnu ignoré, pas de second thread
    # Page Facebook : titres en message, lien à part (carte), une seule fois ; articles déjà là au 1er passage ignorés
    t.SECRETS = commun.SECRETS = Path(tmp) / "aucun.json"  # ignore le secrets.json local (vrais jetons)
    assert t.vers_page(con) == 0  # inactive sans jeton
    appels = []
    t.CONFIG.update(facebook_page_token="j", facebook_page_id="42")
    vrai_urlopen, t.urllib.request.urlopen = t.urllib.request.urlopen, (
        lambda req, timeout=None: (appels.append((req.full_url, req.data.decode())), io.BytesIO(b"{}"))[1])
    try:
        con.execute("UPDATE articles SET titres_fb = ?", ('{"fr": "Vieux", "en": "Old", "es": "Viejo"}',))
        con.commit()
        assert t.vers_page(con) == 0
        g.enregistrer([{"id": 1, "section": "actus", "titre": "خ", "texte": "ن",
                        "titres_fb": {"fr": "Titre", "en": "Title", "resume_fr": "La nouvelle.", "resume_en": "The news.", "source": ""}}],
                      [{"lien": "https://ex.com/fb", "titre": "T2", "auteur": "", "source": "AS", "pays": "es"}], db)
        assert t.vers_page(con) == 1 and t.vers_page(con) == 0
        # la Page ne reçoit que les nouvelles : ni opinion, ni composition probable
        fb = lambda fr: {"fr": fr, "en": "Opinion", "es": "Opinión"}
        g.enregistrer([{"id": 1, "section": "debats", "titre": "رأي جديد في النقاش", "texte": "ن", "titres_fb": fb("Un avis tranché sur le débat")},
                       {"id": 2, "section": "actus", "titre": "التشكيلة المحتملة أمام سيلتا", "texte": "ن", "titres_fb": fb("La composition probable contre le Celta")},
                       {"id": 3, "section": "club", "titre": "حفل موسيقي في البرنابيو قريبًا", "texte": "ن", "titres_fb": fb("Un concert au Bernabéu bientôt")},
                       {"id": 4, "section": "mercato", "titre": "صفقة الشتاء التي يحتاجها الفريق", "texte": "ن", "titres_fb": fb("Le transfert d'hiver dont l'équipe a besoin")}],
                      [{"lien": "https://ex.com/op", "titre": "Una opinión", "auteur": "", "source": "AS", "pays": "es", "type": "opinion"},
                       {"lien": "https://ex.com/xi", "titre": "Alineación probable del Madrid", "auteur": "", "source": "AS", "pays": "es", "type": "info"},
                       {"lien": "https://ex.com/nfl", "titre": "Concierto en el Bernabéu", "auteur": "", "source": "AS", "pays": "es", "type": "info"},
                       {"lien": "https://ex.com/fichaje", "titre": "El fichaje de invierno", "auteur": "", "source": "AS", "pays": "es", "type": "opinion"}], db)
        assert t.vers_page(con) == 2 and "ex.com%2Fnfl" in appels[-2][1] and "ex.com%2Ffichaje" in appels[-1][1]  # mercato compris
        assert t.vers_page(con) == 0 and not any("ex.com%2Fop" in c or "ex.com%2Fxi" in c for _, c in appels)
        # même nouvelle venue d'un autre journal : pas de second post Facebook
        g.enregistrer([{"id": 1, "section": "club", "titre": "حفل في برنابيو", "texte": "ن", "titres_fb": fb("Un concert au Bernabéu, bientôt")}],
                      [{"lien": "https://ex.com/nfl2", "titre": "Concierto en el estadio", "auteur": "", "source": "Marca", "pays": "es", "type": "info"}], db)
        assert t.vers_page(con) == 0 and not any("nfl2" in c for _, c in appels)
        assert con.execute("SELECT post FROM page_facebook p JOIN articles a ON a.id = p.article_id WHERE a.lien = 'https://ex.com/nfl2'").fetchone()[0].startswith("bloqué : doublon")
        # gardée par X pour « على هامش اليوم » : rien sur la Page
        g.enregistrer([{"id": 1, "section": "actus", "titre": "وكيل جديد لخاكوبو رامون", "texte": "ن", "titres_fb": fb("Jacobo Ramón change d'agence")}],
                      [{"lien": "https://ex.com/petite", "titre": "Jacobo Ramón cambia de agencia", "auteur": "", "source": "AS", "pays": "es", "type": "info"}], db)
        _id = con.execute("SELECT id FROM articles WHERE lien = 'https://ex.com/petite'").fetchone()[0]
        con.execute("INSERT OR REPLACE INTO posts (article_id, tweet, statut) VALUES (?, '📰 خبر | آس | x', 'regroupé')", (_id,))
        con.commit()
        assert t.vers_page(con) == 0 and con.execute("SELECT post FROM page_facebook WHERE article_id = ?", (_id,)).fetchone()[0] == "sans : petite nouvelle"
    finally:
        t.urllib.request.urlopen = vrai_urlopen
        t.CONFIG.pop("facebook_page_token")
    assert appels[0][0].endswith("/42/feed") and "link=https%3A%2F%2Fex.com%2Ffb" in appels[0][1] and "Titre" in urllib.parse.unquote_plus(appels[0][1])
    # avec l'image principale : publiée en photo, titres et journal en légende, sans le lien (bloqué au Canada)
    con.execute("DELETE FROM page_facebook WHERE article_id = (SELECT id FROM articles WHERE lien = 'https://ex.com/fb')")
    con.execute("UPDATE articles SET image = 'https://ex.com/photo.jpg' WHERE lien = 'https://ex.com/fb'")
    con.commit()
    appels.clear()
    t.CONFIG["facebook_page_token"] = "j"
    t.urllib.request.urlopen = lambda req, timeout=None: (appels.append((req.full_url, req.data.decode())),
                                                         io.BytesIO(b'{"id": "7", "post_id": "42_9"}'))[1]
    try:
        assert t.vers_page(con) == 1
    finally:
        t.urllib.request.urlopen = vrai_urlopen
        t.CONFIG.pop("facebook_page_token")
    envoi = urllib.parse.parse_qs(appels[0][1])
    assert appels[0][0].endswith("/42/photos") and envoi["url"] == ["https://ex.com/photo.jpg"] and "link" not in envoi
    # une seule langue : le français raconte la nouvelle (lien bloqué au Canada), l'anglais en commentaire, plus d'espagnol
    assert envoi["caption"] == ["⚜️ Titre\n\nLa nouvelle.\n\nSource : AS"]
    assert appels[1][0].endswith("/42_9/comments") and urllib.parse.parse_qs(appels[1][1])["message"] == ["🇬🇧 Title\n\nThe news."]
    # puis le lien de la source en commentaire de la Page, sous le post
    commentaire = urllib.parse.parse_qs(appels[2][1])
    assert len(appels) == 3 and appels[2][0].endswith("/42_9/comments")
    assert commentaire["message"] == ["🔗 Source : AS\nhttps://ex.com/fb"]
    # la source est celle du tweet, puis le site où l'information a été lue
    _src = lambda journal, source: t.source_facebook({"journal": journal, "titres_fb": json.dumps({"source": source})})  # noqa: E731
    assert _src("Sport", "Mario Cortegana (The Athletic)") == "Mario Cortegana (The Athletic), via Sport"
    assert _src("DAZN", "Matteo Moretto (DAZN)") == "Matteo Moretto (DAZN)" and _src("AS", "") == t.source_facebook({"journal": "AS", "titres_fb": ""}) == "AS"
    assert con.execute("SELECT post FROM page_facebook p JOIN articles a ON a.id = p.article_id WHERE a.lien = 'https://ex.com/fb'").fetchone()[0] == "42_9"
    # adresse d'image trop longue : jamais stockée coupée (une adresse coupée est une image invalide)
    g.enregistrer([{"id": 1, "section": "actus", "titre": "عنوان طويل جدا للصورة", "texte": "ن"}],
                  [{"lien": "https://ex.com/long", "titre": "L", "auteur": "", "source": "HLN", "pays": "be", "type": "info",
                    "image": "https://ex.com/" + "x" * 3000}], db)
    assert con.execute("SELECT image FROM articles WHERE lien = 'https://ex.com/long'").fetchone()[0] == ""
    # conférence de l'entraîneur : la presse ne va pas sur la Page ; la page du club part d'un coup, en français, l'anglais en commentaire
    _club = "https://www.realmadrid.com/es-ES/noticias/futbol/primer-equipo/ruedas-de-prensa/mourinho-20-11-2026"
    g.enregistrer([{"id": 1, "section": "actus", "titre": "مورينيو عن فينيسيوس", "texte": "ن", "tweet": "🎙️ مؤتمر مورينيو | «أ»\n\n(ماركا)",
                    "titres_fb": {"fr": "Mourinho sur Vinicius", "en": "Mourinho on Vinicius", "es": "Mourinho sobre Vinicius"}},
                   {"id": 2, "section": "actus", "titre": "مؤتمر مورينيو قبل سيلتا", "texte": "ن", "tweet": "🎙️ مؤتمر مورينيو | «ب»\n\n(ريال مدريد)",
                    "titres_fb": {"fr": "La conférence de Mourinho avant le Celta", "en": "Mourinho's press conference before Celta",
                                  "es": "La rueda de prensa de Mourinho", "conf_fr": "▪️ Vinicius : « Il jouera »", "conf_en": "▪️ Vinicius: \"He will play\""}}],
                  [{"lien": "https://www.marca.com/mou-vini", "titre": "Mou: Vinicius", "auteur": "", "source": "Marca", "pays": "es", "type": "conference"},
                   {"lien": _club, "titre": "Mourinho", "auteur": "", "source": "Real Madrid CF (site officiel)", "pays": "es", "type": "conference", "officiel": True}], db)
    appels.clear()
    t.CONFIG["facebook_page_token"] = "j"
    t.urllib.request.urlopen = lambda req, timeout=None: (appels.append((req.full_url, req.data.decode())),
                                                         io.BytesIO(b'{"id": "8", "post_id": "42_10"}'))[1]
    try:
        assert t.vers_page(con) == 1
    finally:
        t.urllib.request.urlopen = vrai_urlopen
        t.CONFIG.pop("facebook_page_token")
    assert con.execute("SELECT post FROM page_facebook p JOIN articles a ON a.id = p.article_id WHERE a.lien = 'https://www.marca.com/mou-vini'").fetchone()[0].startswith("sans : conférence")
    _post = urllib.parse.parse_qs(appels[0][1])
    _texte = (_post.get("caption") or _post.get("message"))[0]
    assert _texte.startswith("🎙️ La conférence de Mourinho avant le Celta\n\n▪️ Vinicius : « Il jouera »") and "🇪🇸" not in _texte and "⚜️" not in _texte
    _en = urllib.parse.parse_qs(appels[1][1])["message"][0]
    assert appels[1][0].endswith("/42_10/comments") and _en.startswith("🇬🇧 Mourinho's press conference before Celta") and '"He will play"' in _en
    con.close()
print("OK threads")

from datetime import datetime
# résumé du jour : heure de Madrid (été / hiver), fenêtre minuit-3 h, articles de la veille seulement, une seule fois par jour
assert t.heure_madrid(datetime(2026, 7, 1, 22)) == datetime(2026, 7, 2, 0) and t.heure_madrid(datetime(2026, 11, 17, 23)) == datetime(2026, 11, 18, 0)
assert t.heure_madrid(datetime(2026, 3, 29, 0, 59)).hour == 1 and t.heure_madrid(datetime(2026, 3, 29, 1)).hour == 3  # passage à l'heure d'été
con = sqlite3.connect(":memory:")
con.row_factory = sqlite3.Row
con.execute("CREATE TABLE articles (id INTEGER PRIMARY KEY, date TEXT, section TEXT, mode TEXT, titre TEXT, chapeau TEXT, journal TEXT, auteur TEXT, auteur_ar TEXT)")
con.executemany("INSERT INTO articles VALUES (NULL, ?, 'actus', 'info', ?, 'c', 'Marca', '', '')",
                [("2026-11-15T22:30:00", "avant-veille"), ("2026-11-16T10:00:00", "veille"), ("2026-11-16T23:05:00", "aujourd'hui")])
prompts, envois = [], []
vrai = (t.appeler_claude, t.typefully_api, t.reglage)
t.appeler_claude = lambda p, *a: (prompts.append(p), '["📌 حصاد ريال مدريد | 16 نوفمبر\\n\\n#ريال_مدريد\\n\\n▪️ خبر (ماركا)\\n\\n▪️ رأي (آس)", [2, 3, 99]]')[1]
t.typefully_api = lambda chemin, corps=None: (envois.append(corps), {"id": 7})[1]
t.reglage = lambda cle: "k"
t.CONFIG["typefully_social_set"] = t.CONFIG.get("typefully_social_set") or 1
try:
    assert t.resume_du_jour(con, datetime(2026, 11, 16, 22)) == 0 and not prompts  # 23 h à Madrid : trop tôt
    assert t.resume_du_jour(con, datetime(2026, 11, 16, 23, 10)) == 1  # 0 h 10 à Madrid : résumé du 16
    assert t.resume_du_jour(con, datetime(2026, 11, 16, 23, 20)) == 0 and len(envois) == 1  # une seule fois
finally:
    t.appeler_claude, t.typefully_api, t.reglage = vrai
assert [n for n, in con.execute("SELECT article_id FROM articles_resumes")] == [2]  # ni un article d'un autre jour, ni un numéro inventé
assert "- n° 2 [" in prompts[0] and "veille" in prompts[0] and "avant-veille" not in prompts[0] and "aujourd'hui" not in prompts[0]
assert envois[0]["publish_at"] == "now" and [p["text"] for p in envois[0]["platforms"]["x"]["posts"]] == ["📌 حصاد ريال مدريد | 16 نوفمبر\n\n▪️ خبر (ماركا)\n\n▪️ رأي (آس)\n\n#ريال_مدريد"]  # un seul tweet long, hashtag à la fin
_vrai = t.appeler_claude
try:  # un seul sujet, ou numéros d'articles absents, illisibles ou inventés : refusé avant l'envoi, repris au passage suivant
    con.execute("DELETE FROM resumes")
    t.typefully_api, t.reglage = (lambda *a: 1 / 0), (lambda cle: "k")
    for _r in (["▪️ خبر", [2]], ["▪️ خبر\n\n▪️ رأي"], ["▪️ خبر\n\n▪️ رأي", 2], ["▪️ خبر\n\n▪️ رأي", ["x"]], ["▪️ خبر\n\n▪️ رأي", [99]]):
        t.appeler_claude = lambda p, *a: json.dumps(_r, ensure_ascii=False)
        assert t.resume_du_jour(con, datetime(2026, 11, 16, 23, 10)) == 0
finally:
    t.appeler_claude, t.typefully_api, t.reglage = vrai
con.close()
print("OK résumé du jour")

# « 📎 على هامش اليوم » (5 déc.) : petite nouvelle (note <= 4, étiquette de nouvelle) gardée pour le regroupement d'après minuit
con = sqlite3.connect(":memory:")
con.row_factory = sqlite3.Row
con.execute("CREATE TABLE decisions (date TEXT, lien TEXT, score INTEGER)")
con.executemany("INSERT INTO decisions VALUES ('2026-12-04T10:00:00', ?, ?)", [("https://a/petite", 3), ("https://a/grande", 6), ("https://www.realmadrid.com/x", 3)])
assert t.a_regrouper(con, {"lien": "https://a/petite"}, "📰 خبر | ماركا | ماغو بوب في برنابيو", True, [])
assert not t.a_regrouper(con, {"lien": "https://a/grande"}, "📰 خبر | آس | ...", True, [])  # note 6 : part seule
assert not t.a_regrouper(con, {"lien": "https://a/petite"}, "🏥 إصابة | آس | ...", True, [])  # blessure : toujours seule
assert not t.a_regrouper(con, {"lien": "https://a/petite"}, "🗣️ ريال أبيلا | ...", True, [])  # déclaration autour d'un match
assert not t.a_regrouper(con, {"lien": "https://www.realmadrid.com/x"}, "📰 خبر | ريال مدريد | ...", True, [])  # site du club
_ac = "https://www.realmadrid.com/es-ES/noticias/futbol/primer-equipo/actualidad/courtois-13-12-2026"
con.execute("INSERT INTO decisions (date, lien, score) VALUES ('2026-12-13T10:00:00', ?, 3)", (_ac,))
assert t.a_regrouper(con, {"lien": _ac}, "📰 خبر | ريال مدريد | ...", True, [])  # « actualidad » du club : petite nouvelle comme la presse
assert not any(t.a_regrouper(con, {"lien": _ac}, x, True, []) for x in ("💬 بعد المباراة | ...", "📋 التشكيلة | ...", "🚨 عاجل | ..."))
assert not t.a_regrouper(con, {"lien": "https://a/petite"}, "📰 خبر | ماركا | ...", False, [])  # opinion
assert not t.a_regrouper(con, {"lien": "https://a/petite"}, "📰 خبر | ماركا | ...", True, ["doublon"])
con.executemany("INSERT INTO decisions (date, lien, score, seule) VALUES ('2026-12-26T10:00:00', ?, ?, ?)", [("https://a/moretto", 3, 1), ("https://a/pronostic", 7, 0)])
assert not t.a_regrouper(con, {"lien": "https://a/moretto"}, "🔄 ميركاتو | ماتيو موريتو - راديو ماركا | ...", True, [])  # 26 déc. : le journaliste passe avant la note
assert t.a_regrouper(con, {"lien": "https://a/pronostic"}, "🔄 ميركاتو | ماركا | ...", True, [])
assert not t.a_regrouper(con, {"lien": "https://a/inconnue"}, "📰 خبر | ماركا | ...", True, [])  # pas de note : part seule
con.execute("CREATE TABLE posts (article_id INTEGER PRIMARY KEY, tweet TEXT, statut TEXT, envoye TEXT)")
con.executemany("INSERT INTO posts (tweet, statut, envoye) VALUES (?, ?, ?)", [("📰 ماغو بوب", "regroupé", "2026-12-04T19:00:00"), ("📊 735 ألف", "regroupé", "2026-12-04T15:00:00"),
                                                     ("📰 عاجل", "immédiat", "2026-12-04T12:00:00"), ("📰 أمس", "regroupé", "2026-12-03T12:00:00"),
                                                     ("🔄 قميص إندريك", "regroupé", "2026-12-04T16:00:00")])
con.execute("CREATE TABLE articles_resumes (article_id INTEGER PRIMARY KEY)")
con.execute("INSERT INTO articles_resumes VALUES (5)")
con.execute("CREATE TABLE resumes (jour TEXT PRIMARY KEY, typefully TEXT)")
prompts, envois = [], []
import calendrier as _cal_div
_vrai_coup, _cal_div.dernier_coup_envoi = _cal_div.dernier_coup_envoi, lambda utc=None: datetime(2026, 12, 4, 17)
try:
    t.appeler_claude = lambda p, *a: (prompts.append(p), '["📎 على هامش اليوم | 4 ديسمبر\\n\\n▪️ رقم (ديفينسا سنترال)\\n\\n▪️ ساحر (ديفينسا سنترال)\\n\\n#ريال_مدريد"]')[1]
    t.typefully_api = lambda chemin, corps=None: (envois.append(corps), {"id": 8})[1]
    t.reglage = lambda cle: "k"
    assert t.divers_du_jour(con, datetime(2026, 12, 4, 23, 5)) == 0 and not prompts  # le حصاد n'est pas parti : il choisit en premier
    con.execute("INSERT INTO resumes VALUES ('2026-12-04', '7')")
    assert t.divers_du_jour(con, datetime(2026, 12, 4, 23, 10)) == 1  # 0 h 10 à Madrid : petites nouvelles du 4
    assert t.divers_du_jour(con, datetime(2026, 12, 4, 23, 20)) == 0 and len(envois) == 1  # une seule fois
finally:
    t.appeler_claude, t.typefully_api, t.reglage = vrai
    _cal_div.dernier_coup_envoi = _vrai_coup
# 14 déc. : « أي إنذار أمام أوساسونا » publié après le match ; la nouvelle d'avant le coup d'envoi est marquée, pas celle d'après
assert "- [avant le match] 📊 735" in prompts[0] and "- 📰 ماغو بوب" in prompts[0]
assert "ماغو بوب" in prompts[0] and "735" in prompts[0] and "عاجل" not in prompts[0] and "أمس" not in prompts[0]
assert "قميص إندريك" not in prompts[0]  # déjà dans le حصاد : 6 doublons du 20 au 31 déc.
assert prompts[0].index("735") < prompts[0].index("ماغو بوب")  # dans l'ordre de la journée
assert envois[0]["platforms"]["x"]["posts"][0]["text"].startswith("📎 على هامش اليوم | 4 ديسمبر")
con.close()
print("OK على هامش اليوم")

# « 🗓️ يوم المباراة » (5 déc.) : à 6 h à Madrid le jour du match, une fois, heures de Madrid et des capitales arabes
_h = dict(t.heures_arabes(datetime(2026, 12, 6, 15, 15)))
assert [f"{_h[v]:%H:%M}" for v in ("مدريد", "الدار البيضاء", "الجزائر · تونس", "القاهرة", "الرياض · بغداد", "دبي")] == ["16:15", "16:15", "16:15", "17:15", "18:15", "19:15"]
assert f"{dict(t.heures_arabes(datetime(2026, 7, 10, 19)))['القاهرة']:%H:%M}" == "22:00" and f"{dict(t.heures_arabes(datetime(2026, 7, 10, 19)))['مدريد']:%H:%M}" == "21:00"  # été
_m = {"match": "Athletic Club vs Real Madrid", "debut": "2026-12-06T15:15:00", "heure_fixee": True, "competition": "La Liga", "journee": "15", "stade": "San Mamés"}
_ar = {"domicile": "أتلتيك بلباو", "exterieur": "ريال مدريد", "competition": "الليغا", "stade": "سان ماميس"}
assert t.texte_jour_de_match(_m, _ar) == ("🗓️ يوم المباراة | الليغا - الجولة 15\n\nأتلتيك بلباو 🆚 ريال مدريد\n🏟️ سان ماميس\n\n⏰ توقيت المباراة:\n"
                                         "▪️ مدريد 16:15\n▪️ الدار البيضاء 16:15\n▪️ الجزائر · تونس 16:15\n▪️ القاهرة 17:15\n▪️ الرياض · بغداد 18:15\n▪️ دبي 19:15\n\n#ريال_مدريد")
assert t.texte_jour_de_match({**_m, "journee": None}, {**_ar, "tour": "ثمن النهائي"}).startswith("🗓️ يوم المباراة | الليغا - ثمن النهائي\n")
with tempfile.TemporaryDirectory() as _d:
    import calendrier as _cal_jm
    _fichier, _cal_jm.FICHIER = _cal_jm.FICHIER, Path(_d) / "matchs.json"
    _cal_jm.FICHIER.write_text(json.dumps([_m, {**_m, "match": "Real Madrid vs Osasuna", "debut": "2026-12-13T20:00:00"}]), encoding="utf-8")
    con = sqlite3.connect(":memory:")
    prompts, envois = [], []
    try:
        t.appeler_claude = lambda p, *a: (prompts.append(p), json.dumps([_ar], ensure_ascii=False))[1]
        t.typefully_api = lambda chemin, corps=None: (envois.append(corps), {"id": 9})[1]
        t.reglage = lambda cle: "k"
        assert t.jour_de_match(con, datetime(2026, 12, 6, 4, 50)) == 0 and not prompts  # 5 h 50 à Madrid : trop tôt
        assert t.jour_de_match(con, datetime(2026, 12, 5, 6, 0)) == 0 and not prompts  # la veille : rien
        assert t.jour_de_match(con, datetime(2026, 12, 6, 5, 5)) == 1  # 6 h 05 à Madrid
        assert t.jour_de_match(con, datetime(2026, 12, 6, 5, 15)) == 0 and len(envois) == 1  # une fois par match
    finally:
        t.appeler_claude, t.typefully_api, t.reglage = vrai
        _cal_jm.FICHIER = _fichier
    assert '"stade": "San Mamés"' in prompts[0] and envois[0]["platforms"]["x"]["posts"][0]["text"].startswith("🗓️ يوم المباراة | الليغا - الجولة 15")
    con.close()
print("OK يوم المباراة")

# suite du tirage (6 déc.) : « 📅 تحدد الموعد » après le tweet « 🚨 » du tirage, dès que l'heure du match tiré est fixée
def _page_club(*evenements):
    """Page du calendrier du club : ses données dans le bloc JSON « ng-state » (lu par calendrier.evenements)."""
    return '<html><script id="ng-state" type="application/json">' + json.dumps({"1": {"b": {"items": list(evenements)}}}) + "</script></html>"


def _ev(comp, nom, d, fixe=True, sem="Dieciseisavos de final", stade="Estadio Municipal Adolfo Suárez"):
    return {"competition": {"name": comp}, "subtitle": None, "description": {"plaintext": nom}, "week": sem, "weekAsText": None,
            "dateTime": f"{d}.000Z", "dateTxt": None, "isScheduled": fixe, "status": "pre_match", "venue": {"_path": "x", "name": stade}}
_ar_avila = {"domicile": "ريال أبيلا", "exterieur": "ريال مدريد", "competition": "كأس ملك إسبانيا", "tour": "دور الـ32", "stade": "ملعب أدولفو سواريث"}
_page_avila = _page_club(_ev("La Liga", "Real Madrid vs Osasuna", "2026-12-13T20:00:00", sem="16"),
                         _ev("Copa del Rey", "Real Ávila vs Real Madrid", "2026-12-17T20:00:00"))
_page_avila_sans_heure = _page_club(_ev("La Liga", "Real Madrid vs Osasuna", "2026-12-13T20:00:00", sem="16"),
                                    _ev("Copa del Rey", "Real Ávila vs Real Madrid", "2026-12-17T00:00:00", fixe=False))


def _base_tirage(lien="https://www.realmadrid.com/es-ES/noticias/futbol/primer-equipo/actualidad/sorteo-16avos-de-final-copa-del-rey-04-12-2026",
                 envoye="2026-12-04T12:35:00"):
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE articles (id INTEGER PRIMARY KEY, titre_original TEXT, chapeau TEXT, lien TEXT)")
    c.execute("CREATE TABLE posts (article_id INTEGER, tweet TEXT, statut TEXT, envoye TEXT, typefully TEXT)")
    c.execute("INSERT INTO articles VALUES (1, 'Noticias del Real Madrid | Web Oficial', 'ن', ?)", (lien,))
    c.execute("INSERT INTO posts VALUES (1, '🚨 عاجل | ريال مدريد | ريال أبيلا منافس ريال مدريد في كأس الملك', 'immédiat', ?, 'buffer:42')", (envoye,))
    return c


_lus, envois = [], []
_vrai_page = t.lire_page
_depuis, t.SUITE_DEPUIS = t.SUITE_DEPUIS, ""  # tirages d'exemple antérieurs à la mise en service
try:
    t.appeler_claude = lambda p, *a: json.dumps([_ar_avila], ensure_ascii=False)
    t.typefully_api = lambda chemin, corps=None: (envois.append(corps), {"id": 50 + len(envois)})[1]
    t.reglage = lambda cle: "k"
    t.lire_page = lambda u, *a, **k: (_lus.append(u), _page_avila)[1]
    _u = datetime(2026, 12, 5, 9)
    con = _base_tirage()
    assert t.suite_tirage(con, _u) == 1 and len(_lus) == 1
    _x = envois[0]["platforms"]["x"]
    assert "settings" not in _x and envois[0]["publish_at"] == "now"
    _txt = _x["posts"][0]["text"]
    assert _txt.startswith("📅 تحدد الموعد | كأس ملك إسبانيا - دور الـ32\n\nريال أبيلا 🆚 ريال مدريد\n🏟️ ملعب أدولفو سواريث\n🗓️ الخميس 17 ديسمبر\n"), _txt
    assert "▪️ مدريد 21:00\n" in _txt and "▪️ دبي 00:00 (الجمعة)" in _txt and "▪️ القاهرة 22:00\n" in _txt  # après minuit : le jour précisé
    assert t.suite_tirage(con, _u + t.timedelta(hours=4)) == 0 and len(_lus) == 1  # tirage fini : plus de lecture du calendrier
    # heure pas encore fixée : rien, relu 3 h plus tard au plus tôt
    t.lire_page = lambda u, *a, **k: (_lus.append(u), _page_avila_sans_heure)[1]
    con, envois[:] = _base_tirage(), []
    assert t.suite_tirage(con, _u) == 0 and not envois
    assert t.suite_tirage(con, _u + t.timedelta(hours=1)) == 0 and len(_lus) == 2  # moins de 3 h : pas relu
    t.lire_page = lambda u, *a, **k: (_lus.append(u), _page_avila)[1]
    assert t.suite_tirage(con, _u + t.timedelta(hours=3, minutes=1)) == 1 and len(_lus) == 3  # heure fixée entre-temps
    # refus de l'API : l'alerte garde l'explication jointe au refus (issue 73 : « 403: Forbidden » sans la raison)
    def _refus(chemin, corps=None):
        raise t.urllib.error.HTTPError("u", 403, "Forbidden", {}, io.BytesIO(b"blocked by X policy"))
    _ok, t.typefully_api = t.typefully_api, _refus
    con = _base_tirage()
    assert t.suite_tirage(con, _u) == 0 and "blocked by X policy" in con.execute("SELECT message FROM echecs").fetchone()[0]
    t.typefully_api = _ok
    # phase de ligue et tirage de plus de 3 semaines : rien
    _lus[:] = []
    assert t.suite_tirage(_base_tirage(lien="https://x.es/sorteo-fase-liga-champions"), _u) == 0 and not _lus
    assert t.suite_tirage(_base_tirage(), datetime(2026, 12, 26)) == 0 and not _lus
    # aller-retour (même tour) : un post par match
    _page_ar = _page_club(_ev("Champions League", "Benfica vs Real Madrid", "2027-02-17T20:00:00", sem="Octavos de final"),
                          _ev("Champions League", "Real Madrid vs Benfica", "2027-02-24T20:00:00", sem="Octavos de final"),
                          _ev("Champions League", "Real Madrid vs X", "2027-03-10T20:00:00", sem="Cuartos de final"))
    t.lire_page = lambda u, *a, **k: _page_ar
    con, envois[:] = _base_tirage(lien="https://www.realmadrid.com/x/sorteo-octavos-champions-30-01-2027", envoye="2027-01-30T12:00:00"), []
    assert t.suite_tirage(con, datetime(2027, 1, 30, 15)) == 2 and len(envois) == 2
finally:
    t.appeler_claude, t.typefully_api, t.reglage = vrai
    t.lire_page = _vrai_page
    t.SUITE_DEPUIS = _depuis
_lus[:] = []
assert t.suite_tirage(_base_tirage(envoye="2026-12-05T08:11:33"), datetime(2026, 12, 6, 9), page=_page_avila) == 0  # Ávila : terminé
print("OK suite du tirage")

# unes Marca / AS : une publication par journal sur X et Facebook, une sans le Real ignorée, rien en double au passage suivant
con = sqlite3.connect(":memory:")
con.row_factory = sqlite3.Row
lus, x, fb = [], [], []
vrai = (t.appeler_claude, t.typefully_api, t.typefully_image, t.telecharger_image, t.reglage, t.urllib.request.urlopen, t.lire_page)
telecharges, origines, buffer = [], [], []
t.telecharger_image = lambda url, nom, lien="": (telecharges.append(url), origines.append(lien), (f"{nom}.jpg", b"img"))[2]
t.lire_page = lambda url: (_ for _ in ()).throw(OSError("frontpages injoignable"))  # repli sur kiosko
t.appeler_claude = lambda p, *a, **k: (lus.append((p, k)), '[{"es": "Hasta Zidane se rinde a Güler", "ar": "حتى زيدان يستسلم لغولر", "fr": "Même Zidane", "en": "Even Zidane"}]'
                                       if "Marca" in p else "[]")[1]
t.typefully_image = lambda nom, contenu: "m1"
t.typefully_api = lambda chemin, corps=None: (x.append(corps), {"id": 9})[1]
t.reglage = lambda cle: "k"
t.urllib.request.urlopen = lambda req, timeout=None: (fb.append((req.full_url, req.data.decode("utf-8", "replace"))), io.BytesIO(b'{"id": "5"}'))[1]
try:
    assert t.unes_du_jour(con, datetime(2026, 11, 17, 12)) == 0 and not lus  # 13 h à Madrid : hors fenêtre
    assert t.unes_du_jour(con, datetime(2026, 11, 16, 21, 50)) == 0 and not lus  # 22 h 50 : pas encore
    assert t.unes_du_jour(con, datetime(2026, 11, 16, 22, 10)) == 2  # 23 h 10 le 16 : la une du 17, Marca sur X et Facebook, AS sans le Real
    assert t.unes_du_jour(con, datetime(2026, 11, 16, 23, 40)) == 0 and len(lus) == 2  # rien en double, chaque une lue une fois
    # frontpages : origine donnée, envoi par Typefully (Buffer recevrait l'image floutée) ; image illisible : reprise, pas écartée
    _vrais_fp = t.une_frontpages, t.publier_x
    t.une_frontpages, t.publier_x = (lambda code, jour: "https://img.giornalone.it/g/x.jpg"), (lambda *a, **k: buffer.append(a) or "buffer:1")
    t.appeler_claude = lambda *a, **k: "Image floutée : répondre `[]` serait faux."
    with contextlib.redirect_stdout(io.StringIO()):
        assert t.unes_du_jour(con, datetime(2026, 11, 17, 22, 10)) == 0
    t.appeler_claude = lambda *a, **k: '[{"ar": "مبابي"}]'
    assert t.unes_du_jour(con, datetime(2026, 11, 17, 22, 20)) == 4 and len(x) == 3 and not buffer
    assert origines[0] == "" and origines[-1] == t.FRONTPAGES
    t.une_frontpages, t.publier_x = _vrais_fp
    del x[1:], fb[2:]
finally:
    t.appeler_claude, t.typefully_api, t.typefully_image, t.telecharger_image, t.reglage, t.urllib.request.urlopen, t.lire_page = vrai
assert all(k == {"outils": "Read"} for _, k in lus) and "2026-11-17" in lus[0][0]
assert telecharges[0] == "https://img.kiosko.net/2026/11/17/es/marca.750.jpg"  # frontpages injoignable : kiosko
post = x[0]["platforms"]["x"]["posts"][0]
assert len(x) == 1 and post["media_ids"] == ["m1"] and post["text"].startswith("📰 غلاف ماركا | الثلاثاء 17 نوفمبر") and "▪️ حتى زيدان" in post["text"]
# titres trop longs pour un tweet : réponses en thread, aucun titre perdu, image et hashtag sur le 1er seulement
assert len(t.tweets_une("E\n\n", [f"▪️ {'ب' * 120} {i}" for i in range(4)])) == 1  # tweet long : tout dans le 1er
_tw = t.tweets_une("📰 غلاف ماركا | الجمعة 20 نوفمبر\n\n", [f"▪️ {'ب' * 9000} {i}" for i in range(4)])
assert len(_tw) == 2 and all(t.longueur(x) <= t.LIMITE_LONG for x in _tw) and sum(x.count("▪️") for x in _tw) == 4
assert _tw[0].startswith("📰") and _tw[0].endswith("#ريال_مدريد") and not _tw[1].endswith("#ريال_مدريد")
assert t.tweets_une("E\n\n", ["▪️ a"]) == ["E\n\n▪️ a\n\n#ريال_مدريد"]
assert len(fb) == 2 and fb[0][0].endswith("/photos") and 'name="source"; filename="une-marca.jpg"' in fb[0][1]  # image envoyée en fichier
assert "📰 Marca · la une du 17 novembre\n\n▪️ Même Zidane" in fb[0][1] and "Hasta" not in fb[0][1] and "Even" not in fb[0][1]
assert fb[1][0].endswith("/5/comments") and "Even Zidane" in urllib.parse.unquote_plus(fb[1][1])  # l'anglais en commentaire
con.close()
# frontpages.com : grande image de la une du jour, adresse cachée en base64 ; encore la une de la veille : None
_fp = '<img id="giornale-img" alt="Cover Marca 20/11/2026"><script>var u=atob(\'L2cvMjAyNi8xMS8xOS9tYXJjYS0yMzM3MDl5MXc1eHQxLndlYnA=\');</script>'
vrai = t.lire_page
t.lire_page = lambda url: _fp
from datetime import date
try:
    assert t.une_frontpages("marca", date(2026, 11, 20)) == "https://www.frontpages.com/g/2026/11/19/marca-233709y1w5xt1.webp"
    assert t.une_frontpages("marca", date(2026, 11, 21)) is None
    t.lire_page = lambda url: _fp.replace("L2cvMjAyNi8xMS8xOS9tYXJjYS0yMzM3MDl5MXc1eHQxLndlYnA=", base64.b64encode(
        b"https://img.giornalone.it/g/2026/12/18/marca-002539piv4cxo.webp").decode())  # adresse complète depuis le 17 déc.
    assert t.une_frontpages("marca", date(2026, 11, 20)) == "https://img.giornalone.it/g/2026/12/18/marca-002539piv4cxo.webp"
finally:
    t.lire_page = vrai
from datetime import date
from PIL import Image as _Im
_t = io.BytesIO(); _Im.new("RGB", (4, 4)).save(_t, "WEBP")
_nom, _oct = t.en_jpeg(("une-marca.webp", _t.getvalue()))
assert _nom == "une-marca.jpg" and _oct[:2] == b"\xff\xd8"
print("OK unes Marca et AS")

# économies de Claude : filtre gratuit, tri sur titre, textes coupés, thread écrit avec l'article
assert g.est_pratique({"titre": "Valencia vs Real Madrid: a qué hora juega y dónde ver", "lien": "https://x"})
assert g.est_pratique({"titre": "Match", "lien": "https://www.abc.es/deportes/real-madrid/ver-television-online-real-madrid"})
assert not g.est_pratique({"titre": "Alineación probable del Real Madrid ante el Valencia", "lien": "https://www.marca.com/a.html"})
lot = [{"titre": f"T{i}", "resume": "r", "source": "Marca", "lien": f"https://m/{i}"} for i in range(3)]
_recus = []
g.appeler_claude = lambda prompt, *a: _recus.append((prompt, a[3])) or '[{"id": 1, "type": "opinion"}, {"id": 3, "type": "info"}, {"id": 9, "type": "info"}]'
gardes, ecartes = g.trier(lot, ["DU JOUR"], veille="LISTE D'HIER")
assert _recus[0][1].endswith("LISTE D'HIER") and "- DU JOUR" in _recus[0][0] and "LISTE D'HIER" not in _recus[0][0]
assert [it["titre"] for it in gardes] == ["T0", "T2"] and gardes[0]["type"] == "opinion" and ecartes == [lot[1]]
g.appeler_claude = lambda prompt, *a: "désolé"
assert g.trier(lot) is None
# note des opinions sur le texte lu (22 déc.) : grille par article, texte gardé pour la rédaction sauf page refusée
_vrai_lire, _lues = g.lire_page_secours, []
def _lire_op(url, une_fois=False):
    _lues.append(url)
    if url.endswith("refusee"):
        raise OSError("403")
    return "<p>" + "Une thèse défendue avec des faits et des chiffres sur le Real. " * 3 + "</p>"
g.lire_page_secours = _lire_op
_ops = [{"titre": x, "resume": "CHAPEAU", "source": "AS", "lien": f"https://as/{x}", "type": "opinion", "_tri": {}} for x in ("lue", "refusee")]
_recus.clear()
g.appeler_claude = lambda prompt, *a: _recus.append(prompt) or '[{"id": 1, "these": 2, "matiere": 2, "angle": 1, "actualite": 1, "apport": 2}, {"id": 7}]'
g.noter_opinions(_ops, ["DU JOUR"])
assert "Une thèse défendue" in _recus[0] and "CHAPEAU" in _recus[0] and "- DU JOUR" in _recus[0]
import selection as _sel
assert _sel.score_valide(_ops[0]["_tri"]) == 8 and "grille" not in _ops[1]["_tri"]
assert "texte_lu" not in _ops[1] and "illisible" not in _ops[1], "page refusée : redemandée à la rédaction"
_lues.clear()
assert g.texte_complet(_ops[0]).startswith("Une thèse") and not _lues, "page lue une seule fois"
g.appeler_claude = lambda prompt, *a: "désolé"
_ops[0]["_tri"] = {}
g.noter_opinions(_ops[:1])
assert _ops[0]["_tri"] == {}, "note illisible : opinion sans note"
g.noter_opinions([])
_lues.clear()
_abo = {"lien": "https://www.nytimes.com/athletic/1/2026/12/26/x/", "texte_flux": "Chapeau.", "type": "info", "publie": g.maintenant().isoformat()}
_abo["texte"] = g.texte_complet(_abo)
assert _abo["texte"] == "Chapeau." and not _lues and not g.a_reessayer(_abo), "réservé aux abonnés : ni page lue, ni attente"
g.lire_page_secours = _vrai_lire
long = {"lien": "http://localhost:1/x", "texte_flux": "د" * 6500 + "و" * 4000 + "ف" * 1500}
assert len(g.texte_complet({**long, "type": "info"})) == 4000
t_op = g.texte_complet({**long, "type": "opinion"})
assert t_op.startswith("د" * 6500) and t_op.endswith("ف" * 1500) and "و" not in t_op
with tempfile.TemporaryDirectory() as tmp:
    db = Path(tmp) / "a.db"
    g.enregistrer([{"id": 1, "section": "actus", "titre": "ع", "texte": "ن", "auteur_ar": "كاتب", "tweet": "خبر"}],
                  [{"lien": "https://ex.com/w", "titre": "T", "auteur": "X", "source": "AS", "pays": "es"}], db)
    con = sqlite3.connect(db)
    tw, rep = con.execute("SELECT tweet, reponse FROM posts").fetchone()
    assert tw == "خبر" and rep is None  # plus de réponse avec le lien (6 déc.)
    con.close()
print("OK économies Claude")
# même info, sources en langues différentes : titre arabe quasi identique -> écarté (cas réel : fils de Casillas, 0,91)
with tempfile.TemporaryDirectory() as tmp:
    db = Path(tmp) / "a.db"
    src = [{"lien": f"https://ex.com/{k}", "titre": "T", "auteur": "", "source": "AS", "pays": "es"} for k in "abc"]
    assert g.enregistrer([{"id": 1, "titre": "ابنا إيكر كاسياس يغادران ريال مدريد إلى ليغانيس", "texte": "ن"},
                          {"id": 2, "titre": "ابنا إيكر كاسياس يغادران أكاديمية ريال مدريد إلى ليغانيس", "texte": "ن"}], src, db) == 1
    assert g.enregistrer([{"id": 3, "titre": "ريال مدريد يجدد عقد المدافع الشاب أليخاندرو كاستانيو حتى 2030", "texte": "ن"}], src, db) == 1
    # même tournure, autre joueur : pas un doublon (Courtois écarté à tort le 20 nov., 83 % avec Tchouaméni)
    src2 = [{"lien": f"https://ex.com/p{k}", "titre": "T", "auteur": "", "source": "AS", "pays": "es"} for k in "ab"]
    assert g.enregistrer([{"id": 1, "titre": "تشواميني يمدد عقده مع ريال مدريد حتى صيف 2032", "texte": "ن"},
                          {"id": 2, "titre": "كورتوا يمدّد عقده مع ريال مدريد حتى 2028", "texte": "ن"}], src2, db) == 2
print("OK doublons par titre arabe")
# faits durables : 2 au plus par article, même fait venu d'un autre journal ignoré, trop court ignoré
with tempfile.TemporaryDirectory() as tmp:
    db = Path(tmp) / "a.db"
    src = [{"lien": f"https://ex.com/f{k}", "titre": "T", "auteur": "", "source": "AS", "pays": "es"} for k in "ab"]
    fait = "Celta 0-2 Real Madrid le 21 novembre 2026, buts de Mbappé et Güler"
    g.enregistrer([{"id": 1, "titre": "ع", "texte": "ن", "faits": [fait, "Mbappé absent trois semaines (ischio-jambiers)", "Un troisième fait de trop ici"]},
                   {"id": 2, "titre": "خ", "texte": "ن", "faits": [fait.replace("le 21", "ce 21"), "trop court"]}], src, db)
    con = sqlite3.connect(db)
    assert [f for (f,) in con.execute("SELECT fait FROM faits ORDER BY id")] == [fait, "Mbappé absent trois semaines (ischio-jambiers)"]
    con.close()
print("OK faits durables")
# image principale de l'article source (og:image), affichée sur le site local, repli sur la couverture
p = g.Paragraphes()
p.feed('<head><meta property="og:image" content="/img/une.jpg"><meta name="twitter:image" content="/autre.jpg"></head><p>x</p>')
assert p.image == "/img/une.jpg"
# texte arrêté à la fin de l'article principal (9 déc.) : ce qui précède gardé (El Observador), rien après (fin de page Marca)
_l = lambda x: "<p>" + x * 8 + "</p>"  # noqa: E731
p = g.Paragraphes()
p.feed(f"<article>{_l('Entradilla. ')}</article><article>{_l('Cuerpo uno. ')}{_l('Cuerpo dos. ')}</article>"
       "<h2>Comentarios</h2><p>© Unidad Editorial Información Deportiva, S.L.U. Todos los derechos reservados.</p>")
assert [m[:9] for m in p.texte()] == ["Entradill", "Cuerpo un", "Cuerpo do"], p.texte()
p = g.Paragraphes()
p.feed(_l("Sin article. ") + "<p>© Otra mención de copyright, bastante larga para pasar el filtro de longitud.</p>")
assert len(p.texte()) == 2, "page sans <article> : inchangée"
# galerie d'une séance d'entraînement du club : photos agrandies, la principale en tête, sans doublon, plafond de config.json
g.threads.CONFIG["max_images_tweet"] = 4
p = g.Paragraphes()
r = "https://assets.realmadrid.com/is/image/realmadrid/"
p.feed("".join(f'<img class="rm-gallery__img x" src="{r}{n}?$Desktop$&amp;wid=148">' for n in ("12_DB1", "13_DB2", "13_DB2", "14_DB3", "15_DB4", "16_DB5")))
assert p.galerie == [f"{r}{n}?wid=1200" for n in ("12_DB1", "13_DB2", "14_DB3", "15_DB4", "16_DB5")]
assert g.threads.images_thread({"image": f"{r}ND_ENTRENAMIENTO_DB2?wid=1200", "galerie": json.dumps(p.galerie)}) == \
    [f"{r}ND_ENTRENAMIENTO_DB2?wid=1200", f"{r}12_DB1?wid=1200", f"{r}14_DB3?wid=1200", f"{r}15_DB4?wid=1200"]
assert g.threads.images_thread({"image": "https://as.com/une.jpg", "galerie": None}) == ["https://as.com/une.jpg"]
# 12 vignettes affichées, liste complète dans le JSON-LD (7 déc. : 21 photos)
_ld = '{"@type":"NewsArticle","image":[' + ",".join(f'{{"@type":"ImageObject","url":"{r}{n}?wid=1200&hei=675"}}' for n in ("ND_DB9", "12_DB1", "17_DB7")) + '],"articleBody":"x"}'
assert g.galerie_complete(_ld) == [f"{r}{n}?wid=1200" for n in ("ND_DB9", "12_DB1", "17_DB7")]
assert g.galerie_complete("<p>pas de JSON-LD</p>") == [] and g.galerie_complete('"@type":"NewsArticle","image":[cassé]') == []
g.threads.CONFIG["max_images_tweet"] = 20
assert len(g.threads.images_thread({"image": f"{r}ND_ENTRENAMIENTO_DB2?wid=1200", "galerie": json.dumps(p.galerie)})) == 5
print("OK image principale")
# gardés d'office même si le tri les oublie : rubrique d'opinion, site du club (les compositions probables de Marca et AS
# ne passent plus par le tri : publiées à part, sans Claude)
g.appeler_claude = lambda prompt, *a: "[]"
office = [{"titre": "Alineaciones probables del Valencia - Real Madrid", "resume": "", "source": "Marca - Real Madrid", "lien": "a"},
          {"titre": "Viejos rockeros", "resume": "", "source": "AS - Opinion", "lien": "b", "opinion": True},
          {"titre": "Predicted lineups", "resume": "", "source": "Managing Madrid", "lien": "c"},
          {"titre": "Comunicado Oficial renovación de Tchouameni", "resume": "", "source": "Real Madrid CF", "lien": "d", "officiel": True}]
gardes, ecartes = g.trier(office)
assert [it["type"] for it in gardes] == ["opinion", "info"] and ecartes == [office[0], office[2]]
# rubrique « actualidad » du club (13 déc.) : toute la rubrique entre, le tri décide ; page pas prête : ni triée ni perdue
_act = "https://www.realmadrid.com/es-ES/noticias/futbol/primer-equipo/actualidad/"
_club = next(f for f in g.CONFIG["flux"] if f.get("officiel"))
import commun
assert commun.garde(_club, "Huijsen: “Sabemos”", "", _act + "declas-jugador-2-post-real-madrid-osasuna-13-12-2026", [])
_huijsen, _arrivee = ({"titre": t, "resume": "", "source": "Real Madrid CF (site officiel)", "lien": _act + l, "officiel": True, "publie": "2026-12-13T22:45:00"}
                      for t, l in (("Huijsen: “Sabemos”", "declas"), ("Así fue la llegada", "asi-fue")))
g.appeler_claude = lambda prompt, *a: '[{"id": 1, "type": "info"}]'
assert g.trier([_huijsen, _arrivee]) == ([_huijsen], [_arrivee])
assert not g.page_pas_prete(_huijsen) and g.page_pas_prete({**_huijsen, "publie": None})
assert g.page_pas_prete({**_huijsen, "titre": "Noticias del Real Madrid | Web Oficial"})
assert not g.page_pas_prete({**office[3], "publie": None}), "communiqué : circuit inchangé (a_reessayer)"
print("OK gardés d'office")
# compositions probables (28 nov.) : Marca et AS seulement, du Real ; image de la composition ; une ligne, sans Claude
assert g.est_compo_probable({"titre": "Real Madrid - Alavés: alineaciones probables", "source": "Marca - Real Madrid", "lien": "x"})
assert not g.est_compo_probable({"titre": "Alineaciones probables del Betis - Sevilla", "source": "Marca", "lien": "x"})
assert not g.est_compo_probable({"titre": "Predicted lineups Real Madrid", "source": "Managing Madrid", "lien": "x"})
assert g.est_compo_probable({"titre": "Alineaciones probables del Valencia - Real Madrid", "source": "Marca", "lien": "x"}), "les deux équipes"
assert not g.est_compo_probable({"titre": "Posible alineación del Getafe ante el Real Madrid", "source": "Marca", "lien": "x"}), "une seule équipe"
# AS : un article par équipe, la première rubrique du flux dit laquelle (13 déc. : onze d'Osasuna publié à tort), quel que soit le titre
for titre, rubriques, attendu in (("Alineación posible de Osasuna contra Real Madrid en LaLiga EA Sports", ["Osasuna", "Real Madrid"], False),
                                  ("Alineación posible del Real Madrid contra Osasuna en LaLiga EA Sports", ["Real Madrid", "Osasuna"], True),
                                  ("Posible once ante el Real Madrid", ["Osasuna", "Real Madrid"], False),
                                  ("Alineación posible del Real Madrid contra Osasuna", [], False)):
    assert g.est_compo_probable({"titre": titre, "source": "AS - Real Madrid", "lien": "x", "rubriques": rubriques}) is attendu, titre
assert g.image_compo({"source": "AS", "image": "https://img.asmedia.epimg.net/resizer/v2/X.jpg?auth=abc&width=1472&height=828&smart=true"})     == "https://img.asmedia.epimg.net/resizer/v2/X.jpg?auth=abc", "AS : sans le recadrage qui coupait le gardien"
page_marca = ('<meta data-ue-u="og:image" property="og:image" content="https://objetos-xlk.estaticos-marca.com/files/article_main_microformat/uploads/2026/11/27/affiche1.jpeg">'
              '<img src="https://objetos-xlk.estaticos-marca.com/uploads/2026/11/27/affiche1.jpeg">'
              '<img src="https://objetos-xlk.estaticos-marca.com/uploads/2026/11/27/onze2.jpeg">')
assert g.image_compo({"source": "Marca", "lien": "x"}, page_marca) == "https://objetos-xlk.estaticos-marca.com/uploads/2026/11/27/onze2.jpeg"
assert g.image_compo({"source": "Marca", "lien": "x"}, "<html></html>") == "", "introuvable : brouillon"
page_png = ('<meta property="og:image" content="https://objetos-xlk.estaticos-marca.com/files/main/uploads/2026/12/01/affiche.jpeg">'
            '<img src="https://objetos-xlk.estaticos-marca.com/uploads/2026/12/01/affiche.jpeg">'
            '<img src="https://objetos-xlk.estaticos-marca.com/uploads/2026/12/01/onze.png">')
assert g.image_compo({"source": "Marca", "lien": "x"}, page_png) == "https://objetos-xlk.estaticos-marca.com/uploads/2026/12/01/onze.png", "composition en PNG (1er déc.)"
import calendrier
with tempfile.TemporaryDirectory() as tmp:
    vrai_cal = (calendrier.FICHIER, calendrier.nom_arabe_claude, g.image_compo, g.lire_page)
    calendrier.FICHIER = Path(tmp) / "matchs.json"
    calendrier.FICHIER.write_text(json.dumps([{"match": "Real Madrid vs Alavés", "debut": "2099-11-28T20:00:00", "heure_fixee": True}]), encoding="utf-8")
    calendrier.nom_arabe_claude = lambda nom: "ألافيس"
    g.image_compo = lambda it, page=None: "https://img/onze.jpg" if it["source"] == "AS" else ""
    g.lire_page = lambda lien: "<p>Real Madrid: Courtois; Fede, Rüdiger, Huijsen, Cucurella; Bernado, Güler; Diomande, Bellingham, Vinicius; Mbappé.</p>"
    try:
        compos = [{"titre": "Real Madrid - Alavés: alineaciones probables", "source": "Marca", "lien": "https://marca.com/alaves-probables", "pays": "es"},
                  {"titre": "Posible alineación del Real Madrid contra el Alavés", "source": "AS", "lien": "https://as.com/alaves-posible", "pays": "es"}]
        db = Path(tmp) / "a.db"
        assert g.enregistrer_compos(compos, db) == 2 and g.enregistrer_compos(compos, db) == 0, "une par média, une seule fois"
        con = g.connexion(db)
        lignes = con.execute("SELECT a.titre, a.image, t.tweet FROM articles a JOIN posts t ON t.article_id = a.id ORDER BY a.id").fetchall()
        assert lignes[0][0] == "التشكيلة المتوقعة لريال مدريد أمام ألافيس حسب صحيفة «ماركا»" and lignes[1][0].endswith("«آس»")
        assert lignes[1][1] == "https://img/onze.jpg" and lignes[1][2] == lignes[1][0]
        # Marca sans image (5 déc.) : onze écrit, attaque en haut, ordre de la presse, coquille « Bernado » reconnue
        assert lignes[0][2] == lignes[0][0] + ("\n\n⚡ مبابي\n⚙️ ديوماندي، بيلينغهام، فينيسيوس\n⚙️ برناردو سيلفا، أردا غولر"
                                               "\n🛡️ فالفيردي، روديغر، هاوسن، كوكوريا\n🧤 كورتوا"), lignes[0][2]
        assert lignes[0][0] == "التشكيلة المتوقعة لريال مدريد أمام ألافيس حسب صحيفة «ماركا»", "le titre reste la phrase seule"
        # contrôles : ni « source absente », ni doublon de l'autre journal ; jamais l'étiquette de la composition officielle
        t.connexion_posts(con)
        assert t.controler_post(con, 2, lignes[1][2]) == [] and not lignes[0][0].startswith("📋")
        con.close()
        assert g.adversaire({"titre": "Alineación del Real Madrid contra el Betis", "lien": ""}, g.maintenant()) == "", "autre match : sans adversaire"
    finally:
        calendrier.FICHIER, calendrier.nom_arabe_claude, g.image_compo, g.lire_page = vrai_cal
assert g.joueur_ar("Bernado") == "برناردو سيلفا" and g.joueur_ar("Fede") == "فالفيردي" and g.joueur_ar("Vinícius") == "فينيسيوس"
assert g.joueur_ar("Messi") is None and g.joueur_ar("Rod") is None, "inconnu ou trop court : jamais deviné"
assert g.onze_texte("Real Madrid: Courtois; Fede, Messi, Huijsen, Cucurella; Bernardo, Güler; Diomande, Bellingham, Vinicius; Mbappé.") == "", "nom inconnu : écarté"
assert g.onze_texte("Real Madrid: Courtois; Fede, Huijsen; Mbappé.") == "", "pas 11 joueurs"
assert g.onze_texte("Athletic : Simón; Rincón, Paredes, Laporte, Yuri; Gerenabarrena, Canales, Prados; Berenguer, Iñaki Williams, Nico. "
                    "Real Madrid : Courtois; Fede, Rüdiger, Huijsen, Cucurella; Bernado, Güler; Diomande, Bellingham, Vinicius; Mbappé.").startswith("⚡ مبابي"), "onze adverse ignoré"
assert g.onze_texte("<p>Mourinho podría alinear el siguiente once ante la Real Sociedad: Courtois; Valverde, Rüdiger, Huijsen, Cucurella; "
                    "Bernardo, Tchouameni; Diomande, Arda Güler, Vinicius; y Mbappé.</p>").startswith("⚡ مبابي\n⚙️ ديوماندي، أردا غولر"), "format d'AS"
print("OK compositions probables")
# Defensa Central (28 nov.) : propos de plateaux télé écartés par le titre, analyses et chiffres gardés
import commun
dc = next(f for f in g.CONFIG["flux"] if f["nom"] == "Defensa Central")
assert not commun.garde(dc, "Roberto Morales reflexiona sobre Valverde: \"Decía que...\"", "", "", ["madrid"])
assert not commun.garde(dc, "Gary Neville: \"Haaland va a ser jugador del Madrid\"", "", "", ["madrid"])
assert commun.garde(dc, "Bellingham lleva 11 goles en la Liga de Campeones con el Madrid", "", "", ["madrid"])
print("OK filtre Defensa Central")
# conférences de presse : type gardé par le tri, texte lu en entier, mode « conférence » dans le prompt et la base
g.appeler_claude = lambda prompt, *a: '[{"id": 1, "type": "conference"}]'
conf = [{"titre": "Rueda de prensa de Mourinho", "resume": "", "source": "AS - Futbol", "lien": "https://as.com/c", "auteur": ""}]
assert g.trier(conf)[0][0]["type"] == "conference"
assert len(g.texte_complet({"lien": "http://localhost:1/x", "texte_flux": "م" * 13000, "type": "conference"})) == 12000
conf[0]["texte"] = "ن"
assert "Mode : conférence" in g.construire_prompt(conf)
with tempfile.TemporaryDirectory() as tmp:
    db = Path(tmp) / "a.db"
    g.enregistrer([{"id": 1, "section": "actus", "titre": "مورينيو", "texte": "ن"}], conf, db)
    con = sqlite3.connect(db)
    assert con.execute("SELECT mode FROM articles").fetchone() == ("conference",)
    con.close()
print("OK conférences")
# titres FR/EN/ES enregistrés (post Facebook)
with tempfile.TemporaryDirectory() as tmp:
    db = Path(tmp) / "a.db"
    g.enregistrer([{"id": 1, "section": "debats", "titre": "ع", "texte": "ن", "tweet": "فكرة",
                    "titres_fb": {"fr": "Mbappé <brille>", "en": "Mbappé shines", "es": "Mbappé brilla", "it": "x"}}],
                  [{"lien": "https://as.com/fb", "titre": "T", "auteur": "", "source": "AS", "pays": "es"}], db)
    con = g.connexion(db)
    a = con.execute("SELECT * FROM articles").fetchone()
    con.close()
    assert json.loads(a["titres_fb"]) == {"fr": "Mbappé <brille>", "en": "Mbappé shines", "es": "Mbappé brilla"}
print("OK titres Facebook")
# Typefully : brouillon X avec photo sur le 1er tweet, threads d'avant l'ajout ignorés, échec réseau repris
with tempfile.TemporaryDirectory() as tmp:
    db = Path(tmp) / "a.db"
    g.enregistrer([{"id": 1, "section": "debats", "titre": "قديم", "texte": "ن", "tweet": "قديم"}],
                  [{"lien": "https://as.com/1", "titre": "T", "auteur": "", "source": "AS", "pays": "es"}], db)
    con = g.connexion(db)
    con.execute("UPDATE posts SET typefully = 'avant'")  # d'avant l'ajout de Typefully (marque gardée par la migration)
    con.commit()
    g.enregistrer([{"id": 1, "section": "debats", "titre": "جديد", "texte": "ن", "tweet": "📰 خبر | آس | فكرة"}],
                  [{"lien": "https://as.com/2", "titre": "T", "auteur": "", "source": "AS", "pays": "es"}], db)
    appels = []
    con.execute("UPDATE articles SET image = 'https://as.com/une.jpg' WHERE lien = 'https://as.com/2'")
    t.typefully_image = lambda nom, contenu: nom
    t.telecharger_image = lambda url, i, lien="": (f"article-{i}.jpg", b"jpg")
    t.typefully_api = lambda chemin, corps=None: appels.append((chemin, corps)) or {"id": 77}
    t.reglage = lambda cle: "cle" if cle == "typefully_api_key" else None
    t.CONFIG["typefully_social_set"] = 1
    t.CONFIG["typefully_publish_at"] = "next-free-slot"
    t.CONFIG["ecart_opinions_minutes"] = 0  # la même opinion renvoyée plusieurs fois : espacement testé dans test_selection
    assert t.vers_typefully(con, Path(tmp)) == 1 and t.vers_typefully(con, Path(tmp)) == 0
    (chemin, corps), = appels
    posts = corps["platforms"]["x"]["posts"]
    assert corps["publish_at"] == "next-free-slot"  # file d'attente : publié seul au prochain créneau
    assert chemin == "drafts" and corps["draft_title"] == "جديد" and posts[0]["media_ids"] == ["article-2-0.jpg"] and len(posts) == 1
    assert dict(con.execute("SELECT article_id, typefully FROM posts").fetchall()) == {1: "avant", 2: "77"}
    # opinion rédigée avant un coup d'envoi passé, encore en attente : écartée, jamais déposée (20 déc.)
    con.execute("UPDATE posts SET typefully = NULL, date = '2026-12-20T17:02:15' WHERE article_id = 2")
    _vrai_coup2, _cal_div.dernier_coup_envoi = _cal_div.dernier_coup_envoi, lambda utc=None: datetime(2026, 12, 20, 20)
    try:
        assert t.vers_typefully(con, Path(tmp)) == 0 and len(appels) == 1
    finally:
        _cal_div.dernier_coup_envoi = _vrai_coup2
    assert tuple(con.execute("SELECT typefully, statut FROM posts WHERE article_id = 2").fetchone()) == ("sans", "bloqué : opinion d'avant le match")
    con.execute("UPDATE posts SET typefully = '77', statut = NULL, date = strftime('%Y-%m-%dT%H:%M:%S', 'now') WHERE article_id = 2")
    # photo de l'article refusée (pas une image, trop lourde, 403), à l'envoi : texte seul
    con.execute("UPDATE posts SET typefully = NULL WHERE article_id = 2")
    def refuse(url, i, lien=""):
        raise ValueError("pas une image")
    t.telecharger_image, appels[:] = refuse, []
    assert t.vers_typefully(con, Path(tmp)) == 1 and "media_ids" not in appels[0][1]["platforms"]["x"]["posts"][0]
    con.execute("UPDATE posts SET typefully = NULL WHERE article_id = 2")
    def coupe(*a, **k):
        raise OSError("réseau coupé")
    t.typefully_api = coupe
    assert t.vers_typefully(con, Path(tmp)) == 0
    assert con.execute("SELECT typefully FROM posts WHERE article_id = 2").fetchone()[0] is None
    # une nouvelle passe avant les opinions en attente et part tout de suite ; l'opinion garde la file
    t.typefully_api, appels[:] = (lambda chemin, corps=None: appels.append(corps) or {"id": len(appels)}), []
    t.CONFIG["typefully_publish_at_actus"] = "now"
    con.execute("DELETE FROM heures_opinions")  # la même opinion renvoyée plus haut : espacement testé dans test_selection
    con.commit()  # libère la base pour enregistrer
    g.enregistrer([{"id": 1, "section": "actus", "titre": "خبر عاجل", "texte": "ن", "tweet": "📰 خبر | آس | خبر"}],
                  [{"lien": "https://as.com/3", "titre": "T3", "auteur": "", "source": "AS", "pays": "es", "type": "info"}], db)
    try:
        assert t.vers_typefully(con, Path(tmp)) == 2
    finally:
        t.CONFIG.pop("typefully_publish_at_actus")
    assert [c["draft_title"] for c in appels] == ["خبر عاجل", "جديد"] and appels[1]["publish_at"] == "next-free-slot"
    # publiée tout de suite, sans le tweet de crédit qui contient le lien (X refuse la publication immédiate avec lien)
    assert appels[0]["publish_at"] == "now" and [p["text"] for p in appels[0]["platforms"]["x"]["posts"]] == ["📰 خبر | آس | خبر"]
    assert t.publication_immediate("أ", "📰 AS\n🔗 المصدر: https://as.com/1") == (["أ"], "now")
    assert t.publication_immediate("أ", None) == (["أ"], "now")
    from datetime import datetime as dt, timezone as tz
    tw, quand = t.publication_immediate("انظر https://x.com/a", "📰 AS\n🔗 https://as.com/1")
    assert len(tw) == 2 and 60 < (dt.fromisoformat(quand) - dt.now(tz.utc)).total_seconds() <= 120  # lien dans le tweet : programmé
    # un tweet refusé (403) ne bloque plus les suivants, et la raison donnée par Typefully est affichée
    import contextlib
    import urllib.error
    con.execute("UPDATE posts SET typefully = NULL WHERE article_id = 2")
    con.commit()
    g.enregistrer([{"id": 1, "section": "debats", "titre": "ثالث", "texte": "ن", "tweet": "📰 خبر | آس | فكرة ثالثة"}],
                  [{"lien": "https://as.com/9", "titre": "T9", "auteur": "", "source": "AS", "pays": "es"}], db)

    def refuse_le_premier(chemin, corps=None):
        if corps and corps.get("draft_title") == "جديد":
            raise urllib.error.HTTPError("https://api", 403, "Forbidden", {}, io.BytesIO(b'{"detail": "raison du refus"}'))
        return {"id": 88}
    t.typefully_api, sortie = refuse_le_premier, io.StringIO()
    with contextlib.redirect_stdout(sortie):
        assert t.vers_typefully(con, Path(tmp)) == 1
    assert "raison du refus" in sortie.getvalue() and "article 2" in sortie.getvalue()
    assert con.execute("SELECT typefully FROM posts WHERE article_id = 2").fetchone()[0] is None
    # plafond de publications immédiates par heure : la nouvelle attend le passage suivant, sans être bloquée
    con.execute("UPDATE posts SET typefully = '88' WHERE article_id = 2")
    con.commit()
    g.enregistrer([{"id": 1, "section": "actus", "titre": "خبر ثان", "texte": "ن", "tweet": "📰 خبر | آس | إصابة جديدة في التدريب"}],
                  [{"lien": "https://as.com/10", "titre": "T10", "auteur": "", "source": "AS", "pays": "es", "type": "info"}], db)
    aid = con.execute("SELECT id FROM articles WHERE lien = 'https://as.com/10'").fetchone()[0]
    t.typefully_api, appels[:] = (lambda chemin, corps=None: appels.append(corps) or {"id": 99}), []
    t.CONFIG.update(typefully_publish_at_actus="now", max_publications_heure=1)
    try:
        assert t.vers_typefully(con, Path(tmp)) == 0 and not appels  # une nouvelle est déjà partie il y a moins d'une heure
        # contrôle en échec : simple brouillon, sans date de publication, motif en tête du titre
        t.CONFIG["max_publications_heure"] = 8
        con.execute("UPDATE posts SET tweet = ? WHERE article_id = ?", ("📰 خبر | آس | إصابة جديدة في التدريب!\n\nريتويت", aid))
        assert t.vers_typefully(con, Path(tmp)) == 1
    finally:
        t.CONFIG.pop("typefully_publish_at_actus")
        t.CONFIG.pop("max_publications_heure")
    assert "publish_at" not in appels[0] and appels[0]["draft_title"].startswith("⛔ appel à l'engagement")
    assert appels[0]["platforms"]["x"]["posts"][0]["text"].startswith("📰 خبر | آس | إصابة جديدة في التدريب!")  # « ! » accepté depuis le 21 nov.
    assert con.execute("SELECT statut FROM posts WHERE article_id = ?", (aid,)).fetchone()[0].startswith("bloqué")
    # quota Typefully sous la réserve : l'opinion attend le mois suivant (écartée après 24 h, pas de vieux arriéré), sans envoi
    con.commit()
    g.enregistrer([{"id": 1, "section": "debats", "titre": "رأي", "texte": "ن", "tweet": "📰 خبر | آس | ماذا ينقص الفريق هذا الموسم؟"}],
                  [{"lien": "https://as.com/12", "titre": "T12", "auteur": "", "source": "AS", "pays": "es"}], db)
    aid = con.execute("SELECT id FROM articles WHERE lien = 'https://as.com/12'").fetchone()[0]
    t.CONFIG["typefully_reserve"] = 150
    avant = t.typefully_api
    t.typefully_api, appels[:] = (lambda chemin, corps=None: {"publishing_quota": {"remaining": 100}} if chemin == ""
                                  else appels.append(corps) or {"id": 5}), []
    try:
        t.vers_typefully(con, Path(tmp))
        assert not appels and con.execute("SELECT typefully FROM posts WHERE article_id = ?", (aid,)).fetchone()[0] is None
        con.execute("UPDATE posts SET date = '2026-01-01T00:00:00' WHERE article_id = ?", (aid,))
        t.vers_typefully(con, Path(tmp))
        assert not appels and con.execute("SELECT statut FROM posts WHERE article_id = ?", (aid,)).fetchone()[0] == "bloqué : quota Typefully"
        t.typefully_api = lambda chemin, corps=None: {"publishing_quota": {"remaining": 400}}
        assert not t.quota_typefully_bas()
    finally:
        t.CONFIG["typefully_reserve"], t.typefully_api = 0, avant
    import calendrier as _cal_l
    _vrais_matchs, _cal_l.lire_matchs = _cal_l.lire_matchs, lambda: [{"match": "Arsenal vs Real Madrid", "debut": "2099-01-01T20:00:00"}]
    # liste des convoqués sans carte maison : le texte part seul, tout de suite
    noms = "▪️ الحراس: " + "، ".join(f"لاعب{i}" for i in range(23))
    con.commit()
    g.enregistrer([{"id": 1, "section": "actus", "titre": "القائمة", "texte": "ن",
                    "tweet": f"📝 القائمة | قائمة المباراة\n\n{noms}\n\n#ريال_مدريد_بي_إس_في #دوري_أبطال_أوروبا"}],
                  [{"lien": "https://as.com/11", "titre": "Convocados ante el Arsenal", "auteur": "", "source": "AS", "pays": "es", "type": "info"}], db)
    aid = con.execute("SELECT id FROM articles WHERE lien = 'https://as.com/11'").fetchone()[0]
    appels[:] = []
    assert t.vers_typefully(con, Path(tmp)) == 1 and len(appels) == 1
    assert "media_ids" not in appels[0]["platforms"]["x"]["posts"][0]
    # composition officielle sans les 11 noms : le titre attend la carte du terrain (positions confirmées) et part avec elle
    con.commit()
    g.enregistrer([{"id": 1, "section": "actus", "titre": "التشكيلة", "texte": "ن",
                    "tweet": "📋 التشكيلة | ريال مدريد أمام سيلتا\n\n▪️ الحارس: كورتوا\n\n#ريال_مدريد"}],
                  [{"lien": "https://www.realmadrid.com/es-ES/noticias/futbol/alineacion", "titre": "T13", "auteur": "",
                    "source": "Real Madrid CF (site officiel)", "pays": "es", "type": "info", "image": "https://x.jpg"}], db)
    aid = con.execute("SELECT id FROM articles WHERE titre_original = 'T13' OR lien LIKE '%alineacion'").fetchone()[0]
    appels[:] = []
    try:
        _onze.attendre = lambda *a: True  # match dans moins de 3 h, positions pas confirmées : le texte attend
        t.vers_typefully(con, Path(tmp))
        assert not [c for c in appels if c["platforms"]["x"]["posts"][0]["text"].startswith("📋 التشكيلة |")]
        terrain = Path(tmp) / "onze-x.png"
        terrain.write_bytes(b"png")
        _onze.image = lambda dossier=None, utc=None: terrain
        t.vers_typefully(con, Path(tmp))
        texte = [c for c in appels if c["platforms"]["x"]["posts"][0]["text"].startswith("📋 التشكيلة |")]
        assert len(texte) == 1 and texte[0]["platforms"]["x"]["posts"][0]["media_ids"] == ["onze-x.png"]  # avec l'image du terrain
        assert texte[0]["platforms"]["x"]["posts"][0]["text"] == "📋 التشكيلة | ريال مدريد أمام سيلتا"  # titre seul (9 déc.)
    finally:
        _onze.image, _onze.attendre = (lambda *a, **k: None), (lambda *a: False)
    # composition officielle avec ses 11 noms (13 déc.) : le texte part tout de suite, celui du club avant celui d'un média,
    # puis la carte en 2e post, une fois, dès que les positions sont confirmées
    con.execute("DELETE FROM posts WHERE tweet LIKE '📋%'")
    con.commit()
    onze_t = ("📋 التشكيلة الرسمية أمام أوساسونا\n\n▪️ الحارس: كورتوا\n▪️ الدفاع: فالفيردي، روديغر، هاوسن، كاريراس\n"
              "▪️ الوسط: برناردو سيلفا، كامافينغا، أردا غولر\n▪️ الهجوم: فينيسيوس، مبابي، بيلينغهام\n\n#الليغا")
    g.enregistrer([{"id": 1, "section": "actus", "titre": "التشكيلة", "texte": "ن", "tweet": onze_t.replace("كاريراس", "كوكوريا")},
                   {"id": 2, "section": "actus", "titre": "التشكيلة", "texte": "ن", "tweet": onze_t}],
                  [{"lien": "https://defensacentral.com/once", "titre": "Es oficial: el once", "auteur": "", "source": "Defensa Central", "pays": "es", "type": "info"},
                   {"lien": "https://www.realmadrid.com/es-ES/noticias/futbol/once-inicial", "titre": "Once inicial", "auteur": "",
                    "source": "Real Madrid CF (site officiel)", "pays": "es", "type": "info"}], db)
    appels[:] = []
    posts_onze = lambda: [c["platforms"]["x"]["posts"][0] for c in appels if c["platforms"]["x"]["posts"][0]["text"].startswith("📋")]
    vrai_prochain = _onze.prochain
    try:
        _onze.prochain, _onze.attendre = (lambda *a: t.maintenant()), (lambda *a: True)
        t.vers_typefully(con, Path(tmp))
        assert posts_onze() == [{"text": onze_t}], posts_onze()
        _onze.image = lambda dossier=None, utc=None: terrain
        t.vers_typefully(con, Path(tmp))
        t.vers_typefully(con, Path(tmp))
        assert posts_onze()[1:] == [{"text": "📋 تشكيلة ريال مدريد على أرض الملعب أمام أوساسونا", "media_ids": ["onze-x.png"]}], posts_onze()
        # titulaire inconnu : annoncé par le club, le texte part sans attendre la carte ; par un média, il attend
        _onze.image = lambda *a, **k: None
        inconnu = onze_t.replace("أردا غولر", "جاكوبو أورتيغا")
        for lien, attendu in (("https://defensacentral.com/once-3", []), ("https://www.realmadrid.com/es-ES/noticias/futbol/once-inicial-3", [{"text": inconnu}])):
            con.execute("DELETE FROM posts WHERE tweet LIKE '📋%'")
            con.commit()
            g.enregistrer([{"id": 1, "section": "actus", "titre": "التشكيلة", "texte": "ن", "tweet": inconnu}],
                          [{"lien": lien, "titre": "Es oficial: el once", "auteur": "", "source": "X", "pays": "es", "type": "info"}], db)
            appels[:] = []
            t.vers_typefully(con, Path(tmp))
            assert posts_onze() == attendu, (lien, posts_onze())
        # un média hors de la fenêtre d'avant-match : pas de texte sûr, il attend
        con.execute("DELETE FROM posts WHERE tweet LIKE '📋%'")
        con.commit()
        g.enregistrer([{"id": 1, "section": "actus", "titre": "التشكيلة", "texte": "ن", "tweet": onze_t}],
                      [{"lien": "https://defensacentral.com/once-2", "titre": "Es oficial: el once", "auteur": "", "source": "Defensa Central", "pays": "es", "type": "info"}], db)
        appels[:] = []
        _onze.prochain, _onze.image = (lambda *a: None), (lambda *a, **k: None)
        t.vers_typefully(con, Path(tmp))
        assert not posts_onze()
        con.execute("DELETE FROM posts WHERE tweet LIKE '📋%'")
        con.commit()
    finally:
        _onze.prochain, _onze.image, _onze.attendre = vrai_prochain, (lambda *a, **k: None), (lambda *a: False)
    # tirage (8 déc.) : « 🚨 » en texte seul tout de suite, puis la carte maison toujours en 2e post, une fois par tirage
    con.commit()
    g.enregistrer([{"id": 1, "section": "actus", "titre": "القرعة", "texte": "ن",
                    "tweet": "🚨 عاجل | ريال مدريد | ريال أبيلا منافس ريال مدريد في كأس الملك\n\n#ريال_مدريد"}],
                  [{"lien": "https://www.realmadrid.com/es-ES/noticias/futbol/primer-equipo/actualidad/sorteo-16avos-de-final-copa-del-rey-04-12-2026",
                    "titre": "T14", "auteur": "", "source": "Real Madrid CF (site officiel)", "pays": "es", "type": "info",
                    "image": "https://site.jpg"}], db)
    appels[:] = []
    tirages = lambda: [c for c in appels if c["platforms"]["x"]["posts"][0]["text"].startswith("🚨")]
    cartes_t = lambda: [c for c in appels if c["platforms"]["x"]["posts"][0].get("media_ids") == ["tirage-x.png"]]
    t.vers_typefully(con, Path(tmp))
    assert len(tirages()) == 1 and "media_ids" not in tirages()[0]["platforms"]["x"]["posts"][0], appels
    carte_t = Path(tmp) / "tirage-x.png"
    carte_t.write_bytes(b"png")
    try:
        _cartes.image_tirage = lambda tweet, dossier, utc=None: carte_t
        con.execute("DELETE FROM verif_convocation")
        t.vers_typefully(con, Path(tmp))
        assert len(cartes_t()) == 1 and cartes_t()[0]["platforms"]["x"]["posts"][0]["text"] == t.TEXTE_TIRAGE, appels
        con.execute("DELETE FROM verif_convocation")
        t.vers_typefully(con, Path(tmp))
        assert len(cartes_t()) == 1 and len(tirages()) == 1  # une fois par tirage
    finally:
        _cartes.image_tirage = lambda *a, **k: None
    # alerte (29 déc.) : la ligne 1 seule, puis le tweet entier, à part, avec la même image ; détails repris s'ils échouent
    _ligne = "🚨 عاجل | ماتيو موريتو | بيتارش إلى راسينغ دون خيار شراء"
    _alerte = _ligne + "\n\nالناديان توصلا إلى اتفاق كامل.\n\n#بيتارش #ريال_مدريد"
    assert t.alerte_courte(_ligne + "\n\n#بيتارش") is None and t.alerte_courte("📰 خبر | آس | خبر\n\nنص") is None
    _maint, _con_u, _env, _panne = t.maintenant().isoformat(timespec="seconds"), sqlite3.connect(":memory:"), [], [True]
    _con_u.row_factory = sqlite3.Row
    _con_u.execute("CREATE TABLE articles (id INTEGER PRIMARY KEY, titre TEXT, titre_original TEXT, chapeau TEXT, lien TEXT, sujet TEXT, image TEXT, galerie TEXT)")
    _con_u.execute("INSERT INTO articles VALUES (7, 'T', 'Pitarch', '', 'https://as.com/p', '', 'https://as.com/p.jpg', '')")
    t.connexion_posts(_con_u)
    assert t.alerte_courte(_alerte) == _ligne
    _con_u.execute("INSERT INTO posts VALUES (7, ?, NULL, 'immédiat', ?, 'buffer:1', ?)", (_alerte, _maint, _maint))
    _vrais_u = t.typefully_api, t.medias_thread
    def _faux_typefully(chemin, corps):
        if _panne:
            raise ValueError(_panne.pop() and "refus")
        _env.append((corps["platforms"]["x"]["posts"], corps["publish_at"]))
        return {"id": 2}
    try:
        t.typefully_api, t.medias_thread = _faux_typefully, t.images_thread
        _il_y_a = lambda mn: _con_u.execute("UPDATE posts SET envoye = ?", ((t.maintenant() - t.timedelta(minutes=mn)).isoformat(timespec="seconds"),))
        _il_y_a(19)
        t.details_urgents(_con_u)
        assert _panne and not _env, "sortiraient plus de 20 min après l'alerte : abandonnés"
        _il_y_a(17)
        for _ in range(3):  # échec, reprise, puis plus rien
            t.details_urgents(_con_u)
    finally:
        t.typefully_api, t.medias_thread = _vrais_u
    assert [p for p, _ in _env] == [[{"text": _alerte, "media_ids": ["https://as.com/p.jpg"]}]], _env
    assert t.timedelta(seconds=110) < t.datetime.fromisoformat(_env[0][1]) - t.datetime.now(t.timezone.utc) <= t.DELAI_DETAILS
    # tableau jusqu'à la finale : 3e post, Ligue des champions seulement (pas pour ce tirage de la Coupe du Roi)
    tableau_t = Path(tmp) / "tableau-x.png"
    tableau_t.write_bytes(b"png")
    vus_t = []
    try:
        _cartes.image_tableau = lambda dossier: vus_t.append(1) or tableau_t
        con.execute("DELETE FROM verif_convocation")
        t.carte_tirage(con)
        assert not vus_t and len(appels) == 2  # Coupe du Roi : pas de tableau
        con.execute("UPDATE articles SET lien = 'https://www.realmadrid.com/sorteo-octavos-champions-league', titre_original = 'Sorteo de octavos de la Champions'"
                    " WHERE id = (SELECT article_id FROM posts WHERE tweet LIKE '🚨%')")
        con.execute("DELETE FROM verif_convocation")
        t.carte_tirage(con)
        assert len(appels) == 3 and appels[2]["platforms"]["x"]["posts"][0] == {"text": t.TEXTE_TABLEAU, "media_ids": ["tableau-x.png"]}, appels
        con.execute("DELETE FROM verif_convocation")
        t.carte_tirage(con)
        assert len(appels) == 3  # une fois par tirage
    finally:
        _cartes.image_tableau = lambda *a, **k: None
    assert t.competition_tirage({"titre_original": "Sorteo de la fase liga de la Champions", "chapeau": "", "lien": "", "tweet": "🚨"}) is None
    # tirage sans « sorteo » (Marca, 18 déc.) : reconnu par le drapeau du tri, gardé dans articles.sujet
    _marca = {"titre": "El Europa, rival del Real Madrid en octavos de Copa del Rey", "resume": "", "_tri": {"tirage": True}}
    assert g.est_tirage(_marca) and not g.est_tirage({**_marca, "_tri": {"tirage": False}})
    _sans = {"titre_original": _marca["titre"], "chapeau": "", "lien": "https://www.marca.com/x/europa-rival-real-madrid-octavos-copa-rey.html"}
    assert t.est_tirage({**_sans, "sujet": "tirage"}, "🚨 عاجل | ماركا") and not t.est_tirage({**_sans, "sujet": ""}, "🚨 عاجل | ماركا")
    assert not t.est_tirage({**_sans, "sujet": "tirage"}, "📰 ماركا")  # le tweet doit être un « 🚨 »
    assert t.competition_tirage({"titre_original": "", "chapeau": "", "lien": "x", "tweet": "🚨 قرعة كأس الملك"}) == "Copa del Rey"
    # liste des convoqués avec sa carte maison (option A, 8 déc.) : la carte part avec le texte, par Typefully
    con.execute("UPDATE posts SET envoye = '2026-01-01T00:00:00' WHERE tweet LIKE '📝%'")  # la liste du match précédent
    con.commit()
    g.enregistrer([{"id": 1, "section": "actus", "titre": "القائمة", "texte": "ن",
                    "tweet": "📝 القائمة | قائمة ريال مدريد أمام أرسنال\n\n" + noms + "\n\n▪️ الغائبون: كوناتي، أسينسيو\n\n#ريال_مدريد"}],
                  [{"lien": "https://www.realmadrid.com/es-ES/noticias/futbol/primer-equipo/convocatorias/convocatoria-x",
                    "titre": "Convocatoria frente al Arsenal", "auteur": "", "source": "Real Madrid CF (site officiel)", "pays": "es", "type": "info"}], db)
    carte_l = Path(tmp) / "liste-x.png"
    carte_l.write_bytes(b"png")
    vus_l, _prochain_match = [], _cartes.prochain_match
    try:
        # page du club : un inconnu du Juvenil, Konaté et Asencio absents (le tweet oubliait les autres)
        _cartes.liste_du_club = lambda lien: vus_l.append(lien) or [("الدفاع", ["Juvenil Nuevo", *(n for n in _cartes.CONFIG["numeros_joueurs"] if n not in ("Raúl Asencio", "Rodrygo"))])]
        _cartes.image_liste = lambda postes, tweet, dossier: carte_l
        _onze.raisons_absences, _cartes.prochain_match = (lambda debut: {"أسينسيو": "blessé", "تشواميني": "suspendu"}), (lambda: t.maintenant())
        appels[:] = []
        t.vers_typefully(con, Path(tmp))
        liste_l = [c for c in appels if c["platforms"]["x"]["posts"][0]["text"].startswith("📝 القائمة | قائمة ريال مدريد")]
        assert len(liste_l) == 1 and liste_l[0]["platforms"]["x"]["posts"][0]["media_ids"] == ["liste-x.png"], appels
        assert "\n▪️ المصابون: أسينسيو\n▪️ خارج القائمة: رودريغو\n\n#" in liste_l[0]["platforms"]["x"]["posts"][0]["text"], liste_l
        assert vus_l == ["https://www.realmadrid.com/es-ES/noticias/futbol/primer-equipo/convocatorias/convocatoria-x"]
    finally:
        _cartes.liste_du_club = _cartes.image_liste = _onze.raisons_absences = lambda *a, **k: None
        _cartes.prochain_match = _prochain_match
    # liste d'un autre match (AEK, 19 déc.) : brouillon sur X, rien sur Facebook, et la vraie liste n'est pas son doublon
    con.execute("UPDATE posts SET envoye = '2026-01-01T00:00:00' WHERE tweet LIKE '📝%'")
    con.commit()
    _jeton, _graph, t.reglage = t.reglage, t.graph_publier, lambda cle: "x"
    _fb, t.graph_publier = [], lambda page, envoi, champs, jeton: _fb.append(champs) or {"id": "1_1"}
    t.connexion_page(con)  # créée avant les articles : les suivants sont à publier
    try:
        for n_l, rival in ((21, "AEK de Atenas"), (22, "Arsenal")):
            g.enregistrer([{"id": 1, "section": "actus", "titre": "القائمة", "texte": "ن", "titres_fb": {"fr": f"Liste {rival}"},
                            "tweet": f"📝 القائمة | قائمة ريال مدريد {n_l}\n\n{noms}\n\n#ريال_مدريد"}],
                          [{"lien": f"https://www.realmadrid.com/es-ES/noticias/futbol/primer-equipo/convocatorias/c-{n_l}", "titre": f"Convocatoria contra el {rival}", "auteur": "", "source": "Real Madrid CF (site officiel)", "pays": "es", "type": "info"}], db)
            appels[:] = []
            t.vers_typefully(con, Path(tmp))
            t.vers_page(con)
            aid, statut_l = con.execute("SELECT article_id, statut FROM posts p JOIN articles a ON a.id = article_id WHERE lien = ?", (f"https://www.realmadrid.com/es-ES/noticias/futbol/primer-equipo/convocatorias/c-{n_l}",)).fetchone()
            fb_l = (con.execute("SELECT post FROM page_facebook WHERE article_id = ?", (aid,)).fetchone() or [None])[0]
            if n_l == 21:
                assert statut_l == "bloqué : liste d'un autre match" and "publish_at" not in appels[0], (statut_l, appels)
                assert fb_l == "bloqué : liste d'un autre match" and not any("AEK" in str(c) for c in _fb), (fb_l, _fb)
            else:
                assert statut_l in ("immédiat", "file") and fb_l == "1_1", (statut_l, fb_l)
    finally:
        t.reglage, t.graph_publier, _cal_l.lire_matchs = _jeton, _graph, _vrais_matchs
    con.close()
print("OK Typefully")

# contrôles avant envoi : source, appel à l'engagement, doublon (les threads bloqués ne comptent pas)
con = sqlite3.connect(":memory:")
t.connexion_posts(con)
def envoye(i, accroche, statut="immédiat"):
    con.execute("INSERT INTO posts (article_id, tweet, statut, date, typefully, envoye) VALUES (?, ?, ?, ?, '1', ?)",
                (i, f"{accroche}\n\n(ماركا)", statut, *[t.maintenant().isoformat(timespec="seconds")] * 2))
assert t.controler_post(con, 1, "📰 خبر | ماركا | مبابي يعود إلى التدريبات") == []
assert t.controler_post(con, 1, "مبابي يعود إلى التدريبات") == ["source absente"]
assert t.controler_post(con, 1, "📰 خبر | ماركا | مبابي يعود إلى التدريبات\n\nتفصيل") == []  # source en ligne 1 (2 déc.)
assert t.controler_post(con, 1, "📰 خبر | مبابي يعود إلى التدريبات\n\nتفصيل") == ["source absente"]  # un seul « | »
# déclarations autour d'un match sans source, interview hors match avec (choix du 2 déc.)
assert t.controler_post(con, 1, "💬 بعد المباراة | فالفيردي: «لم نكن في مستوانا»") == []
assert t.controler_post(con, 1, "🗣️ ألافيس | كيكي: «سنقاتل»") == []
assert t.controler_post(con, 1, "🎤 مقابلة | كورتوا: «أريد البقاء»") == ["source absente"]
assert t.controler_post(con, 1, "🎤 مقابلة | إل باييس | كورتوا: «أريد البقاء»") == []
assert t.controler_post(con, 1, "📋 التشكيلة | كورتوا، كارفاخال، روديغر") == []  # composition officielle : rien à sourcer
# regroupements : chaque avis porte son média, rien à sourcer en ligne 1 (bloqués « source absente » le 6 déc.)
assert t.controler_post(con, 1, "🗞️ مقالات مترجمة | هل أخطأ مورينيو؟") == []
assert t.controler_post(con, 1, "🗞️ مقال مترجم | هل أخطأ مورينيو؟") == ["source absente"]
assert t.controler_post(con, 1, "🗞️ مقال مترجم | غيّيرمو راي - ماركا | هل أخطأ مورينيو؟") == []
assert t.controler_post(con, 1, "📊 تقييمات اللاعبين | أتلتيك - ريال مدريد") == []
import calendrier as _cal_fin
_vrai_direct, _cal_fin.lire_direct = _cal_fin.lire_direct, dict  # sans direct du jour : le vrai direct.json bloquait en doublon
try:
    assert t.controler_post(con, 1, "⏱️ نهاية المباراة | ريال مدريد 2-0 خيتافي") == []  # score : rien à sourcer
finally:
    _cal_fin.lire_direct = _vrai_direct
assert t.controler_post(con, 1, "🎙️ مؤتمر مورينيو | «نحن جاهزون»") == []  # conférence : jamais de source
assert t.preparer(art, "🎙️ مؤتمر مورينيو | «نحن جاهزون»\n\n«الفريق بخير»") == ("🎙️ مؤتمر مورينيو | «نحن جاهزون»\n\n«الفريق بخير»", None)  # ni crédit ni lien
liste = ("📝 القائمة | قائمة ريال مدريد أمام بي إس في: إندريك غائب\n\n▪️ الحراس: كورتوا، لونين، ميستري\n"
         "▪️ الدفاع: ميليتاو، هاوسن، أرنولد، كوناتي، كوكوريا، كاريراس، روديغر، دمفريز\n"
         "▪️ الوسط: بيلينغهام، كامافينغا، فالفيردي، تشواميني، غولر، برناردو، بيتارش\n"
         "▪️ الهجوم: فينيسيوس، مبابي، إسبي، إبراهيم، ديوماندي\n▪️ الغائبون: أسينسيو، ميندي، رودريغو، إندريك\n\n#الليغا")
assert t.convoques(liste) == 23
# absents calculés (14 déc.) : ligne oubliée, incomplète ou avec un jeune du Castilla, même résultat ; un nom inconnu : on ne touche à rien
for ligne in ("", "▪️ الغائبون: إندريك\n", "▪️ الغائبون: إندريك، ثيريا\n"):
    assert _onze.avec_absents(liste.replace("▪️ الغائبون: أسينسيو، ميندي، رودريغو، إندريك\n", ligne)) == liste, ligne
assert _onze.avec_absents(liste.replace("أسينسيو، ", "").replace("إسبي", "فلان")).count("أسينسيو") == 0
par_raison = _onze.avec_absents(liste, raisons={"رودريغو": "blessé", "أسينسيو": "blessé", "إندريك": "suspendu", "مبابي": "blessé"})  # Mbappé convoqué : pas absent
assert "▪️ المصابون: أسينسيو، رودريغو\n▪️ الموقوفون: إندريك\n▪️ خارج القائمة: ميندي\n\n#" in par_raison and "الغائبون" not in par_raison
assert _onze.avec_absents(par_raison) == liste and t.convoques(par_raison) == 23  # recalculé sans doublon de lignes
assert t.preparer(art, liste) == (liste, None) and t.controler_post(con, 1, liste) == []  # liste : sans source ni crédit
partielle = "📝 القائمة | إندريك خارج القائمة\n\n▪️ الحاضرون: مبابي، فينيسيوس، بيلينغهام، فالفيردي، كورتوا، كوناتي، دمفريز، ديوماندي"
assert t.controler_post(con, 1, partielle) == ["doublon : liste incomplète"]  # Foot Mercato, 23 nov.
con.execute("INSERT INTO posts (article_id, tweet, statut, date, typefully, envoye) VALUES (2, ?, 'immédiat', ?, '1', ?)",
            (liste, *[t.maintenant().isoformat(timespec="seconds")] * 2))
assert t.controler_post(con, 3, liste.replace("إندريك غائب", "دمفريز حاضر"), officiel=True) == ["doublon de la liste de l'article 2"]
con.execute("DELETE FROM posts WHERE article_id = 2")
# fin de match : une seule, même si Claude voit un « fait nouveau » (28 nov. : El Español puis Defensa Central)
envoye(4, "⏱️ نهاية المباراة | ريال مدريد 1-2 ألافيس في برنابيو")
assert t.controler_post(con, 5, "⏱️ نهاية المباراة | ديفينسا سنترال | ريال مدريد 1-2 ألافيس في البرنابيو") == ["doublon de la fin de match de l'article 4"]
con.execute("DELETE FROM posts WHERE article_id = 4")
assert t.est_onze("📋 التشكلة الرسمية أمام ألافيس")  # étiquette mal écrite : reconnue à l'émoji
envoye(4, "📋 التشكيلة الرسمية أمام آرسنال")  # 9 déc. : Managing Madrid puis AS, partis ensemble
assert t.controler_post(con, 5, "📋 التشكيلة الرسمية أمام أرسنال\n\nمبابي يعود") == ["doublon de la composition de l'article 4"]
con.execute("DELETE FROM posts WHERE article_id = 4")
assert t.est_apres_match("💬 بعد المباريات | فالفيردي: «x»") and not t.est_apres_match("🗣️ فالفيردي | «x»")
# étiquette mal écrite par Claude (6 déc. : « نهية ») : toujours une fin de match
envoye(4, "⏱️ نهية المباراة |\nأتلتيك بلباو 1-1 ريال مدريد")
assert t.controler_post(con, 5, "⏱️ نهاية المباراة | كادينا سير | أتلتيك بلباو 1-1 ريال مدريد") == ["doublon de la fin de match de l'article 4"]
con.execute("DELETE FROM posts WHERE article_id = 4")
assert t.controler_post(con, 1, "📰 خبر | ماركا | زلزال في برنابيو!") == []  # ton libre depuis le 21 nov.
assert t.controler_post(con, 1, "📰 خبر | ماركا | مبابي يعود\n\nريتويت") == ["appel à l'engagement"]
envoye(10, "📰 خبر | مبابي يعود إلى التدريبات الجماعية مع الفريق")
envoye(11, "📰 خبر | كورتوا يغيب عن مباراة السبت بسبب الإصابة", "bloqué : test")
meme_nouvelle = t.meme_nouvelle
t.meme_nouvelle = lambda ancien, nouveau: True  # Claude confirme le doublon
assert t.controler_post(con, 12, "🚨 عاجل | آس | مبابي يعود إلى التدريبات الجماعية مع الفريق") == ["doublon du tweet de l'article 10"]
# source en ligne 1 (« étiquette | source | accroche », 2 déc.) : comptée comme source, ignorée par l'anti-doublon
assert t.controler_post(con, 12, "🚨 عاجل | آس | مبابي يعود إلى التدريبات الجماعية مع الفريق") == ["doublon du tweet de l'article 10"]
assert t.accroche("🔥 نقاش | غيّيرمو راي - ماركا | هل أخطأ مورينيو؟") == t.accroche("🔥 نقاش | هل أخطأ مورينيو؟")
t.meme_nouvelle = lambda ancien, nouveau: False  # Claude y voit un fait nouveau (Nadal élu à 99,5 % le 21 nov.)
assert t.controler_post(con, 12, "🚨 عاجل | آس | مبابي يعود إلى التدريبات الجماعية مع الفريق") == []
t.meme_nouvelle = meme_nouvelle
appeler = t.appeler_claude
for reponse, attendu in (("NOUVEAU", False), ("DOUBLON", True), (t.ErreurClaude("quota"), True)):
    def faux(*a, r=reponse):
        if isinstance(r, Exception):
            raise r
        return r
    t.appeler_claude = faux
    assert t.meme_nouvelle("أ", "ب") is attendu, reponse
t.appeler_claude = appeler
t.meme_nouvelle = lambda ancien, nouveau: True
assert t.controler_post(con, 12, "📰 خبر | آس | كورتوا يغيب عن مباراة السبت بسبب الإصابة") == []  # le bloqué ne compte pas
assert t.controler_post(con, 12, "✅ رسميًا | ريال مدريد | مبابي يعود إلى التدريبات الجماعية مع الفريق", officiel=True) == []  # confirmation du club
assert t.est_officiel({"lien": "https://www.realmadrid.com/es-ES/noticias/club/comunicados/x"}) and not t.est_officiel({"lien": "https://www.marca.com/x"})
# faux doublons du 19 nov. : autre joueur, ou mêmes lettres sans les mêmes mots
assert not t.proche(t.accroche("🔄 ميركاتو | تشواميني يمدد عقده مع ريال مدريد حتى 2032"), t.accroche("🔄 ميركاتو | غولر يمدد عقده مع ريال مدريد حتى 2032"))
assert not t.proche(t.accroche("🔥 نقاش | هل أخطأ فينيسيوس حين اعترف من البرازيل بأنه لم يعتنِ بنفسه؟"), t.accroche("🔥 نقاش | هل فينيسيوس أسعد مع البرازيل منه في مدريد؟"))
assert not t.proche(t.normaliser_titre("Tchouaméni prolonge au Real Madrid jusqu'en 2032"), t.normaliser_titre("Güler prolonge au Real Madrid jusqu'en 2032"))
assert t.proche(t.accroche("📰 خبر | زيدان يؤكد غياب مبابي عن مباراة إيطاليا"), t.accroche("📰 خبر | زيدان: مبابي يغيب عن مباراة إيطاليا"))
assert t.proche(t.accroche("ريال مدريد يراقب المدافع البرازيلي فيتاو لاعب مينيرو"), t.accroche("ريال مدريد يتابع المدافع البرازيلي فيتاو لاعب مينيرو"))
for i, sujet in ((20, "فالفيردي"), (21, "رودريغو"), (22, "تشواميني")):
    envoye(i, f"🚨 عاجل | إصابة {sujet} في الركبة")
assert t.controler_post(con, 23, "🚨 عاجل | آس | غولر يمدد عقده حتى 2031") == []  # plus de plafond de 🚨
con.close()
print("OK contrôles avant envoi")

# conférence : chaque déclaration est un tweet à part (choix du 28 nov., plus de « un seul thread par conférence »), une seule
# fois : l'anti-doublon voit aussi les tweets du direct, absents de la base
assert t.orateur("🎙️ مؤتمر مورينيو | «نص»") == t.orateur("🗣️ مورينيو | «نص آخر»") == "مورينيو" and t.orateur("بلا تسمية") == ""
con = sqlite3.connect(":memory:")
t.connexion_posts(con)
assert not hasattr(t, "conference_publiee")
direct = ["🎙️ مؤتمر مورينيو | «لا أريد أحدًا، لا للدخول ولا للخروج»\n\nعن سوق الانتقالات"]
t.meme_nouvelle = lambda ancien, nouveau: True
assert t.controler_post(con, 1, "🎙️ مؤتمر مورينيو | «لا أريد أحدًا، لا للدخول ولا للخروج»", direct=direct) == ["doublon du tweet du direct"]
assert t.controler_post(con, 1, "🎙️ مؤتمر مورينيو | «رودريغو لن يلعب أمام أرسنال»", direct=direct) == [], "autre déclaration : elle part"
t.meme_nouvelle = meme_nouvelle
con.close()
# ✅ réservé au site du club : sinon brouillon (23 nov. : deux listes de la presse « ✅ رسميًا »)
con = sqlite3.connect(":memory:")
con.execute("CREATE TABLE articles (id INTEGER PRIMARY KEY, mode TEXT, lien TEXT)")
t.connexion_posts(con)
assert "✅ رسميًا hors site du club" in t.controler_post(con, 1, "✅ رسميًا | فوت ميركاتو | قائمة ريال مدريد")
assert t.controler_post(con, 1, "✅ رسميًا | ريال مدريد | تجديد عقد كورتوا", officiel=True) == []
assert t.controler_post(con, 1, "📄 بيان رسمي | ريال مدريد | النادي يهنئ غالياني", officiel=True) == []
con.close()
print("OK conférences : une déclaration par tweet, et ✅")
# conférence de l'entraîneur au tri : Marca/AS gardés d'office, les autres journaux écartés
_vrai = g.appeler_claude
g.appeler_claude = lambda *a: '[{"id": 2, "type": "conference"}, {"id": 3, "type": "conference"}, {"id": 4, "type": "info"}]'
try:
    _g, _e = g.trier([{"source": "Marca - Real Madrid", "titre": "Mourinho: \"Aquí no hay privilegios\"", "resume": ""},
                      {"source": "El Mundo - Fútbol", "titre": "Mourinho, sobre Vinicius", "resume": ""},
                      {"source": "Relevo - Fútbol", "titre": "Rüdiger: \"Estamos bien\"", "resume": ""},
                      {"source": "AS - Futbol", "titre": "Courtois renueva", "resume": ""}])
finally:
    g.appeler_claude = _vrai
assert [x["source"] for x in _g] == ["Marca - Real Madrid", "Relevo - Fútbol", "AS - Futbol"] and _e[0]["source"] == "El Mundo - Fútbol"
print("OK un seul thread par conférence")

# retrait : suppression du post Facebook enregistré, adresse du thread X à supprimer à la main
con = sqlite3.connect(":memory:")
con.execute("CREATE TABLE articles (id INTEGER PRIMARY KEY)")
t.connexion_page(con)
con.execute("INSERT INTO page_facebook VALUES (5, 'd', '42_7'), (6, 'd', 'sans : petite nouvelle')")  # 6 : jamais publié, rien à supprimer
t.connexion_posts(con)
con.execute("INSERT INTO posts (article_id, tweet, statut, date, typefully) VALUES (5, '', 'immédiat', 'd', '88')")
supprimes = []
vrai = (t.urllib.request.urlopen, t.typefully_api, t.reglage)
t.urllib.request.urlopen = lambda req, timeout=None: (supprimes.append((req.get_method(), req.full_url)), io.BytesIO(b'{"success": true}'))[1]
t.typefully_api = lambda chemin, corps=None: {"x_published_url": "https://x.com/ElMadridistAlaa/status/1"} if chemin == "drafts/88" else {}
t.reglage = lambda cle: "k"
try:
    lignes = t.retirer(con, 5)
    vide = t.retirer(con, 6)
finally:
    t.urllib.request.urlopen, t.typefully_api, t.reglage = vrai
assert supprimes == [("DELETE", t.GRAPH + "42_7?access_token=k")] and "https://x.com/ElMadridistAlaa/status/1" in lignes[1]
assert vide[0].startswith("Facebook : aucun post") and vide[1] == "X : aucun tweet connu pour cet article"
con.close()
print("OK retrait")

# alertes : signalée au 3e échec de suite, une seule fois ; remise à zéro après un succès, de nouveau signalable ensuite
con = sqlite3.connect(":memory:")
con.row_factory = sqlite3.Row
for _ in range(2):
    t.noter(con, "Page Facebook", "HTTP Error 400 : Session has expired")
assert t.alertes(con) == ""
t.noter(con, "Page Facebook", "HTTP Error 400 : Session has expired")
alerte = t.alertes(con)
assert "**Page Facebook** : en échec depuis 3 passages" in alerte and "Session has expired" in alerte
t.noter(con, "Page Facebook", "encore")
assert t.alertes(con) == ""  # déjà signalée
t.noter(con, "Page Facebook")
assert con.execute("SELECT count(*) FROM echecs").fetchone()[0] == 0
for _ in range(3):
    t.noter(con, "Page Facebook", "de nouveau")
assert "de nouveau" in t.alertes(con)
# image de plus de 5 Mo (PNG de COPE) : recompressée en JPEG au lieu d'être refusée
import os as _os
from PIL import Image as _Image
_tampon = io.BytesIO()
_Image.frombytes("RGB", (1600, 1200), _os.urandom(1600 * 1200 * 3)).save(_tampon, "PNG")
assert len(_tampon.getvalue()) > 5_000_000
class _Rep(io.BytesIO):
    headers = type("H", (), {"get_content_type": lambda self: "image/png"})()
    def __enter__(self): return self
    def __exit__(self, *a): pass
_vrai_open = t.urllib.request.urlopen
t.urllib.request.urlopen = lambda *a, **k: _Rep(_tampon.getvalue())
_nom, _octets = TELECHARGER("https://www.cope.es/x.png", 1)
t.urllib.request.urlopen = _vrai_open
assert _nom == "article-1.jpg" and len(_octets) <= 5_000_000 and _octets[:2] == b"\xff\xd8"
print("OK image recompressée")
# Tribuna refuse ses photos sans son site en origine (403, 27 déc.) : l'article est annoncé jusqu'à la requête, réduit à son site
_reqs = []
_vrais_ref = t.urllib.request.urlopen, t.telecharger_image, t.typefully_image, t.appeler_claude
t.urllib.request.urlopen = lambda req, **k: _reqs.append(req.get_header("Referer")) or _Rep(_tampon.getvalue())
t.telecharger_image, t.typefully_image, t.appeler_claude = TELECHARGER, (lambda nom, contenu: nom), (lambda *a, **k: '{"convient": true}')
_tribuna = {"article_id": 1, "lien": "https://tribuna.com/es/news/أ/", "image": "https://pictures.tribuna.com/image/b4", "journal": "Tribuna",
            "auteur": "", "titre": "ت", "titre_original": "T", "texte": "ن"}
try:
    assert t.medias_thread(_tribuna) == ["article-1-0.jpg"] and PHOTO_CONVIENT(_tribuna, _tribuna["image"])
    TELECHARGER(_tribuna["image"], 1)
finally:
    t.urllib.request.urlopen, t.telecharger_image, t.typefully_image, t.appeler_claude = _vrais_ref
assert _reqs == ["https://tribuna.com/", "https://tribuna.com/", None], _reqs
print("OK origine des photos")
# une de journal pas encore sortie (404) : pas une panne ; autre erreur : comptée
import urllib.error
vrai = (t.telecharger_image, t.reglage, t.lire_page)
t.reglage = lambda cle: "k"
t.lire_page = lambda url: ""  # frontpages sans la une : kiosko
for code in (404, 500):
    def refus(url, nom, lien="", code=code):
        raise urllib.error.HTTPError(url, code, "x", {}, io.BytesIO(b""))
    t.telecharger_image = refus
    with contextlib.redirect_stdout(io.StringIO()):
        t.unes_du_jour(con, datetime(2026, 11, 16, 23, 30))
t.telecharger_image, t.reglage, t.lire_page = vrai
assert {r[0]: r[1] for r in con.execute("SELECT envoi, n FROM echecs WHERE envoi LIKE 'Une%'")} == {"Une de Marca": 1, "Une de AS": 1}
# santé : projection du quota Typefully à la fin du mois
import sante
vrai = (t.reglage, t.typefully_api, t.graph_lire, sante.maintenant, sante.commun.lire_page, t.telecharger_image, t.buffer_api)
t.buffer_api = lambda requete, variables: {"channel": {"isDisconnected": False, "isLocked": False}}
t.telecharger_image = lambda url, nom, lien="": (f"{nom}.webp", b"img")
t.reglage = lambda cle: "k"
t.graph_lire = lambda chemin, **p: {"name": "Peña"}
t.typefully_api = lambda chemin, corps=None: {"publishing_quota": {"used": 450, "remaining": 550}}
sante.maintenant = lambda: datetime(2026, 11, 16, 5)  # minuit à Montréal, 15 jours écoulés : 30 par jour, 900 sur 30 jours
_jour = datetime.now().strftime("%d-%m-%Y")
_bonnes = {"article": '<meta property="og:title" content="Comunicado" />{"datePublished":"2026-11-19T11:36:00.000Z"}',
           "rubrique": f'<a href="/es-ES/noticias/club/comunicados/comunicado-{_jour}">'}
_une = """<img alt="Cover Marca 20/11/2026"><script>atob('L2cvMjAyNi8xMS8xOS9tYXJjYS0yMzM3MDl5MXc1eHQxLndlYnA=')</script>"""
sante.commun.lire_page = lambda url: _une if "frontpages" in url else _bonnes["article" if url.endswith(_jour) else "rubrique"]
try:
    rapport = sante.sante(con)
    t.buffer_api = lambda requete, variables: {"channel": {"isDisconnected": True, "isLocked": False}}
    deconnecte = sante.sante(con)
    sante.commun.lire_page = lambda url: "<html>nouveau site</html>"  # structure changée : plus aucun lien d'article
    casse = sante.pages_club()
    casse_unes = sante.unes_frontpages()
finally:
    t.reglage, t.typefully_api, t.graph_lire, sante.maintenant, sante.commun.lire_page, t.telecharger_image, t.buffer_api = vrai
assert "✅ Buffer : compte X connecté" in rapport and "❌ Buffer : compte X déconnecté" in deconnecte, rapport
assert "✅ Jeton Facebook valide" in rapport and "⚠️ Quota Typefully : 450 publications sur 1000" in rapport and "environ 900" in rapport
assert "**Page Facebook** : 3 passage(s)" in rapport
assert "✅ Pages de Real Madrid CF (site officiel) lisibles" in rapport, rapport
assert casse[0].startswith("- ❌ Pages de **Real Madrid CF (site officiel)**") and "aucun lien d'article" in casse[0], casse
assert "✅ Unes de Marca et AS lisibles sur frontpages.com" in rapport, rapport
assert casse_unes[0].startswith("- ❌ Unes sur frontpages.com : Marca : date de la une introuvable"), casse_unes
con.close()
print("OK alertes et santé")

# tableau de bord Facebook : formats, tranches horaires (heure de Madrid), semaine comparée à la précédente, pagination
import performance
assert performance.format_post("📰 Marca · la une du 17 novembre") == "Une de journal"
assert performance.format_post("⚜️ Titre\n🇨🇦 Title") == "Nouvelle (automatique)" and performance.format_post(None) == "Autre (manuel, /script)"
assert performance.tranche(datetime(2026, 11, 17, 22)) == "soir (18-24 h)" and performance.tranche(datetime(2026, 11, 17, 23)) == "nuit (0-7 h)"
appels = []
def graphe(chemin, **p):
    appels.append((chemin, p.get("after")))
    if chemin.endswith("/insights") and chemin.startswith("42/"):
        return {"data": [{"name": "page_media_view", "values": [{"end_time": "2026-11-09T08:00:00+0000", "value": 10},
                                                                {"end_time": "2026-11-16T08:00:00+0000", "value": 30}]},
                         {"name": "page_follows", "values": [{"end_time": "2026-11-16T08:00:00+0000", "value": 5}]}]}
    if chemin.endswith("/insights"):
        return {"data": [{"values": [{"value": int(chemin.split("_")[1].split("/")[0])}]}]}
    semaine = p["since"] >= int(datetime(2026, 11, 10).replace(tzinfo=__import__("datetime").timezone.utc).timestamp())
    if not semaine:
        return {"data": []}
    if p.get("after") is None:  # 1re page, puis une 2e (curseur)
        return {"data": [{"id": "42_7", "created_time": "2026-11-15T20:00:00+0000", "message": "⚜️ A", "shares": {"count": 2},
                          "reactions": {"summary": {"total_count": 3}},
                          "comments": {"summary": {"total_count": 2}, "data": [{"from": {"id": "42"}}, {"from": {"id": "9"}}]}}],
                "paging": {"cursors": {"after": "c1"}, "next": "https://graph"}}
    return {"data": [{"id": "42_4", "created_time": "2026-11-16T09:00:00+0000", "message": "📰 AS · la une du 16 novembre"}], "paging": {}}
vrai = (t.reglage, t.graph_lire)
t.reglage = lambda cle: "42" if cle == "facebook_page_id" else "k"
t.graph_lire = graphe
try:
    tb = performance.tableau(datetime(2026, 11, 17, 8))
finally:
    t.reglage, t.graph_lire = vrai
assert ("42/posts", "c1") in appels  # 2e page lue
assert "Abonnés : 5." in tb and "| Publications | 2 | 0 | nouveau |" in tb and "| Vues | 30 | 10 | +200% |" in tb
assert "| Nouvelle (automatique) | 1 | trop peu de données |" in tb and "- 7 vues, 6 interactions : [⚜️ A]" in tb  # 3 + 2 + 1 lecteur
assert "| Interactions | 6 | 0 | nouveau |" in tb, tb  # 7 déc. : le commentaire de la Page (lien de la source) ne compte pas
print("OK tableau de bord Facebook")

# revue des sources : lignes de config.json prêtes à copier, seulement pour les flux lus avec succès et les retraits réels
import sources
avis = {"retirer": [{"flux": sources.CONFIG["flux"][0]["nom"]}, {"flux": "Inconnu"}]}
ajouts = [({"nom": "Diario AS Opinión", "nom_ar": "آس", "url": "https://as.com/rss", "pays": "ES", "opinion": True}, "✅ 20 entrées, 5 sur le Real"),
          ({"nom": "Mundo Deportivo", "nom_ar": "موندو ديبورتيفو", "url": "https://md.es/rss", "pays": "es"}, "❌ vide")]
r = "\n".join(sources.modifications(avis, ajouts))
assert f"`{sources.CONFIG['flux'][0]['nom']}`" in r and "Inconnu" not in r
assert '{"nom": "Diario AS Opinión", "url": "https://as.com/rss", "pays": "es", "opinion": true}' in r and "md.es" not in r
assert "autorisation" not in r and sources.modifications({}, []) == []
print("OK revue des sources : config prête")

# audit de conformité : échantillon de la semaine (threads envoyés seulement, posts Facebook avec leur forme réelle), tirage stable
import audit
con = sqlite3.connect(":memory:")
con.row_factory = sqlite3.Row
con.execute("CREATE TABLE articles (id INTEGER PRIMARY KEY, journal TEXT, auteur TEXT, auteur_ar TEXT, section TEXT, texte TEXT,"
            " titres_fb TEXT, image TEXT, lien TEXT, date TEXT, mode TEXT, titre_original TEXT)")
maintenant_iso = t.maintenant().isoformat(timespec="seconds")
_lecteurs = audit.quota_bright_ok, g.texte_complet  # audit.g est ce module : remis en place après le test
audit.quota_bright_ok, g.texte_complet = (lambda: True), (lambda it, une_fois=None: "Texto del artículo")  # pas de réseau
for i in range(1, 21):
    con.execute("INSERT INTO articles VALUES (?, 'Marca', '', '', 'actus', 'نص', ?, ?, 'https://marca.com/x', '2026-11-20T10:00:00', 'info', 'Titular')",
                (i, json.dumps({"fr": f"Titre {i}"}), "https://img/x.jpg" if i % 2 else ""))
t.connexion_posts(con)
for i in range(1, 19):
    con.execute("INSERT INTO posts (article_id, tweet, statut, date, typefully) VALUES (?, ?, ?, ?, ?)",
                (i, f"تغريدة {i} (ماركا)", "bloqué : test" if i == 18 else "immédiat", maintenant_iso, "avant" if i == 17 else "9"))
t.connexion_page(con)
con.execute("DELETE FROM page_facebook")
for i in (19, 20):
    con.execute("INSERT INTO page_facebook VALUES (?, ?, '1_2')", (i, maintenant_iso))
pubs = audit.echantillon(con, "2026-47")
assert pubs == audit.echantillon(con, "2026-47") and len(pubs) == 17  # 15 threads sur 16 envoyés, 2 posts Facebook
assert not any("article 17]" in p or "article 18]" in p for p in pubs)  # ni « avant » ni bloqué
fb = {p.split("article ")[1].split("]")[0]: p for p in pubs if p.startswith("[Facebook")}
assert "[photo de l'article jointe, aucun lien]" in fb["19"] and "https://marca.com/x" not in fb["19"] and "https://marca.com/x" in fb["20"]
vrai = audit.appeler_claude
audit.appeler_claude = lambda p, *a, **k: "Aucun écart sur cet échantillon."
try:
    assert audit.audit(con, "2026-47").endswith("Aucun écart sur cet échantillon.")
finally:
    audit.appeler_claude = vrai
    audit.quota_bright_ok, g.texte_complet = _lecteurs
con.close()
print("OK audit de conformité")

# /moderation : commentaires sans réponse de la Page (ni ceux de la Page, ni ceux auxquels elle a déjà répondu)
import moderation
def graphe(chemin, **p):
    if chemin == "42/posts":
        return {"data": [{"id": "42_1", "created_time": "2026-11-17T08:00:00+0000", "message": "⚜️ Titre\n🇨🇦 Title", "permalink_url": "https://fb/1"},
                         {"id": "42_2", "created_time": "2026-11-17T07:00:00+0000", "message": "⚜️ Autre"}]}
    if chemin == "42_1/comments":
        return {"data": [{"id": "c1", "from": {"id": "9", "name": "Karim"}, "message": "Source ?", "created_time": "2026-11-17T09:00:00+0000"},
                         {"id": "c2", "from": {"id": "8"}, "message": "Faux", "created_time": "2026-11-17T09:05:00+0000"},
                         {"id": "c3", "from": {"id": "42"}, "message": "Marca", "parent": {"id": "c1"}, "created_time": "2026-11-17T09:10:00+0000"}]}
    return {"data": [{"id": "c4", "from": {"id": "42"}, "message": "note de la Page", "created_time": "2026-11-17T07:30:00+0000"}]}
vrai = (t.reglage, t.graph_lire)
t.reglage = lambda cle: "42" if cle == "facebook_page_id" else "k"
t.graph_lire = graphe
try:
    attente = moderation.commentaires(2)
finally:
    t.reglage, t.graph_lire = vrai
assert [(p["id"], [c["id"] for c in cs]) for p, cs in attente] == [("42_1", ["c2"])]  # c1 a déjà sa réponse, c3 et c4 viennent de la Page
texte = moderation.afficher(attente)
assert "Post du 2026-11-17 08:00 UTC : ⚜️ Titre" in texte and "- [c2] 2026-11-17 09:05 · lecteur : Faux" in texte
assert moderation.afficher([]) == "Aucun commentaire en attente de réponse."
print("OK /moderation")

# adresses X : toutes les publications de Typefully, connues de la base ou non, une seule fois ; panne sans gravité
con = sqlite3.connect(":memory:")
publies = {"results": [{"id": 11, "x_published_url": "https://x.com/a/status/11", "published_at": "2027-01-01T10:00:00Z"},
                       {"id": 12, "x_published_url": None, "published_at": "2027-01-01T10:05:00Z"}]}  # adresse pas encore connue
def panne(chemin):
    raise OSError("HTTP 500")
vrai = (t.typefully_api, t.reglage)
t.typefully_api, t.reglage = (lambda chemin: publies), (lambda cle: "k")
t.CONFIG["typefully_social_set"] = t.CONFIG.get("typefully_social_set") or 1
try:
    assert t.liens_x(con) == 1 and t.liens_x(con) == 0
    publies["results"][1]["x_published_url"] = "https://x.com/a/status/12"
    assert t.liens_x(con) == 1
    publies["results"] = []
    assert t.liens_x(con) == 0
    t.typefully_api = panne
    assert t.liens_x(con) == 0
finally:
    t.typefully_api, t.reglage = vrai
assert dict(con.execute("SELECT typefully, url FROM liens_x")) == {"11": "https://x.com/a/status/11", "12": "https://x.com/a/status/12"}
con.close()
print("OK adresses X")

# vidéos d'analyse : périodes, temps additionnel, remplacés, récupération comptée une fois, action rejouée
import video
def _opta(mt, minute, joueur, genre, x=50, equipe=52, s=0, **kw):
    return {"period": {"value": mt}, "minute": minute, "second": s, "playerId": joueur, "teamId": equipe, "type": {"displayName": genre},
            "outcomeType": {"value": 1, "displayName": "Successful"}, "isTouch": genre != "SubstitutionOff", "qualifiers": [], "x": x, "y": 50, **kw}
_match_opta = {"home": {"players": [{"playerId": 1, "shirtNo": 10}, {"playerId": 2, "shirtNo": 6}]}, "away": {"players": [{"playerId": 3, "shirtNo": 21}]},
          "playerIdNameDictionary": {"1": "A", "2": "B", "3": "C"}, "events": [
    _opta(1, 10, 1, "Pass", 40, endX=60, endY=50), _opta(1, 47, 1, "Pass", 60), _opta(1, 20, 2, "Tackle", 30), _opta(1, 20, 2, "BallRecovery", 30, s=2),
    _opta(1, 21, 1, "Pass", 99, qualifiers=[{"type": {"displayName": "CornerTaken"}}]), _opta(2, 45, 2, "SubstitutionOff"),
    _opta(2, 46, 1, "Interception", 70), _opta(2, 50, 3, "Pass", 20, equipe=59), _opta(2, 70, 1, "Pass", 10)]}
assert video.periode(_match_opta, 0, 45) == {"real": {10: [50.0, 50.0], 6: [30.0, 50.0]}, "adverse": {}, "recuperations": [[30, 50]]}
assert video.periode(_match_opta, 45, 65) == {"real": {10: [70.0, 50.0]}, "adverse": {21: [20.0, 50.0]}, "recuperations": [[70, 50]]}
assert list(video.action(_match_opta, 600, 610)) == ["10:00 Real A Pass/Successful (40, 50) -> (60, 50)"]
print("OK vidéos d'analyse")
# recherche pour /script : accents ignorés, titre prioritaire sur le texte, mots absents écartés
import connaissance
with tempfile.TemporaryDirectory() as tmp:
    db = Path(tmp) / "a.db"
    g.enregistrer([{"id": 1, "section": "tactique", "titre": "ع", "texte": "Güler brilla", "personnes": ["guler"]},
                   {"id": 2, "section": "debats", "titre": "Güler et Valencia", "texte": "ن"},
                   {"id": 3, "section": "actus", "titre": "ب", "texte": "Courtois"}],
                  [{"lien": f"https://as.com/{i}", "titre": "T", "auteur": "", "source": "AS", "pays": "es"} for i in range(3)], db)
    trouves = connaissance.chercher(["guler", "valencia"], chemin=db)
    assert [a["titre"] for a in trouves] == ["Güler et Valencia", "ع"]
print("OK recherche /script")

# sitemap Google News (site officiel du Real, sans flux RSS)
from unittest import mock
import commun
with tempfile.TemporaryDirectory() as d:
    f = Path(d) / "s.xml"
    f.write_text('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:news="http://www.google.com/schemas/sitemap-news/0.9">'
                 '<url><loc>https://www.realmadrid.com/es-ES/noticias/futbol/primer-equipo/cronicas/x</loc><news:news>'
                 '<news:publication_date>2026-11-08T08:13:01.631Z</news:publication_date><news:title>El Madrid golea</news:title>'
                 '</news:news></url></urlset>', encoding="utf-8")
    with mock.patch("urllib.request.urlopen", lambda req, timeout=30: open(f, "rb")):  # ouvrir refuse file://
        [e] = commun.lire_sitemap("https://www.realmadrid.com/s.xml")
    assert e["title"] == "El Madrid golea" and e["link"].endswith("/cronicas/x")
    assert e["published_parsed"][:5] == (2026, 11, 8, 8, 13), "date en UTC"
# page du 3 nov. retouchée le 19 déc. : le sitemap la redonne comme neuve, la date de la page fait foi ; page illisible : on attend
from datetime import datetime, timedelta, timezone
_iso = lambda j: (datetime.now(timezone.utc) - timedelta(days=j)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
_pages_club = {"https://c/neuve": f'{{"datePublished":"{_iso(0)}"}}', "https://c/retouchee": f'{{"datePublished":"{_iso(46)}"}}'}
_vrais = commun.CONFIG["flux"], commun.lire_flux, commun.lire_page
try:
    commun.CONFIG["flux"] = [{"nom": "Club", "sitemap": True, "que_le_real": True}]
    commun.lire_flux = lambda flux: [{"title": l, "link": l, "published_parsed": datetime.now(timezone.utc).utctimetuple()}
                                     for l in (*_pages_club, "https://c/illisible")]
    commun.lire_page = _pages_club.__getitem__
    with tempfile.TemporaryDirectory() as d:
        assert [a["lien"] for a in commun.collecter(Path(d) / "a.db")] == ["https://c/neuve"]
finally:
    commun.CONFIG["flux"], commun.lire_flux, commun.lire_page = _vrais
print("OK sitemap")
# pages de rubriques du club (sitemap en retard) : liens récents des rubriques voulues, puis titre, date et image de l'article
from datetime import timedelta, timezone
_auj = datetime.now(timezone.utc)
_d = lambda j: (_auj - timedelta(days=j)).strftime("%d-%m-%Y")
_page = (f'<a href="/es-ES/noticias/club/comunicados/comunicado-oficial-{_d(0)}">x</a><a href="/es-ES/noticias/club/comunicados/comunicado-oficial-{_d(0)}">'
         f'<a href="/es-ES/noticias/baloncesto/primer-equipo/cronicas/c-{_d(0)}"><a href="/es-ES/noticias/club/comunicados/vieux-{_d(5)}"><a href="/es-ES/noticias/club">')
assert commun.liens_page(_page, ["/club/comunicados/"]) == [f"https://www.realmadrid.com/es-ES/noticias/club/comunicados/comunicado-oficial-{_d(0)}"]
_e = commun.meta_article("https://x", '<meta property="og:title" content="Comunicado Oficial: renovaci&oacute;n" />'
                         '<meta property="og:image" content="https://a/i.jpg?wid=1200&amp;hei=675" />{"datePublished":"2026-11-19T11:36:00.000Z"}')
assert _e["title"] == "Comunicado Oficial: renovación" and _e["media_content"] == [{"url": "https://a/i.jpg?wid=1200&hei=675"}]
assert _e["published_parsed"][:5] == (2026, 11, 19, 11, 36)
print("OK pages du club")

# base gardée en texte dans git : copie puis reconstruction à l'identique, et jamais d'écrasement par une base absente
import os
from contextlib import closing


def lignes(db):
    with closing(sqlite3.connect(db)) as con:
        return sorted(con.execute("SELECT * FROM articles").fetchall())


with tempfile.TemporaryDirectory() as d:
    db, dump = Path(d) / "a.db", Path(d) / "a.sql"
    g.enregistrer(reponses, items, db)
    assert not commun.sauvegarder_base(Path(d) / "absente.db", dump) and not dump.exists()
    assert commun.sauvegarder_base(db, dump)
    avant = lignes(db)
    os.utime(dump, (1, 1))  # dates fixées : deux écritures de suite peuvent tomber sur le même tic d'horloge
    assert not commun.restaurer_base(db, dump)  # base plus récente que la copie : gardée
    os.utime(db, (0, 0))  # copie plus récente (git pull) : base reconstruite
    assert commun.restaurer_base(db, dump)
    assert lignes(db) == avant
    db.unlink()  # dépôt fraîchement cloné (GitHub)
    assert commun.restaurer_base(db, dump) and db.exists()
print("OK sauvegarde de la base")

# Bernabéu : une information rangée dans club reste une information (mode info)
with tempfile.TemporaryDirectory() as d:
    db, site = Path(d) / "a.db", Path(d) / "site"
    g.enregistrer([{"id": 1, "section": "club", "titre": "NFL في البرنابيو", "texte": "ن"},
                   {"id": 2, "section": "tactique", "titre": "رأي", "texte": "ن"}],
                  [{"lien": "https://ser.com/nfl", "titre": "NFL", "auteur": "", "source": "Cadena SER", "pays": "es", "type": "info"},
                   {"lien": "https://ser.com/op", "titre": "Op", "auteur": "", "source": "Cadena SER", "pays": "es", "type": "opinion"}], db)
    con = g.connexion(db); lignes = [tuple(r) for r in con.execute("SELECT section, mode FROM articles ORDER BY id")]; con.close()
    assert lignes == [("club", "info"), ("tactique", "resume")], lignes
    assert "Bernabéu" in g.PROMPT_TRI and "Bernabéu" in g.CONSIGNE
print("OK Bernabéu dans club")

# API WordPress (La Galerna, flux RSS coupé) : entrées au format de feedparser, date en UTC
with tempfile.TemporaryDirectory() as d:
    f = Path(d) / "posts.json"
    f.write_text(json.dumps([{"title": {"rendered": "Bloody Hell JJ Gabriel"}, "link": "https://www.lagalerna.com/jj/",
                              "date_gmt": "2026-11-07T12:05:00", "excerpt": {"rendered": "<p>Resumen</p>"},
                              "content": {"rendered": '<img src="https://g/as.jpg" width="750" height="1063"><img src="https://g/vini.avif" width="2000" height="1336">'
                                          '<img width="1200" height="742" src="https://g/mou.jpg"><p>Texto completo</p>'}}]), encoding="utf-8")
    with mock.patch("urllib.request.urlopen", lambda req, timeout=30: open(f, "rb")):
        [e] = commun.lire_wordpress("https://www.lagalerna.com/wp-json/wp/v2/posts")
    assert e["title"] == "Bloody Hell JJ Gabriel" and e["link"].endswith("/jj/") and e["content"][0]["value"].endswith("<p>Texto completo</p>")
    assert e["published_parsed"][:5] == (2026, 11, 7, 12, 5), "date en UTC"
    assert e["media_content"] == [{"url": "https://g/mou.jpg"}] and commun.photos_wordpress("<p>x</p>") == [], "photo en largeur, format accepté par X"
print("OK WordPress")

# auteur : toujours une personne ; sinon le site cite seulement le journal (page, carte, couverture, thread)
for nom, jr in [("Redacción", "AS"), ("Agencias", "Cadena SER"), ("EFE", "Marca"), ("Cadena SER", "Cadena SER"),
                ("Managing Madrid", "Managing Madrid"), ("info@vi.nl (VI)", "VI"), ("LALIGA", "AS"), ("", "AS")]:
    assert g.auteur_reel(nom, jr) == "", nom
for nom in ("Tomás Roncero", "Sid Lowe", "JUAN IGNACIO GARCÍA-OCHOA"):
    assert g.auteur_reel(nom, "Marca") == nom
with tempfile.TemporaryDirectory() as d:
    db, site = Path(d) / "a.db", Path(d) / "site"
    g.enregistrer([{"id": 1, "section": "actus", "titre": "خبر", "texte": "ن", "auteur": "Agencias", "auteur_ar": "وكالات",
                    "tweet": "تغريدة"}],
                  [{"lien": "https://ser.com/x", "titre": "T", "auteur": "Redacción", "source": "Cadena SER", "pays": "es"}], db)
    con = g.connexion(db)
    assert tuple(con.execute("SELECT auteur, auteur_ar FROM articles").fetchone()) == ("", "")
    con.close()
print("OK auteur = une personne, sinon le journal")

# nom arabe : celui de l'auteur du flux ; si Claude a renvoyé un autre nom latin, son arabe n'est pas repris
assert g.meme_nom("SERGIO RODRÍGUEZ C.", "Sergio Rodríguez") and not g.meme_nom("Sam Leveridge", "Lucas Navarrete")
with tempfile.TemporaryDirectory() as d:
    db = Path(d) / "a.db"
    g.enregistrer([{"id": 1, "titre": "ع", "texte": "ن", "auteur": "Lucas Navarrete", "auteur_ar": "لوكاس نافاريتي"},
                   {"id": 2, "titre": "ع", "texte": "ن", "auteur": "Joel del Río", "auteur_ar": "خويل ديل ريو"}],
                  [{"lien": "https://mm.com/1", "titre": "T", "auteur": "Sam Leveridge", "source": "Managing Madrid", "pays": "us"},
                   {"lien": "https://mm.com/2", "titre": "T", "auteur": "JOEL DEL RÍO", "source": "Marca", "pays": "es"}], db)
    con = g.connexion(db)
    assert [tuple(r) for r in con.execute("SELECT auteur, auteur_ar FROM articles ORDER BY id")] == [
        ("Sam Leveridge", "Sam Leveridge"), ("JOEL DEL RÍO", "خويل ديل ريو")]
    con.close()
print("OK nom arabe de l'auteur du flux")

# intertitres de la page source : gardés seulement devant un paragraphe (ils nomment souvent le joueur dont on parle)
long_p = "Llegó del FC Tokyo con 18 años y encadenó cesiones cada verano hasta su venta a la Real Sociedad."
p = g.Paragraphes()
p.feed(f"<h2>Menú</h2><p>{long_p}</p><h3>Kubo</h3><p>corto</p><p>{long_p}</p><h2>Lo más leído</h2><h3>Otro artículo</h3>")
assert p.morceaux == [long_p, "Kubo", long_p], p.morceaux
print("OK intertitres")

# style : le guide est dans le prompt, et plus aucun exemple n'invite à commencer par « يرى الكاتب »
pr = g.CONSIGNE
assert g.STYLE in pr and "{style}" not in pr and g.threads.REGLES in pr and "{" + "match}" not in pr and "jamais par « يرى الكاتب" in pr and "(يرى الكاتب...)" not in pr
assert "Ne commence jamais l'accroche par « يرى الصحفي" in g.threads.REGLES
assert "غلوبو إسبورتي البرازيلية" in g.threads.REGLES and "NATIONALITE" not in g.threads.REGLES
assert all("{nationalite}" in p for p in (g.threads.PROMPT_RESUME, g.threads.PROMPT_DIVERS))
# rédaction (8 déc.) : pas de résumé final, liaisons seulement quand le texte relie les idées, voix neutre hors citations
assert "supprime tout paragraphe dont l'idée est déjà dite plus haut" in g.threads.REGLES and "jamais « والأهم »" in g.threads.REGLES
assert "« 🎙️ مؤتمر [nom] | أبرز التصريحات: » puis la phrase la plus forte" in g.threads.REGLES  # récap de conférence reconnaissable (8 déc.)
assert "jamais « نحن »" in g.threads.REGLES and "Le dernier paragraphe porte la conclusion" not in g.threads.REGLES
assert all(code in g.threads.REGLES for code in ("✅ رسميًا |", "📄 بيان رسمي |", "🔄 ميركاتو |", "🗞️ مقال مترجم |", "🗞️ مقالات مترجمة |"))
assert "| غيّيرمو راي - ماركا |" in g.threads.REGLES and "ne garde que le média d'origine" in g.threads.REGLES  # source en ligne 1, sans chaîne
assert "🚨" not in g.threads.REGLES and '"bascule"' in g.PROMPT_TRI  # 19 déc. : jugée par le tri, étiquette posée par le code
print("OK style")

# Claude en panne : erreur rattrapable (plus de sys.exit au milieu d'un passage), threads repris plus tard
import subprocess
vrai_run, commun.subprocess.run = commun.subprocess.run, lambda *a, **k: subprocess.CompletedProcess(a, 1, "", "quota dépassé")
vrai_which, commun.shutil.which = commun.shutil.which, lambda nom: "claude"
try:
    try:
        commun.appeler_claude("x")
        raise AssertionError("ErreurClaude attendue")
    except commun.ErreurClaude as err:
        assert "quota dépassé" in str(err)

    def expire(*a, **k):
        raise subprocess.TimeoutExpired("claude", 600)
    commun.subprocess.run = expire
    try:
        commun.appeler_claude("x")
        raise AssertionError("ErreurClaude attendue")
    except commun.ErreurClaude:
        pass

    # consigne en consigne système (fichier, relu depuis le cache de Claude), données en message ; compteur par prompt
    vus = []
    def repond(cmd, **k):
        vus.append((Path(cmd[cmd.index("--append-system-prompt-file") + 1]).read_text(encoding="utf-8"), k["input"], k["env"]))
        limite = {"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": {
            "five_hour": {"utilization": 0.14, "resetsAt": 1797105600}, "seven_day": {"utilization": 0.02, "resetsAt": 1797688800}}}}
        return subprocess.CompletedProcess(cmd, 0, json.dumps(limite) + "\n" + json.dumps({"type": "result", "result": "[]", "total_cost_usd": 0.01, "usage": {
            "input_tokens": 2, "cache_read_input_tokens": 9000, "cache_creation_input_tokens": 500, "output_tokens": 40}}), "")
    commun.subprocess.run = repond
    commun.PAR_PROMPT.clear()
    def essai_libelle():
        return commun.appeler_json("ARTICLES", consigne="CONSIGNE FIXE")
    essai_libelle()
    commun.appeler_claude("y", nom="tri")
    assert vus[0][0].endswith("\n\nCONSIGNE FIXE") and vus[0][1] == "ARTICLES" and "CONSIGNE" not in vus[1][0]
    jour = commun.maintenant().strftime("%Y-%m-%d")
    assert commun.PAR_PROMPT[(jour, "test_generer_site.essai_libelle")] == [1, 2, 9000, 500, 40, 0.01], commun.PAR_PROMPT
    assert (jour, "tri") in commun.PAR_PROMPT
    assert vus[0][2] is None, "cache gardé par défaut : le tri et la rédaction relisent leur consigne"
    assert len(commun.QUOTA) == 2 and commun.QUOTA[0][1:] == (0.14, 1797105600, 0.02, 1797688800, 0.01), commun.QUOTA
    commun.QUOTA.clear()
    commun.appeler_json("z", nom="tri", cache=False)
    assert vus[2][2]["DISABLE_PROMPT_CACHING"] == "1" and "PATH" in {k.upper() for k in vus[2][2]}, "long appel unique : sans cache, reste de l'environnement gardé"
    commun.QUOTA.clear()
    # quota atteint : la vraie cause (texte du résultat) dans l'erreur, pas les compteurs du JSON
    commun.subprocess.run = lambda cmd, **k: subprocess.CompletedProcess(cmd, 1, json.dumps(
        {"type": "result", "is_error": True, "usage": {"input_tokens": 0}, "result": "You've hit your limit · resets 2pm"}), "")
    try:
        commun.appeler_claude("x")
        raise AssertionError("ErreurClaude attendue")
    except commun.ErreurClaude as err:
        assert "hit your limit" in str(err), err
    commun.PAR_PROMPT.clear()
    commun.APPELS.clear()
finally:
    commun.subprocess.run, commun.shutil.which = vrai_run, vrai_which
print("OK panne de Claude, consigne et compteur par prompt")

# graphie arabe de référence : la plus fréquente en base pour un journaliste, "noms_ar" de config.json pour un média
with tempfile.TemporaryDirectory() as d:
    db = Path(d) / "a.db"
    src = [{"lien": f"https://mm.com/{i}", "titre": f"Titre numéro {i}", "auteur": "Kiyan Sobhani", "source": "Managing Madrid",
            "pays": "us"} for i in range(4)]
    g.enregistrer([{"id": i + 1, "titre": f"عنوان {i}", "texte": "ن", "auteur_ar": ar}
                   for i, ar in enumerate(["كيان سبحاني", "كيان سبحاني", "كيان صوباني"])], src[:3], db)
    con = g.connexion(db)
    noms = g.noms_arabes(con)
    assert noms["kiyan-sobhani"] == "كيان سبحاني" and noms["managing-madrid"] == "مانيجينغ مدريد"
    pr = g.construire_prompt([{**src[3], "texte": "x"}], noms=noms)
    assert "Journal : Managing Madrid (en arabe : مانيجينغ مدريد)" in pr and "Auteur : Kiyan Sobhani (en arabe : كيان سبحاني)" in pr
    g.enregistrer([{"id": 1, "titre": "عنوان آخر", "texte": "ن", "auteur_ar": "كيان سوبهاني"}], src[3:], db)  # autre graphie de Claude
    assert con.execute("SELECT auteur_ar FROM articles ORDER BY id DESC").fetchone()[0] == "كيان سبحاني"
    con.close()
# carnet : la première graphie d'une personne citée est gardée, puis redonnée à Claude ; une graphie absente du texte ne l'est pas
with tempfile.TemporaryDirectory() as d:
    db = Path(d) / "a.db"
    for i, (ar, texte) in enumerate((("فلوريان فيرتز", "فيرتز"), ("فلوريان فيرتس", "فيرتس"), ("فلوريان", "ن"))):
        g.enregistrer([{"id": 1, "titre": f"عنوان {i}", "texte": texte, "noms": {"Florian Wirtz" if i < 2 else "Jan Absent": ar, "عربي": "عربي"}}],
                      [{"lien": f"https://a.es/{i}", "titre": "T", "auteur": "", "source": "AS"}], db)
    con = g.connexion(db)
    assert [tuple(l) for l in con.execute("SELECT nom, ar FROM graphies")] == [("florian-wirtz", "فلوريان فيرتز"), ("wirtz", "فيرتز")]
    pr = g.construire_prompt([{"source": "AS", "auteur": "", "titre": "T", "texte": "El Madrid sigue a Wirtz"}], noms=g.noms_arabes(con))
    assert "Noms déjà écrits : Wirtz = فيرتز\nTitre" in pr
    con.close()
_n = {"blanco": "ا", "david-bernabeu": "ب", "jose-mourinho": "ت", "olise": "ج", "michael-olise": "د", "rodri": "خ"}
_c = lambda t: [x.split(" = ")[0] for x in g.noms_cites(t, _n)]
assert _c("el equipo blanco") == [] and _c("Marca Blanco") == ["Blanco"]
assert _c("El Bernabéu") == [] and _c("firma David Bernabéu") == ["David Bernabeu"]  # le stade n'est pas l'auteur
assert _c("Michael Olise, José Mourinho y Rodri") == ["Rodri"]  # Olise et Mourinho : fixés ailleurs
# 31 déc. : « فابريتسيو رومانو » sur son canal, « فابريزيو » quand un autre média le citait
assert all(f"{n} = {g.CONFIG['noms_ar'][n]}" in g.threads.REGLES for n in [*commun.JOURNALISTES, "Michael Olise"])  # Olise : 4 graphies
print("OK noms arabes")

# page refusée et flux trop court : l'article récent attend le passage suivant (ni rédigé, ni marqué comme vu)
from datetime import datetime, timedelta
recent, vieux = commun.maintenant().isoformat(timespec="seconds"), (commun.maintenant() - timedelta(hours=7)).isoformat(timespec="seconds")
bloque = {"illisible": True, "texte": "x" * 700, "publie": recent}
assert g.a_reessayer(bloque) and not g.a_reessayer({**bloque, "publie": vieux})  # 7 h plus tard : on se contente du flux
assert not g.a_reessayer({**bloque, "texte": "x" * 1500}) and not g.a_reessayer({**bloque, "illisible": False})
assert not g.a_reessayer({**bloque, "publie": None})
# page du club pas encore publiée : pas de date (entraînement du 7 déc., lu vide, jamais relu) : relue, quel que soit son titre
assert g.a_reessayer({"officiel": True, "titre": "El Real Madrid prepara el partido", "texte": "", "publie": None})
assert g.a_reessayer({"officiel": True, "titre": "Noticias del Real Madrid | Web Oficial", "texte": "", "publie": None})
# séance du club : page provisoire relue jusqu'au vrai compte rendu, jamais publiée avant (1er janv. : provisoire après 6 h 30)
_s = {"officiel": True, "lien": "https://www.realmadrid.com/es-ES/noticias/futbol/primer-equipo/entrenamientos/el-equipo-se-esta-entrenando-05-12-2026",
      "titre": "El equipo se está entrenando", "texte": "x" * 300, "publie": recent, "galerie": ["https://x/1.jpg"]}
assert g.a_reessayer(_s) and g.a_reessayer({**_s, "publie": vieux})
assert not g.a_reessayer({**_s, "titre": "Último entrenamiento antes del partido contra el Athletic Club"})
assert g.a_reessayer({**_s, "titre": "Sesión en marcha", "publie": vieux, "galerie": []})  # autre titre provisoire : pas de galerie, pas de tweet
assert not g.a_reessayer({**_s, "lien": "https://www.realmadrid.com/es-ES/noticias/club/comunicados/x"})  # pas une séance
# vrai titre mais galerie en cours de remplissage (8 déc. : 3 photos tweetées sur 11) : relue tant que modifiée depuis < 30 min
_vrai = {**_s, "titre": "Último entrenamiento antes de viajar a Londres"}
assert g.a_reessayer({**_vrai, "modifie": commun.maintenant() - timedelta(minutes=10)})
assert not g.a_reessayer({**_vrai, "modifie": commun.maintenant() - timedelta(minutes=40)})
assert g.a_reessayer({**_vrai, "modifie": commun.maintenant() - timedelta(minutes=10), "publie": vieux})  # séance tardive : même attente
# conférence sur le site du club : page créée avant et complétée pendant ; attend d'être longue et stable depuis 15 min
_conf = {"officiel": True, "lien": "https://www.realmadrid.com/es-ES/noticias/futbol/primer-equipo/ruedas-de-prensa/mourinho-20-11-2026",
         "texte": "x" * 6000, "publie": recent, "modifie": commun.maintenant() - timedelta(minutes=20)}
assert not g.a_reessayer(_conf)  # complète et stable : rédigée
assert g.a_reessayer({**_conf, "texte": "x" * 800})  # presque vide
assert g.a_reessayer({**_conf, "modifie": commun.maintenant() - timedelta(minutes=5)})  # encore complétée
assert not g.a_reessayer({**_conf, "texte": "x" * 800, "publie": vieux})  # au bout de 6 h : rédigée telle quelle
assert not g.a_reessayer({**_conf, "lien": "https://www.realmadrid.com/es-ES/noticias/club/comunicados/x", "texte": "x" * 800})  # communiqué : tout de suite
_actu = "https://www.realmadrid.com/es-ES/noticias/futbol/primer-equipo/actualidad/mourinho-iguala-a-leo-beenhakker-28-11-2026"
assert not g.a_reessayer({**_conf, "lien": _actu, "texte": "x" * 800})  # actualité, pas une conférence (retenue 28 nov.)
# tirage au sort : la presse attend 30 min la page du club et son visuel (5 déc.) ; le club part tout de suite
_tirage = {"titre": "Ávila-Real Madrid y Zaragoza- Barça", "resume": "El sorteo de la Copa del Rey...", "texte": "x" * 3000, "publie": recent}
assert g.a_reessayer(_tirage) and not g.a_reessayer({**_tirage, "publie": (commun.maintenant() - timedelta(minutes=40)).isoformat(timespec="seconds")})
assert not g.a_reessayer({**_tirage, "officiel": True, "lien": "https://www.realmadrid.com/es-ES/noticias/futbol/primer-equipo/actualidad/sorteo-16avos-04-12-2026"})
assert not g.a_reessayer({**_tirage, "resume": "Mourinho habla del partido", "titre": "Previa"})
# récapitulatif de la conférence d'après-match tiré du direct de Marca (28 nov.) : texte déjà extrait, type conférence au tri,
# et il remplace la page de conférence du club
import conference as _c
_recap = {"cle": "https://www.marca.com/x-directo.html#link-2", "lien": "https://www.marca.com/x-directo.html#link-2",
          "titre": "Mourinho, en rueda de prensa tras el partido", "resume": "r", "source": "Marca", "texte_flux": "T" * 5000,
          "recap": True, "officiel": False, "publie": commun.maintenant().isoformat(timespec="seconds")}
assert g.texte_complet(dict(_recap)) == "T" * 5000, "la page entière (tout le direct du match) n'est jamais relue"
_vrai_secours, g.lire_page_secours = g.lire_page_secours, lambda u, une_fois=True: "<p>" + "Respuesta. " * 30 + "</p>"
try:  # article de la conférence lié depuis le direct (6 déc.) : sans texte du direct, sa page est lue
    assert "Respuesta." in g.texte_complet(dict(_recap, texte_flux="", type="conference"))
finally:
    g.lire_page_secours = _vrai_secours
_club = {**_conf, "cle": _conf["lien"], "titre": "Mourinho: “Ha faltado frescura física”", "publie": commun.maintenant().isoformat(timespec="seconds")}
_autre = {"cle": "https://as.com/a", "lien": "https://as.com/a", "titre": "Otra", "officiel": False}
_vrai_recap, _vrai_attendre = _c.recap, _c.attendre_recap
with tempfile.TemporaryDirectory() as _tmp:
    try:
        _c.attendre_recap = lambda utc=None: False
        _c.recap = lambda utc: [dict(_recap)]  # tiré du registre du direct (testé dans test_conference)
        _items = [dict(_club), dict(_autre)]
        assert [x["cle"] for x in g.recaps_conference(_items, Path(_tmp) / "a.db")] == [_recap["cle"]]
        assert [x["cle"] for x in _items] == ["https://as.com/a"], "conférence du club laissée au récapitulatif du direct"
        _c.recap = lambda utc: []  # pas de récapitulatif du direct : le club reste le repli
        _items = [dict(_club)]
        assert g.recaps_conference(_items, Path(_tmp) / "a.db") == [] and len(_items) == 1
        _c.attendre_recap = lambda utc=None: True  # direct en cours : le club attend, sans être marqué vu
        _items = [dict(_club)]
        assert g.recaps_conference(_items, Path(_tmp) / "a.db") == [] and _items == []
        _c.attendre_recap = lambda utc=None: False
        # récapitulatif déjà en base : le registre n'est plus relu, et le club reste sauté
        _con = sqlite3.connect(Path(_tmp) / "a.db")
        _con.execute("CREATE TABLE IF NOT EXISTS articles (lien TEXT, date TEXT)")
        _con.execute("INSERT INTO articles (lien, date) VALUES (?, ?)", (_recap["lien"], commun.maintenant().isoformat(timespec="seconds")))
        _con.commit()
        _con.close()
        _c.recap = lambda utc: (_ for _ in ()).throw(AssertionError("registre relu"))
        _items = [dict(_club)]
        assert g.recaps_conference(_items, Path(_tmp) / "a.db") == [] and _items == []
    finally:
        _c.recap, _c.attendre_recap = _vrai_recap, _vrai_attendre
# déclarations de l'adversaire (flux de Marca de son équipe, 28 nov.) : toute citation, avant comme après le match ; la rédaction
# juge sur le texte qui parle et de quoi (Arrasate, 12 déc. : conférence rejetée faute du mot « Madrid » dans le titre)
import calendrier as _cal
import feedparser as _fp
import time as _time
_maint = commun.maintenant().replace(microsecond=0)
_ko = _maint - timedelta(hours=3)  # coup d'envoi il y a 3 h
_gm = lambda d: _time.gmtime(d.replace(tzinfo=timezone.utc).timestamp())
_entrees = [{"title": 'Quique: "Las cosas es imposible que sucedan si no las sueñas"', "link": "https://marca.com/q", "summary": "El técnico",
             "published_parsed": _gm(_ko + timedelta(hours=1))},
            {"title": 'Quique: "Mañana un partido bonito"', "link": "https://marca.com/avant", "summary": "Sobre su equipo",
             "published_parsed": _gm(_ko - timedelta(hours=1))},
            {"title": 'Quique: "El Bernabéu impone"', "link": "https://marca.com/avant-real", "summary": "",
             "published_parsed": _gm(_ko - timedelta(hours=2))},
            {"title": "Toni Martínez rompe su sequía", "link": "https://marca.com/sans-citation", "summary": "Madrid",
             "published_parsed": _gm(_ko + timedelta(hours=1))}]
_vrais_adv = (_cal.FICHIER, _fp.parse)
with tempfile.TemporaryDirectory() as _tmp:
    try:
        _cal.FICHIER = Path(_tmp) / "matchs.json"
        _cal.FICHIER.write_text(json.dumps([{"match": "Athletic Club vs Real Madrid", "debut": _ko.isoformat(), "heure_fixee": True,
                                                "flux": {"Marca": "https://e00-marca.uecdn.es/rss/futbol/athletic.xml",
                                                         "AS": "https://feeds.as.com/mrss-s/list/as/site/as.com/tag/athletic_a/"}}]),
                                encoding="utf-8")
        _lus = []
        # AS en 2e source (2 déc.) : son tag mêle les propos du Real (Mourinho écarté) ; un flux figé est signalé (table echecs)
        _as = [{"title": 'Iñaki Williams: "Hemos sufrido"', "link": "https://as.com/as-x", "summary": "", "published_parsed": _gm(_ko + timedelta(hours=1))},
               {"title": 'El recado de Mourinho a Sánchez Flores: "Siglo XVIII"', "link": "https://as.com/mou", "summary": "",
                "published_parsed": _gm(_ko + timedelta(hours=1))},
               {"title": 'Iñaki Williams: "Partido duro"', "link": "https://as.com/vieux", "summary": "", "published_parsed": _gm(_ko - timedelta(days=9))}]
        _flux = {"https://e00-marca.uecdn.es/rss/futbol/athletic.xml": _entrees,
                 "https://feeds.as.com/mrss-s/list/as/site/as.com/tag/athletic_a/": [_as[0], _as[1]]}
        _fp.parse = lambda url: _lus.append(url) or type("F", (), {"entries": _flux[url]})()
        _adv = g.declarations_adversaire(_maint, Path(_tmp) / "a.db")
        assert sorted(x["lien"] for x in _adv) == ["https://as.com/as-x", "https://marca.com/avant", "https://marca.com/avant-real", "https://marca.com/q"], _adv
        assert _lus == list(_flux) and all(x["adversaire"] == "Athletic Club" for x in _adv)
        assert {x["lien"]: x["source"] for x in _adv}["https://as.com/as-x"] == "AS"
        _flux["https://feeds.as.com/mrss-s/list/as/site/as.com/tag/athletic_a/"] = [_as[2]]
        g.declarations_adversaire(_maint, Path(_tmp) / "a.db")
        _cx = sqlite3.connect(Path(_tmp) / "a.db")
        _pannes = [r[0] for r in _cx.execute("SELECT envoi FROM echecs")]
        _cx.close()
        assert _pannes == ["Flux AS de Athletic Club"], _pannes
        # Marca figé, AS vivant : rien au tableau de bord ; les deux figés : les deux signalés
        _flux["https://e00-marca.uecdn.es/rss/futbol/athletic.xml"] = [_as[2]]
        _flux["https://feeds.as.com/mrss-s/list/as/site/as.com/tag/athletic_a/"] = [_as[0]]
        g.declarations_adversaire(_maint, Path(_tmp) / "a.db")
        _cx = sqlite3.connect(Path(_tmp) / "a.db")
        assert [r[0] for r in _cx.execute("SELECT envoi FROM echecs")] == []
        _cx.close()
        _flux["https://feeds.as.com/mrss-s/list/as/site/as.com/tag/athletic_a/"] = [_as[2]]
        g.declarations_adversaire(_maint, Path(_tmp) / "a.db")
        _cx = sqlite3.connect(Path(_tmp) / "a.db")
        assert sorted(r[0] for r in _cx.execute("SELECT envoi FROM echecs")) == ["Flux AS de Athletic Club", "Flux Marca de Athletic Club"]
        _cx.close()
        _flux["https://e00-marca.uecdn.es/rss/futbol/athletic.xml"] = _entrees
        assert g.declarations_adversaire(_maint + timedelta(hours=30), Path(_tmp) / "a.db") == [], "plus de 24 h après le match"
        _cx = sqlite3.connect(Path(_tmp) / "a.db")
        assert [r[0] for r in _cx.execute("SELECT envoi FROM echecs")] == [], "pannes des flux effacées après la fenêtre du match"
        _cx.close()
        # déclarations des joueurs (2 déc.) : interviews retranscrites dans les directs du match, orateur sûr seulement
        _apres = _ko + timedelta(hours=2)
        # date du direct = jour du passage testé (le code ne lit que les directs du jour ou de la veille ; écrite en dur, le test cassait le 4 déc.)
        _m_url = f"https://www.marca.com/futbol/laliga-ea-sports/athletic-r-madrid/{_ko + timedelta(hours=2, minutes=30):%Y/%m/%d}/01-directo.html"
        _as_url = "https://as.com/futbol/primera/athletic-real-madrid-en-directo-f202612-d/"
        _pages = {conference.LISTE_MARCA: _m_url, conference.LISTE_AS: _as_url}
        _vrais_j = (commun.lire_page, conference.entrees_marca, conference.entrees_direct)
        try:
            commun.lire_page = lambda u: _pages.get(u, u)
            conference.entrees_marca = lambda page, url: [
                (f"{url}#link-1", _apres, "", 'Güler , en DAZN: "Estoy muy feliz"'),
                (f"{url}#link-2", _apres, "", 'Mourinho , en Real Madrid TV: "Gran partido"'),  # entraîneur : sa conférence suffit
                (f"{url}#link-3", _apres, "", 'Roncero , en Radio Marca: "Qué golazo"')]  # pas un joueur du Real
            conference.entrees_direct = lambda page: [
                ("a", _apres, "", "“Hemos sufrido”. Iñaki Williams , capitán del Athletic Club, en Movistar"),
                ("b", _apres, "", "“Muy contento, el gol es para mi madre”. Camavinga , jugador del Real Madrid, en RMTV"),
                ("c", _apres, "", "Gran victoria del equipo, muy serio."),  # sans signature
                ("d", _ko + timedelta(minutes=30), "", "“Vamos”. Camavinga , jugador del Real Madrid, en RMTV")]  # pendant le match
            _j = g.declarations_joueurs(_ko + timedelta(hours=2, minutes=30), Path(_tmp) / "j.db")
            assert {x["lien"]: (x.get("joueur"), x.get("adversaire"), x["titre"]) for x in _j} == {
                f"{_m_url}?joueur#link-1": (True, None, 'Güler: "Estoy muy feliz"'),
                f"{_as_url}?joueur#a": (None, "Athletic Club", "Iñaki Williams: “Hemos sufrido”."),
                f"{_as_url}?joueur#b": (True, None, "Camavinga: “Muy contento, el gol es para mi madre”.")}, _j
            assert not any(conference.RECAP.search(x["lien"]) for x in _j), "jamais pris pour un récapitulatif de conférence"
            assert g.texte_complet(_j[0]).startswith("Güler (jugador del Real Madrid, en DAZN)"), "texte de l'entrée, pas la page"
            assert g.declarations_joueurs(_ko + timedelta(hours=6), Path(_tmp) / "j.db") == [], "plus de 5 h après le coup d'envoi"
            # 17 déc. : AS refuse les programmes (403) : relue par Bright Data si le quota du mois le permet, sinon rien d'AS
            _vrais_bd = (commun.quota_bright_ok, commun.bright_data)

            def _refus_as(u):
                if u == conference.LISTE_AS:
                    raise urllib.error.HTTPError(u, 403, "Forbidden", None, None)
                return _pages.get(u, u)
            try:
                commun.lire_page, commun.bright_data = _refus_as, lambda u: _pages[u]
                commun.quota_bright_ok = lambda: True
                _j2 = g.declarations_joueurs(_ko + timedelta(hours=2, minutes=30), Path(_tmp) / "j2.db")
                assert f"{_as_url}?joueur#b" in {x["lien"] for x in _j2}, "liste d'AS relue par Bright Data"
                commun.quota_bright_ok = lambda: False
                _j3 = g.declarations_joueurs(_ko + timedelta(hours=2, minutes=30), Path(_tmp) / "j3.db")
                assert not any(x["lien"].startswith(_as_url) for x in _j3), "quota bas : pas de Bright Data"
            finally:
                commun.quota_bright_ok, commun.bright_data = _vrais_bd
                commun.lire_page = lambda u: _pages.get(u, u)
            # 18 déc. : chaque requête Bright Data journalisée avec le code qui la demande (pas lire_page_secours ni sofascore)
            import contextlib
            import io
            _vrais_curl = (commun.curl, list(commun._mois_bright))
            try:
                commun.curl, commun._mois_bright[:] = (lambda *a, **k: b"<html>ok</html>"), [0]
                commun.lire_page = _refus_as
                _err = io.StringIO()
                with contextlib.redirect_stderr(_err):
                    commun.lire_page_secours(conference.LISTE_AS)
                assert f"[Bright Data] test_generer_site.<module> : {conference.LISTE_AS}" in _err.getvalue(), _err.getvalue()
            finally:
                commun.curl, commun._mois_bright[:] = _vrais_curl[0], _vrais_curl[1]
                commun.lire_page = lambda u: _pages.get(u, u)
            # photo (3 déc.) : celle du direct, sinon d'un article, seulement si la légende nomme d'abord l'orateur
            assert not g.montre("Real Madrid coach Jose Mourinho before the match", "Camavinga"), "2 déc. : Mourinho pour Camavinga"
            assert g.montre("Camavinga adelanta al Madrid tras una jugada individual de Diomande.", "Camavinga")
            assert g.montre("Antonio Rüdiger celebra su gol", "Rüdiger") and not g.montre("Rüdiger y Camavinga", "Camavinga")
            assert g.montre("Oyarzabal, durante el partido", "Oyarzabal") and not g.montre("Vinicius y Oyarzabal", "Oyarzabal")
            _fig = '<figure><img src="https://m.es/c.jpg" alt="Camavinga marca"><figcaption>Camavinga marca</figcaption></figure>'
            _og = '<meta property="og:image" content="https://as.com/r/MOU.jpg?a=1"><img alt="Real Madrid coach Jose Mourinho" src="https://as.com/r/MOU.jpg?w=1">'
            assert g.photo_principale(_og) == ("https://as.com/r/MOU.jpg?a=1", "Real Madrid coach Jose Mourinho")
            assert g.photo_principale(_fig)[0] == "https://m.es/c.jpg" and g.photo_principale("<p>rien</p>") == ("", "")
            _cv = sqlite3.connect(":memory:")
            _cv.execute("CREATE TABLE vus (cle TEXT, titre TEXT, date TEXT)")
            _cv.executemany("INSERT INTO vus VALUES (?, ?, ?)", [
                ("https://lequipe.fr/m", "Mourinho : «Camavinga s'est adapté»", "2026-12-02T23:00:00"),  # Mourinho d'abord
                ("https://fm.net/c", "Real Madrid : Eduardo Camavinga fait taire tout le monde", "2026-12-02T21:00:00"),
                ("https://marca.com/c", "Camavinga encuentra el camino del gol", "2026-12-02T19:26:00"),
                ("https://marca.com/v", "Camavinga y su gol", "2026-12-01T19:00:00")])  # avant le coup d'envoi
            _lues = []
            commun.lire_page = lambda u: _lues.append(u) or (_fig if u == "https://marca.com/c" else _og)
            assert g.photo_article(_cv, "Camavinga", datetime(2026, 12, 2, 18)) == "https://m.es/c.jpg"
            assert _lues == ["https://marca.com/c"], "le titre qui commence par lui, lu en premier"
            commun.lire_page = lambda u: _og
            assert g.photo_article(_cv, "Camavinga", datetime(2026, 12, 2, 18)) == "", "aucune légende ne le montre"
            # page refusée : relue via Bright Data (choix du 3 déc.)
            _vrai_bd = commun.bright_data
            def _refus(u):
                raise urllib.error.HTTPError(u, 403, "Forbidden", None, None)
            commun.lire_page, commun.bright_data = _refus, lambda u: _fig
            try:
                assert g.photo_article(_cv, "Camavinga", datetime(2026, 12, 2, 18)) == "https://m.es/c.jpg"
            finally:
                commun.bright_data = _vrai_bd
            # image : la photo choisie si elle existe, sinon rien, jamais la couverture générée
            _vrais_img = (t.telecharger_image, t.typefully_image)
            t.telecharger_image, t.typefully_image = (lambda u, i, lien="": ("a.jpg", b"")), (lambda n, b: "media-" + n)
            try:
                _ligne = {"article_id": 7, "galerie": "[]", "lien": f"{_as_url}?joueur#b"}
                assert t.medias_thread({**_ligne, "image": ""}) == [], "ni photo ni couverture"
                assert t.medias_thread({**_ligne, "image": "https://img.as/p.jpg"}) == ["media-a.jpg"]
                # composition probable sans image (Marca, 12 déc.) : le onze en texte seul, jamais la couverture
                _compo = {**_ligne, "lien": "https://www.marca.com/x.html", "tweet": "التشكيلة المتوقعة لريال مدريد\n\n🧤 كورتوا"}
                assert t.medias_thread({**_compo, "image": ""}) == [], "compo : pas de couverture"
                assert t.medias_thread({**_compo, "image": "https://m.es/xi.png"}) == ["media-a.jpg"]
            finally:
                t.telecharger_image, t.typefully_image = _vrais_img
        finally:
            commun.lire_page, conference.entrees_marca, conference.entrees_direct = _vrais_j
    finally:
        _cal.FICHIER, _fp.parse = _vrais_adv
# même article dans le flux ordinaire et celui de l'adversaire : l'étiquette est gardée, pas de doublon ; une opinion reste une opinion
_col = [{"lien": "r"}, {"lien": "o", "opinion": True}]
g.ajouter_adversaire(_col, [{"lien": x, "adversaire": "Osasuna"} for x in ("r", "o", "n")])
assert _col == [{"lien": "r", "adversaire": "Osasuna"}, {"lien": "o", "opinion": True}, {"lien": "n", "adversaire": "Osasuna"}], _col
assert "\nAdversaire : Osasuna\n" in g.construire_prompt([{"source": "AS", "auteur": "", "titre": "T", "texte": "x", "adversaire": "Osasuna"}])
_comm = {**_conf, "lien": "https://www.realmadrid.com/es-ES/noticias/club/comunicados/x", "titre": "Noticias del Real Madrid | Web Oficial"}
assert g.a_reessayer(_comm) and not g.a_reessayer({**_comm, "publie": vieux})  # page pas encore prête : relue au passage suivant
appels, marques = [], []
vrais = g.appeler_claude, g.marquer_vus, g.texte_complet
g.appeler_claude, g.marquer_vus = (lambda *a: appels.append(1) or "[]"), (lambda items, db: marques.extend(items))
g.texte_complet = lambda it: it.update(illisible=True) or "x" * 700
try:
    lot = [{"lien": "https://as.com/1", "titre": "Algo pasa", "auteur": "", "source": "AS - Opinion", "publie": recent}]
    assert g.traiter_lot(lot) == 0 and not appels and not marques
finally:
    g.appeler_claude, g.marquer_vus, g.texte_complet = vrais
# heure UTC partout : comparable au « now » de SQLite, sur le PC comme sur GitHub
from datetime import timezone
assert abs((commun.maintenant() - datetime.now(timezone.utc).replace(tzinfo=None)).total_seconds()) < 5
print("OK nouvel essai des pages refusées")

# un article gardé par le tri a toujours une fin : écrit, écarté avec sa raison, ou repris au passage suivant
import selection
from unittest import mock
with tempfile.TemporaryDirectory() as tmp:
    _bd, _connexion, _threads = Path(tmp) / "a.db", g.connexion, mock.MagicMock()
    _threads.quota_typefully_bas.return_value, _threads.alertes.return_value, _threads.personnes_citees.return_value = False, "", set()
    (Path(tmp) / "sortie").mkdir()
    g.marquer_vus([], _bd)  # crée la table, comme la collecte
    _art = lambda lien, source="AS - Futbol": {"cle": lien, "lien": lien, "titre": f"Titre {lien}", "resume": "", "source": source, "auteur": "", "publie": recent}
    _trier = lambda items, *a: ([it.update(type="info", _tri={}) or it for it in items], [])
    def _lire(it):
        it["illisible"] = not page
        return page
    def _passage(*flux):
        with mock.patch.object(g, "collecter", lambda *a: list(flux)), contextlib.suppress(SystemExit):  # Claude en panne : sortie en erreur
            g.main()
        con = g.connexion()
        try:
            return [lien for (lien,) in con.execute("SELECT lien FROM articles ORDER BY id")]
        finally:
            con.close()
    def _attente():
        con = g.connexion()
        try:
            return [json.loads(item) for (item,) in con.execute("SELECT item FROM attente_articles")]
        finally:
            con.close()
    with mock.patch.object(sys, "argv", ["generer_site.py"]), mock.patch.multiple(
            g, DB=_bd, BASE=Path(tmp), ALERTE=Path(tmp) / "alerte", connexion=lambda *a: _connexion(_bd), restaurer_base=lambda *a: False, threads=_threads,
            notes=mock.MagicMock(), recaps_conference=lambda items: [], declarations_adversaire=list, declarations_joueurs=list, opinions_du_plan=list,
            deja_publies=lambda *a, **k: [], suivre_match=lambda con: 0, trier=_trier, texte_complet=_lire,
            appeler_claude=lambda *a: json.dumps([{"id": 1, "titre": "ع", "texte": "ن"}])):
        # 16 déc. : article d'AS présent dans deux flux, page refusée ; son propre exemplaire le marquait comme vu, il n'est jamais revenu.
        # 28 déc. : page refusée, puis absent du flux suivant (recherche par journaliste) : jamais revenu non plus
        page = ""
        assert _passage(_art("as"), _art("as", "AS - Real Madrid")) == [] and _attente() == [_art("as")], "gardé tel que collecté"
        page = "x" * 2000
        assert _passage() == ["as"] and _passage() == ["as"], "repris sans son flux, une seule fois"
        with mock.patch.object(g, "trier", side_effect=g.ErreurClaude("panne")):
            assert _passage(_art("panne")) == ["as"]
        assert _passage() == ["as", "panne"]
        assert _passage(_art("lu")) == ["as", "panne", "lu"] and _attente() == [], "fini : rien à garder"
        # seules les opinions sont filtrées : sous le seuil, jamais rédigée ; sinon en attente de son heure, même sans note (Claude en panne)
        _opinions = {"faible": {"score": 3}, "forte": {"score": 7}, "sans note": {}}
        _melange = lambda items, *a: ([it.update(type="opinion" if it["lien"] in _opinions else "info", _tri=_opinions.get(it["lien"], {"score": 1})) or it for it in items], [])
        with mock.patch.multiple(g, trier=_melange, noter_opinions=lambda *a: None, phase=lambda: "WEEK_MODE"):
            assert _passage(*map(_art, [*_opinions, "petite info"])) == ["as", "panne", "lu", "petite info"]
        con = g.connexion()
        assert [lien for (lien,) in con.execute("SELECT lien FROM attente_opinions ORDER BY lien")] == ["forte", "sans note"] and g.deja_vu(con, "faible")
        con.close()
        # lot rédigé : un titre déjà pris, une entrée sans texte, un id illisible et un article oublié laissent une raison
        _lot = [_art(x) for x in ("écrit", "même titre", "sans texte", "id en lettres", "oublié")]
        con = g.connexion()
        selection.noter(con, [{**it, "type": "info"} for it in _lot], [], "semaine")
        _titre = "ريال مدريد يجدد عقد المدافع الشاب أليخاندرو كاستانيو حتى 2030"
        _reponses = [{"id": 1, "titre": _titre, "texte": "ن"}, {"id": 2, "titre": _titre, "texte": "ن"}, {"id": 3, "titre": "ع"}, {"id": "4", "ecarte": "x"}, None]
        with mock.patch.object(g, "appeler_claude", lambda *a: json.dumps(_reponses)):
            assert g.traiter_lot(_lot) == 1
        _raisons = lambda: [m.split(selection.ECARTE_REDACTION)[1:] for (m,) in con.execute("SELECT motif FROM decisions WHERE phase = 'semaine' ORDER BY id")]
        assert _raisons() == [[], [f"même titre qu'un article récent : {_titre}"]] + [["sans réponse de la rédaction"]] * 3, _raisons()
        # réponse illisible : lot abandonné, avec la raison ; une opinion du plan reste « perdue » pour la régie, pas « rejetée »
        con.execute("DELETE FROM decisions")
        selection.noter(con, [{**_art("illisible"), "type": "opinion"}], [], "semaine")
        con.execute("INSERT INTO plan_opinions (lien, creneau, etat) VALUES ('illisible', 'c', 'choisie')")
        con.commit()
        with mock.patch.object(g, "appeler_claude", lambda *a: "désolé"):
            assert g.traiter_lot([_art("illisible")]) == 0
        assert _raisons() == [["sans réponse de la rédaction"]] and g.deja_vu(con, "illisible")
        assert [etat for (etat,) in con.execute("SELECT etat FROM plan_opinions")] == ["choisie"]
        con.close()
print("OK une fin pour chaque article gardé")

# jeton permanent de la Page Facebook : échange du jeton court, choix de la bonne Page, refus d'un jeton qui expire
import threads as th
reponses = {"oauth/access_token": {"access_token": "LONG"},
            "me/accounts": {"data": [{"id": "1", "name": "Autre", "access_token": "A"}, {"id": "42", "name": "Peña", "access_token": "PAGE"}]},
            "debug_token": {"data": {"expires_at": 0, "scopes": ["pages_manage_posts", "pages_read_engagement"]}}}
appels = []
vrai_lire, th.graph_lire = th.graph_lire, lambda chemin, **p: appels.append((chemin, p)) or reponses[chemin]
try:
    assert th.jeton_permanent("app", "secret", "COURT", 42) == ("PAGE", "Peña")
    assert appels[0][1]["fb_exchange_token"] == "COURT" and appels[1][1]["access_token"] == "LONG" and appels[2][1]["input_token"] == "PAGE"
    for cas in ({"me/accounts": {"data": []}}, {"debug_token": {"data": {"expires_at": 1799999999, "scopes": ["pages_manage_posts"]}}},
                {"debug_token": {"data": {"expires_at": 0, "scopes": ["pages_show_list"]}}}):
        reponses_ok, reponses = reponses, {**reponses, **cas}
        try:
            th.jeton_permanent("app", "secret", "COURT", 42)
            raise AssertionError("refus attendu")
        except ValueError:
            pass
        reponses = reponses_ok
finally:
    th.graph_lire = vrai_lire
print("OK jeton Facebook permanent")

# revue des sources : même filtre que la collecte, flux en panne en haut, proposition vérifiée avant d'être recommandée
assert commun.garde({"filtre_lien": ["/cronicas/"]}, "x", "", "https://rm.com/cronicas/a", [])
assert not commun.garde({"filtre_lien": ["/cronicas/"]}, "Real Madrid", "", "https://rm.com/basket/a", ["real madrid"])
assert commun.garde({"que_le_real": True}, "x", "", "", []) and not commun.garde({}, "Barça gana", "", "", ["real madrid"])
import sources
import time
recent_t = time.gmtime(time.time() - 3600)
lus = {"https://ok.es/rss": [{"title": "El Real Madrid gana", "link": "https://ok.es/1", "published_parsed": recent_t}],
       "https://mort.es/rss": OSError("404"),
       "https://uy.com/rss": [{"title": "Peñarol gana", "link": "https://uy.com/1", "published_parsed": time.gmtime(time.time() - 20 * 86400)}],
       "https://club.es/rss": [{"title": "Baloncesto", "link": "https://club.es/basket/1", "published_parsed": recent_t}],
       "https://nouveau.es/rss": [{"title": "Mbappé marca", "link": "https://nouveau.es/1", "published_parsed": recent_t}]}
vrais_s = sources.lire_flux, sources.appeler_claude, sources.CONFIG["flux"], sources.robots_autorise
sources.lire_flux = lambda f: lus.get(f["url"], [])
sources.robots_autorise = lambda url: "invente" not in url
_prompts_s = []
sources.appeler_claude = lambda prompt, *a: _prompts_s.append(prompt) or json.dumps([{"retirer": [{"flux": "Mort - RSS", "raison": "en panne"},
                                                                                        {"flux": "Ok - RSS", "raison": "rien publié"}],
    "ajouter": [{"nom": "Nouveau", "url": "https://nouveau.es/rss", "pays": "es", "raison": "cité souvent"},
                {"nom": "Inventé", "url": "https://invente.es/rss", "pays": "es", "raison": "?"}], "remarques": "RAS"}])
_hier = (date.today() - timedelta(days=1)).isoformat()  # 7 déc. : un flux d'hier qui marche n'est pas retiré, même sur avis de Claude
sources.CONFIG["flux"] = [{"nom": "Ok - RSS", "url": "https://ok.es/rss", "pays": "es", "depuis": _hier},
                          {"nom": "Mort - RSS", "url": "https://mort.es/rss", "pays": "es", "depuis": _hier},
                          {"nom": "Club - Site", "url": "https://club.es/rss", "filtre_lien": ["/cronicas/"]},
                          {"nom": "Uy - RSS", "url": "https://uy.com/rss", "pays": "uy", "veille": True}]
try:
    with tempfile.TemporaryDirectory() as d:
        db = Path(d) / "a.db"
        g.enregistrer([{"id": 1, "titre": "عنوان", "texte": "قال في برنامج «ذا أثلتيك» على راديو ماركا و«ذا أثلتيك» و«ذا أثلتيك»"}],
                      [{"lien": "https://ok.es/1", "titre": "T", "auteur": "", "source": "Ok - RSS", "pays": "es"}], db)
        rapport = sources.revue(db)
finally:
    sources.lire_flux, sources.appeler_claude, sources.CONFIG["flux"], sources.robots_autorise = vrais_s
assert rapport.index("Mort - RSS | es | ❌ erreur") < rapport.index("Ok - RSS | es | ✅"), rapport
assert "| Ok - RSS | es | ✅ | 1 | 1 | 1 |" in rapport and "| Club - Site | - | ✅ | 1 | 0 | 0 |" in rapport  # rubriques filtrées : pas une panne
assert "| Uy - RSS (veille) | uy | ✅ | 1 | 0 | 0 |" in rapport  # veille : 20 jours sans rien sur le Real, normal and "**Mort - RSS** : en panne" in rapport
assert "→ ✅ 1 entrées, 1 sur le Real" in rapport and "invente.es/rss` → ⛔ interdit par son robots.txt" in rapport and "ذا أثلتيك (3)" in rapport
assert "**Ok - RSS**" not in rapport and "Trop récents pour être jugés (moins de 30 jours, en état de marche) : Ok - RSS (1 j)." in rapport
assert "Retirer le flux `Mort - RSS`" in rapport and "Retirer le flux `Ok - RSS`" not in rapport  # en panne : retirable même jeune
assert "ذا أثلتيك : 3 — قال في برنامج «ذا أثلتيك» على راديو ماركا" in _prompts_s[0] and "| 1 |" in _prompts_s[0].split("Ok - RSS")[1][:40]
print("OK revue des sources")
# robots.txt (7 déc.) : jokers « * » et « $ » (marcadorint.com : « Disallow: /feed/$ »), règle la plus longue, Allow à égalité
_rob = "User-agent: Googlebot\nDisallow: /\n\nUser-agent: *\nDisallow: /feed/$\nDisallow: /*/trackback/\nAllow: /prive/ouvert\nDisallow: /prive/\n"
assert not sources.robots_permet(_rob, "/feed/") and sources.robots_permet(_rob, "/feed/x") and not sources.robots_permet(_rob, "/a/b/trackback/")
assert sources.robots_permet(_rob, "/prive/ouvert/1") and not sources.robots_permet(_rob, "/prive/x") and sources.robots_permet(_rob, "/")
assert sources.robots_permet("User-agent: Googlebot\nDisallow: /\n", "/x"), "groupe d'un autre robot : pas pour nous"
print("OK revue des sources : robots.txt")

# tableau de bord : compte par jour de Madrid, pannes et brouillons remontés en blocages, page rendue sans l'API GitHub
import statut
from datetime import datetime as _dt
con = sqlite3.connect(":memory:")
t.connexion_posts(con)
con.execute("CREATE TABLE articles (id INTEGER PRIMARY KEY, date TEXT, section TEXT, journal TEXT)")
con.executemany("INSERT INTO articles (date, section, journal) VALUES (?, ?, ?)",
                [("2026-11-17T10:00:00", "actus", "Marca"), ("2026-11-16T22:30:00", "actus", "AS"),  # 23 h 30 à Madrid : hier
                 ("2026-11-16T12:00:00", "tactique", "AS")])
con.executemany("INSERT INTO posts (article_id, tweet, statut, date, typefully) VALUES (?, '', ?, ?, ?)",
                [(1, "immédiat", "2026-11-17T10:05:00", "11"), (2, "bloqué : test", "2026-11-17T10:06:00", "12"),
                 (3, "bloqué : doublon", "2026-11-17T10:07:00", "sans")])  # sans brouillon : rien à relire
t.noter(con, "Typefully", "erreur 500")
d = statut.donnees(con, _dt(2026, 11, 17, 12), [], None, Path("nulle-part"), Path("nulle-part"))
ag = {a["id"]: a for a in d["agents"]}
assert ag["redacteur"]["rangs"] == [("Hier", "2 articles rédigés"), ("Aujourd'hui", "1 article rédigé (1 actus)")], ag["redacteur"]["rangs"]
assert ag["editeur_x"]["etat"] == "bloque" and "erreur 500" in ag["editeur_x"]["blocages"][0]
assert ag["controleur"]["etat"] == "attente" and ag["sujets"]["etat"] == "demande"
assert ag["controleur"]["blocages"] == ["1 tweet mis en brouillon à relire dans Typefully (48 h)"], ag["controleur"]["blocages"]
_d = statut.donnees(con, _dt(2026, 11, 17, 12), [], None, Path("nulle-part"), Path("nulle-part"), brouillons=set())
assert {a["id"]: a for a in _d["agents"]}["controleur"]["etat"] == "ok"  # brouillon déjà publié ou supprimé dans Typefully : plus rien à relire
_d = statut.donnees(con, _dt(2026, 11, 17, 12), [], None, Path("nulle-part"), Path("nulle-part"), brouillons={12})
assert {a["id"]: a for a in _d["agents"]}["controleur"]["etat"] == "attente"
assert d["graphes"]["par_heure"]["Articles à tweeter"][11] == 1 and d["graphes"]["par_heure"]["Articles à tweeter"][14] is None  # 11 h à Madrid ; futur vide
html_statut = statut.page(d)
assert 'id="editeur_x"' in html_statut and "Panne en cours" in html_statut  # panne Typefully en tête des alertes
assert next(k for k in d["kpi"] if k["nom"] == "Quota Typefully")["valeur"] == "donnée indisponible"  # quota illisible : dit, pas de zéro
_q = statut.donnees(con, _dt(2026, 11, 17, 12), [], None, Path("nulle-part"), Path("nulle-part"), quota=(450, 1000, 900, True))
assert "450/1000" in statut.page(_q) and "Quota Typefully projeté à 90 %" in statut.page(_q)
print("OK tableau de bord")

# rangement des faits : sans jamais supprimer, seulement dans les sections de faits, le reste dans « À classer »
import faits
effectif, _, matchs, _ = faits.SECTIONS
base_c = f"# T\n\nDernier fait relu : 2\n\n## {effectif}\n- a\n- b\n\n## {matchs}\n| D | S |\n|---|---|\n| 1 | 2-0 |\n\n- bilan : 3 buts\n\n## Préférences pour les scripts\n- p"
ops = [{"n": [3], "action": "ajouter", "section": effectif, "ligne": "- c"},
       {"n": [4], "action": "ajouter", "section": matchs, "ligne": "| 9 | 1-0 |"},
       {"n": [4], "action": "remplacer", "ancienne": "- bilan : 3 buts", "ligne": "- bilan : 4 buts"},
       {"n": [5], "action": "ajouter", "section": "Inconnue", "ligne": "- x"},
       {"n": [6], "action": "remplacer", "ancienne": "- p", "ligne": "- y"},  # préférence de l'utilisateur : intouchable
       {"n": [7, 8], "action": "ecarter", "raison": "déjà connu"}]
texte_c, ranges_c, ecartes_c = faits.integrer(base_c, ops, 9)
assert "- a\n- b\n- c\n" in texte_c and "| 1 | 2-0 |\n| 9 | 1-0 |\n" in texte_c and "- bilan : 4 buts" in texte_c and "3 buts" not in texte_c
assert "## À classer\n\n- x\n- y\n\n## Préférences pour les scripts\n- p" in texte_c, texte_c
assert "Dernier fait relu : 9" in texte_c and len(ranges_c) == 5 and ecartes_c == ["n° 7 : déjà connu", "n° 8 : déjà connu"]
assert "- a" in faits.extrait(base_c) and "- p" not in faits.extrait(base_c)
try:
    faits.integrer(base_c, [{"n": [3], "action": "ajouter", "section": effectif, "ligne": "## titre glissé"}], 9)
    raise SystemExit("titre glissé : refusé")
except ValueError:
    pass
assert faits.source_officielle("- f. Sources : AS (X, 2026-11-18), Real Madrid CF (site officiel), Marca ; validé le 2026-11-20.") \
    == "- f. Source : Real Madrid CF (site officiel) ; validé le 2026-11-20."
assert faits.source_officielle("- f. Sources : AS, Real Madrid CF (site officiel).") == "- f. Source : Real Madrid CF (site officiel)."
assert faits.source_officielle("- f. Sources : AS, Marca.") == "- f. Sources : AS, Marca."
assert faits.source_officielle("- f. Sources : Real Madrid CF, AS.") == "- f. Source : Real Madrid CF (site officiel)."  # nom abrégé par Claude
# main : un fait oublié par Claude ne change rien au fichier ; sinon connaissance.md et le bilan sont écrits
with tempfile.TemporaryDirectory() as _t:
    _t = Path(_t)
    _b = sqlite3.connect(_t / "b.db")
    _b.executescript("CREATE TABLE articles (id, journal, auteur, titre_original, texte); CREATE TABLE faits (id, article_id, date, fait);"
                     "INSERT INTO articles VALUES (1, 'AS', 'X', 'T', 'corps'); INSERT INTO faits VALUES (2, 1, '2026-12-28', 'vieux'), (3, 1, '2026-12-28', 'neuf');")
    _b.close()
    (_t / "c.md").write_text(base_c, encoding="utf-8")
    vus_c = []
    _garde = (faits.CONNAISSANCE, faits.BILAN, faits.DB_PATH, faits.restaurer_base, faits.appeler_json)
    faits.CONNAISSANCE, faits.BILAN, faits.DB_PATH, faits.restaurer_base = _t / "c.md", _t / "f.json", _t / "b.db", lambda _: None
    try:
        faits.appeler_json = lambda p, *a, **k: ([], "")
        try:
            faits.main()
            raise SystemExit("fait oublié : refusé")
        except ValueError:
            assert (_t / "c.md").read_text(encoding="utf-8") == base_c and not (_t / "f.json").exists()
        faits.appeler_json = lambda p, *a, **k: (vus_c.append(p) or [ops[0]], "")
        faits.main()
        assert "neuf" in vus_c[0] and "corps" in vus_c[0] and "vieux" not in vus_c[0]
        assert "Dernier fait relu : 3" in (_t / "c.md").read_text(encoding="utf-8")
        assert json.loads((_t / "f.json").read_text(encoding="utf-8"))["ranges"] == ["c"]
        assert "1 fait rangé, 0 écarté" in statut.page(statut.donnees(con, _dt(2026, 11, 17, 12), [], None, Path("nulle-part"), _t / "f.json"))
    finally:
        faits.CONNAISSANCE, faits.BILAN, faits.DB_PATH, faits.restaurer_base, faits.appeler_json = _garde
print("OK rangement des faits")

# Veilleur : fichier de workflow invalide et autres workflows en échec ; l'ancien fichier invalide réparé ne compte plus
wfs = [{"id": 1, "name": ".github/workflows/x.yml", "path": ".github/workflows/x.yml"},
       {"id": 2, "name": "Rangement des faits", "path": ".github/workflows/faits.yml"},
       {"id": 3, "name": "Mise à jour", "path": ".github/workflows/mise_a_jour.yml"}]
run = lambda ev, c: {"event": ev, "status": "completed", "conclusion": c, "created_at": "2026-11-17T20:53:04Z"}  # noqa: E731
assert statut.alertes_workflows(wfs, {2: [run("push", "failure")]}) == ["fichier de workflow invalide : .github/workflows/x.yml (voir le courriel de GitHub)"]
assert "« Rangement des faits » en échec (2026-11-17 20:53 UTC)" in statut.alertes_workflows(wfs[1:], {2: [run("schedule", "failure"), run("schedule", "success")]})[0]
assert statut.alertes_workflows(wfs[1:], {2: [run("schedule", "success"), run("schedule", "failure")]}) == []  # réparé depuis
d = statut.donnees(con, _dt(2026, 11, 17, 12), [], None, Path("nulle-part"), Path("nulle-part"), alertes_gh=["fichier invalide"])
assert "fichier invalide" in {a["id"]: a for a in d["agents"]}["veilleur"]["blocages"]
print("OK Veilleur des workflows")

# revue des sources : décisions cochées appliquées à config.json, et seulement elles
conf_t = {"flux": [{"nom": "A", "url": "https://a.es/rss"}, {"nom": "B", "url": "https://b.es/rss"}], "noms_ar": {"A": "أ"}}
corps_t = """## Décisions
- [x] Retirer le flux `A`
- [ ] Retirer le flux `B`
- [X] Ajouter le flux `{"nom": "C", "url": "https://c.it/rss", "pays": "it", "autorisation": true}`
- [x] Ajouter le flux `{"nom": "D", "url": "ftp://d"}`
- [x] Ajouter le flux `{"nom": "B2", "url": "https://b.es/rss"}`
- [x] Ajouter la graphie `{"C": "سي", "A": "autre"}`
- [x] Retirer le flux `Z`
- [x] Corriger la publication `X n° 8, article 12` : retirer
- [ ] Corriger la publication `X n° 9, article 13` : écrire « اهتمام »"""
nouvelle, res = sources.appliquer(corps_t, conf_t)
assert [f["nom"] for f in nouvelle["flux"]] == ["B", "C"] and nouvelle["flux"][1] == {"nom": "C", "url": "https://c.it/rss", "pays": "it", "depuis": date.today().isoformat()}  # jamais d'autorisation
assert nouvelle["noms_ar"] == {"A": "أ", "C": "سي"} and conf_t["flux"][0]["nom"] == "A"  # graphie existante gardée ; l'original intact
assert len(res) == 7 and "déjà suivi" in res[3] and "Z : déjà absent" in res[-2], res
assert res[-1] == "- ✏️ à corriger à la main : X n° 8, article 12 (retirer)", res  # case de l'audit : rappel seulement, non cochée ignorée
from unittest import mock
html_t = '<head><link rel="alternate" type="application/rss+xml" href="/uploads/feed.xml"></head>'
with mock.patch("urllib.request.urlopen", side_effect=OSError):
    assert sources.decouvrir("https://x.es/") == ""
reponse_t = mock.MagicMock()
reponse_t.__enter__.return_value.read.return_value = html_t.encode()
with mock.patch("urllib.request.urlopen", return_value=reponse_t), mock.patch.object(sources, "sante", return_value={"etat": "✅", "entrees": 3, "real": 2}):
    prop_t = {"nom": "X", "url": "", "site": "https://x.es/"}
    assert sources.verifier(prop_t) == "✅ 3 entrées, 2 sur le Real" and prop_t["url"] == "https://x.es/uploads/feed.xml"
assert sources.appliquer("rien de coché", conf_t) == (conf_t, [])
d_rev = "\n".join(sources.modifications({"retirer": [{"flux": sources.CONFIG["flux"][0]["nom"]}]}, []))
assert sources.appliquer(d_rev.replace("- [ ]", "- [x]"), sources.CONFIG)[0]["flux"] == sources.CONFIG["flux"][1:]  # aller-retour
print("OK revue des sources : décisions appliquées")

# calendrier : page du site officiel (chaque match deux fois), 5 prochains ; règle « match en cours » de 0 à 2 h 30 après le coup d'envoi
import calendrier
obj = lambda nom, d, fixe: _ev("La Liga", nom, d, fixe, sem="13")  # noqa: E731
page = _page_club(*[obj("Real Madrid vs PSV", "2026-11-24T20:00:00", True)] * 2, obj("Real Madrid vs Celta de Vigo", "2026-11-21T20:00:00", True),
                  obj("Real Madrid vs Osasuna", "2026-12-13T00:00:00", False), obj("Getafe vs Real Madrid", "2026-11-01T20:00:00", True),
                  {"title": "Entrenamiento", "dateTime": "2026-11-22T10:00:00.000Z", "dateTxt": "Sábado, 22 nov, 11:00 h", "tv": None})
pm = calendrier.prochains(page, datetime(2026, 11, 21, 8))
assert [m["match"] for m in pm] == ["Real Madrid vs Celta de Vigo", "Real Madrid vs PSV", "Real Madrid vs Osasuna"] and not pm[2]["heure_fixee"], pm
# 7 déc. : lu par nom de champ, quel que soit le format des autres (virgules du « dateTxt », ordre des champs)
_virgules = dict(obj("Real Madrid vs Celta de Vigo", "2026-11-21T20:00:00", True), dateTxt="Sábado, 21 nov, 21:00 h")
assert [m["match"] for m in calendrier.prochains(_page_club(dict(reversed(list(_virgules.items())))), datetime(2026, 11, 21, 8))] == ["Real Madrid vs Celta de Vigo"]
try:
    calendrier.prochains('"description":{"plaintext":"Real Madrid vs PSV"}', datetime(2026, 11, 21))
    raise AssertionError("page sans bloc JSON acceptée")
except ValueError:
    pass  # structure changée : signalée, pas une liste vide
# compétition, journée ou tour, stade (post du jour de match, 5 déc.)
_complet = _ev("La Liga", "Athletic Club vs Real Madrid", "2026-12-06T15:15:00", sem="15", stade="San Mamés")
_copa = dict(_complet, competition={"name": "Copa del Rey"}, week="Dieciseisavos de final", description={"plaintext": "Real Ávila vs Real Madrid"},
             dateTime="2026-12-17T15:15:00.000Z")
_pm = calendrier.prochains(_page_club(_complet, _copa), datetime(2026, 12, 5))
assert _pm[0] == {"match": "Athletic Club vs Real Madrid", "debut": "2026-12-06T15:15:00", "heure_fixee": True, "competition": "La Liga",
                  "journee": "15", "tour": None, "stade": "San Mamés"}, _pm
assert _pm[1]["journee"] is None and _pm[1]["tour"] == "Dieciseisavos de final" and _pm[1]["competition"] == "Copa del Rey"
with tempfile.TemporaryDirectory() as d:
    ancien, calendrier.FICHIER = calendrier.FICHIER, Path(d) / "matchs.json"
    assert calendrier.match_en_cours(datetime(2026, 11, 21, 20, 30)) == ""  # pas de fichier : pas de règle
    calendrier.FICHIER.write_text(json.dumps(pm), encoding="utf-8")
    regle = calendrier.match_en_cours(datetime(2026, 11, 21, 21, 10))
    assert "Celta" in regle and "21:00" in regle and "mi-temps" in regle, regle
    assert "supporter du Real Madrid" in regle and "Pendant tout le match" in regle and "aucun jugement négatif" in regle and "résultat final" in regle and "critique du Real" in regle, regle
    assert calendrier.match_en_cours(datetime(2026, 11, 21, 19, 59)) == calendrier.match_en_cours(datetime(2026, 11, 21, 22, 30)) == ""
    assert calendrier.match_en_cours(datetime(2026, 12, 13, 1)) == ""  # heure pas encore fixée : date seule, pas de fenêtre
    # suivi en direct (Sofascore) : état noté à chaque changement ; début, buts, rouges, mi-temps, fin, chacun une seule fois
    import match as mt
    import subprocess
    coup_envoi = datetime(2026, 11, 21, 20, tzinfo=timezone.utc).timestamp()
    def evt(code, typ, desc, sd=None, se=None, debut=coup_envoi):  # forme des événements de l'API Sofascore
        e = {"id": 77, "startTimestamp": int(debut), "status": {"code": code, "type": typ, "description": desc},
             "homeTeam": {"id": 2829, "name": "Real Madrid"}, "awayTeam": {"id": 2821, "name": "Celta Vigo"},
             "tournament": {"uniqueTournament": {"id": 8}}}
        if sd is not None:
            e["homeScore"], e["awayScore"] = {"current": sd}, {"current": se}
        return e
    def but(i, minute, nom, h, a, classe="regular", ar=None):
        p = {"name": nom, **({"fieldTranslations": {"nameTranslation": {"ar": ar}}} if ar else {})}
        return {"id": i, "incidentType": "goal", "incidentClass": classe, "time": minute, "player": p, "homeScore": h, "awayScore": a}
    sofa, appels_sofa = {"next": [evt(0, "notstarted", "Not started")], "last": [], "incidents": []}, []
    def faux_sofascore(chemin):
        appels_sofa.append(chemin)
        if sofa.get("panne"):
            raise subprocess.CalledProcessError(22, "curl")
        if chemin.endswith("/incidents"):
            assert chemin == "event/77/incidents", chemin
            return {"incidents": sofa["incidents"]}
        if chemin.endswith(("/statistics", "/lineups")):  # chiffres de mi-temps et de fin : testés à part
            return {}
        return {"events": sofa[chemin.split("/")[3]]}
    textes = lambda: [c["platforms"]["x"]["posts"][0]["text"] for c in envois]  # noqa: E731
    cs = sqlite3.connect(":memory:")
    envois = []
    vrai = (mt.sofascore, calendrier.appeler_claude, t.typefully_api, t.reglage)
    mt.sofascore = faux_sofascore
    calendrier.appeler_claude = lambda *a: "سيلتا فيغو"
    t.typefully_api = lambda chemin, corps=None: (envois.append(corps), {"id": len(envois)})[1]
    t.reglage = lambda cle: "k"
    vrai_direct = (calendrier.direct_actif, calendrier.DIRECT)
    calendrier.direct_actif, calendrier.DIRECT = (lambda: False), Path(d) / "direct.json"
    vrai_archive, calendrier.ARCHIVE = calendrier.ARCHIVE, Path(d) / "brut"
    try:
        assert calendrier.suivre_match(cs, datetime(2026, 11, 21, 19, 50)) == 0 and not appels_sofa  # avant le coup d'envoi : rien lu
        assert not cs.execute("SELECT name FROM sqlite_master WHERE name = 'suivi_match'").fetchone()
        assert calendrier.suivre_match(cs, datetime(2026, 11, 21, 20, 1)) == 0 and appels_sofa == ["team/2829/events/next/0"]  # pas commencé
        calendrier.direct_actif = lambda: True  # suivi dédié en cours : aucune lecture de Sofascore (Bright Data) en double
        assert calendrier.suivre_match(cs, datetime(2026, 11, 21, 20, 2)) == 0 and appels_sofa == ["team/2829/events/next/0"]
        calendrier.direct_actif = lambda: False
        sofa["next"] = [evt(0, "notstarted", "Not started", debut=coup_envoi + 7 * 86400), evt(6, "inprogress", "1st half", 0, 0)]
        assert calendrier.suivre_match(cs, datetime(2026, 11, 21, 20, 5)) == 1 and "انطلاق المباراة" in textes()[-1]
        assert calendrier.suivre_match(cs, datetime(2026, 11, 21, 20, 10)) == 0  # rien de neuf
        sofa["next"] = [evt(6, "inprogress", "1st half", 0, 1)]
        sofa["incidents"] = [but(1, 6, "Pablo Durán", 0, 1, ar="بابلو دوران"),
                             {"id": 5, "incidentType": "card", "incidentClass": "yellow", "time": 20, "isHome": True, "player": {"name": "X"}}]
        assert calendrier.suivre_match(cs, datetime(2026, 11, 21, 20, 15)) == 1  # carton jaune : pas de tweet
        assert textes()[-1].startswith("⚽ هدف لـسيلتا فيغو") and "بابلو دوران 6'" in textes()[-1] and "ريال مدريد 0 - 1 سيلتا فيغو" in textes()[-1]
        assert "\n\nسيلتا فيغو يفتتح التسجيل\n\n#" in textes()[-1] and "💪" not in textes()[-1], textes()[-1]  # but encaissé : constat froid
        assert "هلا مدريد! 🤍" in textes()[0]
        assert calendrier.contexte_but(1, 0, 1, 1, False, "س", 0, False, False) == "س يعادل"
        assert calendrier.contexte_but(1, 1, 1, 2, False, "س", 0, False, False) == "س يتقدم"
        assert calendrier.contexte_but(2, 0, 2, 1, False, "س", 0, False, False) == "س يقلّص الفارق"
        assert calendrier.contexte_but(0, 1, 0, 2, False, "س", 0, False, False) == "س يوسّع الفارق"
        sofa["panne"] = True
        assert calendrier.suivre_match(cs, datetime(2026, 11, 21, 20, 40)) == 0  # Bright Data refuse : repris au passage suivant
        del sofa["panne"]
        sofa["next"] = [evt(31, "inprogress", "Halftime", 0, 1)]
        assert calendrier.suivre_match(cs, datetime(2026, 11, 21, 20, 50)) == 1 and textes()[-1].startswith("⏸️ نهاية الشوط الأول")
        assert "ما زال أمامنا شوط كامل 💪" in textes()[-1]  # mené à la pause
        assert calendrier.suivre_match(cs, datetime(2026, 11, 21, 20, 55)) == 0  # mi-temps une seule fois
        # deux événements entre deux passages : partent dans l'ordre ; rouge et but de la tête vers le Real
        sofa["next"] = [evt(7, "inprogress", "2nd half", 1, 1)]
        sofa["incidents"] += [{"id": 8, "incidentType": "card", "incidentClass": "yellowRed", "time": 60, "isHome": False, "player": {"name": "Starfelt"}},
                              but(2, 66, "Jude Bellingham", 1, 1)]
        echec = [True]
        def typefully_une_panne(chemin, corps=None):
            if echec.pop() if echec else False:
                raise OSError("Typefully indisponible")
            envois.append(corps)
            return {"id": len(envois)}
        t.typefully_api = typefully_une_panne
        assert calendrier.suivre_match(cs, datetime(2026, 11, 21, 21, 20)) == 0  # 1er envoi refusé : rien n'est marqué parti
        assert calendrier.suivre_match(cs, datetime(2026, 11, 21, 21, 25)) == 2
        assert textes()[-2].startswith("🟥 بطاقة حمراء") and "Starfelt (سيلتا فيغو) 60' (إنذار ثانٍ)" in textes()[-2]
        assert "ريال مدريد في تفوق عددي 💪" in textes()[-2]  # rouge pour l'adversaire
        assert textes()[-1].startswith("⚽🔥 G" + "o" * 15 + "l\nجود! جود! جود!\n\nJude Bellingham 66'"), textes()[-1]  # égalisation à la 66e, chant
        assert "التعادل! ريال مدريد يعود في النتيجة" in textes()[-1], textes()[-1]  # contexte du but : égalisation
        sofa["next"], sofa["last"] = [], [evt(100, "finished", "Ended", 2, 1)]  # fini : passé dans events/last
        sofa["incidents"].append(but(3, 85, "Carlos Espí", 2, 1, "penalty", "كارلوس إسبي"))
        assert calendrier.suivre_match(cs, datetime(2026, 11, 21, 21, 55)) == 2  # dernier but puis fin
        assert textes()[-2].startswith("⚽🔥 G" + "O" * 108 + "L\nإسبيييي!\n\nكارلوس إسبي 85' (ركلة جزاء)"), textes()[-2]  # but de la victoire à la fin
        assert "ريمونتادا!" in textes()[-2] and "في الوقت القاتل!" in textes()[-2], textes()[-2]  # mené puis devant, à la 85e
        assert textes()[-1] == ("🏁 نهاية المباراة\n\nريال مدريد 2 - 1 سيلتا فيغو\n\nفوز ريال مدريد! هلا مدريد 🤍\n\n⚽ بابلو دوران 6' (سيلتا فيغو)"
                                "\n⚽ Jude Bellingham 66'\n⚽ كارلوس إسبي 85' (ركلة جزاء)\n\n#ريال_مدريد_سيلتا_فيغو #الليغا"), textes()[-1]
        assert calendrier.suivre_match(cs, datetime(2026, 11, 21, 22, 0)) == 0 and len(envois) == 7  # rien ne part deux fois
        assert all(c["publish_at"] == "now" for c in envois)
    finally:
        mt.sofascore, calendrier.appeler_claude, t.typefully_api, t.reglage = vrai
    suivi = cs.execute("SELECT statut, score FROM suivi_match ORDER BY rowid").fetchall()
    assert suivi == [("Not started", ""), ("1st half", "0-0"), ("1st half", "0-1"), ("Halftime", "0-1"), ("2nd half", "1-1"), ("Ended", "2-1")], suivi
    # match à l'extérieur, but contre son camp de l'adversaire : compté pour le Real d'après le score
    dehors = evt(7, "inprogress", "2nd half", 0, 1)
    dehors["homeTeam"], dehors["awayTeam"] = dehors["awayTeam"], dehors["homeTeam"]
    calendrier.appeler_claude = lambda *a: "سيلتا فيغو"
    try:
        tw = dict(calendrier.tweets_du_match(dehors, [but(9, 30, "Starfelt", 0, 1, "ownGoal")]))
    finally:
        calendrier.appeler_claude = vrai[1]
    assert calendrier.hashtags_match(dehors, "سيلتا فيغو", "ريال مدريد") == "#سيلتا_فيغو_ريال_مدريد #الليغا"
    assert calendrier.hashtags_match({"homeTeam": {"id": 2817}, "awayTeam": {"id": 2829}}, "برشلونة", "ريال مدريد") == "#برشلونة_ريال_مدريد #الكلاسيكو"
    assert calendrier.hashtags_match({"homeTeam": {}, "awayTeam": {}}, "ريال مدريد", "ب.ج") == "#ريال_مدريد_ب_ج", "compétition inconnue, ponctuation"
    assert tw["but:9"].startswith("⚽🔥 G" + "o" * 19 + "l\n\n") and "Starfelt 30' (ضد مرماه)" in tw["but:9"] and "سيلتا فيغو 0 - 1 ريال مدريد" in tw["but:9"]
    # fin de match : score du jeu, série de tirs au but à part, phrase selon ce qui a décidé du match (vrais scores Sofascore)
    calendrier.appeler_claude = lambda *a: "سيلتا فيغو"
    try:
        fin = lambda h, a, **e: dict(calendrier.tweets_du_match({**evt(120, "finished", "AP"), "homeScore": h, "awayScore": a, **e}, []))["fin"]  # noqa: E731
        ailleurs = {"homeTeam": dehors["homeTeam"], "awayTeam": dehors["awayTeam"]}
        serie = {"current": 1, "penalties": 2, "aggregated": 2}, {"current": 0, "penalties": 4, "aggregated": 2}  # Atlético-Real, 12 mars 2025
        assert "سيلتا فيغو 1 - 0 ريال مدريد\nركلات الترجيح: 2 - 4\n\nريال مدريد يحسمها بركلات الترجيح! هلا مدريد 🤍\n\n#" in fin(*serie, **ailleurs), fin(*serie, **ailleurs)
        assert "\n\nخسارة بركلات الترجيح، وسنعود أقوى 🤍\n\n" in fin(*serie)
        # cumul aller-retour : le nul 4-4 du 1er avril 2025 qualifie (5-4), une victoire peut éliminer ; sans cumul, c'est un nul
        assert "ريال مدريد 4 - 4 سيلتا فيغو\n\nريال مدريد يتأهل! هلا مدريد 🤍" in fin({"current": 4, "aggregated": 5}, {"current": 4, "aggregated": 4})
        assert "\n\nخروج مؤلم، وسنعود أقوى 🤍" in fin({"current": 1, "aggregated": 1}, {"current": 0, "aggregated": 3})
        assert "\n\nتعادل، والموسم طويل 💪" in fin({"current": 1}, {"current": 1})
        # but « sur le fil » : fin du match ou de la prolongation, pas à la 108e
        tard = {m: "في الوقت القاتل!" in dict(calendrier.tweets_du_match(evt(41, "inprogress", "1st extra", 2, 1), [but(1, 10, "X", 0, 1), but(2, 20, "Y", 1, 1), but(3, m, "Y", 2, 1)]))["but:3"]
                for m in (84, 85, 90, 108, 115)}
        assert tard == {84: False, 85: True, 90: True, 108: False, 115: True}, tard
    finally:
        calendrier.appeler_claude = vrai[1]
    # suivi en direct : le score de la série (incident « PEN ») ne devient pas celui du match
    periode = lambda texte, minute, h, a: {"incidentType": "period", "text": texte, "time": minute, "addedTime": 999, "homeScore": h, "awayScore": a}  # noqa: E731
    suivi_pen = calendrier.avec_incidents(evt(120, "finished", "AP", 1, 0), [but(1, 1, "Gallagher", 1, 0), periode("FT", 90, 1, 0), periode("ET", 120, 1, 0), periode("PEN", 999, 2, 4)])
    assert (suivi_pen["homeScore"]["current"], suivi_pen["awayScore"]["current"]) == (1, 0), suivi_pen
    # 0-1, 1-1, 2-1 (remontada), 2-2, 3-2 : le 3-2 n'est pas une 2e remontada
    calendrier.appeler_claude = lambda *a: "سيلتا فيغو"
    try:
        r = dict(calendrier.tweets_du_match(evt(7, "inprogress", "2nd half", 3, 2), [but(1, 10, "X", 0, 1), but(2, 20, "Mbappé", 1, 1),
                 but(3, 30, "Mbappé", 2, 1), but(4, 40, "X", 2, 2), but(5, 50, "Güler", 3, 2)]))
    finally:
        calendrier.appeler_claude = vrai[1]
    assert "ريمونتادا!" in r["but:3"] and "ريال مدريد يتقدم من جديد" in r["but:5"], r["but:5"]
    assert "ريال مدريد يفتتح التسجيل" in tw["but:9"] and "ثنائية" not in tw["but:9"], tw["but:9"]  # csc : pas compté au buteur
    # doublé, puis changements de la pause (même minute) regroupés ; ceux déjà partis ne sont pas republiés
    sub = lambda i, n: {"id": i, "incidentType": "substitution", "time": 46, "isHome": True, "playerIn": {"name": f"In{n}"}, "playerOut": {"name": f"Out{n}"}}
    domicile = evt(7, "inprogress", "2nd half", 2, 0)
    calendrier.appeler_claude = lambda *a: "سيلتا فيغو"
    try:
        tw = dict(calendrier.tweets_du_match(domicile, [but(1, 10, "Mbappé", 1, 0), but(2, 30, "Mbappé", 2, 0), sub(5, 1), sub(6, 2), sub(7, 3)]))
        tw2 = dict(calendrier.tweets_du_match(domicile, [sub(5, 1), sub(6, 2), sub(7, 3)], deja=["changement:5"]))
    finally:
        calendrier.appeler_claude = vrai[1]
    assert tw["but:2"].startswith("⚽🔥 وهدف ثانٍ! 🔥\nكيلياااان!") and tw["but:1"].startswith("⚽🔥 G" + "o" * 15 + "l\nكيلياااان!"), tw["but:2"]
    assert calendrier.cri_but(1, 1, 1, 2, True) == "هدددف! هيا مدريد! 🔥" and calendrier.cri_but(1, 2, 2, 2, True) == "G" + "O" * 30 + "L"
    assert calendrier.cri_but(0, 3, 1, 3, False) == "ما زال فينا نفس! 💪" and calendrier.cri_but(2, 1, 3, 1, False, 80) == "والثالث!! الليلة ليلة مدريد 🤍"
    # Osasuna 5-0 : aucun cri ne revient dans le match
    cris = [calendrier.cri_but(r, 0, r + 1, 0, False, 20 + 15 * r) for r in range(5)]
    assert len(set(cris)) == 5 and cris[-1] == "مانيتا! 🖐️🤍" and calendrier.cri_but(5, 0, 6, 0, False, 88) == "مهرجان أهداف! 🎉", cris
    assert calendrier.chant({"player": {"name": "Kylian Mbappé"}}) == "كيلياااان!" and calendrier.chant({"player": {"name": "Raúl Asencio"}}) == "Raúl Asencio!!!"
    # but sans buteur (Sofascore) : tweet tout de suite sans nom, buteur au tour suivant dans un 2e tweet, une seule fois
    sans = {"id": 11, "incidentType": "goal", "incidentClass": "regular", "time": 56, "homeScore": 1, "awayScore": 0}
    calendrier.appeler_claude = lambda *a: "سيلتا فيغو"
    try:
        t1 = dict(calendrier.tweets_du_match(evt(7, "inprogress", "2nd half", 1, 0), [sans], deja=["début"]))
        t2 = dict(calendrier.tweets_du_match(evt(7, "inprogress", "2nd half", 1, 0), [sans], deja=["début", "but:11?"]))
        t3 = dict(calendrier.tweets_du_match(evt(7, "inprogress", "2nd half", 1, 0), [{**sans, "player": {"name": "Dean Huijsen"}}],
                                             deja=["début", "but:11?"]))
    finally:
        calendrier.appeler_claude = vrai[1]
    assert t1["but:11?"].startswith("⚽🔥 G" + "o" * 23 + "l\n\n56'\n\nريال مدريد 1 - 0"), t1
    assert "?" not in t1["but:11?"] and not [k for k in t2 if k.startswith("but")], t2
    assert t3["but:11"].startswith("⚽ مسجّل الهدف: Dean Huijsen 56'\n\nريال مدريد 1 - 0 سيلتا فيغو"), t3
    assert "ريال مدريد يعزز تقدمه بفارق هدفين" in tw["but:2"] and "ثنائية!" in tw["but:2"] and "ثنائية" not in tw["but:1"], tw["but:2"]
    assert [k for k in tw if k.startswith("changement")] == ["changement:5+6+7"], list(tw)
    assert tw["changement:5+6+7"].startswith("🔄 3 تبديلات لريال مدريد 46'") and "🟢⬆️ In3\n🔴⬇️ Out3" in tw["changement:5+6+7"]
    assert list(k for k in tw2 if k.startswith("changement")) == ["changement:6+7"] and tw2["changement:6+7"].startswith("🔄 تبديلان لريال مدريد")
    # suivi dédié : incidents lus chaque minute ; statut seulement avant le coup d'envoi, après la pause et à la fin ; chaque fait une fois, dans l'ordre
    ht = {"incidentType": "period", "text": "HT", "time": 45, "addedTime": 999, "homeScore": 0, "awayScore": 1}
    changement_real = {"id": 4, "incidentType": "substitution", "time": 79, "isHome": True, "injury": True,  # celui de l'adversaire (id 3) : pas de tweet
                       "playerIn": {"name": "Carlos Espí", "fieldTranslations": {"nameTranslation": {"ar": "كارلوس إسبي"}}},
                       "playerOut": {"name": "Eduardo Camavinga"}}
    etapes = [(evt(0, "notstarted", "Not started"), []), (evt(6, "inprogress", "1st half", 0, 0), []),
              (evt(6, "inprogress", "1st half", 0, 0), []), (evt(6, "inprogress", "1st half", 0, 1), []),  # but au score, pas encore en incident
              (evt(6, "inprogress", "1st half", 0, 1), [but(1, 6, "Durán", 0, 1)]),
              (evt(6, "inprogress", "1st half", 0, 1), [but(1, 6, "Durán", 0, 1), ht]),  # mi-temps vue par l'incident « HT » seul
              (evt(7, "inprogress", "2nd half", 0, 1), [but(1, 6, "Durán", 0, 1), ht, {"id": 3, "incidentType": "substitution", "time": 46}]),  # changement de la pause : 46e
              (evt(100, "finished", "Ended", 1, 1), [but(1, 6, "Durán", 0, 1), ht, but(2, 66, "Bellingham", 1, 1), changement_real,
                                                     {"incidentType": "period", "text": "FT", "time": 90, "addedTime": 999, "homeScore": 1, "awayScore": 1}])]
    pas, horloge, appels, sauves, attentes = [0], [datetime(2026, 11, 21, 19, 58)], [], [], []
    def sofa_minute(chemin):
        appels.append(chemin)
        e, inc = etapes[min(pas[0], len(etapes) - 1)]
        return {"incidents": inc} if chemin.endswith("/incidents") else {"event": e} if chemin == "event/77" else {"events": [e]}
    def minute_suivante(secondes):
        attentes.append(secondes)
        horloge[0] += timedelta(seconds=secondes)
        pas[0] += 1
    envois.clear()
    vrai2 = (mt.sofascore, t.typefully_api, calendrier.sauver_direct)
    mt.sofascore, calendrier.sauver_direct = sofa_minute, lambda msg: sauves.append(msg)
    t.typefully_api = lambda chemin, corps=None: (envois.append(corps), {"id": len(envois)})[1]
    try:
        cles = calendrier.suivre_en_direct("2026-11-21T20:00:00", dormir=minute_suivante, horloge=lambda: horloge[0])
    finally:
        mt.sofascore, t.typefully_api, calendrier.sauver_direct = vrai2
    assert cles == ["début", "but:1", "mi-temps", "reprise", "but:2", "changement:4", "fin"] and sauves == [f"Direct : {c}" for c in cles], (cles, sauves)
    assert attentes.count(calendrier.PAUSE_MI_TEMPS) == 1, attentes  # pas de lecture pendant la mi-temps, une seule pause
    assert textes()[-4].startswith("▶️ انطلاق الشوط الثاني\n\nريال مدريد 0 - 1 سيلتا فيغو\n\nبإذن الله الشوط الثاني لنا 🤍\n\n#"), textes()[-4]  # mené, match 77
    assert len({calendrier.souhait_reprise(m, 1, 0) for m in range(3)}) == 3 and calendrier.souhait_reprise(4, 1, 1) == "يا رب يكون الهدف لنا"
    assert textes()[-2].startswith("🔄 تبديل لريال مدريد 79'") and "🟢⬆️ كارلوس إسبي" in textes()[-2] and "🔴⬇️ Eduardo Camavinga (إصابة)" in textes()[-2], textes()[-2]
    assert textes()[-1].startswith("🏁 نهاية المباراة") and len(envois) == 7  # rien ne part deux fois, arrêt à la fin
    assert appels[0] == "team/2829/events/next/0" and "team/2829/events/next/0" not in appels[1:]  # ensuite : event/77 seul
    assert appels.count("event/77/incidents") == 7, appels  # chaque minute dès le coup d'envoi
    assert appels.count("event/77") == 3, appels  # statut : coup d'envoi, reprise après la pause, fin confirmée après « FT »
    fin_direct = calendrier.lire_direct()["2026-11-21T20:00:00"]
    assert [r[1] for r in fin_direct["reperes"]] == cles and fin_direct["reperes"][1][2] == "0-1", fin_direct["reperes"]
    assert fin_direct["cles"] == cles and fin_direct["fini"] and fin_direct["fin_a"] == horloge[0].isoformat(timespec="seconds"), fin_direct
    assert not calendrier.ARCHIVE.exists(), "chaque changement de score a eu son tweet : rien gardé"
    # score changé sans tweet (but déjà parti, suivi relancé) : la réponse brute de Sofascore est gardée, une fois
    calendrier.DIRECT.write_text(json.dumps({"2026-11-21T20:00:00": {"cles": ["début", "but:1"], "fini": False}}), encoding="utf-8")
    etapes[:] = [(evt(6, "inprogress", "1st half", 0, 0), []), (evt(6, "inprogress", "1st half", 0, 1), [but(1, 6, "Durán", 0, 1)])]
    pas[0], horloge[0] = 0, datetime(2026, 11, 21, 19, 58)
    mt.sofascore, calendrier.sauver_direct = sofa_minute, lambda msg: None
    try:
        calendrier.suivre_en_direct("2026-11-21T20:00:00", dormir=minute_suivante, horloge=lambda: horloge[0])
    finally:
        mt.sofascore, calendrier.sauver_direct = vrai2[0], vrai2[2]
    gardes = list(calendrier.ARCHIVE.glob("*.json"))
    assert len(gardes) == 1 and json.loads(gardes[0].read_text(encoding="utf-8"))["incidents"][0]["id"] == 1, gardes
    calendrier.DIRECT.write_text(json.dumps({"2026-11-21T20:00:00": {"cles": ["début"], "fini": False}}), encoding="utf-8")
    calendrier.direct_actif = lambda: False
    assert calendrier.direct_a_lancer(datetime(2026, 11, 21, 19, 50)) == "2026-11-21T20:00:00"  # 15 min avant : lancé
    assert calendrier.direct_a_lancer(datetime(2026, 11, 21, 19, 40)) == ""  # trop tôt
    assert calendrier.direct_a_lancer(datetime(2026, 11, 21, 22, 40)) == "2026-11-21T20:00:00"  # suivi planté en prolongation : relancé
    calendrier.direct_actif = lambda: True
    assert calendrier.direct_a_lancer(datetime(2026, 11, 21, 20, 30)) == ""  # tourne déjà
    calendrier.direct_actif, calendrier.DIRECT = vrai_direct
    calendrier.ARCHIVE = vrai_archive
    calendrier.FICHIER = ancien
print("OK calendrier et règle pendant un match")

# direct du match (28 nov.) : décisions de la VAR et penaltys manqués, chiffres de mi-temps et de fin, fin de match de la presse
# écartée quand le direct l'a déjà publiée
import match as _mt
_e = {"homeTeam": {"id": 2829, "name": "Real Madrid"}, "awayTeam": {"id": 2885, "name": "Alavés",
      "fieldTranslations": {"nameTranslation": {"ar": "ألافيس"}}}, "status": {"type": "inprogress", "code": 7},
      "homeScore": {"current": 1}, "awayScore": {"current": 2}, "tournament": {"uniqueTournament": {"id": 8}}}
_var = [{"id": 108876, "incidentType": "varDecision", "incidentClass": "penaltyAwarded", "confirmed": False, "isHome": True,
         "time": 87, "player": {"name": "Jude Bellingham", "fieldTranslations": {"nameTranslation": {"ar": "جود بيلينغهام"}}}},
        {"id": 5, "incidentType": "varDecision", "incidentClass": "goalAwarded", "confirmed": False, "isHome": False, "time": 50},
        {"id": 6, "incidentType": "inGamePenalty", "incidentClass": "missed", "isHome": False, "time": 30, "player": {"name": "Toni Martínez"}}]
_tw = dict(calendrier.tweets_du_match(_e, _var, deja=["début"]))
assert _tw["var:108876"].startswith("📺 الفار\n\nإلغاء ركلة جزاء لـريال مدريد بعد مراجعة الفار\nجود بيلينغهام 87'\n\nكلنا مع الفريق 🤍")
assert "إلغاء هدف لـألافيس" in _tw["var:5"] and "💪" in _tw["var:5"], "but adverse refusé : bon pour le Real"
assert _tw["penalty:6"].startswith("❌ ركلة جزاء ضائعة\n\nToni Martínez (ألافيس) 30'\n\nريال مدريد ينجو")
# carton rouge du banc : extrait réel de Barça-Real (finale du 26 avril 2025, événement 13708595) ; Ancelotti y a un jaune, mis en rouge ici
_ar = lambda nom, ar: {"name": nom, "fieldTranslations": {"nameTranslation": {"ar": ar}}}  # noqa: E731
_banc = {"incidentType": "card", "incidentClass": "red", "reason": "Argument", "time": -5, "isHome": False}
_finale = {**_e, "homeTeam": {"id": 2817, **_ar("Barcelona", "برشلونة")}, "awayTeam": {"id": 2829, "name": "Real Madrid"}}
_rouges = [{**_banc, "id": 123391408, "player": _ar("Lucas Vázquez", "لوكاس فاسكيز")},
           {**_banc, "id": 123390822, "playerName": "Carlo Ancelotti", "manager": _ar("Carlo Ancelotti", "كارلو أنشيلوتي")},
           {**_banc, "id": 1, "isHome": True, "player": _ar("Raphinha", "رافينيا")},
           {**_banc, "id": 2, "time": 70, "player": _ar("Antonio Rüdiger", "أنطونيو روديغر")},
           {**_banc, "id": 123391779, "time": 120, "addedTime": 4, "reason": "Rescinded Card", "rescinded": True, "player": _ar("Jude Bellingham", "جود بيلينغهام")}]
_tw = dict(calendrier.tweets_du_match(_finale, _rouges, deja=["début"]))
assert _tw["rouge:123391408"].startswith("🟥 بطاقة حمراء\n\nلوكاس فاسكيز (ريال مدريد) من مقاعد البدلاء\n\nكلنا مع الفريق 🤍\n\n#"), _tw
assert _tw["rouge:123390822"].startswith("🟥 بطاقة حمراء\n\nكارلو أنشيلوتي (ريال مدريد) من مقاعد البدلاء\n\nكلنا مع الفريق 🤍\n\n#"), _tw
assert _tw["rouge:1"].startswith("🟥 بطاقة حمراء\n\nرافينيا (برشلونة) من مقاعد البدلاء\n\n💪\n\n#"), _tw
assert "أنطونيو روديغر (ريال مدريد) 70'\n\nريال مدريد بعشرة لاعبين" in _tw["rouge:2"], "carton sur le terrain : inchangé"
assert "rouge:123391779" not in _tw, "carton annulé (Bellingham, même match) : pas de tweet"
assert list(_tw)[:2] == ["début", "rouge:2"], "cartons du banc après les événements datés"
# chiffres : statistiques et notes Sofascore réelles (Real-Celta, 21 nov.), 2 requêtes seulement à la mi-temps et à la fin
# extrait des vraies réponses : matchs/ reste sur le PC, le test doit aussi tourner en CI
_stats = {"statistics": [
    {"period": "ALL", "groups": [{"statisticsItems": [{"key": "ballPossession", "home": "64%", "away": "36%"}, {"key": "totalShotsOnGoal", "home": "24", "away": "8"}, {"key": "shotsOnGoal", "home": "7", "away": "4"}]}]},
    {"period": "1ST", "groups": [{"statisticsItems": [{"key": "ballPossession", "home": "61%", "away": "39%"}, {"key": "totalShotsOnGoal", "home": "12", "away": "6"}, {"key": "shotsOnGoal", "home": "2", "away": "3"}]}]}]}
_compos = {"home": {"players": [{"player": {"name": "Jude Bellingham", "shortName": "J. Bellingham", "id": 991011, "fieldTranslations": {"nameTranslation": {"ar": "جود بيلينغهام"}}}, "statistics": {"rating": 8}}, {"player": {"name": "Arda Güler", "shortName": "A. Güler", "id": 1091116, "fieldTranslations": {"nameTranslation": {"ar": "أردا غولر"}}}, "statistics": {"rating": 7.9}}]},
           "away": {"players": [{"player": {"name": "Williot Swedberg", "shortName": "W. Swedberg", "id": 1126779}, "statistics": {"rating": 7.4}}, {"player": {"name": "Pablo Durán", "shortName": "P. Durán", "id": 1398524}, "statistics": {"rating": 7.2}}]}}
_vrai_sofa = _mt.sofascore
try:
    _mt.sofascore = lambda chemin: _stats if chemin.endswith("/statistics") else _compos
    _ch = calendrier.chiffres_match(1, True)
    assert _ch == "الاستحواذ: 64% - 36%\nالتسديدات: 24 - 8\nعلى المرمى: 7 - 4\n⭐ الأفضل في ريال مدريد: جود بيلينغهام (8.0)", _ch
    _mt.sofascore = lambda chemin: (_ for _ in ()).throw(OSError("refus"))
    assert calendrier.chiffres_match(1, True) == "", "Sofascore muet : le tweet part sans chiffres"
finally:
    _mt.sofascore = _vrai_sofa
_fin = dict(calendrier.tweets_du_match({**_e, "status": {"type": "finished", "code": 100}}, [], deja=["début"], chiffres="X: 1 - 2"))["fin"]
assert "\n\nX: 1 - 2\n\n#ريال_مدريد_ألافيس" in _fin
assert calendrier.chiffres_attendus({"status": {"code": calendrier.MI_TEMPS}}, []) and not calendrier.chiffres_attendus({"status": {"code": calendrier.MI_TEMPS}}, ["mi-temps"])
# fin de match de la presse : écartée quand le direct a publié la sienne (« 🏁 » à 21:55, El Español « ⏱️ » à 21:56)
_vrai_ld = calendrier.lire_direct
try:
    _cf = sqlite3.connect(":memory:")
    t.connexion_posts(_cf)
    _presse = "⏱️ نهاية المباراة | إل إسبانيول | ريال مدريد 1-2 ألافيس في برنابيو"
    calendrier.lire_direct = lambda: {"2026-11-28T20:00:00": {"cles": ["début", "fin"], "fin_a": commun.maintenant().isoformat(timespec="seconds")}}
    assert t.controler_post(_cf, 1, _presse) == ["doublon de la fin de match du direct"]
    calendrier.lire_direct = lambda: {}
    assert t.controler_post(_cf, 1, _presse) == [], "pas de direct : la presse donne la fin"
finally:
    calendrier.lire_direct = _vrai_ld
print("OK direct du match : VAR, chiffres, fin")
# flux de l'adversaire cherchés à la revue du lundi (7 déc. : tag AS deviné d'Arsenal mort, le bon était arsenal_fc_a)
import time as _tm
_maintenant = _tm.time()
_art = lambda titre, jours: {"title": titre, "summary": "", "published_parsed": _tm.gmtime(_maintenant - jours * 86400)}
_web = {calendrier.AS_TAG.format("arsenal_a"): [_art("Guardiola y Arteta", 2500)],  # vieux de 7 ans
        calendrier.AS_TAG.format("arsenal_fc_a"): [_art("El Arsenal recibe al Madrid", 0.2)],
        calendrier.MARCA_EQUIPE.format("arsenal"): [_art("Arteta (Arsenal): \"Será duro\"", 0.1)],
        calendrier.AS_TAG.format("avila_a"): [_art("El Real Ávila sueña", 55)]}
_lire = lambda url: type("F", (), {"entries": _web.get(url, [])})()
assert calendrier.flux_adversaire("Arsenal", _lire, lambda: _maintenant) == {
    "AS": calendrier.AS_TAG.format("arsenal_fc_a"), "Marca": calendrier.MARCA_EQUIPE.format("arsenal")}
assert calendrier.flux_adversaire("Real Ávila", _lire, lambda: _maintenant) == {}, "flux figé depuis 55 jours : rien"
# mot générique écarté (« real_a » serait le Real Madrid) ; Deportivo trouvé par son premier mot
assert calendrier.AS_TAG.format("real_a") not in calendrier.adresses_adversaire("Real Ávila")["AS"]
assert calendrier.AS_TAG.format("deportivo_a") in calendrier.adresses_adversaire("Deportivo de A Coruña")["AS"]
# tag frais mais d'un autre club (aucun article ne le nomme) : écarté
_web[calendrier.AS_TAG.format("getafe_a")] = [_art("El Leganés gana", 0.1)]
assert calendrier.flux_adversaire("Getafe", _lire, lambda: _maintenant) == {}
print("OK flux de l'adversaire")

# compte Marca (9 déc.) : cookie envoyé à marca.com seulement ; chronique coupée par le mur -> illisible et notée pour la régie
import os
import sqlite3 as _sq
import urllib.request as _ur
_vu, _vrai_open = {}, _ur.urlopen
_ur.urlopen = lambda req, timeout=30: _vu.update({req.full_url: req.get_header("Cookie")})
os.environ["MARCA_COOKIE"] = "REGMARCA=x"
try:
    for _u in ("https://www.marca.com/a.html", "https://as.com/b", "https://evilmarca.com/c", "http://www.marca.com/d"):
        commun.ouvrir(_u)
    # ni un faux domaine en « …marca.com » ni une adresse en clair ne reçoivent le cookie
    assert _vu == {"https://www.marca.com/a.html": "REGMARCA=x", "https://as.com/b": None, "https://evilmarca.com/c": None,
                   "http://www.marca.com/d": None}, _vu
    _ur.urlopen = lambda req, timeout=30: _vu.update(r=req)
    commun.ouvrir("https://www.marca.com/a.html")
    _suite = _ur.HTTPRedirectHandler().redirect_request(_vu["r"], None, 302, "", {}, "https://ailleurs.com/")
    assert _suite.get_header("Cookie") is None  # le cookie ne suit pas une redirection
    for _u in ("file:///etc/passwd", "javascript:alert(1)"):
        try:
            commun.ouvrir(_u)
            raise AssertionError(f"adresse acceptée : {_u}")
        except urllib.error.URLError:
            pass
finally:
    _ur.urlopen = _vrai_open
    del os.environ["MARCA_COOKIE"]
with tempfile.TemporaryDirectory() as _tmp:
    _vrai_db, g.DB = g.DB, Path(_tmp) / "a.db"
    _vrai_secours, g.lire_page_secours = g.lire_page_secours, lambda u, une_fois=True: "<p>" + "Inicio. " * 20 + "</p>¿Quieres seguir leyendo?"
    try:
        _it = {"lien": "https://www.marca.com/opinion/x.html", "type": "opinion"}
        g.texte_complet(_it)
        _cx = _sq.connect(g.DB)
        assert _it.get("illisible") and _cx.execute("SELECT lien FROM mur_marca").fetchall() == [(_it["lien"],)]
        _cx.close()
    finally:
        g.DB, g.lire_page_secours = _vrai_db, _vrai_secours
print("OK compte Marca : cookie, mur d'inscription")
