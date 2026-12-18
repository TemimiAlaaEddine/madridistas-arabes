"""Analyse d'après-match automatique (GitHub Actions, .github/workflows/apres_match.yml), déclenchée par le workflow principal
(mise_a_jour.yml, lancé toutes les 5 min par cron-job.org) dès qu'un match est à analyser ; la planification GitHub reste en secours.

Usage : python apres_match.py            (analyse le match fini, s'il y en a un)
        python apres_match.py --a-faire  (affiche le match à analyser, ou rien : le workflow n'installe Claude Code que si besoin)
Les matchs viennent de matchs.json (calendrier.py, revue du lundi). 5 h après le coup d'envoi, Claude Code lance /match en
mode automatique et écrit l'analyse et les tweets joueurs dans scripts/ ; ce script les dépose ensuite en brouillons dans
Typefully : l'analyse en un tweet long, programmée le lendemain du match à 8 h (heure de Madrid) si l'utilisateur ne l'a pas
publiée avant (choix du 2 déc.), puis un brouillon par joueur, sans date, relu et publié à la main (choix du 29 nov.). Les observations que
l'utilisateur a écrites dans le fil du match (observations.py) sont jointes à la consigne.
Heure pas encore fixée : on compte depuis 21 h UTC le jour du match. 3 essais par match, espacés de 30 min au moins (WhoScored met parfois du
temps à publier les stats), rattrapage pendant 2 jours. Suivi dans suivi_matchs.json (enregistré dans le dépôt).
Secrets GitHub : CLAUDE_CODE_OAUTH_TOKEN, TYPEFULLY_API_KEY, BRIGHTDATA_API_TOKEN.
"""
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import fanatique
from commun import ErreurClaude, appeler_json, detail
from calendrier import lire_matchs
from threads import CONFIG, LIMITE_LONG, heure_madrid, longueur, tags_a_la_fin, typefully_api, typefully_image

BASE = Path(__file__).parent
SUIVI = BASE / "suivi_matchs.json"
ATTENTE = timedelta(hours=5)  # après le coup d'envoi, prolongation comprise : conférences et premières chroniques parues (choix du 14 déc. ; 49 des 64 articles de la nuit, 0 à 2 h 30)
ESSAIS = 3
ESPACEMENT = timedelta(minutes=30)  # entre deux essais : le workflow principal peut relancer l'analyse toutes les 5 min
REDACTEUR = "opus"  # essai du 18 déc. (Ávila, même consigne) : 0,8 tournure traduite pour 1 000 caractères contre 2,1 avec Sonnet ; ~1,75 $ par match au lieu de ~1,05 $
OUTILS = ["Bash(python *)", "Read", "Grep", "Glob", "Edit(scripts/**)", "WebSearch", "WebFetch", "Skill"]  # sans Agent : un sous-agent relit tout le contexte, /match n'en a pas besoin
CONSIGNE = ("/match --date {date}\n\nMode automatique (GitHub Actions) : personne ne répond. Lance `python match.py --date {date}`. "
            "Un seul tweet long X en arabe, écrit comme un texte suivi (jamais une suite de tweets), construit selon les étapes 2 (lecture du match en 6 étapes : récit, périodes, bascules, phases, joueurs ; idées fortes qui relient le plan et les ajustements de l'entraîneur à ce que les joueurs en ont fait, prouvées par les périodes et les phases ; philosophie de l'utilisateur dans connaissance.md) et 3 de /match (une opinion défendue d'un bout à l'autre, sans limite de longueur ; rédaction arabe et relecture obligatoire avant d'enregistrer ; noms arabes de la ligne « Noms arabes » de match.py). Ne pose aucune question, ne modifie pas connaissance.md, saute l'étape 6 et ne "
            "dépose rien dans Typefully : écris seulement le fichier dans scripts/ (étape 4, contrôle des chiffres compris). Forme du fichier : le titre « # … » "
            "et une ligne de contexte, puis une ligne « --- », puis les parties du tweet (une ligne « 🔹 » et ses paragraphes courts, mise en page de l'étape 3) séparées par des lignes « --- » (sans numérotation ; ils seront réunis en un seul tweet long), "
            "puis les sections « ## » (accroches, hashtags, sources). Graphiques : match.py en liste quelques-uns (chemin et "
            "contenu) ; places-en 2 à 4 dans l'analyse, chacun sur sa propre ligne « [graphique: <chemin>] » à la fin de la partie "
            "dont il illustre le propos (un par partie ; tous seront joints au tweet long). "
            "Écris aussi les tweets joueurs (étape 4 de /match ; lis fanatique.md avant : le résultat décide des joueurs salués ou critiqués) dans "
            "scripts/<date>-joueurs-<adversaire>.md, même forme, posts longs de 500 à 1 000 caractères, avec la photo du joueur (ligne « [photo: <chemin>] », étape 4 de /match). "
            "Termine ta réponse par les lignes « JOUEURS: scripts/<nom>.md » puis « FICHIER: scripts/<nom>.md » (l'analyse).")
GRAPHIQUE = re.compile(r"^\[(?:graphique|photo):\s*([^\]]+?)\s*\]\s*$", re.M)  # photo : celle du joueur (tweets joueurs)


RELECTURE = """Tu es correcteur d'arabe dans un quotidien sportif. Relis le texte ci-dessous mot à mot et relève seulement les fautes
certaines : orthographe et hamza, accord en genre et en nombre, nombre et nom compté (« ثلاثة مدافعين », « المباريات الثلاث »),
duel et annexion, déclinaison visible, prépositions, tournure qui n'existe pas en arabe (calque du français ou de l'anglais).
Ne touche ni au style, ni aux idées, ni aux noms propres, ni aux chiffres : une phrase correcte reste telle quelle.
Réponds par un tableau JSON, [] s'il n'y a aucune faute : [{{"faute": "2 à 8 mots recopiés exactement du texte", "correction": "les mêmes mots corrigés"}}]

{texte}"""


def relire(texte):
    """Le texte arabe corrigé par des appels séparés à Claude : la séance qui écrit laisse passer ses propres fautes (constat du
    14 déc.). Trois passages : chacun oublie une ou deux fautes, rarement les mêmes (essais du 14 déc., Opus pas meilleur que
    Sonnet). Il ne renvoie que des corrections, appliquées ici : le reste du texte ne peut pas changer. Jamais bloquant."""
    for _ in range(3):
        try:
            corrections, _r = appeler_json(RELECTURE.format(texte=texte), CONFIG.get("modele_redaction", "sonnet"), "high")
        except (ErreurClaude, ValueError) as err:
            print(f"! relecture de l'arabe interrompue ({err})")
            return texte
        for c in corrections:
            faute, bon = (str(c.get(k) or "").strip() for k in ("faute", "correction")) if isinstance(c, dict) else ("", "")
            motif = rf"{re.escape(faute)}(?!\w)"  # début libre : « ب », « و », « ال » sont collés au mot
            # au moins deux mots (un mot seul pourrait être un morceau d'un autre) ; ni chiffre, ni mise en forme, ni effacement
            if (" " not in faute or not bon or faute == bon or re.search(r"[\n\[\]#]", faute + bon)
                    or re.findall(r"\d+", faute) != re.findall(r"\d+", bon) or not re.search(motif, texte)):
                print(f"  relecture, écartée : {faute} → {bon}")
                continue
            texte = re.sub(motif, lambda _m: bon, texte)
            print(f"  relecture : {faute} → {bon}")
    return texte


def cle(m):
    return f"{m['match']} | {m['debut'][:10]}"


def moment(m):
    """Quand lancer l'analyse (UTC) : coup d'envoi (21 h UTC si l'heure n'est pas fixée) + ATTENTE."""
    d = datetime.fromisoformat(m["debut"])
    return (d if m["heure_fixee"] else d.replace(hour=21, minute=0)) + ATTENTE


def date_madrid(m):
    d = datetime.fromisoformat(m["debut"])
    return (heure_madrid(d) if m["heure_fixee"] else d).date().isoformat()


def publication(m, maintenant):
    """Date de publication de l'analyse (ISO avec le décalage de Madrid) : le lendemain du match à 8 h, heure de Madrid ;
    None si cette heure est déjà passée (analyse rattrapée tard) : l'analyse reste alors un brouillon sans date."""
    lendemain = datetime.fromisoformat(date_madrid(m)) + timedelta(days=1)
    decalage = heure_madrid(lendemain.replace(hour=7)) - lendemain.replace(hour=7)  # +1 h ou +2 h (heure d'été) à 7 h UTC
    quand = lendemain.replace(hour=8, tzinfo=timezone(decalage))
    return quand.isoformat() if quand > maintenant else None


def a_analyser(matchs, suivi, utc):
    """Matchs finis depuis moins de 2 jours, pas encore analysés, moins de 3 essais, dernier essai il y a 30 min au moins."""
    def pret(s):
        return not s.get("fait") and s.get("essais", 0) < ESSAIS and (
            "dernier" not in s or utc - datetime.fromisoformat(s["dernier"]) >= ESPACEMENT)
    return [m for m in matchs if utc - timedelta(days=2) < moment(m) <= utc and pret(suivi.get(cle(m), {}))]


def tweets_du_fichier(texte):
    """[(tweet, [chemins des graphiques])] d'un fichier de scripts/ écrit selon CONSIGNE : entre le premier « --- » et la
    première section « ## » ; les lignes « [graphique: …] » sont retirées du texte du tweet."""
    blocs = fanatique.blocs(texte)
    images = [GRAPHIQUE.findall(b) for b in blocs]
    tweets = [GRAPHIQUE.sub("", b).strip() for b in blocs]
    if not 2 <= len(tweets) <= 30:
        raise ValueError(f"{len(tweets)} tweets lus dans le fichier")
    if longueur("\n\n".join(tweets)) > LIMITE_LONG:
        raise ValueError("texte trop long pour un tweet long")
    return list(zip(tweets, images))


def texte_publie(chemin):
    """Le tweet long de l'analyse tel que publié, sans les lignes « [graphique: …] »."""
    return tags_a_la_fin("\n\n".join(t for t, _ in tweets_du_fichier(chemin.read_text(encoding="utf-8"))))


OBSERVATIONS = ("\n\nFil du match, déjà lu (questions d'avant-match et observations de l'utilisateur ; règle « Fil du match » "
                "de l'étape 2 de /match) :\n{texte}")


def consigne(m, observations=None):
    """Consigne de /match pour ce match, avec les observations de l'utilisateur s'il en a donné (observations.py)."""
    return CONSIGNE.format(date=date_madrid(m)) + (OBSERVATIONS.format(texte=observations.strip()) if observations else "")


def lire_sortie(stdout):
    """(texte de la réponse, consommation) d'après la sortie JSON de `claude -p` ; texte brut et {} si elle est illisible.
    Consommation enregistrée dans suivi_matchs.json : l'analyse ne sauvegarde pas la base, la table appels_claude ne la voit pas."""
    try:
        j = json.loads(stdout)
    except ValueError:
        return stdout, {}
    u = j.get("usage") or {}
    return str(j.get("result") or ""), {
        "lus": sum(u.get(c, 0) for c in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")),
        "ecrits": u.get("output_tokens", 0), "tours": j.get("num_turns", 0), "minutes": round(j.get("duration_ms", 0) / 60000, 1),
        "cout_usd": round(j.get("total_cost_usd", 0), 2), "modeles": sorted(j.get("modelUsage") or {})}


def analyser(m, observations=None, conso=None):
    """Lien du brouillon Typefully de l'analyse (avec les observations de l'utilisateur s'il en a donné avant, sinon
    sans ; programmée le lendemain à 8 h de Madrid, voir publication), ou ValueError avec la raison de l'échec.
    conso : dict rempli avec la consommation de Claude, même en cas d'échec (les tokens sont dépensés)."""
    exe = shutil.which("claude")
    if not exe:
        raise ValueError("Claude Code introuvable")
    try:
        r = subprocess.run([exe, "-p", consigne(m, observations), "--model", REDACTEUR, "--output-format", "json", "--allowedTools", *OUTILS], cwd=BASE,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", timeout=1800)
    except subprocess.TimeoutExpired:
        raise ValueError("pas de réponse de Claude en 30 minutes")
    texte, c = lire_sortie(r.stdout)
    if conso is not None:
        conso.update(c)
    print(texte[-3000:], f"\n(Claude : {c})")
    fichier = re.search(r"FICHIER:\s*(scripts/[^\s`*]+\.md)", texte)
    if r.returncode != 0 or not fichier:
        raise ValueError((r.stderr or texte).strip()[-300:] or f"code {r.returncode}")
    chemin = BASE / fichier.group(1)
    chemin.write_text(relire(chemin.read_text(encoding="utf-8")), encoding="utf-8")  # relu : le fichier gardé est le texte publié
    post = joindre({"text": texte_publie(chemin)},  # un seul tweet long, une partie par bloc du fichier
                   [c for _, images in tweets_du_fichier(chemin.read_text(encoding="utf-8")) for c in images][:CONFIG.get("max_images_tweet", 4)])
    corps = {"draft_title": f"تحليل {m['match']} ({date_madrid(m)})", "platforms": {"x": {"enabled": True, "posts": [post]}}}
    quand = publication(m, datetime.now(timezone.utc))
    if quand:  # programmé : relu et modifiable jusque-là ; publié à la main avant, il ne repart pas une deuxième fois
        corps["publish_at"] = quand
    d = typefully_api("drafts", corps)
    lien = f"https://typefully.com/?d={d['id']}&a={CONFIG['typefully_social_set']}"
    return lien + deposer_joueurs(m, texte)


def joindre(post, chemins):
    """Le post avec les images (graphiques, photo du joueur) envoyées à Typefully ; une image refusée ou pas prête à temps
    est passée, le tweet part sans elle."""
    ids = []
    for c in chemins:
        try:
            ids.append(typefully_image(Path(c).name, (BASE / c).read_bytes()))
        except (OSError, KeyError, ValueError) as err:
            print(f"! image {c} non jointe : {err}")
    if any(ids):
        post["media_ids"] = [x for x in ids if x]
    return post


def deposer_joueurs(m, sortie):
    """Un brouillon Typefully par tweet joueur (sans numérotation ni date) ; jamais bloquant : l'analyse est déjà déposée."""
    f = re.search(r"JOUEURS:\s*(scripts/[^\s`*]+\.md)", sortie)
    if not f:
        return " ; tweets joueurs : fichier absent"
    try:
        chemin = BASE / f.group(1)
        chemin.write_text(relire(chemin.read_text(encoding="utf-8")), encoding="utf-8")  # relu : le fichier gardé est le texte publié
        tweets = tweets_du_fichier(chemin.read_text(encoding="utf-8"))
        ref = reference_chiffres(m, [t for t, _ in tweets])
        for i, (t, images) in enumerate(tweets, 1):
            post = joindre({"text": t}, images)
            # module fanatique (fanatique.md) : un chiffre absent des données lues est signalé dans le titre, rien n'est bloqué
            manque = fanatique.a_verifier(t, ref) if ref else []
            alerte = f"⛔ chiffres à vérifier : {', '.join(manque)} | " if manque else ""
            typefully_api("drafts", {"draft_title": f"{alerte}أداء {i}/{len(tweets)} - {m['match']} ({date_madrid(m)})",
                                     "platforms": {"x": {"enabled": True, "posts": [post]}}})
        return f" ; {len(tweets)} tweets joueurs en brouillon"
    except (OSError, ValueError, KeyError) as err:
        return f" ; tweets joueurs non déposés ({err})"


def reference_chiffres(m, tweets):
    """Nombres des données du match (fanatique.reference), ou set() si le dossier manque ou si le calcul échoue (contrôle
    sauté, jamais bloquant)."""
    dossiers = sorted((BASE / "matchs").glob(f"{date_madrid(m)}-*"))
    if not dossiers:
        print("! contrôle des chiffres sauté : dossier du match introuvable")
        return set()
    try:
        return fanatique.reference(dossiers[0], tweets)
    except (OSError, ValueError, subprocess.SubprocessError) as err:
        print(f"! contrôle des chiffres sauté ({err})")
        return set()


def notes_du_match(m):
    """Classement des notes Sofascore du Real ([[nom, note, minutes]], du meilleur au moins bon) d'après le sofascore.json que
    match.py a écrit pendant l'analyse (matchs/AAAA-MM-JJ-adversaire/), ou [] : il sert au joueur en vedette de la carte de
    la liste suivante (cartes.vedette), lu ici pour ne pas refaire de requête plus tard."""
    from cartes import notes_sofascore
    from match import DOSSIER, SOFA_EQUIPE
    for f in sorted(DOSSIER.glob(f"{date_madrid(m)}-*/sofascore.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            return notes_sofascore(d["lineups"], d["event"]["homeTeam"]["id"] == SOFA_EQUIPE)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return []


def observations_du_match(m, dernier_essai):
    """Notes du fil (observations.py). Fil illisible : nouvel essai plus tard, pour ne pas écrire sans elles ; au dernier
    essai, l'analyse part sans."""
    import observations
    try:
        return observations.lire(m)
    except (subprocess.SubprocessError, OSError, ValueError) as err:
        if not dernier_essai:
            raise ValueError(f"fil des observations illisible ({err})")
        print(f"! fil des observations illisible ({err}) : analyse sans elles")
        return ""


def charger():
    matchs = lire_matchs()
    suivi = json.loads(SUIVI.read_text(encoding="utf-8")) if SUIVI.exists() else {}
    return matchs, suivi


def passage(utc=None):
    utc = utc or datetime.now(timezone.utc).replace(tzinfo=None)
    matchs, suivi = charger()
    for m in a_analyser(matchs, suivi, utc)[:1]:  # un match par passage
        s = suivi.setdefault(cle(m), {"fait": False, "essais": 0})
        s["essais"] += 1
        s["dernier"] = utc.isoformat(timespec="minutes")
        conso = {}
        try:
            s["resultat"], s["fait"] = analyser(m, observations_du_match(m, s["essais"] >= ESSAIS), conso), True
        except (OSError, ValueError, KeyError) as err:
            s["resultat"] = f"! {err} {detail(err)}".strip()
        if conso:
            s["claude"] = conso
        notes = notes_du_match(m)
        if notes:
            s["notes"] = notes
        print(f"{m['match']} ({date_madrid(m)}, essai {s['essais']}) : {s['resultat']}")
        SUIVI.write_text(json.dumps(suivi, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if s["fait"]:
            import observations
            observations.fermer(m)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if sys.argv[1:] == ["--a-faire"]:
        matchs, suivi = charger()
        print(" ; ".join(m["match"] for m in a_analyser(matchs, suivi, datetime.now(timezone.utc).replace(tzinfo=None))[:1]))
    else:
        passage()
