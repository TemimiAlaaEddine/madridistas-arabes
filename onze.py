"""Image de la composition officielle du Real Madrid : les 11 titulaires à leur place sur un terrain, jointe au post « 📋 التشكيلة »
(le texte ne liste plus les joueurs, choix de l'utilisateur du 4 déc.).

Positions lues sur FotMob (page du match, sans Bright Data) dès que sa composition n'est plus « predicted » (avant la
confirmation, FotMob recopie le onze du match précédent) ; Sofascore en secours à partir de 55 min avant le coup d'envoi
(Edge, sinon Bright Data). Recherche de 1 h 20 avant le coup d'envoi jusqu'au coup d'envoi.

Usage : python onze.py AAAA-MM-JJTHH:MM:SS   (coup d'envoi UTC d'un match joué : refait son image dans sortie/)
"""
import re
import sys
import tempfile
from datetime import datetime, timedelta
from html import escape as e
from pathlib import Path

from commun import BASE, maintenant, plat

L, H = 1080, 1350
DEBUT, SECOURS = timedelta(minutes=80), timedelta(minutes=55)  # avant le coup d'envoi
JOUEURS_AR = {  # nom court arabe, comme dans les tweets ; un nom absent est demandé à Claude
    "thibaut courtois": "كورتوا", "andriy lunin": "لونين", "sergio mestre": "مستري", "raul asencio": "أسينسيو",
    "eder militao": "ميليتاو", "dean huijsen": "هاوسن", "trent alexander-arnold": "ترينت", "ibrahima konate": "كوناتي",
    "marc cucurella": "كوكوريا", "alvaro carreras": "كاريراس", "antonio rudiger": "روديغر", "ferland mendy": "ميندي",
    "denzel dumfries": "دمفريز", "jude bellingham": "بيلينغهام", "eduardo camavinga": "كامافينغا", "federico valverde": "فالفيردي",
    "rodrygo": "رودريغو", "aurelien tchouameni": "تشواميني", "arda guler": "أردا غولر", "bernardo silva": "برناردو سيلفا",
    "vinicius junior": "فينيسيوس", "endrick": "إندريك", "kylian mbappe": "مبابي", "carlos espi": "إسبي", "brahim diaz": "إبراهيم دياز",
    "yan diomande": "ديوماندي", "thiago pitarch": "تياغو بيتارش",
}


def prochain(utc=None):
    """Coup d'envoi (UTC) du match de matchs.json dans la fenêtre de la composition (1 h 20 avant, jusqu'au coup d'envoi), sinon None."""
    from calendrier import lire_matchs
    now = utc or maintenant()
    for m in lire_matchs():
        try:
            d = datetime.fromisoformat(m["debut"])
        except (KeyError, ValueError):
            continue
        if d - DEBUT <= now < d:
            return d
    return None


def attendre(utc=None):
    """Le post « 📋 التشكيلة » attend son image : un match commence dans moins de 3 h (au coup d'envoi, il part sans elle)."""
    from calendrier import lire_matchs
    now = utc or maintenant()
    return any(timedelta(0) < datetime.fromisoformat(m["debut"]) - now < timedelta(hours=3) for m in lire_matchs() if m.get("debut"))


def nom_ar(nom):
    if plat(nom).strip() in JOUEURS_AR:
        return JOUEURS_AR[plat(nom).strip()]
    try:
        from commun import appeler_claude
        ar = appeler_claude(f"Écris le nom de famille du footballeur « {nom} » tel que l'écrivent les médias sportifs arabes "
                            "(beIN, Kooora), en lettres arabes seulement, et rien d'autre.", "sonnet", "low").strip()
        return ar if len(ar) < 30 and re.search(r"[؀-ۿ]", ar) else nom
    except BaseException:  # noqa: BLE001 - Claude absent ou en échec : le nom latin plutôt que pas d'image
        return nom


def fotmob(debut):
    """(formation, [(nom, x, y)]) du Real si FotMob a la composition confirmée, sinon None. x : de son but (0) au but adverse
    (1) ; y : de la gauche (0) à la droite (1) du Real (Valverde arrière droit à 0,875 le 2 déc.)."""
    import fotmob as f
    fixtures = f.page(f"/teams/{f.EQUIPE}/fixtures/real-madrid")["fallback"][f"team-{f.EQUIPE}"]["fixtures"]["allFixtures"]["fixtures"]
    match = next((m for m in fixtures if abs(datetime.fromisoformat(m["status"]["utcTime"].replace("Z", "")) - debut) < timedelta(hours=3)), None)
    if not match:
        return None
    lu = f.page(match["pageUrl"])["content"].get("lineup") or {}
    if lu.get("lineupType") == "predicted":
        return None
    real = next((lu[c] for c in ("homeTeam", "awayTeam") if (lu.get(c) or {}).get("id") == f.EQUIPE
                 or "Real Madrid" in (lu.get(c) or {}).get("name", "")), None)
    titulaires = (real or {}).get("starters") or []
    if len(titulaires) != 11:
        return None
    from calendrier import nom_arabe_claude
    adverse = next((lu[c].get("name") for c in ("homeTeam", "awayTeam") if lu.get(c) and lu[c] is not real), None)
    return (real.get("formation"), [(nom_ar(j["name"]), j["horizontalLayout"]["x"], j["horizontalLayout"]["y"]) for j in titulaires],
            nom_arabe_claude(adverse) if adverse else "", [nom_ar(j["name"]) for j in real.get("subs") or []])


def sofascore(debut):
    """Même chose depuis Sofascore (composition « confirmed ») ; places tirées de la formation, joueurs dans l'ordre donné."""
    from calendrier import SOFA_EQUIPE, evenement, nom_arabe
    from match import sofascore as lire
    evt = evenement(debut.isoformat())
    if not evt:
        return None
    lu = lire(f"event/{evt['id']}/lineups")
    if not lu.get("confirmed"):
        return None
    real = lu["home" if evt["homeTeam"]["id"] == SOFA_EQUIPE else "away"]
    titulaires = [j for j in real.get("players", []) if not j.get("substitute")]
    formation = real.get("formation") or ""
    lignes = [1] + [int(n) for n in formation.split("-") if n.isdigit()]
    if len(titulaires) != 11 or sum(lignes) != 11:
        return None
    # shortcut: chaque ligne supposée donnée de la droite vers la gauche du Real (ordre habituel de Sofascore), à vérifier au 1er secours
    joueurs, i = [], 0
    for r, n in enumerate(lignes):
        for k in range(n):
            joueurs.append((nom_ar(titulaires[i]["player"]["name"]), 0.1 + 0.77 * r / (len(lignes) - 1), 1 - (k + 0.5) / n))
            i += 1
    adverse = evt["awayTeam" if evt["homeTeam"]["id"] == SOFA_EQUIPE else "homeTeam"]
    return formation, joueurs, nom_arabe(adverse), [nom_ar(j["player"]["name"]) for j in real.get("players", []) if j.get("substitute")]


def page(formation, joueurs, adverse="", remplacants=()):
    """Terrain vertical, le Real attaque vers le haut : sa droite est à droite de l'image ; l'adversaire en sous-titre, les
    remplaçants sous le terrain."""
    haut, bas = 245, 1030
    pions = "".join(
        f'<div class="j" style="left:{y * 100:.1f}%;top:{haut + (1 - x) * (bas - haut):.0f}px"><i></i><b>{e(nom)}</b></div>'
        for nom, x, y in joueurs)
    from couvertures import COUV_POLICES
    return f"""<!doctype html><html lang="ar"><head><meta charset="utf-8">{COUV_POLICES}<style>
body{{margin:0;width:{L}px;height:{H}px;overflow:hidden;background:#0a1628;color:#fff;font-family:Cairo,Tahoma,sans-serif}}
h1{{margin:0;padding:26px 0 0;text-align:center;font-size:50px;font-weight:700;direction:rtl}}
.f{{text-align:center;font-size:34px;font-weight:600;direction:rtl;margin-top:-6px}} .f span{{color:#b08d1e;font-weight:700;unicode-bidi:isolate;direction:ltr}}
.terrain{{position:absolute;left:60px;right:60px;top:200px;bottom:300px;border:3px solid #24344f;border-radius:14px;
background:repeating-linear-gradient(#0f2a1f 0 92px,#12301f 92px 184px)}}
.terrain:before{{content:"";position:absolute;left:0;right:0;top:50%;border-top:3px solid #24344f}}
.terrain:after{{content:"";position:absolute;left:50%;top:50%;width:200px;height:200px;margin:-100px 0 0 -100px;border:3px solid #24344f;border-radius:50%}}
.s{{position:absolute;left:28%;right:28%;height:150px;border:3px solid #24344f}} .s.h{{top:-3px}} .s.b{{bottom:-3px}}
.pions{{position:absolute;left:110px;right:110px;top:0;bottom:0;direction:ltr}}
.j{{position:absolute;transform:translate(-50%,-50%);display:flex;flex-direction:column;align-items:center;width:240px}}
.j i{{width:62px;height:62px;border-radius:50%;background:#fff;border:6px solid #b08d1e;box-sizing:border-box}}
.j b{{margin-top:6px;font-size:32px;font-weight:700;direction:rtl;white-space:nowrap;text-shadow:0 2px 6px #000}}
.banc{{position:absolute;left:60px;right:60px;top:1072px;direction:rtl;text-align:center;font-size:28px;line-height:1.55}}
.banc b{{color:#b08d1e;font-size:30px;display:block}} .banc span{{white-space:nowrap}}
.pied{{position:absolute;bottom:18px;right:60px;color:#b08d1e;font-size:24px;font-weight:600;direction:ltr}}
</style></head><body><h1>التشكيلة الرسمية لريال مدريد</h1>
<div class="f">{f"أمام {e(adverse)} · " if adverse else ""}<span>{e(formation or "")}</span></div>
<div class="banc">{"<b>البدلاء</b>" + "، ".join(f"<span>{e(n)}</span>" for n in remplacants) if remplacants else ""}</div>
<div class="terrain"><div class="s h"></div><div class="s b"></div></div><div class="pions">{pions}</div>
<div class="pied">@ElMadridistAlaa</div></body></html>"""


def image(dossier=None, utc=None):
    """PNG de la composition du match en cours de fenêtre (faite une fois, reprise ensuite), ou None tant qu'elle n'est pas confirmée."""
    debut = prochain(utc)
    if not debut:
        return None
    dossier = Path(dossier or tempfile.gettempdir())
    png = dossier / f"onze-{debut:%Y%m%dT%H%M}.png"
    if png.exists():
        return png
    try:
        compo = fotmob(debut)
    except (OSError, ValueError, KeyError, TypeError) as err:
        print(f"  ! composition : FotMob illisible ({err})")
        compo = None
    if not compo and (utc or maintenant()) >= debut - SECOURS:
        try:
            compo = sofascore(debut)
        except Exception as err:  # noqa: BLE001 - Sofascore refusé, Bright Data épuisé : passage suivant
            print(f"  ! composition : Sofascore aussi illisible ({err})")
    if not compo:
        return None
    return rendre(compo, png)


def rendre(compo, png):
    from couvertures import EDGE, capture
    if not EDGE:
        return None
    png.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as travail:
        return png if capture(page(*compo), png, L, H, Path(travail)) else None


if __name__ == "__main__":
    d = datetime.fromisoformat(sys.argv[1])
    sortie = BASE / "sortie"
    print(rendre(fotmob(d), sortie / f"onze-{d:%Y%m%dT%H%M}.png"))
