"""Notes des joueurs après un match (14 déc.) : un type à part, rattaché au match et non à son heure d'arrivée (le « uno a uno » de
Marca est mis en ligne avant le coup d'envoi puis rempli). Les articles attendent le lendemain 6 h (Madrid) ; Claude relève les
notes sur 10, le code fait la moyenne des médias et écrit « 📊 تقييمات اللاعبين » : le tableau des notes en image (cartes.html_notes), sinon un joueur par ligne, du gardien à l'attaquant."""
import html
import json
import re
import sqlite3
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

import threads
from commun import CONFIG, ErreurClaude, appeler_claude, appeler_json, lire_page_secours, maintenant, plat
from onze import JOUEURS_AR

# médias qui notent sur 10 en accès libre ou avec le compte Marca ; AS (commentaires), La Galerna (mentions) et L'Équipe
# (réservé aux abonnés) ne donnent pas de chiffres lisibles
MEDIAS = ("Managing Madrid", "Marca", "Defensa Central", "Foot Mercato")
AVANT = timedelta(hours=3)  # un article de notes mis en ligne avant le coup d'envoi
ESSAIS = 5
ECART = 1.5  # écart entre médias à partir duquel un désaccord mérite une ligne

PROMPT = """Relève les notes sur 10 données aux joueurs du Real Madrid dans ces articles d'après-match.
- Seulement les joueurs du Real Madrid (ni l'adversaire, ni l'entraîneur), avec la note que l'article écrit en chiffres ; un joueur sans note chiffrée est omis. N'en déduis et n'en invente aucune.
- Marca donne deux notes par joueur : prends la « NOTA FINAL », jamais la « NOTA DEL PRIMER TIEMPO ». Le nom du joueur est la ligne courte qui précède ses commentaires.
- N'oublie aucun joueur noté. Écris son nom en arabe exactement comme dans cette liste : {noms}.

Réponds UNIQUEMENT avec le tableau JSON, un objet par article : [{{"id": 1, "notes": {{"كورتوا": 6.5}}}}]

{articles}"""


def retenu(it):
    return it["source"].split(" - ")[0] in MEDIAS


def connexion_notes(con):
    con.execute("CREATE TABLE IF NOT EXISTS attente_notes (lien TEXT PRIMARY KEY, date TEXT, item TEXT)")
    con.execute("CREATE TABLE IF NOT EXISTS notes_match (debut TEXT PRIMARY KEY, essais INTEGER, fini INTEGER)")
    con.execute("CREATE TABLE IF NOT EXISTS cartes_notes (article_id INTEGER PRIMARY KEY, donnees TEXT)")  # l'envoi peut se faire à un passage suivant


def mettre_en_attente(con, items):
    connexion_notes(con)
    now = maintenant()
    con.executemany("INSERT OR IGNORE INTO attente_notes VALUES (?,?,?)",
                    [(it["lien"], now.isoformat(timespec="seconds"), json.dumps(it, ensure_ascii=False, default=str)) for it in items])
    con.execute("DELETE FROM attente_notes WHERE date < ?", ((now - timedelta(days=3)).isoformat(timespec="seconds"),))
    con.commit()


def texte_page(page):
    """Tout le texte de la page, lignes courtes et légendes comprises : Marca écrit le joueur en légende de sa photo et la note
    dans un paragraphe de 13 caractères, que generer_site.Paragraphes écarte."""
    page = re.sub(r"(?is)<(script|style|nav|header|footer|aside|noscript|svg)\b.*?</\1>", " ", page)
    page = re.sub(r"(?i)</?(p|div|h\d|li|br|figcaption|figure|tr|td|section|article|ul)\b[^>]*>", "\n", page)
    lignes = (" ".join(l.split()) for l in html.unescape(re.sub(r"<[^>]+>", "", page)).split("\n"))
    return "\n".join(l for l in lignes if l)[:30000]


def valides(notes, texte):
    """Notes de joueurs connus, entre 0 et 10, dont le chiffre est bien écrit dans l'article."""
    sortie = {}
    for nom, n in (notes.items() if isinstance(notes, dict) else ()):
        if nom in JOUEURS_AR.values() and isinstance(n, (int, float)) and 0 <= n <= 10 \
                and re.search(rf"(?<![\d.,]){f'{n:g}'.replace('.', '[.,]')}(?![\d]|[.,]\d)", texte):
            sortie[nom] = n
    return sortie


def oublies(notes, texte):
    """Joueurs dont le nom est suivi d'une note dans le texte (« Cucurella: 7,5 », « Marc Cucurella (6) ») mais absents du
    relevé : oubliés par Claude trois fois sur trois pour Cucurella à l'essai du 14 déc."""
    lignes = re.findall(r"(?m)^\W*([^\d\n:(]{3,40}?)\s*[:(]\s*\d{1,2}(?:[.,]\d)?(?![\w'])", plat(re.sub("[—–]", ":", texte)))
    return [ar for latin, ar in JOUEURS_AR.items() if ar not in notes and any(latin.split()[-1] in l.split() for l in lignes)]


def relever(items, lire=lire_page_secours, strict=True):
    """{média: {joueur: note}} ; un média illisible ou sans note chiffrée est absent. strict : ValueError si un joueur noté est
    oublié (nouvel essai) ; ensuite seulement signalé, un adversaire homonyme (Díaz, Martínez) ne doit pas bloquer le post."""
    textes = []
    for it in items:
        try:
            textes.append((it["source"].split(" - ")[0], texte_page(lire(it["lien"], une_fois=True))))
        except (OSError, ValueError, subprocess.SubprocessError) as err:
            print(f"  ! notes des joueurs : page illisible ({err}) : {it['lien'][:70]}")
    if not textes:
        return {}
    reponse, _ = appeler_json(PROMPT.format(noms=" ; ".join(f"{latin.title()} = {ar}" for latin, ar in JOUEURS_AR.items()), articles="\n\n".join(
        f"[{i}] {media}\n{texte}" for i, (media, texte) in enumerate(textes, 1))),
        CONFIG.get("modele_redaction", "sonnet"), "low", appel=appeler_claude, nom="notes")
    sortie = {}
    for r in reponse:
        i = r.get("id") if isinstance(r, dict) else None
        if isinstance(i, int) and 1 <= i <= len(textes) and (notes := valides(r.get("notes"), textes[i - 1][1])):
            sortie[textes[i - 1][0]] = notes
            if manquants := oublies(notes, textes[i - 1][1]):
                message = f"joueurs oubliés chez {textes[i - 1][0]} : {', '.join(manquants)}"
                if strict:
                    raise ValueError(message)
                print(f"  ! notes des joueurs : {message}")
    return sortie


def arrondi(n):
    """Une décimale, 8,25 -> 8.3 (round donne 8.2), sans « .0 »."""
    return f"{int(n * 10 + 0.5) / 10:g}"


def tweet(match, tags, lignes_equipe, releve):
    """(texte complet, texte court qui accompagne le tableau, médias en arabe, lignes du tableau), ou None.
    Moyenne des médias, un joueur par ligne dans l'ordre de `lignes_equipe` (entete), une ligne vide entre gardien, défense,
    milieu et attaque (choix de l'utilisateur, 14 déc., à la place d'un classement). Un joueur noté par un seul média n'y est pas, sauf s'il n'y a qu'un média."""
    ar = {m: CONFIG.get("noms_ar", {}).get(m, m) for m in releve}
    par_joueur = {}
    for media, notes in releve.items():
        for nom, n in notes.items():
            par_joueur.setdefault(nom, {})[media] = n
    par_joueur = {j: n for j, n in par_joueur.items() if len(n) >= min(2, len(releve))}
    if len(par_joueur) < 8:  # relevé incomplet : pas les notes de l'équipe
        return None
    moyenne = {j: sum(n.values()) / len(n) for j, n in par_joueur.items()}
    if absents := par_joueur.keys() - {j for ligne in lignes_equipe for j in ligne}:
        raise ValueError(f"joueurs notés absents de la composition : {', '.join(absents)}")
    haute = arrondi(max(moyenne.values()))
    premiers = [j for ligne in lignes_equipe for j in ligne if j in moyenne and arrondi(moyenne[j]) == haute]
    tete = [f"📊 تقييمات اللاعبين | {match}", "",
            f"{' و'.join(premiers)} الأعلى تقييمًا في {'الصحافة' if len(releve) > 1 else next(iter(ar.values()))}"]
    tableau = [[(j, [f"{n[j]:g}" if j in n else None for n in releve.values()], arrondi(moyenne[j])) for j in ligne if j in moyenne]
               for ligne in lignes_equipe]
    liste = [x for ligne in tableau if ligne for x in ("", *(f"▪️ {j}: {moy}" for j, _, moy in ligne))]
    desaccord = []
    j = max(par_joueur, key=lambda j: (max(par_joueur[j].values()) - min(par_joueur[j].values()), moyenne[j]))
    haut, bas = max(par_joueur[j], key=par_joueur[j].get), min(par_joueur[j], key=par_joueur[j].get)
    if par_joueur[j][haut] - par_joueur[j][bas] >= ECART:
        desaccord = ["", f"أكبر خلاف حول {j}: {par_joueur[j][haut]:g} في {ar[haut]} و{par_joueur[j][bas]:g} في {ar[bas]}"]
    echelle = ["", f"{'المتوسط' if len(releve) > 1 else 'التقييم'} من 10: {'، '.join(ar.values())}"]
    return ("\n".join([*tete, *liste, *desaccord, *echelle, "", tags]), "\n".join([*tete, *desaccord, "", tags]),
            list(ar.values()), [ligne for ligne in tableau if ligne])


def entete(debut):
    """(« ريال مدريد 5-0 أوساسونا », hashtags, [gardiens, défenseurs, milieux, attaquants],
    (buts de l'adversaire, buts du Real)) du match fini, lus sur Sofascore.
    Poste tenu dans ce match (Valverde arrière droit), titulaires d'abord dans chaque ligne."""
    from calendrier import SOFA_EQUIPE, evenement, hashtags_match, nom_arabe
    from match import sofascore
    e = evenement(debut)
    if not e or e["status"].get("type") != "finished":
        raise ValueError("match introuvable ou pas fini sur Sofascore")
    dom, ext = nom_arabe(e["homeTeam"]), nom_arabe(e["awayTeam"])
    # joueurs : donnés dans l'ordre de la formation, remplaçants à la fin
    domicile = e["homeTeam"]["id"] == SOFA_EQUIPE
    joueurs = sofascore(f"event/{e['id']}/lineups")["home" if domicile else "away"]["players"]
    buts = (e["homeScore"]["current"], e["awayScore"]["current"])
    return f"{dom} {buts[0]}-{buts[1]} {ext}", hashtags_match(e, dom, ext), [
        [JOUEURS_AR[nom] for j in joueurs if j.get("position") == poste and (nom := plat(j["player"]["name"]).strip()) in JOUEURS_AR]
        for poste in "GDMF"], buts[::-1] if domicile else buts


def image(con, article_id, dossier):
    """(PNG du tableau, texte court) du post des notes, ou None : pas un post de notes, un seul média (rien à comparer) ou carte impossible."""
    connexion_notes(con)
    r = con.execute("SELECT donnees FROM cartes_notes WHERE article_id = ?", (article_id,)).fetchone()
    if not r:
        return None
    d = json.loads(r[0])
    try:
        import cartes
        png = cartes.rendre(cartes.html_notes(cartes.entete_match(datetime.fromisoformat(d["debut"])), d["score"], d["medias"], d["lignes"]),
                            Path(dossier) / f"notes-{article_id}.png")
    except Exception as err:  # noqa: BLE001 - FotMob ou Claude en échec : les notes partent en liste
        print(f"  ! tableau des notes impossible ({err}) : liste en texte")
        return None
    return (png, d["texte"]) if png else None


def publier(con, utc=None):
    """Un seul post par match, le lendemain entre 6 h et midi (Madrid) : Managing Madrid note 3 à 5 h après la fin."""
    from calendrier import dernier_coup_envoi
    utc = utc or maintenant()
    debut, madrid = dernier_coup_envoi(utc), threads.heure_madrid(utc)
    if not debut or not 6 <= madrid.hour < 12 or madrid.date() != threads.heure_madrid(debut).date() + timedelta(days=1):
        return 0
    connexion_notes(con)
    cle = debut.isoformat()
    essais, fini = con.execute("SELECT essais, fini FROM notes_match WHERE debut = ?", (cle,)).fetchone() or (0, 0)
    items = [json.loads(i) for (i,) in con.execute("SELECT item FROM attente_notes WHERE date >= ? ORDER BY date",
                                                   ((debut - AVANT).isoformat(timespec="seconds"),))]
    if fini or essais >= ESSAIS or not items:
        return 0
    con.execute("INSERT OR REPLACE INTO notes_match VALUES (?,?,0)", (cle, essais + 1))
    con.commit()
    try:
        releve = relever(items, strict=not essais)
        *titre, score = entete(cle) if releve else (None,)
        notes = tweet(*titre, releve) if releve else None
    except (ErreurClaude, OSError, ValueError, KeyError, sqlite3.Error, subprocess.SubprocessError) as err:
        print(f"  ! notes des joueurs ({err}) : essai {essais + 1}/{ESSAIS}")
        return 0
    if not notes:
        print(f"  ! notes des joueurs : relevé incomplet ({ {m: len(n) for m, n in releve.items()} }) : essai {essais + 1}/{ESSAIS}")
        return 0
    texte, court, medias, lignes = notes
    tete = next((it for it in items if it["source"].split(" - ")[0] in releve and it.get("image")), items[0])
    journal = tete["source"].split(" - ")[0]
    detail = "\n\n".join(f"{m}: " + "، ".join(f"{j} {n:g}" for j, n in notes.items()) for m, notes in releve.items())
    cur = con.execute(
        "INSERT OR IGNORE INTO articles (date, section, titre, chapeau, texte, auteur, auteur_ar, journal, pays, lien,"
        " titre_original, mode, personnes, via, rapporteur, sujet, citation, chiffres, titres_fb, image, galerie)"
        " VALUES (?,'tactique',?,'',?,'','',?,?,?,?,'resume','[]','','','','','[]','',?,'[]')",
        (utc.isoformat(timespec="seconds"), texte.split("\n")[0], detail, journal, tete.get("pays"), tete["lien"], tete["titre"],
         tete.get("image") or ""))
    if cur.rowcount:
        threads.connexion_posts(con)
        threads.enregistrer_post(con, cur.lastrowid, {"auteur_ar": "", "auteur": "", "journal": journal, "lien": tete["lien"]}, texte)
        if len(releve) > 1:
            con.execute("INSERT OR REPLACE INTO cartes_notes VALUES (?,?)", (cur.lastrowid, json.dumps(
                {"debut": cle, "score": score, "medias": medias, "lignes": lignes, "texte": court}, ensure_ascii=False)))
    con.execute("UPDATE notes_match SET fini = 1 WHERE debut = ?", (cle,))
    con.commit()
    print(f"  Notes des joueurs : {len(releve)} média(s), {', '.join(releve)}")
    return cur.rowcount
