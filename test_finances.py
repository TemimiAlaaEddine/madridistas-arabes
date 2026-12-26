"""Tests de finances.py : périodes, documents reconnus, créneaux hors des 24 h autour des matchs."""
import tempfile
from datetime import date, datetime
from pathlib import Path

import finances as f

# périodes : bornes comprises
assert not f.document(date(2027, 7, 9)) and f.document(date(2027, 7, 10)) and f.document(date(2027, 8, 15)) and not f.document(date(2027, 8, 16))
assert not f.document(date(2027, 11, 9)) and f.document(date(2027, 11, 10)) and f.document(date(2027, 12, 15)) and not f.document(date(2027, 12, 16))

# vrais liens du club
A = 'href="/es-ES/noticias/club/actualidad/'
c26 = A + 'el-real-madrid-cierra-la-temporada-2025-2026-con-los-mayores-ingresos-y-el-mayor-ebitda-de-su-historia-28-07-2026"'
c25 = A + 'noticia-real-madrid-ejercicio-economico-2025"'
pdf = '"/content/dam/x/00_documentos_asamblea_26/Informe%20Econ%C3%B3mico%202026.pdf"'
assert "28-07-2026\n" in f.a_signaler(date(2026, 7, 29), c26, "")[1]
assert f.a_signaler(date(2025, 7, 18), c25, "") and not f.a_signaler(date(2026, 7, 29), c25, "")  # celui de l'an dernier : ignoré
assert not f.a_signaler(date(2026, 7, 29), A + 'nuevo-patrocinador-29-07-2026" href="/x/ingresos"', "")
assert "2026.pdf" in f.a_signaler(date(2026, 11, 18), pdf, "")[1] and not f.a_signaler(date(2027, 11, 18), pdf, "")
assert not f.a_signaler(date(2026, 11, 18), pdf, "rapport économique 2025-2026 du club")  # déjà traité
assert not f.a_signaler(date(2027, 12, 12), "", "") and "introuvable" in f.a_signaler(date(2027, 12, 13), "", "")[0]
assert "introuvables" in f.a_signaler(date(2027, 8, 15), "", "")[0]

# créneaux : calendrier de janvier 2027 (Getafe, Europa, Levante, Málaga sans heure)
M = [{"debut": "2027-01-03T15:15:00", "heure_fixee": True}, {"debut": "2027-01-06T20:00:00", "heure_fixee": True},
     {"debut": "2027-01-09T20:00:00", "heure_fixee": True}, {"debut": "2027-01-17T00:00:00", "heure_fixee": False}]
c = f.creneaux(6, datetime(2027, 1, 4, 12), M, {datetime(2027, 1, 5, 17)})
assert c == [datetime(2027, 1, *x) for x in ((5, 10), (8, 10), (8, 17), (11, 10), (11, 17), (12, 10))], c
c = f.creneaux(10, datetime(2027, 1, 10, 23), M)
assert c[-1] == datetime(2027, 1, 15, 17), c  # veille de Málaga (heure inconnue) : exclue
try:
    f.creneaux(11, datetime(2027, 1, 10, 23), M)
    raise SystemExit("au-delà du dernier match connu : devait refuser")
except ValueError:
    pass
assert f.creneaux(1, datetime(2027, 1, 5, 9, 30), M) == [datetime(2027, 1, 5, 17)]  # moins d'une heure de marge

for fichier in (f.BASE / "scripts").glob("*-x-finances-*.md"):
    assert f.lire_tweet(fichier)[0].endswith("؟"), fichier

with tempfile.TemporaryDirectory() as tmp:  # envoi noté sans toucher au texte du tweet
    p = Path(tmp) / "x-finances-1-a.md"
    p.write_text("# titre\n\n---\n\nنص؟\n\n---\nsuite", encoding="utf-8")
    assert not f.deja_programme(p)
    f.noter(p, 42, datetime(2027, 1, 5, 17))
    x = p.read_text(encoding="utf-8")
    assert f.deja_programme(p) and "Typefully : 42, 2027-01-05 17:00 UTC" in x and x.endswith("\n---\n\nنص؟\n\n---\nsuite"), x
print("OK finances")
