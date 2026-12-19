"""Vérification rapide, sans réseau : python test_apres_match.py"""
from datetime import datetime, timedelta

import apres_match as a

celta = {"match": "Real Madrid vs Celta de Vigo", "debut": "2026-11-21T20:00:00", "heure_fixee": True}
psv = {"match": "Real Madrid vs PSV", "debut": "2026-11-24T20:00:00", "heure_fixee": True}
osasuna = {"match": "Real Madrid vs Osasuna", "debut": "2026-12-13T00:00:00", "heure_fixee": False}
matchs = [celta, psv, osasuna]

assert a.a_analyser(matchs, {}, datetime(2026, 11, 22, 0, 45)) == [], "trop tôt (4 h 45 après le coup d'envoi)"
assert a.a_analyser(matchs, {}, datetime(2026, 11, 22, 1, 0)) == [celta], "5 h après le coup d'envoi"
assert a.a_analyser(matchs, {a.cle(celta): {"fait": True, "essais": 1}}, datetime(2026, 11, 22, 2)) == [], "déjà fait"
assert a.a_analyser(matchs, {a.cle(celta): {"fait": False, "essais": 3}}, datetime(2026, 11, 22, 2)) == [], "3 essais au plus"
assert a.a_analyser(matchs, {}, datetime(2026, 11, 24, 0, 30)) == [celta], "rattrapé dans les 2 jours (PC éteint le soir du match)"
assert a.a_analyser(matchs, {}, datetime(2026, 11, 24, 1, 15)) == [], "plus de 2 jours : abandonné"
assert a.a_analyser(matchs, {}, datetime(2026, 12, 14, 1, 30)) == [], "heure pas fixée : pas avant 2 h UTC le lendemain"
assert a.a_analyser(matchs, {}, datetime(2026, 12, 14, 2, 0)) == [osasuna]
_essai = {a.cle(celta): {"fait": False, "essais": 1, "dernier": "2026-11-22T01:00"}}
assert a.a_analyser(matchs, _essai, datetime(2026, 11, 22, 1, 25)) == [], "30 min au moins entre deux essais"
assert a.a_analyser(matchs, _essai, datetime(2026, 11, 22, 1, 30)) == [celta]
from datetime import timezone
_soir = datetime(2026, 11, 21, 23, 0, tzinfo=timezone.utc)
assert a.publication(celta, _soir) == "2026-11-22T08:00:00+01:00", "lendemain 8 h, heure d'hiver"
assert a.publication({**celta, "debut": "2026-10-03T19:00:00"}, _soir.replace(month=10, day=3)) == "2026-10-04T08:00:00+02:00", "heure d'été"
assert a.publication(celta, datetime(2026, 11, 22, 7, 5, tzinfo=timezone.utc)) is None, "8 h passée : brouillon sans date"
assert a.publication({**celta, "debut": "2026-11-21T23:30:00"}, _soir) == "2026-11-23T08:00:00+01:00", "match fini après minuit à Madrid"
assert a.date_madrid(celta) == "2026-11-21" and a.date_madrid({**celta, "debut": "2026-11-21T23:30:00"}) == "2026-11-22", "date de Madrid"


fichier = "# ثريد\nسياق\n---\nتغريدة 1\n[graphique: matchs/x/graphiques/xg.png]\n---\nتغريدة 2\n\n---\n\n## المصادر\n- x"
assert a.tweets_du_fichier(fichier) == [("تغريدة 1", ["matchs/x/graphiques/xg.png"]), ("تغريدة 2", [])], \
    "en-tête et sections « ## » écartés, ligne de graphique retirée du texte"
long_avec_image = "# ثريد\n---\n" + "ا" * 270 + "\n[graphique: matchs/x/graphiques/tirs.png]\n---\nب"
assert a.tweets_du_fichier(long_avec_image)[0][1] == ["matchs/x/graphiques/tirs.png"], "la ligne de graphique ne compte pas dans la longueur"
for mauvais in ("# ثريد\n---\nوحيدة\n## x", "# ثريد\n---\n" + "ا" * 25_000 + "\n---\nب"):
    try:
        a.tweets_du_fichier(mauvais)
        raise AssertionError("aurait dû refuser")
    except ValueError:
        pass
print("OK fichier")


# relecture de l'arabe : seules les corrections sûres sont appliquées, et un échec de Claude ne bloque rien
_json = a.appeler_json
_texte = "# عنوان\n---\nبثلاثة قلبي دفاع فاز 5-0\n[graphique: matchs/x/xg.png]\n---\nب"
a.appeler_json = lambda *_, **__: ([{"faute": "ثلاثة قلبي دفاع", "correction": "ثلاثة قلوب دفاع"}, {"faute": "فاز 5-0", "correction": "فاز 5-1"},
                                    {"faute": "قلو", "correction": "x"}, {"faute": "[graphique: matchs/x/xg.png]", "correction": "x"},
                                    {"faute": "ب", "correction": ""}, "x"], "")
assert a.relire(_texte) == _texte.replace("قلبي", "قلوب"), "chiffre, morceau de mot, image et effacement refusés"


def _panne(*_, **__):
    raise a.ErreurClaude("limite")


a.appeler_json = _panne
assert a.relire(_texte) == _texte
print("OK relecture")
a.appeler_json = lambda *_, **__: ([], "")  # la suite ne teste que le dépôt


# tweets joueurs : un brouillon par tweet, sans numérotation ; absent ou illisible : jamais bloquant
import tempfile
from pathlib import Path
_envois, _vrai = [], a.typefully_api
a.typefully_api = lambda chemin, corps: _envois.append(corps) or {"id": len(_envois)}
with tempfile.TemporaryDirectory(dir=a.BASE / "scripts") as _d:
    _f = Path(_d) / "j.md"
    _f.write_text("# لاعبون\nسياق\n---\n⭐ أداء | غولر\n---\n⭐ أداء | فينيسيوس\n---\n⭐ أداء | كورتوا\n", encoding="utf-8")
    assert a.deposer_joueurs(celta, _f) == "3 tweets joueurs en brouillon"
    assert [c["platforms"]["x"]["posts"][0]["text"] for c in _envois] == ["⭐ أداء | غولر", "⭐ أداء | فينيسيوس", "⭐ أداء | كورتوا"]
    assert _envois[0]["draft_title"].endswith("أداء 1/3 - Real Madrid vs Celta de Vigo (2026-11-21)")

    def _refus(*_):
        raise OSError("500")
    a.typefully_api = _refus
    assert a.deposer_joueurs(celta, _f).startswith("0 tweets joueurs en brouillon ; tweet 1 non déposé"), "jamais bloquant"
a.typefully_api, a.appeler_json = _vrai, _json
print("OK tweets joueurs")

assert a.tweets_du_fichier("# لاعبون\n---\n⭐ أداء | غولر\n[photo: matchs/x/photos/07.jpg]\n---\nب") == \
    [("⭐ أداء | غولر", ["matchs/x/photos/07.jpg"]), ("ب", [])], "ligne de photo lue comme une image et retirée du texte"
assert a.tweets_du_fichier("# ت\n---\nأطروحة\n---\n🔹 رأي\n\nفقرة 1\n\nفقرة 2\n[graphique: matchs/x/xg.png]\n---\n🔹 رأي 2\n\nب")[1] == \
    ("🔹 رأي\n\nفقرة 1\n\nفقرة 2", ["matchs/x/xg.png"]), "une partie garde son titre et ses lignes vides"
print("OK photo")

# consommation : comptée à part pour chaque étape du même programme
_pp = dict(a.PAR_PROMPT)
a.PAR_PROMPT.clear()
a.PAR_PROMPT[("j", "joueurs")] = [1, 10, 0, 0, 5, 0.5]
_av, _sv = a.depense(), {}
a.noter_depense(_sv, _av)
assert _sv == {}, "aucun appel pendant l'étape : rien de noté"
a.PAR_PROMPT[("j", "analyse")] = [2, 50000, 100, 20, 3000, 1.234]
a.noter_depense(_sv, _av)
assert _sv == {"claude": {"lus": 50120, "ecrits": 3000, "tours": 2, "cout_usd": 1.23}}, _sv
a.PAR_PROMPT.clear()
a.PAR_PROMPT.update(_pp)
print("OK consommation de Claude")

# analyse : un appel sans outils ni cache, règles lues à leur source, contrôles par le code
_c = a.consigne()
assert all(x in _c for x in ("Étape 6, les joueurs", "rédaction arabe", "une ligne `---`, puis les parties", "Tweet long X", a.REGLES))
assert "Publication Facebook**" not in _c and "Photo du joueur" not in _c, "seulement ce qui sert à l'analyse"
_msg = a.message(celta, "STATS", "J'ai aimé Güler")
assert "Caméléon tactique" in _msg and "STATS" in _msg and "J'ai aimé Güler" in _msg and "## Effectif et staff" not in _msg
_charge = "سدد 12 مرة ومرر 30 كرة وفاز بـ9 صراعات"
_rep = f"Voici.\n```\n# عنوان\nسياق\n---\nأطروحة\n---\n🔹 رأي\n\n{_charge}\n[graphique: matchs/x/xg.png]\n\n## المصادر\n- x\n```"
_vus, _vraies = [], (a.appeler_claude, a.appeler_json, a.relire)
a.appeler_claude = lambda *x, **k: _vus.append(k) or _rep
a.relire = lambda t: t
a.appeler_json = lambda *_, **__: ([{"n": 1, "paragraphe": "سدد 12 مرة وفاز بأغلب صراعاته"}, {"n": 2, "paragraphe": "x"}, "x"], "")
_t = a.rediger_analyse(celta, "STATS")
assert _t.startswith("# عنوان") and "```" not in _t and _charge not in _t and "سدد 12 مرة وفاز بأغلب صراعاته\n[graphique: matchs/x/xg.png]" in _t
assert _vus[0]["cache"] is False and not _vus[0].get("outils")
a.appeler_json = lambda *_, **__: ([{"n": 1, "paragraphe": "سدد 13 مرة"}], "")
assert _charge in a.rediger_analyse(celta, "STATS"), "nombre nouveau : réécriture refusée"
for _mauvaise in ("Je n'ai pas les données.", "# عنوان\n---\nوحيدة"):
    a.appeler_claude = lambda *_, **__: _mauvaise
    try:
        a.rediger_analyse(celta, "STATS")
        raise AssertionError("aurait dû refuser")
    except ValueError:
        pass
a.appeler_claude, a.appeler_json, a.relire = _vraies
assert a.alerte_chiffres("سدد 12 مرة", {3.0}).startswith("⛔") and a.alerte_chiffres("سدد 12 مرة", {12.0}) == a.alerte_chiffres("12", set()) == ""
print("OK analyse en un appel")

# étape des tweets joueurs : 35 min après la fin réelle, suivie à part de l'analyse
_fin = a.fin_match
a.fin_match = lambda debut: debut + timedelta(hours=1, minutes=55)
_k = a.cle(celta)
assert a.a_tweeter(matchs, {}, datetime(2026, 11, 21, 22, 29)) == [] and a.a_tweeter(matchs, {}, datetime(2026, 11, 21, 22, 30)) == [celta]
assert a.a_tweeter(matchs, {_k: {"fait": True, "essais": 1}}, datetime(2026, 11, 22, 2)) == [], "ancien match : tweets écrits avec l'analyse"
assert a.a_tweeter(matchs, {_k: {"fait": True, "essais": 1, "joueurs": {"fait": False, "essais": 0}}}, datetime(2026, 11, 22, 2)) == [celta]
_s = {_k: {"fait": False, "essais": 0, "joueurs": {"fait": False, "essais": 1, "dernier": "2026-11-21T22:30"}}}
assert a.a_tweeter(matchs, _s, datetime(2026, 11, 21, 22, 44)) == [] and a.a_tweeter(matchs, _s, datetime(2026, 11, 21, 22, 45)) == [celta]
_s[_k]["joueurs"]["fait"] = True
assert a.a_tweeter(matchs, _s, datetime(2026, 11, 22, 2)) == [] and a.a_analyser(matchs, _s, datetime(2026, 11, 22, 2)) == [celta]
a.fin_match = _fin

# rédaction : photo sûre seulement, jamais une planche ni deux fois la même
_claude, _recu = a.appeler_claude, []
with tempfile.TemporaryDirectory(dir=a.BASE / "matchs" if (a.BASE / "matchs").exists() else a.BASE) as _d:
    _base, _photos = a.BASE, Path(_d) / "matchs" / "x" / "photos"
    _photos.mkdir(parents=True)
    (_photos / "07.jpg").touch()
    (_photos / "planche-1.jpg").touch()
    a.appeler_claude = lambda *_, **__: ('[{"n": 1, "photo": "matchs/x/photos/07.jpg"}, {"n": 2, "photo": "matchs/x/photos/07.jpg"},'
                                         ' {"n": 3, "photo": "matchs/x/photos/planche-1.jpg"}, {"n": 4, "photo": null}, "x"]')
    a.BASE = Path(_d)
    assert a.choisir_photos(["A", "B", "C", "D"], "") == {1: "matchs/x/photos/07.jpg"}
    a.BASE = _base


def _redige(prompt, *_, consigne="", **__):
    if consigne:
        _recu.append((prompt, consigne))
        return [{"joueur": "Arda Güler", "tweet": "⭐ أداء | غولر"}, {"tweet": "hors forme"}, {"joueur": "X", "tweet": "⭐ أداء | x"}], ""
    return [], ""  # relecture


a.appeler_json, a.choisir_photos = _redige, lambda joueurs, photos: {1: "matchs/x/photos/07.jpg"} if "07.jpg" in photos else {}
_texte = a.rediger_joueurs(celta, "STATS", "######## Photos du match : 07.jpg", "J'ai aimé Güler")
assert a.tweets_du_fichier(_texte) == [("⭐ أداء | غولر", ["matchs/x/photos/07.jpg"]), ("⭐ أداء | x", [])], _texte
assert "STATS" in _recu[0][0] and "07.jpg" not in _recu[0][0] and "J'ai aimé Güler" in _recu[0][0]
assert "Module fanatique" in _recu[0][1] and "rédaction arabe" in _recu[0][1], "règles lues à leur source"
a.appeler_json, a.appeler_claude = _json, _claude
print("OK étape des tweets joueurs")
