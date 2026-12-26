"""Statistiques X par API, sans export manuel : Typefully (analytics du compte) et Buffer (métriques de ses posts),
lus chaque lundi dans l'issue « Revue des sources » (branché dans performance.py).

Zéro geste manuel : les clés sont déjà dans les secrets GitHub (TYPEFULLY_API_KEY, BUFFER_API_KEY).
Typefully voit tous les posts du compte X, y compris ceux publiés par Buffer ; Buffer sert de recoupement
et bouche les trous. Dédoublonnage par identifiant du post sur X, Typefully d'abord.
Si une source échoue, le bilan le dit et conclut seulement sur ce qu'il a. L'historique, ce sont les
issues du lundi : rien n'est stocké en base (elle est reconstruite depuis articles.sql).
"""
import re
import sqlite3
import sys
from datetime import timedelta
from statistics import median

import performance
import stats_x
import threads as t
from commun import DB_PATH, db, detail, est_nouvelle, maintenant, restaurer_base

STATUS = re.compile(r"/status/(\d+)")
JOURS = 28  # fenêtre lue : semaine écoulée, semaine d'avant, et classements sur 4 semaines


def _nombre(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _date(v):
    return stats_x.date_csv(str(v or ""))


def posts_typefully(depuis, jusqu, appel=None):
    """Posts X et métriques depuis l'analytics Typefully : [{id, texte, date, vues, interactions, abonnements}].
    La forme exacte de la réponse n'est pas dans l'OpenAPI public : lecture défensive des noms de champs connus."""
    appel = appel or t.typefully_api
    sortie, offset = [], 0
    while True:
        r = appel(f"analytics/x/posts?start_date={depuis:%Y-%m-%d}&end_date={jusqu:%Y-%m-%d}&limit=100&offset={offset}")
        lignes = r.get("results") or r.get("posts") or r.get("data") or []
        for p in lignes:
            if not isinstance(p, dict):
                continue
            m = p.get("metrics") or p.get("analytics") or p
            lien = p.get("url") or p.get("x_published_url") or p.get("permalink") or ""
            sid = str(p.get("x_post_id") or p.get("post_id") or p.get("id") or "")
            if not sid.isdigit():
                trouve = STATUS.search(lien)
                sid = trouve[1] if trouve else ""
            if not sid:
                continue
            interactions = sum(_nombre(m.get(k)) for k in
                               ("likes", "comments", "replies", "shares", "reposts", "quotes", "saves", "bookmarks",
                                "profile_clicks", "link_clicks"))
            sortie.append({"id": sid, "texte": p.get("text") or p.get("preview") or "",
                           "date": _date(p.get("published_at") or p.get("created_at") or p.get("date")),
                           "vues": _nombre(m.get("impressions") or m.get("views")),
                           "interactions": _nombre(m.get("engagements")) or interactions,
                           "abonnements": _nombre(m.get("follows") or m.get("new_follows")), "source": "Typefully"})
        offset += len(lignes)
        if len(lignes) < 100 or offset >= (r.get("count") or offset):
            return sortie


REQUETE_BUFFER = """query($o: OrganizationId!, $c: ChannelId!, $apres: String) {
  posts(first: 100, after: $apres, input: {organizationId: $o, filter: {channelIds: [$c], status: [sent]}}) {
    edges { cursor node { id text externalLink dueAt metricsUpdatedAt metrics { type value } } }
    pageInfo { hasNextPage endCursor } } }"""


def posts_buffer(depuis, appel=None):
    """Posts Buffer envoyés depuis `depuis`, avec métriques normalisées (clé personnelle, scope insightsRead)."""
    appel = appel or t.buffer_api
    sortie, apres = [], None
    while True:
        d = appel(REQUETE_BUFFER, {"o": t.CONFIG["buffer_organisation"], "c": t.CONFIG["buffer_canal"], "apres": apres})
        bloc = d.get("posts") or {}
        for e in bloc.get("edges") or []:
            n = e.get("node") or {}
            trouve = STATUS.search(n.get("externalLink") or "")
            date = _date(n.get("dueAt"))
            if not trouve or (date and date < depuis):
                continue
            metriques = {m.get("type"): _nombre(m.get("value")) for m in n.get("metrics") or []}
            sortie.append({"id": trouve[1], "texte": n.get("text") or "", "date": date,
                           "vues": metriques.get("impressions", 0),
                           "interactions": sum(metriques.get(k, 0) for k in
                                               ("reactions", "comments", "reposts", "shares", "saves", "clicks")),
                           "abonnements": metriques.get("follows", 0), "source": "Buffer"})
        page = bloc.get("pageInfo") or {}
        if not page.get("hasNextPage") or not page.get("endCursor"):
            return sortie
        apres = page["endCursor"]


def fusionner(typefully, buffer):
    """Un post par identifiant X : Typefully d'abord, Buffer bouche les trous. Retourne (posts, communs, ecarts)
    où ecarts = posts vus des deux côtés dont les vues diffèrent de plus de 20 % (recoupement)."""
    par_id = {p["id"]: p for p in typefully}
    communs = ecarts = 0
    for p in buffer:
        autre = par_id.get(p["id"])
        if autre is None:
            par_id[p["id"]] = p
        else:
            communs += 1
            if autre["vues"] and abs(autre["vues"] - p["vues"]) > 0.2 * autre["vues"]:
                ecarts += 1
    return list(par_id.values()), communs, ecarts


def classer(ps, con):
    """Relie chaque post à la base (liens_x -> brouillon -> article) et le classe, comme stats_x.posts."""
    par_status = {}
    for typefully, url, date in con.execute("SELECT typefully, url, date FROM liens_x"):
        m = STATUS.search(url or "")
        if m:
            par_status[m[1]] = (typefully, date)
    articles = {str(r["typefully"]): r for r in con.execute(
        "SELECT t.typefully, a.section, a.mode, a.journal FROM posts t JOIN articles a ON a.id = t.article_id"
        " WHERE t.typefully IS NOT NULL")}
    autres = {}
    for table, colonne, nom in (("resumes", "typefully", "Résumé du jour"), ("unes", "x", "Une de journal")):
        if con.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (table,)).fetchone():
            autres.update({str(r[0]): nom for r in con.execute(f"SELECT {colonne} FROM {table} WHERE {colonne} IS NOT NULL")})
    for p in ps:
        typefully, publie = par_status.get(p["id"], (None, None))
        if publie:
            p["date"] = _date(publie) or p["date"]
        a = articles.get(str(typefully))
        if "🔗" in p["texte"] and "المصدر" in p["texte"]:
            p["type"] = "Réponse (lien de la source)"
        elif a:
            p["type"] = "Nouvelle" if est_nouvelle(a) else "Opinion"
        elif str(typefully) in autres:
            p["type"] = autres[str(typefully)]
        elif p["texte"].startswith("⭐"):
            p["type"] = "Tweet joueur"
        else:
            p["type"] = "Autre (manuel, /match, /script)"
        p["etiquette"] = stats_x.etiquette(p["texte"])
        p["section"] = a["section"] if a else "—"
        p["journal"] = a["journal"] if a else "—"
        p["tranche"] = performance.tranche(p["date"]) if p["date"] and publie else "heure inconnue"
    return ps


def bilan(maintenant_utc=None, con=None, lire_typefully=None, lire_buffer=None):
    """Section « Bilan X (API) » de l'issue du lundi : semaine contre semaine d'avant, classements sur 28 jours,
    recoupement des deux sources, données manquantes signalées. Ne lève jamais : une source en panne est dite."""
    fin = (maintenant_utc or maintenant()).replace(minute=0, second=0, microsecond=0)
    depuis = fin - timedelta(days=JOURS)
    lignes = ["", "## Bilan X (API, sans export manuel)", ""]
    sources, erreurs = {}, []
    if lire_typefully is None and not (t.reglage("typefully_api_key") and t.CONFIG.get("typefully_social_set")):
        erreurs.append("Typefully : clé absente de l'environnement du workflow")
    else:
        try:
            sources["Typefully"] = (lire_typefully or posts_typefully)(depuis, fin)
        except Exception as err:  # noqa: BLE001 - le bilan signale, il ne plante pas l'issue du lundi
            erreurs.append(f"Typefully : {err} {detail(err)}")
    if lire_buffer is None and not (t.reglage("buffer_api_key") and t.CONFIG.get("buffer_canal")):
        erreurs.append("Buffer : clé absente de l'environnement du workflow")
    else:
        try:
            sources["Buffer"] = (lire_buffer or posts_buffer)(depuis)
        except Exception as err:  # noqa: BLE001
            erreurs.append(f"Buffer : {err} {detail(err)}")
    for e in erreurs:
        lignes.append(f"⚠️ {e} — bilan partiel, ne pas conclure sur la source manquante.")
    if erreurs:
        lignes.append("")
    ps, communs, ecarts = fusionner(sources.get("Typefully", []), sources.get("Buffer", []))
    if not ps:
        return "\n".join(lignes + ["Aucun post lu par les API sur 28 jours : rien à conclure cette semaine."])
    if con is None:
        restaurer_base(DB_PATH)
        con = db()
        con.row_factory = sqlite3.Row
    ps = [p for p in classer(ps, con) if p["type"] != "Réponse (lien de la source)"]
    semaine = [p for p in ps if p["date"] and p["date"] >= fin - timedelta(days=7)]
    avant = [p for p in ps if p["date"] and fin - timedelta(days=14) <= p["date"] < fin - timedelta(days=7)]

    def somme(lot, cle):
        return sum(p[cle] for p in lot)

    lignes += [f"Sources lues : " + ", ".join(f"{nom} {len(lot)} posts" for nom, lot in sources.items()) +
               f" ; {communs} posts vus des deux côtés, {ecarts} avec un écart de vues de plus de 20 % "
               f"(métriques Buffer rafraîchies une fois par jour).", "",
               "| Indicateur | Semaine | Semaine d'avant | Évolution |", "|---|---|---|---|",
               f"| Publications | {len(semaine)} | {len(avant)} | {performance.evolution(len(avant), len(semaine))} |",
               f"| Vues | {somme(semaine, 'vues'):,.0f} | {somme(avant, 'vues'):,.0f} | "
               f"{performance.evolution(somme(avant, 'vues'), somme(semaine, 'vues'))} |".replace(",", " "),
               f"| Interactions | {somme(semaine, 'interactions'):,.0f} | {somme(avant, 'interactions'):,.0f} | "
               f"{performance.evolution(somme(avant, 'interactions'), somme(semaine, 'interactions'))} |".replace(",", " ")]
    if semaine:
        lignes += ["", f"Vues médianes par post (semaine) : {median(p['vues'] for p in semaine):g}. "
                   f"Interactions médianes : {median(p['interactions'] for p in semaine):g}.", ""]
    lignes += [f"Classements sur {JOURS} jours ({len(ps)} posts) :", ""]
    for cle, titre in (("type", "Type"), ("etiquette", "Étiquette"), ("section", "Section"),
                       ("journal", "Journal source"), ("tranche", "Heure de Madrid")):
        lignes += performance.classement(ps, cle, titre) + [""]
    lignes.append("**Les 5 posts les plus vus (28 jours)**")
    for p in sorted(ps, key=lambda p: -p["vues"])[:5]:
        lignes.append(f"- {p['vues']:g} vues, {p['interactions']:g} interactions ({p['type']}) : "
                      f"[{p['texte'].split(chr(10))[0][:90]}](https://x.com/i/status/{p['id']})")
    lignes += ["", f"_Décisions sur 4 semaines, pas une ; pas de conclusion sous {performance.MIN_POSTS} posts par ligne. "
               "Fidélité aux sources et voix de supporter avant l'engagement._"]
    return "\n".join(lignes)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(bilan())
