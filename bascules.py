"""Lecture d'un match : les faits marquants (seuils), puis 6 étapes : 1. récit, 2. périodes, 3. chaque période, 4. chaque bascule, 5. duels de phases, 6. joueurs.

Usage : python bascules.py matchs/AAAA-MM-JJ-adversaire   (lancé aussi par match.py)
Sources : les actions Opta de WhoScored sont le squelette ; FotMob (Opta aussi) donne le momentum qui découpe le match en
périodes et l'xG de chaque tir, rattaché par son identifiant (le même dans les deux sites) ; Sofascore sert de secours pour l'xG.
Sans FotMob, les périodes sont les mi-temps et la prolongation. La série de tirs au but n'est pas lue : ce n'est plus du jeu.
Ce sont des indices chiffrés, pas des conclusions : le score, la fatigue et le contexte peuvent les expliquer.
Coordonnées WhoScored : 0 à 100, chaque équipe attaque vers x = 100.
"""
import json
import statistics
import sys
from pathlib import Path

import fotmob
import whoscored

# ---------- réglages ----------
DEFENSE = {"Tackle", "Interception", "Challenge", "Foul"}  # actions qui comptent pour le PPDA
RECUP = {"BallRecovery", "Interception", "Tackle"}
BLOC = {"Tackle", "Interception", "BallRecovery", "Challenge", "Foul", "Clearance", "BlockedPass"}  # hauteur du bloc défensif
BLOC_BAS, BLOC_HAUT = 34, 40  # mètres depuis son but : 29 à 45 m sur 8 matchs (Barça 45, AEK 29)
POSSESSION = {"Pass", "BallRecovery", "KeeperPickup", "TakeOn"}  # l'équipe a le ballon ; dégagement, interception, touche : ballon disputé
CPA = {"FromCorner", "SetPiece", "DirectFreekick", "ThrowinSetPiece"}
REMISES = {"GoalKick", "ThrowIn", "FreekickTaken", "CornerTaken", "KickOff"}  # possession qui ne vient pas d'une perte adverse
RAPIDE_SECONDES, RAPIDE_PASSES = 15, 5  # possession rapide : dernier tiers en 15 s et 5 passes au plus (contres WhoScored : 12 s au plus)
TIR_SECONDES = 16  # tir rapide : 16 s et 5 passes au plus (réglé sur 8 matchs : couvre les 21 contres marqués FastBreak par WhoScored)
CONSTRUCTION_PASSES = 2  # ballon gagné : l'équipe construit après 2 passes réussies dans sa moitié (28 déc. 2026 : 1 à 4 passes comparées sur 23 matchs)
CPA2_SECONDES = 10  # ballon regagné 10 s au plus après son corner ou coup franc : 2e ballon
CONTRE_PRESSING_SECONDES = 8  # ballon regagné 8 s au plus après la perte (médiane 23 % sur 8 matchs)
ECART_MIN = 15  # écart au score resté moins de 15 min : chiffres fragiles
LISSAGE, PERIODE_MIN, SEUIL_COUPURE = 5, 8, 8000  # momentum lissé sur 5 min, périodes d'au moins 8 min : 2 à 6 périodes par match
# repères des phases, par mi-temps : 8 valeurs sur 10 des 92 mi-temps de 23 matchs, Real et adversaires (27 déc. 2026) ;
# construction, progression et attaque : seulement les mi-temps avec au moins 5 possessions de ce type (28 déc. 2026)
REPERES = {"milieu": "34-79 %, médiane 54", "sans_passe": "0-26 %, médiane 7", "rapides": "10-33 %, médiane 22", "hauts": "0-6, médiane 3",
           "progression": "54-92 %, médiane 77", "attaque": "20-70 %, médiane 40",
           "contre_pressing": "12-39 %, médiane 22", "punies": "0-13 %, médiane 6", "bloc": "27-44 m, médiane 37"}
ROUGE_MINUTE = 75  # rouge jusqu'à cette minute : le match se lit avant et après ; plus tard, il est seulement signalé
SURFACE = lambda x, y: x >= 83 and 21 <= y <= 79
# nom affiché, écart minimal pour signaler un changement (par 15 min, ou en points de %)
MESURES = {
    "xg": ("xG", 0.3), "tirs": ("tirs", 2), "tiers": ("entrées dans le dernier tiers", 4), "surface": ("passes dans la surface", 2),
    "sorties": ("sorties de sa moitié (passes réussies)", 3), "part": ("part des passes (%)", 8),
    "recup": ("ballons gagnés dans le dernier tiers", 2), "ppda": ("PPDA (bas = pressing fort)", 6),
    "duels": ("duels gagnés (%)", 10),
}
# duels Opta : duel aérien, dribble (TakeOn) contre tentative ratée (Challenge), tacle, faute (gagnée = faute subie)
DUELS = {"Aerial", "TakeOn", "Challenge", "Tackle", "Foul"}
# duel gagné, règle Opta (retrouve au duel près les duels au sol et aériens de Sofascore et FotMob sur Real-Celta) : tout tacle est
# gagné, même quand le ballon sort ; Challenge (dribblé) et faute commise sont perdus
GAGNE = lambda e: e["type"]["displayName"] == "Tackle" or e["outcomeType"]["value"] == 1 and e["type"]["displayName"] != "Challenge"


# ---------- préparation ----------
FINS = {1: 45, 2: 90, 3: 105, 4: 120}  # périodes de jeu (1re et 2e mi-temps, prolongation) -> minute de fin sans les arrêts de jeu


def horloge(d):
    """Temps continu en minutes, t(période, minute) : chaque période commence après les arrêts de jeu des précédentes."""
    decalage, arrets = {}, 0
    for p, fin in FINS.items():
        decalage[p] = arrets
        arrets += max((e["minute"] + 1 - fin for e in d["events"] if e["period"]["value"] == p and e["minute"] >= fin), default=0)
    return lambda periode, m: m + decalage[periode]


def parties_du_match(d, actions):
    """[(nom, début, fin)] en temps continu. La prolongation en un seul bloc : sur 15 minutes, les chiffres seraient trop fragiles."""
    t, fin = horloge(d), max(e["t"] for e in actions) + 0.1
    if all(e["period"]["value"] <= 2 for e in actions):
        return [("1re mi-temps", 0, t(2, 45)), ("2e mi-temps", t(2, 45), fin)]
    return [("1re mi-temps", 0, t(2, 45)), ("2e mi-temps", t(2, 45), t(3, 90)), ("prolongation", t(3, 90), fin)]


def preparer(d, sofa_tirs=None, fm=None):
    """Actions en temps continu, xG par identifiant de tir (FotMob, sinon Sofascore rapproché par la minute), tirs avec xG."""
    t = horloge(d)
    actions = [dict(e, t=t(e["period"]["value"], e["minute"] + e.get("second", 0) / 60)) for e in d["events"] if e["period"]["value"] in FINS]
    coups = [e for e in actions if e.get("isShot")]
    if fm:
        xg = {s["id"]: s.get("expectedGoals") or 0 for s in (fm["content"].get("shotmap") or {}).get("shots") or []}
    else:
        xg, libres = {}, []
        for s in sofa_tirs or []:  # Sofascore : autre modèle d'xG, rapproché par la minute et le côté
            p = next(p for p, fin in FINS.items() if s["time"] <= fin)
            libres.append({"dom": s["isHome"], "xg": s.get("xg") or 0, "t": t(p, s.get("timeSeconds", 60 * s["time"]) / 60)})
        for e in coups:
            dom = e["teamId"] == d["home"]["teamId"]
            proche = min((s for s in libres if s["dom"] == dom), key=lambda s: abs(s["t"] - e["t"]), default=None)
            if proche and abs(proche["t"] - e["t"]) <= 1.5:
                libres.remove(proche)
                xg[int(e["id"])] = proche["xg"]
    tirs = [{"dom": e["teamId"] == d["home"]["teamId"], "xg": xg[int(e["id"])], "t": e["t"]} for e in coups if int(e["id"]) in xg]
    return actions, tirs, xg


def quals(e):
    return {q["type"]["displayName"] for q in e.get("qualifiers", [])}


def score(d, actions, t):
    """Score (domicile, extérieur) avant la minute t ; un but contre son camp compte pour l'autre équipe."""
    s = [0, 0]
    for e in actions:
        if e["type"]["displayName"] == "Goal" and e["t"] < t:
            dom = (e["teamId"] == d["home"]["teamId"]) != ("OwnGoal" in quals(e))
            s[0 if dom else 1] += 1
    return f"{s[0]}-{s[1]}"


def moments(d, actions):
    """Buts, penalties manqués, changements (groupés par équipe et minute), cartons rouges, changements de système."""
    noms = {int(k): v for k, v in d["playerIdNameDictionary"].items()}
    equipes = {d["home"]["teamId"]: d["home"]["name"], d["away"]["teamId"]: d["away"]["name"]}
    liste = []
    for e in actions:
        typ, q = e["type"]["displayName"], quals(e)
        if typ == "Goal":
            quoi = f"but {'contre son camp ' if 'OwnGoal' in q else ''}de {noms.get(e.get('playerId'), '?')}"
        elif e.get("isShot") and "Penalty" in q:
            quoi = f"penalty manqué par {noms.get(e.get('playerId'), '?')}"
        elif typ == "SubstitutionOn":
            quoi = f"entrée de {noms.get(e.get('playerId'), '?')}"
        elif typ == "Card" and q & {"Red", "SecondYellow"}:
            quoi = f"carton rouge pour {noms.get(e.get('playerId'), '?')}"
        elif typ == "FormationChange":
            quoi = "changement de système"
        else:
            continue
        equipe = equipes.get(e["teamId"], "?")
        # changements de la même équipe à 2 minutes près : un seul moment (un but reste un moment à part)
        meme = next((m for m in reversed(liste) if m["equipe"] == equipe and not m["but"] and typ != "Goal" and e["t"] - m["t"] <= 2), None)
        if meme:
            meme["quoi"].append(quoi)
        else:
            liste.append({"t": e["t"], "minute": e["minute"] + 1, "equipe": equipe, "quoi": [quoi], "but": typ == "Goal"})
    return sorted(liste, key=lambda m: m["t"])


# ---------- mesures sur une tranche de temps ----------
def franchissement(actions, equipe, a, b):
    """Passes de sa moitié : réussies vers la moitié adverse (par 15 min), % de réussite, longs ballons."""
    p = [e for e in actions if a <= e["t"] < b and e["teamId"] == equipe and e["type"]["displayName"] == "Pass" and e["x"] < 50]
    ok = [e for e in p if e["outcomeType"]["value"] == 1 and "endX" in e]
    longs = sum("Longball" in quals(e) for e in p)
    return sum(e["endX"] >= 50 for e in ok) / (max(b - a, 1) / 15), 100 * len(ok) / max(len(p), 1), longs


def mesurer(actions, tirs, equipe, dom, a, b):
    """Mesures d'une équipe entre les minutes a et b (temps continu), ramenées à 15 minutes."""
    ev = [e for e in actions if a <= e["t"] < b]
    ok = lambda e: e["outcomeType"]["value"] == 1
    passes = [e for e in ev if e["type"]["displayName"] == "Pass"]
    miennes = [e for e in passes if e["teamId"] == equipe]
    reussies = [e for e in miennes if ok(e) and "endX" in e]
    adv_passes = [e for e in passes if e["teamId"] != equipe and e["x"] <= 60]
    defense = [e for e in ev if e["teamId"] == equipe and e["type"]["displayName"] in DEFENSE and e["x"] >= 40
               and (e["type"]["displayName"] != "Foul" or not ok(e))]
    duree = max(b - a, 1) / 15
    r = {
        "tirs": sum(e["teamId"] == equipe and e.get("isShot", False) for e in ev) / duree,
        "tiers": sum(e["x"] < 66.7 <= e["endX"] for e in reussies) / duree,
        "surface": sum(SURFACE(e["endX"], e["endY"]) for e in reussies) / duree,
        "sorties": franchissement(actions, equipe, a, b)[0],
        "part": 100 * len(miennes) / max(len(passes), 1),
        "recup": sum(e["teamId"] == equipe and e["type"]["displayName"] in RECUP and e["x"] >= 66.7 and ok(e) for e in ev) / duree,
        "ppda": len(adv_passes) / max(len(defense), 1),
    }
    gagnes = [e for e in ev if e["type"]["displayName"] in DUELS and GAGNE(e)]
    if gagnes:  # part des duels gagnés : chaque duel a un seul vainqueur (GAGNE), quelle que soit l'équipe
        r["duels"] = 100 * sum(e["teamId"] == equipe for e in gagnes) / len(gagnes)
    if tirs:
        r["xg"] = sum(s["xg"] for s in tirs if s["dom"] == dom and a <= s["t"] < b) / duree
    return r


def ecarts(avant, apres):
    """Changements nets entre deux mesures : [(clé, avant, après)], du plus fort au plus faible."""
    out = [(k, avant[k], apres[k]) for k in MESURES if k in avant and k in apres and abs(apres[k] - avant[k]) >= MESURES[k][1]
           and (k == "duels" or abs(apres[k] - avant[k]) >= 0.35 * max(abs(avant[k]), abs(apres[k])))]
    return sorted(out, key=lambda c: -abs(c[2] - c[1]) / max(abs(c[1]), abs(c[2]), 1e-9))


def fmt(k, v):
    return f"{v:.2f}" if k == "xg" else f"{v:.0f}"


def bloc(actions, equipe, a, b):
    """Hauteur moyenne des actions défensives, en mètres depuis son but (terrain de 105 m). Une équipe qui a le ballon défend
    surtout après ses pertes, donc haut : son bloc paraît plus haut, à lire avec le PPDA."""
    xs = [e["x"] for e in actions if a <= e["t"] < b and e["teamId"] == equipe and e["type"]["displayName"] in BLOC
          and (e["type"]["displayName"] != "Foul" or e["outcomeType"]["value"] != 1)]
    return statistics.mean(xs) * 1.05 if xs else None


def contre_pressing(actions, equipe, a, b):
    """Pertes dans la moitié adverse, et combien sont suivies d'une récupération (tacle, interception, récupération, faute) en 8 s."""
    ok = lambda e: e["outcomeType"]["value"] == 1
    ctrl = [e for e in actions if a <= e["t"] < b and ((e["type"]["displayName"] in ("Pass", "TakeOn") and ok(e))
                                                       or e["type"]["displayName"] in ("BallRecovery", "KeeperPickup"))]
    reprise = lambda z: z["teamId"] == equipe and (z["type"]["displayName"] in ("Tackle", "Interception", "BallRecovery") and ok(z)
                                                   or z["type"]["displayName"] == "Foul" and not ok(z))
    pertes = reprises = 0
    for e, f in zip(ctrl, ctrl[1:]):
        # f["x"] <= 50 : l'adversaire prend le ballon dans sa moitié, donc on l'a perdu dans la moitié adverse
        if e["teamId"] == equipe and f["teamId"] != equipe and e["period"]["value"] == f["period"]["value"] and f["x"] <= 50:
            pertes += 1
            reprises += any(reprise(z) for z in actions if f["t"] <= z["t"] <= f["t"] + CONTRE_PRESSING_SECONDES / 60)
    return pertes, reprises


# ---------- possessions ----------
def sequences(actions, xg=None):
    """Possessions : suite d'actions d'une même équipe, coupée quand l'autre touche le ballon. Chaque tir reçoit sa phase."""
    xg, seqs, cur, derniere_cpa = xg or {}, [], None, {}
    for e in actions:
        if e["type"]["displayName"] not in POSSESSION and not e.get("isShot"):
            continue
        q = quals(e)
        relance = bool(q & {"CornerTaken", "FreekickTaken"})
        # CPA : corner, coup franc du dernier tiers ou envoyé dans la surface ; joué court avant, il relance le jeu comme une touche
        cpa = relance and (e["x"] >= 66.7 or e["x"] >= 50 and (bool(e.get("isShot")) or SURFACE(e.get("endX", 0), e.get("endY", 0))))
        if cur and "FreekickTaken" in q and e["teamId"] == cur["equipe"] and e["period"]["value"] == cur["periode"]:
            cur["faute"] = True
        # une récupération ouvre toujours une possession (2e ballon après un dégagement adverse, par exemple)
        if not cur or relance or e["type"]["displayName"] == "BallRecovery" or e["teamId"] != cur["equipe"] or e["period"]["value"] != cur["periode"]:
            cur = {"equipe": e["teamId"], "periode": e["period"]["value"], "t0": e["t"], "x0": e["x"], "xmax": e["x"], "passes": 0,
                   "recup": e["type"]["displayName"] != "KeeperPickup" and not q & REMISES, "cpa": cpa, "faute": False,  # faute : arrêtée par une faute subie
                   "t_tiers": None, "p_milieu": 0, "p_tiers": None, "surface": False, "tirs": [], "t_ref": e["t"], "p_ref": 0, "relance_basse": False,
                   "long0": e["type"]["displayName"] == "Pass" and "Longball" in q,
                   "apres_cpa": e["t"] - derniere_cpa.get(e["teamId"], -99) <= CPA2_SECONDES / 60}
            seqs.append(cur)
            if cur["cpa"]:
                derniere_cpa[e["teamId"]] = e["t"]
        cur["t1"] = e["t"]
        if e["x"] < 33.3:  # chrono de l'attaque : depuis la dernière action dans son tiers défensif
            cur["relance_basse"] |= cur["xmax"] >= 50  # ballon revenu de la moitié adverse : nouvelle sortie de balle
            cur["t_ref"], cur["p_ref"] = e["t"], cur["passes"]
        x = max(e["x"], e.get("endX", 0) if e["type"]["displayName"] == "Pass" and e["outcomeType"]["value"] == 1 else 0)
        cur["xmax"] = max(cur["xmax"], x)
        if x >= 66.7 and cur["t_tiers"] is None:
            cur["t_tiers"], cur["p_tiers"] = e["t"], cur["passes"] + 1
        if e["type"]["displayName"] == "Pass" and e["outcomeType"]["value"] == 1:
            cur["passes"] += 1
            cur["p_milieu"] += cur["xmax"] < 50  # passes réussies dans sa moitié, avant de passer le milieu
            cur["surface"] |= SURFACE(e["endX"], e["endY"])
        if e.get("isShot"):
            vite = e["t"] - cur["t_ref"] <= TIR_SECONDES / 60 and cur["passes"] - cur["p_ref"] <= RAPIDE_PASSES
            if "Penalty" in q:
                phase = "penalty"
            elif q & CPA:
                phase = "cpa"
            elif vite and (cur["cpa"] or cur["apres_cpa"]) and not cur["relance_basse"]:
                phase = "cpa2"  # tir dans le jeu, juste après un corner ou coup franc (rejoué, ou 2e ballon) ; plus tard, la défense est replacée
            elif vite and cur["recup"] and not cur["relance_basse"]:
                phase = "haute" if cur["x0"] >= 66.7 else "transition"
            else:
                phase = "directe" if vite else "placee"
            cur["tirs"].append({"phase": phase, "xg": xg.get(int(e["id"])) if "id" in e else None,
                                "delai": round((e["t"] - cur["t_ref"]) * 60), "passes": cur["passes"] - cur["p_ref"]})
    for s in seqs:
        s["haute"] = s["recup"] and s["x0"] >= 66.7  # ballon gagné dans le dernier tiers : fruit du pressing
        # dernier tiers en 15 s et 5 passes au plus : après une perte adverse = transition, après une remise en jeu = sortie directe
        vite = (not s["haute"] and not s["cpa"] and s["t_tiers"] is not None and s["t_tiers"] - s["t0"] <= RAPIDE_SECONDES / 60
                and s["p_tiers"] <= RAPIDE_PASSES)
        s["rapide"], s["directe"] = vite and s["recup"], vite and not s["recup"]
        # posée : arrivée dans le dernier tiers sans aller vite, ou arrêtée avant mais plus longue qu'une action rapide ; perdue tout de suite, elle
        # n'est ni l'une ni l'autre (sinon les attaques rapides ratées compteraient comme des échecs de la progression, et pas les réussies)
        s["posee"] = not (s["haute"] or vite or s["cpa"]) and (
            s["xmax"] >= 66.7 or s["t1"] - s["t0"] > RAPIDE_SECONDES / 60 or s["passes"] > RAPIDE_PASSES)
        s["placee"] = s["posee"] and s["xmax"] >= 66.7
    return seqs


# ---------- étape 2 : le jeu selon le score ----------
def par_ecart(d, actions, seqs, xg, equipe):
    """Une ligne par écart au score du Real : durée, et ce que chaque équipe a fait pendant ce temps. Un but compte dans l'écart qu'il change."""
    signe = 1 if d["home"]["teamId"] == equipe else -1

    def ecart(t):
        dom, ext = map(int, score(d, actions, t).split("-"))
        return max(-2, min(2, signe * (dom - ext)))  # 2 buts ou plus ensemble : un seul but ne suffit plus à revenir
    bornes = [0] + [e["t"] for e in actions if e["type"]["displayName"] == "Goal"] + [max(e["t"] for e in actions) + 0.1]
    durees, lignes = {}, []
    for a, b in zip(bornes, bornes[1:]):
        durees[ecart(b)] = durees.get(ecart(b), 0) + b - a
    if len(durees) == 1:
        return []  # 0-0 : rien à comparer
    for k, duree in sorted(durees.items()):
        ici = [e for e in actions if e.get("isShot") and ecart(e["t"]) == k]
        paire = lambda f: " - ".join(str(f(nous)) for nous in (True, False))
        buts = lambda nous: sum(e["type"]["displayName"] == "Goal" and ((e["teamId"] == equipe) != ("OwnGoal" in quals(e))) == nous for e in ici)
        tirs = lambda nous: [e for e in ici if (e["teamId"] == equipe) == nous and not quals(e) & {"Penalty", "OwnGoal"}]
        npxg = lambda nous: f"{sum(xg.get(int(e['id'])) or 0 for e in tirs(nous)):.2f}"
        placees = lambda nous: sum(s["placee"] and (s["equipe"] == equipe) == nous and ecart(s["t0"]) == k for s in seqs)
        nom = "score nul" if k == 0 else f"{'mène' if k > 0 else 'mené'} de {'1' if abs(k) == 1 else '2 ou plus'}"
        lignes.append(f"    {nom:<17} {duree:.0f} min : buts {paire(buts)}, tirs {paire(lambda nous: len(tirs(nous)))}" + (f", npxG {paire(npxg)}" if xg else "")
                      + f", attaques placées {paire(placees)}" + (" (court : chiffres fragiles)" if duree < ECART_MIN else ""))
    return ["  selon l'écart au score (Real - adversaire ; tirs hors penalty) :"] + lignes


# ---------- étape 5 : les 5 duels de phases ----------
def jugees(ss, reussie):
    """Les possessions qui comptent : arrêtée par une faute subie avant de réussir, elle n'est ni une réussite ni un échec."""
    return [s for s in ss if reussie(s) or not s["faute"]]


def constructions(ss):
    """Possessions construites depuis son tiers : une remise en jeu ou un ballon du gardien, ou un ballon gagné suivi de
    CONSTRUCTION_PASSES passes dans sa moitié. Décidé avant de savoir si elle passe le milieu, sinon les échecs rapides disparaîtraient."""
    return jugees([s for s in ss if s["x0"] < 33.3 and (not s["recup"] or s["p_milieu"] >= CONSTRUCTION_PASSES)], lambda s: s["xmax"] >= 50)


def compter(seqs, actions, equipe, a, b):
    """Possessions et mesures des phases pour une équipe entre a et b : la même base pour les duels et les faits marquants."""
    mes = [s for s in seqs if s["equipe"] == equipe and a <= s["t0"] < b]
    adv = [s for s in seqs if s["equipe"] != equipe and a <= s["t0"] < b]
    pertes = [s for s in adv if s["recup"]]  # chaque possession adverse née d'une récupération = une perte de balle
    pertes_cp, reprises = contre_pressing(actions, equipe, a, b)
    return {"mes": mes, "adv": adv, "constr": constructions(mes), "constr_adv": constructions(adv),
            "hautes": [s for s in mes if s["haute"]], "pertes": pertes,
            "punies": [x for s in pertes for x in s["tirs"] if x["phase"] in ("transition", "haute")],
            "pertes_cp": pertes_cp, "reprises": reprises, "ppda": mesurer(actions, [], equipe, True, a, b)["ppda"]}


def duels_de_phases(seqs, actions, attaque, defense, a, b, avec_xg):
    """Les 10 phases de la méthode de l'utilisateur en 5 duels, une phase avec le ballon contre celle qui lui répond : `attaque` contre `defense` entre a et b."""
    c, face = compter(seqs, actions, attaque, a, b), compter(seqs, actions, defense, a, b)
    mes, constr = c["mes"], c["constr"]
    pct = lambda n, tot: f"{100 * n / tot:.0f} %" if tot else "-"

    def tirs(ss, *phases_tir):
        t = [x for s in ss for x in s["tirs"] if x["phase"] in phases_tir]
        return f"{len(t)} tirs" + (f", xG {sum(x['xg'] or 0 for x in t):.2f}" if avec_xg else "")
    sorties, reussite, _ = franchissement(actions, attaque, a, b)
    trouvee = lambda s: s["surface"] or bool(s["tirs"])
    placees = jugees([s for s in mes if s["placee"]], trouvee)
    milieu = jugees([s for s in mes if s["posee"] and s["x0"] < 66.7 and s["xmax"] >= 50], lambda s: s["placee"])
    recups = [s for s in mes if s["recup"] and not s["haute"]]
    h = bloc(actions, defense, a, b)
    niveau = "-" if h is None else "bas" if h < BLOC_BAS else "haut" if h > BLOC_HAUT else "médian"
    return [
        ("1. construction / pressing haut",
         f"{len(constr)} possessions construites depuis son tiers défensif : {pct(sum(s['xmax'] >= 50 for s in constr), len(constr))} passent "
         f"le milieu (repère {REPERES['milieu']}), {pct(sum(s['long0'] for s in constr), len(constr))} commencent par une passe longue, "
         f"{pct(sum(s['passes'] == 0 and not s['tirs'] for s in constr), len(constr))} perdues sans une passe (repère {REPERES['sans_passe']}) ; "
         f"{sorties:.1f} sorties de sa moitié par 15 min ({reussite:.0f} % de passes réussies dans sa moitié) ; tirs de ces possessions : "
         + tirs(constr, "transition", "directe", "placee") + f" ; {sum(s['directe'] for s in constr)} sorties directes (de son tiers au dernier "
         f"tiers en {RAPIDE_SECONDES} s après une remise en jeu), tirs rapides après une remise en jeu ou un ballon revenu derrière : " + tirs(mes, "directe")
         + f" / PPDA {face['ppda']:.0f}, {len(face['hautes'])} ballons gagnés dans le dernier tiers (repère {REPERES['hauts']}), tirs qui suivent : "
         + tirs(face["mes"], "haute")),
        ("2. progression / bloc médian",
         f"{len(milieu)} possessions posées passées au milieu (hors actions rapides et ballons perdus tout de suite) : {pct(sum(s['placee'] for s in milieu), len(milieu))} atteignent le dernier tiers "
         f"(repère {REPERES['progression']}), les autres s'arrêtent avant"
         + (f" / bloc à {h:.0f} m de son but en moyenne ({niveau} ; repère {REPERES['bloc']})" if h else " / bloc : -")),
        ("3. attaque placée / défense basse",
         f"{len(placees)} attaques placées dans le dernier tiers : {pct(sum(map(trouvee, placees)), len(placees))} trouvent "
         f"la surface par une passe ou finissent par un tir (repère {REPERES['attaque']}) ; tirs face à une défense replacée, même après une arrivée rapide : " + tirs(mes, "placee")),
        ("4. transition offensive / défensive",
         f"{len(recups)} ballons gagnés hors du dernier tiers, {pct(sum(s['rapide'] for s in mes), len(recups))} mènent au dernier tiers en 15 s "
         f"(repère {REPERES['rapides']}) ; tirs de transition (16 s, 5 passes au plus) : " + tirs(mes, "transition")
         + f" / contre-pressing : {pct(face['reprises'], face['pertes_cp'])} des {face['pertes_cp']} ballons perdus dans la moitié adverse regagnés en "
         f"{CONTRE_PRESSING_SECONDES} s (repère {REPERES['contre_pressing']}) ; {pct(len(face['punies']), len(face['pertes']))} des {len(face['pertes'])} "
         f"pertes, même près de son but, punies d'un tir en {TIR_SECONDES} s (repère {REPERES['punies']})"
         + (f", délai moyen {statistics.mean(x['delai'] for x in face['punies']):.0f} s" if face["punies"] else "")),
        ("5. CPA offensifs / défensifs",
         "directs : " + tirs(mes, "cpa") + " ; 2e ballon ou CPA rejoué : " + tirs(mes, "cpa2")
         + (" (+ penalty)" if any(x["phase"] == "penalty" for s in mes for x in s["tirs"]) else "")),
    ]


# ---------- faits marquants ----------
ABSENT = float("nan")  # stat absente : toute comparaison est fausse, donc aucun seuil passé


def faits_marquants(d, actions, seqs, coups, avec_xg, fm, equipe):
    """[(phase ou « tout le match », fait)] des stats du Real qui passent leur seuil. coups : [(tir, penalty ?, xG)].
    Seuils (27 déc. 2026, construction le 28) : atteints dans 7 à 18 % des matchs de 8 grandes équipes (119 pour les stats de FotMob, 61 pour les duels 1
    et 4, tirés des actions WhoScored), plus sévères quand le Real y est d'habitude (duels, pressing absent)."""
    fin = max(e["t"] for e in actions) + 0.1
    dom = d["home"]["teamId"] == equipe
    c = compter(seqs, actions, equipe, 0, fin)
    buts = lambda nous, penalties=True: sum(e["type"]["displayName"] == "Goal" and "OwnGoal" not in quals(e) and (e["teamId"] == equipe) == nous
                                            and (penalties or not pen) for e, pen, _ in coups)
    part = lambda ss, test: 100 * sum(map(test, ss)) / len(ss) if ss else ABSENT
    de_phase = lambda ss, *ph: [x for s in ss for x in s["tirs"] if x["phase"] in ph]
    total = lambda ts: f"{len(ts)} tirs" + (f", xG {sum(x['xg'] or 0 for x in ts):.2f}" if avec_xg else "")
    faits = []

    def fait(phase, si, texte):
        if si:
            faits.append((phase, texte))

    # Opta (WhoScored) : duels 1 et 4
    sortie, arretees = part(c["constr"], lambda s: s["xmax"] >= 50), part(c["constr_adv"], lambda s: s["xmax"] < 50)
    gagnes, fruits, contres = len(c["hautes"]), de_phase(c["mes"], "haute"), de_phase(c["mes"], "transition")
    fait("1. construction", sortie <= 40, f"relance bloquée : {sortie:.0f} % des {len(c['constr'])} constructions passent le milieu")
    fait("4. transition offensive", len(contres) >= 6, f"contres dangereux : {total(contres)}")
    pressing = f"PPDA {c['ppda']:.0f}, {gagnes} ballons gagnés dans le dernier tiers, {total(fruits)} derrière"
    fait("1. pressing haut", (c["ppda"] <= 9 or gagnes >= 10) and len(fruits) >= 3, f"pressing payant : {pressing}")
    fait("1. pressing haut", c["ppda"] <= 10 and len(fruits) <= 1, f"pressing sans effet : {pressing}")
    fait("1. pressing haut", c["ppda"] >= 20 and arretees <= 40,
         f"pressing absent : PPDA {c['ppda']:.0f}, {arretees:.0f} % des {len(c['constr_adv'])} constructions adverses arrêtées avant le milieu")
    fait("4. transition défensive", sum(x["xg"] or 0 for x in c["punies"]) >= 0.6 if avec_xg else len(c["punies"]) >= 5,
         f"pertes punies : {total(c['punies'])} adverses dans les {TIR_SECONDES} s")
    fait("4. transition défensive", c["pertes_cp"] and c["reprises"] / c["pertes_cp"] >= 0.35,
         f"contre-pressing fort : {c['reprises']} des {c['pertes_cp']} ballons perdus dans la moitié adverse regagnés en {CONTRE_PRESSING_SECONDES} s")

    stats = fotmob.stats_equipes(fm).get("All", {}) if fm else {}
    if "xG non-penalty" in stats:
        i = 0 if fm["general"]["homeTeam"]["id"] == fotmob.EQUIPE else 1
        lire = lambda titre: [float(str(v).split()[0]) for v in (stats[titre] if i == 0 else stats[titre][::-1])] if titre in stats else [ABSENT] * 2
        (x1, x2), (cpa1, cpa2), (_, xgot2) = lire("xG non-penalty"), lire("xG set play"), lire("xG on target (xGOT)")
        (poss, _), (duels1, duels2), (ratees, _), (_, surface) = map(lire, ("Ball possession", "Duels won", "Big chances missed", "Touches in opposition box"))
        marques, encaisses = [int(n) for n in score(d, actions, fin).split("-")][::1 if dom else -1]
        hors_pen, duels = buts(True, False), 100 * duels1 / max(duels1 + duels2, 1)
        par_tir = x1 / max(sum(e["teamId"] == equipe and not pen for e, pen, _ in coups), 1)
        npxg = f"npxG {x1:.2f} contre {x2:.2f}"
        match = "tout le match"
        fait(match, marques <= encaisses and x1 - x2 >= 0.8, f"dominé sans gagner : {npxg}")
        fait(match, marques > encaisses and x1 - x2 >= 2.2, f"domination nette : {npxg}")
        fait(match, x1 - x2 <= -0.5, f"dépassé : {npxg}")
        fait(match, marques > encaisses and -0.5 < x1 - x2 <= 0, f"gagné sans avoir les meilleures occasions : {npxg}")
        fait(match, hors_pen - x1 >= 1.8, f"finition au-dessus des occasions : {hors_pen} buts hors penalty pour {x1:.2f} npxG")
        fait(match, hors_pen - x1 <= -1.2, f"finition en dessous des occasions : {hors_pen} buts hors penalty pour {x1:.2f} npxG")
        fait(match, ratees >= 5, f"occasions gâchées : {ratees:.0f} grosses occasions manquées")
        evites = xgot2 - buts(False)
        fait(match, abs(evites) >= 0.9, f"gardien {'décisif' if evites > 0 else 'battu plus que prévu'} : {buts(False)} buts pour {xgot2:.2f} xGOT subi")
        fait(match, duels >= 63 or duels <= 45, f"duels {'dominés' if duels > 50 else 'perdus'} : {duels1:.0f} gagnés sur {duels1 + duels2:.0f}")
        fait("3. attaque placée", poss >= 60 and par_tir <= 0.09, f"possession stérile : {poss:.0f} % de possession, {par_tir:.2f} npxG par tir")
        fait("5. CPA offensifs", cpa1 >= 0.8, f"danger sur CPA : xG {cpa1:.2f}")
        fait("3. défense basse", surface >= 32 and x2 >= 1.2, f"surface trop ouverte : {surface:.0f} ballons adverses touchés dans la surface, npxG {x2:.2f}")
        fait("3. défense basse", surface <= 12 and x2 <= 0.8, f"surface fermée : {surface:.0f} ballons adverses touchés dans la surface, npxG {x2:.2f}")
        fait("5. CPA défensifs", cpa2 >= 0.6, f"danger concédé sur CPA : xG {cpa2:.2f}")
    return sorted(faits, key=lambda f: (f[0] != "tout le match", f[0]))  # le match d'abord, puis les phases qui l'expliquent


def bloc_faits(d, actions, seqs, xg, fm, equipe):
    """Les lignes des faits marquants du Real, en tête de la lecture : rouge et penalties à part, puis les seuils passés et l'xG par phase."""
    noms, fin = {int(k): v for k, v in d["playerIdNameDictionary"].items()}, max(e["t"] for e in actions) + 0.1
    camp = lambda e: "Real" if e["teamId"] == equipe else "adversaire"
    lignes = ["FAITS MARQUANTS du Real : ce qui sort de l'ordinaire (seuils), avec la phase du Real et le numéro de son duel (étape 5) où en chercher la cause"]
    coups = [(e, "Penalty" in quals(e), xg.get(int(e["id"])) or 0) for e in actions if e.get("isShot")]
    rouges = [e for e in actions if e["type"]["displayName"] == "Card" and quals(e) & {"Red", "SecondYellow"}]
    coupe = next((e for e in rouges if e["minute"] + 1 <= ROUGE_MINUTE), None)
    for e in rouges:
        ligne = f"  - carton rouge ({camp(e)}) : {noms.get(e.get('playerId'), '?')}, {e['minute'] + 1}'"
        if e is coupe:
            for nom, a, b in (("avant", 0, e["t"]), ("après", e["t"], fin)):
                deux = [[x for t, pen, x in coups if not pen and a <= t["t"] < b and (t["teamId"] == equipe) == nous] for nous in (True, False)]
                ligne += f" ; {nom} ({b - a:.0f} min), Real contre adversaire, hors penalty : tirs {len(deux[0])} contre {len(deux[1])}" + (
                    f", xG {sum(deux[0]):.2f} contre {sum(deux[1]):.2f}" if xg else "")
        lignes.append(ligne)
    for e, pen, x in coups:
        if pen:
            lignes.append(f"  - penalty ({camp(e)}) : {noms.get(e.get('playerId'), '?')}, {e['minute'] + 1}', "
                          + ("marqué" if e["type"]["displayName"] == "Goal" else "manqué") + (f", xG {x:.2f} hors du npxG" if xg else ""))
    faits = faits_marquants(d, actions, seqs, coups, bool(xg), fm, equipe)
    if coupe and faits:
        lignes.append("  ! les faits suivants mêlent 11 contre 11 et supériorité numérique : n'en garde un que si les périodes d'avant et d'après le rouge le confirment")
    if faits and any(e["period"]["value"] > 2 for e in actions):
        lignes.append("  ! prolongation jouée : les seuils sont réglés pour 90 minutes, un total (tirs, ballons, xG) les passe plus facilement en 120")
    lignes += [f"  - [{phase}] {texte}" for phase, texte in faits] or ["  aucun seuil passé : rien d'exceptionnel, pars des étapes 1 à 6"]
    if not fm or "xG non-penalty" not in fotmob.stats_equipes(fm).get("All", {}):
        lignes.append("  ! stats FotMob absentes : domination, finition, gardien, duels, possession, surface et CPA non jugés")
    if xg:
        noms_phases = {"placee": "attaque placée", "transition": "transition", "directe": "sortie directe", "haute": "pressing haut",
                       "cpa": "CPA", "cpa2": "2e ballon de CPA", "penalty": "penalty"}
        for nous, nom in ((True, "Real"), (False, "adversaire")):
            par = {ph: [x for s in seqs if (s["equipe"] == equipe) == nous for x in s["tirs"] if x["phase"] == ph] for ph in noms_phases}
            lignes.append(f"  xG par phase, {nom} (somme des tirs, un peu au-dessus de l'xG de FotMob quand plusieurs tirs se suivent) : " + (", ".join(f"{noms_phases[ph]} {sum(x['xg'] or 0 for x in ts):.2f} ({len(ts)} tirs)" for ph, ts in sorted(
                par.items(), key=lambda p: -sum(x["xg"] or 0 for x in p[1])) if ts) or "aucun tir"))
    return lignes


# ---------- étape 2 : les périodes ----------
def _cout(v):
    if not v:
        return 0
    mu = sum(v) / len(v)
    return sum((x - mu) ** 2 for x in v)


def ruptures(v, lmin=PERIODE_MIN, seuil=SEUIL_COUPURE):
    """Coupe une série là où son niveau moyen change le plus, tant que le gain dépasse le seuil : [(début, fin)] en indices."""
    segs, reste = [], [(0, len(v))]
    while reste:
        a, z = reste.pop()
        best = max(((_cout(v[a:z]) - _cout(v[a:k]) - _cout(v[k:z]), k) for k in range(a + lmin, z - lmin + 1)), default=None)
        if best and best[0] > seuil:
            reste += [(a, best[1]), (best[1], z)]
        else:
            segs.append((a, z))
    return sorted(segs)


def periodes(fm, t, parties):
    """Périodes du match : ruptures du momentum FotMob lissé, la mi-temps et la prolongation coupent toujours. Sans FotMob : les
    parties du match. t : horloge(d) ; parties : parties_du_match."""
    pts = [(m["minute"], m["value"]) for m in (((fm or {}).get("content") or {}).get("momentum") or {}).get("main", {}).get("data") or []]
    bornes = [0, 46, 91][:len(parties)] + [999]  # minutes FotMob : arrêts de jeu à 45.x et 90.x, la partie suivante repart à 46 et 91
    moities = [[p for p in pts if x <= p[0] < y] for x, y in zip(bornes, bornes[1:])]
    if not all(moities):
        return [{"a": a, "b": b, "nom": nom, "mom": None} for nom, a, b in parties]

    def vers_t(m):  # minute FotMob (affichée : la 46e commence à 45:00) -> temps continu
        p = next(p for p, fin in FINS.items() if m <= fin)
        return m if p == 1 else t(p, max(m - 1, FINS[p - 1]))
    out = []
    for moitie, (_, debut, fin), finale in zip(moities, parties, ("45+", "90+", "120+")):
        lisse = [sum(p[1] for p in moitie[max(0, i - LISSAGE // 2):i + LISSAGE // 2 + 1]) / len(moitie[max(0, i - LISSAGE // 2):i + LISSAGE // 2 + 1])
                 for i in range(len(moitie))]
        coupes = ruptures(lisse)
        for n, (x, y) in enumerate(coupes):
            dernier = n == len(coupes) - 1
            a_m = moitie[x][0]
            out.append({"a": vers_t(a_m) if x else debut, "b": fin if dernier else vers_t(moitie[y][0]),
                        "nom": f"{int(a_m)}'-{finale if dernier else int(moitie[y][0]) - 1}'",
                        "mom": sum(p[1] for p in moitie[x:y]) / (y - x),
                        "m0": a_m})  # minute FotMob du début, pour le graphique
    return out


# ---------- étape 6 : les joueurs (évaluation par rôle dans postes.py) ----------
def couloir(y):
    """WhoScored : y = 0 sur la touche droite de l'équipe qui attaque, y = 100 sur la gauche (latéral gauche vers 83)."""
    return "droite" if y < 37 else "gauche" if y > 63 else "axe"


def positions(actions, equipe, a, b):
    """Position moyenne de chaque joueur d'après ses ballons touchés : {id: (mètres depuis son but, y, touches)}."""
    pts = {}
    for e in actions:
        if a <= e["t"] < b and e["teamId"] == equipe and e.get("isTouch") and "playerId" in e:
            pts.setdefault(e["playerId"], []).append(e)
    return {pid: (1.05 * statistics.mean(e["x"] for e in ev), statistics.mean(e["y"] for e in ev), len(ev)) for pid, ev in pts.items()}


def deplacements(actions, equipe, a, b, ref, mini=6):
    """Joueurs dont la position dans la période s'écarte de leur position sur le match : 8 m en profondeur ou un couloir de différence."""
    out = []
    for pid, (x, y, n) in positions(actions, equipe, a, b).items():
        if n >= mini and pid in ref:
            x0, y0, _ = ref[pid]
            if abs(x - x0) >= 8 or couloir(y) != couloir(y0):
                out.append((pid, f"{x0:.0f} m {couloir(y0)} -> {x:.0f} m {couloir(y)} ({n} ballons)"))
    return out


def duos(actions, equipe, a, b, n=3, mini=4):
    """Les paires passeur -> receveur les plus fréquentes : le receveur est le premier joueur à toucher le ballon après la passe réussie."""
    c = {}
    for i, e in enumerate(actions):
        if not (a <= e["t"] < b and e["teamId"] == equipe and e["type"]["displayName"] == "Pass" and e["outcomeType"]["value"] == 1):
            continue
        suite = next((z for z in actions[i + 1:i + 6] if z.get("isTouch") and "playerId" in z), None)
        if suite and suite["teamId"] == equipe and suite["playerId"] != e.get("playerId"):
            c[(e["playerId"], suite["playerId"])] = c.get((e["playerId"], suite["playerId"]), 0) + 1
    return [(p, r, k) for (p, r), k in sorted(c.items(), key=lambda i: -i[1])[:n] if k >= mini]


def duels_zones(actions, equipe, a, b, mini=4):
    """Duels gagnés / joués par zone, vus par l'équipe : (tiers, couloir) -> [gagnés, joués]. Les coordonnées d'une action
    adverse sont dans son propre sens d'attaque : on les retourne."""
    z = {}
    for e in actions:
        if a <= e["t"] < b and e["type"]["displayName"] in DUELS and GAGNE(e) and "x" in e:
            mien = e["teamId"] == equipe
            x, y = (e["x"], e["y"]) if mien else (100 - e["x"], 100 - e["y"])
            c = z.setdefault(("défense" if x < 33.3 else "milieu" if x < 66.7 else "attaque", couloir(y)), [0, 0])
            c[0] += mien
            c[1] += 1
    return [(t, c, g, n) for (t, c), (g, n) in sorted(z.items(), key=lambda i: -i[1][1]) if n >= mini]


def face_a_face(actions, mini=3):
    """Duels joueur contre joueur : les deux joueurs d'un duel ont chacun une action à la même seconde (à 1 s près), une seule
    gagnée. Renvoie [(gagnant le plus souvent, l'autre, ses victoires, ses défaites)] pour les paires d'au moins 3 duels."""
    ev = [e for e in actions if e["type"]["displayName"] in DUELS and "playerId" in e]
    c, pris = {}, set()
    for i, e in enumerate(ev):
        k = next((k for k in range(i + 1, min(i + 4, len(ev))) if k not in pris and ev[k]["teamId"] != e["teamId"]
                  and ev[k]["period"]["value"] == e["period"]["value"] and abs(ev[k]["t"] - e["t"]) <= 1 / 60), None)
        if i in pris or k is None:
            continue
        f = ev[k]
        if GAGNE(e) != GAGNE(f):
            pris |= {i, k}
            g, p = (e, f) if GAGNE(e) else (f, e)
            cle = tuple(sorted((g["playerId"], p["playerId"])))
            c.setdefault(cle, {})[g["playerId"]] = c.get(cle, {}).get(g["playerId"], 0) + 1
    out = []
    for (j1, j2), v in c.items():
        if sum(v.values()) >= mini:
            g, p = sorted((j1, j2), key=lambda j: -v.get(j, 0))
            out.append((g, p, v.get(g, 0), v.get(p, 0)))
    return sorted(out, key=lambda o: -(o[2] + o[3]))


def note_a(ratings, t):
    """Note WhoScored à la minute t (les notes sont données minute par minute, en minutes du match arrêts de jeu compris)."""
    av = [(float(m), v) for m, v in (ratings or {}).items() if float(m) <= t]
    return max(av)[1] if av else None


def variations(equipe_ws, a, b, seuil=0.4):
    """Joueurs dont la note WhoScored monte ou baisse d'au moins 0,4 pendant la période."""
    out = []
    for p in equipe_ws.get("players", []):
        r = (p.get("stats") or {}).get("ratings")
        n0, n1 = note_a(r, a), note_a(r, b)
        if n1 is not None and abs(n1 - (n0 or 6.0)) >= seuil:  # entré pendant la période : part de 6, la note de départ
            out.append(f"{p['name']} {n0 or 6.0:.1f} -> {n1:.1f}")
    return out


# ---------- le rapport ----------
def analyser(d, sofa_tirs=None, fm=None):
    actions, tirs, xg = preparer(d, sofa_tirs, fm)
    parties = parties_du_match(d, actions)
    fin = parties[-1][2]
    pauses = dict(zip([debut for _, debut, _ in parties[1:]], ("mi-temps", "prolongation")))  # début d'une partie -> ce qui la précède
    eq = [(d["home"]["teamId"], True, d["home"]["name"]), (d["away"]["teamId"], False, d["away"]["name"])]
    seqs, mo = sequences(actions, xg), moments(d, actions)
    source_xg = "xG Opta (FotMob)" if fm else "xG Sofascore" if tirs else "sans xG"
    import postes  # ici : postes importe bascules
    try:
        lignes = bloc_faits(d, actions, seqs, xg, fm, postes.REAL) + [""]
    except (ValueError, KeyError, TypeError) as err:  # stat FotMob inattendue : les 6 étapes continuent
        lignes = [f"! faits marquants impossibles ({err!r})", ""]
    lignes.append("ÉTAPE 1 - Le récit : qui a dominé, et comment ?")
    if fm:
        lignes += fotmob.resumer(fm)
    else:
        lignes.append(f"  (FotMob absent) score {d.get('score')} (mi-temps {d.get('htScore')}) ; {source_xg}")

    per = periodes(fm, horloge(d), parties)
    lignes.append(f"\nÉTAPE 2 - Les périodes : quand le match a-t-il basculé ? (momentum Opta ; positif = {eq[0][2]}, négatif = {eq[1][2]})")
    if per[0]["mom"] is None:
        lignes.append("  (pas de momentum FotMob : découpage par mi-temps" + (" et prolongation)" if len(parties) > 2 else ")"))
    for p in per:
        sens = "" if p["mom"] is None else f"momentum {p['mom']:+.0f} ({eq[0][2] if p['mom'] > 15 else eq[1][2] if p['mom'] < -15 else 'équilibré'}) ; "
        lignes.append(f"  {p['nom']:<10} {sens}score au début {score(d, actions, p['a'])}")
    lignes += par_ecart(d, actions, seqs, xg, postes.REAL)

    lignes.append(f"\nÉTAPE 3 - Chaque période : qu'est-ce qui explique qui domine ? ({source_xg} ; nombres réels de la période, à citer tels "
                  "quels ; « ressort » compare les rythmes par 15 min, pour l'analyse seulement, jamais dans un tweet)")
    tout = {nom: mesurer(actions, tirs, equipe, dom, 0, fin) for equipe, dom, nom in eq}
    mesures = []
    for p in per:
        duree = p["b"] - p["a"]
        lignes.append(f"  {p['nom']} ({duree:.0f} min)")
        m = {nom: mesurer(actions, tirs, equipe, dom, p["a"], p["b"]) for equipe, dom, nom in eq}
        mesures.append(m)
        reel = lambda k, v: v if k in ("part", "ppda", "duels") else v * max(duree, 1) / 15  # mesurer ramène les comptes à 15 min
        for _, _, nom in eq:
            lignes.append(f"    {nom} : " + ", ".join(f"{MESURES[k][0]} {fmt(k, reel(k, m[nom][k]))}" for k in MESURES if k in m[nom]))
            res = ecarts(tout[nom], m[nom])[:3]
            if res:
                lignes.append("      ressort (rythme par 15 min) : " + " ; ".join(f"{MESURES[k][0]} {fmt(k, v2)} contre {fmt(k, v1)} sur le match"
                                                                              for k, v1, v2 in res))
        if p["b"] - p["a"] < 10:
            lignes.append("    (période courte : peu d'actions, chiffres fragiles)")

    quand = lambda dt: "au même moment" if abs(dt) < 1 else f"{abs(dt):.0f} min {'après' if dt > 0 else 'avant'}"
    lignes.append("\nÉTAPE 4 - Chaque bascule : pourquoi à ce moment-là ? (événements à 4 min près ; ce qui change d'une période à l'autre)")
    for i in range(1, len(per)):
        p0, p1 = per[i - 1], per[i]
        pause = pauses.get(p1["a"])
        if p0["mom"] is not None and abs(p1["mom"] - p0["mom"]) < 25 and pause:
            lignes.append(f"  {pause} : pas de bascule (momentum {p0['mom']:+.0f} -> {p1['mom']:+.0f})")
            continue
        # 4 min avant ou après : le lissage du momentum avance un peu les coupures, et un changement suit parfois une baisse
        ev = [f"{x['minute']}' {x['equipe']} : {', '.join(x['quoi'])} ({quand(x['t'] - p1['a'])})" for x in mo if abs(x["t"] - p1["a"]) <= 4]
        titre = f"  {p1['nom'].split('-')[0]}" + (f" ({pause})" if pause else "")
        if p0["mom"] is not None:
            titre += f" : momentum {p0['mom']:+.0f} -> {p1['mom']:+.0f}"
        lignes.append(titre + f", score {score(d, actions, p1['a'])}")
        lignes.append("    déclencheur : " + ("; ".join(ev) if ev else "aucun événement (intensité, fatigue, consigne ou effet du score : à vérifier)")
                      + (" ; pause : consignes de l'entraîneur possibles" if pause else ""))
        for _, _, nom in eq:
            chg = ecarts(mesures[i - 1][nom], mesures[i][nom])
            if chg:
                lignes.append(f"    {nom} : " + " ; ".join(f"{MESURES[k][0]} {fmt(k, v1)} -> {fmt(k, v2)}" for k, v1, v2 in chg))

    lignes.append("\nÉTAPE 5 - Les 5 duels de phases : qui a gagné chacun, et lesquels ont décidé le match ? "
                  f"(avec le ballon / sans le ballon ; {' || '.join(p[0] for p in parties)} ; repère : 8 mi-temps sur 10 ; les seuils des faits marquants portent, eux, sur tout le match)")
    for (equipe, _, nom), (autre, _, nom2) in (eq, eq[::-1]):
        lignes.append(f"  {nom} avec le ballon / {nom2} sans le ballon")
        for duel in zip(*(duels_de_phases(seqs, actions, equipe, autre, a, b, bool(xg)) for _, a, b in parties)):
            lignes.append(f"    {duel[0][0]:<36} " + "  ||  ".join(texte for _, texte in duel))
        zones = [", ".join(f"{t} {c} {g}/{n}" for t, c, g, n in duels_zones(actions, equipe, a, b)) or "-" for _, a, b in parties]
        lignes.append(f"    {'duels par zone':<36} gagnés/joués, zones d'au moins 4 duels, vues par {nom} : " + "  ||  ".join(zones))

    lignes.append("\nÉTAPE 6 - Les joueurs : chacun jugé selon son rôle (postes.py), puis par période les positions moyennes (mètres depuis "
                  "son but, d'après les ballons touchés), les duos (passes réussies du 1er vers le 2e) et les notes WhoScored qui bougent")
    try:
        xgot = {s["id"]: s.get("expectedGoalsOnTarget") or 0 for s in (fm["content"].get("shotmap") or {}).get("shots") or []} if fm else None
        lignes += postes.rapport(d, actions, xg, xgot, parties)
    except (OSError, ValueError, KeyError) as err:  # repères absents ou page inattendue : le reste de l'étape continue
        lignes.append(f"  ! évaluation par rôle impossible ({err!r})")
    noms = {int(k): v for k, v in d["playerIdNameDictionary"].items()}
    ref = {equipe: positions(actions, equipe, 0, fin) for equipe, _, _ in eq}
    for equipe, dom, nom in eq:
        lignes.append(f"  positions moyennes sur le match, {nom} : " + ", ".join(
            f"{noms.get(pid, '?')} {x:.0f} m {couloir(y)}" for pid, (x, y, n) in sorted(ref[equipe].items(), key=lambda i: i[1][0]) if n >= 10))
    ff = face_a_face(actions)
    if ff:
        # en duels gagnés sur joués, jamais « 2-1 » : un score de match recopié tel quel dans les tweets (remarque du 10 déc.)
        lignes.append("  face-à-face (duels entre les deux mêmes joueurs, au moins 3 ; à écrire « فاز بصراعين من ثلاثة أمام … », jamais comme un score) : "
                      + ", ".join(f"{noms.get(g, '?')} gagne {v} des {v + d_} duels contre {noms.get(p_, '?')}" for g, p_, v, d_ in ff))
    for p in per:
        lignes.append(f"  {p['nom']}")
        for equipe, dom, nom in eq:
            dep = deplacements(actions, equipe, p["a"], p["b"], ref[equipe])
            if dep:
                lignes.append(f"    {nom} - positions qui changent : " + " ; ".join(f"{noms.get(pid, '?')} {quoi}" for pid, quoi in dep))
            ds = duos(actions, equipe, p["a"], p["b"])
            if ds:
                lignes.append(f"    {nom} - duos : " + ", ".join(f"{noms.get(a_, '?')} -> {noms.get(r, '?')} {k}" for a_, r, k in ds))
            var = variations(d["home" if dom else "away"], p["a"], p["b"])
            if var:
                lignes.append(f"    {nom} - notes qui bougent : " + ", ".join(var))
    return lignes


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    dossier = Path(sys.argv[1])
    lire = lambda nom: json.loads((dossier / nom).read_text(encoding="utf-8")) if (dossier / nom).exists() else None
    sofa, fm = lire("sofascore.json"), lire("fotmob.json")
    print("\n".join(analyser(whoscored.lire((dossier / "whoscored.html").read_text(encoding="utf-8")), (sofa or {}).get("shotmap"), fm)))
