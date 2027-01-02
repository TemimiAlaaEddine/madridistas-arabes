"""Vérification rapide, sans réseau : python test_match.py"""
import commun
import match as m
import json
import sys

sys.stdout.reconfigure(encoding="utf-8")  # console Windows : l'arabe fait échouer print

calendrier = ("fixtureMatches: [[1994027,1,'07-11-26','20:00',55,'Valencia',0,52,'Real Madrid',0,'0 : 3','0 : 2',1,1,'FT'],"
              "[1994044,1,'22-11-26','21:00',52,'Real Madrid',0,839,'Villarreal',0,'vs','',0,0,'']]")
assert m.matchs_joues(calendrier) == [("1994027", "07-11-26", "Valencia", "Real Madrid", "0 : 3")], "match à venir ignoré"

stats = {"statistics": [{"period": "1ST", "groups": []}, {"period": "ALL", "groups": [
    {"statisticsItems": [{"name": "Expected goals", "home": "0.18", "away": "2.34"}]}]}]}
joueur = {"player": {"name": "Arda Güler"}, "statistics": {"minutesPlayed": 90, "rating": 8.4, "expectedGoals": 0.31, "duelWon": 3, "duelLost": 2}}
banc = {"player": {"name": "Lunin"}, "statistics": {}}
entre_1_minute = {"player": {"name": "Espí"}, "statistics": {"minutesPlayed": 1}}
m.resume_sofascore(stats, {"home": {"formation": "5-3-2", "players": []}, "away": {"formation": "4-2-3-1", "players": [joueur, banc, entre_1_minute]}})
print("OK")

# Sofascore refuse le navigateur (serveurs de GitHub) en JSON : repli sur Bright Data ; son erreur JSON est une vraie erreur
import subprocess as _sp
_vrai = (m.subprocess.run, m.bright_data)
m.subprocess.run = lambda *a, **k: _sp.CompletedProcess(a, 0, b'<pre>{"error":{"code":403,"reason":"Forbidden"}}</pre>')
m.bright_data = lambda url: '{"events": []}'
assert m.sofascore("team/2829/events/last/0") == {"events": []}
m.bright_data = lambda url: '{"error": {"code": 404}}'
try:
    m.sofascore("x")
    raise AssertionError("ValueError attendue")
except ValueError:
    pass
# Atlético-Real du 12 mars 2025 (prolongation puis tirs au but), extrait des vraies réponses : score du jeu et non « 3-4 », série à part,
# deux colonnes de plus, et la série ne compte ni dans les tirs ni dans l'xG
import contextlib
import io
import pathlib
import tempfile
from datetime import date
import graphiques
_evt = {"id": 1, "startTimestamp": 1741809600, "homeTeam": {"id": 2836, "name": "Atlético Madrid"}, "awayTeam": {"id": 2829, "name": "Real Madrid"},
        "homeScore": {"current": 3, "display": 1, "overtime": 0, "penalties": 2}, "awayScore": {"current": 4, "display": 0, "overtime": 0, "penalties": 4}}
_reponses = {"team/2829/events/last/0": {"events": [_evt]}, "event/1": {"event": _evt}, "event/1/lineups": {"home": {"players": []}, "away": {"players": []}},
             "event/1/statistics": {"statistics": [{"period": p, "groups": [{"statisticsItems": [{"name": "Total shots", "home": h, "away": a}]}]}
                                                   for p, h, a in (("ALL", 17, 10), ("1ST", 7, 3), ("2ND", 5, 4), ("ET1", 4, 1), ("ET2", 1, 2))]},
             "event/1/shotmap": {"shotmap": [{"time": 114, "situation": "corner", "xg": 0.02}, {"time": 121, "situation": "shootout", "xg": 0.79}]}}
m.bright_data = lambda url: json.dumps(_reponses[url.removeprefix(m.SOFASCORE)])
assert m.sofascore("event/1")["event"]["awayScore"]["current"] == 0, "même règle pour un match seul (suivi en direct)"
_generer, graphiques.generer = graphiques.generer, lambda dossier: []
with tempfile.TemporaryDirectory() as _t, contextlib.redirect_stdout(io.StringIO()) as _sortie:
    _tirs, _ = m.partie_sofascore(pathlib.Path(_t), date(2025, 3, 12))
    _garde = json.loads((pathlib.Path(_t) / "sofascore.json").read_text(encoding="utf-8"))
graphiques.generer = _generer
assert [t["time"] for t in _tirs] == [t["time"] for t in _garde["shotmap"]] == [114] and _garde["event"]["homeScore"]["current"] == 1, _garde
assert "Après prolongation : Atlético Madrid 1-0 Real Madrid, tirs au but 2-4" in _sortie.getvalue(), _sortie.getvalue()
assert "17 | 10   (7 | 3 / 5 | 4 / 4 | 1 / 1 | 2)" in _sortie.getvalue() and "2e mi-temps / 1re prolongation / 2e prolongation)" in _sortie.getvalue()
m.subprocess.run, m.bright_data = _vrai
# courses : absentes 5 h après le match, relues plus tard sur Sofascore et gardées dans le fichier
_j = lambda **s: {"home": {"players": []}, "away": {"players": [{"shirtNumber": 10, "statistics": s}]}}
with tempfile.TemporaryDirectory() as _t:
    _f = pathlib.Path(_t) / "sofascore.json"
    _f.write_text(json.dumps({"event": {"id": 1, "homeTeam": {"id": 42}}, "lineups": _j(minutesPlayed=90)}), encoding="utf-8")
    _lu, m.sofascore_gratuit = m.sofascore_gratuit, lambda chemin: None
    assert m.courses(_t) == {}, "Sofascore refuse : rien, sans erreur"
    m.sofascore_gratuit = lambda chemin: _j(minutesPlayed=90, kilometersCovered=9.48, numberOfSprints=17, topSpeed=33.19)
    assert m.courses(_t) == {10: "9,5 km, 17 sprints, 33,2 km/h au plus"}
    m.sofascore_gratuit = None  # déjà gardées : plus de lecture
    assert m.courses(_t) == {10: "9,5 km, 17 sprints, 33,2 km/h au plus"}
    m.sofascore_gratuit = _lu
print("OK test_match")

# Lecture du match : le momentum FotMob s'inverse à la 30e, au moment où Vinícius entre et où le Real double ses passes vers le dernier tiers
import bascules
def _ev(minute, equipe, typ="Pass", x=50, endx=60, ok=1, periode=1, **k):
    return dict({"minute": minute, "second": 0, "teamId": equipe, "x": x, "y": 50, "endX": endx, "endY": 50, "id": minute * 100 + x,
                 "period": {"value": periode}, "type": {"displayName": typ}, "outcomeType": {"value": ok}, "qualifiers": []}, **k)
evs = []
for mn in range(0, 90):
    p = 1 if mn < 45 else 2
    evs += [_ev(mn, 52, x=50, endx=55, periode=p), _ev(mn, 62, x=40, endx=45, periode=p)]
    if mn >= 30:
        evs += [_ev(mn, 52, x=60, endx=80, periode=p), _ev(mn, 52, x=60, endx=80, periode=p)]
evs.append(_ev(30, 52, "SubstitutionOn", playerId=7))
evs.sort(key=lambda e: (e["period"]["value"], e["minute"]))
_match = {"events": evs, "playerIdNameDictionary": {"7": "Vinícius"}, "score": "0 : 0", "htScore": "0 : 0",
          "home": {"teamId": 52, "name": "Real Madrid"}, "away": {"teamId": 62, "name": "Celta"}}
_mom = [{"minute": m, "value": -60 if m < 30 else 60} for m in list(range(0, 46)) + [45.5] + list(range(46, 91))]
_mom.sort(key=lambda m: m["minute"])
_fm_match = {"general": {"homeTeam": {"name": "Real Madrid", "id": 1}, "awayTeam": {"name": "Celta", "id": 2}},
             "content": {"stats": {"Periods": {}}, "shotmap": {"shots": []}, "momentum": {"main": {"data": _mom}}}}
texte = "\n".join(bascules.analyser(_match, None, _fm_match))
assert "30'-45+'" in texte and "momentum +60 (Real Madrid)" in texte, texte
assert "30' : momentum -60 -> +60" in texte and "31' Real Madrid : entrée de Vinícius (au même moment)" in texte, texte
assert "Real Madrid : entrées dans le dernier tiers 0 -> 30" in texte, texte
assert "mi-temps : pas de bascule" in texte, "momentum identique avant et après la pause"
sans = "\n".join(bascules.analyser(_match))
assert "découpage par mi-temps" in sans and "1re mi-temps" in sans and "sans xG" in sans and ", xG " not in sans.split("ÉTAPE 3")[1].split("ÉTAPE 5")[0], sans
assert texte.startswith("FAITS MARQUANTS du Real") and "impossibles" not in texte + sans, texte[:300]
# écart au score : le but compte dans l'écart qu'il change, celui contre son camp pour l'autre équipe, le penalty pas dans les tirs
_but = lambda mn, eq, i, *q: _ev(mn, eq, "Goal", isShot=True, id=i, qualifiers=[{"type": {"displayName": x}} for x in q])
_ec = [dict(e, t=float(e["minute"])) for e in (_but(10, 52, 1), _but(20, 52, 2, "OwnGoal"), _but(40, 62, 3, "Penalty"), _but(50, 62, 4), _but(60, 62, 5), _ev(89, 52))]
for dom_ in (True, False):
    d_ = _match if dom_ else {"home": _match["away"], "away": _match["home"]}
    _l = bascules.par_ecart(d_, _ec, [], {1: 0.5}, 52)
    assert [x.split(", attaques")[0].strip() for x in _l[1:]] == [
        "mené de 2 ou plus 39 min : buts 0 - 1, tirs 0 - 1, npxG 0.00 - 0.00", "mené de 1         10 min : buts 0 - 1, tirs 0 - 1, npxG 0.00 - 0.00",
        "score nul         30 min : buts 1 - 1, tirs 1 - 0, npxG 0.50 - 0.00",
        "mène de 1         10 min : buts 0 - 1, tirs 0 - 0, npxG 0.00 - 0.00"], _l
assert "selon l'écart" not in texte, "0-0 : pas de tableau"
# prolongation : une période et une colonne à elle ; la série de tirs au but (période 5) n'est pas du jeu
_prol = {**_match, "events": evs + [_ev(mn, 62, x=60, endx=80, periode=3 if mn < 105 else 4) for mn in range(90, 120)]
         + [_ev(120, 52, "Goal", periode=5, isShot=True, id=9)]}
_mom_prol = _mom + [{"minute": mn, "value": -60} for mn in (*range(91, 106), 105.5, *range(106, 121), 120.5, 120.75)]
_tp = "\n".join(bascules.analyser(_prol, None, {**_fm_match, "content": {**_fm_match["content"], "momentum": {"main": {"data": _mom_prol}}}}))
assert "30'-45+'" in _tp and "46'-90+'" in _tp and "91'-120+'" in _tp and "91' (prolongation) : momentum +60 -> -60, score 0-0" in _tp, _tp
assert "1re mi-temps || 2e mi-temps || prolongation ;" in _tp and {e["period"]["value"] for e in bascules.preparer(_prol)[0]} == {1, 2, 3, 4}, _tp
assert "1re mi-temps || 2e mi-temps ;" in texte and "prolongation" not in texte + sans, "match normal : rien ne change"
assert "découpage par mi-temps et prolongation" in "\n".join(bascules.analyser(_prol))
# xG de secours (Sofascore) : un tir du temps ajouté garde le sien (vraies valeurs, Espanyol 22 août : `periodTimeSeconds` y repart de zéro)
_tir_ajoute = {**_match, "events": [dict(_ev(46, 52, "MissedShots", isShot=True, id=7), second=6)]}
assert bascules.preparer(_tir_ajoute, [{"time": 45, "addedTime": 2, "timeSeconds": 2766, "periodTimeSeconds": 66, "isHome": True, "xg": 0.019}])[2] == {7: 0.019}
print("OK lecture du match")

# Faits marquants : npxG de FotMob, but contre son camp compté au score mais pas à la finition, rouge qui coupe le match, penalty à part
def _faits(evts, stats, real_dom=True):
    moi, lui = ({"teamId": 52, "name": "Real Madrid"}, {"teamId": 62, "name": "Celta"})
    d_ = {"playerIdNameDictionary": {"3": "Huijsen", "9": "Mbappé"}, "home": moi if real_dom else lui, "away": lui if real_dom else moi}
    a_ = [dict(e, t=float(e["minute"])) for e in evs + evts]
    fm_ = {"general": {"homeTeam": {"id": 8633 if real_dom else 1}, "awayTeam": {"id": 1 if real_dom else 8633}}, "content": {"stats": {"Periods": {"All": {
        "stats": [{"stats": [{"title": k, "stats": v if real_dom else v[::-1]} for k, v in stats.items()]}]}}}}}
    return "\n".join(bascules.bloc_faits(d_, a_, bascules.sequences(a_, {}), {1: 0.79, 2: 0.3}, fm_, 52))


_quals = lambda *n: [{"type": {"displayName": x}} for x in n]
_st_f = {"xG non-penalty": ["2.68", "0.93"], "xG on target (xGOT)": ["1.0", "0.4"], "Ball possession": [55, 45], "Duels won": [30, 30],
         "Big chances missed": [7, 0], "Touches in opposition box": [30, 20]}
for dom in (True, False):  # contre son camp du Real (0-1) : pas une victoire, et le gardien n'y est pour rien
    t_ = _faits([_ev(20, 52, "Goal", isShot=True, qualifiers=_quals("OwnGoal"), id=5)], _st_f, dom)
    assert "dominé sans gagner : npxG 2.68 contre 0.93" in t_ and "domination nette" not in t_ and "occasions gâchées : 7" in t_ and "gardien" not in t_, t_
    assert "0 buts hors penalty pour 2.68 npxG" in t_ and "[3. défense basse]" not in t_, t_
_pen = _ev(53, 62, "Goal", isShot=True, periode=2, qualifiers=_quals("Penalty"), playerId=9, id=1)
_tir = _ev(60, 62, "SavedShot", isShot=True, periode=2, id=2)
_carton = lambda mn: _ev(mn, 52, "Card", periode=2, playerId=3, qualifiers=_quals("Red"))
t_ = _faits([_carton(51), _pen, _tir], _st_f)
assert "carton rouge (Real) : Huijsen, 52' ; avant (51 min)" in t_ and "tirs 0 contre 1, xG 0.00 contre 0.30" in t_ and "mêlent 11 contre 11" in t_, t_
assert "penalty (adversaire) : Mbappé, 54', marqué, xG 0.79 hors du npxG" in t_, t_
t_ = _faits([_carton(85)], _st_f)
assert "Huijsen, 86'" in t_ and "avant (" not in t_ and "mêlent" not in t_, t_
t_ = _faits([], {"xG non-penalty": ["1.0", "0.5"]})  # stats absentes de FotMob : aucun fait inventé (« duels perdus : 0 gagnés sur 0 »)
assert "[tout le match]" not in t_ and "[3." not in t_ and "nan" not in t_, t_
assert "stats FotMob absentes" in sans and "stats FotMob absentes" not in t_, "un bloc sans FotMob doit dire ce qu'il n'a pas jugé"
print("OK faits marquants")

# 2e ballon : récupération 5 s après son corner puis tir ; hauteur du bloc
_q = lambda *n, **v: [{"type": {"displayName": x}} for x in n] + [{"type": {"displayName": k}, "value": w} for k, w in v.items()]
_c2 = [dict(_ev(70, 52, x=99, endx=94, qualifiers=_q("CornerTaken")), t=70.0), dict(_ev(70, 62, "Clearance", x=5), t=70.05),
       dict(_ev(70, 52, "BallRecovery", x=75), t=70.1), dict(_ev(70, 52, "MissedShots", x=85, isShot=True), t=70.15)]
assert bascules.sequences(_c2)[-1]["tirs"][0]["phase"] == "cpa2"
assert round(bascules.bloc([dict(_ev(10, 62, "Tackle", x=20), t=10), dict(_ev(11, 62, "Interception", x=40), t=11)], 62, 0, 90)) == 32
print("OK 2e ballon, bloc")

# Phases : récupération au milieu puis dernier tiers en 2 passes = transition ; coup franc dans sa surface = sortie directe, pas CPA
_seq = [dict(_ev(10, 52, "BallRecovery", x=40), t=10.0), dict(_ev(10, 52, x=40, endx=60), t=10.1), dict(_ev(10, 52, x=60, endx=85), t=10.2),
        dict(_ev(10, 52, "SavedShot", x=90, isShot=True), t=10.3),
        dict(_ev(20, 62, x=5, endx=40, qualifiers=[{"type": {"displayName": "FreekickTaken"}}]), t=20.0), dict(_ev(20, 62, x=40, endx=75), t=20.2)]
s1, s2 = bascules.sequences(_seq, [])
assert s1["rapide"] and not s1["placee"] and len(s1["tirs"]) == 1, s1
assert s2["directe"] and not s2["cpa"], s2
assert texte.count("1. construction / pressing haut") == 2 and texte.count("5. CPA offensifs / défensifs") == 2, "5 duels dans chaque sens"
# progression : arrêtée au milieu, arrivée sans la surface, arrivée puis passe dans la surface ; un contre ou un ballon perdu tout de suite n'en est pas
_pose = lambda t0, *xs, y=50: [dict(_ev(int(t0), 52, x=a, endx=z, qualifiers=[{"type": {"displayName": "ThrowIn"}}] if i == 0 else []), t=t0 + i * 0.3, y=y, endY=y)
                               for i, (a, z) in enumerate(zip(xs, xs[1:]))]
_perte = lambda t: [dict(_ev(int(t), 62, "BallRecovery", x=50), t=t)]
_dp = _seq[:4] + _perte(25) + _pose(26, 40, 60) + _perte(27) + _pose(30, 40, 55, 60) + _perte(31) + _pose(40, 40, 60, 75, y=90) + _perte(41) + _pose(50, 40, 60, 75, 90) + _perte(52)
_d5 = dict(bascules.duels_de_phases(bascules.sequences(_dp, []), _dp, 52, 62, 0, 90, False))
assert _d5["2. progression / bloc médian"].startswith("3 possessions posées passées au milieu") and ": 67 %" in _d5["2. progression / bloc médian"], _d5
assert _d5["3. attaque placée / défense basse"].startswith("2 attaques placées dans le dernier tiers : 50 %"), _d5
assert "1 ballons gagnés" in _d5["4. transition offensive / défensive"], _d5
# construction : un ballon gagné près de son but puis perdu aussitôt n'en est pas une ; une faute subie ne fait pas échouer la progression
_cf = lambda t, x, endx, y=50: dict(_ev(int(t), 52, x=x, endx=endx, qualifiers=_quals("FreekickTaken")), t=t, y=y, endY=y)
_dc = [dict(_ev(5, 52, "BallRecovery", x=10), t=5.0)] + _perte(6) + _pose(8, 10, 30, 60) + _perte(9) + _pose(30, 40, 55, 60) + [_cf(31.5, 60, 55)] + _perte(32)
_c5 = dict(bascules.duels_de_phases(bascules.sequences(_dc, []), _dc, 52, 62, 0, 90, False))
assert _c5["1. construction / pressing haut"].startswith("1 possessions construites depuis son tiers défensif : 100 %"), _c5
assert _c5["2. progression / bloc médian"].startswith("1 possessions posées") and ": 100 %" not in _c5["2. progression / bloc médian"], _c5
# coup franc entre le milieu et le dernier tiers : joué court, une remise en jeu ; envoyé dans la surface, un CPA. Tir tardif après un corner : attaque placée
assert [bascules.sequences([_cf(10, 60, z)], [])[0]["cpa"] for z in (55, 90)] == [False, True]
_tard = [dict(_ev(70, 52, x=99, endx=80, qualifiers=_quals("CornerTaken")), t=70.0), dict(_ev(70, 52, "MissedShots", x=85, isShot=True), t=70.5)]
assert bascules.sequences(_tard)[-1]["tirs"][0]["phase"] == "placee"
# ballon gagné près de son but, deux passes puis perdu : une construction ratée ; elle ne disparaît pas du compte parce qu'elle a échoué vite
_dr = [dict(_ev(5, 52, "BallRecovery", x=10), t=5.0), dict(_ev(5, 52, x=10, endx=20), t=5.05), dict(_ev(5, 52, x=20, endx=30), t=5.1)] + _perte(5.15)
assert [len(bascules.constructions(bascules.sequences(q, [])[:1])) for q in (_dr, _dr[:2] + _perte(5.15))] == [1, 0]
print("OK phases")

# Ballon revenu au gardien puis long ballon et tir en 9 s (Valence 75e) : sortie directe, même si la possession a commencé par un coup franc
_fk = [dict(_ev(74, 52, x=56, endx=45, qualifiers=[{"type": {"displayName": "FreekickTaken"}}]), t=74.0),
       dict(_ev(74, 52, x=45, endx=10), t=74.2), dict(_ev(74, 52, x=5, endx=76), t=74.5), dict(_ev(74, 52, x=77, endx=86), t=74.6),
       dict(_ev(74, 52, "Goal", x=98, isShot=True), t=74.65)]
(s3,) = bascules.sequences(_fk, [])
assert s3["tirs"][0]["phase"] == "directe" and s3["tirs"][0]["delai"] == 9, s3["tirs"]
print("OK sortie directe")

# FotMob : résumé hors ligne (stats par mi-temps, couloirs, tirs par situation, renversement du momentum)
import fotmob
_st = lambda a, b: {"stats": [{"stats": [{"title": "Expected goals (xG)", "stats": [a, b]}]}]}
_fm = {"general": {"homeTeam": {"name": "Real Madrid", "id": 1}, "awayTeam": {"name": "Celta", "id": 2}},
       "content": {"stats": {"Periods": {"All": _st("3.76", "1.51"), "FirstHalf": _st("1.69", "1.33"), "SecondHalf": _st("2.07", "0.17")}},
                   "attackingZones": {"home": {"firstHalf": {"left": 45, "center": 21, "right": 34}}},
                   "shotmap": {"shots": [{"teamId": 1, "situation": "FastBreak", "expectedGoals": 0.5}]},
                   "momentum": {"main": {"data": [{"minute": m, "value": 60 if m < 30 else -60} for m in range(0, 60)]}}}}
_t = "\n".join(fotmob.resumer(_fm))
assert "3.76 | 1.51  /  1.69 | 1.33  /  2.07 | 0.17" in _t and "1re 45 / 21 / 34" in _t and "FastBreak 1 (xG 0.50)" in _t, _t
assert "25'-30'" not in _t and "30'-35' (+60 -> -60)" in _t, _t
_prol = {**_fm, "content": {**_fm["content"], "momentum": {"main": {"data": [{"minute": m, "value": 60 if m < 91 else -60} for m in range(0, 121)]}},
                            "stats": {"Periods": {**_fm["content"]["stats"]["Periods"], "FirstExtraHalf": _st("0.31", "0.05"), "SecondExtraHalf": _st("0.02", "0.04")}}}}
_t = "\n".join(fotmob.resumer(_prol))
assert "2e mi-temps / 1re prolongation / 2e prolongation" in _t and "2.07 | 0.17  /  0.31 | 0.05  /  0.02 | 0.04" in _t, _t
assert "75-90+: +60  90-105+: -60  105-120+: -60" in _t and "90'-95'" in _t, _t
_page, fotmob.page = fotmob.page, lambda adresse: {"general": {}, "content": {"shotmap": {"shots": [{"id": 1, "period": "SecondExtraHalf"}, {"id": 2, "period": "PenaltyShootout"}]}}}
assert [t["id"] for t in fotmob.lire("x")["content"]["shotmap"]["shots"]] == [1], "la série de tirs au but n'est pas du jeu"
fotmob.page = _page
print("OK fotmob")


# FotMob : finition par tireur, stats Opta des joueurs, faits Opta
_fm["content"]["shotmap"]["shots"] += [{"teamId": 1, "playerName": "Espí", "situation": "RegularPlay", "eventType": "Goal",
                                        "expectedGoals": 0.4, "expectedGoalsOnTarget": 0.7}]
_fm["content"]["playerStats"] = {"9": {"name": "Güler", "teamId": 1, "stats": [{"stats": {
    "Minutes played": {"stat": {"value": 90}}, "Chances created": {"stat": {"value": 3}}, "Recoveries": {"stat": {"value": 0}},
    "Successful dribbles": {"stat": {"value": 3, "total": 4}}}}]}}
_fm["content"]["insights"] = [{"type": "team", "teamId": 1, "text": "Have won their last 8 matches"}]
_t = "\n".join(fotmob.resumer(_fm))
assert "Espí (Real Madrid) 1 tirs, 1 buts, xG 0.40, xGOT 0.70" in _t, _t
assert "Güler 90' : occasions créées 3, dribbles réussis 3/4" in _t and "récupérations" not in _t, _t
assert "fait Opta d'avant-match (ne compte pas ce match) : Real Madrid : Have won their last 8 matches" in _t, _t
print("OK fotmob joueurs")

# bascules : couloirs, duos de passes, note à une minute donnée
assert [bascules.couloir(y) for y in (15, 50, 83)] == ["droite", "axe", "gauche"]
_p = lambda pid, ok=1, team=52: {"t": 1, "teamId": team, "playerId": pid, "isTouch": True, "type": {"displayName": "Pass"}, "outcomeType": {"value": ok}}
_acts = [_p(1), _p(2), _p(1), _p(2), _p(1), _p(2), _p(1), _p(2), _p(1), _p(3, team=62)]
assert bascules.duos(_acts, 52, 0, 5) == [(1, 2, 4), (2, 1, 4)], bascules.duos(_acts, 52, 0, 5)  # la dernière passe va à l'adversaire
assert bascules.note_a({"0": 6.0, "10": 6.5, "60": 7.2}, 59.5) == 6.5 and bascules.note_a({"60": 7}, 30) is None
print("OK bascules joueurs")


# duels : règle Opta (tout tacle gagné, dribblé et faute commise perdus), part par période, zones (sens retourné), face-à-face
_d = lambda pid, team, typ, ok, x=50, y=50, t=1.0: {"t": t, "teamId": team, "playerId": pid, "type": {"displayName": typ},
                                                     "outcomeType": {"value": ok}, "period": {"value": 1}, "x": x, "y": y}
assert bascules.GAGNE(_d(1, 52, "Tackle", 0)) and not bascules.GAGNE(_d(1, 52, "Challenge", 0)) and not bascules.GAGNE(_d(1, 52, "Foul", 0))
_duels = [_d(1, 52, "TakeOn", 1, t=1), _d(9, 62, "Challenge", 0, t=1),          # 1 dribble 9
          _d(1, 52, "TakeOn", 0, t=2), _d(9, 62, "Tackle", 0, t=2),             # 9 tacle 1 (ballon sorti : gagné quand même)
          _d(1, 52, "Aerial", 1, x=20, y=90, t=3), _d(9, 62, "Aerial", 0, x=80, y=10, t=3),
          _d(1, 52, "Foul", 1, t=4), _d(9, 62, "Foul", 0, t=4)]
assert round(bascules.mesurer(_duels, [], 52, True, 0, 10)["duels"]) == 75
assert bascules.duels_zones(_duels, 52, 0, 10, mini=1)[0] == ("milieu", "axe", 2, 3), bascules.duels_zones(_duels, 52, 0, 10, mini=1)
assert ("défense", "gauche", 1, 1) in bascules.duels_zones(_duels, 52, 0, 10, mini=1)
assert ("attaque", "droite", 0, 1) in bascules.duels_zones(_duels, 62, 0, 10, mini=1)  # le même duel aérien, vu par l'adversaire
assert bascules.face_a_face(_duels) == [(1, 9, 3, 1)], bascules.face_a_face(_duels)
print("OK duels")

# Quota Bright Data : compteur officiel de l'API, pot commun du compte (zones Web Unlocker et SERP, pas le navigateur), alerte au-delà de 80 %
_vrai_run = m.subprocess.run
def _api(mois, jour=0):
    zones = b'[{"name": "mcp_unlocker", "type": "unblocker"}, {"name": "mcp_serp", "type": "serp"}, {"name": "mcp_browser", "type": "browser_api"}]'
    couts = {"mcp_unlocker": {"back_m0": {"cost": 0.15, "reqs_unblocker": mois - 1}, "back_d0": {"reqs_unblocker": jour}},
             "mcp_serp": {"back_m0": {"reqs_serp": 1}}, "mcp_browser": {"back_m0": {"reqs_unblocker": 999}}}
    def run(cmd, *a, **k):
        url = cmd[-1]
        return _sp.CompletedProcess([], 0, zones if "get_active_zones" in url else json.dumps({"hl_x": couts[url.split("zone=")[1]]}).encode())
    return run
m.subprocess.run, commun.CONFIG = _api(101), {**commun.CONFIG, "brightdata_quota_mois": 5000}
assert m.quota_bright_data() == (101, 5000) and "ALERTE" not in m.ligne_quota() and "(2 %)" in m.ligne_quota()
m.subprocess.run = _api(4100)
assert "ALERTE" in m.ligne_quota(), m.ligne_quota()
m.subprocess.run = _api(210, 12)  # aujourd'hui (back_d0) en plus du mois, pour la tuile du tableau de bord
assert m.usage_bright_data() == (12, 210, 5000), m.usage_bright_data()
m.subprocess.run = _vrai_run
commun._mois_bright[:] = [4500]  # plafond à 90 % : aucune requête envoyée (dépasser suspend le compte)
try:
    m.bright_data("https://example.com")
    raise AssertionError("plafond Bright Data ignoré")
except ValueError as err:
    assert "plafond" in str(err), err
commun._mois_bright.clear()
print("OK quota Bright Data")

# presse du match : conférences des 48 h d'avant, tout (hors mercato) de 1 h 45 à 24 h après
import sqlite3
from datetime import datetime as _dt
_con = sqlite3.connect(":memory:")
_con.execute("CREATE TABLE articles (date, journal, auteur, titre_original, texte, section, mode, lien)")
_con.executemany("INSERT INTO articles VALUES (?, 'AS', '', ?, 'x', ?, ?, 'https://x')", [
    ("2026-12-11T19:00:00", "trop vieille", "actus", "conference"), ("2026-12-12T09:18:59", "avant", "actus", "conference"),
    ("2026-12-12T10:00:00", "avant, pas une conférence", "actus", "info"), ("2026-12-13T21:00:00", "pendant", "actus", "info"),
    ("2026-12-13T22:42:46", "après", "actus", "conference"), ("2026-12-13T23:00:00", "rumeur", "mercato", "info"),
    ("2026-12-14T21:00:00", "trop tard", "actus", "info")])
assert [[x[3] for x in p] for p in m.presse(_con, _dt(2026, 12, 13, 20))] == [["avant"], ["après"]]

# temps continu : chaque période commence après les arrêts de jeu des précédentes ; score juste avant une minute, but contre son camp compris
_d = {"events": [_ev(46, 52), _ev(92, 52, periode=2), _ev(105, 52, periode=3), _ev(119, 52, periode=4), _ev(125, 52, periode=5)]}
_t = bascules.horloge(_d)
assert [_t(1, 46), _t(2, 45), _t(3, 90), _t(4, 105)] == [46, 47, 95, 111], "2, 3 puis 1 min d'arrêts de jeu"
assert bascules.parties_du_match(_d, bascules.preparer(_d)[0]) == [("1re mi-temps", 0, 47), ("2e mi-temps", 47, 95), ("prolongation", 95, 125.1)]
_buts = [dict(_ev(10, 52, "Goal"), t=10), dict(_ev(20, 52, "Goal", qualifiers=_q("OwnGoal")), t=20)]
assert [bascules.score(_match, _buts, t) for t in (10, 11, 21)] == ["0-0", "1-0", "1-1"]

# sorties de sa moitié : seulement les passes de l'équipe, parties de sa moitié, dans la tranche ; réussies et ratées pas confondues
_sorties = [dict(e, t=e["minute"]) for e in (
    _ev(1, 52, x=30, endx=60), _ev(2, 52, x=40, endx=50), _ev(3, 52, x=20, endx=30),  # réussies : deux sorties, une passe courte
    _ev(4, 52, x=30, endx=80, ok=0, qualifiers=_q("Longball")),  # ratée
    _ev(5, 52, x=50, endx=70), _ev(6, 62, x=30, endx=60), _ev(7, 52, "Tackle", x=30), _ev(15, 52, x=30, endx=60))]  # hors compte
assert bascules.franchissement(_sorties, 52, 0, 15) == (2, 75, 1), bascules.franchissement(_sorties, 52, 0, 15)
print("OK horloge, score, sorties de sa moitié")
