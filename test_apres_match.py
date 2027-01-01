"""Vérification rapide, sans réseau : python test_apres_match.py"""
import sys
from datetime import datetime, timedelta

import apres_match as a

sys.stdout.reconfigure(encoding="utf-8")  # console Windows : l'arabe fait échouer print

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



assert a.tweets_du_fichier("# لاعبون\n---\n⭐ غولر\n[photo: matchs/x/photos/07.jpg]\n---\nب") == \
    [("⭐ غولر", ["matchs/x/photos/07.jpg"]), ("ب", [])], "ligne de photo lue comme une image et retirée du texte"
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
        return [{"joueur": "Arda Güler", "tweet": "⭐ غولر"}, {"tweet": "hors forme"}, {"joueur": "X", "tweet": "⭐ x"}], ""
    return [], ""  # relecture


a.appeler_json = _redige
_texte = a.rediger_joueurs(celta, "STATS", "J'ai aimé Güler")
assert a.tweets_du_fichier(_texte) == [("⭐ غولر", []), ("⭐ x", [])], _texte
assert "STATS" in _recu[0][0] and "J'ai aimé Güler" in _recu[0][0]
assert "Module fanatique" in _recu[0][1] and "rédaction arabe" in _recu[0][1], "règles lues à leur source"
a.appeler_json, a.appeler_claude = _json, _claude
print("OK étape des tweets joueurs")

# analyse déposée en un brouillon par tweet, programmés de 8 h à midi ; un envoi raté supprime les brouillons déjà faits (21 déc.)
import tempfile
from pathlib import Path
_vrais = (a.BASE, a.lancer_match, a.rediger_analyse, a.typefully_api, a.joindre, a.reference_chiffres, a.horaires, a.choisir_visuels)
_envois = []
try:
    with tempfile.TemporaryDirectory() as _tmp:
        a.BASE = Path(_tmp)
        (a.BASE / "scripts").mkdir()
        a.lancer_match = lambda m: ("x", "STATS", "######## Photos du match\nJoueurs mis en avant")
        a.choisir_visuels = lambda texte, *_: texte
        a.rediger_analyse = lambda m, d, o=None: ("# ع\n---\nأ\n[graphique: matchs/x/xg.png]\n---\n"
                                                                            "ب\n[photo: matchs/x/photos/club-1.jpg]\n---\nج\n")
        a.reference_chiffres = lambda m, t: set()
        a.joindre = lambda post, chemins: {**post, "media_ids": chemins}
        a.horaires = lambda m, n, t: ["8h", "10h", "12h"][:n]
        a.typefully_api = lambda chemin, corps=None, methode=None: _envois.append((chemin, corps, methode)) or {"id": len(_envois)}
        assert (_r := a.analyser(celta)) == ("3 tweets programmés dans Typefully de 8 h à midi", [1, 2, 3]), _r
        assert [(c["publish_at"], c["platforms"]["x"]["posts"][0]["media_ids"]) for _, c, _m in _envois] == [
            ("8h", ["matchs/x/xg.png"]), ("10h", ["matchs/x/photos/club-1.jpg"]), ("12h", [])], _envois
        assert all(c["draft_title"].endswith("(2026-11-21)") for _, c, _m in _envois), "titres sans numéro"
        assert ["⚠️ sans image" in c["draft_title"] for _, c, _m in _envois] == [False, False, True]
        a.horaires = lambda m, n, t: [None] * n
        assert "à publier à la main" in a.analyser(celta)[0] and "publish_at" not in _envois[-1][1], "rattrapée après 8 h : rien ne part seul"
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
    a.BASE, a.lancer_match, a.rediger_analyse, a.typefully_api, a.joindre, a.reference_chiffres, a.horaires, a.choisir_visuels = _vrais
print("OK analyse en plusieurs brouillons")

# visuels de l'analyse : toutes les sources comparées en un appel, photos vérifiées en grand, jamais deux fois la même image (22 déc.)
_vrais = (a.BASE, a.appeler_claude, a.legendes_de_presse, a.galerie.telecharger_image)
try:
    with tempfile.TemporaryDirectory() as _tmp:
        a.BASE = Path(_tmp)
        _d = a.BASE / "matchs" / "x"
        for _n in ("photos/01.jpg", "photos/13.jpg", "photos/36.jpg", "photos/planche-1.jpg", "photos/club-1.jpg", "graphiques/carte-but.png", "graphiques/comparaison.png", "graphiques/xg.png"):
            (_d / _n).parent.mkdir(parents=True, exist_ok=True)
            (_d / _n).write_bytes(_n.encode())
        (_d / "photos/club-1.jpg").write_bytes(b"photos/01.jpg")  # la photo principale sous un autre nom
        _entete = ("######## Photos du match : planches ; numéros du Real : Arda Güler 15, Yan Diomande 25\nJoueurs mis en avant par le club :\n"
                   "   Kylian Mbappé : matchs/x/photos/club-1.jpg\n   Jude Bellingham : matchs/x/photos/club-1.jpg")
        _fichier = "# ع\n---\nأ\n[graphique: matchs/x/graphiques/xg.png]\n---\nب\n---\nج\n---\nد\n---\nه\n\n## المصادر\n- x\n"
        a.legendes_de_presse = lambda m: [("Vinicius en Riazor", "https://x/1.jpg"), ("Montage", "https://x/2.jpg"), ("Perdue", "https://x/3.jpg")]
        a.galerie.telecharger_image = lambda url, f: "3.jpg" not in url and bool(f.write_bytes(url.encode()))
        _demandes = []
        def _yeux(prompt, *_, **__):
            _demandes.append(prompt)
            if "### T1" in prompt:
                return ("T1 | C1\nT2 | 36 | Arda Güler\nT2 | 13 | Yan Diomande\nT3 | P2\nT3 | P3\nT3 | P1\n"
                        "T4 | M36\nT4 | C1\nT4 | G9\nT4 | 99 | Yan Diomande\nT5 | M36\nT5 | M99\n")
            return "OUI" if "13.jpg" in prompt and "numéro 25" in prompt or "Vinicius en Riazor" in prompt else "NON"
        a.appeler_claude = _yeux
        _t = a.choisir_visuels(_fichier, _d, _entete, celta)
        assert [i for _, i in a.tweets_du_fichier(_t)] == [[f"matchs/x/{x}"] for x in (
            "photos/club-1.jpg", "photos/13.jpg", "photos/presse-01.jpg", "photos/36.jpg")] + [[]], "photo d'ambiance en dernier, jamais deux fois ; sinon rien"
        assert a.re.search("C1 = Kylian Mbappé et Jude Bellingham, .+/club-1.jpg", _demandes[0]) and "[graphique" not in _demandes[0] and _t.endswith("## المصادر\n- x\n")
        assert sum("### T1" in x for x in _demandes) == 1, "un seul appel de choix pour tous les tweets"
        def _panne(*_, **__):
            raise a.ErreurClaude("quota")
        a.appeler_claude = _panne
        _v = [i for _, i in a.tweets_du_fichier(a.choisir_visuels(_fichier, _d, _entete, celta))]
        # une carte choisie reçoit la photo de son joueur : galerie, puis photo du club à son nom ; jamais une photo déjà prise ; sinon carte seule
        import cartes_opta
        _co = cartes_opta.cartes, cartes_opta.avec_photo
        try:
            cartes_opta.cartes = lambda *_: [("carte-but", "", "but", ("Kylian Mbappé", 10))]
            cartes_opta.avec_photo = lambda d, nom, f, boite: _essais.append((f.name, boite)) or d / "photos" / f"{nom}.png"
            for _oui, _prises, _attendu in (("13.jpg", set(), "13.jpg"), ("club-1.jpg", set(), "club-1.jpg"), ("13.jpg", {b"photos/13.jpg"}, None), ("rien", set(), None)):
                _essais = []
                a.appeler_claude = lambda p, *_, **__: "13, 36" if "Cherche" in p else "OUI | 10 | gauche 20 %, haut 5 %, droite 60 %, bas 95 %" if _oui in p else "NON"
                _f = a.photo_dans_carte(_d / "graphiques/carte-but.png", _d, _entete, _prises)
                assert _essais == ([(_attendu, [0.2, 0.05, 0.6, 0.95])] if _attendu else []) and _f.parent.name == ("photos" if _attendu else "graphiques"), (_oui, _f, _essais)
            cartes_opta.cartes = lambda *_: [("carte-pertes", "", "pertes", ("Kylian Mbappé", 10))]
            _vus = []
            a.appeler_claude = lambda p, *_, **__: _vus.append(p) or ("13" if "Cherche" in p else "NON")
            a.photo_dans_carte(_d / "graphiques/carte-pertes.png", _d, _entete, set())
            assert "perd un duel" in _vus[0] and len(_vus) > 1 and all("fête un but" in p for p in _vus[1:]), "ballons perdus : aucune photo de joie"
            cartes_opta.cartes = lambda *_: [("carte-pressing", "", "pressing", None)]
            a.appeler_claude = _panne
            _f = _d / "graphiques/carte-pressing.png"
            assert a.photo_dans_carte(_f, _d, _entete, set()) == _f, "carte d'équipe : aucune photo cherchée"
        finally:
            cartes_opta.cartes, cartes_opta.avec_photo = _co
        assert _v == [[]] * 5, "choix en panne : aucune image au hasard"
finally:
    a.BASE, a.appeler_claude, a.legendes_de_presse, a.galerie.telecharger_image = _vrais
print("OK visuel pour chaque tweet")

# enchaînement complet du soir de match (passage) : seuls match.py, Claude, GitHub et Typefully sont simulés. Match en 2099 : les
# brouillons restent programmés quel que soit le jour du test
import json
import shutil
import subprocess
from unittest import mock

import calendrier
import commun
import match
import observations

_m = {"match": "Real Madrid vs Celta de Vigo", "debut": "2099-11-21T20:00:00", "heure_fixee": True}
_gh, _depots, _prompts, _panne_stats, _refus = [], [], [], [True], ["⭐ x: سدد 98765 مرة"]
_fil = {"number": 7, "author": {"login": "moi"}, "body": "", "createdAt": "2099-11-21T10:00:00Z",
        "comments": [{"author": {"login": "moi"}, "body": "J'ai aimé Güler", "createdAt": "2099-11-21T20:30:00Z"},
                     {"author": {"login": "inconnu"}, "body": "INTRUS", "createdAt": "2099-11-21T20:31:00Z"}]}


def _faux_gh(*args):
    _gh.append(args)
    if args[:2] == ("issue", "list"):
        return json.dumps([{"number": 7, "title": observations.titre(_m), "author": {"login": "moi"}}])
    if args[:2] == ("issue", "comment"):
        if args[4] in _refus:
            _refus.remove(args[4])
            raise OSError("gh issue comment : HTTP 502")
        _fil["comments"].append({"author": {"login": "github-actions"}, "body": args[4], "createdAt": "2099-11-21T23:25:00Z"})
    return json.dumps(_fil) if args[:2] == ("issue", "view") else ""


def _faux_run(cmd, **_):
    if cmd[1] != "match.py":  # bascules.py et postes.py, relus par le contrôle des chiffres
        return subprocess.CompletedProcess(cmd, 0, "", "")
    assert cmd[2:] == ["--date", "2099-11-21"], cmd
    if _panne_stats[0]:
        return subprocess.CompletedProcess(cmd, 1, "", "stats pas encore publiées")
    d = a.BASE / "matchs/2099-11-21-celta"
    for n in ("photos/01.jpg", "photos/club-1.jpg", "graphiques/xg.png"):
        (d / n).parent.mkdir(parents=True, exist_ok=True)
        (d / n).write_bytes(n.encode())
    (d / "sofascore.json").write_text(json.dumps({"event": {"homeTeam": {"id": match.SOFA_EQUIPE}}, "lineups": {"home": {"players": [
        {"player": {"name": "Arda Güler"}, "statistics": {"rating": 8.4, "minutesPlayed": 90}}]}}}), encoding="utf-8")
    return subprocess.CompletedProcess(cmd, 0, "STATS\n######## Photos du match\n   Arda Güler : matchs/2099-11-21-celta/photos/club-1.jpg", "")


def _faux_claude(prompt, modele=None, effort=None, outils="", consigne="", *_, **__):
    _prompts.append((prompt, consigne))
    if "tes tweets joueurs" in consigne:
        return json.dumps([{"joueur": "Arda Güler", "tweet": "⭐ غولر: تقييمه 8.4"}, {"joueur": "X", "tweet": "⭐ x: سدد 98765 مرة"}])
    if consigne:
        return "# تحليل\nسياق\n---\nأ\n---\nب\n---\nج\n"
    return "T1 | G1\nT2 | C1\nT3 | M1" if "### T1" in prompt else "[]"  # choix des visuels ; relecture sans faute


with tempfile.TemporaryDirectory() as _tmp:
    _base = Path(_tmp)
    for _f in ("fanatique.md", "connaissance.md", ".claude/skills/match/SKILL.md", ".claude/skills/script/SKILL.md"):
        (_base / _f).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(Path(a.__file__).parent / _f, _base / _f)
    (_base / "scripts").mkdir()
    with (mock.patch.multiple(a, BASE=_base, SUIVI=_base / "suivi.json", lire_matchs=lambda: [_m], appeler_claude=_faux_claude,
                              typefully_image=lambda nom, octets: nom,
                              typefully_api=lambda chemin, corps=None, methode=None: _depots.append((chemin, corps)) or {"id": len(_depots)}),
          mock.patch.multiple(observations, BASE=_base, gh=_faux_gh, proprietaire=lambda: "moi", lire_direct=lambda: {}),
          mock.patch.object(calendrier, "lire_direct", lambda: {}), mock.patch.object(commun, "appeler_claude", _faux_claude),
          mock.patch.multiple(match, DOSSIER=_base / "matchs", DB_PATH=_base / "vide.db"), mock.patch.object(subprocess, "run", _faux_run)):
        _suivi = lambda: json.loads(a.SUIVI.read_text(encoding="utf-8"))[a.cle(_m)]
        _postes = lambda: [x[4] for x in _gh if x[:2] == ("issue", "comment")]

        a.passage(datetime(2099, 11, 21, 23, 10))  # stats en retard : essai compté, aucun appel à Claude, rien de posté
        assert not _suivi()["joueurs"]["fait"] and "stats pas encore publiées" in _suivi()["joueurs"]["resultat"]
        assert not _prompts and not _postes() and not _depots

        _panne_stats[0] = False
        a.passage(datetime(2099, 11, 21, 23, 25))  # tweets joueurs dans le fil ; GitHub refuse le dernier : étape en échec, avec la raison
        assert not _suivi()["joueurs"]["fait"] and "HTTP 502" in _suivi()["joueurs"]["resultat"], _suivi()
        assert _postes() == ["⭐ غولر: تقييمه 8.4", "⛔ chiffres à vérifier : 98765", "⭐ x: سدد 98765 مرة"], _postes()
        assert "J'ai aimé Güler" in _prompts[0][0] and "INTRUS" not in _prompts[0][0], "seul l'auteur du fil est lu"

        _gh.clear(), _prompts.clear()
        a.passage(datetime(2099, 11, 21, 23, 40))  # essai suivant : seul le tweet refusé repart, sans appel à Claude ; l'analyse attend son heure
        assert _postes() == ["⛔ chiffres à vérifier : 98765", "⭐ x: سدد 98765 مرة"] and not _prompts, (_postes(), _prompts)
        assert _suivi()["joueurs"]["fait"] and _suivi()["joueurs"]["essais"] == 3 and not _suivi()["fait"] and not _depots, _suivi()

        _gh.clear()
        a.passage(datetime(2099, 11, 22, 1, 0))  # analyse : un brouillon programmé par tweet, notes gardées, fil fermé
        assert "⭐ غولر" in _prompts[0][0] and "J'ai aimé Güler" in _prompts[0][0], "l'analyse lit les tweets joueurs et le fil"
        assert [(c["publish_at"], c["platforms"]["x"]["posts"][0]) for _, c in _depots] == [
            ("2099-11-22T08:00:00+01:00", {"text": "أ", "media_ids": ["xg.png"]}),
            ("2099-11-22T10:00:00+01:00", {"text": "ب", "media_ids": ["club-1.jpg"]}),
            ("2099-11-22T12:00:00+01:00", {"text": "ج", "media_ids": ["01.jpg"]})], _depots
        assert _suivi()["fait"] and _suivi()["brouillons"] == [1, 2, 3] and _suivi()["notes"] == [["Arda Güler", 8.4, 90]], _suivi()
        assert _postes() == ["أ", "ب", "ج"] and _gh[-1][:3] == ("issue", "close", "7") and _suivi()["resultat"] in _gh[-1][-1], _gh

        _gh.clear(), _prompts.clear()
        a.passage(datetime(2099, 11, 22, 2, 0))  # tout est fait : rien ne repart
        assert not _gh and not _prompts and len(_depots) == 3
print("OK enchaînement d'après-match")
