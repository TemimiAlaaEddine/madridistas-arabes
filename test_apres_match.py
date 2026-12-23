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
assert a.horaires(celta, 5, _soir) == [f"2026-11-22T{h}:00+01:00" for h in ("08:00", "09:00", "10:00", "11:00", "12:00")], "de 8 h à midi"
assert a.horaires(celta, 4, _soir)[1:3] == ["2026-11-22T09:20:00+01:00", "2026-11-22T10:40:00+01:00"], "espacés également"
assert a.horaires(celta, 3, datetime(2026, 11, 22, 7, 5, tzinfo=timezone.utc)) == [None] * 3, "8 h passée : brouillons sans date"


fichier = "# ثريد\nسياق\n---\nتغريدة 1\n[graphique: matchs/x/graphiques/xg.png]\n---\nتغريدة 2\n\n---\n\n## المصادر\n- x"
assert a.tweets_du_fichier(fichier) == [("تغريدة 1", ["matchs/x/graphiques/xg.png"]), ("تغريدة 2", [])], \
    "en-tête et sections « ## » écartés, ligne de graphique retirée du texte"
long_avec_image = "# ثريد\n---\n" + "ا" * 270 + "\n[graphique: matchs/x/graphiques/tirs.png]\n---\nب"
assert a.tweets_du_fichier(long_avec_image)[0][1] == ["matchs/x/graphiques/tirs.png"], "la ligne de graphique ne compte pas dans la longueur"
for mauvais in ("# ثريد\n---\nوحيدة\n## x", "# ثريد\n---\n" + "ا" * (a.LIMITE_LONG + 1) + "\n---\nب"):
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

_claude, _recu = a.appeler_claude, []


def _redige(prompt, *_, consigne="", **__):
    if consigne:
        _recu.append((prompt, consigne))
        return [{"joueur": "Arda Güler", "tweet": "⭐ أداء | غولر"}, {"tweet": "hors forme"}, {"joueur": "X", "tweet": "⭐ أداء | x"}], ""
    return [], ""  # relecture


a.appeler_json = _redige
_texte = a.rediger_joueurs(celta, "STATS", "J'ai aimé Güler")
assert a.tweets_du_fichier(_texte) == [("⭐ أداء | غولر", []), ("⭐ أداء | x", [])], _texte
assert "STATS" in _recu[0][0] and "J'ai aimé Güler" in _recu[0][0]
assert "Module fanatique" in _recu[0][1] and "rédaction arabe" in _recu[0][1], "règles lues à leur source"
a.appeler_json, a.appeler_claude = _json, _claude
print("OK étape des tweets joueurs")

# analyse déposée en un brouillon par tweet, programmés de 8 h à midi ; un envoi raté supprime les brouillons déjà faits (21 déc.)
import tempfile
from pathlib import Path
_vrais = (a.BASE, a.lancer_match, a.rediger_analyse, a.typefully_api, a.joindre, a.reference_chiffres, a.horaires)
_envois = []
try:
    with tempfile.TemporaryDirectory() as _tmp:
        a.BASE = Path(_tmp)
        (a.BASE / "scripts").mkdir()
        _photos = []
        a.lancer_match = lambda m: ("x", "STATS", "######## Photos du match\nJoueurs mis en avant")
        a.rediger_analyse = lambda m, d, o=None, p="": _photos.append(p) or ("# ع\n---\n🧠 قراءة | أ\n[graphique: matchs/x/xg.png]\n---\n"
                                                                            "🧠 قراءة | ب\n[photo: matchs/x/photos/club-1.jpg]\n---\n🧠 قراءة | ج\n")
        a.reference_chiffres = lambda m, t: set()
        a.joindre = lambda post, chemins: {**post, "media_ids": chemins}
        a.horaires = lambda m, n, t: ["8h", "10h", "12h"][:n]
        a.typefully_api = lambda chemin, corps=None, methode=None: _envois.append((chemin, corps, methode)) or {"id": len(_envois)}
        _liens = a.analyser(celta)
        assert _liens.count("typefully.com/?d=") == 3 and _photos == ["######## Photos du match\nJoueurs mis en avant"], _liens
        assert [(c["publish_at"], c["platforms"]["x"]["posts"][0]["media_ids"]) for _, c, _m in _envois] == [
            ("8h", ["matchs/x/xg.png"]), ("10h", ["matchs/x/photos/club-1.jpg"]), ("12h", [])], _envois
        assert all(c["draft_title"].endswith("(2026-11-21)") for _, c, _m in _envois), "titres sans numéro"
        _envois.clear()
        def _panne_au_troisieme(chemin, corps=None, methode=None):
            _envois.append((chemin, methode))
            if methode is None and len(_envois) == 3:
                raise OSError("Typefully")
            return {"id": len(_envois)}
        a.typefully_api = _panne_au_troisieme
        try:
            a.analyser(celta)
            raise AssertionError("aurait dû échouer")
        except OSError:
            pass
        assert [x for x in _envois if x[1] == "DELETE"] == [("drafts/1", "DELETE"), ("drafts/2", "DELETE")], _envois
finally:
    a.BASE, a.lancer_match, a.rediger_analyse, a.typefully_api, a.joindre, a.reference_chiffres, a.horaires = _vrais
print("OK analyse en plusieurs brouillons")

# chaque tweet de l'analyse a son visuel : photo relue en grand, sinon photo principale, sinon graphique ; jamais deux fois la même (22 déc.)
_vrais = (a.BASE, a.appeler_claude, a.legendes_de_presse, a.galerie.telecharger_image)
try:
    with tempfile.TemporaryDirectory() as _tmp:
        a.BASE = Path(_tmp)
        _d = a.BASE / "matchs" / "x"
        for _n in ("photos/01", "photos/13", "photos/36", "photos/planche-1", "photos/club-1"):
            (_d / _n).parent.mkdir(parents=True, exist_ok=True)
            (_d / f"{_n}.jpg").write_bytes(_n.encode())
        (_d / "graphiques").mkdir()
        (_d / "graphiques/comparaison.png").write_bytes(b"png")
        _entete = "######## Photos du match : planches ; numéros du Real : Arda Güler 15, Yan Diomande 25\nJoueurs mis en avant"
        _fichier = "# ع\n---\nأ\n[photo: matchs/x/photos/club-1.jpg]\n---\nب\n---\nج\n---\nد\n---\nه\n\n## المصادر\n- x\n"
        _lus, _lectures = [], []
        a.legendes_de_presse = lambda m: _lectures.append(m) or []
        def _yeux(prompt, *_, **__):
            if "planches" in prompt:
                return "36 | Arda Güler\n13 | Yan Diomande\n99 | Yan Diomande\n"
            _lus.append(prompt)
            return "OUI | 25" if "13.jpg" in prompt and "numéro 25" in prompt else "NON | 5"
        a.appeler_claude = _yeux
        _v = [i for _, i in a.tweets_du_fichier(a.completer_visuels(_fichier, _d, _entete, celta))]
        assert _v == [["matchs/x/photos/club-1.jpg"], ["matchs/x/photos/13.jpg"], ["matchs/x/photos/01.jpg"],
                      ["matchs/x/graphiques/comparaison.png"], []], _v
        assert "36.jpg" in _lus[0] and "numéro 15" in _lus[0], "maillot refusé en grand : photo suivante"
        assert _lectures == [celta], "presse lue une seule fois"
        # aucun numéro lisible : photo de presse légendée, refusée si l'image ne convient pas ou ne se télécharge pas
        a.legendes_de_presse = lambda m: [("Vinicius en Riazor", "https://x/1.jpg"), ("Montage", "https://x/2.jpg"), ("Perdue", "https://x/3.jpg")]
        a.galerie.telecharger_image = lambda url, f: "3.jpg" not in url and bool(f.write_bytes(url.encode()))
        _choix = iter(["P2\nP1", "P3\nP99", "0", "P1"])
        a.appeler_claude = lambda prompt, *_, **__: (next(_choix) if "planches" in prompt
                                                     else "OUI | joueur" if "Vinicius en Riazor" in prompt else "NON | montage")
        _v = [i for _, i in a.tweets_du_fichier(a.completer_visuels(_fichier, _d, _entete, celta))]
        assert _v == [["matchs/x/photos/club-1.jpg"], ["matchs/x/photos/presse-01.jpg"], ["matchs/x/photos/01.jpg"],
                      ["matchs/x/graphiques/comparaison.png"], []], _v
        (_d / "photos/club-1.jpg").write_bytes(b"photos/01")  # la photo principale est déjà prise sous un autre nom
        def _panne(*_, **__):
            raise a.ErreurClaude("quota")
        a.appeler_claude = _panne
        _v = [i for _, i in a.tweets_du_fichier(a.completer_visuels(_fichier, _d, _entete, celta))]
        assert _v[1:3] == [["matchs/x/graphiques/comparaison.png"], []], _v
finally:
    a.BASE, a.appeler_claude, a.legendes_de_presse, a.galerie.telecharger_image = _vrais
print("OK visuel pour chaque tweet")
