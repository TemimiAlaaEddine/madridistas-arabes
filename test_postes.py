"""Tests hors ligne de postes.py : rôles, comptes, score, raisons."""
import json
import sys

import postes

sys.stdout.reconfigure(encoding="utf-8")  # console Windows : l'arabe fait échouer print

# rôles des places du système WhoScored
assert postes.role_place(0, 5) == "gardien"
assert [postes.role_place(2.5, h) for h in (1, 3.5, 9)] == ["latéral", "défenseur central", "latéral"]
assert postes.role_place(5, 3.5) == "milieu défensif" and postes.role_place(6, 3.5) == "relayeur"
assert postes.role_place(7, 5) == "meneur" and postes.role_place(7, 2) == "ailier" and postes.role_place(5, 1) == "latéral"
assert postes.role_place(9, 5) == "avant-centre" and postes.role_place(8.5, 2) == "ailier"

# minutes et rôle : le remplaçant prend la place du sortant
_f = lambda a, b, ids: {"startMinuteExpanded": a, "endMinuteExpanded": b, "playerIds": ids, "formationSlots": [1, 2, 0],
                        "formationPositions": [{"vertical": 0, "horizontal": 5}, {"vertical": 9, "horizontal": 5}]}
_eq = {"formations": [_f(0, 60, [1, 2, 3]), _f(60, 95, [1, 3, 2])]}
assert postes.minutes_et_roles(_eq, 0, 95) == {1: (95, "gardien"), 2: (60, "avant-centre"), 3: (35, "avant-centre")}
print("OK rôles")

# comptes : xA par la passe reliée au tir, but, réception à la relance, être dribblé
_e = lambda t, team, typ, pid, ok=1, x=50, y=50, **k: {"t": t, "teamId": team, "playerId": pid, "type": {"displayName": typ},
                                                        "outcomeType": {"value": ok}, "x": x, "y": y, "isTouch": True, **k}
_q = lambda **v: [{"type": {"displayName": n}, "value": w} for n, w in v.items()]
_acts = [_e(1, 52, "Pass", 10, x=30, endX=60, endY=50, eventId=5), _e(1.05, 52, "Pass", 11, x=60, endX=90, endY=50, eventId=6),
         _e(1.1, 52, "Goal", 12, x=95, isShot=True, isGoal=True, id=99, eventId=7, qualifiers=_q(RelatedEventId="6")),
         _e(2, 62, "TakeOn", 20), _e(2, 52, "Challenge", 11, ok=0)]
c, part, xgot_subi, buts = postes.compter(_acts, {99: 0.4}, {99: 0.7}, 52, 0, 5)
assert c[11]["xa"] == 0.4 and c[11]["recues_relance"] == 1 and c[11]["duels"] == -1 and c[11]["surface"] == 1, c[11]
assert c[11]["prog"] == 0 and c[10]["prog"] == 1, "une passe dans la surface ne compte pas deux fois"
assert c[12]["buts"] == 1 and c[12]["xg"] == 0.4 and round(c[12]["finition"], 2) == 0.6 and c[12]["touches_surface"] == 1, c[12]
assert part == 1 and xgot_subi == 0 and buts == 0
# chaque critère par son sens : occasion ratée punie, penalty marqué peu payé, dribble raté = duel perdu, corner raté pas une perte, faute selon sa conséquence
_tags = lambda *n: [{"type": {"displayName": x}} for x in n]
_sens = [_e(1, 52, "MissedShots", 1, isShot=True, id=1), _e(2, 52, "Goal", 2, isShot=True, isGoal=True, id=2, qualifiers=_tags("Penalty")),
         _e(3, 52, "TakeOn", 1, ok=0), _e(4, 52, "Pass", 1, ok=0, x=99, qualifiers=_tags("CornerTaken")), _e(5, 52, "Pass", 1, ok=0, x=20),
         _e(6, 52, "Error", 3, qualifiers=_tags("LeadingToAttempt")), _e(7, 52, "Error", 4, qualifiers=_tags("LeadingToGoal")),
         _e(8, 52, "Foul", 4, ok=0, qualifiers=_tags("Penalty")), _e(9, 52, "Card", 4, qualifiers=_tags("Red")),
         _e(10, 52, "Goal", 5, isShot=True, isGoal=True, id=3, qualifiers=_tags("OwnGoal"))]
c, *_ = postes.compter(_sens, {1: 0.4, 2: 0.79, 3: 0.5}, {}, 52, 0, 11)
assert round(c[1]["finition"], 2) == -0.4 and round(c[2]["finition"], 2) == 0.21 and c[2]["penalties"] == 1, c
assert (c[1]["duels"], c[1]["duels_n"], c[1]["pertes"], c[1]["pertes_bas"]) == (-1, 1, 1, 1), c[1]
assert (c[3]["erreurs"], c[3]["graves"]) == (1, 0) and c[4]["quoi"] == ["but offert", "penalty provoqué", "carton rouge"] and c[4]["erreurs"] == 0, c
# conduite : reçu à 40, joué à 60 = fait avancer ; pas si l'adversaire a touché le ballon entre les deux, ni après un arrêt de jeu
_cond = lambda t2, *entre: postes.compter([_e(1, 52, "Pass", 1, x=35, endX=40, endY=50), *entre, _e(t2, 52, "Pass", 2, x=60, endX=62, endY=50)], {}, {}, 52, 0, 9)[0][2]["prog"]
assert (_cond(1.1), _cond(1.1, _e(1.05, 62, "Tackle", 9)), _cond(3)) == (1, 0, 0)
assert c[5]["graves"] == 1 and c[5]["buts"] == 0 and c[5]["finition"] == 0, c[5]
# un tacle puis la récupération du même joueur : un seul ballon gagné, sauf si l'adversaire l'a repris entre les deux
_gagne = lambda *entre: postes.compter([_e(1, 52, "Tackle", 1), *entre, _e(1.05, 52, "BallRecovery", 1)], {}, {}, 52, 0, 9)[0][1]["recup"]
assert (_gagne(), _gagne(_e(1.02, 62, "BallTouch", 9))) == (1, 2)
print("OK comptes")

# score : au-dessus du repère = positif ; ne pas faire d'erreur n'est pas une raison
_rep = {"matchs": 1, "roles": {"avant-centre": {k: [1.0, 0.5] for k in postes.POIDS["avant-centre"]}}, "joueurs": {}}
_v = {k: 1.0 for k in postes.POIDS["avant-centre"]} | {"finition": 2.0, "pertes": 0.0}
s, contrib = postes.noter("avant-centre", _v, _rep)
assert round(s - postes.noter("avant-centre", _v | {"graves": 2}, _rep)[0], 2) == 1.2, "deux fautes graves coûtent deux fois plus"
assert s > 0 and contrib["finition"] > 0 and contrib["pertes"] > 0
_c = {k: 0 for k in postes.NOMS} | {"finition": 2.0, "pertes": 0}
r = postes.raisons("avant-centre", _c, _v, contrib)
assert "finition (buts - xG) +2.00" in r and "ballons perdus" not in r, r
print("OK score")

# possession : le même match avec 70 % ou 30 % du ballon vaut pareil si l'écart est celui que la possession explique ; un résultat (xA) n'est pas corrigé
_par_role = {"ailier": [(p, {"prog": 10 * p, "xa": p}) for p in (0.3, 0.4, 0.6, 0.7)]}
_roles = {"ailier": {k: [postes.statistics.mean(v[k] for _, v in _par_role["ailier"]), postes.statistics.pstdev([v[k] for _, v in _par_role["ailier"]])] for k in ("prog", "xa")}}
_ref = {"roles": _roles, "possession": postes.effets_possession(_par_role, _roles)}
_egal = [postes.a_ballon_egal(v, "ailier", p, _ref) for p, v in _par_role["ailier"]]
assert {round(v["prog"], 6) for v in _egal} == {5.0} and [v["xa"] for v in _egal] == [0.3, 0.4, 0.6, 0.7], _egal
print("OK possession")

# entrée courte : au même rythme, 22 minutes rapportent un quart de 90 ; un but marqué compte en entier
_vite = {k: 1.0 for k in postes.POIDS["avant-centre"]} | {"touches_surface": 1.5}
_n = lambda v, m: postes.noter("avant-centre", v, _rep, m)[1]
assert round(_n(_vite, 22.5)["touches_surface"] / _n(_vite, 90)["touches_surface"], 2) == 0.25
assert _n(_vite, 22.5)["finition"] > _n(_vite, 90)["finition"], "le même résultat en moins de temps vaut au moins autant"
print("OK entrée courte")

# repères : recalculés seulement quand matchs/ en contient plus (sur GitHub, un seul match est présent : jamais)
import tempfile
from pathlib import Path
_ici, _refaire, _appels = postes.ICI, postes.construire_reperes, []
postes.construire_reperes = lambda: _appels.append(1)
_n_rep = json.loads(postes.REPERES.read_text(encoding="utf-8"))["matchs"]
with tempfile.TemporaryDirectory() as _t:
    postes.ICI = Path(_t)
    for _i in range(_n_rep + 1):
        (Path(_t) / "matchs" / str(_i)).mkdir(parents=True)
        (Path(_t) / "matchs" / str(_i) / "whoscored.html").touch()
        assert postes.actualiser_reperes() == (_i + 1 > _n_rep)
postes.ICI, postes.construire_reperes = _ici, _refaire
assert len(_appels) == 1
print("OK repères")

# sélection, par rapport à la moyenne de l'équipe : meilleur de chaque ligne au-dessus, complété jusqu'à 3, puis en difficulté, remplaçant, habitudes
_ev = lambda s, pid, role: (s, pid, role, 90, {}, {}, {})
_evals = [_ev(0.9, 1, "latéral"), _ev(0.5, 2, "meneur"), _ev(0.1, 3, "ailier"), _ev(-0.6, 4, "milieu défensif"),
          _ev(0.45, 5, "ailier"), _ev(0.0, 6, "défenseur central")]
_ch = postes.marquants(_evals, remplacants={5}, habit=lambda e: 2.0 if e[1] == 6 else 0)
assert [(m, e[1]) for m, e in _ch] == [("parmi les meilleurs", 1), ("parmi les meilleurs", 2), ("parmi les meilleurs", 5),
                                       ("en difficulté", 4), ("hors de ses habitudes", 6)], _ch
_bas = [_ev(e[0] - 1, *e[1:3]) for e in _evals]  # toute l'équipe plus bas contre un grand adversaire : mêmes joueurs choisis
assert [(m, e[1]) for m, e in postes.marquants(_bas, {5}, lambda e: 2.0 if e[1] == 6 else 0)] == [(m, e[1]) for m, e in _ch]
print("OK sélection")

# /joueur : évaluation d'un joueur sur un match enregistré, et forme sur ses derniers matchs (seulement si les pages sont là)
import pathlib
if pathlib.Path("matchs/2026-11-21-celta-vigo/whoscored.html").exists():
    _e = postes.evaluer_joueur("matchs/2026-11-21-celta-vigo", "guler")
    assert _e["nom"] == "Arda Güler" and _e["role"] == "meneur" and _e["minutes"] >= 90, _e
    assert postes.evaluer_joueur("matchs/2026-11-21-celta-vigo", "personne") is None
    _f = postes.forme("guler", 3)
    assert _f[0].startswith("Arda Güler, ses 3 derniers matchs") and any("bilan" in l for l in _f) and any("totaux" in l for l in _f), _f
    from datetime import date
    assert postes.debut_saison(date(2026, 11, 22)) == "2026-08-01" and postes.debut_saison(date(2027, 3, 1)) == "2026-08-01"
    assert "la saison" in postes.forme("guler", aujourdhui=date(2026, 11, 22))[0]
    print("OK joueur")
