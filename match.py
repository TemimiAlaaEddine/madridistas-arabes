"""Récupère les stats du dernier match du Real Madrid sur WhoScored, Sofascore et FotMob, puis les affiche.

Usage : python match.py            (dernier match terminé)
        python match.py <id>       (identifiant WhoScored d'un match précis, lu dans son adresse /Matches/<id>/)
        python match.py --date AAAA-MM-JJ   (le match de ce jour, heure de Madrid ; erreur s'il n'est pas encore terminé sur WhoScored)
        python match.py --quota  (requêtes Bright Data du mois, d'après son API, et part du quota de la clé gratuite)
Les pages sont gardées dans matchs/AAAA-MM-JJ-adversaire/ (hors git). Sert à la commande /match (.claude/skills/match).
WhoScored passe par Bright Data (clé "brightdata_api_token" dans secrets.json) : Cloudflare bloque les accès directs.
Sofascore passe par Edge sans fenêtre : son API refuse les requêtes qui ne viennent pas d'un navigateur.
FotMob (stats Opta par mi-temps, momentum, couloirs d'attaque) : page de match lue directement (fotmob.py).
"""
import html
import json
import re
import sqlite3
import subprocess
import sys
import traceback
from datetime import datetime, timedelta
from pathlib import Path

import bascules
import fotmob
import galerie
import onze
import postes
from connaissance import sans_accents
import whoscored
from couvertures import EDGE
from calendrier import lire_matchs
from commun import CONFIG, DB_PATH, curl, plat, restaurer_base
from threads import reglage

DOSSIER = Path(__file__).parent / "matchs"
SANS_FENETRE = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # lancé par la tâche planifiée : pas de console qui s'ouvre
WS_EQUIPE, SOFA_EQUIPE = 52, 2829  # Real Madrid sur WhoScored et Sofascore
ALIAS = {"Vinícius Júnior": {"VINI"}, "Arda Güler": {"ARDA"}}  # noms courts du club dans le nom de ses photos
LIGNE = re.compile(r"\[(\d{6,8}),\d+,'(\d\d-\d\d-\d\d)','[^']*',\d+,'([^']*)',\d+,\d+,'([^']*)',\d+,'([^']*)'")


_mois_bright = []


def bright_data(url):
    # dépasser les crédits gratuits suspend le compte (9 déc.) ; compteur lu une fois par processus, un match en coûte ~230
    if not _mois_bright:
        try:
            _mois_bright.append(usage_bright_data()[1])
        except Exception as err:  # noqa: BLE001 - compteur illisible : on lit quand même (direct), sans plafond ; Bright Data puise alors dans le solde
            print(f"  ! compteur Bright Data illisible ({err})")
            _mois_bright.append(0)
    if _mois_bright[0] >= 0.9 * CONFIG.get("brightdata_quota_mois", 5000):
        raise ValueError(f"Bright Data : plafond atteint ({_mois_bright[0]} requêtes ce mois-ci), lecture refusée pour {url}")
    # une ligne par requête, avec le code qui la demande (18 déc. : 2 710 requêtes en décembre, dont une part sans trace)
    appelant = next((f"{Path(f.filename).stem}.{f.name}" for f in reversed(traceback.extract_stack()[:-1])
                     if f.name not in ("bright_data", "sofascore", "lire_page_secours", "lu")), "?")
    print(f"  [Bright Data] {appelant} : {url[:90]}", file=sys.stderr, flush=True)  # stderr : des workflows lisent stdout
    corps = json.dumps({"zone": "mcp_unlocker", "url": url, "format": "raw"})
    page = curl("https://api.brightdata.com/request", "-H", f"Authorization: Bearer {reglage('brightdata_api_token')}",
                "-H", "Content-Type: application/json", "-d", corps, delai=180)
    if not page.strip():  # page refusée par le site : Bright Data répond 200 avec un corps vide
        raise ValueError(f"Bright Data : réponse vide pour {url}")
    return page.decode("utf-8", "replace")


def usage_bright_data():
    """(requêtes d'aujourd'hui, requêtes du mois, quota) de l'offre gratuite de Bright Data, d'après son API (compteur officiel :
    il compte tous les workflows et les requêtes faites hors du projet). Les 5 000 requêtes par mois (config.json
    « brightdata_quota_mois ») sont un pot commun au compte : toutes les zones Web Unlocker et SERP comptent, pas seulement
    mcp_unlocker. Au-delà, le solde passe en négatif et le compte est suspendu (9 déc.) : bright_data s'arrête à 90 %.
    Le Web Scraper API puise aussi dans ce pot sans apparaître ici : ne pas le réutiliser."""
    requetes = lambda p: (p or {}).get("reqs_unblocker", 0) + (p or {}).get("reqs_serp", 0)
    entete = ("-H", f"Authorization: Bearer {reglage('brightdata_api_token')}")
    jour = mois = 0
    for z in json.loads(curl("https://api.brightdata.com/zone/get_active_zones", *entete)):
        if z.get("type") not in ("unblocker", "serp"):
            continue
        cout = next(iter(json.loads(curl(f"https://api.brightdata.com/zone/cost?zone={z['name']}", *entete)).values()))
        jour += requetes(cout.get("back_d0"))  # aujourd'hui
        mois += requetes(cout.get("back_m0"))  # mois en cours
    return jour, mois, CONFIG.get("brightdata_quota_mois", 5000)


def quota_bright_data():
    """(requêtes du mois, quota) : voir usage_bright_data."""
    return usage_bright_data()[1:]


def ligne_quota():
    n, quota = quota_bright_data()
    alerte = " ALERTE : plus de 80 % du quota gratuit, Bright Data coupé à 90 %" if n >= 0.8 * quota else ""
    return f"Bright Data (mois en cours, offre gratuite) : {n} requêtes sur {quota} ({100 * n / quota:.0f} %){alerte}"


SOFASCORE = "https://www.sofascore.com/api/v1/"


def sofascore_gratuit(chemin):
    """Réponse de Sofascore lue par le navigateur du PC, ou None (navigateur absent, ou refusé comme sur les serveurs de GitHub)."""
    try:
        r = subprocess.run([EDGE, "--headless=new", "--disable-gpu", "--virtual-time-budget=10000", "--dump-dom", SOFASCORE + chemin],
                           capture_output=True, timeout=90, check=True, creationflags=SANS_FENETRE)
        d = json.loads(html.unescape(re.search(r"<pre[^>]*>(.*)</pre>", r.stdout.decode("utf-8"), re.S).group(1)))
        if "error" not in d:  # refus du navigateur (serveurs de GitHub) : Sofascore répond {"error": {"code": 403}} en JSON
            return d
    except (subprocess.SubprocessError, OSError, TypeError, AttributeError, ValueError):
        pass
    return None


def sofascore(chemin):
    d = sofascore_gratuit(chemin)
    if d is not None:
        return d
    url = SOFASCORE + chemin  # repli sur Bright Data, qui échoue parfois au 1er essai
    try:
        d = json.loads(bright_data(url))
    except (subprocess.SubprocessError, ValueError):
        d = json.loads(bright_data(url))
    if "error" in d:
        raise ValueError(f"Sofascore : {d['error']}")
    return d


def matchs_joues(calendrier):
    """(id, date, domicile, extérieur, score) des matchs terminés de la page calendrier WhoScored."""
    return [m for m in LIGNE.findall(calendrier) if m[4] != "vs"]


def course(s):
    """« 11,9 km, 12 sprints, 32,0 km/h au plus » d'après les stats Sofascore d'un joueur, ou "" (publié quelques heures ou jours après le match)."""
    if not s.get("kilometersCovered"):
        return ""
    return f"{s['kilometersCovered']:.1f} km, {s.get('numberOfSprints', 0)} sprints, {s.get('topSpeed', 0):.1f} km/h au plus".replace(".", ",")


def courses(dossier):
    """{numéro de maillot: course} des joueurs du Real sur un match enregistré ; absentes du fichier, relues sur Sofascore (gratuit) et gardées."""
    fichier = Path(dossier) / "sofascore.json"
    if not fichier.exists():
        return {}
    d = json.loads(fichier.read_text(encoding="utf-8"))
    cote = "home" if d["event"]["homeTeam"]["id"] == SOFA_EQUIPE else "away"
    lire = lambda compos: {int(p["shirtNumber"]): c for p in compos[cote]["players"] if (c := course(p.get("statistics") or {}))}
    if not lire(d["lineups"]):
        compos = sofascore_gratuit(f"event/{d['event']['id']}/lineups")
        if compos and lire(compos):
            d["lineups"] = compos
            fichier.write_text(json.dumps(d), encoding="utf-8")
    return lire(d["lineups"])


def resume_sofascore(stats, compos):
    print("\n== Sofascore : stats d'équipe (domicile | extérieur), puis (1re mi-temps / 2e mi-temps)")
    per = {p["period"]: {i["name"]: i for g in p["groups"] for i in g["statisticsItems"]} for p in stats["statistics"]}
    for nom, i in per["ALL"].items():
        mt = " / ".join(f"{per[k][nom]['home']} | {per[k][nom]['away']}" for k in ("1ST", "2ND") if nom in per.get(k, {}))
        print(f"   {nom:<28} {i['home']} | {i['away']}" + (f"   ({mt})" if mt else ""))
    for cote in ("home", "away"):
        e = compos[cote]
        print(f"\n== Sofascore : {e.get('formation')} ({cote})")
        for p in e["players"]:
            s = p.get("statistics") or {}
            if s.get("minutesPlayed"):
                print(f"   {p['player']['name']:<24} {s['minutesPlayed']:>3}' note {s.get('rating') or '-'} | xG {s.get('expectedGoals', 0):.2f}"
                      f" | xA {s.get('expectedAssists', 0):.2f} | duels {s.get('duelWon', 0)}/{s.get('duelWon', 0) + s.get('duelLost', 0)}"
                      f" | ballons récupérés {s.get('ballRecovery', 0)} | pertes {s.get('possessionLostCtrl', 0)}"
                      f" | conduites progressives {s.get('progressiveBallCarriesCount', 0)} ({s.get('totalProgression', 0):.0f} m gagnés balle au pied)"
                      f" | valeur (Sofascore) passes {s.get('passValueNormalized', 0):+.2f}, dribbles {s.get('dribbleValueNormalized', 0):+.2f},"
                      f" défense {s.get('defensiveValueNormalized', 0):+.2f} | fautes subies {s.get('wasFouled', 0)}"
                      f" | aériens {s.get('aerialWon', 0)}/{s.get('aerialWon', 0) + s.get('aerialLost', 0)}"
                      + (f" | a couru {course(s)}" if course(s) else "")
                      + "".join(f" | {nom} {s[k]:g}" for k, nom in RARES.items() if s.get(k)))


RARES = {  # stats Sofascore affichées seulement quand elles ne sont pas nulles
    "bigChanceCreated": "grosses occasions créées", "bigChanceMissed": "grosses occasions manquées",
    "errorLeadToAShot": "erreurs menant à un tir", "errorLeadToAGoal": "erreurs menant à un but", "lastManTackle": "tacles du dernier défenseur",
    "clearanceOffLine": "sauvetages sur la ligne", "penaltyWon": "penaltys obtenus", "penaltyConceded": "penaltys concédés",
    "goalsPrevented": "buts évités", "hitWoodwork": "poteaux",
}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) > 1 and sys.argv[1] != "--date":
        ws_id, date = sys.argv[1], None
    else:
        joues = matchs_joues(bright_data(f"https://www.whoscored.com/Teams/{WS_EQUIPE}/Fixtures"))
        if len(sys.argv) > 2:  # --date : ce match-là, jamais le précédent si WhoScored n'est pas encore à jour
            joues = [m for m in joues if datetime.strptime(m[1], "%d-%m-%y").date().isoformat() == sys.argv[2]]
            if not joues:
                sys.exit(f"Le match du {sys.argv[2]} n'est pas encore terminé sur WhoScored : réessaie plus tard.")
        ws_id, j, dom, ext, score = joues[-1]
        date = datetime.strptime(j, "%d-%m-%y").date()
        print(f"Match : {dom} {score} {ext} ({date})")
    page = bright_data(f"https://www.whoscored.com/Matches/{ws_id}/Live")
    try:
        d = whoscored.lire(page)
    except ValueError:  # petits tours de Coupe (Real Ávila, 17 déc. 2026) : page sans matchCentreData
        if not date:
            raise
        d = None
    date = date or datetime.fromisoformat(d["startTime"]).date()
    if d:
        adversaire = d["away"]["name"] if d["home"]["teamId"] == WS_EQUIPE else d["home"]["name"]
    else:
        adversaire = ext if dom == "Real Madrid" else dom
    dossier = DOSSIER / f"{date}-{re.sub(r'[^a-z0-9]+', '-', sans_accents(adversaire).lower()).strip('-')}"
    dossier.mkdir(parents=True, exist_ok=True)
    if d:  # page sans matchCentreData jamais gardée : postes et bascules lisent tout whoscored.html comme un match complet
        (dossier / "whoscored.html").write_text(page, encoding="utf-8")
    print(f"Pages gardées dans {dossier}")
    if d:
        print("\n######## WhoScored")
        whoscored.afficher(d)
        reel = d["home"] if d["home"]["teamId"] == WS_EQUIPE else d["away"]
        noms_arabes([j["nom"] for j in whoscored.joueurs(reel)])
    else:
        print("\n! WhoScored ne couvre pas ce match en détail (pas de matchCentreData) : stats, notes et compos de Sofascore, "
              "pas de lecture du match en 6 étapes (ni phases, ni évaluation par poste). Dis-le dans le résumé.")
    partie_presse(date)
    tirs = compos = None
    f = partie_fotmob(dossier, date)  # avant Sofascore, dont les graphiques lisent fotmob.json (momentum, xG et xGOT par tir)
    try:
        tirs, compos = partie_sofascore(dossier, date)
    finally:  # même sans Sofascore : la lecture du match repose sur WhoScored et FotMob (Opta)
        if d:
            try:
                print("\n######## Lecture du match en 6 étapes (bascules.py ; indices chiffrés à interpréter avec le score et le contexte)")
                print("\n".join(bascules.analyser(d, tirs, f)))
            except Exception as err:  # un calcul raté ne doit pas faire échouer l'analyse
                print(f"! Lecture du match impossible ({err!r})")
            noms = {int(k): v for k, v in d["playerIdNameDictionary"].items()}
            f0 = reel["formations"][0]
            numeros = [(noms.get(p, "?"), n) for p, n in zip(f0["playerIds"], f0["jerseyNumbers"])]
        elif compos:
            real = compos["home" if compos["_real_domicile"] else "away"]["players"]
            noms_arabes([p["player"]["name"] for p in real if (p.get("statistics") or {}).get("minutesPlayed")])
            numeros = [(p["player"]["name"], p.get("shirtNumber") or p.get("jerseyNumber")) for p in real]
        else:
            sys.exit("Ni WhoScored ni Sofascore n'ont les données de ce match : pas d'analyse possible.")
        partie_photos(numeros, dossier, date)
    if postes.actualiser_reperes():
        print(f"\nRepères des notes recalculés avec ce match : {postes.REPERES.name} à envoyer sur GitHub")


def noms_arabes(noms):
    print("\nNoms arabes des joueurs du Real (graphie à reprendre telle quelle, hashtags compris ; « ? » = graphie de beIN et Kooora) : "
          + "، ".join(f"{n} = {onze.JOUEURS_AR.get(plat(n).strip(), '?')}" for n in noms))


def presse(con, debut):
    """(conférences d'avant-match, articles d'après-match) de la base, hors mercato, les plus longs d'abord : les conférences des
    48 h avant le coup d'envoi, des deux entraîneurs ; tout ce qui est paru de 1 h 45 à 24 h après."""
    def lire(de, a, filtre):
        return con.execute("SELECT date, journal, auteur, titre_original, texte, lien FROM articles WHERE date >= ? AND date < ? "
                           f"AND section != 'mercato' AND {filtre} ORDER BY length(texte) DESC",
                           [(debut + timedelta(hours=h)).isoformat() for h in (de, a)]).fetchall()
    return lire(-48, 0, "mode = 'conference'"), lire(1.75, 24, "1")


def partie_presse(date):
    """Déclarations d'avant et d'après-match et chroniques, affichées avec les stats : laissée à Claude, la recherche dans la base
    n'a été faite dans aucune des 4 analyses automatiques du 2 au 13 déc. Jamais bloquant."""
    try:
        debut = next((datetime.fromisoformat(m["debut"]) for m in lire_matchs() if m["debut"][:10] == date.isoformat()), None)
        if not debut:
            print("\n! Presse du match : match absent de matchs.json, cherche dans la base (connaissance.py)")
            return
        restaurer_base(DB_PATH)
        con = sqlite3.connect(DB_PATH)
        avant, apres = presse(con, debut)
        con.close()
    except (OSError, ValueError, sqlite3.Error) as err:
        print(f"\n! Presse du match indisponible ({err!r})")
        return
    for titre, articles in (("Conférences d'avant-match : ce que les entraîneurs annonçaient, à comparer à ce qui s'est passé", avant),
                            ("Presse d'après-match : ce que l'entraîneur et les joueurs disent de leur match explique ou contredit "
                             "les chiffres, à confronter à la lecture du match, dans l'analyse comme dans les tweets joueurs", apres)):
        print(f"\n######## {titre} ({len(articles)} articles de la base)")
        for quand, journal, auteur, titre_original, texte, _ in articles:
            print(f"\n[{quand[:16]} UTC, {journal}{', ' + auteur if auteur else ''}] {titre_original}\n{texte}")


def partie_photos(numeros, dossier, date):
    """Galerie du club (photos des tweets joueurs) et numéros de maillot du Real pour reconnaître les joueurs : jamais bloquant."""
    try:
        galerie.nettoyer(DOSSIER, datetime.now().date())
        faits = galerie.telecharger(date.isoformat(), dossier)
    except Exception as err:  # site du club en panne ou page changée : tweets joueurs sans photo
        print(f"\n! Photos du club indisponibles ({err!r})")
        return
    if not faits:
        print("\n! Pas encore de chronique du club pour ce match : tweets joueurs sans photo")
        return
    rel = (dossier / "photos").relative_to(Path(__file__).parent).as_posix()
    print(f"\n######## Photos du match (galerie du club) : {len(faits)} dans {rel} (NN.jpg), planches planche-N.jpg ; numéros du Real : "
          + ", ".join(f"{nom} {n}" for nom, n in numeros))
    # joueurs mis en avant par le club (nom de ses photos) : ce sont eux qui ont leur tweet, avec la photo du club
    mots = {nom: {m.upper() for m in sans_accents(nom).replace("-", " ").split() if len(m) >= 3} | ALIAS.get(nom, set())
            for nom, _ in numeros if nom != "?"}
    try:
        club = galerie.mis_en_avant(galerie.etiquette([i for _, i in faits]), mots)
    except Exception as err:  # articles du club illisibles : sélection de postes.py
        print(f"! Joueurs mis en avant par le club : lecture impossible ({err!r})")
        return
    if club:
        print("Joueurs mis en avant par le club (leur tweet, avec cette photo) :")
        for j, ids in club.items():
            fichiers = [f"{rel}/club-{i.split('_')[-1]}.jpg" for i in ids if galerie.enregistrer(i, dossier / "photos" / f"club-{i.split('_')[-1]}.jpg")]
            print(f"   {j} : " + ", ".join(fichiers))
    else:
        print("Aucun joueur mis en avant par le club pour l'instant : sélection de postes.py, photos reconnues au numéro")


def partie_fotmob(dossier, date):
    """Page FotMob du match (momentum, xG Opta par tir, stats par mi-temps), ou None : un complément, jamais bloquant."""
    try:
        adresse = fotmob.trouver(date)
        if not adresse:
            print("\n! FotMob : match introuvable à cette date (périodes = mi-temps, xG de Sofascore)")
            return None
        f = fotmob.lire(adresse)
        (dossier / "fotmob.json").write_text(json.dumps(f), encoding="utf-8")
        print(f"\nFotMob : {fotmob.SITE}{adresse}")
        return f
    except Exception as err:  # site en panne ou page changée : l'analyse continue sans FotMob
        print(f"\n! FotMob indisponible ({err!r}) : périodes = mi-temps, xG de Sofascore")
        return None


def partie_sofascore(dossier, date):
    """Stats, compos, carte des tirs et graphiques Sofascore ; renvoie (tirs, compos), (None, None) si Sofascore manque."""
    # même match côté Sofascore : celui du même jour parmi les derniers matchs du club
    try:  # sur GitHub Actions, Sofascore peut refuser les serveurs : l'analyse continue avec WhoScored seul
        evts = sofascore(f"team/{SOFA_EQUIPE}/events/last/0")["events"]
        evt = next((e for e in reversed(evts) if datetime.fromtimestamp(e["startTimestamp"]).date() == date), None)
        if not evt:
            print("\n! Sofascore : match introuvable à cette date")
            return None, None
        stats, compos = sofascore(f"event/{evt['id']}/statistics"), sofascore(f"event/{evt['id']}/lineups")
    except (subprocess.SubprocessError, OSError, AttributeError, ValueError, KeyError) as err:
        print(f"\n! Sofascore indisponible ({err!r}) : continue avec WhoScored seul")
        return None, None
    try:
        tirs = sofascore(f"event/{evt['id']}/shotmap")["shotmap"]
    except (subprocess.SubprocessError, OSError, ValueError, KeyError):
        tirs = []  # sans carte des tirs : pas de graphiques xG et tirs
    (dossier / "sofascore.json").write_text(json.dumps({"event": evt, "statistics": stats, "lineups": compos, "shotmap": tirs}), encoding="utf-8")
    print("\n######## Sofascore")
    resume_sofascore(stats, compos)
    compos["_real_domicile"] = evt["homeTeam"]["id"] == SOFA_EQUIPE
    import graphiques  # ici : Edge et la police Cairo ne servent que si Sofascore a répondu
    try:
        faits = graphiques.generer(dossier)
    except Exception as err:  # un graphique raté ne doit pas faire échouer l'analyse
        print(f"\n! Graphiques impossibles ({err!r}) : thread sans graphiques")
        return tirs, compos
    print("\n######## Graphiques du match (visuels des tweets : apres_match.choisir_visuels)")
    for nom, quoi in faits:
        print(f"   {(dossier / 'graphiques' / nom).relative_to(Path(__file__).parent).as_posix()} : {quoi}")
    return tirs, compos


if __name__ == "__main__" and sys.argv[1:] == ["--quota"]:  # compteur mensuel Bright Data (workflow principal, alerte à 80 %)
    sys.stdout.reconfigure(encoding="utf-8")
    print(ligne_quota())
elif __name__ == "__main__":
    main()
