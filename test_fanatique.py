"""Tests du module fanatique (P3) : contrôle des chiffres (fanatique.py) et séparation d'avec le ton journalistique."""
import sqlite3
import sys

import fanatique as f
import threads as t

sys.stdout.reconfigure(encoding="utf-8")

# chiffres arabes ou latins, virgule ou point décimal ; hashtags ignorés
assert f.nombres("سجّل ٢ هدفين بـ٠٫٥٦ و 3,4 xG في الدقيقة 66") == ["2", "0.56", "3.4", "66"]
ref = {0.081939779222012, 66.0, 0.78, 7.0, 15.0}
assert f.present("0.08", ref) and f.present("66", ref) and f.present("78", ref), "arrondi à la précision du tweet, ratio en %"
assert not f.present("0.09", ref) and not f.present("237", ref)
assert f.a_verifier("⭐ أداء | جود\n\nهدف بقيمة 0.08 في الدقيقة 66، و237 تمريرة!\n\n#بيلينغهام_2026 #ريال_مدريد", ref) == ["237"]
print("OK chiffres")

# Sofascore : stats et xG des tirs, jamais les positions ni les identifiants
sofa = {"shotmap": [{"xg": 0.08, "xgot": 0.31, "playerCoordinates": {"x": 12.3, "y": 45.6}, "id": 999, "player": {"id": 123}}],
        "statistics": {"statistics": [{"value": 54, "home": "54%"}]}}
assert sorted(f.valeurs(sofa)) == [0.08, 0.31, 54.0]
# fichiers de scripts/ : un tweet suffit (/joueur), lignes d'image retirées
fichier = "# عنوان\nسياق\n\n---\n⭐ أداء | غولر\n\nنص\n[photo: matchs/x/photos/01.jpg]\n\n## Préparation\n- 3 passes clés"
assert f.tweets_du_fichier(fichier) == ["⭐ أداء | غولر\n\nنص"]
assert f.joueurs_cites(["⭐ أداء | غولر\n\n#غولر #ريال_مدريد"]) == [k for k, p in f.CONFIG["personnes"].items() if p["nom"].endswith("غولر")]
analyse = ("# ت\n---\n🧠 قراءة | فوز 5-0\n\nسجل في الدقيقة 51 بعد 8 تسديدات من 10 هجمات\n---\n🔹 رأي\n\nفاز بتسعة صراعات من أربعة عشر\n\n"
           "مرر 195 بعد 127 وسدد 3 مرات\n\n▪️ 1\n▪️ 2\n▪️ 3\n\n## x\n1 2 3")
assert [n for n, _ in f.trop_de_chiffres(analyse)] == [3], "score, minute, comparaison et liste admis"
durees = "# ت\n---\nعبر 4 مرات في 19 دقيقة، بعدما عبر 15 مرة في الدقائق الـ38 السابقة\n\nسدد 4 مرات في 9 دقائق ومرر 12 كرة من 20"
assert [n for n, _ in f.trop_de_chiffres(durees)] == [3], "une comparaison garde ses durées"
print("OK référence et fichiers")

# séparation : le ton fanatique (« ⭐ ») n'entre jamais dans le passage journalistique
con = sqlite3.connect(":memory:")
t.connexion_posts(con)
assert "ton fanatique dans une publication journalistique" in t.controler_post(con, 1, "⭐ مدريديستا | ماركا | الملكي لا يُهزم")
assert "ton fanatique dans une publication journalistique" not in t.controler_post(con, 1, "📰 خبر | ماركا | مبابي يعود")
print("OK séparation")
