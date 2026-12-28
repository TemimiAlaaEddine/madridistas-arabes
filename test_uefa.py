"""Classement UEFA : lecture de la réponse et recherche d'un adversaire. Usage : python test_uefa.py"""
import uefa

_m = lambda pos, pays, total, national, *noms: {"member": dict(zip(("displayName", "internationalName", "displayOfficialName"), noms), countryCode=pays),
                                                "overallRanking": {"position": pos, "totalPoints": total, "nationalAssociationPoints": national}}
d = uefa.classement({"data": {"members": [
    _m(112, "ESP", 5.25, 17.9, "Getafe", "Getafe CF", "Getafe CF"), _m(3, "ESP", 132.5, 17.9, "Real Madrid", "Real Madrid CF", "Real Madrid C.F."),
    _m(5, "ITA", 121, 19, "Inter", "FC Internazionale Milano", "FC Internazionale Milano"), _m(11, "ESP", 97.75, 17.9, "Atleti", "Atlético de Madrid", "Club Atlético de Madrid"),
    _m(43, "ESP", 54, 17.9, "Real Sociedad", "Real Sociedad de Fútbol", "Real Sociedad de Fútbol"), _m(201, "AND", 9, 2, "Inter Escaldes", "Inter Club d'Escaldes", "Inter Club d'Escaldes"),
    _m(300, "GIB", 3, 1, "Europa", "Europa FC", "Europa FC")]}})
for club, espagnol, attendu, clair in [("atletico-madrid", True, 97.75, "UEFA 98 points, moyen"), ("Inter", False, 121, "UEFA 121 points, grand"),
                                       ("real-sociedad", True, 54, "UEFA 54 points, moyen"), ("Getafe", True, 17.9, "UEFA 18 points, petit"),
                                       ("elche", True, 17.9, "pas classé à l'UEFA"), ("Europa", True, 17.9, "pas classé à l'UEFA")]:
    assert uefa.points(club, espagnol, d) == attendu, (club, uefa.points(club, espagnol, d))
    assert uefa.force(club, espagnol, d) == clair, (club, uefa.force(club, espagnol, d))

# panne ou réponse vide : fichier gardé, avertissement rendu à la revue
avant = uefa.FICHIER.read_bytes()
for reponse in ("{}", "pas du JSON", '{"data": null}'):
    uefa.lire_page = lambda url: reponse
    assert uefa.actualiser().startswith("⚠️") and uefa.FICHIER.read_bytes() == avant, reponse
print("OK uefa")
