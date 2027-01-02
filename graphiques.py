"""Graphiques d'après-match (PNG 1200×900, arabe) tirés des données Sofascore (et du momentum FotMob) gardées par match.py, joints aux tweets de l'analyse.

Usage : python graphiques.py matchs/<dossier>     (refait les PNG de ce match)
Appelé par match.py après chaque récupération. Rendu : page HTML/SVG capturée par Edge (ou Chrome) sans fenêtre
(couvertures.py). Couleurs validées (skill dataviz, fond #0a1628) : Real Madrid or, adversaire bleu, xA violet.
"""
import json
import shutil
import sys
from html import escape as e
from pathlib import Path

import fotmob
from commun import plat
from onze import JOUEURS_AR
from couvertures import COUV_POLICES, capture

L, H = 1200, 900
FOND, LIGNE, TEXTE, DOUX, GRILLE = "#0a1628", "#13233d", "#ffffff", "#9fb0c8", "#24344f"
RM, ADV, XA = "#b08d1e", "#4f8ae6", "#9b72d9"
REAL = 2829
COMPARAISON = [("ballPossession", "الاستحواذ", "%"), ("expectedGoals", "الأهداف المتوقعة", ""), ("totalShotsOnGoal", "التسديدات", ""),
               ("shotsOnGoal", "على المرمى", ""), ("bigChanceCreated", "فرص محققة", ""), ("touchesInOppBox", "لمسات في منطقة الخصم", ""),
               ("accuratePasses", "تمريرات صحيحة", "")]


def ar(equipe):
    return (equipe.get("fieldTranslations") or {}).get("nameTranslation", {}).get("ar") or equipe["name"]


def nom_court(joueur):
    """Joueur du Real : graphie de onze.JOUEURS_AR (Sofascore écrit « ديوماند ») ; sinon « ت. كورتوا » -> « كورتوا » (nom arabe de Sofascore), sinon le nom latin."""
    if plat(joueur["name"]).strip() in JOUEURS_AR:
        return JOUEURS_AR[plat(joueur["name"]).strip()]
    t = (joueur.get("fieldTranslations") or {}).get("shortNameTranslation", {}).get("ar") or joueur.get("shortName") or joueur["name"]
    return t.split(". ", 1)[-1]


def page(titre, sous_titre, corps, source="سوفاسكور"):
    return f"""<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8">{COUV_POLICES}<style>
body{{margin:0;width:{L}px;height:{H}px;overflow:hidden;background:{FOND};color:{TEXTE};font-family:Cairo,Tahoma,sans-serif}}
.cadre{{box-sizing:border-box;height:100%;padding:44px 56px 32px;display:flex;flex-direction:column}}
h1{{margin:0;font-size:44px;font-weight:700;line-height:1.3}} .sous{{margin:2px 0 0;color:{DOUX};font-size:24px}}
.corps{{flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:22px}}
.pied{{display:flex;justify-content:space-between;color:{DOUX};font-size:20px}} .pied b{{color:{RM};font-weight:600;direction:ltr}}
.legende{{display:flex;gap:32px;font-size:22px;color:{TEXTE};white-space:nowrap;align-self:flex-start}} .legende i{{display:inline-block;width:18px;height:18px;border-radius:4px;margin-left:8px;vertical-align:-2px}}
svg text{{font-family:Cairo,Tahoma,sans-serif}}
</style></head><body><div class="cadre"><h1>{e(titre)}</h1><p class="sous">{e(sous_titre)}</p>
<div class="corps">{corps}</div><div class="pied"><span>المصدر: {e(source)}</span><b>@ElMadridistAlaa</b></div></div></body></html>"""


def legende(*paires, fin=""):
    return '<div class="legende">' + "".join(f'<span><i style="background:{c}"></i>{e(n)}</span>' for n, c in paires) + fin + "</div>"


def comparaison(stats, rm_dom, noms):
    """Une barre à 100 % par chiffre : part du Real Madrid (à droite) et de l'adversaire (à gauche), valeurs aux extrémités."""
    items = {i["key"]: i for g in next(p for p in stats["statistics"] if p["period"] == "ALL")["groups"] for i in g["statisticsItems"]}
    lignes, y, larg = [], 10, 1000
    for cle, libelle, unite in COMPARAISON:
        if cle not in items:
            continue
        i = items[cle]
        rm, adv = (i["homeValue"], i["awayValue"]) if rm_dom else (i["awayValue"], i["homeValue"])
        total = (rm + adv) or 1
        w_rm = max(round(larg * rm / total), 6) if rm else 0
        fmt = (lambda v: f"{v:.2f}") if cle == "expectedGoals" else (lambda v: f"{v:g}{unite}")
        lignes.append(f'<text x="{larg/2}" y="{y+22}" text-anchor="middle" fill="{DOUX}" font-size="22">{e(libelle)}</text>'
                      f'<rect x="0" y="{y+36}" width="{larg}" height="30" rx="4" fill="{ADV}"/>'
                      f'<rect x="{larg-w_rm}" y="{y+36}" width="{w_rm}" height="30" rx="4" fill="{RM}" stroke="{FOND}" stroke-width="2"/>'
                      f'<text x="{larg}" y="{y+22}" text-anchor="end" fill="{TEXTE}" font-size="26" font-weight="700">{e(fmt(rm))}</text>'
                      f'<text x="0" y="{y+22}" text-anchor="start" fill="{TEXTE}" font-size="26" font-weight="700">{e(fmt(adv))}</text>')
        y += 86
    svg = f'<svg width="{larg}" height="{y}" viewBox="0 0 {larg} {y}" direction="ltr">{"".join(lignes)}</svg>'
    return legende((noms[0], RM), (noms[1], ADV)) + svg


def chronologie(tirs, rm_dom, noms, officiel):
    """xG cumulé minute par minute (marches), un trait par équipe, les buts marqués d'un point."""
    lw, lh, g, b, gauche = 1040, 600, 50, 50, 60
    fin = max([90] + [t["time"] for t in tirs])
    series = {True: [(0, 0)], False: [(0, 0)]}  # True = Real Madrid
    buts = []
    for t in sorted(tirs, key=lambda t: (t["time"], t.get("addedTime", 0))):
        cote = t["isHome"] == rm_dom
        x, cumul = t["time"], series[cote][-1][1] + (t.get("xg") or 0)
        series[cote].append((x, cumul))
        if t["shotType"] == "goal" and t.get("goalType") != "own":
            buts.append((cote, x, cumul, nom_court(t["player"])))
    ymax = max(0.5, *(s[-1][1] for s in series.values())) * 1.15
    X = lambda m: gauche + (lw - gauche - 120) * m / fin
    Y = lambda v: g + (lh - g - b) * (1 - v / ymax)
    traits = [f'<line x1="{gauche}" x2="{lw-120}" y1="{Y(v)}" y2="{Y(v)}" stroke="{GRILLE}" stroke-width="1"/>'
              f'<text x="{gauche-12}" y="{Y(v)+7}" text-anchor="end" fill="{DOUX}" font-size="20">{v:g}</text>'
              for v in [k / 2 for k in range(int(ymax * 2) + 1)]]
    traits += [f'<text x="{X(m)}" y="{lh-b+34}" text-anchor="middle" fill="{DOUX}" font-size="20">{m}\'</text>' for m in range(0, fin + 1, 15)]
    for cote, couleur, nom in ((False, ADV, noms[1]), (True, RM, noms[0])):
        pts = series[cote] + [(fin, series[cote][-1][1])]
        d = f"M{X(0)},{Y(0)}" + "".join(f" H{X(m)} V{Y(v)}" for m, v in pts[1:])
        traits.append(f'<path d="{d}" fill="none" stroke="{couleur}" stroke-width="3" stroke-linejoin="round"/>')
        traits.append(f'<text x="{X(fin)+12}" y="{Y(pts[-1][1])+8}" fill="{TEXTE}" font-size="24" font-weight="700">{officiel[cote]:.2f}</text>')  # total officiel : la somme des tirs diffère d'un arrondi
    for cote, m, v, qui in buts:
        traits.append(f'<circle cx="{X(m)}" cy="{Y(v)}" r="9" fill="{RM if cote else ADV}" stroke="{FOND}" stroke-width="2"/>'
                      f'<text x="{X(m)}" y="{Y(v)-18}" text-anchor="middle" fill="{TEXTE}" font-size="20">{e(qui)} د{m}</text>')
    svg = f'<svg width="{lw}" height="{lh}" viewBox="0 0 {lw} {lh}" direction="ltr">{"".join(traits)}</svg>'
    return legende((noms[0], RM), (noms[1], ADV)) + svg


def carte_tirs(tirs, rm_dom, xg_officiel):
    """Demi-terrain (but en haut) : un rond par tir du Real Madrid, taille selon l'xG, plein si but."""
    k, m = 9, 30  # 9 px par mètre, marge
    lw, lh = 68 * k + 2 * m, 52.5 * k + 2 * m
    X = lambda y_pct: m + 68 * k * y_pct / 100
    Y = lambda x_pct: m + 105 * k * x_pct / 100
    trait = f'stroke="{GRILLE}" stroke-width="3" fill="none"'
    terrain = [f'<rect x="{m}" y="{m}" width="{68*k}" height="{52.5*k}" {trait}/>',
               f'<rect x="{m+(68-40.32)/2*k}" y="{m}" width="{40.32*k}" height="{16.5*k}" {trait}/>',
               f'<rect x="{m+(68-18.32)/2*k}" y="{m}" width="{18.32*k}" height="{5.5*k}" {trait}/>',
               f'<rect x="{m+(68-7.32)/2*k}" y="{m-12}" width="{7.32*k}" height="12" {trait}/>',
               f'<circle cx="{m+34*k}" cy="{m+11*k}" r="4" fill="{GRILLE}"/>',
               f'<path d="M{m+(34-7.3)*k},{m+16.5*k} A{9.15*k},{9.15*k} 0 0 0 {m+(34+7.3)*k},{m+16.5*k}" {trait}/>',
               f'<path d="M{m+(34-9.15)*k},{m+52.5*k} A{9.15*k},{9.15*k} 0 0 1 {m+(34+9.15)*k},{m+52.5*k}" {trait}/>']
    ronds = []
    for t in sorted((t for t in tirs if t["isHome"] == rm_dom), key=lambda t: -(t.get("xg") or 0)):  # gros ronds dessous
        r = 8 + 34 * (t.get("xg") or 0) ** 0.5
        c = t["playerCoordinates"]
        style = f'fill="{RM}" stroke="{FOND}" stroke-width="2"' if t["shotType"] == "goal" else f'fill="{RM}" fill-opacity="0.18" stroke="{RM}" stroke-width="2.5"'
        ronds.append(f'<circle cx="{X(c["y"]):.1f}" cy="{Y(c["x"]):.1f}" r="{r:.1f}" {style}/>')
    rm = [t for t in tirs if t["isHome"] == rm_dom]
    resume = f"{len(rm)} تسديدة · {sum(t['shotType'] == 'goal' for t in rm)} أهداف · {xg_officiel:.2f} هدف متوقع"
    svg = f'<svg width="{lw:.0f}" height="{lh:.0f}" viewBox="0 0 {lw:.0f} {lh:.0f}">{"".join(terrain + ronds)}</svg>'
    leg = (f'<div class="legende"><span><i style="background:{RM};border-radius:50%"></i>هدف</span>'
           f'<span><i style="background:transparent;border:2.5px solid {RM};border-radius:50%;box-sizing:border-box"></i>تسديدة</span>'
           f'<span style="color:{DOUX}">حجم الدائرة = قيمة الهدف المتوقع</span></div>')
    return resume, f'<div style="display:flex;flex-direction:column;align-items:center">{leg}{svg}</div>'


def joueurs(compos, rm_dom):
    """xG + xA des joueurs du Real Madrid (barres empilées depuis la droite), les 7 plus dangereux."""
    lst = [(nom_court(p["player"]), (p.get("statistics") or {}).get("expectedGoals", 0), (p.get("statistics") or {}).get("expectedAssists", 0))
           for p in compos["home" if rm_dom else "away"]["players"]]
    lst = sorted((j for j in lst if j[1] + j[2] > 0), key=lambda j: -(j[1] + j[2]))[:7]
    if not lst:  # petits matchs de Coupe (Real Ávila, 17 déc. 2026) : Sofascore sans xG ni xA par joueur
        return None
    lw, lab, ligne = 1040, 220, 74
    vmax = max(j[1] + j[2] for j in lst) * 1.18
    W = lambda v: (lw - lab - 20) * v / vmax
    barres = []
    for k, (n, xg, xa) in enumerate(lst):
        y, droite = 10 + k * ligne, lw - lab - 20
        barres.append(f'<text x="{lw}" y="{y+36}" text-anchor="end" fill="{TEXTE}" font-size="28" font-weight="600">{e(n)}</text>')
        barres.append(f'<rect x="{droite-W(xg):.1f}" y="{y+10}" width="{max(W(xg), 0):.1f}" height="38" rx="4" fill="{RM}"/>')
        barres.append(f'<rect x="{droite-W(xg)-W(xa):.1f}" y="{y+10}" width="{max(W(xa), 0):.1f}" height="38" rx="4" fill="{XA}" stroke="{FOND}" stroke-width="2"/>')
        barres.append(f'<text x="{droite-W(xg)-W(xa)-12:.1f}" y="{y+38}" text-anchor="end" fill="{DOUX}" font-size="22">{xg+xa:.2f}</text>')
    h = 20 + len(lst) * ligne
    svg = f'<svg width="{lw}" height="{h}" viewBox="0 0 {lw} {h}" direction="ltr">{"".join(barres)}</svg>'
    return legende(("أهداف متوقعة (xG)", RM), ("تمريرات حاسمة متوقعة (xA)", XA)) + svg


def momentum(fm, noms):
    """Momentum Opta minute par minute (barres : Real Madrid vers le haut, adversaire vers le bas), périodes de bascules.py en
    bandes numérotées, buts marqués sur l'axe."""
    import bascules  # ici : graphiques.py reste utilisable sans FotMob
    rm_dom = fm["general"]["homeTeam"]["id"] == fotmob.EQUIPE
    pts = [(m["minute"], m["value"] if rm_dom else -m["value"]) for m in fm["content"]["momentum"]["main"]["data"]]
    prolongation = pts[-1][0] >= 91
    # seuls le nom, le momentum et la minute de début (m0) servent ici : pas de temps continu, donc ni horloge ni bornes
    per = [p for p in bascules.periodes(fm, lambda _, m: m, [("", 0, 0)] * (3 if prolongation else 2)) if p["mom"] is not None]
    lw, lh, gauche, droite, haut, bas = 1040, 590, 50, 80, 110, 50  # droite : place pour l'étiquette d'un but en fin de match
    fin = max(91, pts[-1][0] + 1)
    X = lambda m: gauche + (lw - gauche - droite) * m / fin
    mid = haut + (lh - haut - bas) / 2
    Y = lambda v: mid - (lh - haut - bas) / 2 * v / 100
    el = []
    limites = [X(p["m0"]) for p in per] + [X(pts[-1][0] + 0.5)]
    for k, p in enumerate(per):  # bandes des périodes, une sur deux teintée, numéro et minutes en haut
        x0, x1 = limites[k:k + 2]
        if k % 2 == 0:
            el.append(f'<rect x="{x0:.1f}" y="{haut}" width="{x1 - x0:.1f}" height="{lh - haut - bas}" fill="{LIGNE}"/>')
        el.append(f'<text x="{(x0 + x1) / 2:.1f}" y="{haut - 80}" text-anchor="middle" fill="{TEXTE}" font-size="24" font-weight="700">{k + 1}</text>'
                  f'<text x="{(x0 + x1) / 2:.1f}" y="{haut - 56}" text-anchor="middle" fill="{DOUX}" font-size="17">{e(p["nom"])}</text>')
    largeur = (lw - gauche - droite) / fin * 0.8
    for m, v in pts:
        y0, y1 = sorted((Y(0), Y(v)))
        el.append(f'<rect x="{X(m) - largeur / 2:.1f}" y="{y0:.1f}" width="{largeur:.1f}" height="{max(y1 - y0, 0.5):.1f}" fill="{RM if v > 0 else ADV}"/>')
    el.append(f'<line x1="{gauche}" x2="{lw - droite}" y1="{Y(0)}" y2="{Y(0)}" stroke="{DOUX}" stroke-width="1.5"/>')
    el += [f'<text x="{X(m)}" y="{lh - bas + 30}" text-anchor="middle" fill="{DOUX}" font-size="20">{m}\'</text>' for m in range(0, int(fin), 15)]
    el += [f'<line x1="{X(m)}" x2="{X(m)}" y1="{haut}" y2="{lh - bas}" stroke="{DOUX}" stroke-width="2" stroke-dasharray="6 6"/>'
           for m in ((45.75, 90.75) if prolongation else (45.75,))]
    buts = {True: [], False: []}  # minutes des buts, Real puis adversaire
    for t in (fm["content"].get("shotmap") or {}).get("shots") or []:
        if t.get("eventType") == "Goal":
            buts[(t["teamId"] == fotmob.EQUIPE) != bool(t.get("isOwnGoal"))].append(t["min"])
    for real, minutes in buts.items():
        y = haut - 18 if real else lh - bas + 14  # buts du Real : ligne réservée sous les numéros de période ; adversaire : sous l'axe
        groupes = []  # buts trop proches pour une étiquette chacun : une seule, après le dernier
        for m in sorted(minutes):
            el.append(f'<circle cx="{X(m):.1f}" cy="{y:.1f}" r="9" fill="{RM if real else ADV}" stroke="{TEXTE}" stroke-width="2"/>')
            if groupes and X(m) - 9 < X(groupes[-1][-1]) + 14 + 34 * len(groupes[-1]):  # 34 px : largeur d'une minute écrite
                groupes[-1].append(m)
            else:
                groupes.append([m])
        for g in groupes:
            el.append(f'<text x="{X(g[-1]) + 14:.1f}" y="{y + 6:.1f}" text-anchor="start" fill="{TEXTE}" font-size="17">'
                      + " ".join(f"{m}'" for m in g) + "</text>")
    svg = f'<svg width="{lw}" height="{lh}" viewBox="0 0 {lw} {lh}" direction="ltr">{"".join(el)}</svg>'
    return legende((f"{noms[0]} (أعلى)", RM), (f"{noms[1]} (أسفل)", ADV)) + svg


def titre_match(evt):
    """« ديبورتيفو 0-3 ريال مدريد » d'un match Sofascore."""
    return f"{ar(evt['homeTeam'])} {evt['homeScore'].get('current', '')}-{evt['awayScore'].get('current', '')} {ar(evt['awayTeam'])}"


def generer(dossier):
    """Fait les PNG dans <dossier>/graphiques/ ; retourne [(fichier, ce qu'il montre)]."""
    d = json.loads((Path(dossier) / "sofascore.json").read_text(encoding="utf-8"))
    evt, rm_dom = d["event"], d["event"]["homeTeam"]["id"] == REAL
    adv = ar(evt["awayTeam"] if rm_dom else evt["homeTeam"])
    noms = ("ريال مدريد", adv)
    score = titre_match(evt)
    sortie = Path(dossier).resolve() / "graphiques"
    sortie.mkdir(exist_ok=True)
    items = {i["key"]: i for g in next(p for p in d["statistics"]["statistics"] if p["period"] == "ALL")["groups"] for i in g["statisticsItems"]}
    xg = items.get("expectedGoals", {})
    officiel = {True: xg.get("homeValue" if rm_dom else "awayValue", 0), False: xg.get("awayValue" if rm_dom else "homeValue", 0)}
    a_faire = [("comparaison", "مقارنة الأرقام", score, comparaison(d["statistics"], rm_dom, noms),
                "barres à 100 % : possession, xG, tirs, cadrés, grosses occasions, touches dans la surface, passes réussies")]
    tirs = d.get("shotmap") or []
    if tirs:
        a_faire.append(("xg", "تطور الأهداف المتوقعة", f"{score} · مجموع الأهداف المتوقعة دقيقة بدقيقة", chronologie(tirs, rm_dom, noms, officiel),
                        "xG cumulé des deux équipes minute par minute, buts marqués"))
        resume, corps = carte_tirs(tirs, rm_dom, officiel[True])
        a_faire.append(("tirs", "خريطة تسديدات ريال مدريد", resume, corps, "position de chaque tir du Real Madrid, taille = xG, plein = but"))
    if d.get("lineups") and (corps := joueurs(d["lineups"], rm_dom)):
        a_faire.append(("joueurs", "الأخطر في ريال مدريد", "الأهداف المتوقعة والتمريرات الحاسمة المتوقعة لكل لاعب", corps,
                        "xG + xA des 7 joueurs du Real Madrid les plus dangereux"))
    fm = Path(dossier) / "fotmob.json"
    if fm.exists():  # momentum Opta de FotMob : les périodes de la lecture du match
        f = json.loads(fm.read_text(encoding="utf-8"))
        if ((f["content"].get("momentum") or {}).get("main") or {}).get("data"):
            a_faire.append(("momentum", "مؤشر الزخم وفترات المباراة", f"{score} · من كان الأخطر دقيقة بدقيقة، والدوائر هي الأهداف", momentum(f, noms),
                            "momentum Opta minute par minute, périodes numérotées de la lecture du match, buts", "أوبتا"))
    faits = []
    for nom, titre, sous, corps, quoi, *source in a_faire:
        if capture(page(titre, sous, corps, *source), sortie / f"{nom}.png", L, H, sortie):
            faits.append((f"{nom}.png", quoi))
    import cartes_opta  # ici : il reprend les couleurs et la légende de ce module
    try:
        for nom, html, quoi, _ in cartes_opta.cartes(dossier, score):
            if capture(html, sortie / f"{nom}.png", cartes_opta.COTE, cartes_opta.COTE, sortie):
                faits.append((f"{nom}.png", quoi))
    except Exception as err:  # une carte ratée ne fait pas perdre les graphiques déjà faits
        print(f"! Cartes Opta impossibles ({err!r})")
    shutil.rmtree(sortie / "profil", ignore_errors=True)  # profil Edge jetable (~13 Mo)
    return faits


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for f, quoi in generer(sys.argv[1]):
        print(f"{f} : {quoi}")
