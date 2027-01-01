"""Statistiques X par API, sans export manuel : métriques des posts envoyés, lues dans Buffer chaque lundi pour l'issue
« Revue des sources » (branché dans performance.py). Clé : BUFFER_API_KEY.

Buffer voit tous les posts du compte X, y compris ceux publiés par Typefully (dont l'API n'a pas de statistiques, vérifié le
26 déc. 2026). Si Buffer échoue, le bilan le dit. L'historique, ce sont les issues du lundi : rien n'est stocké en base.
"""
import re
import sqlite3
import sys
from datetime import timedelta
from statistics import median

import performance
import stats_x
import threads as t
from commun import DB_PATH, db, detail, est_nouvelle, maintenant, milliers, restaurer_base

STATUS = re.compile(r"/status/(\d+)")
JOURS = 28  # fenêtre lue : semaine écoulée, semaine d'avant, et classements sur 4 semaines


def _nombre(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _date(v):
    return stats_x.date_csv(str(v or ""))


REQUETE_BUFFER = """query($o: OrganizationId!, $c: ChannelId!, $apres: String) {
  posts(first: 100, after: $apres, input: {organizationId: $o, filter: {channelIds: [$c], status: [sent]}}) {
    edges { cursor node { id text externalLink dueAt metricsUpdatedAt metrics { type value } } }
    pageInfo { hasNextPage endCursor } } }"""


def posts_buffer(depuis, appel=None):
    """Posts envoyés depuis `depuis`, avec leurs métriques : [{id, texte, date, vues, interactions}]. Buffer les donne du plus
    récent au plus ancien : lecture arrêtée à la première page entièrement trop vieille (le quota de requêtes sert à publier)."""
    appel = appel or t.buffer_api
    sortie, apres = [], None
    while True:
        d = appel(REQUETE_BUFFER, {"o": t.CONFIG["buffer_organisation"], "c": t.CONFIG["buffer_canal"], "apres": apres})
        bloc = d.get("posts") or {}
        recents = False
        for e in bloc.get("edges") or []:
            n = e.get("node") or {}
            trouve = STATUS.search(n.get("externalLink") or "")
            date = _date(n.get("dueAt"))
            if date and date < depuis:
                continue
            recents = True
            if not trouve:
                continue
            metriques = {m.get("type"): _nombre(m.get("value")) for m in n.get("metrics") or []}
            sortie.append({"id": trouve[1], "texte": n.get("text") or "", "date": date,
                           "vues": metriques.get("impressions", 0),
                           "interactions": sum(metriques.get(k, 0) for k in ("reactions", "comments", "reposts", "clicks"))})
        page = bloc.get("pageInfo") or {}
        if not recents or not page.get("hasNextPage") or not page.get("endCursor"):
            return sortie
        apres = page["endCursor"]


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
        p["tranche"] = performance.tranche(p["date"]) if p["date"] else "heure inconnue"
    return ps


def sources_a_type_egal(ps):
    """Tableau « source | posts | écart de vues » : chaque tweet d'article est comparé à la médiane de son type (une opinion est plus vue
    qu'une nouvelle : 44 contre 29 fin décembre), sinon une source paraît bonne parce qu'elle donne surtout des opinions. Relu par la régie."""
    types, sources = {}, {}
    for p in ps:
        if p["journal"] != "—":
            types.setdefault(p["type"], []).append(p["vues"])
    reperes = {genre: median(v) for genre, v in types.items() if len(v) >= performance.MIN_POSTS}
    for p in ps:
        if p["journal"] != "—" and reperes.get(p["type"]):
            sources.setdefault(p["journal"], []).append(p["vues"] / reperes[p["type"]])
    return ["| Source à type égal | Posts | Écart de vues |", "|---|---|---|"] + [
        f"| {nom} | {len(v)} | {(median(v) - 1) * 100:+.0f} % |" for nom, v in sorted(sources.items(), key=lambda s: -median(s[1]))
        if len(v) >= performance.MIN_POSTS]


def bilan(maintenant_utc=None, con=None, lire=None):
    """Section « Bilan X (API) » de l'issue du lundi : semaine contre semaine d'avant, classements sur 28 jours.
    Buffer en panne ou sans clé : signalé, l'issue du lundi part quand même."""
    fin = (maintenant_utc or maintenant()).replace(minute=0, second=0, microsecond=0)
    depuis = fin - timedelta(days=JOURS)
    lignes = ["", "## Bilan X (API, sans export manuel)", ""]
    if lire is None and not (t.reglage("buffer_api_key") and t.CONFIG.get("buffer_canal")):
        return "\n".join(lignes + ["⚠️ Buffer : clé absente de l'environnement du workflow, aucun bilan."])
    try:
        ps = (lire or posts_buffer)(depuis)
    except Exception as err:  # noqa: BLE001 - le bilan signale, il ne plante pas l'issue du lundi
        return "\n".join(lignes + [f"⚠️ Buffer : {err} {detail(err)} — aucun bilan cette semaine."])
    if not ps:
        return "\n".join(lignes + [f"Aucun post lu sur {JOURS} jours : rien à conclure cette semaine."])
    if con is None:
        restaurer_base(DB_PATH)
        con = db()
        con.row_factory = sqlite3.Row
    ps = [p for p in classer(ps, con) if p["type"] != "Réponse (lien de la source)"]
    semaine = [p for p in ps if p["date"] and p["date"] >= fin - timedelta(days=7)]
    avant = [p for p in ps if p["date"] and fin - timedelta(days=14) <= p["date"] < fin - timedelta(days=7)]

    lignes += [f"{len(ps)} posts lus dans Buffer (métriques rafraîchies une fois par jour). Vues : somme des posts. "
               "Interactions : clics compris.", "",
               *performance.semaine_contre_semaine(semaine, avant, *(sum(p["vues"] for p in lot) for lot in (semaine, avant))), ""]
    lignes += [f"Classements sur {JOURS} jours ({len(ps)} posts) :", ""]
    for cle, titre in (("type", "Type"), ("etiquette", "Étiquette"), ("section", "Section"),
                       ("journal", "Journal source"), ("tranche", "Heure de Madrid")):
        lignes += performance.classement(ps, cle, titre) + [""]
    lignes += sources_a_type_egal(ps) + [""]
    lignes.append("**Les 5 posts les plus vus (28 jours)**")
    for p in sorted(ps, key=lambda p: -p["vues"])[:5]:
        lignes.append(f"- {milliers(p['vues'])} vues, {milliers(p['interactions'])} interactions ({p['type']}) : "
                      f"[{p['texte'].split(chr(10))[0][:90]}](https://x.com/i/status/{p['id']})")
    lignes += ["", f"_Décisions sur 4 semaines, pas une ; pas de conclusion sous {performance.MIN_POSTS} posts par ligne. "
               "Fidélité aux sources et voix de supporter avant l'engagement._"]
    return "\n".join(lignes)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(bilan())
