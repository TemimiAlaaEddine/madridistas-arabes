"""Tests de commandes.py (boutons de la carte « Match » du tableau de bord) : paramètres vérifiés avant tout lancement,
analyse relancée sans doublon ; et la consigne d'apres_match.py."""
import json
import sys
import tempfile
from pathlib import Path

import apres_match
import commandes as c

sys.stdout.reconfigure(encoding="utf-8")

CLE = "Real Madrid vs Alavés | 2026-11-28"
lances = []
vrais = (c.SUIVI, c.cles_connues)
with tempfile.TemporaryDirectory() as tmp:
    try:
        c.SUIVI = Path(tmp) / "suivi_matchs.json"
        c.cles_connues = lambda: {CLE}
        lanceur = lambda *a: lances.append(a)  # noqa: E731

        # relances : paramètres au bon format, sinon refus sans rien lancer
        assert "Direct de conférence lancé" in c.executer("Relancer : conférence", "heure: 2026-11-28T22:10:37", lanceur)
        assert lances[-1] == ("conference_direct.yml", "-f", "journal=auto", "-f", "heure=2026-11-28T22:10:37")
        assert "Suivi du match relancé" in c.executer("Relancer : match", "debut: 2026-11-28T20:00:00", lanceur)
        assert lances[-1] == ("suivi_direct.yml", "-f", "debut=2026-11-28T20:00:00")
        n = len(lances)
        for titre, corps in (("Relancer : conférence", "heure: 22h10; rm -rf /"), ("Relancer : match", ""),
                             ("Relancer : analyse", "match: Barça vs Real Madrid | 2026-10-26"), ("Supprime tout", "")):
            try:
                c.executer(titre, corps, lanceur)
                raise AssertionError(f"accepté : {titre} {corps}")
            except ValueError:
                pass
        assert len(lances) == n, "un refus ne lance rien"

        # relance de l'analyse : essais remis à zéro ; refus si elle est déjà faite
        suivi = {CLE: {"fait": False, "essais": 3, "dernier": "2026-11-28T23:30", "resultat": "! délai"}}
        c.SUIVI.write_text(json.dumps(suivi), encoding="utf-8")
        assert "Analyse relancée" in c.executer("Relancer : analyse", f"match: {CLE}", lanceur) and lances[-1] == ("apres_match.yml",)
        s = json.loads(c.SUIVI.read_text(encoding="utf-8"))[CLE]
        assert s["essais"] == 0 and "dernier" not in s
        s["fait"], s["joueurs"] = True, {"fait": False, "essais": 5, "dernier": "2026-11-28T23:30"}
        c.SUIVI.write_text(json.dumps({CLE: s}), encoding="utf-8")
        c.executer("Relancer : analyse", f"match: {CLE}", lanceur)  # analyse faite, tweets joueurs ratés : eux seuls repartent
        s = json.loads(c.SUIVI.read_text(encoding="utf-8"))[CLE]
        assert s["joueurs"] == {"fait": False, "essais": 0} and s["fait"]
        s["joueurs"]["fait"] = True
        c.SUIVI.write_text(json.dumps({CLE: s}), encoding="utf-8")
        try:
            c.executer("Relancer : analyse", f"match: {CLE}", lanceur)
            raise AssertionError("analyse déjà faite relancée")
        except ValueError:
            pass
    finally:
        c.SUIVI, c.cles_connues = vrais
print("OK commandes")

# consigne de l'analyse : observations de l'utilisateur jointes
m = {"match": "Real Madrid vs Alavés", "debut": "2026-11-28T20:00:00", "heure_fixee": True}
sans = apres_match.message(m, "STATS")
assert "Fil du match, déjà lu" not in sans
avec = apres_match.message(m, "STATS", "Diomande a tout changé à gauche.")
assert "Diomande a tout changé à gauche." in avec and avec.startswith(sans)
print("OK consigne d'analyse")
