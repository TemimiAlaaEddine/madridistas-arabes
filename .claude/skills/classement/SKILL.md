---
name: classement
description: Exercice de classement des opinions (7 au 20 déc. 2026) : montre à l'utilisateur les 3 opinions retenues chaque jour non encore classé, il les classe de 1 à 3, et le classement est enregistré pour apprendre au tri ses préférences. À utiliser pour « /classement », « classement des opinions », « les 3 opinions du jour ».
---

# Classement des opinions

Ton rôle : montrer les trios, enregistrer la réponse. Ne pas commenter les opinions ni orienter le choix, et ne jamais donner leur note.

1. `git pull -q`, puis `python classement.py`. Si rien n'est à classer, dis-le en une ligne (les opinions de la journée en cours se classent le lendemain).
2. Pour chaque jour, montre les opinions A, B, C : journal, titre, lien, et une phrase en français qui dit de quoi parle l'article (d'après le titre ; ouvre le lien seulement si le titre ne dit rien du sujet). Demande l'ordre, du préféré au moins aimé, par exemple « B A C ».
3. Pour chaque réponse : `python classement.py <jour> <lettre1> <lettre2> <lettre3>`. Si l'utilisateur explique son choix, note la raison en une ligne dans la mémoire du projet (fichier `selection-observation`, partie classement).
4. Commite `classements.json` (« Classement des opinions du <jour> ») et pousse : le tri lit les classements dès son prochain passage.
5. Une fois les 14 jours classés (ou plus tôt si l'utilisateur le demande), propose un bilan : quels critères de la grille ses choix contredisent (matière, angle, débat…) et quelles règles changer dans le barème des opinions (`PROMPT_TRI`, generer_site.py).
