"""File de la Page Facebook quand Facebook refuse : un article refusé ne retient plus les autres (28 nov. : Page bloquée 4 h,
6 déc. : 10 h), et une panne de toute la Page ne perd aucun article."""
import io
import sqlite3
import sys
import urllib.error
from datetime import timedelta

import threads as t

sys.stdout.reconfigure(encoding="utf-8")
# vrais textes de Facebook aux deux blocages : le premier se disait « temporaire »
ILLISIBLE = '{"error":{"message":"Missing or invalid image file","type":"OAuthException","code":324,"error_subcode":2069019,"is_transient":true}}'
TROP_LOURDE = '{"error":{"message":"Invalid parameter","type":"OAuthException","code":100,"error_subcode":1366046,"is_transient":false}}'
JETON = '{"error":{"message":"Error validating access token: Session has expired","type":"OAuthException","code":190}}'

con = sqlite3.connect(":memory:")
con.row_factory = sqlite3.Row
con.execute("CREATE TABLE articles (id INTEGER PRIMARY KEY, lien, titre_original, titres_fb, section, mode, date, image, journal, auteur)")
t.connexion_page(con)
t.connexion_posts(con)
t.CONFIG.update(facebook_page_token="j", facebook_page_id="42")
t.calendrier.lire_matchs = list  # aucun match : pas de signature de la peña
t.commenter = lambda *a: None
heure, envois = t.maintenant(), []
t.maintenant = lambda: heure


def facebook(page, envoi, champs, jeton):
    """Facebook simulé : refus(envoi, nom) donne le texte de l'erreur, "" s'il publie, None s'il ne répond pas."""
    nom = (champs["url"] if envoi == "photos" else champs["link"]).rsplit("/", 1)[-1]
    envois.append(f"{envoi} {nom}")
    texte = refus(envoi, nom)
    if texte is None:
        raise TimeoutError("timed out")
    if texte:
        raise urllib.error.HTTPError("", 400, "Bad Request", {}, io.BytesIO(texte.encode()))
    return {"id": f"42_{len(envois)}"}


def passage(*noms):
    """Un passage, 10 minutes après le précédent, avec ces nouveaux articles : les envois faits à Facebook."""
    global heure
    heure += timedelta(minutes=10)
    envois.clear()
    for nom in noms:
        con.execute("INSERT INTO articles VALUES (NULL, ?, '', ?, 'actus', 'info', ?, ?, 'AS', '')",
                    (f"https://ex.com/{nom}", '{"fr": "%s"}' % nom, heure.isoformat(timespec="seconds"), f"https://img.com/{nom}"))
    t.vers_page(con)
    return envois[:]


def etat(nom):
    return con.execute("SELECT post FROM page_facebook p JOIN articles a ON a.id = article_id WHERE lien = ?", (f"https://ex.com/{nom}",)).fetchone()[0]


def panne():
    return con.execute("SELECT n FROM echecs WHERE envoi = 'Page Facebook'").fetchone()


t.graph_publier = facebook

# photo refusée : le suivant part dans le même passage ; elle repasse après lui, puis l'article part sans elle
for texte, ko, suivant, dernier in ((ILLISIBLE, "Courtois", "Vinicius", "Militao"), (TROP_LOURDE, "Bellingham", "Carvajal", "Alaba")):
    refus = lambda envoi, nom: texte if (envoi, nom) == ("photos", ko) else ""  # noqa: E731
    assert passage(ko, suivant) == [f"photos {ko}", f"photos {suivant}"], envois
    assert etat(ko) == f"refusé : HTTP Error 400: Bad Request {texte}" and etat(suivant) == "42_2" and not panne()
    assert ko not in str([r[0] for r in con.execute(f"SELECT lien FROM articles WHERE id IN (SELECT article_id FROM page_facebook WHERE {t.PUBLIES_FB})")])
    assert passage(dernier) == [f"photos {dernier}", f"photos {ko}", f"feed {ko}"] and etat(ko) == "42_3", envois
print("OK photo refusée")

# refusé même sans photo alors que les autres passent : il sort de la file, avec la raison, et la Page n'est pas en panne
refus = lambda envoi, nom: TROP_LOURDE if nom == "Modric" else ""  # noqa: E731
assert passage("Modric", "Kroos") == ["photos Modric", "photos Kroos"]
assert passage() == ["photos Modric", "feed Modric"] and etat("Modric").startswith("bloqué : HTTP Error 400") and not panne()
assert passage() == []
print("OK article refusé pour de bon")

# jeton expiré : rien ne passe, un seul article essayé par passage, chacun son tour ; l'alerte part au 3e, rien n'est perdu et
# tout part avec sa photo dès que la Page remarche
refus = lambda envoi, nom: JETON  # noqa: E731
assert passage("Mbappe", "Rodrygo") == ["photos Mbappe", "photos Rodrygo"]
assert passage() == ["photos Mbappe", "feed Mbappe"] and t.alertes(con) == ""
assert passage() == ["photos Rodrygo", "feed Rodrygo"] and "en échec depuis 3 passages" in t.alertes(con)
refus = lambda envoi, nom: ""  # noqa: E731
assert passage("Huijsen") == ["photos Huijsen", "photos Mbappe", "photos Rodrygo"] and not panne(), envois
print("OK Page en panne")

# après une panne, un article refusé pour de bon ne retient pas celui qui attend derrière lui, même sans rien de nouveau
refus = lambda envoi, nom: JETON  # noqa: E731
passage("Tchouameni", "Camavinga")
refus = lambda envoi, nom: TROP_LOURDE if nom == "Tchouameni" else ""  # noqa: E731
assert passage() == ["photos Tchouameni", "feed Tchouameni"]
assert passage() == ["photos Camavinga", "photos Tchouameni", "feed Tchouameni"], envois
assert etat("Camavinga") == "42_1" and etat("Tchouameni").startswith("bloqué : ") and not panne()
print("OK chacun son tour")

# aucune réponse pour une photo (serveur du journal trop lent) : même règle
refus = lambda envoi, nom: None if (envoi, nom) == ("photos", "Valverde") else ""  # noqa: E731
assert passage("Valverde", "Guler") == ["photos Valverde", "photos Guler"] and etat("Valverde").startswith("refusé : timed out")
assert passage() == ["photos Valverde", "feed Valverde"] and etat("Valverde") == "42_2" and not panne()
print("test_page : OK")
