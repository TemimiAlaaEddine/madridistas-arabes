"""Classement UEFA : lecture de la réponse et recherche d'un adversaire. Usage : python test_uefa.py"""
import uefa

_m = lambda pos, pays, total, national, *noms: {"member": dict(zip(("displayName", "internationalName", "displayOfficialName"), noms), countryCode=pays),
                                                "overallRanking": {"position": pos, "totalPoints": total, "nationalAssociationPoints": national}}
d = uefa.classement({"data": {"members": [
    _m(112, "ESP", 5.25, 17.9, "Getafe", "Getafe CF", "Getafe CF"), _m(3, "ESP", 132.5, 17.9, "Real Madrid", "Real Madrid CF", "Real Madrid C.F."),
    _m(5, "ITA", 121, 19, "Inter", "FC Internazionale Milano", "FC Internazionale Milano"), _m(11, "ESP", 97.75, 17.9, "Atleti", "Atlético de Madrid", "Club Atlético de Madrid"),
    _m(43, "ESP", 54, 17.9, "Real Sociedad", "Real Sociedad de Fútbol", "Real Sociedad de Fútbol"), _m(201, "AND", 9, 2, "Inter Escaldes", "Inter Club d'Escaldes", "Inter Club d'Escaldes")]}})
for club, attendu in {"atletico-madrid": 97.75, "Inter": 121, "real-sociedad": 54, "Getafe": 17.9, "elche": 17.9}.items():
    assert uefa.points(club, d) == attendu, (club, uefa.points(club, d))
print("OK uefa")
