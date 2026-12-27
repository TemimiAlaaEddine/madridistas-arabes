---
name: video
description: Vidéo d'analyse tactique du Real Madrid, animée en 2D comme à la télé, à partir des données et des photos d'un match, prête pour X. À utiliser pour « /video <idée> », « fais une vidéo sur ... », « anime ce but », « une vidéo du match contre ... ».
---

# Vidéo d'analyse (/video)

L'utilisateur donne une idée ; tu écris l'animation (une page canvas) et tu la filmes. Il publie lui-même. Sans idée, propose-en 3 tirées du dernier match.

Le but : une analyse tactique de football crédible, comprise du premier coup sur un téléphone. Mise en scène, couleurs, format, durée, rythme et son sont libres, choisis pour l'idée. Les vidéos de `videos/` montrent ce qui est possible ; elles ne sont pas un modèle à suivre.

Choix de l'utilisateur :
- 2D, pas de 3D.
- Noms des joueurs et des équipes en latin dans les schémas ; phrases en arabe.
- Photos du match en transition entre les scènes, chacune proche de l'idée racontée à ce moment.

## Faire
1. **Matière** : l'analyse du match dans `scripts/`, le dossier `matchs/<dossier>/` (sinon `python match.py --date AAAA-MM-JJ`), les planches `photos/planche-N.jpg` (joueur reconnu à son numéro, jamais à son visage).
2. **Données** : `python video.py matchs/<dossier> --action 64:40-65:00` donne les vraies positions d'une action ; `python video.py matchs/<dossier> videos/<date>-<sujet> <photos>` écrit `donnees.js`. Options et format : en-tête de `video.py`.
3. **Page** : `videos/<date>-<sujet>/page.html`. Ce qu'elle doit définir est dans l'en-tête de `video.mjs`. Police arabe disponible : `assets/cairo.css`.
4. **Contrôle** : `node video.mjs videos/<date>-<sujet> 1,4,8,12` réunit ces instants sur `planche.jpg`. Regarde-la et corrige avant de filmer.
5. **Vidéo** : `node video.mjs videos/<date>-<sujet>`.

Opta donne la position des actions avec ballon, pas celle des 22 joueurs : ce qui est reconstitué est annoncé à l'écran comme approximatif.

## Livrer
Le chemin de la vidéo, et le tweet qui l'accompagne selon `REGLES` (threads.py). Dis ce que tu n'as pas pu vérifier : le mouvement et le son se jugent en la regardant.
