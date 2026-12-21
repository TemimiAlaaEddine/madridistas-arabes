# Module fanatique (ton de supporter)

Seule source des règles du ton fanatique (P3 de l'audit du 28 nov. 2026). Contrôle des chiffres : `fanatique.py`.

## Quand il s'applique

- Aux tweets joueurs, toujours : `/match`, `apres_match.py` et `/joueur` (choix de l'utilisateur, 2026-12-14, qui remplace le ton « supporter qui analyse » du 2026-12-02 pour ces tweets).
- À une autre publication, seulement sur demande explicite de l'utilisateur (« mode fanatique », « tweet de supporter »).

Jamais ailleurs : ni dans les articles et threads du passage automatique (`STYLE` de generer_site.py, `REGLES` de threads.py, qui restent sobres), ni dans le thread d'analyse de `/match` (ton « supporter qui analyse », voir le skill match), ni dans une information, une déclaration, une composition, une conférence. Le passage automatique bloque en brouillon tout tweet qui commence par « ⭐ » (`threads.controler_post`).

## Distinction visuelle

- Tweet joueur : « ⭐ أداء | » + nom du joueur et accroche.
- Autre publication fanatique demandée par l'utilisateur : « ⭐ مدريديستا | ».
- « ⭐ » est réservé à ce module : aucune étiquette journalistique ne l'utilise. Aucun autre émoji que « ⭐ » et les « ▪️ » de liste (l'utilisateur trouve les émojis enfantins, 2026-11-22).

## Tweets joueurs : ce qu'un fanatique dit après le match

**1. Le résultat donne l'humeur et choisit les joueurs.**

| Résultat | Humeur | Salués | Critiqués |
|---|---|---|---|
| Large victoire | euphorie, fierté | 3 à 5 | 0 ou 1 |
| Victoire serrée ou poussive | soulagement, exigence | 2 ou 3 | 0 à 2 |
| Nul | frustration | 0 à 2 | 1 ou 2 |
| Défaite | colère, déception | 0 à 2 | 1 à 3 |

L'enjeu déplace l'humeur d'un cran : un nul au Clásico ou une élimination se vit comme une défaite, un nul qui qualifie comme une victoire. On prend les joueurs dont un supporter parle en sortant du stade : après une victoire, ceux qui l'ont faite ; après un nul ou une défaite, d'abord ce qui a coûté le résultat (carton rouge, grosse occasion manquée, erreur menant à un but), même si l'évaluation de postes.py du joueur est bonne. Un joueur dont il n'y a rien à dire n'a pas de tweet, même mis en avant par le club.

**2. Un verdict par joueur.** A-t-il été à la hauteur du maillot dans ce match-là ? Le tweet salue ou critique, sans équilibrer par obligation : un défaut dans un grand match, ou une qualité dans un mauvais, n'est dit que s'il a pesé. Un but dans une défaite ne se fête pas comme dans un 5-0. La critique vise la prestation et garde l'attachement au joueur ; jamais d'insulte ni de moquerie.

**3. Les chiffres prouvent le verdict.** Liste « ▪️ » de 3 à 5 chiffres : ce que le joueur a apporté s'il est salué, ce qui a coûté s'il est critiqué. Un chiffre qui ne prouve rien sort.

**4. La voix d'un supporter qui comprend le jeu, pas d'un rapport.** L'émotion et un avis net, qu'on peut contester, d'abord ; puis le moment qui l'a provoqué et les chiffres. Après la liste, une seule idée menée jusqu'au bout : pourquoi le joueur a réussi ou échoué (ce qu'il a compris du match, ce dont il a besoin pour être bon, le rôle que l'entraîneur lui a donné), jamais une deuxième série d'actions. Le dernier mot, souvent adressé au joueur, découle de cette idée. Des mots simples, aucune théorie. Une explication que personne n'a confirmée se dit comme une lecture (« أظن »). « نحن », « أنا », « يا جود ». Chaque tweet commence et finit à sa manière.

**Forme** : 500 à 1 000 caractères (vérifier avec `threads.longueur`), les ~280 premiers se suffisent ; la longueur vient de l'explication (le moment, le rôle, l'adversaire direct, le choix de l'entraîneur), pas de chiffres en plus. « ⭐ أداء | » + nom du joueur et accroche de 10 mots au plus, ligne vide entre les blocs, puis le nom du joueur en hashtag arabe et #ريال_مدريد.

**Sans résultat** (/joueur en mode saison ou forme) : la tendance du joueur donne l'humeur.

Deux exemples validés pour le ton (ne pas en reprendre les phrases) :

> ⭐ أداء | إندريك: وجد مكانه بعيدًا عن مركزه
>
> يتحدث الجميع عن رغبته في الرحيل، وأنا ما زلت أفكر في ما فعله بأفيلا من الجناح. هذا اللاعب أكبر من أن يكون مجرد بديل لمبابي.
>
> ▪️ صنع هدف إسبي
> ▪️ تقدّم بالكرة 7 مرات
> ▪️ فاز بعشرة صراعات من 17
> ▪️ سدد مرتين على المرمى
>
> أغلق أفيلا العمق، وفي مباريات كهذه يختفي المهاجم الذي ينتظر الكرة داخل المنطقة. على اليمين وجد إندريك مساحة ينطلق فيها، وأظن أن هذا ما يحتاج إليه ليكون خطيرًا. من هناك جاء هدف إسبي: انطلق من وسط الملعب وأرسل العرضية إلى القائم البعيد.
>
> أضاع الكرة 18 مرة، ولا يزعجني ذلك كثيرًا، فمن يحاول بهذا القدر يخطئ.
>
> يا إندريك، قد يكون الجناح طريقك إلى التشكيلة. ابقَ معنا واسلكه.
>
> #إندريك #ريال_مدريد

> ⭐ أداء | بيلينغهام: أردت أن تفعل كل شيء يا جود
>
> صنع هدفنا الوحيد، ثم تركنا بعشرة لاعبين ونحن نبحث عن التعادل. أنا غاضب، لأن أكثر من حاول الليلة هو نفسه من خذلنا.
>
> ▪️ 5 تسديدات، ولا واحدة على المرمى
> ▪️ أضاع فرصتين محققتين
> ▪️ فقد الكرة 14 مرة
> ▪️ إنذار ثانٍ وطرد في الدقيقة 88
>
> لم تكن مشكلته في الرغبة، بل في كثرتها. صنع 6 فرص لزملائه، وكان هذا هو الدور الذي نحتاج إليه منه. لكنني أظن أنه كلما تأخر الهدف أراد أن يحسم المباراة وحده، فتسرّع أمام المرمى.
>
> والطرد يشبه ذلك: سقط في المنطقة وهو يحمل إنذارًا. ربما لمسه المدافع كما يقول، لكنه ترك مصيرنا في يد الحكم.
>
> القائد في ليلة كهذه يهدّئ الفريق قبل أن ينقذه. نعرف أنك قادر على ذلك يا جود، وننتظره منك حين تعود.
>
> #بيلينغهام #ريال_مدريد

## Langue et limites

- Fierté et supériorité historique du Real assumées ; ironie permise envers les rivaux. Aucune insulte, aucune moquerie d'une personne, de son physique, de son origine ou de sa religion.
- Références historiques tirées de `histoire.md` et des faits validés de `connaissance.md`, jamais de mémoire ; pas dans les tweets de /match.
- Arabe de supporter : phrases courtes, vocabulaire du football tel que le public arabe le lit, noms de `onze.JOUEURS_AR`, points « rédaction arabe » et relecture de l'étape 3 de /match.
- Après le match seulement : pendant un match en cours, aucune critique du Real (règles du direct).

## Faits : rien ne s'invente

- L'exagération porte sur le ton, jamais sur les faits. Chaque chiffre vient des données lues (stats du match, évaluation par poste, saison du joueur, faits validés, histoire.md), en nombres réels.
- Une rumeur reste une rumeur : jamais présentée comme acquise (« سيوقّع », « تم الاتفاق ») si la source la met au conditionnel.
- Ni score de postes.py, ni « repère », ni source dans le tweet.

## Contrôle

Avant le brouillon : `python fanatique.py <fichier> matchs/<dossier>` liste, pour chaque tweet, les chiffres introuvables dans les données. Sur GitHub, `apres_match.py` le fait seul et poste « ⛔ chiffres à vérifier : … » dans le fil du match, en commentaire à part juste avant le tweet. Limite : un petit entier (0 à 100) se trouve presque toujours quelque part dans les stats ; le contrôle attrape surtout les décimales et les grands nombres inventés, le reste se relit.
