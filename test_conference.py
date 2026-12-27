"""Tests de conference.py (refonte du 6 déc. : signaux, sources lues ensemble, extraction par Claude, registre, fin au temps)
et de son effet sur le passage principal (threads.vers_typefully, generer_site.recaps_conference)."""
import json
import re
import sqlite3
import subprocess
import sys
import tempfile
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path

import calendrier
import commun
import conference as c
import generer_site
import threads as t

t.CONFIG["typefully_reserve"] = 0  # pas de lecture du quota Typefully dans les tests
t.CONFIG["buffer_categories"] = []  # jamais de vraie publication par Buffer dans les tests
sys.stdout.reconfigure(encoding="utf-8")

# titres de Marca et AS : la forme « Mourinho: "..." » est une déclaration
assert c.est_declaration('Mourinho: "Es más fácil jugar con el apoyo del Bernabéu"')
assert c.est_declaration("Mourinho responde a Santi Comesaña: “Tiene amnesia”")
assert not c.est_declaration("Mourinho y por qué Mbappé y Espí no pueden jugar más juntos")
assert not c.est_declaration('Carlos Espí: "Estaba agachado"')
assert c.est_declaration("“Es un grupo de amigos”", "Mourinho, en rueda de prensa tras el partido")  # forme d'AS
print("OK déclarations")

# --- pages factices : direct écrit d'AS, direct de conférence de Marca, listes ---
URL_AS = "https://as.com/futbol/rueda-de-prensa-de-mourinho-previa-arsenal-en-directo-f202612-d/"
URL_MARCA = "https://www.marca.com/futbol/real-madrid/2026/12/08/6b2-directo.html"
URL_MERCATO = "https://www.marca.com/futbol/real-madrid/2026/12/08/6b3-directo.html"


def ms(d):
    return int(d.replace(tzinfo=timezone.utc).timestamp() * 1000)


def page_as(entrees):
    """entrees : [(n, datetime, question, texte)] ; l'entrée épinglée apparaît deux fois, comme sur AS."""
    return "".join(f'<div id="{n:032x}" data-sort-time="{ms(d)}" class="ev-unit"><p class="ev-title">{q}</p><p>{x}</p>'
                   f'<div class="ev-foo">Comenta</div></div>\n' for n, d, q, x in entrees)


def page_marca(entrees, titre="Rueda de prensa de José Mourinho en directo, antes del Arsenal-Real Madrid", url=URL_MARCA):
    ld = {"@type": "LiveBlogPosting", "liveBlogUpdate": [
        {"url": f"{url}#link-{n}", "datePublished": d.isoformat() + "Z", "articleBody": x} for n, d, x in entrees]}
    return (f"<title>{titre}</title><script type=\"application/ld+json\">{json.dumps(ld)}</script>"
            + "".join(f'<div class="ue-c-streamlive-comment__body"><p>{x}</p></div>' for _, _, x in entrees))


T0 = datetime(2026, 12, 8, 18, 0)
R1 = "Siempre es difícil jugar en el Emirates, Arsenal es un equipo con una identidad muy clara y un entrenador excelente"
R2 = "Bellingham está bien, ha entrenado con normalidad y mañana estará disponible para jugar si el equipo lo necesita"

# lecteurs : AS (épinglée deux fois, question à part), Marca (JSON-LD + HTML), titre d'un direct de Marca
_as = page_as([(1, T0, "", "Buenas tardes desde el Emirates"), (2, T0 + timedelta(minutes=5), "¿Cómo ve al Arsenal?", R1),
               (1, T0, "", "Buenas tardes desde el Emirates")])
assert [(e[0][-1], e[2]) for e in c.entrees_direct(_as)] == [("1", ""), ("2", "¿Cómo ve al Arsenal?")]
assert c.entrees_direct(_as)[1][3] == R1, "sans le pied « Comenta »"
_m = page_marca([(7, T0 + timedelta(minutes=4), f"El Arsenal: {R1}")])
assert c.entrees_marca(_m, URL_MARCA) == [(f"{URL_MARCA}#link-7", T0 + timedelta(minutes=4), "", f"El Arsenal: {R1}")]
assert c.page_de_conference(_m) and not c.page_de_conference("<title>Mercado de fichajes en directo</title>")
c.PAGES.clear()
assert c.morceaux_direct("AS", URL_AS, lambda u: _as)[1][2] == f"« ¿Cómo ve al Arsenal? »\n{R1}", "question avant la réponse"
assert c.paragraphes("u", "Titre\n\nUn párrafo bastante largo con una respuesta.\ncorto")[0][1] == "Un párrafo bastante largo con una respuesta."
print("OK lecteurs des directs")

# doublons entre sources : 80 % de la plus courte dans l'autre ; réponse très courte ignorée
REP = '"No me ha parecido penalti, pero el VAR tiene que explicar por qué no ha llamado al árbitro para que lo vea"'
assert c.deja_traduite('«No me ha parecido penalti, pero el VAR tiene que explicar por qué no ha llamado al árbitro»', [c.cle_reponse(REP)])
assert not c.deja_traduite('"El equipo ha jugado una gran segunda parte con diez jugadores durante mucho tiempo"', [c.cle_reponse(REP)])
assert not c.deja_traduite('"Sí."', [c.cle_reponse('"Sí."')])
assert c.orateurs(["🎙️ مؤتمر كورتوا | a", "x", "🎙️ مؤتمر مورينيو | b"]) == ["كورتوا", "مورينيو"]
print("OK doublons")

# --- environnement : calendrier, état, horloge simulée, Claude factice ---
_tmp = tempfile.TemporaryDirectory()
vrais = (calendrier.FICHIER, calendrier.lire_direct, calendrier.direct_actif, c.ETAT, c.declarations, c.appeler_claude,
         c.tweet_de_fin, c.maintenant)
calendrier.FICHIER = Path(_tmp.name) / "matchs.json"
MATCHS = [{"debut": "2026-12-06T15:15:00", "match": "Athletic vs Real Madrid", "competition": "LaLiga", "heure_fixee": True},
          {"debut": "2026-12-09T20:00:00", "match": "Arsenal vs Real Madrid", "competition": "Champions League", "heure_fixee": True}]
calendrier.FICHIER.write_text(json.dumps(MATCHS), encoding="utf-8")
calendrier.lire_direct = lambda: {}
calendrier.direct_actif = lambda w="", inconnu=False: False
c.ETAT = Path(_tmp.name) / "conference.json"
c.declarations = lambda j, depuis: []
c.tweet_de_fin = lambda utc, noms=None, mot="نهاية": f"🎙️ {mot}"
APPELS = []


def claude(prompt, modele=None, effort=None):
    """Extraction : une réponse par morceau neuf qui contient « RESP: » ; traduction : un tweet qui reprend la réponse."""
    APPELS.append(prompt)
    if "objet JSON" in prompt:
        neufs = prompt.split("NOUVEAUX :", 1)[1]
        reps = [{"id": i, "orateur": "Mourinho", "question": "q", "reponse": rep.strip()}
                           for i, corps in re.findall(r"^\[([^\]]+)\] \(.*?, \d\d:\d\d\) (.*?)(?=^\[|\Z)", neufs, re.M | re.S)
                           for rep in corps.split("RESP:")[1:]]
        return json.dumps({"reponses": reps, "terminee": "FINALIZA" in neufs})
    return "🎙️ مؤتمر مورينيو | «" + prompt.rsplit("Réponse : ", 1)[1].strip()[:30] + "»"


c.appeler_claude = claude


def sauver_local(etat, message):
    c.ETAT.write_text(json.dumps(etat, ensure_ascii=False), encoding="utf-8")


class Horloge:
    def __init__(self, debut):
        self.t = debut

    def __call__(self):
        return self.t

    def dormir(self, s):
        self.t += timedelta(seconds=s)


def lecteur(pages, h):
    """pages : {url: fonction(instant) -> html}, ou exception levée ; lit à l'heure de l'horloge."""
    def lire(url, *a, **k):
        if url not in pages:
            raise urllib.error.HTTPError(url, 404, "absent", None, None)
        r = pages[url](h())
        if isinstance(r, Exception):
            raise r
        return r
    return lire


def listes(marca=(URL_MARCA,), as_=(URL_AS,)):
    return {c.LISTE_MARCA: lambda now: "".join(f'<a href="{u}">' for u in marca),
            c.LISTE_AS: lambda now: "".join(f'<a href="{u}">' for u in as_)}


try:
    # identifiant de la conférence : avant-match du prochain match, après-match d'un match commencé il y a moins de 6 h
    assert c.conference_du_jour(T0)[:2] == ("avant-2026-12-09-Arsenal vs Real Madrid", "avant")
    assert c.conference_du_jour(datetime(2026, 12, 6, 17, 30))[:2] == ("apres-2026-12-06-Athletic vs Real Madrid", "apres")
    print("OK identifiant de la conférence")

    # --- signaux du passage principal ---
    h = Horloge(T0)
    c.ETAT.write_text("[]", encoding="utf-8")
    vide = '<script></script>'
    pages = {**listes(), URL_MARCA: lambda now: page_marca([(1, T0 - timedelta(minutes=2), "Ya estamos en el Emirates")]),
             URL_AS: lambda now: page_as([])}
    assert c.signaux(T0, page=vide, lire=lecteur(pages, h)) == ["direct écrit de conférence (Marca) : entrée nouvelle"]
    # entrée déjà vue par une session : plus de signal ; direct de Marca qui n'est pas une conférence : jamais
    c.ETAT.write_text(json.dumps([{"conference": "x", "debut": "2026-12-08T17:50:00", "vus": [f"{URL_MARCA}#link-1"],
                                   "directs": [URL_AS], "fini": True}]), encoding="utf-8")
    assert c.signaux(T0, page=vide, lire=lecteur(pages, h)) == []
    # 16 déc. : entrée jamais vue mais plus vieille que la dernière session - 30 min : aucune session ne la lirait, pas de relance
    c.ETAT.write_text(json.dumps([{"conference": "x", "debut": (T0 - timedelta(minutes=20)).isoformat(), "vus": [], "fini": True}]),
                      encoding="utf-8")
    vieille = {**pages, URL_MARCA: lambda now: page_marca([(1, T0 - timedelta(minutes=60), "Ya estamos en el Emirates")])}
    assert c.signaux(T0, page=vide, lire=lecteur(vieille, h)) == [], "entrée d'avant la dernière session"
    assert c.signaux(T0, page=vide, lire=lecteur(pages, h)) == ["direct écrit de conférence (Marca) : entrée nouvelle"]
    c.ETAT.write_text(json.dumps([{"conference": "x", "debut": "2026-12-08T17:50:00", "vus": [f"{URL_MARCA}#link-1"],
                                   "directs": [URL_AS], "fini": True}]), encoding="utf-8")
    pages2 = {**listes(marca=(URL_MERCATO,)), URL_MERCATO: lambda now: page_marca([(5, T0, "Fichajes")], "Mercado en directo", URL_MERCATO),
              URL_AS: lambda now: page_as([])}
    assert c.signaux(T0, page=vide, lire=lecteur(pages2, h)) == []
    # direct d'AS refusé à la lecture simple : signal seulement s'il n'a jamais été suivi (pas de Bright Data ici)
    refus = urllib.error.HTTPError(URL_AS, 403, "Forbidden", None, None)
    pages3 = {**listes(marca=()), URL_AS: lambda now: refus}
    assert c.signaux(T0, page=vide, lire=lecteur(pages3, h)) == [], "déjà suivi par une session"
    c.ETAT.write_text("[]", encoding="utf-8")
    assert c.signaux(T0, page=vide, lire=lecteur(pages3, h)) == [f"direct écrit de conférence (AS) jamais suivi : {URL_AS}"]
    # vieux direct encore listé (entrée de plus de 3 h) : rien
    pages4 = {**listes(marca=()), URL_AS: lambda now: page_as([(1, T0 - timedelta(hours=20), "", "ayer")])}
    assert c.signaux(T0, page=vide, lire=lecteur(pages4, h)) == []
    # déclaration dans les flux pas encore vue
    c.declarations = lambda j, depuis: [(T0, 'Mourinho: "x"', "https://as.com/art1", "")] if j == "AS" else []
    assert c.signaux(T0, page=vide, lire=lecteur(listes((), ()), h)) == [], "avant le match : une citation n'annonce pas une conférence (23 déc.)"
    c.ETAT.write_text(json.dumps([{"conference": "apres-2026-12-06-Athletic vs Real Madrid", "debut": "2026-12-06T17:16:00", "fini": True}]), encoding="utf-8")
    assert c.signaux(datetime(2026, 12, 6, 19), page=vide, lire=lecteur(listes((), ()), h)) == ["déclaration de l'entraîneur dans les flux"]
    # en_direct : jusqu'à la fin de la session
    ident = c.conference_du_jour(T0)[0]
    c.ETAT.write_text(json.dumps([{"conference": ident, "debut": "2026-12-08T15:00:00", "fini": True, "vus": [],
                                   "reponses": [{"origine": "direct écrit (AS)", "publiee": "2026-12-08T15:10:00"}]}]), encoding="utf-8")
    assert not c.en_direct(T0), "session finie, dernière réponse il y a plus de 20 min"
    c.ETAT.write_text(json.dumps([{"conference": ident, "debut": "2026-12-08T15:00:00", "fini": False, "vus": [],
                                   "reponses": [{"origine": "direct écrit (AS)", "publiee": "2026-12-08T15:10:00"}]}]), encoding="utf-8")
    assert c.en_direct(T0), "tweet de fin pas encore parti : les opinions attendent"
    c.ETAT.write_text("[]", encoding="utf-8")
    c.declarations = lambda j, depuis: []
    # fin du match (2 h après le coup d'envoi sans direct.json) : seulement si la conférence n'a encore aucune session
    T_APRES = datetime(2026, 12, 6, 17, 20)
    assert c.signaux(T_APRES, page=vide, lire=lecteur(listes((), ()), h)) == ["fin du match"]
    c.ETAT.write_text(json.dumps([{"conference": "apres-2026-12-06-Athletic vs Real Madrid", "debut": "2026-12-06T17:16:00",
                                   "fini": True}]), encoding="utf-8")
    assert c.signaux(T_APRES, page=vide, lire=lecteur(listes((), ()), h)) == [], "relance seulement sur du nouveau"
    calendrier.lire_direct = lambda: {"2026-12-06T15:15:00": {"fini": False}}  # prolongation en cours : pas encore
    c.ETAT.write_text("[]", encoding="utf-8")
    assert c.signaux(T_APRES - timedelta(minutes=10), page=vide, lire=lecteur(listes((), ()), h)) == []
    calendrier.lire_direct = lambda: {}
    # calendrier du club : entraînement avec conférence dans moins de 1 h 30 (indice)
    # vrai format du club (7 déc.) : données dans le bloc JSON « ng-state », « dateTxt » avec des virgules
    CAL = ('<script id="ng-state" type="application/json">' + json.dumps({"1": {"b": [{
        "title": "Entrenamiento", "dateTime": "2026-12-08T19:00:00.000Z", "dateTxt": "Martes, 8 dic, 11:00 h", "eventLocation": "x",
        "tv": {"html": "<p>Rueda de prensa:&nbsp;sí, Mourinho y un jugador comparecerán a las 19:00 h</p>\n"}}]}}) + "</script>")
    assert c.signaux(T0, page=CAL, lire=lecteur(listes((), ()), h)) == ["entraînement avec conférence (calendrier du club)"]
    # 23 déc. : une session vide (message de Noël pris pour une conférence) ne bloque plus le calendrier ; une réponse, si
    for reponses, attendu in (([], ["entraînement avec conférence (calendrier du club)"]), ([{"origine": "article (AS)"}], [])):
        c.ETAT.write_text(json.dumps([{"conference": ident, "debut": "2026-12-07T21:21:00", "fini": True, "vus": [], "reponses": reponses}]), encoding="utf-8")
        assert c.signaux(T0, page=CAL, lire=lecteur(listes((), ()), h)) == attendu
    c.ETAT.write_text("[]", encoding="utf-8")
    assert c.signaux(T0, page="<html>structure changée</html>", lire=lecteur(listes((), ()), h)) == [], "page illisible : signalée, pas d'erreur"
    # a_lancer : rien tant qu'un direct tourne, ou si gh ne répond pas (un 2e direct republierait)
    vrai_signaux = c.signaux
    c.signaux = lambda utc=None, page=None, lire=None: ["x"]
    assert c.a_lancer(T0) == "auto"
    for etat_gh in (True, None):
        calendrier.direct_actif = lambda w="", inconnu=False, e=etat_gh: e
        assert c.a_lancer(T0) == ""
    calendrier.direct_actif = lambda w="", inconnu=False: False
    c.signaux = lambda utc=None, page=None, lire=None: []
    assert c.a_lancer(T0) == ""
    c.signaux = vrai_signaux
    print("OK signaux")

    # --- direct : même réponse chez Marca (parue d'abord) et AS, réponse suivante chez AS seule, puis fin au silence ---
    c.ETAT.write_text("[]", encoding="utf-8")
    APPELS.clear()
    h = Horloge(T0)

    def marca(now):
        e = [(1, T0 - timedelta(minutes=10), "Buenas tardes desde Londres")]
        if now >= T0 + timedelta(minutes=2):
            e.append((2, T0 + timedelta(minutes=1, seconds=40), f"El Emirates: RESP: {R1}"))
        return page_marca(e)

    def as_(now):
        e = [(1, T0 - timedelta(minutes=5), "", "Buenas tardes")]
        if now >= T0 + timedelta(minutes=3):
            e.append((2, T0 + timedelta(minutes=2, seconds=30), "¿El Arsenal?", f"RESP: «{R1}»"))
        if now >= T0 + timedelta(minutes=5):
            e.append((3, T0 + timedelta(minutes=4, seconds=50), "¿Bellingham?", f"RESP: {R2}"))
        return page_as(e)
    pages = {**listes(), URL_MARCA: marca, URL_AS: as_}
    s = c.suivre(publier=False, dormir=h.dormir, horloge=h, sauvegarder=sauver_local, lire=lecteur(pages, h),
                 texte_article=lambda u: "")
    assert [r["origine"] for r in s["reponses"]] == ["direct écrit (Marca)", "direct écrit (AS)"], s["reponses"]
    assert s["reponses"][0]["reponse"] == R1 and s["reponses"][1]["reponse"] == R2
    assert s["journal"] == "Marca" and s["fini"] and s["conference"] == "avant-2026-12-09-Arsenal vs Real Madrid"
    publiee = datetime.fromisoformat(s["reponses"][-1]["publiee"])
    assert timedelta(minutes=20) <= datetime.fromisoformat(s["fin"]) - publiee < timedelta(minutes=21), "fin au silence de 20 min"
    traductions = [p for p in APPELS if "objet JSON" not in p]
    assert len(traductions) == 2, "la version d'AS de R1 est écartée sans appel à Claude"
    assert c.lire_etat()[-1]["fini"] and len(c.lire_etat()[-1]["reponses"]) == 2, "registre sauvegardé"
    print("OK direct : Marca et AS lus ensemble, une seule publication par réponse")

    # fin annoncée : 5 min de silence au lieu de 20 ; une réponse parue après l'annonce (2e orateur) l'annule
    for suite, attendu, silence in ((None, [R1], 5), (R2, [R1, R2], 20)):
        c.ETAT.write_text("[]", encoding="utf-8")
        hf = Horloge(T0)
        fin_as = lambda now, suite=suite: page_as(
            [(1, T0, "¿El Arsenal?", f"RESP: {R1}")]
            + ([(2, T0 + timedelta(minutes=3), "¡FINALIZA LA RUEDA DE PRENSA!", "Se despide")] if now >= T0 + timedelta(minutes=3) else [])
            + ([(3, T0 + timedelta(minutes=6), "¿Bellingham?", f"RESP: {suite}")] if suite and now >= T0 + timedelta(minutes=6) else []))
        sf = c.suivre(publier=False, dormir=hf.dormir, horloge=hf, sauvegarder=sauver_local,
                      lire=lecteur({**listes(marca=()), URL_AS: fin_as}, hf), texte_article=lambda u: "")
        assert [r["reponse"] for r in sf["reponses"]] == attendu
        repere = T0 + timedelta(minutes=6 if suite else 3)
        assert timedelta(minutes=silence) <= datetime.fromisoformat(sf["fin"]) - repere < timedelta(minutes=silence + 1), sf["fin"]
    print("OK fin annoncée")

    # relance (2e session de la même conférence) : rien de republié, même si la réponse revient par un article
    h2 = Horloge(T0 + timedelta(minutes=40))
    c.declarations = lambda j, depuis: [(T0 + timedelta(minutes=30), 'Mourinho: "x"', "https://as.com/art", "")] if j == "AS" else []
    s2 = c.suivre(publier=False, dormir=h2.dormir, horloge=h2, sauvegarder=sauver_local, lire=lecteur(pages, h2),
                  texte_article=lambda u: f"Mourinho habló en rueda de prensa.\nRESP: {R2}")
    c.declarations = lambda j, depuis: []
    assert s2["reponses"] == [] and s2["fini"], s2
    assert datetime.fromisoformat(s2["fin"]) - (T0 + timedelta(minutes=40)) < timedelta(minutes=21), "relance : 20 min au plus"
    assert "https://as.com/art" in s2["vus"], "lien du flux noté vu : le passage principal ne relance pas dessus"
    print("OK relance sans doublon")

    # 16 déc. : une relance publie une réponse neuve (Marca après AS) mais ne reposte pas le tweet de fin
    assert any(s.get("tweet_fin") for s in c.lire_etat()), "la première session a noté son tweet de fin"
    h3 = Horloge(T0 + timedelta(minutes=70))
    tard = lambda now: page_as([(4, T0 + timedelta(minutes=71), "¿Otra?", "RESP: Una respuesta nueva que nadie había publicado antes hoy")])
    s3 = c.suivre(publier=False, dormir=h3.dormir, horloge=h3, sauvegarder=sauver_local,
                  lire=lecteur({**listes(marca=()), URL_AS: tard}, h3), texte_article=lambda u: "")
    assert s3["reponses"] and not s3.get("tweet_fin"), s3
    print("OK relance : tweet de fin une seule fois")

    # après le match : la conférence passe dans le direct du match de Marca (entrées après la fin) et l'article lié
    c.ETAT.write_text("[]", encoding="utf-8")
    TA = datetime(2026, 12, 6, 17, 15)  # fin du match : 15:15 + 2 h
    URL_MATCH = "https://www.marca.com/futbol/laliga-ea-sports/athletic-r-madrid/2026/12/06/01_0101-directo.html"
    ha = Horloge(TA)

    def direct_match(now):
        e = [(1, TA - timedelta(minutes=30), f"Durante el partido: RESP: {R2} (frase de antes del final)")]
        if now >= TA + timedelta(minutes=20):
            e.append((2, TA + timedelta(minutes=19), f"Mourinho en sala de prensa: RESP: {R1}"))
        return page_marca(e, "Athletic - Real Madrid en directo", URL_MATCH)
    pages_a = {c.LISTE_MARCA: lambda now: f'<a href="{URL_MATCH}">', c.LISTE_AS: lambda now: "", URL_MATCH: direct_match}
    sa = c.suivre(publier=False, dormir=ha.dormir, horloge=ha, sauvegarder=sauver_local, lire=lecteur(pages_a, ha),
                  texte_article=lambda u: "")
    assert [r["reponse"] for r in sa["reponses"]] == [R1] and sa["reponses"][0]["origine"] == "direct du match (Marca)"
    assert sa["phase"] == "apres"
    # 13 déc. : Marca complète la même entrée au fil de la conférence ; réponses ajoutées publiées, la 1re jamais republiée
    c.ETAT.write_text("[]", encoding="utf-8")
    hg = Horloge(TA)
    grandit = lambda now: page_marca([(2, TA + timedelta(minutes=19), f"Mourinho en sala de prensa: RESP: {R1}"
                                       + (f" RESP: {R2}" if now >= TA + timedelta(minutes=25) else ""))]
                                     if now >= TA + timedelta(minutes=20) else [], "Athletic - Real Madrid en directo", URL_MATCH)
    sg = c.suivre(publier=False, dormir=hg.dormir, horloge=hg, sauvegarder=sauver_local,
                  lire=lecteur({**pages_a, URL_MATCH: grandit}, hg), texte_article=lambda u: "")
    assert [r["reponse"] for r in sg["reponses"]] == [R1, R2], sg["reponses"]
    # direct lancé tard (à blanc à 21:13 le 6 déc., conférence de 17:30 absente du registre) : rien d'avant le lancement - 30 min
    c.ETAT.write_text("[]", encoding="utf-8")
    hl = Horloge(TA + timedelta(hours=3))
    sl = c.suivre(publier=False, dormir=hl.dormir, horloge=hl, sauvegarder=sauver_local, lire=lecteur(pages_a, hl),
                  texte_article=lambda u: "")
    assert sl["reponses"] == [], "conférence passée jamais republiée"
    print("OK après-match : direct du match de Marca")

    # attente sans réponse : fin après 90 min sans rien de neuf ; un direct qui avance sans réponse extraite donne l'alerte
    c.ETAT.write_text("[]", encoding="utf-8")
    hb = Horloge(T0)
    bavard = lambda now: page_as([(n, T0 + timedelta(minutes=n), "", f"Comentario {n}") for n in range(1, 8)
                                  if now >= T0 + timedelta(minutes=n)])
    sb = c.suivre(publier=False, dormir=hb.dormir, horloge=hb, sauvegarder=sauver_local,
                  lire=lecteur({**listes(marca=()), URL_AS: bavard}, hb), texte_article=lambda u: "")
    assert sb["reponses"] == [] and "ALERTE" in sb.get("alerte", "")
    assert timedelta(minutes=97) <= datetime.fromisoformat(sb["fin"]) - T0 < timedelta(minutes=99), "90 min après le dernier morceau"
    print("OK attente et alerte")

    # extraction en échec : retentée une fois (morceaux relus), puis notée ratée ; le direct continue
    c.ETAT.write_text("[]", encoding="utf-8")
    hc = Horloge(T0)
    rates = []
    c.appeler_claude = lambda p, *a: (rates.append(1), "pas du JSON")[1] if "objet JSON" in p else claude(p)
    sc = c.suivre(publier=False, dormir=hc.dormir, horloge=hc, sauvegarder=sauver_local,
                  lire=lecteur({**listes(marca=()), URL_AS: lambda now: page_as([(1, T0, "", f"RESP: {R1}")])}, hc),
                  texte_article=lambda u: "")
    assert len(rates) == 2 and sc.get("rates") and sc["reponses"] == []
    c.appeler_claude = claude
    print("OK extraction ratée retentée")

    # run annulé (SIGTERM, Ctrl+C) : session finie quand même
    c.ETAT.write_text("[]", encoding="utf-8")
    hd = Horloge(T0)

    def coupe(s):
        raise KeyboardInterrupt
    try:
        c.suivre(publier=False, dormir=coupe, horloge=hd, sauvegarder=sauver_local,
                 lire=lecteur(listes((), ()), hd), texte_article=lambda u: "")
        raise AssertionError("interruption avalée")
    except KeyboardInterrupt:
        pass
    assert c.lire_etat()[-1]["fini"]
    # run tué net (13 déc.) : session restée ouverte, finie par le direct suivant ; sinon nouvelles et récapitulatif bloqués
    c.ETAT.write_text(json.dumps([{"conference": "x", "debut": "2026-12-08T17:50:00", "fini": False, "reponses": [{"cle": "a"}]}]), encoding="utf-8")
    ht = Horloge(T0)
    c.suivre(publier=False, dormir=ht.dormir, horloge=ht, sauvegarder=sauver_local, lire=lecteur(listes((), ()), ht),
             texte_article=lambda u: "")
    assert c.lire_etat()[0]["fini"] and c.lire_etat()[0]["fin"] == "2026-12-08T18:00:00"
    print("OK session finie à l'annulation")

    # récapitulatif tiré du registre : au moins 4 réponses, sessions finies depuis moins de 6 h ; sinon la page du club
    def session(n, fini=True, conf="avant-2026-12-09-Arsenal vs Real Madrid"):
        return {"conference": conf, "phase": "avant", "debut": "2026-12-08T18:00:00", "fin": "2026-12-08T18:45:00", "fini": fini,
                "reponses": [{"cle": str(i), "orateur": "Mourinho", "question": f"q{i}", "reponse": f"r{i}", "tweet": "t",
                              "journal": "AS", "url": URL_AS, "parue": f"2026-12-08T18:{10 + i}:00",
                              "publiee": f"2026-12-08T18:{11 + i}:00"} for i in range(n)]}
    c.ETAT.write_text(json.dumps([session(4)]), encoding="utf-8")
    r = c.recap(datetime(2026, 12, 8, 19))
    assert len(r) == 1 and r[0]["lien"] == URL_AS + "#rueda-de-prensa" and c.RECAP.search(r[0]["lien"])
    assert "Mourinho — q0 : r0" in r[0]["texte_flux"] and r[0]["recap"] and r[0]["publie"] == "2026-12-08T18:14:00"
    assert c.recap(datetime(2026, 12, 9, 1)) == [], "plus de 6 h après la fin"
    c.ETAT.write_text(json.dumps([session(3)]), encoding="utf-8")
    assert c.recap(datetime(2026, 12, 8, 19)) == [], "moins de 4 réponses : le club"
    c.ETAT.write_text(json.dumps([session(2), session(2)]), encoding="utf-8")
    assert len(c.recap(datetime(2026, 12, 8, 19))) == 1, "réponses de toutes les sessions de la conférence"
    c.ETAT.write_text(json.dumps([session(4), session(0, fini=False)]), encoding="utf-8")
    assert c.recap(datetime(2026, 12, 8, 19)) == [], "un direct tourne encore"
    c.maintenant = lambda: datetime(2026, 12, 8, 18, 30)
    assert c.attendre_recap()
    print("OK récapitulatif du registre")

    # passage principal : page du club retenue pendant le direct, laissée au récapitulatif du direct ensuite
    vrai_gs = generer_site.maintenant
    with tempfile.TemporaryDirectory() as d:
        club = {"cle": "https://www.realmadrid.com/es-ES/noticias/futbol/primer-equipo/ruedas-de-prensa/x",
                "lien": "https://www.realmadrid.com/es-ES/noticias/futbol/primer-equipo/ruedas-de-prensa/x",
                "titre": "Rueda de prensa", "officiel": True, "publie": "2026-12-08T18:30:00"}
        generer_site.maintenant = lambda: datetime(2026, 12, 8, 18, 40)
        items = [dict(club)]
        assert generer_site.recaps_conference(items, Path(d) / "a.db") == [] and items == [], "attend la fin du direct"
        c.ETAT.write_text(json.dumps([session(4)]), encoding="utf-8")
        c.maintenant = lambda: datetime(2026, 12, 8, 19)
        generer_site.maintenant = lambda: datetime(2026, 12, 8, 19)
        items = [dict(club)]
        assert [x["lien"] for x in generer_site.recaps_conference(items, Path(d) / "a.db")] == [URL_AS + "#rueda-de-prensa"]
        assert items == [], "club laissé au récapitulatif du direct"
        c.ETAT.write_text(json.dumps([session(2)]), encoding="utf-8")
        items = [dict(club)]
        assert generer_site.recaps_conference(items, Path(d) / "b.db") == [] and len(items) == 1, "repli : le club"
    generer_site.maintenant = vrai_gs
    print("OK récapitulatif dans le passage principal")

    # passage principal : déclarations de conférence de Marca/AS jamais publiées séparément (décision 1) ; autres nouvelles
    # retenues 20 min après la dernière réponse (adversaire compris) ; après-match (télé, zone mixte) et récapitulatif partent
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE articles (id INTEGER PRIMARY KEY, section TEXT, mode TEXT, journal TEXT, lien TEXT, titre TEXT, image TEXT, galerie TEXT, titre_original TEXT, date TEXT)")
    t.connexion_posts(con)
    for i, mode, journal, lien, tw in (
            (1, "conference", "Marca", "m1", "🎙️ مؤتمر مورينيو | «x»"),
            (2, "info", "El País", "p1", "📰 خبر | الباييس | y"),
            (3, "conference", "AS", "a1", "💬 بعد المباراة | مورينيو: «z»"),
            (4, "conference", "Marca", "https://www.marca.com/futbol/arsenal/arteta", "🗣️ آرسنال | أرتيتا: «w»"),
            (5, "conference", "AS", URL_AS + "#rueda-de-prensa", "🎙️ مؤتمر مورينيو | المؤتمر كاملاً"),
            # 9 déc. : la même conférence racontée par un autre média (le Guardian, classé « info ») ; l'adversaire part
            (6, "info", "The Guardian", "g1", "🎙️ مؤتمر مورينيو | أبرز التصريحات: «v»"),
            (7, "conference", "Foot Mercato", "f1", "🎙️ مؤتمر أرتيتا | «u»")):
        con.execute("INSERT INTO articles VALUES (?, 'actus', ?, ?, ?, 't', NULL, NULL, NULL, NULL)", (i, mode, journal, lien))
        con.execute("INSERT INTO posts (article_id, tweet, statut, date) VALUES (?, ?, 'a_envoyer', '2026-12-08T18:00:00')", (i, tw))
    envois = []
    vrais_t = (t.typefully_api, t.reglage, t.images_thread, t.telecharger_image, t.typefully_image)
    t.images_thread, t.telecharger_image, t.typefully_image = (lambda a: ["u"]), (lambda u, i, lien="": ("a.jpg", b"")), (lambda n, b: "m")
    t.typefully_api = lambda chemin, corps=None: (envois.append(corps), {"id": 1})[1]
    t.reglage = lambda cle: "k"
    t.CONFIG["typefully_social_set"] = t.CONFIG.get("typefully_social_set") or 1
    try:
        _s = session(1, fini=False)
        c.maintenant = lambda: datetime(2026, 12, 8, 18, 20)  # réponse publiée à 18:11, tweet de fin pas parti : direct en cours
        _s["reponses"][0]["tweet"] = "🎙️ مؤتمر مورينيو | «r0»"
        c.ETAT.write_text(json.dumps([_s]), encoding="utf-8")
        t.vers_typefully(con, None)
        st = {r[0]: (r[1], r[2]) for r in con.execute("SELECT article_id, typefully, statut FROM posts")}
        assert st[1] == st[6] == ("sans", "bloqué : conférence : publiée par le direct"), (st[1], st[6])
        assert st[2][0] is None and st[4] == (None, "a_envoyer"), "nouvelle et adversaire retenus, jamais écartés"
        assert st[3][0] == "1" and st[5][0] == "1", "après-match (zone mixte) et récapitulatif partent"
        c.maintenant = lambda: datetime(2026, 12, 8, 18, 40)  # tweet de fin parti : session finie
        _s["fini"] = True
        c.ETAT.write_text(json.dumps([_s]), encoding="utf-8")
        t.vers_typefully(con, None)
        assert {r[0] for r in con.execute("SELECT article_id FROM posts WHERE typefully = '1'")} == {2, 3, 4, 5, 7}, "parties après"
    finally:
        (t.typefully_api, t.reglage, t.images_thread, t.telecharger_image, t.typefully_image) = vrais_t
    assert c.orateurs_couverts(datetime(2026, 12, 8, 20)) == {"مورينيو"}
    assert c.orateurs_couverts(datetime(2026, 12, 9, 7)) == set(), "plus de 12 h : une autre conférence"
    print("OK passage principal")
finally:
    (calendrier.FICHIER, calendrier.lire_direct, calendrier.direct_actif, c.ETAT, c.declarations, c.appeler_claude,
     c.tweet_de_fin, c.maintenant) = vrais

# commun.pousser : fichier d'état poussé même si un autre workflow a poussé entre-temps (pull --rebase), sinon False sans planter
with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    g = lambda cwd, *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=cwd, capture_output=True, check=True)  # noqa: E731
    g(d, "init", "-q", "--bare", "o.git")
    for nom in ("a", "b"):
        g(d, "clone", "-q", "o.git", nom)
        for k, v in (("user.name", "t"), ("user.email", "t@t")):
            g(d / nom, "config", k, v)
    (d / "a" / "autre.txt").write_text("x")
    g(d / "a", "add", "."), g(d / "a", "commit", "-qm", "autre"), g(d / "a", "push", "-q", "origin", "HEAD")
    vrai_base = commun.BASE
    try:
        commun.BASE = d / "b"
        (d / "b" / "direct.json").write_text("{}")
        g(d / "b", "commit", "-q", "--allow-empty", "-m", "base")
        assert commun.pousser(d / "b" / "direct.json", "Direct : fin", essais=2), "poussé après rebase"
        assert "Direct : fin" in g(d, "--git-dir", "o.git", "log", "--all", "--format=%s").stdout.decode()
        (d / "b" / "direct.json").write_text('{"x": 1}')
        subprocess.run(["git", "remote", "set-url", "origin", str(d / "absent.git")], cwd=d / "b", check=True)
        assert commun.pousser(d / "b" / "direct.json", "Direct : but", essais=2) is False, "dépôt injoignable : False"
    finally:
        commun.BASE = vrai_base
print("OK poussée des fichiers d'état")

# pages lues pendant le direct gardées une fois par contenu (artefact du workflow), pour rejouer les tests sur de vraies pages
with tempfile.TemporaryDirectory() as _arch:
    vrai_archive, c.ARCHIVE = c.ARCHIVE, Path(_arch) / "conference"
    try:
        _pages = {"u": "<p>a</p>"}
        lire = c.archiver(lambda url: _pages[url])
        assert lire("u") == "<p>a</p>" and lire("u") == "<p>a</p>"
        _pages["u"] = "<p>b</p>"
        lire("u")
        _fichiers = sorted(c.ARCHIVE.iterdir())
        assert len(_fichiers) == 2 and _fichiers[0].read_text(encoding="utf-8").startswith("<!-- u -->"), _fichiers
    finally:
        c.ARCHIVE = vrai_archive
print("OK pages archivées")

# photo des tweets (balisage réel du 8 déc., Arsenal), prise dans la page de la réponse : photo de l'orateur postée dans le
# direct, sinon image principale si sa légende le nomme ; jamais un autre orateur, ni avatar, ni vignette d'article lié
_unite = '<div id="%s" data-sort-time="1796749493000" class="ev-unit">%s</div>'
_page = ('<meta property="og:image" content="https://img.asmedia.epimg.net/resizer/v2/U346.jpg?auth=3&amp;width=1472">'
         + _unite % ("a" * 32, '<figure><img alt="Cucurella" src="https://asmedia.epimg.net/les/20261208/x/photo_720.jpeg"></figure>')
         + _unite % ("b" * 32, '<figure><a target="_blank" href="https://as.com/futbol/champions/lo-que-ha-hecho-mourinho-f202612-n/">'
                     '<img src="https://img.asmedia.epimg.net/resizer/v2/LXCK.jpg?auth=1" alt="Lo que ha hecho Mourinho"></a></figure>'
                     '<div class="ev-au"><figure class="ev-au-photo"><img class="ev-au-img" '
                     'src="https://img.asmedia.epimg.net/resizer/v2/VR4M.jpeg?auth=2" alt="Pablo Montaño"></figure></div>'))
_jour, _og = datetime(2026, 12, 8), ["https://img.asmedia.epimg.net/resizer/v2/U346.jpg?auth=3&width=1472"]
assert c.photos_page(_page, _jour, "Marc Cucurella") == ["https://asmedia.epimg.net/les/20261208/x/photo_720.jpeg"]
assert c.photos_page(_page, _jour, "José Mourinho") == [], "image principale sans légende : orateur inconnu"
assert c.photos_page(_page, _jour, "") == []
assert c.photos_page("", _jour, "José Mourinho") == []
# article (AS, 9 déc.) : image principale dont la légende d'agence nomme l'orateur ; un autre orateur n'en a pas
_article = ('<meta property="og:image" content="https://img.asmedia.epimg.net/resizer/v2/M7.jpg?auth=4">'
            '<img src="https://img.asmedia.epimg.net/resizer/v2/M7.jpg?auth=4" alt="Real Madrid coach Jose Mourinho reacts">')
assert c.photos_page(_article, _jour, "José Mourinho") == ["https://img.asmedia.epimg.net/resizer/v2/M7.jpg?auth=4"]
assert c.photos_page(_article, _jour, "Kylian Mbappé") == []
print("OK photos du direct")

# tweet de conférence (Cucurella, 8 déc.) : brouillon + remarque du modèle + 2e copie -> refusé (retenté puis raté) ; tweet propre gardé
_bon = "🎙️ مؤتمر كوكوريا | كيف حال الفريق؟\n\n«نريد الفوز في لندن، VAR أو لا.»\n\n#كوكوريا #ريال_مدريد"
_rep = {"orateur": "Cucurella", "question": "¿Cómo está el equipo?", "reponse": "Queremos ganar."}
for _sortie, _ok in ((_bon, True), (_bon + "\n\nWait — the hashtag must use the speaker's name exactly as given. Final output:\n\n" + _bon, False),
                     ("Voici le tweet :\n" + _bon, False), ("", False)):
    c.appeler_claude = lambda *a, s=_sortie: s
    try:
        assert c.traduire(_rep) == _bon and _ok
    except ValueError:
        assert not _ok, _sortie
c.appeler_claude = claude
print("OK forme du tweet de conférence")

# question sans « ¿? » (Vinicius, 13 déc.) : reste une question ; un thème reste un thème
for _q, _attendu in (("Cómo está Vinicius en el vestuario", "¿Cómo está Vinicius en el vestuario?"),
                     ("Por qué no jugó Thiago.", "¿Por qué no jugó Thiago?"), ("¿Y Mbappé?", "¿Y Mbappé?"),
                     ("Las palabras de Deco", "Thème : Las palabras de Deco"), ("Comodidad del equipo", "Thème : Comodidad del equipo")):
    assert c.en_question(_q) == _attendu, _q
# la ligne de contexte d'une plaisanterie passe les contrôles, et traduire transmet bien la question
_blague = _bon.replace("\n\n«", "\n\n(ردّ مازحًا)\n\n«")
_prompts = []
c.appeler_claude = lambda p, *a: _prompts.append(p) or _blague
assert c.traduire({**_rep, "question": "Cómo está el equipo"}) == _blague
assert "Question : ¿Cómo está el equipo?" in _prompts[0]
c.appeler_claude = claude
print("OK question sans point d'interrogation et contexte")
