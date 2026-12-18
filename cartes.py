"""Cartes maison du compte X (choix de l'utilisateur du 8 déc.) : liste des convoqués (jointe au post « 📝 القائمة »,
option A), tirage au sort (2e post après « 🚨 »), tableau jusqu'à la finale (3e post après le tirage des 8es de la
Ligue des champions) et composition officielle (onze.py).

Une gamme : mise en page, or et blanc du Real communs ; fond et motif propres à chaque compétition, tirés de son identité
(étoiles de la Ligue des champions, coupe de la Coupe du Roi, LL de la Liga...), un seul grand emblème en filigrane par
carte ; blasons et logos lus sur FotMob ; numéros des joueurs dans config.json (« numeros_joueurs ») ; jamais « 🚨 عاجل ».
Joueur en vedette de la liste : 4e meilleure note Sofascore du dernier match (rangée par apres_match.py), présent dans la
liste et dessiné dans assets/joueurs, sinon le suivant du classement.
"""
import base64
import hashlib
import io
import json
import random
import re
import tempfile
from datetime import datetime, timedelta
from html import escape as e
from pathlib import Path

from commun import BASE, CONFIG, maintenant, plat

L, H = 1080, 1350
OR = "#c9a227"
PORTRAITS = BASE / "assets" / "joueurs"
LIGUES = {42: "c1", 87: "liga", 138: "copa", 139: "supercopa", 78: "mondial"}  # identifiants FotMob des compétitions
NOMS_COMPETITION = {"c1": "دوري الأبطال", "liga": "الليغا", "copa": "كأس ملك إسبانيا", "supercopa": "كأس السوبر الإسباني",
                    "mondial": "كأس العالم للأندية"}
POLICES = ('<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Alexandria:wght@500;700;800;900'
           '&family=Cairo:wght@500;600;700;800&display=swap">')


# ---------------------------------------------------------------- données

def b64(data):
    return "data:image/png;base64," + base64.b64encode(data).decode()


def logo(genre, ident):
    """Blason (genre « team ») ou logo de compétition (« league ») de FotMob, en octets."""
    from galerie import lire
    return lire(f"https://images.fotmob.com/image_resources/logo/{genre}logo/{ident}.png")


def couleur(data):
    """Couleur dominante saturée d'un blason : la teinte du côté de l'adversaire sur la carte du tirage."""
    from PIL import Image
    img = Image.open(io.BytesIO(data)).convert("RGBA").resize((64, 64))
    px = [p[:3] for p in img.getdata() if p[3] > 200 and max(p[:3]) - min(p[:3]) > 60]
    if not px:
        return "#6c7a90"
    return "#" + "".join(f"{sum(p[i] for p in px) // len(px):02x}" for i in range(3))


def mots(nom):
    return [m for m in re.split(r"[\s.\-]+", plat(nom)) if len(m) > 1 and m not in ("jr", "junior")]


def meme_joueur(court, complet):
    """« Vini Jr. », « Á. Carreras », « Thiago », le fichier « Alexander-Arnold » : chaque mot du nom court (initiales et
    « Jr. » mis à part) commence un mot du nom complet."""
    c, m = mots(court), mots(complet)
    return bool(c) and all(any(x.startswith(w) for x in m) for w in c)


def nom_complet(court):
    """Nom complet (config.json « numeros_joueurs », puis onze.JOUEURS_AR) d'un nom court du club, s'il n'y en a qu'un ;
    sinon le nom tel quel."""
    from onze import JOUEURS_AR
    connus = {plat(n).strip(): n for n in CONFIG.get("numeros_joueurs", {})}
    trouves = [n for n in ({k: k.title() for k in JOUEURS_AR} | connus).values() if meme_joueur(court, n)]
    return trouves[0] if len(trouves) == 1 else court


def numero(nom):
    """Numéro de config.json ; "" pour un joueur absent (jeune appelé pour la première fois) : sa place reste vide sur la
    carte de la liste ; celle de la composition prend les numéros du match."""
    n = CONFIG.get("numeros_joueurs", {}).get(nom_complet(nom))
    if n is None:
        print(f"  ! cartes : numéro de « {nom} » absent de config.json (numeros_joueurs)")
    return "" if n is None else n


def portrait(nom):
    """Chemin du portrait illustré du joueur dans assets/joueurs, ou None."""
    return next((p for p in sorted(PORTRAITS.glob("*.png")) if meme_joueur(p.stem, nom)), None)


def sans_fond_vert(img, rogner=True):
    """Détourage chromatique : si les coins du haut sont verts (illustrations générées sur fond vert), tout ce qui est proche
    de ce vert devient transparent, en fondu sur les bords, et le reflet vert des contours est neutralisé. La couleur du fond
    est mesurée dans l'image : vert vif ou vert plus terne. Une image sans fond vert est rendue telle quelle."""
    from PIL import Image, ImageChops
    coins = [img.getpixel(p)[:3] for p in ((2, 2), (img.width - 3, 2))]  # en bas, le sujet touche souvent le bord
    if not all(g > 120 and g > 1.3 * max(r, b) for r, g, b in coins):
        return img
    fond = tuple(sum(c[i] for c in coins) // 2 for i in range(3))
    r, g, b, a = img.split()
    ecart = ImageChops.difference(img.convert("RGB"), Image.new("RGB", img.size, fond)).split()
    distance = ImageChops.lighter(ImageChops.lighter(ecart[0], ecart[1]), ecart[2])  # écart au vert du fond, canal par canal
    alpha = ImageChops.multiply(a, distance.point(lambda v: 0 if v < 45 else min(255, (v - 45) * 4)))
    g = ImageChops.darker(g, ImageChops.lighter(r, b))  # bords : plus de reflet vert
    img = Image.merge("RGBA", (r, g, b, alpha))
    return img.crop(alpha.getbbox()) if rogner else img


def portrait_detoure(chemin):
    from PIL import Image
    out = io.BytesIO()
    sans_fond_vert(Image.open(chemin).convert("RGBA")).save(out, "PNG")
    return b64(out.getvalue())


def vedette(presents, suivi=None):
    """Portrait du joueur en vedette : 4e meilleure note Sofascore du dernier match analysé, puis le 5e, le 6e... et enfin
    les 3 premiers, en ne gardant que les joueurs de `presents` (noms de la liste) qui ont un portrait. None sans rien."""
    if suivi is None:
        fichier = BASE / "suivi_matchs.json"  # apres_match.SUIVI, rempli par apres_match.notes_du_match
        suivi = json.loads(fichier.read_text(encoding="utf-8")) if fichier.exists() else {}
    notes = next((s["notes"] for _, s in sorted(suivi.items(), key=lambda kv: kv[0].rsplit("| ", 1)[-1], reverse=True)
                  if s.get("notes")), [])
    classement = [n for n, *_ in notes]
    for nom in classement[3:] + classement[:3][::-1]:
        if any(meme_joueur(p, nom) or meme_joueur(nom, p) for p in presents) and portrait(nom):
            return portrait(nom)
    return None


def notes_sofascore(compos, real_a_domicile):
    """[[nom, note, minutes]] des joueurs du Real notés par Sofascore, du meilleur au moins bon (à minutes égales... la note
    d'abord, puis le temps de jeu)."""
    joueurs = compos["home" if real_a_domicile else "away"]["players"]
    notes = [[j["player"]["name"], j["statistics"]["rating"], j["statistics"].get("minutesPlayed", 0)]
             for j in joueurs if (j.get("statistics") or {}).get("rating")]
    return sorted(notes, key=lambda n: (-n[1], -n[2]))


def date_ar(utc):
    """« الأحد 6 ديسمبر | 18:15 بتوقيت مكة » (La Mecque : UTC+3 toute l'année)."""
    from threads import JOURS_AR, MOIS_AR
    mecque = utc + timedelta(hours=3)
    return f"{JOURS_AR[mecque.weekday()]} {mecque.day} {MOIS_AR[mecque.month - 1]} <i>|</i> {mecque:%H:%M} بتوقيت مكة"


def infos_fotmob(debut):
    """(thème, id FotMob de l'adversaire, id de la compétition) du match du Real à cette heure, d'après son calendrier FotMob."""
    import fotmob
    m = fotmob.match_du(debut)
    if not m:
        return "neutre", None, None
    adverse = m["away"] if m["home"]["id"] == fotmob.EQUIPE else m["home"]
    ligue = (m.get("tournament") or {}).get("leagueId")
    return LIGUES.get(ligue, "neutre"), adverse["id"], ligue


def match_calendrier(debut):
    from calendrier import lire_matchs
    return next((m for m in lire_matchs() if m.get("debut") and abs(datetime.fromisoformat(m["debut"]) - debut) < timedelta(hours=3)), None)


def entete_match(debut):
    """Ce que les cartes de la liste et de la composition affichent du match : thème, logos, noms arabes."""
    from threads import noms_match
    m = match_calendrier(debut) or {"match": "", "debut": debut.isoformat()}
    theme, adverse, ligue = infos_fotmob(debut)
    ar = noms_match(m) if m.get("match") else {}
    real_dom = m["match"].startswith("Real Madrid")
    etape = f"، {ar['tour']}" if ar.get("tour") else f"، الجولة {m['journee']}" if m.get("journee") else ""
    return {"theme": theme, "real": b64(logo("team", 8633)), "adverse": b64(logo("team", adverse)) if adverse else "",
            "ligue": b64(logo("league", ligue)) if ligue else "", "adv": ar.get("exterieur" if real_dom else "domicile", ""),
            "competition": (NOMS_COMPETITION.get(theme) or ar.get("competition", "")) + etape,
            # sans « ملعب » : les cartes l'ajoutent (« Emirates Stadium » traduit « ملعب الإمارات » : « ملعب ملعب », 8 déc.)
            "date": date_ar(debut), "stade": re.sub(r"^ملعب\s+", "", ar.get("stade", ""))}


# ---------------------------------------------------------------- habillage

def etoiles():
    hasard = random.Random(7)  # toujours le même ciel
    forme = "M0,-10 L2.6,-3.4 9.5,-3.1 4.1,1.3 5.9,8.1 0,4.3 -5.9,8.1 -4.1,1.3 -9.5,-3.1 -2.6,-3.4Z"
    return f'<svg style="position:absolute;inset:0" width="{L}" height="{H}">' + "".join(
        f'<path d="{forme}" transform="translate({hasard.randint(0, L)} {hasard.randint(0, H)}) scale({hasard.choice([.6, .9, 1.3, 1.8])}) '
        f'rotate({hasard.randint(0, 72)})" fill="#fff" fill-opacity="{hasard.choice([.05, .08, .12])}"/>' for _ in range(60)) + "</svg>"


COUPE = ('<svg viewBox="0 0 400 520" fill="none" stroke="#fff" stroke-width="7" stroke-linejoin="round" stroke-linecap="round" '
         'style="position:absolute;width:700px;height:900px;left:-170px;top:300px;opacity:.1">'
         '<path d="M100 40 H300 V150 C300 230 255 280 200 290 C145 280 100 230 100 150 Z"/>'
         '<path d="M100 70 C40 70 30 110 40 150 C50 190 85 205 112 205"/><path d="M300 70 C360 70 370 110 360 150 C350 190 315 205 288 205"/>'
         '<path d="M200 290 V360"/><path d="M160 360 H240 L255 410 H145 Z"/><path d="M120 410 H280 V450 H120 Z"/>'
         '<path d="M135 60 C135 160 150 220 190 262" stroke-opacity=".6"/></svg>')
ANNEAUX = ('<svg viewBox="-500 -500 1000 1000" fill="none" stroke="#d8b25a" style="position:absolute;width:1300px;height:1300px;left:-650px;top:280px">'
           + "".join(f'<circle r="{r}" stroke-width="{w}" stroke-opacity="{o}"/>' for r, w, o in
                     [(120, 10, .5), (190, 4, .35), (250, 14, .4), (330, 3, .3), (400, 8, .3), (480, 2, .25)]) + "</svg>")
BLANC = "filter:brightness(0) invert(1)"
NUIT = ("radial-gradient(ellipse 900px 600px at 50% 15%,#1d3a6e 0,transparent 70%),"
        "radial-gradient(ellipse 700px 500px at 90% 100%,#13284d 0,transparent 70%),#071226")
THEMES = {  # fond, motif (logo de la compétition -> HTML), style du logo dans le bandeau
    "c1": (NUIT, lambda lg: etoiles() + (f'<img src="{lg}" style="position:absolute;width:900px;left:-330px;bottom:-260px;opacity:.07;{BLANC}">'
                                          if lg else ""), BLANC),
    "liga": ("radial-gradient(ellipse 900px 620px at 50% 10%,#5a1a1a 0,transparent 70%),"
             "linear-gradient(115deg,#ffffff00 30%,#ffffff0d 45%,#ffffff00 60%),"  # reflet de métal brossé (générique 2025-26)
             "repeating-linear-gradient(0deg,#ffffff05 0 1px,transparent 1px 4px),#141416",
             lambda lg: f'<img src="{lg}" style="position:absolute;height:1050px;left:-260px;top:250px;opacity:.12;{BLANC}">' if lg else "", ""),
    "copa": ("radial-gradient(ellipse 900px 620px at 50% 12%,#7a1426 0,transparent 70%),"
             "radial-gradient(ellipse 700px 500px at 90% 100%,#4a0b17 0,transparent 70%),#1c050b", lambda lg: COUPE, ""),
    "supercopa": ("radial-gradient(ellipse 900px 620px at 50% 12%,#8a2e0c 0,transparent 70%),"
                  "radial-gradient(ellipse 700px 500px at 90% 100%,#4d1a07 0,transparent 70%),#1a0a04",
                  lambda lg: COUPE, "background:#fff;border-radius:18px;padding:6px 12px"),  # logo noir et rouge : sur un médaillon blanc
    "mondial": ("radial-gradient(ellipse 900px 620px at 50% 12%,#3a2e12 0,transparent 70%),#0a0907", lambda lg: ANNEAUX, ""),
    "neutre": (NUIT, lambda lg: "", BLANC),
}


def habillage(theme):
    """(CSS commun et du thème, HTML du fond)."""
    fond, motif, style_logo = THEMES.get(theme, THEMES["neutre"])
    css = f"""*{{box-sizing:border-box}} html{{overflow:hidden;width:{L}px;height:{H}px}}
body{{margin:0;width:{L}px;height:{H}px;overflow:hidden;color:#fff;font-family:Cairo,sans-serif;direction:rtl;position:relative;background:#071226}}
.fond{{position:absolute;inset:0;background:{fond}}} .scene{{position:absolute;inset:0;overflow:hidden}}
.trait{{position:absolute;left:0;right:0;top:0;height:6px;background:linear-gradient(90deg,transparent,{OR},transparent)}}
.titre{{font-family:Alexandria,sans-serif}} .clogo{{{style_logo}}}
.pied{{position:absolute;left:0;right:0;bottom:0;height:64px;display:flex;align-items:center;justify-content:space-between;
padding:0 56px;background:#00000055;border-top:2px solid {OR}55;font-size:24px;font-weight:700;color:{OR}}}
.pied span:last-child{{direction:ltr;font-family:Alexandria,sans-serif;font-weight:600;color:#fff}}
.affiche{{display:flex;align-items:center;gap:20px;direction:ltr}}
.affiche img{{object-fit:contain;filter:drop-shadow(0 6px 12px #0009)}} .affiche .x{{font-family:Alexandria;font-weight:800;font-size:32px;color:{OR}}}
.bandeau{{display:flex;align-items:center;gap:14px;background:#ffffff12;border-right:6px solid {OR};padding:10px 18px;font-size:25px;font-weight:700;color:#e8edf6}}
.bandeau img{{height:40px;max-width:90px;object-fit:contain}} .bandeau i{{font-style:normal;color:{OR}}}"""
    return css, motif


def page(theme, logo_ligue, corps, css=""):
    commun, motif = habillage(theme)
    return (f'<!doctype html><html lang="ar"><head><meta charset="utf-8">{POLICES}<style>{commun}\n{css}</style></head><body>'
            f'<div class="fond"></div><div class="scene">{motif(logo_ligue)}</div><div class="trait"></div>{corps}</body></html>')


def affiche(m, taille):
    adv = f'<img src="{m["adverse"]}" style="width:{taille}px;height:{taille}px"><span class="x">×</span>' if m["adverse"] else ""
    return f'<div class="affiche">{adv}<img src="{m["real"]}" style="width:{taille}px;height:{taille}px"></div>'


def bandeau(m, fin="", classe="bandeau"):
    lg = f'<img class="clogo" src="{m["ligue"]}">' if m["ligue"] else ""
    return f'<div class="{classe}">{lg}<span>{m["date"]}</span>{fin}</div>'


def pied(gauche):
    return f'<div class="pied"><span>{e(gauche)}</span><span>@ElMadridistAlaa</span></div>'


# ---------------------------------------------------------------- cartes

def html_liste(m, lignes, absents, joueur):
    """lignes : [(titre, [(numéro, nom arabe)])] ; absents : [(titre, [noms])] ; joueur : portrait détouré (data:) ou None."""
    n = sum(len(js) for _, js in lignes)
    colonnes = "".join(f'<div class="col"><h3 class="titre">{e(t)}</h3>' + "".join(
        f'<div class="j"><b class="titre">{num}</b><span>{e(nom)}</span></div>' for num, nom in js) + "</div>" for t, js in lignes)
    # groupes à la suite, pas une ligne chacun : avec 9 défenseurs il ne reste qu'une ligne en bas
    groupes = " ".join(f'<b>{e(t)}:</b> {e(" · ".join(noms))}' for t, noms in absents)
    filigrane = f'<img class="filigrane" src="{m["real"]}">' if m["theme"] in ("c1", "neutre") else ""  # un seul emblème par carte
    portrait_html = f'<img class="joueur" src="{joueur}">' if joueur else ""
    corps = f"""<div class="scene">{filigrane}{portrait_html}</div>
<div class="tete">{affiche(m, 92)}<div class="surtitre">قائمة ريال مدريد · {e(m["competition"])}</div>
<h1 class="titre">{n} لاعبًا</h1><h2 class="titre">لمواجهة {e(m["adv"])}</h2>{bandeau(m)}</div>
<div class="liste">{colonnes}</div>{f'<div class="absents">{groupes}</div>' if groupes else ""}
{pied(f"ملعب {m['stade']}" if m["stade"] else "")}"""
    css = f""".filigrane{{position:absolute;width:760px;left:-200px;top:40px;opacity:.06;filter:grayscale(1) brightness(2)}}
.joueur{{position:absolute;left:-20px;top:40px;height:600px;filter:drop-shadow(0 18px 30px #000c);
-webkit-mask-image:radial-gradient(ellipse 50% 62% at 50% 40%,#000 58%,transparent 100%)}}
.tete{{position:absolute;right:56px;top:56px;width:{560 if joueur else 968}px}} .tete .affiche{{justify-content:flex-end}}
.surtitre{{margin-top:30px;font-size:30px;font-weight:700;color:{OR}}}
h1{{margin:0;font-size:84px;line-height:1.05;font-weight:900}} h2{{margin:6px 0 26px;font-size:40px;font-weight:700;color:#dfe6f2}}
.liste{{position:absolute;left:56px;right:56px;top:690px;display:grid;grid-template-columns:repeat(4,1fr);gap:0 26px}}
.col h3{{margin:0 0 12px;padding-bottom:8px;font-size:27px;font-weight:800;color:{OR};border-bottom:2px solid {OR}66}}
.j{{display:flex;align-items:baseline;gap:12px;height:51px;font-size:27px;font-weight:700;white-space:nowrap}}
.j b{{width:42px;flex:none;text-align:center;font-size:25px;font-weight:800;color:{OR}}}
.absents{{position:absolute;right:56px;left:56px;bottom:84px;font-size:24px;font-weight:600;color:#aab6ca}} .absents b{{color:{OR};font-weight:800}} .absents b:not(:first-child){{margin-right:22px}}"""
    return page(m["theme"], m["ligue"], corps, css)


def html_tirage(theme, logo_ligue, real, adverse, teinte, surtitre, nom_adv, div_adv, div_real, blocs, pied_texte):
    cases = "".join(f"<div><small>{e(k)}</small><span>{e(v)}</span></div>" for k, v in blocs)
    corps = f"""<div class="cote r"></div><div class="cote a"></div><div class="diag"></div>
<div class="haut">{f'<img class="clogo" src="{logo_ligue}">' if logo_ligue else ""}<div class="surtitre">{e(surtitre)}</div>
<h1 class="titre">منافس ريال مدريد</h1></div>
<div class="duel"><div class="eq"><div class="halo"><img src="{adverse}"></div><b>{e(nom_adv)}</b><em>{e(div_adv)}</em></div>
<div class="eq"><div class="halo"><img src="{real}"></div><b>ريال مدريد</b><em>{e(div_real)}</em></div></div>
<div class="x">×</div>{f'<div class="match">{cases}</div>' if blocs else ""}{pied(pied_texte)}"""
    css = f""".cote{{position:absolute;top:0;bottom:0;width:50%}} .cote.r{{right:0;background:linear-gradient(200deg,#ffffff44 -30%,transparent 50%)}}
.cote.a{{left:0;background:linear-gradient(160deg,{teinte}aa -30%,transparent 50%)}}
.diag{{position:absolute;left:50%;top:360px;bottom:330px;width:4px;margin-left:-2px;transform:skewX(-12deg);background:linear-gradient(transparent,{OR},transparent)}}
.haut{{position:absolute;top:56px;left:0;right:0;text-align:center}} .haut img{{height:110px;max-width:300px;object-fit:contain}}
.surtitre{{margin-top:12px;font-size:32px;font-weight:700;color:{OR}}} h1{{margin:4px 0 0;font-size:70px;font-weight:900;line-height:1.1}}
.duel{{position:absolute;top:390px;left:0;right:0;display:flex;justify-content:space-around;direction:ltr}}
.eq{{width:420px;display:flex;flex-direction:column;align-items:center}}
.halo{{width:400px;height:400px;border-radius:50%;display:flex;align-items:center;justify-content:center;background:radial-gradient(circle,#ffffff22 0,#ffffff08 55%,transparent 70%)}}
.halo img{{width:310px;height:310px;object-fit:contain;filter:drop-shadow(0 16px 30px #000c)}}
.eq b{{margin-top:14px;font-family:Alexandria;font-size:44px;font-weight:800;direction:rtl;white-space:nowrap}}
.eq em{{font-style:normal;font-size:24px;font-weight:600;color:#aab6ca;direction:rtl}}
.x{{position:absolute;top:540px;left:0;right:0;text-align:center;font-family:Alexandria;font-size:110px;font-weight:900;color:{OR};text-shadow:0 6px 24px #000}}
.match{{position:absolute;left:56px;right:56px;bottom:130px;background:#ffffff12;border-top:5px solid {OR};padding:20px 28px;display:grid;
grid-template-columns:repeat({max(len(blocs), 1)},1fr);gap:20px}}
.match small{{display:block;font-size:25px;font-weight:700;color:{OR}}} .match span{{font-family:Alexandria;font-size:34px;font-weight:700}}"""
    return page(theme, logo_ligue, corps, css)


def html_compo(m, formation, joueurs, banc):
    """joueurs : [(nom arabe, x, y, numéro)] (x : de son but au but adverse, y : de sa gauche à sa droite) ; banc : [(nom, numéro)].
    Le Real attaque vers le haut : sa droite est à droite de l'image."""
    haut, bas = 345, 1150
    pions = "".join(f'<div class="p" style="left:{y * 100:.1f}%;top:{haut + (1 - x) * (bas - haut):.0f}px"><i class="titre">{num}</i><b>{e(nom)}</b></div>'
                    for nom, x, y, num in joueurs)
    remp = "".join(f'<span><em class="titre">{num}</em>{e(nom)}</span>' for nom, num in banc)
    fin = f'<span class="f">{e(formation)}</span>' if formation else ""
    corps = f"""<div class="tete">{affiche(m, 84)}<div class="titres"><div class="surtitre">{e(m["competition"])}</div>
<h1 class="titre">التشكيلة الرسمية</h1><h2 class="titre">{f"أمام {e(m['adv'])}" if m["adv"] else ""}</h2></div></div>
{bandeau(m, fin, "bandeau b")}
<div class="terrain"><div class="s h"></div><div class="s b"></div></div><div class="pions">{pions}</div>
{f'<div class="banc"><b>البدلاء:</b>{remp}</div>' if banc else ""}{pied(f"ملعب {m['stade']}" if m["stade"] else "")}"""
    css = f""".tete{{position:absolute;left:56px;right:56px;top:44px;display:flex;justify-content:space-between;align-items:flex-start}}
.titres{{text-align:right}} .surtitre{{font-size:28px;font-weight:700;color:{OR}}}
h1{{margin:0;font-size:66px;font-weight:900;line-height:1.1}} h2{{margin:2px 0 0;font-size:34px;font-weight:700;color:#dfe6f2}}
.bandeau.b{{position:absolute;left:56px;right:56px;top:300px}}
.bandeau .f{{margin-right:auto;font-family:Alexandria;font-weight:800;color:#071226;background:{OR};padding:2px 14px;direction:ltr}}
.terrain{{position:absolute;left:56px;right:56px;top:385px;height:775px;border:2px solid #ffffff2e;border-radius:16px;
background:repeating-linear-gradient(#ffffff06 0 86px,#00000000 86px 172px),#00000040}}
.terrain:before{{content:"";position:absolute;left:0;right:0;top:50%;border-top:2px solid #ffffff2e}}
.terrain:after{{content:"";position:absolute;left:50%;top:50%;width:180px;height:180px;margin:-90px 0 0 -90px;border:2px solid #ffffff2e;border-radius:50%}}
.s{{position:absolute;left:27%;right:27%;height:130px;border:2px solid #ffffff2e}} .s.h{{top:-2px;border-top:0}} .s.b{{bottom:-2px;border-bottom:0}}
.pions{{position:absolute;left:130px;right:130px;top:0;bottom:0;direction:ltr}}
.p{{position:absolute;transform:translate(-50%,-50%);display:flex;flex-direction:column;align-items:center;width:230px}}
.p i{{width:70px;height:70px;border-radius:50%;background:#fff;border:5px solid {OR};display:flex;align-items:center;justify-content:center;
font-style:normal;font-size:30px;font-weight:900;color:#0a1628;box-shadow:0 6px 16px #000a}}
.p b{{margin-top:6px;font-size:28px;font-weight:800;white-space:nowrap;background:#000000a0;border-radius:10px;padding:0 12px;direction:rtl}}
.banc{{position:absolute;left:56px;right:56px;top:1172px;direction:rtl;display:flex;flex-wrap:wrap;gap:4px 18px;font-size:23px;font-weight:700;color:#dfe6f2}}
.banc b{{color:{OR};font-weight:800;margin-left:6px}} .banc em{{font-style:normal;color:{OR};margin-left:6px;font-weight:800}}"""
    return page(m["theme"], m["ligue"], corps, css)


def html_notes(m, score, medias, lignes):
    """Notes des joueurs par journal. score : (buts de l'adversaire, buts du Real), dans l'ordre des blasons ; medias : noms arabes ;
    lignes : [[(joueur, [note ou None par média], moyenne)]] du gardien aux attaquants ; notes déjà écrites (« 7.5 »)."""
    joueurs = [j for ligne in lignes for j in ligne]
    haut = min(74, (1350 - 64 - 24 - 400 - 14 * (len(lignes) - 1)) // len(joueurs))
    meilleure = max(float(j[2]) for j in joueurs)
    colonnes = f"grid-template-columns:minmax(0,1.5fr) repeat({len(medias)},minmax(0,1fr)) 150px"
    tete = "".join(f"<span>{e(x)}</span>" for x in medias)
    blocs = "".join('<div class="bloc">' + "".join(
        f'<div class="r{" top" if float(moy) == meilleure else ""}" style="{colonnes};height:{haut}px"><b>{e(nom)}</b>'
        + "".join(f'<span class="{"" if n else "vide"}">{n or "–"}</span>' for n in notes) + f'<i class="titre">{moy}</i></div>'
        for nom, notes, moy in ligne) + "</div>" for ligne in lignes if ligne)
    adv = f'<img src="{m["adverse"]}">' if m["adverse"] else ""
    real = f'<img src="{m["real"]}">' if m["real"] else ""
    corps = f"""<div class="tete"><div class="titres"><div class="surtitre">{e(m["competition"])}</div>
<h1 class="titre">تقييمات الصحافة</h1><h2>لاعبو ريال مدريد، من 10</h2></div>
<div class="score titre">{adv}<em>{score[0]}</em><u>-</u><em>{score[1]}</em>{real}</div></div>
<div class="table"><div class="r noms" style="{colonnes}"><b></b>{tete}<i>المتوسط</i></div>{blocs}</div>{pied("")}"""
    css = f""".tete{{position:absolute;left:56px;right:56px;top:48px;display:flex;justify-content:space-between;align-items:center}}
.surtitre{{font-size:28px;font-weight:700;color:{OR}}} h1{{margin:0;font-size:62px;font-weight:900;line-height:1.15}} h2{{margin:4px 0 0;font-size:30px;font-weight:700;color:#dfe6f2}}
.score{{direction:ltr;display:flex;align-items:center;gap:16px;font-size:64px;font-weight:900}} .score img{{width:96px;height:96px;object-fit:contain;filter:drop-shadow(0 6px 12px #0009)}}
.score em{{font-style:normal}} .score u{{text-decoration:none;color:{OR}}}
.table{{position:absolute;left:56px;right:56px;top:275px}}
.r{{display:grid;align-items:center;text-align:center;font-size:30px;font-weight:700;color:#dfe6f2;padding-right:20px}}
.r b{{text-align:right;font-size:31px;font-weight:800;color:#fff;white-space:nowrap}} .r i{{font-style:normal;font-size:31px;font-weight:800;color:{OR}}}
.bloc{{background:#ffffff0f;border-right:6px solid {OR};margin-bottom:14px}} .bloc .r+.r{{border-top:1px solid #ffffff1f}}
.noms{{height:104px;font-size:25px;line-height:1.25;color:#e8edf6;padding-left:0;border-right:6px solid transparent}} .noms i{{font-size:27px}}
.noms span{{padding:0 16px}} .vide{{opacity:.4}} .top{{background:{OR}}} .r.top,.r.top b,.r.top i{{color:#071226}}"""
    return page(m["theme"], m["ligue"], corps, css)


def rendre(html, png):
    """PNG fabriqué par Edge, ou None (Edge absent ou en échec)."""
    from couvertures import EDGE, capture
    if not EDGE:
        return None
    png.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as travail:
        return png if capture(html, png, L, H, Path(travail)) else None


# ---------------------------------------------------------------- liste des convoqués

POSTES = (("Porteros", "حراسة المرمى"), ("Defensas", "الدفاع"), ("Centrocampistas", "الوسط"), ("Delanteros", "الهجوم"))


def convocation(page_html):
    """[(poste arabe, [noms courts])] de la page de convocation du club : texte de l'article dans ses données structurées
    (« articleBody »), une ligne par poste (« Porteros: Courtois, Lunin y Mestre. »), jamais les menus ni le bas de la page."""
    m = re.search(r'"articleBody"\s*:\s*("(?:[^"\\]|\\.)*")', page_html)
    texte = json.loads(m.group(1), strict=False) if m else ""
    lignes = []
    for es, ar in POSTES:
        m = re.search(rf"^\s*{es}\s*:\s*(.+?)\.?\s*$", texte, re.M)
        if m:
            lignes.append((ar, [n.strip() for n in re.split(r",| y ", m.group(1)) if n.strip()]))
    return lignes


def absents_du_tweet(tweet):
    """[(titre, [noms])] des lignes d'absents du tweet (onze.avec_absents) : la carte et le texte disent la même chose."""
    from onze import LIGNE_ABSENTS
    return [(m.group(1), [n.strip() for n in re.split(r"[،,]", m.group(2)) if n.strip()])
            for m in map(LIGNE_ABSENTS.match, (tweet or "").splitlines()) if m]


def prochain_match(utc=None):
    from calendrier import lire_matchs
    now = utc or maintenant()
    debuts = sorted(datetime.fromisoformat(m["debut"]) for m in lire_matchs() if m.get("debut"))
    return next((d for d in debuts if d > now), None)


def connu(nom):
    """Nom arabe (onze.JOUEURS_AR) d'un nom court du club, ou None."""
    from onze import JOUEURS_AR
    return JOUEURS_AR.get(plat(nom_complet(nom)).strip())


def presents(postes):
    """Noms arabes des convoqués connus : l'équipe première moins eux = les absents (onze.avec_absents)."""
    return [connu(n) for _, noms in postes for n in noms if connu(n)]


def liste_du_club(lien):
    """convocation() de la page du club, ou None (page d'un journal, illisible). Ses noms font foi, même un jeune inconnu ; un
    nom qui peut être celui de plusieurs joueurs (« Álvaro ») fausserait les absents : texte seul."""
    from commun import lire_page
    if "realmadrid.com/" not in lien or "/primer-equipo/convocatorias/" not in lien:
        return None
    try:
        postes = convocation(lire_page(lien))
        if len(postes) < len(POSTES):
            raise ValueError("les quatre postes ne sont pas dans l'article")
        inconnus = [n for _, noms in postes for n in noms if not connu(n)]
        if ambigus := [n for n in inconnus if any(meme_joueur(n, complet) for complet in CONFIG.get("numeros_joueurs", {}))]:
            raise ValueError(f"plusieurs joueurs possibles : {', '.join(ambigus)}")
    except Exception as err:  # noqa: BLE001 - réseau ou page changée : la liste part en texte seul
        print(f"  ! liste du club illisible ({err}) : texte seul")
        return None
    if inconnus:
        print(f"  ! cartes : {', '.join(inconnus)} absent(s) de onze.JOUEURS_AR, nom arabe pris dans le tweet, sinon écrit par Claude")
    return postes


def nom_du_tweet(tweet, rang, place, nombre):
    """Graphie d'un inconnu dans le tweet, à la même place que sur la page du club (même nom sur la carte et dans le texte) ;
    None si la ligne n'a pas le même nombre de noms ou si la place est prise par un joueur connu."""
    from onze import lignes_des_postes, reconnus
    lignes = lignes_des_postes(tweet or "")
    if rang >= len(lignes) or len(lignes[rang]) != nombre:
        return None
    nom = lignes[rang][place].strip(" .")
    return nom if nom and not reconnus(f"▪️ :{nom}") else None


def image_liste(postes, tweet, dossier):
    """PNG de la carte de la liste des convoqués (postes : liste_du_club), ou None : le texte part alors seul."""
    from onze import nom_ar
    debut = prochain_match()
    if not debut:
        return None
    png = Path(dossier) / f"liste-{debut:%Y%m%dT%H%M}.png"
    if png.exists():
        return png
    try:
        lignes = [(ar, sorted(((numero(n), connu(n) or nom_du_tweet(tweet, r, k, len(noms)) or nom_ar(n)) for k, n in enumerate(noms)),
                              key=lambda j: (j[0] == "", j[0] or 0))) for r, (ar, noms) in enumerate(postes)]
        joueur = vedette([nom_complet(n) for _, noms in postes for n in noms])
        html = html_liste(entete_match(debut), lignes, absents_du_tweet(tweet), portrait_detoure(joueur) if joueur else None)
    except Exception as err:  # noqa: BLE001 - FotMob ou Claude en échec : la liste part en texte seul
        print(f"  ! carte de la liste impossible ({err}) : texte seul")
        return None
    return rendre(html, png)


# ---------------------------------------------------------------- tirage

PROMPT_TIRAGE = """Voici un tweet en arabe sur le résultat d'un tirage au sort qui concerne le Real Madrid. Extrais :
- "adversaire_latin" : le nom de l'adversaire du Real en lettres latines, tel que l'écrit la presse espagnole ;
- "adversaire" : son nom en arabe, comme dans le tweet ;
- "tour" : le tour en arabe (ex. « دور الـ32 », « ثمن النهائي ») ;
- "blocs" : 2 ou 3 cases courtes [titre, valeur] en arabe, d'après le tweet seulement : match unique -> [["الموعد", ...], ["الملعب", ...],
  ["النظام", "مباراة واحدة"]] ; aller-retour -> [["الذهاب", date], ["الإياب", date]]. Pas de case dont le tweet ne donne pas la valeur.
Réponds UNIQUEMENT avec un tableau JSON qui contient ce seul objet, sans texte autour : [{{...}}]

{tweet}
"""


# divisions par nom FotMob (primaryLeagueName) ; une autre : rien sur la carte, jamais devinée
DIVISIONS = {"LaLiga": "الليغا", "LaLiga2": "الدرجة الثانية", "Primera Federación": "الدرجة الأولى للهواة",
             "Segunda Federación": "الدرجة الثانية للهواة", "Tercera Federación": "الدرجة الثالثة للهواة",
             "Premier League": "الدوري الإنجليزي", "Serie A": "الدوري الإيطالي", "Bundesliga": "الدوري الألماني",
             "Ligue 1": "الدوري الفرنسي", "Liga Portugal": "الدوري البرتغالي", "Eredivisie": "الدوري الهولندي"}


def division(equipe):
    """Division de l'adversaire en arabe, lue sur sa page FotMob, "" si inconnue (18 déc. : Claude l'écrivait de mémoire,
    absente du tweet). L'adresse doit porter le nom de l'équipe : « /overview/x » rend une page vide."""
    import fotmob
    nom = re.sub(r"[^a-z0-9]+", "-", plat(equipe["name"])).strip("-")
    try:
        ligue = fotmob.page(f"/teams/{equipe['id']}/overview/{nom}")["fallback"][f"team-{equipe['id']}"]["details"]["primaryLeagueName"]
    except Exception as err:  # noqa: BLE001 - FotMob : la carte part sans division
        print(f"  ! division de l'adversaire illisible ({err})")
        return ""
    return DIVISIONS.get(ligue, "")


def image_tirage(tweet, dossier, utc=None):
    """PNG de la carte du tirage d'après le post « 🚨 », ou None (adversaire pas encore au calendrier FotMob du Real :
    nouvel essai à la vérification suivante)."""
    import fotmob
    from commun import appeler_json
    png = Path(dossier) / f"tirage-{hashlib.md5(tweet.encode()).hexdigest()[:10]}.png"
    if png.exists():
        return png
    try:
        d = appeler_json(PROMPT_TIRAGE.format(tweet=tweet), CONFIG.get("modele_tri", "haiku"))[0][0]
        rencontre = next((m for m in fotmob.calendrier() if any(
            meme_joueur(d["adversaire_latin"], m[c]["name"]) or meme_joueur(m[c]["name"], d["adversaire_latin"])
            for c in ("home", "away") if m[c]["id"] != fotmob.EQUIPE)), None)
        if not rencontre:
            return None
        adverse = rencontre["away"] if rencontre["home"]["id"] == fotmob.EQUIPE else rencontre["home"]
        ligue = (rencontre.get("tournament") or {}).get("leagueId")
        theme = LIGUES.get(ligue, "neutre")
        blason = logo("team", adverse["id"])
        competition = NOMS_COMPETITION.get(theme, "")
        html = html_tirage(theme, b64(logo("league", ligue)) if ligue else "", b64(logo("team", 8633)), b64(blason), couleur(blason),
                           f"قرعة {d.get('tour', '')}" + (f" · {competition}" if competition else ""),
                           d["adversaire"], division(adverse), "الليغا", [tuple(b) for b in d.get("blocs", [])][:3], competition)
    except Exception as err:  # noqa: BLE001 - Claude, FotMob : nouvel essai à la vérification suivante
        print(f"  ! carte du tirage impossible ({err})")
        return None
    return rendre(html, png)

# ---------------------------------------------------------------- tableau jusqu'à la finale (8es de la C1)

def tableau(playoff, real=8633):
    """(moitié du Real, autre moitié) : 8 identifiants FotMob chacune, dans l'ordre du tableau (matchs des 8es par drawOrder :
    1-2 -> quart 1, 3-4 -> quart 2...), et la date UTC de la finale ou None ; None si les 8es ne sont pas tous connus ou sans
    le Real (tableau pas encore tiré)."""
    rounds = {r["stage"]: r["matchups"] for r in playoff.get("rounds", [])}
    huitiemes = sorted(rounds.get("1/8", []), key=lambda m: m["drawOrder"])
    if len(huitiemes) != 8 or any(m["tbdTeam1"] or m["tbdTeam2"] for m in huitiemes):
        return None
    equipes = [i for m in huitiemes for i in (m["homeTeamId"], m["awayTeamId"])]
    if real not in equipes:
        return None
    a, b = equipes[:8], equipes[8:]
    finale = next((m.get("matches") or [{}] for m in rounds.get("final", [])), [{}])[0]
    utc = ((finale.get("status") or {}).get("utcTime") or "")[:19]
    return (a, b) if real in a else (b, a), datetime.fromisoformat(utc) if utc else None


def html_tableau(moities, logos, logo_ligue, date_finale="", real=8633):
    """Carte « الطريق إلى النهائي » (maquette approuvée le 8 déc.) : moitié du Real à droite, traits blancs fins, seul le
    blason du Real cerclé d'or ; la finale au centre avec le logo de la compétition (seul emblème)."""
    haut, bas, centre = 400, 1225, 540
    ys = [haut + (i + .5) * (bas - haut) / 8 for i in range(8)]
    xs = (1000, 900, 800, 700)  # blasons, puis vainqueurs des 8es, des quarts, des demies (côté droit ; gauche en miroir)
    traits, noeuds, blasons = [], [], []
    for equipes, mx in zip(moities, (lambda x: x, lambda x: 1080 - x)):
        y_prec = ys
        for n, x1 in enumerate(xs[1:]):
            x0 = xs[0] - 46 if n == 0 else xs[n]
            suivants = []
            for k in range(0, len(y_prec), 2):
                ym = (y_prec[k] + y_prec[k + 1]) / 2
                traits += [f"M{mx(x0)},{y} H{mx(x1)} V{ym}" for y in (y_prec[k], y_prec[k + 1])]
                noeuds.append((mx(x1), ym))
                suivants.append(ym)
            y_prec = suivants
        traits.append(f"M{mx(xs[-1])},{y_prec[0]} H{mx(centre + 95)}")
        for y, ident in zip(ys, equipes):
            r = 48 if ident == real else 40
            blasons.append(f'<img class="b{" real" if ident == real else ""}" src="{logos[ident]}" style="left:{mx(xs[0]) - r}px;top:{y - r}px">')
    svg = ('<svg class="tableau" viewBox="0 0 1080 1350">'
           + "".join(f'<path d="{d}" stroke="#ffffff55" stroke-width="3" fill="none"/>' for d in traits)
           + "".join(f'<circle cx="{x}" cy="{y}" r="7" fill="#0b1a33" stroke="#ffffff88" stroke-width="3"/>' for x, y in noeuds) + "</svg>")
    etapes = "".join(f'<span style="left:{x - 80}px">{t}</span>' for x, t in (
        (xs[0] - 30, "ثمن النهائي"), (xs[2], "ربع"), (xs[3], "نصف"), (centre, "النهائي"),
        (1080 - xs[3], "نصف"), (1080 - xs[2], "ربع"), (1080 - xs[0] + 30, "ثمن النهائي")))
    yc = (haut + bas) / 2
    corps = f"""{svg}{"".join(blasons)}
<div class="haut"><div class="surtitre">قرعة ثمن النهائي · دوري الأبطال</div><h1 class="titre">الطريق إلى النهائي</h1></div>
<div class="etapes">{etapes}</div>
<div class="finale" style="top:{yc - 95}px">{f'<img src="{logo_ligue}">' if logo_ligue else ""}<b>النهائي</b>{f"<small>{e(date_finale)}</small>" if date_finale else ""}</div>
{pied("دوري الأبطال")}"""
    css = f""".tableau{{position:absolute;inset:0;width:1080px;height:1350px}}
.haut{{position:absolute;top:60px;left:0;right:0;text-align:center}} .surtitre{{font-size:32px;font-weight:700;color:{OR}}}
h1{{margin:6px 0 0;font-size:82px;font-weight:900;line-height:1.1}}
.etapes span{{position:absolute;top:322px;width:160px;text-align:center;font-size:22px;font-weight:700;color:#aab6ca}}
.b{{position:absolute;width:80px;height:80px;object-fit:contain;filter:drop-shadow(0 4px 8px #000a)}}
.b.real{{width:96px;height:96px;border-radius:50%;padding:10px;background:radial-gradient(circle,#ffffff26,#ffffff00 70%);
box-shadow:0 0 0 4px {OR},0 0 30px {OR}88}}
.finale{{position:absolute;left:{centre - 95}px;width:190px;height:190px;border-radius:50%;display:flex;flex-direction:column;align-items:center;
justify-content:center;background:radial-gradient(circle,#1d3a6e,#0b1a33 70%);box-shadow:0 0 0 4px {OR},0 0 40px #000c}}
.finale img{{width:84px;{BLANC}}} .finale b{{font-family:Alexandria;font-size:30px;font-weight:800;color:{OR};margin-top:4px}}
.finale small{{font-size:17px;font-weight:700;color:#cfd8e6}}"""
    return page("c1", "", corps, css)  # sans starball en filigrane : il est déjà au centre (un seul grand emblème)


def image_tableau(dossier):
    """PNG du tableau de la Ligue des champions jusqu'à la finale (saison en cours sur FotMob), ou None tant que les 8es ne
    sont pas tous tirés (nouvel essai à la vérification suivante)."""
    import fotmob
    from threads import MOIS_AR
    try:
        lu = tableau(fotmob.page("/leagues/42/playoff/champions-league")["playoff"])
        if not lu:
            return None
        moities, finale = lu
        png = Path(dossier) / f"tableau-{hashlib.md5(str(moities).encode()).hexdigest()[:10]}.png"
        if png.exists():
            return png
        logos = {i: b64(logo("team", i)) for m in moities for i in m}
        date = f"{finale.day} {MOIS_AR[finale.month - 1]}" if finale else ""
        html = html_tableau(moities, logos, b64(logo("league", 42)), date)
    except Exception as err:  # noqa: BLE001 - FotMob : nouvel essai à la vérification suivante
        print(f"  ! carte du tableau impossible ({err})")
        return None
    return rendre(html, png)
