---
name: script
description: Rédige un article d'analyse ou d'opinion sur le Real Madrid (match, joueur, débat), au format choisi par l'utilisateur, tweet long X ou publication Facebook, à partir de la base d'articles du site et de connaissance.md. À utiliser pour « /script ... », « écris un thread sur ... », « écris un tweet sur ... », « fais un article Facebook sur ... », et sans sujet pour qu'il en propose 3 tirés des articles récents.
---

# Article sur le Real Madrid : tweet long X ou publication Facebook

La demande (sujet, format, langue, ton) suit la commande, par exemple : `/script tweet sur Vinícius et son rôle défensif` ou `/script article Facebook sur Valence 0-3`.

## Avant tout : les faits en attente
À chaque passage horaire, Claude note jusqu'à 2 faits durables par article (score et buteurs, blessure longue, transfert ou prolongation officiels, changement de système ou de poste, record). Ils attendent ta validation :
1. Liste ceux dont le numéro dépasse « Dernier fait relu » dans `connaissance.md` :
   `python -c "import re,sqlite3,sys,commun; commun.restaurer_base(commun.BASE/'articles.db'); sys.stdout.reconfigure(encoding='utf-8'); n=int(re.search(r'Dernier fait relu : (\d+)', open('connaissance.md', encoding='utf-8').read()).group(1)); [print(*r, sep=' | ') for r in sqlite3.connect('articles.db').execute('SELECT f.id, date(f.date), f.fait, a.journal, a.lien FROM faits f JOIN articles a ON a.id = f.article_id WHERE f.id > ? ORDER BY f.id', (n,))]"`
2. S'il y en a, présente-les en une liste numérotée courte, regroupés par sujet, avec le journal, puis demande : « Je valide lesquels ? (tous, aucun, ou les numéros) ». Si l'utilisateur répond « plus tard », passe à la suite sans rien changer.
3. Ajoute les faits validés dans la bonne section de `connaissance.md`, une ligne par fait, avec la date et la source. Corrige le tableau des matchs et le bilan si un score est validé. Fusionne avec une ligne existante plutôt que de dupliquer.
4. Mets « Dernier fait relu » au plus grand numéro présenté, validé ou non : les faits écartés ne reviennent pas.
5. Pendant l'écriture, un fait encore en attente peut servir, mais présente-le comme non confirmé et cite sa source.

## 0. Sans sujet : proposer
Si `/script` arrive sans sujet (ou avec « propose-moi un sujet ») :
1. Liste les titres des 3 derniers jours :
   `python -c "import sqlite3,sys,commun; commun.restaurer_base(commun.BASE/'articles.db'); sys.stdout.reconfigure(encoding='utf-8'); [print(*r, sep=' | ') for r in sqlite3.connect('articles.db').execute(\"SELECT date(date), journal, titre_original, personnes FROM articles WHERE date >= date('now','-3 days') ORDER BY date DESC\")]"`
   Si c'est maigre, passe à `-7 days`.
2. Regroupe par sujet et écarte ceux déjà traités dans `scripts/` (regarde les noms de fichiers).
3. Propose **3 sujets**, chacun avec : un titre court, l'angle d'analyse ou de débat en une phrase, et le nombre d'articles disponibles (au moins 2, sinon ne le propose pas). Privilégie ce qui fait réagir : un débat, une décision de l'entraîneur, un joueur en forme ou en crise.
4. Attends le choix de l'utilisateur, puis continue à l'étape 1.

## 1. Comprendre la demande
- Sujet : un match, un joueur, un aspect (pressing, mercato...) ou un débat.
- **Format, choisi par l'utilisateur** : tweet long X ou publication Facebook. S'il n'est pas précisé, demande-le en une ligne avant d'écrire. « Thread » dans la demande veut dire tweet long : il n'y a plus de thread depuis X Premium (22 nov. 2026).
- Langue :
  - tweet long X (compte @ElMadridistAlaa) : arabe standard moderne, sauf demande contraire ;
  - publication Facebook (Page « Peña Madridista de Montréal ») : celle qui est demandée. Si elle n'est pas précisée, demande-la en une ligne (français, anglais, espagnol, ou les trois à la suite).

## 2. Rassembler la matière
1. Lis `connaissance.md` (faits validés et préférences de l'utilisateur, dont sa méthode d'analyse). Lis aussi le début de `histoire.md`, jusqu'au titre « ## Ligue des champions depuis 1998 » (règle « Mémoire de supporter », joueurs repères par poste), et une fiche de saison seulement si le sujet la rappelle (lecture ciblée, expliquée en tête du fichier).
2. Cherche dans la base : `python connaissance.py <mots> --jours <n> --court` (une ligne par article), puis lis en entier les articles retenus avec `python connaissance.py --id <numéros>`. Essaie plusieurs mots : noms latins (« valencia », « guler »), clés de joueurs de config.json (« mbappe »), noms arabes (« فالنسيا »). Élargis `--jours` si c'est trop maigre.
3. Pour un match, lance `python match.py` (dernier match, ou `python match.py <id WhoScored>`) : systèmes, notes et stats par joueur de WhoScored, stats d'équipe et xG de Sofascore, à citer comme « أوبتا » (Opta) pour WhoScored et FotMob, et « سوفاسكور » pour Sofascore (choix de l'utilisateur, 2026-11-22). Lecture automatique autorisée par l'utilisateur (2026-11-21). La commande `/match` enchaîne tout jusqu'au brouillon Typefully.
4. Pour des stats de saison d'un joueur ou du club (par 90 minutes, en percentiles face aux 7 grands championnats : xG, PPDA, duels, passes...), utilise DataMB : lien du joueur dans le champ `datamb` de sa fiche dans `config.json`, lien du club dans `datamb_club`. Ses chiffres sont chargés en JavaScript, et le site interdit la lecture automatique de ses fichiers de données : donne le lien à l'utilisateur et demande-lui les chiffres utiles, ou une capture d'écran. Cite toujours « DataMB » avec la saison, et ne reproduis jamais ses graphiques (radars, nuages de points).
5. **Recherche web, à chaque fois** (choix de l'utilisateur, 2026-11-19 : enrichir nos connaissances au-delà de la base) :
   - Lance plusieurs recherches sur le sujet dans le même tour (WebSearch, mode « standard », « extended » si c'est maigre), en espagnol, en anglais et, au besoin, en italien ou en portugais. Cherche ce que la base n'a pas : statistiques (Opta, FotMob, BeSoccer, The Analyst, Driblab), contrats et clauses, antécédents (saisons passées, autres entraîneurs), avis de spécialistes.
   - Un résumé de recherche ne prouve rien : vérifie sur la page elle-même les seuls chiffres que tu gardes pour le texte, pas tout ce que la recherche a trouvé. Un seul agent `web-fetch` pour toutes les pages, avec toutes les adresses et les chiffres à vérifier dans la même demande, jamais un agent par chiffre (choix de l'utilisateur, 2026-12-02 : économie de tokens) ; Bright Data `scrape_as_markdown` seulement pour un site qui bloque. Note l'auteur et la date.
   - Présente les résultats en deux listes : **vérifié** (lu sur la page, utilisable avec sa source) et **non vérifié** (page illisible ou sources contradictoires). Le non vérifié n'entre dans le texte que si l'utilisateur le confirme.
   - N'invente jamais pour combler un manque. DataMB reste en lecture manuelle (point 4).

## 3. Écrire
Règles communes :
- Applique les règles de style du site, les mêmes que pour les articles automatiques : `STYLE` dans `generer_site.py` (écriture, titres, attributions, mots à éviter) et, pour X, `REGLES` dans `threads.py` (un seul tweet en texte suivi, paragraphes reliés, attribution de chaque avis à son auteur). Relis le texte contre ces règles avant de le montrer.
- Seulement des faits présents dans la base, dans connaissance.md ou dans une recherche web validée. Attribue les opinions (« selon Marca », « pour Sid Lowe ») et présente l'avis de l'utilisateur comme le sien (« قراءتي », « رأيي », « à mon avis »). Pas de source pour ce que tout spectateur des matchs sait (remplacements, minutes jouées, calendrier, compositions, scores, classement, cartons) : la citer sonne absurde (choix de l'utilisateur, 2026-12-01). La source reste pour les opinions, les citations et les statistiques qu'on ne voit pas en regardant le match (xG, duels, Opta).
- Structure : une accroche qui donne envie de lire, le contexte, les points d'analyse (un fait ou un chiffre, puis ce qu'il veut dire), un avis tranché, et une question aux lecteurs pour lancer les commentaires.
- Images : seulement des visuels libres de droits (schémas tactiques dessinés soi-même, photos de Wikimedia Commons). Jamais d'images de match ni de photos d'agence.

**Tweet long X** (X Premium, choix de l'utilisateur, 2026-11-22)
- Ligne 1 : notre avis en accroche, sans étiquette ni source.
- Un seul texte suivi, jamais une suite de tweets collés : des paragraphes courts séparés par une ligne vide, qui s'enchaînent comme un raisonnement, chacun prolongeant le précédent ; un mot de liaison (لكن، في المقابل، لهذا) seulement quand les deux idées s'opposent ou s'enchaînent vraiment, jamais « والأهم » (règle de `REGLES`, 8 déc.), et pas de paragraphe final qui résume. Relis le texte avant de le montrer avec les points « rédaction arabe » de l'étape 3 de `/match` (2026-12-09). Noms des joueurs du Real : graphie de `JOUEURS_AR` dans onze.py (« ديوماندي »). Pas de numérotation, pas de 🧵.
- Le début (environ 270 caractères, ce qu'on lit avant « Afficher plus ») se suffit : l'accroche et le fait ou le chiffre qui donne envie de lire. Pas de hashtag : article d'opinion (choix de l'utilisateur, 2026-11-22). Vérifie avec `threads.longueur` de threads.py.
- Pas de bloc de sources à la fin (choix de l'utilisateur, 2026-11-12) : les sources restent en bas du fichier, et le texte cite la sienne là où elle est utile (voir plus haut : rien pour les faits évidents). La dernière ligne est la question aux lecteurs.
- D'environ 300 mots pour un sujet simple jusqu'à 1 000 pour une analyse longue, selon ce que demande l'utilisateur.
- Propose 3 accroches de rechange.

**Publication Facebook**
- Un texte d'un seul bloc, prêt à coller : une première ligne forte (c'est elle qu'on voit avant « Voir plus »), des paragraphes courts séparés par une ligne vide, de 250 à 600 mots selon le sujet.
- Si les trois langues sont demandées : le texte complet en français ⚜️, puis en anglais 🇨🇦, puis en espagnol 🇪🇸, séparés par une ligne.
- À la fin : les sources (journal, auteur, lien) sans hashtag (opinion).
- Propose 2 premières lignes de rechange.

## 4. Enregistrer
Écris le texte dans `scripts/AAAA-MM-JJ-x-sujet-court.md` ou `scripts/AAAA-MM-JJ-facebook-sujet-court.md`, avec les sources et leurs liens en bas, puis affiche-le dans ta réponse.

## 5. Publier (seulement sur un « oui » explicite de l'utilisateur)
- Tweet long X : propose de le déposer en brouillon dans Typefully (social set 360421), sans programmation, tel quel en un seul post.
- Publication Facebook : propose de la publier sur la Page. Montre d'abord le texte exact. Après accord, écris-le dans un fichier texte du dossier temporaire, puis :
  `python -c "import sys,json,urllib.request,urllib.parse,threads as t; d=urllib.parse.urlencode({'message': open(sys.argv[1], encoding='utf-8').read(), 'access_token': t.reglage('facebook_page_token')}).encode(); print(json.load(urllib.request.urlopen(t.GRAPH + t.reglage('facebook_page_id') + '/feed', d)))" <fichier.txt>`
  Une publication sur la Page est visible tout de suite par les abonnés : ne la lance jamais sans accord.

## 6. Enrichir la connaissance
À la fin, liste en 1 à 3 lignes les faits durables apparus en préparant le texte, par exemple un score, un buteur, un changement de système ou une blessure longue. Propose de les ajouter à `connaissance.md`. N'ajoute que ce que l'utilisateur valide, avec la date et la source. Fais de même pour ses remarques sur le style (« plus d'humour », « accroches plus courtes ») : elles vont dans « Préférences pour les scripts ».
