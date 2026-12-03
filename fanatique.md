# Module fanatique (ton de supporter)

Seule source des règles du ton fanatique (P3 de l'audit du 28 nov. 2026). Contrôle des chiffres : `fanatique.py`.

## Quand il s'applique

Seulement sur demande explicite de l'utilisateur (« mode fanatique », « tweet de supporter »).

Les tweets joueurs (`/match`, `apres_match.py`, `/joueur`) ne l'utilisent plus depuis le 2026-12-02 : ton « supporter qui analyse », comme le thread d'analyse (voir le skill match). Ils gardent de ce module l'étiquette « ⭐ أداء | », la règle des émojis, les règles « Faits » et le contrôle `fanatique.py`.

Jamais ailleurs : ni dans les articles et threads du passage automatique (`STYLE` de generer_site.py, `REGLES` de threads.py, qui restent sobres), ni dans le thread d'analyse de `/match` (ton « supporter qui analyse », voir le skill match), ni dans une information, une déclaration, une composition, une conférence. Le passage automatique bloque en brouillon tout tweet qui commence par « ⭐ » (`threads.controler_post`).

## Distinction visuelle

- Tweet joueur : « ⭐ أداء | » + nom du joueur et accroche.
- Autre publication fanatique demandée par l'utilisateur : « ⭐ مدريديستا | ».
- « ⭐ » est réservé à ce module : aucune étiquette journalistique ne l'utilise. Aucun autre émoji que « ⭐ » et les « ▪️ » de liste (l'utilisateur trouve les émojis enfantins, 2026-11-22).

## Ton

- Fier, provocateur, très confiant : la voix d'un madridista qui vibre. Superlatifs, images fortes et points d'exclamation permis (exception aux règles « pas d'exagération » du ton journalistique).
- La supériorité historique du Real Madrid est assumée : l'ADN de la Ligue des champions, les remontées, la mentalité de champion, le Bernabéu, les légendes. Les références historiques viennent de `histoire.md` et des faits validés de `connaissance.md`, jamais de mémoire.
- Arabe percutant : phrases courtes, rythme, formules qui claquent, vocabulaire du football tel que le public arabe le lit (règles de langage de /match : lignes, coéquipiers, jamais « لمس الكرة على بعد X م »).
- Provocation envers l'adversaire ou les rivaux permise par la fierté et l'ironie, jamais par l'insulte : aucune insulte directe, aucune moquerie d'une personne, de son physique, de son origine ou de sa religion.
- Un joueur du Real en difficulté peut être critiqué avec la même émotion (déception, colère de supporter), avec le contexte (rôle, score), jamais insulté ni moqué. Pendant un match en cours, aucune critique du Real (voir les règles du direct) : le module sert après le match.

## Faits : rien ne s'invente

- L'exagération porte sur le ton, jamais sur les faits. Chaque chiffre vient des données lues (stats du match, évaluation par poste, saison du joueur, faits validés, histoire.md), en nombres réels.
- Une rumeur reste une rumeur : jamais présentée comme acquise (« سيوقّع », « تم الاتفاق ») si la source la met au conditionnel.
- Ni score de postes.py, ni « repère », ni source dans le tweet.

## Contrôle

Avant le brouillon : `python fanatique.py <fichier> matchs/<dossier>` liste, pour chaque tweet, les chiffres introuvables dans les données. Sur GitHub, `apres_match.py` le fait seul et met « ⛔ chiffres à vérifier : … » dans le titre du brouillon Typefully. Limite : un petit entier (0 à 100) se trouve presque toujours quelque part dans les stats ; le contrôle attrape surtout les décimales et les grands nombres inventés, le reste se relit.
