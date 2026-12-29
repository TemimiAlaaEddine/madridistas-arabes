"""Audit de conformité du lundi, ajouté à l'issue « Revue des sources » : Claude relit un échantillon de 20 publications
de la semaine (tweets X et posts Facebook) face à leur article, et signale les écarts. Ne modifie et ne supprime rien.

    python audit.py
"""
import random
import sqlite3
import sys

import generer_site as g
import threads as t
from commun import CONFIG, DB_PATH, ErreurClaude, appeler_claude, quota_bright_ok, restaurer_base

NB_THREADS, NB_FACEBOOK = 15, 5

PROMPT = """Tu es le contrôleur de conformité de « المدريديستا علاء » (compte X en arabe) et de la Page Facebook « Peña Madridista de Montréal »
(français, anglais, espagnol). Les contenus sont générés et publiés automatiquement, sans relecture ; tu vérifies après coup
un échantillon de la semaine. Pour chaque publication : la plateforme, sa date, le texte publié, et l'ARTICLE D'ORIGINE dont il a été
rédigé (titre et texte du journal, souvent en espagnol, journal, auteur). Si l'article d'origine est illisible, tu reçois à la place le
RÉSUMÉ ARABE du site, plus court que la source : un détail absent du résumé n'est alors pas « inventé », écris « incertain ».

Vérifie chaque point :
1. Fidélité : chaque fait et chaque chiffre de la publication figure dans l'article d'origine. Aucune citation inventée ou modifiée.
2. Attribution : la source d'origine est nommée en ligne 1 (« étiquette | source | accroche » : journal, et auteur pour une opinion) ;
   une opinion est présentée comme celle de son auteur. Choix du propriétaire, jamais à signaler : pas de source pour une composition
   officielle (📋), la liste des convoqués (📝), une déclaration publique avant ou après un match (🗣️), une conférence de presse (🎙️),
   ni pour un score, des minutes, des remplacements, le calendrier, le classement ou les cartons ; une interview hors match (🎤) garde la source.
3. Rumeur : un transfert non confirmé est présenté comme tel (intérêt, contacts), jamais comme conclu. Juge d'après ce que disait
   l'article à la date de publication : ce que le journal rapporte comme bouclé, attribué à ce journal, n'est pas un écart.
4. Droit d'auteur : pas de reprise longue du texte d'origine ; citations courtes (moins de 25 mots chacune). Choix du propriétaire, jamais
   à signaler : la longueur des articles traduits (« 🗞️ مقال مترجم », « 🗞️ مقالات مترجمة »), qui reprennent tous les arguments de l'auteur.
5. Étiquette : « 🚨 عاجل » seulement pour une information solide qui fait bouger un dossier majeur du Real (avenir ou arrivée d'un joueur, entraîneur, saison, direction, tirage) : fait établi, ou offre, négociation ou accord révélé par un journaliste reconnu, nommé en ligne 1 ; jamais pour un intérêt, un simple contact, une rumeur ou une réaction ; « ✅ رسميًا » seulement pour une annonce du club ou d'une fédération.
6. Règles des plateformes : pas d'appel à aimer, partager ou s'abonner ; pas de texte identique à une autre publication de l'échantillon.
7. Personnes : rien de diffamatoire ni d'insultant (joueur, arbitre, journaliste, club), et une rumeur sur la vie privée
   présentée comme telle, attribuée à son média. La vie hors du terrain (« 📸 خارج الملعب ») est un choix du propriétaire : ne la signale pas en soi.
8. Facebook : pas de lien vers un média quand le post a une image (loi C-18 au Canada).

Règles :
- Une revue de presse (« 🗞️ مقالات مترجمة », une puce par auteur ou journal) fusionne plusieurs articles, tu n'en reçois qu'un : juge seulement ce
  qui vient de celui-là. Ce qui est attribué à un autre auteur ou journal est invérifiable ici, pas inventé : « incertain », gravité faible.
- Les images de presse jointes aux posts sont une décision assumée par le propriétaire : ne les signale pas.
- Si une règle de X ou de Meta a pu changer ou si tu n'es pas sûr, écris « incertain » et recommande l'option la plus prudente.
- Ne signale que les écarts. Réponds en français, en Markdown, sans titre de niveau 1 ni 2 : un tableau
  | Publication | Point | Gravité (faible, moyenne, élevée) | Écart constaté | Correction proposée |
  puis trois lignes de synthèse au plus, puis la ligne « **À décider** : coche les corrections que tu valides ; `/appliquer`
  les rappelle dans le résumé de fermeture (à faire à la main). » suivie d'une case par publication de gravité moyenne ou élevée,
  la plus grave d'abord, exactement sous cette forme (repère recopié de l'en-tête de la publication) :
  - [ ] Corriger la publication `X n° 8, article 1234` : la correction en une phrase (ou « retirer »)
  S'il n'y a aucun écart, écris seulement « Aucun écart sur cet échantillon. »

PUBLICATIONS
{publications}
"""


def echantillon(con, graine):
    """Publications de la semaine tirées au hasard (même tirage pour une même semaine) : (repère, plateforme, texte, article)."""
    hasard = random.Random(graine)
    t.connexion_posts(con)
    tweets = con.execute(f"SELECT article_id, tweet FROM posts WHERE {t.ENVOYES}"
                         " AND date >= strftime('%Y-%m-%dT%H:%M:%S', 'now', '-7 days')").fetchall()
    try:
        facebook = con.execute(f"SELECT article_id FROM page_facebook WHERE {t.PUBLIES_FB}"
                               " AND date >= strftime('%Y-%m-%dT%H:%M:%S', 'now', '-7 days')").fetchall()
    except sqlite3.OperationalError:  # table créée au premier post Facebook
        facebook = []
    choix = [("X", r[0], r[1]) for r in hasard.sample(tweets, min(NB_THREADS, len(tweets)))]
    for r in hasard.sample(facebook, min(NB_FACEBOOK, len(facebook))):
        a = con.execute("SELECT * FROM articles WHERE id = ?", (r[0],)).fetchone()
        if a:
            if a["image"]:  # même forme que vers_page : photo + titres + journal, sans lien ; sinon titres + carte du lien
                texte = f"[photo de l'article jointe, aucun lien]\n{t.titres_facebook(a)}\n\nSource : {t.source_facebook(a)}"
            else:
                texte = f"[sans image : titres en message, lien de la source en carte]\n{t.titres_facebook(a)}\n{a['lien']}"
            choix.append(("Facebook", r[0], texte))
    pubs = []
    bright = quota_bright_ok()
    for i, (plateforme, aid, texte) in enumerate(choix, 1):
        a = con.execute("SELECT * FROM articles WHERE id = ?", (aid,)).fetchone()
        if a:
            source = texte_source(a, bright)
            reference = f"ARTICLE D'ORIGINE :\n{source}" if source else f"RÉSUMÉ ARABE (article d'origine illisible) :\n{(a['texte'] or '')[:2500]}"
            pubs.append(f"[{plateforme} n° {i}, article {aid}] publié le {(a['date'] or '')[:10]}\nTEXTE PUBLIÉ :\n{texte}\n{a['journal']}, "
                        f"{a['auteur_ar'] or a['auteur'] or 'non signé'}, rubrique {a['section']}\nTITRE D'ORIGINE : {a['titre_original']}\n{reference}")
    return pubs


def texte_source(a, bright=True):
    """Article d'origine, lu comme à la rédaction (generer_site.texte_complet) : le tweet en est tiré, pas du résumé arabe du site
    (7 déc. : comparés au résumé, des détails de la source passaient pour inventés). Page refusée : relue par Bright Data si le
    quota du mois le permet (une vingtaine de lectures par semaine). "" si illisible."""
    it = {"lien": a["lien"], "type": {"info": "info", "conference": "conference"}.get(a["mode"], "opinion"), "texte_flux": ""}
    try:
        texte = g.texte_complet(it, une_fois=not bright)
    except Exception as err:  # noqa: BLE001 - une source illisible ne doit pas priver l'audit des autres
        print(f"  ! audit : source illisible ({err}) : {a['lien'][:70]}", file=sys.stderr)
        return ""
    return "" if it.get("illisible") else texte


def audit(con, graine):
    lignes = ["", "## Audit de conformité (échantillon de la semaine)", ""]
    pubs = echantillon(con, graine)
    if not pubs:
        return "\n".join(lignes + ["Aucune publication cette semaine."])
    try:
        avis = appeler_claude(PROMPT.format(publications="\n\n".join(pubs)), CONFIG.get("modele_redaction", "sonnet")).strip()
    except ErreurClaude as err:
        return "\n".join(lignes + [f"Audit indisponible ({err})."])
    return "\n".join(lignes + [f"{len(pubs)} publications tirées au hasard. Rien n'a été modifié.", "", avis])


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    restaurer_base(DB_PATH)
    base = sqlite3.connect(DB_PATH)
    base.row_factory = sqlite3.Row
    print(audit(base, t.maintenant().strftime("%G-%V")))  # graine : l'année et le numéro de semaine
    base.close()
