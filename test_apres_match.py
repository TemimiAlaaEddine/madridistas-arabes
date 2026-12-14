"""Vérification rapide, sans réseau : python test_apres_match.py"""
from datetime import datetime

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
    _rel = _f.relative_to(a.BASE).as_posix()
    assert a.deposer_joueurs(celta, f"...\nJOUEURS: {_rel}\nFICHIER: scripts/x.md") == " ; 3 tweets joueurs en brouillon"
assert [c["platforms"]["x"]["posts"][0]["text"] for c in _envois] == ["⭐ أداء | غولر", "⭐ أداء | فينيسيوس", "⭐ أداء | كورتوا"]
assert "fichier absent" in a.deposer_joueurs(celta, "FICHIER: scripts/x.md")
assert "non déposés" in a.deposer_joueurs(celta, "JOUEURS: scripts/absent.md")
a.typefully_api, a.appeler_json = _vrai, _json
print("OK tweets joueurs")

assert a.tweets_du_fichier("# لاعبون\n---\n⭐ أداء | غولر\n[photo: matchs/x/photos/07.jpg]\n---\nب") == \
    [("⭐ أداء | غولر", ["matchs/x/photos/07.jpg"]), ("ب", [])], "ligne de photo lue comme une image et retirée du texte"
assert a.tweets_du_fichier("# ت\n---\nأطروحة\n---\n🔹 رأي\n\nفقرة 1\n\nفقرة 2\n[graphique: matchs/x/xg.png]\n---\n🔹 رأي 2\n\nب")[1] == \
    ("🔹 رأي\n\nفقرة 1\n\nفقرة 2", ["matchs/x/xg.png"]), "une partie garde son titre et ses lignes vides"
print("OK photo")

_t, _c = a.lire_sortie('{"result": "FICHIER: scripts/x.md", "num_turns": 12, "duration_ms": 540000, "total_cost_usd": 1.234,'
                       ' "usage": {"input_tokens": 10, "cache_creation_input_tokens": 2000, "cache_read_input_tokens": 50000,'
                       ' "output_tokens": 3000}, "modelUsage": {"claude-opus-5-5": {}}}')
assert _t == "FICHIER: scripts/x.md" and _c == {"lus": 52010, "ecrits": 3000, "tours": 12, "minutes": 9.0, "cout_usd": 1.23,
                                                 "modeles": ["claude-opus-5-5"]}
assert a.lire_sortie("pas du json") == ("pas du json", {}), "sortie illisible : texte brut, sans consommation"
assert "Agent" not in a.OUTILS
print("OK consommation de Claude")
