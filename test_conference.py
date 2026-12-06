"""Tests de conference.py (direct de conférence) et de son effet sur l'envoi des threads (threads.vers_typefully)."""
import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone

import conference as c
import generer_site
import threads as t
t.CONFIG["typefully_reserve"] = 0  # pas de lecture du quota Typefully dans les tests
t.CONFIG["buffer_categories"] = []  # jamais de vraie publication par Buffer dans les tests (vraie clé dans secrets.json)

sys.stdout.reconfigure(encoding="utf-8")

# titres de Marca et AS : la forme « Mourinho: "..." » est une déclaration
assert c.est_declaration('Mourinho: "Es más fácil jugar con el apoyo del Bernabéu"')
assert c.est_declaration("José Mourinho: “Después del 1-1 fue una avalancha”")
assert not c.est_declaration("Mourinho y por qué Mbappé y Espí no pueden jugar más juntos")
# titres de la conférence du 23 nov., manqués par la première version
assert c.est_declaration("Mourinho responde a Santi Comesaña: “Tiene amnesia”")
assert c.est_declaration('Mourinho y el calendario: "Es un conflicto, pero al final es el plin plin"')
assert not c.est_declaration("Mourinhista de corazón")
assert not c.est_declaration('Carlos Espí: "Estaba agachado"')
assert c.est_declaration("“Es un grupo de amigos”", "Mourinho, en rueda de prensa tras el partido")  # forme d'AS
assert not c.est_declaration("“El banquillo del Real Madrid nos ha matado”", "El técnico del Celta, tras la derrota")
print("OK déclarations")

# lancement : le premier journal à publier une déclaration fraîche ; rien si un direct a déjà eu lieu pour cette conférence
T0 = datetime(2026, 11, 23, 12, 0)
vrai = (c.declarations, c.lire_etat, c.deja_publies, c.tweet, generer_site.texte_complet, c.tweet_de_fin)
vrai_fin = c.tweet_de_fin
c.tweet_de_fin = lambda utc, noms=None, mot="نهاية": f"🎙️ {mot}"  # sans appel à Claude (nom arabe de l'adversaire)
vrai_trouver, vrai_lire_direct = c.trouver_direct_as, c.lire_direct
c.trouver_direct_as = lambda utc, vus: None  # pas de direct écrit d'AS : articles de Marca et d'AS
vrai_annoncee, vrai_recap = c.heure_annoncee_as, c.recap_marca
c.heure_annoncee_as = lambda utc: None  # pas d'heure annoncée par AS (testé plus bas) : jamais de lecture réseau
c.recap_marca = lambda utc, bright=True: []  # Marca n'a pas publié la conférence (testé plus bas)
vrai_directs = c.directs_match
c.directs_match = lambda utc: []  # pas de lecture réseau des directs du match (testé plus bas)
vrai_bloc = c.reponses_bloc_marca
c.reponses_bloc_marca = lambda utc: ([], False)  # Marca n'a pas publié la conférence d'un bloc (testé plus bas)
vrai_recente = c.conference_recente
c.conference_recente = lambda utc: False  # aucune conférence publiée depuis 30 h (testé plus bas)
import calendrier
vrai_actif = calendrier.direct_actif
calendrier.direct_actif = lambda w="", inconnu=False: False
import tempfile
from pathlib import Path
_tmp = tempfile.TemporaryDirectory()
vrai_fichier = calendrier.FICHIER
calendrier.FICHIER = Path(_tmp.name) / "matchs.json"
calendrier.FICHIER.write_text("[]", encoding="utf-8")
# calendrier du club : entraînement de 11 h (10 h UTC) suivi d'une conférence, comme le 23 nov.
CAL = ('"dateTime":"2026-11-23T10:00:00.000Z","dateTxt":null,"eventLocation":"Ciudad Real Madrid","tv":{"html":"\\u003Cp>Rueda de '
       'prensa:&nbsp;sí, Mourinho y un jugador, después del entrenamiento (en directo por Realmadrid TV).\\u003C\\u002Fp>\\n"},'
       '"dateTime":"2026-11-22T10:00:00.000Z","dateTxt":null,"eventLocation":"Ciudad Real Madrid","tv":{"html":"\\u003Cp>Rueda de prensa: no\\u003C\\u002Fp>"}')
assert calendrier.conferences(CAL, datetime(2026, 11, 20)) == [datetime(2026, 11, 23, 10)]
try:
    c.lire_etat = lambda: []
    c.declarations = lambda j, depuis: {"Marca": [(T0 - timedelta(minutes=3), "Mourinho: «a»", "m1", "")],
                                        "AS": [(T0 - timedelta(minutes=8), "Mourinho: «b»", "a1", "")]}[j]
    assert c.a_lancer(T0, page="") == "auto", "une déclaration : direct lancé, journal choisi à la première vraie déclaration"
    # avant-match : lancé jusqu'à 1 h 30 avant l'entraînement (la conférence peut le précéder : 27 nov.)
    assert c.a_lancer(datetime(2026, 11, 23, 8, 40), page=CAL) == "auto 2026-11-23T10:00:00"
    c.declarations = lambda j, depuis: []
    assert c.a_lancer(datetime(2026, 11, 23, 8, 20), page=CAL) == "", "plus de 1 h 30 avant : trop tôt"
    assert c.a_lancer(T0, page="") == ""
    # après-match programmé : lancé de 45 min avant la fin du match (coup d'envoi + 1 h 45) à 1 h 30 après, avec l'heure de fin
    c.declarations = lambda j, depuis: []
    calendrier.FICHIER.write_text(json.dumps([{"match": "Real Madrid vs PSV", "debut": "2026-11-24T20:00:00", "heure_fixee": True}]), encoding="utf-8")
    # après-match : lancé 2 h 30 après le coup d'envoi (choix de l'utilisateur, 24 nov.), ou 30 min après une prolongation
    vrai_direct = calendrier.lire_direct
    calendrier.lire_direct = lambda: {}  # pas de suivi du match : coup d'envoi + 2 h 30
    assert c.a_lancer(datetime(2026, 11, 24, 22, 25), page="") == "", "avant 2 h 30 : rien"
    assert c.a_lancer(datetime(2026, 11, 24, 22, 30), page="") == "auto 2026-11-24T22:30:00"
    assert c.a_lancer(datetime(2026, 11, 24, 23, 55), page="") == "auto 2026-11-24T22:30:00", "lancé en retard : encore utile"
    assert c.a_lancer(datetime(2026, 11, 25, 0, 0), page="") == ""
    calendrier.lire_direct = lambda: {"2026-11-24T20:00:00": {"cles": ["début"], "fini": False}}
    assert c.a_lancer(datetime(2026, 11, 24, 22, 40), page="") == "", "prolongation en cours : on attend la fin"
    calendrier.lire_direct = lambda: {"2026-11-24T20:00:00": {"cles": ["fin"], "fini": True, "fin_a": "2026-11-24T22:50:00"}}
    assert c.a_lancer(datetime(2026, 11, 24, 22, 49), page="") == "", "à la fin réelle seulement"
    assert c.a_lancer(datetime(2026, 11, 24, 23, 20), page="") == "auto 2026-11-24T22:50:00"
    # 6 déc. : conférence publiée 14 min 30 après la fin : lancé dès la fin réelle, plus 2 h 30 après le coup d'envoi
    calendrier.lire_direct = lambda: {"2026-11-24T20:00:00": {"cles": ["fin"], "fini": True, "fin_a": "2026-11-24T21:52:00"}}
    assert c.a_lancer(datetime(2026, 11, 24, 21, 51), page="") == "", "avant la fin : rien"
    assert c.a_lancer(datetime(2026, 11, 24, 21, 53), page="") == "auto 2026-11-24T21:52:00"
    c.lire_etat = lambda: [{"journal": "AS", "debut": "2026-11-24T09:41:00", "liens": [], "tweets": ["x"], "fini": True}]
    assert c.a_lancer(datetime(2026, 11, 24, 22, 40), page="") == "auto 2026-11-24T21:52:00", \
        "28 nov. : une session du matin qui a tweeté ne bloque pas l'après-match"
    c.lire_etat = lambda: []
    calendrier.lire_direct = vrai_direct
    assert c.apres_match(datetime(2026, 11, 24, 22, 30)), "heure de lancement : attente d'après-match (1 h 30)"
    # après-match sans heure fixée : seule une déclaration venue de la salle de presse lance le direct (l'interview Movistar
    # passe par le passage normal)
    calendrier.FICHIER.write_text(json.dumps([{"match": "Real Madrid vs PSV", "debut": "2026-11-23T10:00:00", "heure_fixee": False}]), encoding="utf-8")
    c.declarations = lambda j, depuis: [(T0, "Mourinho: «a»", "m1", "a Movistar")] if j == "Marca" else []
    vrai_salle = c.en_salle_de_presse
    c.en_salle_de_presse = lambda lien, resume: "Movistar" not in resume
    assert c.a_lancer(T0, page="") == "", "interview télé : pas de direct"
    c.declarations = lambda j, depuis: [(T0, "Mourinho: «a»", "m1", "en rueda de prensa")] if j == "Marca" else []
    assert c.a_lancer(T0, page="") == "auto"
    c.en_salle_de_presse = vrai_salle
    calendrier.FICHIER.write_text("[]", encoding="utf-8")
    c.declarations = lambda j, depuis: [(T0, "Mourinho: «a»", "m1", "")] if j == "Marca" else []
    c.lire_etat = lambda: [{"journal": "AS", "debut": (T0 - timedelta(hours=1)).isoformat(), "liens": [], "tweets": ["x"], "fini": True}]
    assert c.a_lancer(T0, page="") == "", "même conférence : pas de second direct"
    c.lire_etat = lambda: [{"journal": None, "debut": (T0 - timedelta(hours=1)).isoformat(), "liens": [], "tweets": [], "fini": True}]
    assert c.a_lancer(T0, page="") == "auto", "faux départ (aucun tweet) : il ne bloque pas le vrai direct (23 nov.)"
    c.lire_etat = lambda: [{"journal": None, "debut": (T0 - timedelta(hours=1)).isoformat(), "liens": [], "vus": ["m1"], "tweets": [], "fini": True}]
    assert c.a_lancer(T0, page="") == "", "article déjà vu, republié avec une date fraîche : pas de direct (23 nov.)"
    c.lire_etat = lambda: [{"journal": "AS", "debut": (T0 - timedelta(hours=5)).isoformat(), "liens": [], "tweets": ["x"], "fini": True}]
    assert c.a_lancer(T0, page="") == "", "conférence déjà tweetée aujourd'hui : plus de direct jusqu'à demain"
    c.lire_etat = lambda: [{"journal": None, "debut": (T0 - timedelta(hours=5)).isoformat(), "liens": [], "tweets": ["🎙️ x"], "herites": 1, "fini": True}]
    assert c.a_lancer(T0, page="") == "auto", "5 déc. : un tweet hérité du passage principal ne bloque ni la journée ni 6 h"
    c.lire_etat = lambda: [{"journal": "AS", "debut": (T0 - timedelta(hours=1)).isoformat(), "liens": [], "tweets": [], "fini": False}]
    assert c.a_lancer(T0, page="") == "auto", "run annulé (« fini: false », workflow arrêté) : ne bloque plus 6 h"
    calendrier.direct_actif = lambda w="", inconnu=False: inconnu  # gh illisible
    assert c.a_lancer(T0, page="") == "", "gh illisible, session pas finie : pas de 2e direct (il republierait les réponses)"
    calendrier.direct_actif = lambda w="", inconnu=False: False
    # match européen à l'extérieur (Arsenal, 9 déc.) : conférence au stade la veille, heure tirée du coup d'envoi (- 26 h)
    c.lire_etat, _decl = (lambda: []), c.declarations
    c.declarations = lambda j, depuis: []
    _ars = {"match": "Arsenal vs Real Madrid", "debut": "2026-12-09T20:00:00", "heure_fixee": True, "competition": "Champions League"}
    calendrier.FICHIER.write_text(json.dumps([_ars]), encoding="utf-8")
    assert c.a_lancer(datetime(2026, 12, 8, 16, 40), page="") == "auto 2026-12-08T18:00:00", "lancé 1 h 30 avant l'heure retenue"
    assert c.a_lancer(datetime(2026, 12, 8, 16, 20), page="") == "", "trop tôt"
    calendrier.FICHIER.write_text(json.dumps([dict(_ars, match="Real Madrid vs Arsenal")]), encoding="utf-8")
    assert c.a_lancer(datetime(2026, 12, 8, 16, 40), page="") == "", "à domicile : le calendrier du club (Valdebebas) suffit"
    calendrier.FICHIER.write_text("[]", encoding="utf-8")
    c.declarations = _decl
    c.lire_etat = lambda: [{"journal": "AS", "debut": (T0 - timedelta(hours=1)).isoformat(), "liens": [], "fini": True}]
    assert c.session_recente(T0)["journal"] == "AS" and not c.en_direct(T0)
    c.lire_etat = lambda: [{"journal": None, "debut": (T0 - timedelta(hours=1)).isoformat(), "liens": [], "fini": False}]
    assert not c.en_direct(T0), "attente de la conférence : pas encore en direct"
    c.lire_etat = lambda: [{"journal": "AS", "debut": (T0 - timedelta(hours=7)).isoformat(), "liens": [], "fini": True}]
    assert c.a_lancer(T0, page="") == "auto" and c.session_recente(T0) is None
    # 28 nov. : article tiré de la conférence de la veille, déjà tweetée : pas de direct (sauf après un match)
    c.conference_recente = lambda utc: True
    assert c.a_lancer(T0, page="") == ""
    c.conference_recente = lambda utc: False
    T9 = datetime(2030, 1, 1)  # date sans aucun thread dans la base locale
    c.lire_etat = lambda: [{"journal": "AS", "debut": (T9 - timedelta(hours=20)).isoformat(), "liens": [], "tweets": ["x"], "fini": True}]
    assert vrai_recente(T9) and not vrai_recente(T9 + timedelta(hours=11)), "conférence tweetée il y a moins de 30 h"
    print("OK lancement")

    # boucle : chaque nouvelle déclaration une fois, doublon écarté, déjà publiée par le passage ignorée, fin après 15 min de silence
    horloge = [T0]
    flux = {0: [], 2: [(T0, "Mourinho: «1»", "m1", "")], 4: [(T0, "Mourinho: «1»", "m1", ""), (T0, "Mourinho: «2»", "m2", "")],
            6: [(T0, "Mourinho: «1»", "m1", ""), (T0, "Mourinho: «2»", "m2", ""), (T0, "Mourinho: «3»", "m3", ""), (T0, "Mourinho: «0»", "m0", "")]}
    c.declarations = lambda j, depuis: flux[max(k for k in flux if k <= (horloge[0] - T0).total_seconds() / 60)]
    c.deja_publies = lambda depuis: (["m0"], ["🎙️ مؤتمر مورينيو | «0»"])
    c.tweet = lambda titre, texte, deja, suite=False: "DOUBLON" if "«2»" in titre else f"🎙️ مؤتمر مورينيو | {titre[10:]}"
    generer_site.texte_complet = lambda it: "نص"
    sauvegardes = []
    def dormir(s):
        horloge[0] += timedelta(seconds=s)
    # seul le tweet du passage principal, rien de plus : pas de tweet de fin (2 déc.)
    fins = []
    c.tweet_de_fin, vieux_flux = (lambda utc, noms=None, mot="نهاية": fins.append(mot) or "🎙️"), flux.copy()
    flux.clear(); flux[0] = []
    c.suivre("Marca", publier=False, dormir=dormir, horloge=lambda: horloge[0], sauvegarder=lambda etat, m: None)
    assert fins == [], fins
    flux.update(vieux_flux); horloge[0] = T0
    c.tweet_de_fin = lambda utc, noms=None, mot="نهاية": f"🎙️ {mot}"
    s = c.suivre("Marca", publier=False, dormir=dormir, horloge=lambda: horloge[0],
                 sauvegarder=lambda etat, m: sauvegardes.append((m, json.dumps(etat[-1]))))
    assert s["tweets"] == ["🎙️ مؤتمر مورينيو | «0»", "🎙️ مؤتمر مورينيو | «1»", "🎙️ مؤتمر مورينيو | «3»"], s["tweets"]
    assert s["liens"] == ["m0", "m1", "m2", "m3"] and s["fini"] and s["journal"] == "Marca"
    assert s["origines"] == ["article (Marca)"] * 2, s.get("origines")  # « 0 » hérité du passage principal : pas d'origine
    assert 21 <= (horloge[0] - T0).total_seconds() / 60 <= 23, "fin 15 min après la dernière déclaration (min 6)"
    assert sauvegardes[0][0].endswith("suivie sur Marca") and "fin" in sauvegardes[-1][0]
    print("OK boucle")

    # article complété au fil de la conférence (AS après le PSV, 24 nov.) : relu chaque minute, une réponse de plus à chaque
    # ajout, plus relu après 15 min sans changement
    horloge[0] = T0
    c.declarations = lambda j, depuis: [(T0, "Mourinho: «vegas»", "a1", "")]
    corps = lambda: "Q1R1" + ("Q2R2" if horloge[0] >= T0 + timedelta(minutes=3) else "") + ("Q3R3" if horloge[0] >= T0 + timedelta(minutes=5) else "")
    lectures = []
    generer_site.texte_complet = lambda it: lectures.append(horloge[0]) or it.update(image="https://as.com/p.jpg") or corps()
    def tweet_relu(titre, texte, deja, suite=False):
        reste = [r for r in ("R1", "R2", "R3") if r in texte and r not in deja]
        return reste[0] if reste else "DOUBLON"
    c.tweet = tweet_relu
    c.deja_publies = lambda depuis: ([], [])
    import contextlib, io as _io
    with contextlib.redirect_stdout(_sortie := _io.StringIO()):
        s = c.suivre("AS", publier=False, dormir=dormir, horloge=lambda: horloge[0], sauvegarder=lambda etat, m: None)
    assert s["tweets"] == ["R1", "R2", "R3"], s["tweets"]
    # 2 déc. : les réponses tirées des relectures gardent la photo de l'article (10 tweets d'AS partis sans photo)
    assert _sortie.getvalue().count("+ photo") == 4, "début et 3 réponses, avec la photo de l'article"
    assert max(lectures) - T0 <= timedelta(minutes=5 + 15), "plus relu 15 min après le dernier ajout"
    print("OK article complété")

    # « auto » (avant-match) : attente sans fin de silence, l'interview hors conférence laissée au passage normal, puis le
    # premier journal à publier une déclaration est suivi seul
    horloge[0] = T0
    flux_auto = {0: [], 30: [(T0, "Mourinho: «tv»", "m-tv", "")], 50: [(T0, "Mourinho: «tv»", "m-tv", ""), (T0, "Mourinho: «x»", "a-x", "")]}
    def decl_auto(j, depuis):
        lot = flux_auto[max(k for k in flux_auto if k <= (horloge[0] - T0).total_seconds() / 60)]
        return [d for d in lot if (d[2].startswith("a-") if j == "AS" else d[2].startswith("m-"))] + \
               ([(T0, "Mourinho: «m»", "m-z", "")] if j == "Marca" and (horloge[0] - T0).total_seconds() >= 52 * 60 else [])
    c.declarations = decl_auto
    c.deja_publies = lambda depuis: ([], [])
    c.tweet = lambda titre, texte, deja, suite=False: "HORS" if "«tv»" in titre else f"🎙️ مؤتمر مورينيو | {titre[10:]}"
    s = c.suivre("auto", publier=False, dormir=dormir, horloge=lambda: horloge[0], sauvegarder=lambda etat, m: None, heure=T0)
    assert s["journal"] == "AS" and s["tweets"] == ["🎙️ مؤتمر مورينيو | «x»"], s
    assert "m-tv" in s["vus"] and "m-tv" not in s["liens"] and "m-z" not in s["vus"], "Marca ignoré une fois AS choisi"
    assert 65 <= (horloge[0] - T0).total_seconds() / 60 <= 67, "pas de fin de silence pendant l'attente (50 min), puis 15 min"
    horloge[0] = T0 - timedelta(minutes=40)
    c.declarations = lambda j, depuis: []
    s = c.suivre("auto", publier=False, dormir=dormir, horloge=lambda: horloge[0], sauvegarder=lambda etat, m: None, heure=T0)
    assert s["debut"] == (T0 - timedelta(minutes=40)).isoformat(), "surveille dès le lancement, sans attendre l'entraînement"
    assert not s["tweets"] and (horloge[0] - T0) == c.ATTENTE and s["journal"] is None, "pas de conférence : fin de l'attente"
    horloge[0] = T0  # lancé sur un article (vidéo d'entraînement du 23 nov.) : 30 min d'attente d'une vraie déclaration, pas 10
    c.declarations = lambda j, depuis: [(T0, "“Dean, estás dormido”", "a-video", "Mourinho")] if j == "AS" else []
    c.tweet = lambda titre, texte, deja, suite=False: "HORS"
    s = c.suivre("auto", publier=False, dormir=dormir, horloge=lambda: horloge[0], sauvegarder=lambda etat, m: None)
    assert not s["tweets"] and s["journal"] is None and (horloge[0] - T0) == c.ATTENTE_DETECTION
    # 5 déc. : tweet 🎙️ hérité du passage principal juste avant un direct lancé par le calendrier : il ne lance pas les 15 min
    # de silence (fin à 13:48, conférence à 14:20) ; le direct attend la conférence jusqu'au bout
    horloge[0] = T0 - timedelta(minutes=40)
    c.declarations = lambda j, depuis: []
    c.deja_publies = lambda depuis: (["m0"], ["🎙️ مؤتمر مورينيو | «0»"])
    s = c.suivre("auto", publier=False, dormir=dormir, horloge=lambda: horloge[0], sauvegarder=lambda etat, m: None, heure=T0)
    assert (horloge[0] - T0) == c.ATTENTE and s["tweets"] == ["🎙️ مؤتمر مورينيو | «0»"] and not c.propres(s), s
    c.deja_publies = lambda depuis: ([], [])
    # relance (bouton, 2e direct lancé derrière le 1er) : ce que la session précédente a tweeté ne repart pas ; ses tweets
    # servent aux doublons sans lancer les 15 min de silence ni compter comme publiés par ce direct
    horloge[0], _le = T0, c.lire_etat
    c.lire_etat = lambda: [{"journal": "AS", "debut": (T0 - timedelta(minutes=50)).isoformat(), "liens": ["a-r"], "vus": ["a-r", "a-hors"],
                            "tweets": ["🎙️ ancien"], "fini": True, "sources": ["k"]},
                           {"journal": None, "debut": (T0 - timedelta(hours=8)).isoformat(), "liens": ["a-vieux"], "tweets": ["🎙️ hier"], "fini": True}]
    c.declarations = lambda j, depuis: [(T0, "Mourinho: «r»", "a-r", ""), (T0, "Mourinho: «h»", "a-hors", "")] if j == "AS" else []
    generer_site.texte_complet = lambda it: "نص"
    c.tweet = lambda titre, texte, deja, suite=False: "DOUBLON" if f"🎙️ {titre[10:]}" in deja else f"🎙️ {titre[10:]}"
    with contextlib.redirect_stdout(_io.StringIO()):
        s = c.suivre("auto", publier=False, dormir=dormir, horloge=lambda: horloge[0], sauvegarder=lambda etat, m: None, heure=T0)
    c.lire_etat = _le
    assert s["tweets"] == ["🎙️ ancien", "🎙️ «h»"] and c.propres(s) == ["🎙️ «h»"] and s["sources"] == ["k"], s
    assert "a-vieux" not in s["liens"], "session d'il y a 8 h : une autre conférence"
    # réponse ratée (Claude ou Typefully en échec) : retentée une fois à la minute suivante, puis notée ratée
    from commun import ErreurClaude
    generer_site.texte_complet = lambda it: "نص"
    for echecs, attendu in ((1, ["🎙️ ok"]), (9, [])):
        horloge[0], appels = T0, []
        c.declarations = lambda j, depuis: [(T0, "Mourinho: «r»", "a-r", "")] if j == "AS" else []
        def tweet_fragile(titre, texte, deja, suite=False):
            appels.append(1)
            if len(appels) <= echecs:
                raise ErreurClaude("délai dépassé")
            return "DOUBLON" if "🎙️ ok" in deja else "🎙️ ok"
        c.tweet = tweet_fragile
        with contextlib.redirect_stdout(_io.StringIO()):
            s = c.suivre("auto", publier=False, dormir=dormir, horloge=lambda: horloge[0], sauvegarder=lambda etat, m: None, heure=T0)
        assert c.propres(s) == attendu and len(appels) == min(echecs + 1, 2), (echecs, s, appels)
        assert bool(s.get("rates")) == (not attendu) and s["fini"]
    # run interrompu (annulé, planté) : la session est finie quand même
    horloge[0], etats = T0, []
    c.declarations = lambda j, depuis: (_ for _ in ()).throw(KeyboardInterrupt())
    try:
        c.suivre("auto", publier=False, dormir=dormir, horloge=lambda: horloge[0], sauvegarder=lambda etat, m: etats.append(json.loads(json.dumps(etat[-1]))), heure=T0)
    except KeyboardInterrupt:
        pass
    assert etats[-1]["fini"] and etats[-1]["fin"], etats[-1]
    print("OK attente avant-match")

    # après-match programmé : attend la fin du match, puis 1 h 30 au plus (pas 3 h 30)
    FIN = datetime(2026, 11, 24, 21, 45)
    calendrier.FICHIER.write_text(json.dumps([{"match": "Real Madrid vs PSV", "debut": "2026-11-24T20:00:00", "heure_fixee": True}]), encoding="utf-8")
    horloge[0] = FIN - timedelta(minutes=10)
    c.declarations = lambda j, depuis: []
    s = c.suivre("auto", publier=False, dormir=dormir, horloge=lambda: horloge[0], sauvegarder=lambda etat, m: None, heure=FIN)
    assert s["debut"] == (FIN - timedelta(minutes=10)).isoformat() and (horloge[0] - FIN) == c.ATTENTE_APRES and not s["tweets"]
    # 6 déc. : conférence déjà publiée d'un bloc par Marca (grosse entrée, puis article lié) : rattrapée une réponse par minute,
    # sans redire une réponse déjà tweetée, puis fin du direct dès l'article rattrapé (sans 15 min de silence)
    horloge[0] = FIN + timedelta(minutes=20)  # direct arrivé après la grosse entrée
    bloc = [("B-0", FIN + timedelta(minutes=15), "Roja a Tchouaméni", '"Justa"'), ("B-1", FIN + timedelta(minutes=15), "Segunda parte", '"Superequipo"')]
    article = [("A#0", FIN + timedelta(minutes=34), "Expulsión de Tchouaméni", '"Justa"'), ("A#1", FIN + timedelta(minutes=34), "Vinicius de 9", '"Buen trabajo"')]
    c.reponses_bloc_marca = lambda utc: (bloc + (article if utc >= FIN + timedelta(minutes=34) else []), utc >= FIN + timedelta(minutes=34))
    vrai_td = c.tweet_direct
    c.tweet_direct = lambda e, fil, deja: ("DOUBLON" if any(e[3] in d for d in deja) else f"🎙️ مؤتمر مورينيو | {e[2]} {e[3]}")         if fil and "Mourinho" in fil[0][3] else "HORS"  # l'orateur vient du fil
    try:
        s = c.suivre("auto", publier=False, dormir=dormir, horloge=lambda: horloge[0], sauvegarder=lambda etat, m: None, heure=FIN)
    finally:
        c.reponses_bloc_marca, c.tweet_direct = (lambda utc: ([], False)), vrai_td
    assert [t.split("| ")[1] for t in s["tweets"]] == ['Roja a Tchouaméni "Justa"', 'Segunda parte "Superequipo"', 'Vinicius de 9 "Buen trabajo"'], s["tweets"]
    assert s["journal"] == "Marca" and s["fini"] and horloge[0] <= FIN + timedelta(minutes=40), horloge[0]
    # même réponse venue de deux sources (bloc puis article de Marca, ou AS puis Marca) : écartée sans appel à Claude
    REP = '"No me ha parecido penalti, pero el VAR tiene que explicar por qué no ha llamado al árbitro en esa acción"'
    assert c.deja_traduite('«No me ha parecido penalti, pero el VAR tiene que explicar por qué no ha llamado al árbitro»', [c.cle_reponse(REP)])
    assert not c.deja_traduite('"El equipo ha jugado una gran segunda parte con diez jugadores durante mucho tiempo"', [c.cle_reponse(REP)])
    assert not c.deja_traduite('"Sí."', [c.cle_reponse('"Sí."')]), "réponse trop courte : Claude décide"
    horloge[0] = FIN + timedelta(minutes=20)
    bloc = [("B-0", FIN + timedelta(minutes=15), "Penalti", REP)]
    article = [("A#0", FIN + timedelta(minutes=34), "El penalti", REP.replace("acción", "jugada"))]
    c.reponses_bloc_marca = lambda utc: (bloc + (article if utc >= FIN + timedelta(minutes=34) else []), utc >= FIN + timedelta(minutes=34))
    appels_td = []
    c.tweet_direct = lambda e, fil, deja: appels_td.append(e[0]) or f"🎙️ مؤتمر مورينيو | {e[0]}"
    try:
        s = c.suivre("auto", publier=False, dormir=dormir, horloge=lambda: horloge[0], sauvegarder=lambda etat, m: None, heure=FIN)
    finally:
        c.reponses_bloc_marca, c.tweet_direct = (lambda utc: ([], False)), vrai_td
    assert appels_td == ["B-0"] and c.propres(s) == ["🎙️ مؤتمر مورينيو | B-0"] and "A#0" in s["liens"], (appels_td, s["tweets"])
    # dernier orateur publié donné à Claude : l'annonce « ¡LLEGA THE SPECIAL ONE! » peut être sortie du fil de 8 entrées
    vrai_ac, prompts = c.appeler_claude, []
    c.appeler_claude = lambda prompt, *a, **k: prompts.append(prompt) or "🎙️ مؤتمر مورينيو | x"
    try:
        vrai_td(("1", T0, "¿Q?", "R"), [], ["🎙️ مؤتمر كورتوا | a", "🎙️ مؤتمر مورينيو | b"])
        vrai_td(("1", T0, "¿Q?", "R"), [], [])
    finally:
        c.appeler_claude = vrai_ac
    assert "Dernier orateur déjà publié : مورينيو" in prompts[0] and "Dernier orateur déjà publié : (aucun)" in prompts[1]
    # 2 déc. : citations de la conférence dans le direct du match de Marca, tweetées une par minute ; l'interview télé est HORS
    horloge[0] = FIN - timedelta(minutes=10)
    citations = [("Marca", ("M#link-1", FIN + timedelta(minutes=8), "", "Mourinho, en Real Madrid TV"), []),
                 ("Marca", ("M#link-2", FIN + timedelta(minutes=9), "", '"Árbitro de verdad", dice Mourinho en rueda de prensa'), [])]
    vrais_m = (c.entrees_conference_match, c.tweet_direct)
    c.entrees_conference_match = lambda directs, depuis: [x for x in citations if x[1][1] <= horloge[0]]
    c.tweet_direct = lambda e, fil, deja: "HORS" if "TV" in e[3] else f"🎙️ مؤتمر مورينيو | {e[0]}"
    try:
        s = c.suivre("auto", publier=False, dormir=dormir, horloge=lambda: horloge[0], sauvegarder=lambda etat, m: None, heure=FIN)
    finally:
        c.entrees_conference_match, c.tweet_direct = vrais_m
    assert s["tweets"] == ["🎙️ مؤتمر مورينيو | M#link-2"] and s["journal"] == "Marca" and "M#link-1" in s["vus"], s
    calendrier.FICHIER.write_text("[]", encoding="utf-8")
    print("OK attente après-match")

    # tweet de fin : avant le prochain match, ou après le match commencé il y a moins de 6 h
    vrai_cal = (calendrier.FICHIER, calendrier.nom_arabe_claude)
    with tempfile.TemporaryDirectory() as tmp:
        calendrier.FICHIER = Path(tmp) / "matchs.json"
        calendrier.FICHIER.write_text(json.dumps([{"match": "Real Madrid vs Celta de Vigo", "debut": "2026-11-21T20:00:00", "heure_fixee": True},
                                                  {"match": "Real Madrid vs PSV", "debut": "2026-11-24T20:00:00", "heure_fixee": True}]), encoding="utf-8")
        calendrier.nom_arabe_claude = lambda n: {"PSV": "آيندهوفن", "Celta de Vigo": "سيلتا فيغو"}[n]
        try:
            assert vrai_fin(datetime(2026, 11, 23, 12)) == "🎙️ نهاية المؤتمر الصحفي لمورينيو قبل مباراة ريال مدريد وآيندهوفن\n\n#مورينيو #ريال_مدريد"
            assert "بعد مباراة ريال مدريد وسيلتا فيغو" in vrai_fin(datetime(2026, 11, 21, 22, 30))
            calendrier.FICHIER.write_text("[]", encoding="utf-8")
            assert vrai_fin(datetime(2026, 11, 23, 12)).startswith("🎙️ نهاية المؤتمر الصحفي لمورينيو\n")
        finally:
            calendrier.FICHIER, calendrier.nom_arabe_claude = vrai_cal

    # publication : tweet de début, chaque déclaration avec sa photo (demande du 1er déc.), puis le tweet de fin sans photo
    horloge[0] = T0
    c.deja_publies = lambda depuis: ([], [])
    c.declarations = lambda j, depuis: flux[max(k for k in flux if k <= (horloge[0] - T0).total_seconds() / 60)]
    c.tweet = lambda titre, texte, deja, suite=False: "DOUBLON" if "«2»" in titre else f"🎙️ مؤتمر مورينيو | {titre[10:]}"
    def texte_avec_image(it):
        it["image"] = "https://marca.com/photo.jpg"
        return "نص"
    generer_site.texte_complet = texte_avec_image
    vrais_t = (t.typefully_api, t.telecharger_image, t.typefully_image)
    posts = []
    t.typefully_api = lambda chemin, corps=None: (posts.append(corps["platforms"]["x"]["posts"][0]), {"id": 1})[1]
    t.telecharger_image, t.typefully_image = (lambda u, i: ("a.jpg", b"")), (lambda n, b: "media1")
    try:
        c.suivre("Marca", dormir=dormir, horloge=lambda: horloge[0], sauvegarder=lambda etat, m: None)
    finally:
        t.typefully_api, t.telecharger_image, t.typefully_image = vrais_t
    assert [p.get("media_ids") for p in posts] == [["media1"]] * 4 + [None], posts
    assert posts[0]["text"] == "🎙️ بداية" and posts[-1]["text"] == "🎙️ نهاية" and len(posts) == 5, "début, 3 déclarations (0, 1, 3), fin"
    print("OK photo et fin")

    # direct écrit d'AS (23 nov.) : entrées lues dans la page (épinglée en double, classes en plus), une réponse par lecture,
    # toutes les 15 s en rattrapage, titres de rubrique écartés (HORS), Courtois puis Mourinho, fin à 15 min de silence
    def unite(i, minute, q, texte, classe="ev-unit"):
        ms = int((T0 + timedelta(minutes=minute)).replace(tzinfo=timezone.utc).timestamp() * 1000)
        return (f'<div id="{i:032x}" data-les-card="default" data-sort-time="{ms}" class="{classe}" data-is-key-card="false">'
                f'<div class="ev-main"><div class="ev-text">' + (f'<p class="ev-title">{q}</p>' if q else "") +
                f'<p>{texte}</p></div></div><div class="ev-foo ev-foo__social"><span>Comenta</span></div></div>\n')
    page = (unite(9, 3, "", "«Gracias»", "ev-unit ev-pinned") + unite(1, 0, "¡SALE COURTOIS!", "Comienza") +
            unite(2, 0, "¿Renovación?", "Estoy &quot;muy&quot; feliz") + unite(3, 0, "¿Balón de Oro?", "No sé") +
            unite(4, 1, "¡AHORA, MOURINHO!", "Y hasta aquí, Courtois") + unite(5, 2, "¿El PSV?", "Buen equipo") +
            unite(9, 3, "", "«Gracias»", "ev-unit ev-pinned"))
    e = c.entrees_direct(page)
    assert [x[0][-1] for x in e] == ["1", "2", "3", "4", "5", "9"] and e[1][1] == T0 and e[5][1] == T0 + timedelta(minutes=3)
    assert e[1][2:] == ("¿Renovación?", 'Estoy "muy" feliz') and e[5][2:] == ("", "«Gracias»")
    horloge[0] = T0
    c.trouver_direct_as = lambda utc, vus: "https://as.com/rueda-de-prensa-d/"
    c.lire_direct = lambda url: [x for x in c.entrees_direct(page) if x[1] <= horloge[0]]
    fils = []
    def faux_direct(entree, fil, deja=()):
        fils.append([x[2] for x in fil])
        return "HORS" if entree[2].startswith("¡") else f"🎙️ مؤتمر {'مورينيو' if entree[2] == '¿El PSV?' else 'كورتوا'} | {entree[2]}"
    c.tweet_direct = faux_direct
    lectures_flux = []  # repli : articles lus tant que le direct écrit n'a rien tweeté, plus ensuite
    c.declarations = lambda j, depuis: lectures_flux.append(horloge[0]) or []
    noms_fin = []
    c.tweet_de_fin = lambda utc, noms=None, mot="نهاية": (mot == "نهاية" and noms_fin.append(noms), f"🎙️ {mot}")[1]
    s = c.suivre("auto", publier=False, dormir=dormir, horloge=lambda: horloge[0], sauvegarder=lambda etat, m: None)
    assert s["tweets"] == ["🎙️ مؤتمر كورتوا | ¿Renovación?", "🎙️ مؤتمر كورتوا | ¿Balón de Oro?", "🎙️ مؤتمر مورينيو | ¿El PSV?"], s
    assert s["journal"] == "AS" and noms_fin == [["كورتوا", "مورينيو"]] and fils[-1][-1] == "¡AHORA, MOURINHO!"
    assert s["origines"] == ["direct écrit d'AS"] * 3, s.get("origines")  # source de chaque tweet (sources muettes à retirer)
    # rattrapage : réponse suivante 15 s après (RATTRAPAGE), plus 1 min ; fin 15 min après la dernière réponse
    assert 15 <= (horloge[0] - T0).total_seconds() / 60 <= 19, ((horloge[0] - T0), "réponses rattrapées, puis 15 min de silence")
    assert c.orateurs(["🎙️ مؤتمر كورتوا | a", "x", "🎙️ مؤتمر كورتوا | b"]) == ["كورتوا"]
    assert lectures_flux and max(lectures_flux) <= T0 + timedelta(minutes=1), "articles lus jusqu'au premier tweet du direct"
    assert not s.get("alerte")
    # 27 nov. : réponses « Thème : “…” » sans question ; commentaires inchangés
    page27 = (unite(20, 0, "", "Ya está aquí. Empezamos.") + unite(21, 1, "", "Lesionados : “Mendy mañana va al banquillo”") +
              unite(22, 2, "", "Y hasta aquí la rueda de prensa."))
    e = c.entrees_direct(page27)
    assert [x[2] for x in e] == ["", "Thème : Lesionados", ""] and e[1][3] == "“Mendy mañana va al banquillo”", e
    # direct qui avance sans aucune déclaration reconnue (format changé) : alerte, le workflow finira en rouge
    horloge[0] = T0
    page_vide = unite(30, 0, "", "Empezamos") + unite(31, 1, "", "Mourinho habla") + unite(32, 2, "", "Hasta aquí")
    c.lire_direct = lambda url: [x for x in c.entrees_direct(page_vide) if x[1] <= horloge[0]]
    s = c.suivre("auto", publier=False, dormir=dormir, horloge=lambda: horloge[0], sauvegarder=lambda etat, m: None)
    assert not s["tweets"] and s["alerte"].startswith("! ALERTE"), s
    # attente de la conférence : direct lu toutes les 5 min (Bright Data si AS refuse), puis chaque minute dès la 1re réponse
    horloge[0] = T0
    page_tard = unite(40, 0, "", "Buenos días") + unite(41, 11, "¿El Alavés?", "Buen equipo") + unite(42, 12, "¿Vinicius?", "Juega")
    lectures = []
    c.lire_direct = lambda url: lectures.append(horloge[0]) or [x for x in c.entrees_direct(page_tard) if x[1] <= horloge[0]]
    c.tweet_direct = lambda entree, fil, deja=(): f"🎙️ مؤتمر مورينيو | {entree[2]}"
    s = c.suivre("auto", publier=False, dormir=dormir, horloge=lambda: horloge[0], sauvegarder=lambda etat, m: None)
    minutes = [int((x - T0).total_seconds() // 60) for x in lectures]
    assert minutes[:5] == [0, 5, 10, 15, 15] and minutes[5] == 16, minutes  # 1re réponse (min 11) vue à 15, la 2e 15 s après
    assert s["tweets"] == ["🎙️ مؤتمر مورينيو | ¿El Alavés?", "🎙️ مؤتمر مورينيو | ¿Vinicius?"], s
    # fin annoncée par AS (« ¡FINALIZA LA RUEDA DE PRENSA! », 23 nov.) : fin du direct sans 15 min de silence, réponses traitées
    assert c.FIN_AS.search("¡FINALIZA LA RUEDA DE PRENSA\"") and c.FIN_AS.search("Y hasta aquí la rueda de prensa. Ha estado muy bien")
    assert not c.FIN_AS.search("Y hasta aquí la rueda de prensa de Courtois. ¡AHORA, MOURINHO!"), "un autre orateur suit"
    horloge[0] = T0
    page_fin = (unite(50, 0, "¿El PSV?", "Buen equipo") + unite(51, 0, "¿Vinicius?", "Juega") +
                unite(52, 1, "¡FINALIZA LA RUEDA DE PRENSA!", "“Gracias”, lanza Mourinho"))
    c.lire_direct = lambda url: [x for x in c.entrees_direct(page_fin) if x[1] <= horloge[0]]
    s = c.suivre("auto", publier=False, dormir=dormir, horloge=lambda: horloge[0], sauvegarder=lambda etat, m: None)
    assert len(s["tweets"]) == 2 and horloge[0] - T0 <= timedelta(minutes=3), (s["tweets"], horloge[0] - T0)
    print("OK direct écrit d'AS")
finally:
    c.declarations, c.lire_etat, c.deja_publies, c.tweet, generer_site.texte_complet, c.tweet_de_fin = vrai
    c.trouver_direct_as = vrai_trouver
    c.heure_annoncee_as, c.recap_marca = vrai_annoncee, vrai_recap
    c.conference_recente = vrai_recente
    calendrier.direct_actif = vrai_actif
    calendrier.FICHIER = vrai_fichier

# 28 nov. : tweet long de la conférence d'après-match tiré du direct du match de Marca (une entrée, un paragraphe par thème)
_ld = {"@type": "LiveBlogPosting", "liveBlogUpdate": [
    {"url": "https://www.marca.com/x-directo.html#link-2", "datePublished": "2026-11-28T22:29:19.094Z", "articleBody": "Mourinho, en rueda de prensa, ..."},
    {"url": "https://www.marca.com/x-directo.html#link-1", "datePublished": "2026-11-28T21:55:00Z", "articleBody": "GOOOL"}]}
_bloc = lambda corps: f'<div class="ue-c-streamlive-comment__body">{corps}</div><div class="ue-c-streamlive-comment__footer"></div>'
_page = (f'<script type="application/ld+json">{json.dumps(_ld)}</script>' +
         _bloc('<p><strong>Mourinho</strong>, en rueda de prensa, sobre Arda: "Me parece perfecto".</p>'
               '<p><strong>Pitos a Vinicius:</strong> "El responsable es el entrenador".</p>') + _bloc("<p>GOOOL</p>"))
_url = "https://www.marca.com/futbol/laliga-ea-sports/r-madrid-alaves/2026/11/28/01_0101-directo.html"
e = c.entrees_recap_marca(_page, _url)
assert e == [(_url + "#link-2", datetime(2026, 11, 28, 22, 29, 19, 94000), "Mourinho",
              'Mourinho , en rueda de prensa, sobre Arda: "Me parece perfecto".\n\nPitos a Vinicius: "El responsable es el entrenador".')], e
assert c.RECAP.search(e[0][0])
import commun
vrais_recap = (commun.lire_page, c.apres_match, calendrier.FICHIER, calendrier.DIRECT)
try:
    calendrier.DIRECT = Path(_tmp.name) / "direct_recap.json"  # fin du match à 21:30 : grosse entrée acceptée dès 22:30
    calendrier.DIRECT.write_text(json.dumps({"2026-11-28T20:00:00": {"fini": True, "fin_a": "2026-11-28T21:30:00"}}), encoding="utf-8")
    calendrier.FICHIER = Path(_tmp.name) / "matchs_recap.json"
    calendrier.FICHIER.write_text(json.dumps([{"match": "Real Madrid vs Alavés", "debut": "2026-11-28T20:00:00", "heure_fixee": True}]),
                                  encoding="utf-8")
    commun.lire_page = lambda u: f'<a href="{_url}">' if u == c.LISTE_MARCA else _page
    c.apres_match = lambda utc: True
    vrai_complet, c.RECAP_COMPLET = c.RECAP_COMPLET, 200
    _citation = (f'<script type="application/ld+json">{json.dumps({"liveBlogUpdate": [dict(_ld["liveBlogUpdate"][0], articleBody="x")]})}'
                 f'</script>' + _bloc('<p><strong>Mourinho</strong>, en rueda de prensa: "Árbitro de verdad".</p>'))
    commun.lire_page = lambda u: f'<a href="{_url}">' if u == c.LISTE_MARCA else _citation
    assert c.recap_marca(datetime(2026, 11, 28, 22, 35)) == [], "citation isolée (2 déc.) : pas la conférence entière"
    c.RECAP_COMPLET = 50
    commun.lire_page = lambda u: f'<a href="{_url}">' if u == c.LISTE_MARCA else _page
    r = c.recap_marca(datetime(2026, 11, 28, 22, 35))
    assert len(r) == 1 and r[0]["recap"] and r[0]["source"] == "Marca" and "mourinho" in r[0]["titre"].lower(), r
    assert c.recap_marca(datetime(2026, 11, 30, 22, 35)) == [], "direct d'un autre jour : ignoré"
    assert c.recap_marca(datetime(2026, 11, 28, 22, 29, 30)) == [], "grosse entrée : attend 1 h après la fin, le lien vers l'article"
    # 6 déc. : entrée courte qui renvoie à l'article de la conférence : préférée à la grosse entrée, même avant 1 h
    _art = "https://www.marca.com/futbol/real-madrid/2026/11/28/mourinho-hay-gente-paz-podrida.html"
    _ld_l = {"liveBlogUpdate": _ld["liveBlogUpdate"] + [
        {"url": "x#link-9", "datePublished": "2026-11-28T22:20:00Z", "articleBody": "Todas las palabras de Mourinho: Paz podrida"},
        {"url": "x#link-8", "datePublished": "2026-11-28T21:40:00Z", "articleBody": "Mourinho, en Movistar: Contento"},
        {"url": "x#link-7", "datePublished": "2026-11-28T21:45:00Z", "articleBody": "Tensión entre Rüdiger e Iñaki"}]}
    _page_l = (f'<script type="application/ld+json">{json.dumps(_ld_l)}</script>' + _page +
               _bloc(f'<p><strong>Todas las palabras de Mourinho: </strong><a href="{_art}"><strong>Paz podrida</strong></a></p>'
                     '<div class="ue-c-article__embedded">tweet</div>') +
               _bloc('<p>Mourinho, en Movistar: <a href="https://www.marca.com/futbol/real-madrid/2026/11/28/mourinho-contento.html">Contento</a></p>') +
               _bloc('<p><a href="https://www.marca.com/futbol/real-madrid/2026/11/28/tension-mourinho.html">Tensión entre Rüdiger e Iñaki</a></p>'))
    assert c.liens_conference_marca(_page_l, _url) == [(_art, datetime(2026, 11, 28, 22, 20))], c.liens_conference_marca(_page_l, _url)
    commun.lire_page = lambda u: f'<a href="{_url}">' if u == c.LISTE_MARCA else _page_l
    r = c.recap_marca(datetime(2026, 11, 28, 22, 21))
    assert [(x["cle"], x["lien"], x["texte_flux"], x["recap"]) for x in r] == [(_art, _art + "#rueda-de-prensa", "", True)], r
    assert c.RECAP.search(r[0]["lien"]), "traité en récapitulatif par threads.py"
    commun.lire_page = lambda u: f'<a href="{_url}">' if u == c.LISTE_MARCA else _page
    # entrée d'avant-match qui cite la conférence de la veille (publiée moins de 1 h 30 après le coup d'envoi) : ignorée
    calendrier.FICHIER.write_text(json.dumps([{"match": "Real Madrid vs Alavés", "debut": "2026-11-28T21:30:00", "heure_fixee": True}]),
                                  encoding="utf-8")
    assert c.recap_marca(datetime(2026, 11, 28, 23, 35)) == [], "publiée avant coup d'envoi + 1 h 30"
    calendrier.FICHIER.write_text(json.dumps([{"match": "Real Madrid vs Alavés", "debut": "2026-11-28T20:00:00", "heure_fixee": True}]),
                                  encoding="utf-8")
    # pages refusées (403, comme AS aux adresses de GitHub) : relues via Bright Data
    import match
    import urllib.error
    def _refus(u):
        raise urllib.error.HTTPError(u, 403, "Forbidden", None, None)
    commun.lire_page, _vrai_bd = _refus, match.bright_data
    match.bright_data = lambda u: f'<a href="{_url}">' if u == c.LISTE_MARCA else _page
    try:
        assert len(c.recap_marca(datetime(2026, 11, 28, 22, 35))) == 1, "relu via Bright Data"
    finally:
        match.bright_data = _vrai_bd
    c.apres_match = lambda utc: False
    assert c.recap_marca(datetime(2026, 11, 28, 22, 35)) == [], "hors après-match : rien n'est lu"
finally:
    commun.lire_page, c.apres_match, calendrier.FICHIER, calendrier.DIRECT = vrais_recap
    c.RECAP_COMPLET = vrai_complet
print("OK récapitulatif de Marca")

# 2 déc. : conférence d'après-match lue dans les directs du match (Marca, AS) ; texte HTML (guillemets) apparié au JSON-LD par
# son contenu malgré un bloc HTML de plus ; gardées : « prensa », ou l'entraîneur et une citation ; pas la conférence entière
_ld2 = {"liveBlogUpdate": [
    {"url": "x#link-3", "datePublished": "2026-12-02T20:09:52Z", "articleBody": "Hoy hemos tenido un árbitro de verdad, dice Mourinho en rueda de prensa."},
    {"url": "x#link-2", "datePublished": "2026-12-02T20:05:00Z", "articleBody": "Güler lidera la goleada de los de Mourinho"},
    {"url": "x#link-1", "datePublished": "2026-12-02T19:00:00Z", "articleBody": "Mourinho en rueda de prensa ayer"},
    {"url": "x#link-4", "datePublished": "2026-12-02T20:30:00Z", "articleBody": "Mourinho, en rueda de prensa: " + "y" * c.RECAP_COMPLET}]}
_page2 = (f'<script type="application/ld+json">{json.dumps(_ld2)}</script>' + _bloc("<p>Bloc sans JSON-LD</p>") +
          _bloc('<p>"Hoy hemos tenido un árbitro de verdad", dice <strong>Mourinho</strong> en rueda de prensa.</p>'))
_as2 = [("a1", datetime(2026, 12, 2, 20, 7), "Dardo de Mourinho", '"Los gatos se han asustado"'), ("a2", datetime(2026, 12, 2, 20, 8), "", "Fin")]
_vrais2 = (commun.lire_page, c.lire_direct)
try:
    commun.lire_page, c.lire_direct = (lambda u: _page2), (lambda u: _as2)
    e = c.entrees_marca(_page2, "M")
    assert e[2] == ("M#link-3", datetime(2026, 12, 2, 20, 9, 52), "", '"Hoy hemos tenido un árbitro de verdad", dice Mourinho en rueda de prensa.'), e
    r = c.entrees_conference_match([("Marca", "M"), ("AS", "A")], datetime(2026, 12, 2, 19, 40))
    assert [(j, x[0]) for j, x, _ in r] == [("AS", "a1"), ("Marca", "M#link-3")], r
    assert [f[0] for f in r[1][2]] == ["M#link-1", "M#link-2"], "fil : entrées précédentes du même direct"
finally:
    commun.lire_page, c.lire_direct = _vrais2
c.directs_match = vrai_directs
print("OK directs du match")

# récapitulatif d'avant-match tiré du direct écrit d'AS (choix du 28 nov.) : session finie depuis moins de 6 h, hors après-match
_s_as = {"journal": "AS", "debut": "2026-11-27T08:46:00", "direct_as": "https://as.com/futbol/rueda-de-prensa-alaves-d/", "fini": True}
_entrees_as = [("1", datetime(2026, 11, 27, 8, 57), "", "¡LLEGA MOURINHO!"),
               ("2", datetime(2026, 11, 27, 9, 0), "Thème : Lesionados", "“Mendy mañana va al banquillo”"),
               ("3", datetime(2026, 11, 26, 22, 31), "", "Buenas noches")]  # la veille : hors séance
_vrais_as = (c.lire_etat, c.lire_direct, c.apres_match)
try:
    c.lire_etat, c.lire_direct, c.apres_match = (lambda: [_s_as]), (lambda url: _entrees_as), (lambda utc: False)
    r = c.recap_as(datetime(2026, 11, 27, 9, 30))
    assert len(r) == 1 and r[0]["lien"] == _s_as["direct_as"] + "#rueda-de-prensa" and r[0]["recap"] and r[0]["source"] == "AS", r
    assert r[0]["texte_flux"] == "¡LLEGA MOURINHO!\n\nThème : Lesionados : “Mendy mañana va al banquillo”" and c.RECAP.search(r[0]["lien"])
    assert c.recap_as(datetime(2026, 11, 27, 15, 0)) == [], "plus de 6 h après"
    c.lire_etat = lambda: [{**_s_as, "fini": False}]
    assert c.recap_as(datetime(2026, 11, 27, 9, 30)) == [], "direct pas fini"
    c.lire_etat, c.apres_match = (lambda: [_s_as]), (lambda utc: True)
    assert c.recap_as(datetime(2026, 11, 27, 9, 30)) == [], "après-match : Marca s'en charge"
finally:
    c.lire_etat, c.lire_direct, c.apres_match = _vrais_as
print("OK récapitulatif d'AS")

# heure de la conférence annoncée dans le direct d'AS (23 nov., phrases exactes) ; jamais l'heure du match d'une autre phrase
import commun
def _entree(i, quand, q, texte):
    ms = int(quand.replace(tzinfo=timezone.utc).timestamp() * 1000)
    return f'<div id="{i:032x}" data-sort-time="{ms}" class="ev-unit"><p class="ev-title">{q}</p><p>{texte}</p></div>\n'
_d23 = (_entree(1, datetime(2026, 11, 23, 8, 55), "", "¡¡Saludos!! Aquí comienza la cobertura de la rueda de prensa de Mourinho y "
                "Courtois , que tendrá lugar alrededor de las 13:00 (franja peninsular).") +
        _entree(2, datetime(2026, 11, 23, 11, 11), "¡Habla Courtois!", "Está prevista para alrededor de las 13:00 (franja peninsular)."))
_d27 = _entree(3, datetime(2026, 11, 26, 22, 31), "", "Bienvenidos a la rueda de prensa de José Mourinho. El partido, el sábado a las 21:00.")
_vraie_page = commun.lire_page
try:
    for _page, _utc, _attendu in ((_d23, datetime(2026, 11, 23, 9, 30), datetime(2026, 11, 23, 12, 0)),
                                  (_d27, datetime(2026, 11, 27, 7, 0), None)):
        commun.lire_page = lambda u, _page=_page: '<a href="https://as.com/futbol/rueda-de-prensa-x-d/">' if u == c.LISTE_AS else _page
        assert c.heure_annoncee_as(_utc) == _attendu, (c.heure_annoncee_as(_utc), _attendu)
    # lancement toujours avant l'entraînement (le calendrier le retire dès qu'il commence) ; l'heure annoncée cale l'attente
    commun.lire_page = lambda u: '<a href="https://as.com/futbol/rueda-de-prensa-x-d/">' if u == c.LISTE_AS else _d23
    _cal = ('"dateTime":"2026-11-23T10:30:00.000Z","dateTxt":null,"eventLocation":"Ciudad Real Madrid",'
            '"tv":{"html":"\\u003Cp>Rueda de prensa: sí, después del entrenamiento.\\u003C/p>"}')
    _etat, c.lire_etat = c.lire_etat, lambda: []
    _actif, calendrier.direct_actif = calendrier.direct_actif, lambda w="", inconnu=False: False
    try:
        assert c.a_lancer(datetime(2026, 11, 23, 9, 30), page=_cal) == "auto 2026-11-23T12:00:00", "heure de la conférence"
        commun.lire_page = lambda u: '<a href="https://as.com/futbol/rueda-de-prensa-x-d/">' if u == c.LISTE_AS else _d27
        assert c.a_lancer(datetime(2026, 11, 23, 9, 30), page=_cal) == "auto 2026-11-23T10:30:00", "sans heure : l'entraînement"
    finally:
        c.lire_etat, calendrier.direct_actif = _etat, _actif
finally:
    commun.lire_page = _vraie_page
print("OK heure annoncée par AS")

# page de liste d'AS refusée (403 aux adresses de GitHub, 28 nov.) : relue via Bright Data
import commun
import match
import urllib.error
vrais_liste = (commun.lire_page, match.bright_data, c.lire_direct)
try:
    # page du direct : lecture simple d'abord, Bright Data seulement si AS la refuse
    _direct = '<div id="' + "a" * 32 + '" data-sort-time="1795000000000" class="ev-unit"><p class="ev-title">¿Q?</p><p>R</p></div>'
    bd = []
    match.bright_data = lambda url: bd.append(url) or _direct
    commun.lire_page = lambda url: _direct
    assert vrai_lire_direct("https://as.com/x-d/")[0][2] == "¿Q?" and not bd, "lecture simple : pas de Bright Data"
    commun.lire_page = lambda url: (_ for _ in ()).throw(urllib.error.HTTPError(url, 403, "Forbidden", None, None))
    assert vrai_lire_direct("https://as.com/x-d/")[0][2] == "¿Q?" and bd == ["https://as.com/x-d/"], "refusée : Bright Data"
    def refus(url):
        raise urllib.error.HTTPError(url, 403, "Forbidden", None, None)
    commun.lire_page = refus
    match.bright_data = lambda url: '<a href="https://as.com/futbol/primera/rueda-de-prensa-de-mourinho-f202611-d/">'
    c.lire_direct = lambda url: [("1", T0, "q", "r")]
    assert c.trouver_direct_as(T0, []) == "https://as.com/futbol/primera/rueda-de-prensa-de-mourinho-f202611-d/"
    vus = []
    c.lire_direct = lambda url: []
    assert c.trouver_direct_as(T0, vus) is None and vus == [], "direct encore vide (PSV, 23 nov.) : pas écarté, relu ensuite"
finally:
    commun.lire_page, match.bright_data, c.lire_direct = vrais_liste
print("OK liste d'AS via Bright Data")

# passage principal pendant le direct : articles du journal suivi laissés au direct, autre journal et déjà tweetés écartés,
# autres nouvelles retenues jusqu'à la fin du direct
con = sqlite3.connect(":memory:")
con.row_factory = sqlite3.Row
con.execute("CREATE TABLE articles (id INTEGER PRIMARY KEY, section TEXT, mode TEXT, journal TEXT, lien TEXT, titre TEXT, image TEXT, galerie TEXT)")
t.connexion_posts(con)
for i, mode, journal, lien in ((1, "conference", "Marca", "m1"), (2, "conference", "Marca", "m9"), (3, "conference", "AS", "a1"),
                               (4, "info", "El País", "p1")):
    con.execute("INSERT INTO articles VALUES (?, 'actus', ?, ?, ?, 't', NULL, NULL)", (i, mode, journal, lien))
    con.execute("INSERT INTO posts (article_id, tweet, statut, date) VALUES (?, ?, 'a_envoyer', '2026-11-23T12:00:00')",
                (i, "🎙️ مؤتمر مورينيو | «x»" if mode == "conference" else "📰 خبر | الباييس | y"))
envois = []
vrais = (t.typefully_api, t.reglage, c.session_recente, c.en_direct, calendrier.direct_actif, t.images_thread, t.telecharger_image, t.typefully_image, t.visuel_liste, t.visuel_onze, c.recap_attend_direct)
c.recap_attend_direct = lambda utc=None: False  # heure de lancement du direct d'après-match pas venue (testé plus bas)
t.visuel_liste = t.visuel_onze = lambda con: None  # sans le vrai fil X du club (son post « convocados » faisait échouer le test, 1er déc.)
t.images_thread, t.telecharger_image, t.typefully_image = (lambda a: ["u"]), (lambda u, i: ("a.jpg", b"")), (lambda n, b: "m")
t.typefully_api = lambda chemin, corps=None: (envois.append(corps), {"id": 1})[1]
t.reglage = lambda cle: "k"
t.CONFIG["typefully_social_set"] = t.CONFIG.get("typefully_social_set") or 1
calendrier.direct_actif = lambda w="", inconnu=False: False
try:
    c.session_recente = lambda utc=None: {"journal": "Marca", "liens": ["m1"], "fini": False}
    c.en_direct = lambda utc=None: True
    assert t.vers_typefully(con, {}, None) == 0 and not envois
    statuts = {r[0]: (r[1], r[2]) for r in con.execute("SELECT article_id, typefully, statut FROM posts")}
    assert statuts[1] == ("sans", "bloqué : publiée en direct") and statuts[3] == ("sans", "bloqué : conférence suivie sur Marca")
    assert statuts[2][0] is None and statuts[4][0] is None, "laissés au direct / retenus pendant le direct"
    # direct fini : la nouvelle retenue part, la déclaration que le direct a manquée aussi
    c.en_direct = lambda utc=None: False
    c.session_recente = lambda utc=None: {"journal": "Marca", "liens": ["m1"], "fini": True}
    t.vers_typefully(con, {}, None)
    assert {r[0] for r in con.execute("SELECT article_id FROM posts WHERE typefully = '1'")} == {2, 4}
    # workflow lancé mais conference.json pas encore là : les articles de conférence de Marca/AS attendent le direct, les
    # autres nouvelles partent (la conférence n'a pas forcément commencé)
    con.execute("UPDATE posts SET typefully = NULL, statut = 'a_envoyer'")
    c.session_recente, calendrier.direct_actif = (lambda utc=None: None), (lambda w="", inconnu=False: True)
    assert t.vers_typefully(con, {}, None) == 1
    assert {r[0] for r in con.execute("SELECT article_id FROM posts WHERE typefully = '1'")} == {4}
    con.execute("UPDATE posts SET typefully = NULL, statut = 'a_envoyer'")
    # attente de la conférence (avant-match) : Marca/AS laissés au direct, les autres nouvelles partent ; un article jugé
    # hors conférence par le direct (interview télé) part aussi par le passage normal
    calendrier.direct_actif = lambda w="", inconnu=False: True  # le workflow tourne, mais conference.json dit « en attente » : pas de rétention
    c.session_recente = lambda utc=None: {"journal": None, "liens": [], "vus": ["a1"], "fini": False}
    c.en_direct = lambda utc=None: False
    t.vers_typefully(con, {}, None)
    assert {r[0] for r in con.execute("SELECT article_id FROM posts WHERE typefully = '1'")} == {3, 4}, \
        "El País (4) et l'interview AS hors conférence (3) partent ; Marca (1, 2) attend le direct"
    # récapitulatif de la conférence d'après-match tiré du direct de Marca (28 nov.) : conférence suivie sur AS, il n'est pas
    # écarté ; retenu pendant le direct, il part après, comme celui du club
    con.execute("UPDATE posts SET typefully = 'x'")  # le reste est déjà parti
    con.execute("INSERT INTO articles VALUES (5, 'actus', 'conference', 'Marca', 'https://www.marca.com/x-directo.html#link-2', 't', NULL, NULL)")
    con.execute("INSERT INTO posts (article_id, tweet, statut, date) VALUES (5, ?, 'a_envoyer', '2026-11-23T12:00:00')",
                ("🎙️ مؤتمر مورينيو | «ركلة الجزاء صعبة من مقاعد البدلاء»\n\n(ماركا)",))
    calendrier.direct_actif = lambda w="", inconnu=False: False
    c.session_recente = lambda utc=None: {"journal": "AS", "liens": [], "fini": False}
    c.en_direct = lambda utc=None: True
    t.vers_typefully(con, {}, None)
    assert con.execute("SELECT typefully FROM posts WHERE article_id = 5").fetchone()[0] is None, "retenu, pas écarté"
    c.session_recente = lambda utc=None: {"journal": "AS", "liens": [], "fini": True}
    c.en_direct = lambda utc=None: False
    t.vers_typefully(con, {}, None)
    assert con.execute("SELECT typefully FROM posts WHERE article_id = 5").fetchone()[0] == "1", "parti après le direct"
    # 6 déc. : récapitulatif vu avant le lancement du direct d'après-match (17:31 / 17:33) : il attend le direct
    con.execute("UPDATE posts SET typefully = NULL WHERE article_id = 5")
    c.session_recente = lambda utc=None: None
    c.recap_attend_direct = lambda utc=None: True
    t.vers_typefully(con, {}, None)
    assert con.execute("SELECT typefully FROM posts WHERE article_id = 5").fetchone()[0] is None, "attend le direct pas encore lancé"
    c.recap_attend_direct = lambda utc=None: False
    t.vers_typefully(con, {}, None)
    assert con.execute("SELECT typefully FROM posts WHERE article_id = 5").fetchone()[0] == "1"
    # déclaration d'un joueur après le match (« 🗣️ بعد المباراة », choix du 28 nov.) : jamais retenue par le direct
    con.execute("INSERT INTO articles VALUES (6, 'actus', 'info', 'AS', 'https://as.com/valverde', 't', NULL, NULL)")
    con.execute("INSERT INTO posts (article_id, tweet, statut, date) VALUES (6, ?, 'a_envoyer', '2026-11-23T12:00:00')",
                ("🗣️ بعد المباراة | فالفيردي: «لم نكن في مستوانا»",))
    c.session_recente = lambda utc=None: {"journal": "AS", "liens": [], "fini": False}
    c.en_direct = lambda utc=None: True
    t.vers_typefully(con, {}, None)
    assert con.execute("SELECT typefully FROM posts WHERE article_id = 6").fetchone()[0] == "1", "partie pendant le direct"
    # conférence de l'adversaire (Matarazzo sur Marca, 1er déc.) pendant celle du Real suivie sur AS : retenue, jamais écartée
    con.execute("INSERT INTO articles VALUES (7, 'actus', 'conference', 'Marca', 'https://www.marca.com/futbol/real-sociedad/matarazzo', 't', NULL, NULL)")
    con.execute("INSERT INTO posts (article_id, tweet, statut, date) VALUES (7, ?, 'a_envoyer', '2026-12-01T13:52:00')",
                ("🗣️ ريال سوسيداد | ماتارازو: «تحتاج إلى أداء بأعلى مستوى»",))
    c.session_recente = lambda utc=None: {"journal": "AS", "liens": [], "fini": False}
    t.vers_typefully(con, {}, None)
    assert con.execute("SELECT typefully, statut FROM posts WHERE article_id = 7").fetchone()[:] == (None, "a_envoyer"), "retenue"
    c.session_recente, c.en_direct = (lambda utc=None: {"journal": "AS", "liens": [], "fini": True}), (lambda utc=None: False)
    t.vers_typefully(con, {}, None)
    assert con.execute("SELECT typefully FROM posts WHERE article_id = 7").fetchone()[0] == "1", "partie après le direct"
    # « ✅ رسميًا » venu de la presse (arbitre désigné, Defensa Central, 1er déc.) : publié en « 📰 خبر », plus bloqué
    con.execute("INSERT INTO articles VALUES (8, 'actus', 'info', 'Defensa Central', 'https://defensacentral.com/arbitro', 't', NULL, NULL)")
    con.execute("INSERT INTO posts (article_id, tweet, statut, date) VALUES (8, ?, 'a_envoyer', '2026-12-01T14:00:00')",
                ("✅ رسميًا | ديفينسا سنترال | سانشيز مارتينيز حكمًا للمباراة",))
    del envois[:]
    t.vers_typefully(con, {}, None)
    assert con.execute("SELECT typefully, statut FROM posts WHERE article_id = 8").fetchone()[:] == ("1", "immédiat"), "plus bloqué"
    assert envois[-1]["platforms"]["x"]["posts"][0]["text"].startswith("📰 خبر | ديفينسا سنترال | سانشيز"), envois[-1]
finally:
    (t.typefully_api, t.reglage, c.session_recente, c.en_direct, calendrier.direct_actif, t.images_thread, t.telecharger_image,
     t.typefully_image, t.visuel_liste, t.visuel_onze, c.recap_attend_direct) = vrais
print("OK passage pendant le direct")

# recap_attend_direct : de l'heure de lancement du direct d'après-match à la fin d'une session lancée depuis
_vrais_ad = (c.debut_apres_match, c.session_recente)
try:
    _t = datetime(2026, 12, 6, 17, 13)
    c.debut_apres_match = lambda utc: _t
    c.session_recente = lambda utc=None: None
    assert c.recap_attend_direct(_t), "direct pas encore lancé"
    c.session_recente = lambda utc=None: {"debut": "2026-12-06T17:14:00", "fini": False}
    assert c.recap_attend_direct(_t), "direct en cours"
    c.session_recente = lambda utc=None: {"debut": "2026-12-06T17:14:00", "fini": True}
    assert not c.recap_attend_direct(_t), "direct fini"
    c.session_recente = lambda utc=None: {"debut": "2026-12-06T09:00:00", "fini": True}
    assert c.recap_attend_direct(_t), "la session du matin ne compte pas"
    c.debut_apres_match = lambda utc: None
    assert not c.recap_attend_direct(_t), "hors fenêtre du direct d'après-match"
finally:
    c.debut_apres_match, c.session_recente = _vrais_ad
print("OK récapitulatif après le direct")

# reponses : conférence publiée d'un bloc par Marca, découpée par question (deux formes vues les 21 nov. et 6 déc.)
assert c.reponses('Mourinho , en rueda de prensa, sobre la roja: "Justa".\n\nSegunda parte: "Superequipo".\n\n"Y otra frase".') == [
    ("Mourinho , en rueda de prensa, sobre la roja", '"Justa".'), ("Segunda parte", '"Superequipo".\n\n"Y otra frase".')]
assert c.reponses('La rueda de prensa de Mourinho:\nLa dificultad del parón\n"Es difícil".\n"Puntos de oro".\nVinicius titular\n"El martes".\nComentarios') == [
    ("La dificultad del parón", '"Es difícil".\n\n"Puntos de oro".'), ("Vinicius titular", '"El martes".')]
print("OK réponses d'un bloc de Marca")

# commun.pousser : fichier d'état poussé même si un autre workflow a poussé entre-temps (pull --rebase), sinon False sans planter
import subprocess
import tempfile
from pathlib import Path

import commun
with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    g = lambda cwd, *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=cwd, capture_output=True, check=True)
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
        g(d / "b", "commit", "-q", "--allow-empty", "-m", "base")  # branche locale existante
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
