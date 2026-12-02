"""Tests de commandes.py (boutons de la carte « Match » du tableau de bord) : paramètres vérifiés avant tout lancement,
observations notées pour l'analyse d'après-match, analyse relancée sans doublon ; et la consigne d'apres_match.py."""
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

        # observations : notées pour l'analyse ; trop tard une fois l'analyse partie
        assert "l'analyse en tiendra compte" in c.executer(f"Observations : {CLE}", "Diomande a tout changé à gauche.", lanceur)
        assert json.loads(c.SUIVI.read_text(encoding="utf-8"))[CLE]["observations"].endswith(" UTC] Diomande a tout changé à gauche.")
        # un 2e envoi s'ajoute au premier
        c.executer(f"Observations : {CLE}", "Vini éteint en 2e mi-temps.", lanceur)
        obs = json.loads(c.SUIVI.read_text(encoding="utf-8"))[CLE]["observations"]
        assert "Diomande" in obs and obs.endswith(" UTC] Vini éteint en 2e mi-temps.") and obs.count(" UTC] ") == 2
        # relance de l'analyse : essais remis à zéro, observations gardées ; refus si elle est déjà faite
        suivi = json.loads(c.SUIVI.read_text(encoding="utf-8"))
        suivi[CLE].update(essais=3, dernier="2026-11-28T23:30", resultat="! délai")
        c.SUIVI.write_text(json.dumps(suivi), encoding="utf-8")
        assert "Analyse relancée" in c.executer("Relancer : analyse", f"match: {CLE}", lanceur) and lances[-1] == ("apres_match.yml",)
        s = json.loads(c.SUIVI.read_text(encoding="utf-8"))[CLE]
        assert s["essais"] == 0 and "dernier" not in s and "Diomande" in s["observations"]
        s["fait"] = True
        c.SUIVI.write_text(json.dumps({CLE: s}), encoding="utf-8")
        try:
            c.executer("Relancer : analyse", f"match: {CLE}", lanceur)
            raise AssertionError("analyse déjà faite relancée")
        except ValueError:
            pass
        assert "elles n'y figureront pas" in c.executer(f"Observations : {CLE}", "Trop tard", lanceur)
    finally:
        c.SUIVI, c.cles_connues = vrais
print("OK commandes")

# consigne de l'analyse : observations de l'utilisateur jointes, à tester avec les données
m = {"match": "Real Madrid vs Alavés", "debut": "2026-11-28T20:00:00", "heure_fixee": True}
assert "Observations de l'utilisateur" not in apres_match.consigne(m)
avec = apres_match.consigne(m, "Diomande a tout changé à gauche.")
assert "« Diomande a tout changé à gauche. »" in avec and "Teste-les avec les données" in avec and avec.startswith(apres_match.consigne(m))
print("OK consigne d'analyse")
