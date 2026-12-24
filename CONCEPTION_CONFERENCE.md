# Conférences de presse : conception de la refonte

Statut : **mis en œuvre le 6 déc. 2026** (à la demande de l'utilisateur, avant Arsenal). Premier essai réel : conférence
d'avant Arsenal (8 déc.).

## 1. Pourquoi refondre

Bilan depuis le 23 nov. : **1 réussite nette sur 9 conférences** (1er déc.), 2 partielles, 6 échecs. Chaque échec a reçu un
correctif, et le suivant est venu d'ailleurs : 35 commits sur conference.py en 15 jours. Le fichier compte aujourd'hui 910 lignes,
38 fonctions, 33 constantes et 7 sources.

Les échecs se rangent en 5 familles :

| Famille | Ce qui se passe | Échecs |
|---|---|---|
| A. On devine l'heure | heure déduite d'indices (entraînement, fin du match + X min, premier article), chacun faux au moins une fois | 23 nov., 27 nov., 28 nov. soir, 6 déc., risque Arsenal |
| B. Des blocages en chaîne | « une par jour », « 30 h », « 6 h », « session non finie », « tweets hérités » : déclenchés à tort, ils font perdre la conférence | 28 nov. soir, 5 déc., 6 déc., 2e direct (risque introduit le 6 déc.) |
| C. Une décision sur une seule devinette | arrêt ou lancement suspendu à un indice unique (plus de 1 000 caractères, le mot « prensa », 🎙️, « mourinho » dans un titre) | 28 nov. matin, 2 déc., 5 déc., 6 déc. |
| D. Un analyseur par format | motifs HTML, adresses et titres propres à chaque source : un changement de format casse en silence | 23 nov., 24 nov., 27 nov., 6 déc. |
| E. Des échecs invisibles | run vert, tableau de bord « ok » | 27 nov., 5 déc. (corrigé en partie le 6 déc.) |

Ce qui a marché : **avant le match**, le direct écrit d'AS (présent les 3 fois où on l'a cherché ; seul succès complet). **Après
le match** : l'article d'AS complété au fil de la conférence, le direct du match de Marca, puis l'article de Marca lié depuis ce
direct. Les directs du match d'AS et la page du club n'ont jamais donné un tweet en direct.

## 2. Objectif et critères de réussite

Pour chaque conférence de l'entraîneur du Real (avant et après chaque match) :

1. **Chaque réponse** est tweetée une fois, traduite exactement, avec sa question (ou son thème).
2. **Délai** : moins de 5 min entre la publication de la réponse par la source et le tweet (moins de 10 min pour la première).
3. **Aucun doublon**, même en cas de relance, de 2e direct ou de faux départ.
4. **Un échec se voit tout de suite** : workflow en rouge et issue, jamais un run vert sans déclaration.
5. Un **récapitulatif** en tweet long (et la version pour la Page Facebook) à la fin de la conférence.

Ces critères sont mesurés à chaque conférence (section 11).

## 3. Les six principes

1. **Observer, ne pas deviner.** Le direct est lancé sur un signal observé (un direct de conférence ouvert, une déclaration
   parue, la fin réelle du match), jamais sur une heure calculée.
2. **Éviter les doublons par le contenu, ne jamais bloquer.** Un registre des réponses publiées, partagé par toutes les sessions.
   Avant chaque tweet : « cette réponse est-elle déjà dans le registre ? ». Plus aucune règle de blocage par jour ou par durée :
   une relance ou un 2e direct ne coûtent rien.
3. **S'arrêter seulement après un silence.** L'annonce de la fin par une source raccourcit ce silence (13 déc.), elle ne coupe rien.
4. **Peu de sources, extraction générique.** Le code trouve les pages et en prend le texte nouveau ; Claude en extrait les paires
   question-réponse, quel que soit le format.
5. **Un seul propriétaire par contenu.** Le direct est le seul à publier les réponses de la conférence du Real ; le passage
   principal ne publie plus de déclaration de conférence séparée, seulement le récapitulatif.
6. **Chaque incident devient un enregistrement, pas une règle.** Les pages enregistrées pendant les directs sont rejouées par les
   tests ; un nouvel échec ajoute un enregistrement.

## 4. Vue d'ensemble

```
passage principal (toutes les 5 min)          direct de conférence (workflow dédié, 5 h 50 au plus)
┌──────────────────────────────┐              ┌──────────────────────────────────────────────┐
│ signaux() : y a-t-il du      │  lance si    │ boucle chaque minute :                       │
│ nouveau, et aucun direct ne  │ ───────────> │  1. lire les sources de la phase (texte neuf) │
│ tourne ?                     │              │  2. extraire les Q/R (Claude)                │
│                              │              │  3. écarter celles du registre               │
│ récapitulatif : depuis le    │ <─────────── │  4. traduire et tweeter, noter au registre   │
│ registre, une fois fini      │  registre    │  5. s'arrêter au silence                     │
└──────────────────────────────┘ (conf.json)  └──────────────────────────────────────────────┘
```

## 5. Le registre (conference.json, nouveau format)

Un seul fichier, poussé par le direct après chaque tweet (comme aujourd'hui), lu par le passage principal et le tableau de bord.

```json
{
  "conferences": [
    {
      "id": "2026-12-08-avant-Arsenal",
      "phase": "avant",
      "match": "Arsenal vs Real Madrid",
      "reponses": [
        {"cle": "nomehaparecidopenalti…", "orateur": "Mourinho", "question": "¿…?", "reponse": "« … »",
         "tweet": "🎙️ مؤتمر مورينيو | …", "source": "direct écrit d'AS", "parue": "…", "publiee": "…", "post": "buffer:…"}
      ],
      "vus": ["<identifiant d'entrée ou empreinte de paragraphe>", "…"],
      "sessions": [{"debut": "…", "fin": "…", "signal": "direct d'AS ouvert", "erreurs": []}],
      "recap": null
    }
  ]
}
```

- **Identifiant d'une conférence** : date + phase + adversaire. Avant-match : le prochain match ; après-match : le match fini depuis
  moins de 6 h. Toutes les sessions d'une même conférence écrivent dans la même entrée : c'est ce qui rend les relances sans risque.
- **Clé d'une réponse** : le texte espagnol de la réponse, normalisé (lettres et chiffres en minuscules, 600 premiers
  caractères). Doublon si 80 % de la plus courte se retrouve dans l'autre (règle `deja_traduite`, déjà en service).
- **`vus`** : les entrées et paragraphes déjà soumis à l'extraction, pour ne jamais payer deux fois la même lecture par Claude.
- Le fichier garde les conférences des 30 derniers jours (tableau de bord, bilan).

## 6. Lancement : les signaux (passage principal)

`signaux(utc)` renvoie la liste des raisons de lancer. Le direct est lancé si cette liste n'est pas vide **et** si GitHub confirme
qu'aucun direct ne tourne (gh illisible : on ne lance pas, on réessaie au passage suivant).

| Signal | Comment il est observé | Coût |
|---|---|---|
| Direct de conférence de Marca ou d'AS ouvert, avec une entrée pas encore vue | listes marca.com/futbol/real-madrid.html et as.com/noticias/real-madrid/, puis la page du direct (lecture simple, Bright Data si refus) | 2 à 4 lectures par passage |
| Après un match, déclaration de l'entraîneur pas encore vue dans les flux de Marca ou d'AS | flux RSS (gratuit) | 0 |
| Fin réelle d'un match du Real depuis moins de 2 h | direct.json (fin vue par le suivi du match), sinon coup d'envoi + 2 h | 0 |
| Entraînement annoncé avec conférence dans moins de 1 h 30 | calendrier du club (indice en plus, plus jamais seul) | 1 lecture |

Le principe : **lancer seulement s'il y a du nouveau** (une entrée ou un article absent de `vus`), ou une fenêtre d'après-match
ouverte. Un lancement de trop coûte seulement quelques minutes GitHub (dépôt public : gratuites) ; il ne peut ni bloquer ni
publier de doublon.

Ce qui disparaît : « une conférence par jour », « rien pendant 30 h », `session_recente`, `MEME_CONFERENCE`, `conference_recente`,
la règle européenne des 26 h, `heure_annoncee_as`, `debut_apres_match`, `recap_attend_direct`, les tweets « hérités ».

## 7. Le direct

### 7.1 Choix des sources : mesures du 1er et du 5 décembre

Heure de parution (UTC) de chaque réponse dans les directs écrits des conférences d'avant-match (horodatage de chaque entrée,
JSON-LD `liveBlogUpdate` ou `data-sort-time` d'AS), comparée à nos tweets.

5 décembre (avant Athletic, 10 réponses) :

| Réponse | Marca | AS | Mundo Deportivo | Premier |
|---|---|---|---|---|
| San Mamés | 14:27:13 | 14:27:25 | 14:27:53 | Marca |
| Départs en janvier | 14:29:14 | 14:29:08 | 14:29:46 | AS |
| Le « chat caché » | 14:30:07 | 14:30:18 | 14:31:10 | Marca |
| Güler | 14:31:38 | 14:31:28 | 14:32:05 | AS |
| Simeone | 14:32:59 | 14:32:54 | 14:33:36 | AS |
| Écart avec le Barça | 14:34:33 | 14:34:22 | 14:35:14 | AS |
| Effectif au complet | 14:35:16 | 14:35:57 | 14:36:30 | Marca (41 s) |
| Ses collègues | 14:38:31 | 14:39:03 | 14:39:32 | Marca (32 s) |
| Deco | 14:39:09 | 14:39:39 | 14:40:47 | Marca (30 s) |
| Rotations | 14:41:30 | 14:41:39 | absente | Marca |

1er décembre (avant Real Sociedad, 12 réponses ; AS = nos tweets, qui la suivaient, donc AS + notre délai) :

| Réponse | Mundo Deportivo | Marca | Notre tweet (AS) |
|---|---|---|---|
| Real Sociedad | 14:25:38 | 14:26:50 | 14:25:14 |
| Carton de Bellingham | 14:27:57 | 14:29:35 | 14:28:29 |
| Negreira | 14:33:14 | 14:33:37 | 14:34:03 |
| VAR | 14:35:10 | 14:36:19 | 14:35:50 |
| « On pourrait me sanctionner » | 14:36:03 | 14:37:03 | 14:36:57 |

Autres sources :

| Source | Constat |
|---|---|
| Page du club (/ruedas-de-prensa/) | publiée à 14:30 le 5 déc. (conférence à moitié faite), complétée à 16:27 : **pas un direct**, bonne pour le récapitulatif |
| Cadena SER | page de direct trouvée, mais 0 entrée lisible (pas de JSON-LD) |
| Sport | refus du pare-feu, même par notre lecture de secours |
| Vidéo (chaîne du club, Realmadrid TV) | la plus rapide en théorie (zéro délai), écartée le 2 déc. (coût de transcription) |
| X (comptes de journalistes) | phrases isolées sans la question, API payante : écarté |

Ce qu'on en tire :

1. **Aucune source n'est la plus rapide à chaque fois.** Marca, AS et Mundo Deportivo publient chaque réponse à moins d'une
   minute d'écart ; le premier change d'une conférence à l'autre (Mundo Deportivo le 1er, Marca/AS le 5) et d'une réponse à
   l'autre. Garder une seule source perd en moyenne 15 à 30 s par réponse, et surtout tout le direct quand elle manque (5 déc. :
   le direct d'AS existait, nous l'avons raté pour une raison interne ; le 24 nov., AS n'avait pas de direct).
2. **Le premier retard est chez nous, pas chez les journaux.** Lecture toutes les 60 s (30 s d'attente en moyenne) puis Claude
   (5 à 45 s ; 45 s quand il a réécrit 1 890 tokens d'un coup) puis publication. Notre tweet sort 30 à 60 s après l'entrée d'AS.
3. **Marca se trouve plus tôt** : son direct ouvre 15 à 30 min avant celui d'AS (13:47 contre 14:18 le 5 déc.) et figure sur
   marca.com/futbol/real-madrid.html (lien en `-directo.html`), comme AS sur sa liste. Mundo Deportivo n'est pas trouvable ainsi
   (page de rubrique de 22 Ko sans liens de direct).

**Choix :**

| Phase | Sources lues ensemble (chaque minute, puis toutes les 15 s dès la première réponse) | Repli |
|---|---|---|
| Avant le match | direct écrit de Marca + direct écrit d'AS ; **la première des deux publie, l'autre est un doublon** (registre, §7.4) | articles de Marca et d'AS (flux), relus tant qu'ils grandissent |
| Après le match | direct du match de Marca (entrées de salle de presse), puis l'article de Marca qu'il relie + article d'AS complété au fil de la conférence | direct écrit d'AS ou de Marca s'il existe |

Mundo Deportivo : non retenu au départ (introuvable automatiquement, presque toujours derrière Marca ou AS). À ajouter seulement
si le banc de mesure montre qu'il est seul plusieurs fois. Pour aller plus vite sans changer de source : lecture toutes les 15 s
pendant la conférence (gain moyen ~22 s), une réponse par appel de Claude (pas de lot), publication sans attendre l'image.

Retirés : directs du match d'AS (jamais un tweet), page du club comme source en direct (elle reste le repli du récapitulatif),
analyseurs spécifiques au format (`entrees_recap_marca`, `reponses`, `THEME`, `liens_conference_marca`, `RECAP_COMPLET`…).

### 7.2 Lecture du texte neuf

Le code ne cherche plus la structure des pages. Il extrait seulement des **morceaux de texte** avec un identifiant stable :

- direct d'AS : une entrée par identifiant (code actuel `entrees_direct`, conservé) ;
- direct écrit de Marca : une entrée par `liveBlogUpdate` du JSON-LD (heure de parution comprise) ;
- direct du match de Marca : une entrée par ancre (code actuel `entrees_marca`, conservé) ;
- article : un paragraphe par empreinte de son texte (un article qui grandit donne seulement ses paragraphes nouveaux).

Les morceaux absents de `vus` forment le **texte neuf** de la minute.

### 7.3 Extraction des questions-réponses (Claude)

Le texte neuf (avec les 8 morceaux précédents pour le contexte, et le dernier orateur publié) est envoyé à Claude, qui répond en
JSON :

```json
[{"orateur": "Mourinho", "question": "¿Qué le pareció la roja?", "reponse": "\"Sí, me ha parecido justa…\""}]
```

Règles du prompt : seulement la conférence de presse **du jour**, en salle de presse, de l'entraîneur du Real ou d'un joueur du
Real qui la partage ; jamais une interview télé, une zone mixte, une chronique ou une phrase d'une conférence passée ; texte de la
réponse **recopié tel quel** ; question telle que la source la donne, sinon le thème ; `[]` s'il n'y a rien.

Modèle : rapide et peu coûteux (`modele_tri`), puisqu'il s'agit d'extraire, pas d'écrire. Un appel par minute seulement quand
il y a du texte neuf. En cas d'échec de Claude, les morceaux ne sont pas notés vus : ils repartent à la minute suivante (2 essais,
puis notés en erreur dans la session).

Cette étape remplace toutes les devinettes de format (famille D) et de classement (famille C) : « Thème : réponse », titres,
citation isolée ou conférence entière, entraîneur adverse.

### 7.4 Doublons, traduction, publication

Pour chaque réponse extraite :

1. **Registre** : déjà présente (règle des 80 %) → ignorée, sans appel à Claude.
2. **Traduction** : prompt actuel du tweet (`PROMPT_DIRECT`), modèle de rédaction ; il reçoit la question et la réponse déjà
   extraites, plus de devinette sur l'orateur.
3. **Publication** : Buffer, Typefully en secours (`publier_x`, inchangé) ; tweet de début avant la première réponse ; photo de la
   séance si la source en a.
4. **Registre** : la réponse est notée, puis conference.json poussé.

Un tweet raté est retenté une fois (règle du 6 déc., conservée).

### 7.5 Arrêt

Deux règles, plus une limite :

- **après la première réponse publiée** : 20 min sans aucune réponse nouvelle extraite ; 5 min si une source annonce la fin (état
  « terminee » rendu par l'extraction, sans liste de mots), et une réponse parue après l'annonce l'annule ;
- **avant la première réponse** : 90 min sans aucun morceau nouveau dans les sources (le direct d'AS est ouvert des heures avant ;
  chaque entrée nouvelle relance l'attente) ;
- **limite** : 5 h 50 (un job GitHub dure 6 h au plus).

Plus aucun arrêt immédiat sur un contenu (fin annoncée par AS, conférence publiée d'un bloc, lien de Marca). Si la conférence reprend après
un arrêt, le passage principal voit du nouveau et relance : le registre empêche tout doublon.

Tweet de fin : seulement si la session a publié au moins une réponse.

## 8. Récapitulatif

À la fin d'une conférence (direct arrêté avec au moins 4 réponses au registre), le passage principal crée l'article du
récapitulatif **à partir du registre** : questions et réponses en espagnol, dans l'ordre, comme `recap_as` le fait aujourd'hui
avec le direct d'AS. Il passe ensuite par la rédaction habituelle : tweet long « conférence complète », et versions française et
anglaise pour la Page Facebook (`conf_fr`, `conf_en`).

Moins de 4 réponses au registre : repli sur la page du club (`/ruedas-de-prensa/`), comme aujourd'hui.

Ce qui disparaît : `recap_marca`, `recap_as`, `conference_marca`, `RECAP`, `ATTENTE_LIEN`, la mise en attente du récapitulatif
pendant le direct.

## 9. Passage principal

- **Déclarations de conférence de l'entraîneur du Real** venues de Marca ou d'AS : jamais publiées séparément (propriétaire = le
  direct). Elles servent seulement de signal de lancement.
- **Conférence de l'adversaire, déclarations d'après-match (zone mixte, télé)** : inchangées.
- **Autres nouvelles** : retenues tant que le direct a publié une réponse depuis moins de 20 min (pour ne pas les intercaler au
  milieu de la conférence), puis publiées.
- Ce qui disparaît dans threads.py : `hors`, `suivie`, `attente`, `deja_direct`, l'écartement « conférence suivie sur AS ».

## 10. Alertes

- Workflow en rouge : session sans aucune réponse alors qu'un direct d'AS ou une fenêtre d'après-match l'avait lancée ; réponses
  ratées deux fois ; Claude en erreur sur toute la session.
- Carte « Match » du tableau de bord : lue dans le registre (réponses, délais, sources). Avant-match raté 22 h avant le coup
  d'envoi, après-match raté 30 min après la fin : issue GitHub (règles du 6 déc., conservées).

## 11. Mesure

À la fin de chaque session, le journal du run et le registre donnent : nombre de réponses, délai médian et maximal entre la
publication par la source et le tweet, nombre de doublons écartés par le registre, nombre d'appels à Claude (extraction,
traduction), sources qui ont donné chaque réponse. Le tableau de bord en fait le bilan des 30 derniers jours, par conférence.

## 12. Tests

1. **Rejeu de pages enregistrées** : chaque direct enregistre ses pages (artefact « pages-conference », en service depuis le
   6 déc.). Un banc de rejeu sert ces pages dans l'ordre de leur heure et fait avancer une horloge simulée. Claude est remplacé par
   ses réponses enregistrées pendant le même direct. Arsenal (8 déc.) sera le premier enregistrement.
2. **Scénarios des 9 conférences passées**, reconstruits en petits jeux de données, un par famille d'échec : conférence avant
   l'entraînement, format « Thème : », citation isolée, même réponse dans les directs de Marca et d'AS (une seule publiée, la
   première parue), direct de Marca seul (AS absent), direct d'AS seul, conférence publiée d'un bloc, tweet adverse, run annulé puis relancé,
   2e direct, article de la veille.
3. **Propriétés vérifiées dans tous les scénarios** : aucune réponse publiée deux fois ; aucune réponse extraite perdue ; arrêt
   seulement au silence ou à la limite ; relancer une session en cours de conférence ne change rien au résultat.

## 13. Coûts estimés

| Poste | Aujourd'hui | Après |
|---|---|---|
| Claude, par conférence | ~1 appel de rédaction par réponse ou candidat (HORS compris) | ~1 extraction par minute avec texte neuf (modèle rapide) + 1 traduction par réponse réelle |
| Bright Data | direct d'AS et listes, si AS refuse | + liste et direct de Marca, seulement si Marca refuse la lecture simple (lue sans relais le 6 déc.) |
| Minutes GitHub | 1 à 4 runs par conférence | quelques runs de plus (lancements sur signal) ; dépôt public : gratuit |
| Code | 910 lignes, 38 fonctions, 33 constantes | ~300 lignes, ~15 fonctions, 3 constantes (silence 20 min, attente 90 min, limite 5 h 50) |

## 14. Mise en service

Changement de plan le 6 déc. (choix de l'utilisateur) : la refonte remplace l'ancien code tout de suite, et la conférence
d'avant Arsenal (8 déc.) sert de premier essai réel, sans direct « à blanc » en parallèle.

1. **6 déc.** : conference.py réécrit (1 033 → 733 lignes), passage principal (threads.py, generer_site.py) adapté, tests
   réécrits (scénarios : Marca et AS sur la même réponse, relance, après-match, attente, extraction ratée, annulation,
   récapitulatif). Extraction vérifiée avec le vrai Claude sur les pages du 1er déc. (12 réponses, Matarazzo écarté) et du
   5 déc. (Marca + AS mêlés : 10 réponses, sans doublon).
2. **8 déc., après la conférence d'Arsenal** : lire le run (signal de lancement, morceaux lus, réponses extraites, doublons
   écartés, délais `parue` → `publiee` dans conference.json, bilan par source) et l'artefact pages-conference.
3. **Retour en arrière** : `git revert` du commit de la refonte rend l'ancien code (le format de conference.json reste une liste
   de sessions lisible par les deux).

## 15. Décisions

Toutes prises le 6 déc., comme proposé.

1. **Le passage principal ne publie plus aucune déclaration de conférence de l'entraîneur du Real** (seulement le récapitulatif).
   Conséquence : si le direct échoue complètement, seul le récapitulatif sort. **Décidé le 6 déc. : oui.**
2. **Extraction par Claude avec le modèle rapide** (aujourd'hui le tri). Si sa qualité déçoit au rejeu, le modèle de rédaction
   (plus lent, plus cher). **Décidé le 6 déc. : modèle rapide, vérifié au rejeu.**
3. **Fin au silence de 20 min seulement** (revu le 13 déc. : 5 min après une fin annoncée, §7) : la fin annoncée par AS ne coupe plus le direct, qui finit donc 20 min après la
   dernière réponse (le tweet de fin part 20 min plus tard qu'aujourd'hui). **Décidé le 6 déc. : oui.**
4. **Récapitulatif dès 4 réponses au registre**, sinon la page du club. **Décidé le 6 déc. : 4.**
5. **Calendrier du club gardé comme simple indice de lancement**, ou retiré. **Décidé le 6 déc. : gardé, il ne coûte qu'une lecture.**
6. **Deux directs écrits lus ensemble avant le match (Marca + AS)**, la première version de chaque réponse publiée, l'autre
   écartée comme doublon. Coût : 2 lectures de plus par minute pendant la conférence. **Décidé le 6 déc. : oui.** Mundo Deportivo
   écarté tant que la mesure après Arsenal ne montre pas qu'il apporte des réponses seules.
