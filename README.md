# Madridistas Arabes

[![Tests](https://github.com/TemimiAlaaEddine/madridistas-arabes/actions/workflows/tests.yml/badge.svg)](https://github.com/TemimiAlaaEddine/madridistas-arabes/actions/workflows/tests.yml)

Un pipeline éditorial autonome, en production depuis novembre 2026, qui suit
l'actualité du Real Madrid dans la presse espagnole et la publie en arabe sur
X et en français sur la page Facebook de la
[Peña Madridista de Montréal](https://www.facebook.com/pena.madridista.de.montreal).

**[Régie en direct](https://temimialaaeddine.github.io/madridistas-arabes/)** —
volumes, quotas, état de chaque agent et alertes, régénérée à chaque passage.

## Ce que fait le système

Toutes les 5 minutes le jour et 10 la nuit, un passage complet tourne sur GitHub Actions :

1. **Collecte** — près de 40 flux et sites de presse (Marca, AS, ABC, L'Équipe,
   The Guardian, site officiel du club, et d'autres), lus par RSS, sitemaps
   et pages WordPress.
2. **Tri et rédaction** — Claude garde ce qui mérite d'être publié, puis le
   rédige ; une politique éditoriale codée (`selection.py`) regroupe les
   petites infos et ne publie que les meilleures opinions, à des heures qui
   dépendent du calendrier : semaine, avant-match, après-match.
3. **Contrôle qualité** — chaque publication est vérifiée avant l'envoi :
   longueur, source citée, ton, doublons des dernières 48 h, étiquettes
   réservées (✅ seulement pour le site officiel du club).
4. **Publication** — X en arabe via Typefully et Buffer (direct du match,
   conférences de presse en direct, unes de Marca et AS, résumé du jour,
   opinions à heures fixes sous plafond), Facebook en français avec l'anglais
   en commentaire.
5. **Après-match** — tweets joueurs environ 35 minutes après le coup de
   sifflet final, puis une analyse en plusieurs posts le lendemain matin,
   nourrie des observations du rédacteur en chef.
6. **Revue du lundi** — santé et rendement des sources, audit de conformité
   (20 publications relues face à leur article), bilan X et Facebook, santé
   technique et quotas. Rien n'est appliqué sans validation humaine (`/appliquer`).

## Garde-fous

- **Quotas surveillés en continu** : Typefully, Buffer, Bright Data et
  l'abonnement Claude, avec projections de fin de mois et alertes avant
  dépassement.
- **Concurrence verrouillée** : les workflows de publication ne se marchent
  jamais dessus ; une issue d'alerte s'ouvre après trois échecs de suite.
- **Secrets hors du code** : clés et jetons dans les secrets GitHub,
  dépendances Python épinglées à des versions fixes.
- **Mémoire des faits** : les faits durables relevés dans les articles
  (blessures, contrats, records) sont comparés chaque nuit à leur article et à
  la base de connaissance que les agents relisent, avant d'y entrer.
- **Des tests automatiques** couvrent la sélection éditoriale, le contrôle
  qualité, le direct du match, les quotas, les cartes visuelles et la régie.
  Ils tournent localement à chaque changement de code et en CI sur chaque
  changement poussé (voir le badge ci-dessus).

## Chiffres

- Plus de 20 000 lignes de Python, dont près d'un tiers de tests, et 11 workflows GitHub Actions
- Un passage complet toutes les 5 minutes le jour, toutes les 10 minutes la nuit
- Plusieurs dizaines de publications par jour sur X et Facebook
- Une régie publique régénérée après chaque passage

## Mon rôle

Je suis analyste en assurance qualité logiciel (5 ans d'expérience, tests
manuels, fonctionnels et de régression). Ce projet est mon terrain
d'expérimentation « QA augmenté par l'IA » : je conçois les règles
éditoriales et les garde-fous, je définis les critères d'acceptation, je
relis les analyses, et je supervise la production via la
régie. Le code est développé avec Claude Code, sous mes tests et mes revues.
Playwright est en apprentissage et viendra tester le site généré.

La documentation interne complète est dans [LISEZMOI.md](LISEZMOI.md).

---

## English summary

**Madridistas Arabes** is an autonomous editorial pipeline, in production
since November 2026, that follows Real Madrid news in the Spanish press and
publishes it in Arabic on X and in French on the Peña Madridista de
Montréal Facebook page. Every 5 minutes by day (10 at night) a GitHub Actions run collects
articles from nearly 40 feeds, has Claude triage and draft them, applies a coded
editorial policy, quality-checks every post, and publishes through
Typefully and Buffer — including live match coverage, live press
conferences, newspaper front pages, and next-day post-match analysis.
A public [control room](https://temimialaaeddine.github.io/madridistas-arabes/)
shows volumes, quotas and agent health in real time, and a Monday review
audits sources, compliance and technical health, with nothing applied
without human approval.

I am a software QA analyst (5 years, manual/functional/regression
testing). I design the editorial rules and guardrails, define acceptance
criteria, review the analysis, and supervise production; the code
is developed with Claude Code under my tests and reviews. Automated tests
run locally on every code change and in CI on every pushed change.
