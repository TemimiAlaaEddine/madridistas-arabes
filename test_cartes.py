"""Tests de cartes.py : liste lue sur la page du club, noms courts du club, numéros, joueur en vedette, classement Sofascore."""
from datetime import datetime

import cartes

# page de convocation du club (5 déc.) : la liste lue dans « articleBody », jamais dans le reste de la page (Florentino sur la
# carte le 8 déc.) ; « Á. Carreras » et « Vini Jr. » ont un point au milieu de la liste
page = (r'<p>Porteros: Menú, Entradas y Tienda.</p><script type="application/ld+json">{"@type":"NewsArticle","articleBody":"Esta es la '
        r'\"convocatoria\" (Dazn).\n\nCONVOCATORIA DEL REAL MADRID:\n Porteros: Courtois, Lunin y Mestre.\n'
        r"Defensas: Militão, Huijsen, Trent, Cucurella, Á. Carreras, Rüdiger, Mendy y Dumfries.\n"
        r"Centrocampistas: Bellingham, Camavinga, Valverde, Tchouameni, Arda Güler, Bernardo y Thiago.\n"
        r'Delanteros: Vini Jr., Endrick, Mbappé, C. Espí, Brahim y Yan Diomande.","publisher":{"name":"Real Madrid"}}</script>'
        "<p>Florentino Pérez, operado de una rotura del tendón de Aquiles.</p>")
postes = cartes.convocation(page)
assert [p for p, _ in postes] == ["حراسة المرمى", "الدفاع", "الوسط", "الهجوم"]
assert [len(n) for _, n in postes] == [3, 8, 7, 6], postes
assert "Á. Carreras" in postes[1][1] and postes[3][1][0] == "Vini Jr." and postes[3][1][-1] == "Yan Diomande"

# noms courts du club -> noms complets de config.json et numéros (Mestre 26 et Pitarch 27, confirmés le 8 déc.)
attendus = {"Vini Jr.": 7, "Á. Carreras": 18, "Thiago": 27, "C. Espí": 19, "Bernardo": 20, "Trent": 12, "Mestre": 26,
            "Tchouameni": 14, "Brahim": 21}
assert {n: cartes.numero(n) for n in attendus} == attendus
assert cartes.numero("Joueur Inconnu") == ""  # pas dans config.json : sans numéro, signalé dans le journal
assert cartes.meme_joueur("Alexander-Arnold", "Trent Alexander-Arnold") and not cartes.meme_joueur("Mendy", "Ferland Mbappé")
assert cartes.portrait("Vinícius Júnior").name == "Vinícius.png" and cartes.portrait("Sergio Mestre") is None

# classement Sofascore : note, puis minutes ; sans note (entré trop tard) : absent
compos = {"home": {"players": [
    {"player": {"name": "Arda Güler"}, "statistics": {"rating": 9.9, "minutesPlayed": 80}},
    {"player": {"name": "Dean Huijsen"}, "statistics": {"rating": 7.8, "minutesPlayed": 60}},
    {"player": {"name": "Antonio Rüdiger"}, "statistics": {"rating": 7.8, "minutesPlayed": 90}},
    {"player": {"name": "Endrick"}, "statistics": {"minutesPlayed": 4}}]}, "away": {"players": []}}
assert cartes.notes_sofascore(compos, True) == [["Arda Güler", 9.9, 80], ["Antonio Rüdiger", 7.8, 90], ["Dean Huijsen", 7.8, 60]]

# vedette : le 4e du dernier match analysé ; absent de la liste ou sans portrait : le suivant ; au bout : les 3 premiers
notes = [[n, 9 - i, 90] for i, n in enumerate(["Arda Güler", "Vinícius Júnior", "Eduardo Camavinga", "Antonio Rüdiger",
                                                 "Dean Huijsen", "Sergio Mestre"])]
suivi = {"Real Madrid vs Real Sociedad | 2026-12-02": {"notes": notes}, "Real Madrid vs PSV | 2026-11-24": {"notes": [["Endrick", 9, 90]]}}
tous = [n for n, *_ in notes]
assert cartes.vedette(tous, suivi).name == "Rüdiger.png"  # le plus récent, 4e
assert cartes.vedette([n for n in tous if n != "Antonio Rüdiger"], suivi).name == "Huijsen.png"  # 4e absent : 5e
assert cartes.vedette(["Arda Güler", "Vinícius Júnior", "Sergio Mestre"], suivi).name == "Vinícius.png"  # Mestre sans portrait
assert cartes.vedette(tous, {}) is None and cartes.vedette(["Thiago"], suivi) is None

assert cartes.absents_du_tweet("📝 القائمة | ...\n\n▪️ الغائبون: كوناتي، أسينسيو، رودريغو\n\n#ريال_مدريد") == [("الغائبون", ["كوناتي", "أسينسيو", "رودريغو"])]
groupes = cartes.absents_du_tweet("📝 القائمة | مبابي خارج القائمة: راحة\n\n▪️ المصابون: أسينسيو، رودريغو\n▪️ الموقوفون: تشواميني\n▪️ خارج القائمة: ميندي")
assert groupes == [("المصابون", ["أسينسيو", "رودريغو"]), ("الموقوفون", ["تشواميني"]), ("خارج القائمة", ["ميندي"])]  # même texte que le tweet
assert cartes.date_ar(datetime(2026, 12, 9, 20, 0)) == "الأربعاء 9 ديسمبر <i>|</i> 23:00 بتوقيت مكة"
assert cartes.LIGUES[42] == "c1" and set(cartes.LIGUES.values()) <= set(cartes.THEMES)

# carte de la liste : un seul grand emblème (blason du Real en filigrane seulement avec les étoiles de la C1), jamais « 🚨 عاجل »
m = {"theme": "liga", "real": "data:r", "adverse": "", "ligue": "", "adv": "أرسنال", "competition": "الليغا", "date": "x", "stade": ""}
html = cartes.html_liste(m, [("حراسة المرمى", [(1, "كورتوا")])], [], None)
assert "<b>المصابون:</b> أسينسيو · رودريغو <b>الموقوفون:</b> تشواميني" in cartes.html_liste(m, [], groupes, None) and 'class="absents"' not in html
assert 'class="filigrane"' not in html and "عاجل" not in html and "1 لاعبًا" in html
assert 'class="filigrane"' in cartes.html_liste({**m, "theme": "c1"}, [("حراسة المرمى", [(1, "كورتوا")])], [], None)
# tableau jusqu'à la finale (8es de la C1) : moitié du Real d'abord, ordre des drawOrder ; incomplet ou sans le Real : None
def _m(o, a, b, tbd=False):
    return {"drawOrder": o, "homeTeamId": a, "awayTeamId": b, "tbdTeam1": tbd, "tbdTeam2": False}
huit = [_m(o, 100 + 2 * o, 101 + 2 * o) for o in range(8, 0, -1)]
huit[2] = _m(6, 8633, 999)  # le Real dans la moitié des matchs 5-8
po = {"rounds": [{"stage": "1/8", "matchups": huit},
                 {"stage": "final", "matchups": [{"matches": [{"status": {"utcTime": "2027-05-29T19:00:00Z"}}]}]}]}
(moi, autre), finale = cartes.tableau(po)
assert moi == [110, 111, 8633, 999, 114, 115, 116, 117] and autre[:2] == [102, 103] and finale == datetime(2027, 5, 29, 19)
assert cartes.tableau({"rounds": [{"stage": "1/8", "matchups": huit[:7]}]}) is None  # 8es pas encore tous tirés
assert cartes.tableau({"rounds": [{"stage": "1/8", "matchups": [_m(1, 1, 2, tbd=True)] + huit[1:]}]}) is None
assert cartes.tableau({"rounds": [{"stage": "1/8", "matchups": [_m(o, 10 * o, 10 * o + 1) for o in range(1, 9)]}]}) is None  # sans le Real
html = cartes.html_tableau((moi, autre), {i: "data:x" for i in moi + autre}, "data:l", "29 مايو")
assert html.count('<img class="b') == 16 and html.count('class="b real"') == 1 and "عاجل" not in html and 'class="filigrane"' not in html
print("OK cartes")

# carte de la liste (8 déc.) : page d'un journal ou page du club illisible -> pas de carte ; page du club -> carte
import tempfile
import commun
from datetime import timedelta
club = "https://www.realmadrid.com/es-ES/noticias/futbol/primer-equipo/convocatorias/convocatoria-del-real-madrid-frente-al-arsenal-08-12-2026"
_lire, _prochain, _rendre, _entete, _vedette = commun.lire_page, cartes.prochain_match, cartes.rendre, cartes.entete_match, cartes.vedette
try:
    cartes.prochain_match = lambda: datetime(2026, 12, 9, 20)
    cartes.rendre, cartes.entete_match, cartes.vedette = (lambda html, png: png), (lambda d: m), (lambda noms: None)
    lus = []
    commun.lire_page = lambda u: lus.append(u) or page
    assert cartes.liste_du_club("https://www.marca.com/futbol/real-madrid/2026/12/08/lista-convocados.html") is None
    assert lus == []  # page d'un journal : pas même lue
    for refus in (page.replace("articleBody", "autre"), page.replace("Centrocampistas:", "Medios:")):  # page du club changée : pas de carte
        commun.lire_page = lambda u: refus
        assert cartes.liste_du_club(club) is None
    commun.lire_page = lambda u: page.replace("Á. Carreras", "Álvaro")  # Carreras ou Leiva ? pas sûr : pas de carte, pas de faux absent
    assert cartes.liste_du_club(club) is None
    with tempfile.TemporaryDirectory() as d:
        commun.lire_page = lambda u: page
        assert cartes.image_liste(cartes.liste_du_club(club), "", d).name == "liste-20261209T2000.png"
    with tempfile.TemporaryDirectory() as d:  # jeunes du Castilla sans numéro connu, et un inconnu du Juvenil écrit comme dans le tweet
        commun.lire_page = lambda u: page.replace("Mendy", "Mendy, Fortea, D. Aguado, Mario Rivas, J. Nuevo")
        cartes.rendre = lambda html, png: html
        postes_c = cartes.liste_du_club(club)
        assert len(cartes.presents(postes_c)) == sum(len(n) for _, n in postes_c) - 1
        defense = "ميليتاو، هاوسن، أرنولد، كوكوريا، كاريراس، روديغر، ميندي، فورتيا، أغوادو، ريفاس، نويفو، دمفريز"
        html = cartes.image_liste(postes_c, f"📝 القائمة | ن\n\n▪️ الحراس: كورتوا، لونين، ميستري\n▪️ الدفاع: {defense}", d)
        assert '<b class="titre"></b><span>فورتيا' in html and '<b class="titre"></b><span>نويفو' in html and '33</b><span>ريفاس' in html
finally:
    commun.lire_page, cartes.prochain_match, cartes.rendre, cartes.entete_match, cartes.vedette = _lire, _prochain, _rendre, _entete, _vedette

# division de l'adversaire : lue sur FotMob, jamais devinée (18 déc.)
import fotmob
_vraie, _lues = fotmob.page, []
try:
    fotmob.page = lambda chemin: _lues.append(chemin) or {"fallback": {"team-189639": {"details": {"primaryLeagueName": "Primera Federación"}}}}
    assert cartes.division({"id": 189639, "name": "CE Europa"}) == "الدرجة الأولى للهواة" and _lues == ["/teams/189639/overview/ce-europa"]
    fotmob.page = lambda chemin: {"fallback": {"team-1": {"details": {"primaryLeagueName": "Liga inconnue"}}}}
    assert cartes.division({"id": 1, "name": "X"}) == ""
    fotmob.page = lambda chemin: (_ for _ in ()).throw(ValueError("vide"))
    assert cartes.division({"id": 1, "name": "X"}) == ""
finally:
    fotmob.page = _vraie
