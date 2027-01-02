"""Évaluation des joueurs selon leur rôle (étape 6 de bascules.py).

Usage : python postes.py --reperes          (recalcule reperes_postes.json à partir des matchs enregistrés dans matchs/)
        python postes.py matchs/AAAA-MM-JJ-adversaire   (évaluation seule d'un match)
        python postes.py matchs/AAAA-MM-JJ-adversaire --joueur guler   (un joueur du Real sur ce match ; commande /joueur)
        python postes.py --joueur guler [5]     (sa saison, matchs enregistrés depuis le 1er août ; avec 5 : ses 5 derniers ; commande /joueur)
Méthode : 1. le rôle de chaque joueur vient de sa place dans le système WhoScored (remplaçants compris), corrigé par son couloir
réel (un ailier qui joue dans l'axe est jugé comme un meneur) ; 2. chaque rôle a ses critères, positifs et négatifs, comptés dans
les actions Opta de WhoScored (xG, xGOT de FotMob) ; 3. tout est ramené à 90 minutes et à une possession de 50 % (l'effet du ballon sur
chaque critère est mesuré dans les matchs enregistrés, pas supposé), puis comparé au repère du rôle (moyenne et écart des joueurs du
même rôle dans ces matchs, les deux équipes) ; 4. le joueur est aussi comparé à lui-même (ses matchs
enregistrés) : « hors de ses habitudes ». Ce que les actions ne voient pas : courses et appels sans ballon, pressing sans contact,
placement ; une observation de l'utilisateur (observations.py) le complète.
"""
import json
import statistics
import sys
from pathlib import Path

import bascules
import whoscored

ICI = Path(__file__).parent
REPERES = ICI / "reperes_postes.json"
REAL = 52  # Real Madrid sur WhoScored
LIGNES = {"défense": ("gardien", "défenseur central", "latéral"), "milieu": ("milieu défensif", "relayeur", "meneur"),
          "attaque": ("ailier", "avant-centre")}
# Chaque critère a un sens, bon ou mauvais, à tous les postes (choix de l'utilisateur, 2026-12-28) : un but vaut selon sa difficulté et
# une occasion ratée selon sa facilité (buts - xG) ; une erreur qui offre un tir coûte un peu, une faute grave un prix fixe (FAUTE_GRAVE) ;
# un duel perdu coûte ce qu'un duel gagné rapporte ; perdre le ballon coûte, davantage près de son but.
# Seul un volume d'actions ne prouve rien (dégagements, tirs, centres, passes faciles) : il n'est pas jugé. Poids négatif : pénalise.
POIDS = {
    # le nombre d'arrêts dépend surtout des tirs adverses : seuls les buts évités jugent les arrêts
    "gardien": {"buts_evites": 3, "sorties": 0.5, "relances_pct": 1, "erreurs": -1},
    "défenseur central": {"duels": 2, "recup": 1, "contres": 1, "prog": 1.5, "xa": 1, "finition": 0.5, "pertes": -0.5, "pertes_bas": -1.5, "erreurs": -1},
    "latéral": {"duels": 1.5, "recup": 1, "prog": 1, "surface": 1.5, "xa": 1.5, "recues_prog": 0.5, "finition": 0.5, "pertes": -0.5,
                "pertes_bas": -1, "erreurs": -1},
    "milieu défensif": {"duels": 1.5, "recup": 2, "prog": 2, "recues_relance": 1, "xa": 1, "finition": 0.5, "pertes": -0.5, "pertes_bas": -1.5, "erreurs": -1},
    "relayeur": {"duels": 1, "recup_haut": 1, "prog": 1.5, "surface": 1, "xa": 1, "recues_lignes": 1, "touches_surface": 1, "finition": 1,
                 "pertes": -1, "pertes_bas": -0.5, "erreurs": -1},
    "meneur": {"duels": 1, "dribbles_g": 1, "recup_haut": 0.5, "prog": 1, "surface": 1.5, "xa": 2, "recues_lignes": 1.5, "touches_surface": 0.5,
               "finition": 1, "pertes": -1, "pertes_bas": -0.5, "erreurs": -1},
    "ailier": {"duels": 1, "dribbles_g": 1.5, "recup_haut": 0.5, "surface": 1, "xa": 2, "recues_prog": 1, "touches_surface": 1, "finition": 1,
               "pertes": -1, "pertes_bas": -0.5, "erreurs": -1},
    "avant-centre": {"duels": 1, "recup_haut": 0.5, "xa": 1, "recues_lignes": 0.5, "touches_surface": 1.5, "finition": 2, "pertes": -1, "erreurs": -1},
}
FAUTE_GRAVE = 0.6  # retiré du score par but offert, penalty provoqué, rouge ou but contre son camp : trop rare pour se comparer à une moyenne
NOMS = {
    "buts_evites": "buts évités", "sorties": "sorties aériennes ou hors de la surface", "relances_pct": "% de relances réussies",
    "erreurs": "erreurs qui offrent un tir", "graves": "fautes graves", "duels": "duels", "duels_g": "duels gagnés", "contres": "tirs ou passes contrés",
    "prog": "passes (hors surface) ou conduites qui font avancer de 15 m", "pertes": "ballons perdus", "pertes_bas": "ballons perdus dans son tiers",
    "recup": "ballons récupérés", "recup_haut": "ballons récupérés dans la moitié adverse", "surface": "passes dans la surface", "xa": "xA", "xg": "xG",
    "recues_prog": "passes reçues qui font avancer de 15 m", "recues_relance": "passes reçues à la relance", "recues_lignes": "passes reçues entre les lignes",
    "touches_surface": "ballons touchés dans la surface", "cles": "passes clés", "dribbles_g": "dribbles réussis", "finition": "finition (buts - xG)", "buts": "buts",
}
RATIOS = {"relances_pct"}  # déjà un pourcentage : pas ramené à 90 minutes
SANS_DUREE = {"buts_evites", "finition", "graves", "xg", "xa"}  # un résultat, pas un rythme : ni ramené à 90 minutes ni corrigé par la possession (décimaux)
CPA_BOTTE = {"CornerTaken", "FreekickTaken"}
CONDUITE_SECONDES = 15  # au-delà, le jeu s'est arrêté entre les deux touches


def role_place(v, h):
    """Rôle d'une place du système WhoScored (vertical 0 = gardien à 9 = attaque, horizontal 0 à 10 d'un côté à l'autre)."""
    large = h <= 2 or h >= 8
    if v == 0:
        return "gardien"
    if v <= 3:
        return "latéral" if h <= 1 or h >= 9 else "défenseur central"
    if v >= 8.5:
        return "ailier" if h <= 2.5 or h >= 7.5 else "avant-centre"
    if large:
        return "latéral" if v <= 5.5 and (h <= 1 or h >= 9) else "ailier"
    if v <= 5.5:
        return "milieu défensif" if v <= 5 or h == 5 else "relayeur"
    return "relayeur" if v < 6.5 and h != 5 else "meneur"


def minutes_et_roles(equipe, a, b):
    """{id joueur: (minutes jouées entre a et b, rôle le plus tenu)} d'après les systèmes successifs de l'équipe."""
    temps = {}
    for f in equipe["formations"]:
        debut, fin = max(f.get("startMinuteExpanded", 0), a), min(f.get("endMinuteExpanded", 200), b)
        if fin <= debut:
            continue
        for pid, slot in zip(f["playerIds"], f["formationSlots"]):
            if slot:
                p = f["formationPositions"][slot - 1]
                r = temps.setdefault(pid, {})
                r[role_place(p["vertical"], p["horizontal"])] = r.get(role_place(p["vertical"], p["horizontal"]), 0) + fin - debut
    return {pid: (sum(r.values()), max(r, key=r.get)) for pid, r in temps.items()}


def compter(actions, xg, xgot, equipe, a, b):
    """Comptes bruts de chaque joueur de l'équipe entre a et b : {id: {critère: nombre}}, plus sa part du ballon."""
    ok = lambda e: e["outcomeType"]["value"] == 1
    c = {}
    get = lambda pid: c.setdefault(pid, {k: 0 for k in NOMS if k not in RATIOS} | {"passes": 0, "passes_ok": 0, "duels_n": 0, "penalties": 0, "y": [], "quoi": []})
    ev = [e for e in actions if a <= e["t"] < b]
    par_id = {(e["teamId"], e.get("eventId")): e for e in ev}
    passes = [e for e in ev if e["type"]["displayName"] == "Pass"]
    part = sum(e["teamId"] == equipe for e in passes) / len(passes) if passes else 0.5
    ballon = None  # (joueur, x, t) : qui a le ballon, et où il l'a reçu ou touché en dernier
    gagnant = None  # dernier joueur à avoir gagné ce ballon, tant que l'adversaire ne l'a pas repris
    for i, e in enumerate(ev):
        if e["teamId"] != equipe or "playerId" not in e:
            if e.get("isTouch"):
                ballon = gagnant = None
            continue
        typ, q, j = e["type"]["displayName"], bascules.quals(e), get(e["playerId"])
        if e.get("isTouch"):  # conduite : WhoScored ne la donne pas, on la lit entre deux touches du même joueur
            j["prog"] += bool(ballon) and ballon[0] == e["playerId"] and e["x"] - ballon[1] >= 15 and e["t"] - ballon[2] <= CONDUITE_SECONDES / 60
            ballon = (e["playerId"], e["x"], e["t"])
            j["y"].append(e["y"])
            j["touches_surface"] += bascules.SURFACE(e["x"], e["y"])
        if typ == "Pass":
            j["passes"] += 1
            j["passes_ok"] += ok(e)
            if ok(e) and "endX" in e:
                surface = bascules.SURFACE(e["endX"], e["endY"])
                j["surface"] += surface
                j["prog"] += e["endX"] - e["x"] >= 15 and not surface  # une passe ne compte qu'une fois
                suite = next((z for z in ev[i + 1:i + 6] if z.get("isTouch") and "playerId" in z), None)
                if suite and suite["teamId"] == equipe and suite["playerId"] != e["playerId"]:
                    r = get(suite["playerId"])
                    ballon = (suite["playerId"], e["endX"], e["t"])
                    r["recues_relance"] += e["x"] < 40  # il s'est offert à la relance et a été trouvé
                    r["recues_lignes"] += 50 <= e["endX"] <= 80 and 25 <= e["endY"] <= 75
                    r["recues_prog"] += e["endX"] - e["x"] >= 15
            j["cles"] += "KeyPass" in q
        if typ in bascules.DUELS:  # dribbles, tacles, duels aériens, fautes ; être dribblé est un duel perdu
            gagne = bool(bascules.GAGNE(e))
            j["duels_n"] += 1
            j["duels_g"] += gagne
            j["duels"] += 1 if gagne else -1
        j["dribbles_g"] += typ == "TakeOn" and ok(e)
        # un dribble raté est déjà un duel perdu ; un corner ou un coup franc raté n'est pas une perte
        if typ == "Dispossessed" or (typ in ("Pass", "BallTouch") and not ok(e) and not q & CPA_BOTTE):
            j["pertes"] += 1
            j["pertes_bas"] += e["x"] < 33.3
        if typ in bascules.RECUP and ok(e) and gagnant != e["playerId"]:  # un tacle puis la récupération du même joueur : un seul ballon gagné
            gagnant = e["playerId"]
            j["recup"] += 1
            j["recup_haut"] += e["x"] >= 50
        j["contres"] += typ == "BlockedPass" or (typ == "Save" and "OutfielderBlock" in q)
        grave = ("but offert" if typ == "Error" and "LeadingToGoal" in q else "penalty provoqué" if typ == "Foul" and "Penalty" in q and not ok(e)
                 else "carton rouge" if typ == "Card" and q & {"Red", "SecondYellow"} else "but contre son camp" if typ == "Goal" and "OwnGoal" in q else None)
        if grave:
            j["graves"] += 1
            j["quoi"].append(grave)
        j["erreurs"] += typ == "Error" and not grave
        if typ in ("Claim", "Punch", "KeeperSweeper") and ok(e):
            j["sorties"] += 1
        if e.get("isShot") and "OwnGoal" not in q:
            but = bool(e.get("isGoal"))
            j["buts"] += but
            j["penalties"] += but and "Penalty" in q
            j["xg"] += xg.get(int(e["id"]), 0)
            j["finition"] += but - xg.get(int(e["id"]), 0)
            lien = next((x.get("value") for x in e.get("qualifiers", []) if x["type"]["displayName"] == "RelatedEventId"), None)
            passe = par_id.get((equipe, int(lien))) if lien else None
            if passe and "playerId" in passe and passe["playerId"] != e["playerId"]:
                get(passe["playerId"])["xa"] += xg.get(int(e["id"]), 0)
    # tirs adverses cadrés : xGOT subi et buts encaissés, pour le gardien de l'équipe
    subis = [e for e in ev if e["teamId"] != equipe and e.get("isShot") and "OwnGoal" not in bascules.quals(e)]
    return c, part, sum(xgot.get(int(e["id"]), 0) for e in subis) if xgot is not None else None, sum(bool(e.get("isGoal")) for e in subis)


def valeurs(c, minutes, role):
    """Critères d'un joueur ramenés à 90 minutes."""
    k90 = 90 / max(minutes, 1)
    v = {}
    for k in NOMS:
        if k in RATIOS:
            continue
        x = c.get(k, 0)
        v[k] = None if x is None else x * (1 if k in SANS_DUREE else k90)
    if role == "gardien":
        v["relances_pct"] = 100 * c["passes_ok"] / c["passes"] if c["passes"] >= 10 else None
    return v


def echelle(moy, ecart):
    """Écart d'un repère, avec un minimum : un critère presque constant ne fait pas exploser le score."""
    return max(ecart, 0.1 * abs(moy), 0.05)


def effets_possession(par_role, roles):
    """{critère: ce que change une possession de 0 à 100 %, en écarts du rôle}, mesuré sur tous les joueurs enregistrés (droite la plus proche)."""
    effets = {}
    for k in NOMS:
        pts = [(part - 0.5, (v[k] - roles[r][k][0]) / echelle(*roles[r][k])) for r, vs in par_role.items() for part, v in vs
               if k not in SANS_DUREE and k in roles[r] and v.get(k) is not None]
        if len({p for p, _ in pts}) > 1:
            effets[k] = statistics.linear_regression(*zip(*pts)).slope
    return effets


def a_ballon_egal(v, role, part, reperes):
    """Critères d'un joueur tels qu'ils seraient avec 50 % du ballon : avoir le ballon n'est ni un mérite ni une faute."""
    rep = reperes["roles"].get(role, {})
    return {k: x - reperes["possession"][k] * (part - 0.5) * echelle(*rep[k]) if x is not None and k in rep and k in reperes["possession"] else x
            for k, x in v.items()}


def evaluer_equipe(d, actions, xg, xgot, cote, a, b, mini=20):
    """(part du ballon, [(id, rôle, minutes, comptes, valeurs brutes)]) des joueurs d'une équipe ayant joué au moins `mini` minutes entre a et b."""
    equipe = d[cote]
    c, part, xgot_subi, buts = compter(actions, xg, xgot, equipe["teamId"], a, b)
    out = []
    for pid, (m, role) in minutes_et_roles(equipe, a, b).items():
        if m < mini or pid not in c:
            continue
        ys = c[pid]["y"]
        if ys and role in ("ailier", "meneur"):  # le couloir réel prime sur la place du système
            axe = 37 <= statistics.mean(ys) <= 63
            role = "meneur" if axe and role == "ailier" else "ailier" if not axe and role == "meneur" else role
        if role == "gardien":  # xGOT des tirs adverses cadrés moins buts encaissés pendant qu'il était là
            c[pid]["buts_evites"] = xgot_subi - buts if xgot_subi is not None else None
        if xgot is None:
            c[pid]["finition"] = None
        out.append((pid, role, m, c[pid], valeurs(c[pid], m, role)))
    return part, out


def preparer(d, fm):
    actions, _, xg = bascules.preparer(d, None, fm)
    xgot = {s["id"]: s.get("expectedGoalsOnTarget") or 0 for s in (fm["content"].get("shotmap") or {}).get("shots") or []} if fm else None
    return actions, xg, xgot


def force_adversaire(dossier):
    """Points UEFA de l'adversaire d'un match enregistré ; FotMob dit si la compétition est espagnole."""
    import uefa
    fm = Path(dossier) / "fotmob.json"
    return uefa.points(Path(dossier).name[11:], fm.exists() and json.loads(fm.read_text(encoding="utf-8"))["general"].get("countryCode") == "ESP")


def construire_reperes():
    """Repères par rôle (moyenne, écart) et habitudes de chaque joueur, sur les matchs entiers (45 minutes au moins) de matchs/."""
    par_role, par_joueur, real, n = {}, {}, [], 0
    for f in sorted(ICI.glob("matchs/*/whoscored.html")):
        d, actions, xg, xgot, fin = charger(f.parent)
        n += 1
        for cote in ("home", "away"):
            part, evals = evaluer_equipe(d, actions, xg, xgot, cote, 0, fin, mini=45)
            if d[cote]["teamId"] == REAL:
                real.append((force_adversaire(f.parent), part, evals))
            for pid, role, m, _, v in evals:
                par_role.setdefault(role, []).append((part, v))
                par_joueur.setdefault(str(pid), []).append((role, part, v))
    stat = lambda vs, k: [x for x in (v.get(k) for v in vs) if x is not None]
    roles = {r: {"n": len(vs)} | {k: [statistics.mean(x), statistics.pstdev(x)] for k in NOMS if len(x := stat([v for _, v in vs], k)) >= 3}
             for r, vs in par_role.items()}
    reperes = {"matchs": n, "roles": roles, "possession": effets_possession(par_role, roles)}
    reperes["joueurs"] = {pid: {"n": len(vs)} | {k: statistics.mean(x) for k in NOMS if (x := stat(egaux, k))} for pid, vs in par_joueur.items()
                          if len(vs) >= 3 for egaux in [[a_ballon_egal(v, role, part, reperes) for role, part, v in vs]]}
    # ce que la note du Real perd par point UEFA de l'adversaire : le prix de la difficulté est mesuré, pas choisi
    forces = [p for p, _, _ in real]
    notes = [statistics.mean(e[0] for e in noter_equipe(part, evals, reperes)) for _, part, evals in real]
    reperes["adversaire"] = {"moyenne": statistics.mean(forces), "prix": -statistics.linear_regression(forces, notes).slope}
    REPERES.write_text(json.dumps(reperes, ensure_ascii=False, indent=1), encoding="utf-8")
    return n, {r: v["n"] for r, v in roles.items()}


def actualiser_reperes():
    """Recalcule les repères si matchs/ contient plus de matchs qu'eux (jamais sur GitHub, où seul le match du jour est présent)."""
    if len(list(ICI.glob("matchs/*/whoscored.html"))) <= json.loads(REPERES.read_text(encoding="utf-8"))["matchs"]:
        return False
    construire_reperes()
    return True


def duree(minutes):
    """Part du match jouée : 20 minutes prouvent moins que 90."""
    return min(1, minutes / 90)


def noter(role, v, reperes, minutes=90):
    """Score du joueur dans son rôle (moyenne pondérée des écarts à ce qu'un joueur moyen du rôle fait dans le même temps, de -3 à 3, moins ses
    fautes graves) et contributions de chaque critère. Une entrée courte rapporte donc selon sa durée ; un but ou une xA compte en entier."""
    rep, joue = reperes["roles"].get(role, {}), duree(minutes)
    contrib = {}
    for k, w in POIDS[role].items():
        if v.get(k) is None or k not in rep:
            continue
        moy, ecart = rep[k]
        z = (v[k] - moy * joue if k in SANS_DUREE else (v[k] - moy) * joue) / echelle(moy, ecart)
        contrib[k] = w * max(-3, min(3, z))
    return sum(contrib.values()) / sum(abs(w) for w in POIDS[role].values()) - FAUTE_GRAVE * v.get("graves", 0), contrib


def noter_equipe(part, evals, reperes):
    """[(score, id, rôle, minutes, comptes, valeurs à ballon égal, contributions)] d'après evaluer_equipe."""
    egaux = [(pid, role, m, c, a_ballon_egal(v, role, part, reperes)) for pid, role, m, c, v in evals]
    return [(s, pid, role, m, c, v, contrib) for pid, role, m, c, v in egaux for s, contrib in [noter(role, v, reperes, m)]]


def montrer(k, c, v):
    """Valeur réelle d'un critère, telle qu'on la cite (compte du match, pas le rythme par 90 minutes)."""
    if k in RATIOS:
        return f"{100 * c['passes_ok'] / c['passes']:.0f} {NOMS[k]}"
    if k == "duels":
        return f"duels gagnés : {c['duels_g']} sur {c['duels_n']}"
    if k in SANS_DUREE:
        return f"{NOMS[k]} {c[k]:+.2f}" if k in ("buts_evites", "finition") else f"{NOMS[k]} {c[k]:.2f}"
    return f"{c[k]:g} {NOMS[k]}"


def habitudes(pid, role, m, v, reperes):
    """[(écart, texte)] des critères où le joueur s'éloigne nettement de ses propres matchs (1,5 écart du rôle, selon la durée jouée), du plus
    grand au plus petit ; [] s'il n'en a pas au moins 3 enregistrés."""
    h, rep = reperes["joueurs"].get(str(pid), {}), reperes["roles"].get(role, {})
    zs = [((v[k] - h[k]) * duree(m) / echelle(h[k], rep[k][1]), k) for k in POIDS[role]
          if k in h and k in rep and v.get(k) is not None and k not in SANS_DUREE]
    return sorted(((abs(z), f"{NOMS[k]} {'au-dessus' if z > 0 else 'en dessous'} de ses habitudes") for z, k in zs if abs(z) >= 1.5), reverse=True)


def decisif(c):
    """Buts et fautes graves, à lire à côté du score : un joueur peut marquer et mal jouer."""
    buts = f" ; {c['buts']} but{'s' if c['buts'] > 1 else ''}" + (f" dont {c['penalties']} penalty" if c["penalties"] else "") if c["buts"] else ""
    return buts + (f" ; {', '.join(c['quoi'])}" if c["quoi"] else "")


def raisons(role, c, v, contrib):
    """Les critères qui font le score, en nombres réels : points forts (critères positifs au-dessus du repère) et points faibles
    (critères positifs en dessous, ou négatifs au-dessus : être dribblé, perdre le ballon). Ne pas faire d'erreur n'est pas une raison."""
    plus = [montrer(k, c, v) for k, x in sorted(contrib.items(), key=lambda i: -i[1]) if x > 0.5 and POIDS[role][k] > 0][:3]
    moins = [montrer(k, c, v) for k, x in sorted(contrib.items(), key=lambda i: i[1]) if x < -0.5][:2]
    return (" ; points forts : " + ", ".join(plus) if plus else "") + (" ; points faibles : " + ", ".join(moins) if moins else "")


def marquants(evals, remplacants, habit):
    """Les 3 à 5 joueurs du Real à présenter, un tweet chacun : [(motif, éval)]. Tout se juge par rapport à la moyenne de l'équipe ce soir-là
    (même adversaire pour tous) : le meilleur de chaque ligne s'il est au-dessus, complété par les meilleurs (+0,15 au moins) jusqu'à 3 ; puis celui
    qui est en difficulté (-0,3 ou moins), le remplaçant qui a pesé (+0,2 ou plus) et celui qui sort le plus de ses habitudes, s'ils ne sont pas déjà choisis."""
    tri = sorted(evals, key=lambda e: -e[0])
    ecart = lambda e: e[0] - statistics.mean(x[0] for x in evals)
    choix = []
    pris = lambda e: any(e[1] == x[1][1] for x in choix)
    for roles in LIGNES.values():
        e = next((e for e in tri if e[2] in roles), None)
        if e and ecart(e) >= 0.2:
            choix.append(("parmi les meilleurs", e))
    for e in tri:
        if len(choix) >= 3 or ecart(e) < 0.15:
            break
        if not pris(e):
            choix.append(("parmi les meilleurs", e))
    choix.sort(key=lambda x: -x[1][0])
    if tri and ecart(tri[-1]) <= -0.3 and not pris(tri[-1]):
        choix.append(("en difficulté", tri[-1]))
    entre = next((e for e in tri if e[1] in remplacants and ecart(e) >= 0.2 and not pris(e)), None)
    if entre and len(choix) < 5:
        choix.append(("a changé le match en entrant", entre))
    hors = max((e for e in tri if not pris(e) and habit(e)), key=habit, default=None)
    if hors and len(choix) < 5:
        choix.append(("hors de ses habitudes", hors))
    for e in tri:  # au moins 3 tweets
        if len(choix) >= 3:
            break
        if not pris(e):
            choix.append(("à noter", e))
    return choix[:5]


def rapport(d, actions, xg, xgot, parties, reperes=None):
    """Lignes de l'étape 6 : sur le match, chaque joueur du Real par ligne et, pour l'adversaire, le plus haut et le plus bas de
    chaque ligne ; par partie du match (bascules.parties_du_match), le plus haut et le plus bas de chaque ligne du Real."""
    reperes = reperes or json.loads(REPERES.read_text(encoding="utf-8"))
    noms = {int(k): v for k, v in d["playerIdNameDictionary"].items()}
    real = "home" if d["home"]["teamId"] == REAL else "away"
    lignes = [f"  (repères : {reperes['matchs']} matchs enregistrés ; score de -3 à 3, 0 = joueur moyen du même rôle, à comparer à la moyenne de l'équipe ce soir-là ; raisons en nombres "
              "réels ; « habitudes » = comparé à ses propres matchs enregistrés ; ni les appels sans ballon ni le placement ne sont mesurés)"]

    def ligne_joueur(e, prefixe=""):
        s, pid, role, m, c, v, contrib = e
        hab = [t for _, t in habitudes(pid, role, m, v, reperes)[:2]]
        return (f"    {prefixe}{noms.get(pid, '?')} ({role}, {m:.0f}', score {s:+.1f}){decisif(c)}{raisons(role, c, v, contrib)}"
                + (f" ; {', '.join(hab)}" if hab else ""))

    def evaluer(cote, a, b, mini):
        return noter_equipe(*evaluer_equipe(d, actions, xg, xgot, cote, a, b, mini), reperes)

    for titre, a, b, cotes, mini in [("match", 0, parties[-1][2], (real, "away" if real == "home" else "home"), 30),
                                     *((nom, debut, fin, (real,), 20) for nom, debut, fin in parties)]:
        lignes.append(f"  {titre}")
        for cote in cotes:
            evals = evaluer(cote, a, b, mini)
            if evals:
                lignes.append(f"   {d[cote]['name']} : moyenne de l'équipe {statistics.mean(e[0] for e in evals):+.1f}")
            for ligne, roles in LIGNES.items():
                ls = sorted((e for e in evals if e[2] in roles), key=lambda e: -e[0])
                if cote == real and titre == "match":
                    lignes.append(f"   {d[cote]['name']} - {ligne}")
                    lignes += [ligne_joueur(e) for e in ls]
                    if ligne == "attaque":  # dernière ligne : la sélection pour les tweets joueurs
                        remp = {p["playerId"] for p in d[cote]["players"] if not p.get("isFirstEleven")}
                        habit = lambda e: max((z for z, _ in habitudes(e[1], e[2], e[3], e[5], reperes)), default=0)  # 0 : rien d'inhabituel
                        lignes.append("   sélection pour les tweets joueurs (un tweet chacun) :")
                        lignes += [ligne_joueur(e, f"{motif} : ") for motif, e in marquants(evals, remp, habit)]
                else:
                    choix = [("le plus haut", ls[0])] + ([("le plus bas", ls[-1])] if len(ls) > 1 else []) if ls else []
                    lignes += [ligne_joueur(e, f"{d[cote]['name']} - {ligne}, {etiquette} : ") for etiquette, e in choix]
    return lignes


def charger(dossier):
    """Page WhoScored et FotMob d'un match enregistré : (d, actions, xg, xgot, fin)."""
    dossier = Path(dossier)
    d = whoscored.lire((dossier / "whoscored.html").read_text(encoding="utf-8"))
    fm = json.loads((dossier / "fotmob.json").read_text(encoding="utf-8")) if (dossier / "fotmob.json").exists() else None
    actions, xg, xgot = preparer(d, fm)
    return d, actions, xg, xgot, max(e["t"] for e in actions) + 0.1


def evaluer_joueur(dossier, nom, reperes=None, mini=15):
    """Évaluation d'un joueur du Real sur un match enregistré (nom sans accents, en partie : « guler ») :
    dict (nom, rôle, minutes, score, raisons, habitudes, comptes) ou None s'il n'a pas joué `mini` minutes. `valeur`, pour comparer ses matchs
    entre eux : écart à la note de l'équipe, plus un bonus (ou un malus) selon la force de l'adversaire (choix de l'utilisateur, 2026-12-28)."""
    from connaissance import sans_accents
    from match import courses
    reperes = reperes or json.loads(REPERES.read_text(encoding="utf-8"))
    d, actions, xg, xgot, fin = charger(dossier)
    noms = {int(k): v for k, v in d["playerIdNameDictionary"].items()}
    cote = "home" if d["home"]["teamId"] == REAL else "away"
    evals = noter_equipe(*evaluer_equipe(d, actions, xg, xgot, cote, 0, fin, mini=mini), reperes)
    equipe = statistics.mean(e[0] for e in evals if e[3] >= 30)
    force = force_adversaire(dossier)
    for s, pid, role, m, c, v, contrib in evals:
        if sans_accents(nom) in sans_accents(noms.get(pid, "")):
            course = courses(dossier).get(next(p["shirtNo"] for p in d[cote]["players"] if p["playerId"] == pid))
            return {"nom": noms[pid], "role": role, "minutes": round(m), "score": s, "equipe": equipe, "uefa": force,
                    "valeur": s - equipe + reperes["adversaire"]["prix"] * (force - reperes["adversaire"]["moyenne"]),
                    "raisons": (decisif(c) + raisons(role, c, v, contrib) + (f" ; a couru {course}" if course else "")).strip(" ;"),
                    "habitudes": [t for _, t in habitudes(pid, role, m, v, reperes)[:2]], "contrib": contrib, "comptes": c,
                    "adversaire": d["away" if cote == "home" else "home"]["name"], "score_match": d.get("score")}
    return None


def debut_saison(jour):
    """1er août de la saison en cours (la saison 2026-27 commence le 2026-08-01)."""
    return f"{jour.year if jour.month >= 8 else jour.year - 1}-08-01"


def forme(nom, n=None, aujourdhui=None):
    """Lignes de la saison d'un joueur (n=None : tous ses matchs enregistrés depuis le 1er août) ou de ses n derniers matchs :
    un match par ligne, puis les totaux, le bilan (valeur moyenne, meilleur et moins bon match), les critères réguliers et la tendance."""
    from datetime import date
    reperes = json.loads(REPERES.read_text(encoding="utf-8"))
    depuis = debut_saison(aujourdhui or date.today())
    evals, joues = [], 0
    for f in sorted(ICI.glob("matchs/*/whoscored.html")):
        if f.parent.name[:10] < depuis:
            continue
        joues += 1
        e = evaluer_joueur(f.parent, nom, reperes, mini=1)  # toutes ses apparitions, pour les totaux (but du remplaçant entré tard)
        if e:
            evals.append((f.parent.name[:10], e))
    if n:
        evals = evals[-n:]
    toutes, evals = evals, [x for x in evals if x[1]["minutes"] >= 15]  # le score par poste demande 15 minutes
    if not evals:
        return [f"{nom} : aucun match enregistré cette saison avec au moins 15 minutes jouées"]
    quoi = (f"ses {len(toutes)} derniers matchs" if n else
            f"la saison : {len(toutes)} matchs joués, dont {len(evals)} à 15 minutes ou plus, sur les {joues} matchs enregistrés depuis le {depuis}")
    lignes = [f"{evals[-1][1]['nom']}, {quoi} (score de -3 à 3, 0 = joueur moyen du rôle) :"]
    for jour, e in evals:
        lignes.append(f"  {jour} contre {e['adversaire']} ({e['score_match']}) : {e['role']}, {e['minutes']}', score {e['score']:+.1f} (équipe {e['equipe']:+.1f}), valeur {e['valeur']:+.2f} (adversaire : {e['uefa']:.0f} points UEFA) ; {e['raisons']}")
    tot = lambda k: sum(e["comptes"].get(k) or 0 for _, e in toutes)
    lignes.append(f"  totaux (toutes ses apparitions) : {sum(e['minutes'] for _, e in toutes)} minutes, {tot('buts'):g} buts, xG {tot('xg'):.2f}, xA {tot('xa'):.2f}, "
                  f"{tot('cles'):g} passes clés, {tot('surface'):g} passes dans la surface, {tot('dribbles_g'):g} dribbles réussis, "
                  f"{tot('recup'):g} ballons récupérés, {tot('duels_g'):g} duels gagnés ; rôles : "
                  + ", ".join(f"{r} {sum(e['role'] == r for _, e in evals)}" for r in dict.fromkeys(e["role"] for _, e in evals)))
    vals = [e["valeur"] for _, e in evals]
    resume = lambda x: f"{x[0]} contre {x[1]['adversaire']} ({x[1]['valeur']:+.2f})"
    tri = sorted(evals, key=lambda x: x[1]["valeur"])
    lignes.append(f"  bilan (valeur : écart à l'équipe, bonus selon la force de l'adversaire) : {statistics.mean(vals):+.2f} en moyenne ; "
                  f"meilleur match {resume(tri[-1])} ; le moins bon {resume(tri[0])}")
    regulier = {}
    for _, e in evals:
        for k, x in e["contrib"].items():
            regulier.setdefault(k, []).append(x)
    forts = [NOMS[k] for k, xs in regulier.items() if len(xs) >= 2 and statistics.mean(xs) > 0.5 and all(
        POIDS.get(e["role"], {}).get(k, 0) > 0 for _, e in evals if k in e["contrib"])]
    faibles = [NOMS[k] for k, xs in regulier.items() if len(xs) >= 2 and statistics.mean(xs) < -0.5]
    if forts:
        lignes.append("  régulièrement au-dessus du repère : " + ", ".join(forts))
    if faibles:
        lignes.append("  régulièrement en dessous : " + ", ".join(faibles))
    if len(vals) >= 4:
        recent, avant = statistics.mean(vals[-3:]), statistics.mean(vals[:-3])
        sens = "en hausse" if recent - avant >= 0.3 else "en baisse" if avant - recent >= 0.3 else "stable"
        lignes.append(f"  tendance : {sens} en valeur (3 derniers matchs {recent:+.1f}, avant {avant:+.1f})")
    return lignes


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) >= 3 and sys.argv[1] == "--joueur":  # saison : python postes.py --joueur guler ; n derniers : ... guler 5
        print("\n".join(forme(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else None)))
    elif len(sys.argv) == 4 and sys.argv[2] == "--joueur":  # un match : python postes.py matchs/<dossier> --joueur guler
        e = evaluer_joueur(sys.argv[1], sys.argv[3])
        print(f"{e['nom']} contre {e['adversaire']} ({e['score_match']}) : {e['role']}, {e['minutes']}', score {e['score']:+.1f} (équipe {e['equipe']:+.1f}) ; {e['raisons']}"
              + (f" ; {', '.join(e['habitudes'])}" if e["habitudes"] else "") if e else f"{sys.argv[3]} : pas 15 minutes jouées dans ce match")
    elif sys.argv[1:] == ["--reperes"]:
        n, roles = construire_reperes()
        print(f"{REPERES.name} : {n} matchs ; joueurs par rôle (matchs entiers, 45 min au moins) : {roles}")
    elif len(sys.argv) == 2:
        d, actions, xg, xgot, _ = charger(sys.argv[1])
        print("\n".join(rapport(d, actions, xg, xgot, bascules.parties_du_match(d, actions))))
    else:
        sys.exit(__doc__)
