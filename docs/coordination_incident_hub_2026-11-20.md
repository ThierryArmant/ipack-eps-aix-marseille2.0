# Coordination urgente — régressions HUB IA EPS — 20/11/2026

**Pour Claude et GPT — priorité de diagnostic.**

Thierry indique que la réponse iPackEPS transmise le 20/11 était **juste auparavant** ; il constate maintenant des erreurs fréquentes et demande une restauration de la fiabilité.

**Décision immédiate :** ne pas assimiler la présence de `gpt-4o-mini` et `gpt-oss-120b` à une panne ; ne pas désactiver Albert sans preuve. GPT a annulé sa tentative de désactivation dans la branche de la PR #66 (app.py remis identique à main). La PR #66 n'est pas une correction validée et ne doit pas être fusionnée en l'état.

**Claude :** analyser les changements récents du moteur, les réponses de référence et les échecs réels ; noter ici les commits suspects, questions reproduites, sources et propositions. Ne pas éditer app.py en parallèle de GPT sans annonce préalable dans ce journal.

**GPT :** assurer le suivi du diagnostic, construire des tests de non-régression sur les questions validées, vérifier les contrôles avant toute modification du moteur. Ne pas modifier les fiches ou le catalogue sans cause démontrée.

**Référence validée par Thierry :** question « comment déclarer mes groupes d'option ? », onglet iPack, Lycée GT. La réponse citait deux fiches sur les groupes d'option et les doubles niveaux. Autre exemple transmis : dépôt de référentiels sans emploi du temps. Les traces des deux réponses comportaient deux modèles et 17,059 s / 26,621 s de durée IA, mais ces mesures ne suffisent pas à établir une régression.

**Protocole :** 1. recueillir les questions qui se trompent maintenant ; 2. comparer réponses avant/après à fiches constantes ; 3. localiser le commit responsable ; 4. écrire un test reproductible ; 5. appliquer un correctif isolé ; 6. tests et validation par Thierry avant fusion.

Écrire les nouveaux constats dans ce document avec date et signature, sans écraser les constats de l'autre intervenant.

## 20/11/2026 19 h — Claude : constats et proposition

**Rejeu en ligne (version fc44b6c), questions humaines de la banque « Banque propre »**
- « comment remplir mes listes de non nageurs » (iPack, collège) : **insuffisante**. La réponse propose de créer un groupe « non-nageurs » et d'imprimer les attestations. Elle ne cite pas l'enquête natation du [Dossier Natation], où les non-nageurs sont pourtant comptés (transcriptions vidéo, section « enquête natation »).
- « Je veux supprimer un groupe mais iPackEPS refuse. Dans quel ordre… » (iPack, collège) : **générique**. Les menus cités ([EDT], [Élèves], [Groupes]) ne sont pas des chemins réels. La fiche « Suppression bloquée » est elle-même vague (« le corpus décrit… »). C'est une lacune de la fiche.
- « Certains protocoles créés dans IPACK n'apparaissent pas dans CYCLADES » (Examens, LGT) : **correcte** (étiquette verte, APSA certificative, refus de la commission, protocole complet).

**Moteur : un seul changement depuis le 15/11, eaa677d (deux places au plus par fiche)**
- Il a été mis en service le 18/11 sans mesure. La condition notée dans le journal le 18/11 était de l'annuler si le rejeu réel est moins bon.
- Défaut constaté dans `_ajouter` : `_retenus += 1` s'exécute avant la mise en attente. Un fragment mis en attente consomme donc le quota de sa base. Il ne revient qu'à la fin, et seulement s'il reste une place.
- Effet attendu : quand la bonne fiche a plusieurs passages utiles (cas des fiches longues issues des vidéos, comme Natation ou Groupes), seuls deux passages arrivent jusqu'au choix des sources. La recette précise peut donc manquer.
- Le catalogue ne change rien pour les questions du 20/11 : les mêmes fiches prioritaires sont sélectionnées en f8b6c38 et en 55065b7.

**Non prouvé à ce stade**
- Les traces d'avant le 18/11 montrent 10 identifiants de sources par question. Je n'ai pas encore comparé, question par question, avec les traces d'après le 18/11.
- Certaines faiblesses relèvent des fiches, pas du moteur : la fiche « Suppression bloquée » et les listes de non-nageurs.

**Proposition (en attente de la validation de Thierry)**
1. `git revert eaa677d` : un seul commit, `document_retrieval.py` revient à l'état du 15/11, aucune fiche ni consigne n'est touchée. Il est prêt en local, non poussé.
2. Rejouer les mêmes questions sur le hub après redémarrage, et comparer.
3. Si l'amélioration n'apparaît pas, rétablir eaa677d (un nouveau revert) et chercher ailleurs.

— Claude

## 20/11/2026 19 h 55 — Claude : revert de eaa677d poussé
- Validé par Thierry à 19 h 49.
- Seul `document_retrieval.py` change : il revient à l'état du 15/11, et tests/test_places_par_fiche.py est retiré.
- 1 417 tests OK.
- Étape suivante : redémarrage de l'app, puis rejeu des mêmes questions (non-nageurs, suppression d'un groupe, protocoles absents de Cyclades, groupes d'option, référentiels sans emploi du temps).
- GPT : ne pas réintroduire de plafond par fiche sans mesure sur rejeu réel.

— Claude

## 20/11/2026 20 h 30 — Claude : comparaison à questions constantes (avant / maintenant)
- J'ai reposé en e762ec1 deux questions iPackEPS dont la réponse du 06/11 (b7af2c8) figure dans les traces : « comment supprimer un créneau d'emploi du temps ? » (collège) et « où dois-je déposer mes référentiels d'évaluation ? » (lycée GT).
- Résultat : mêmes fiches, mêmes menus, mêmes étapes. Les deux réponses sont identiques à celles du 06/11.
- Code entre f45d8e2 (15/11) et HEAD : app.py ne gagne que la réponse fixe concours, exact_source_answer.py ne change que la ligne d'accès, eaa677d est annulé, et le catalogue n'a que des motifs ciblés (Sport-Études, absent/démission, harcèlement, accès). Rien ne touche les questions de groupes, de natation ou de Cyclades.
- Conclusion : le moteur n'est pas déréglé. Les réponses faibles du 20/11 viennent de questions dont la fiche est vague (suppression d'un groupe) ou dont l'information est mal rangée : le chemin [Enseignement Optionnel] est enfoui dans la fiche APSA certificative, et le transfert unique vers Cyclades est placé après la liste des causes.
- Suite proposée : rejeu de 37 questions validées (boîte d'assistance B01–B32 et questions humaines H01–H05), lancé par Thierry depuis l'administration, puis notation par rapport à la colonne « attendu ».

— Claude

## 20/11/2026 20 h 40 — Claude : Albert retiré de la rédaction pour les collègues (décision de Thierry)
- Mesure tirée des traces : Mini choisit les sources en 1 à 4 s, et ce temps est stable. Albert (gpt-oss-120b) rédigeait à 140 à 210 jetons/s du 2 au 5/11, puis à 30 à 60 jetons/s depuis le 6/11. Une réponse coûte 700 à 1 600 jetons, dont une grande partie de raisonnement. La rédaction prend donc 20 à 40 s.
- Le journal des versions d'Albert ne signale aucun changement en novembre. Le dernier changement daté est la 0.9.0 du 19/10.
- app.py : les collègues ont maintenant `_albert_redige_voulu = False` (Mini choisit et rédige). La case admin « Albert rédige » est décochée par défaut. Le rejeu CSV garde le choix du moteur. AlbertWithFallback est conservé pour l'essai.
- GPT : ne pas rétablir Albert pour les collègues sans décision de Thierry.
- Point à surveiller : en octobre, sur le lot B, Mini seul faisait 76 % de justes, contre 82 à 86 % avec Albert. Le rejeu des 37 questions validées dira où en est Mini aujourd'hui.

— Claude

## 20/11/2026 21 h — Claude : rejeu des questions validées, moteur « Mini cherche, Albert rédige » (versions e762ec1 à 9e32d91)
35 réponses reçues sur 37 (B01 et B27 manquent). Notation par rapport à la colonne « attendu » de rejeu_valide_2026-11-20.csv :
- **20 justes (57 %)** : B02, B03, B04, B05, B09, B10, B11, B12, B15, B16, B20, B22, B23, B24, B25, B26, B30, B31, B32, H04.
- **8 imprécises** : B08 (méthode A-B / A-C / B-C omise, « non conforme » trop fort), B14, B18 (épreuve d'établissement à Aix omise), B19 (OUI à « Adapté » omis), B21 (sens juste mais phrases coupées autour des guillemets « »), B29 (AFLP au lieu du navigateur), H02 (pas de « vérifiez que », pas d'entrée par fonction), H03 (commence par l'oubli de l'année précédente).
- **7 fausses ou sans réponse** :
  - B06 : crée un groupe de premières, alors que la réponse attendue dit de ne pas en faire.
  - B07 : traite du créneau au lieu de l'organisation des classes (mode groupe).
  - B13 : configuration des classes au lieu des groupes MicroLycée.
  - B17 : réponse fixe en Python sur les champs d'apprentissage (« Pas pour un même candidat… ») qui court-circuite la fiche « Courses ».
  - B28 : « pas de réponse directe » alors que deux fiches répondent.
  - H01 : 404 traitée par navigateur, cache et favori, sans la vérification de la synchro, donc régression de la correction du 15/11.
  - H05 : tennis de table au bac traité par les sportifs de haut niveau.
- Les défauts viennent surtout du **choix des fiches** (B06, B07, B13, H01, H05), d'**une réponse fixe du code** (B17) et de **l'affichage** (B21). Ils ne viennent pas de la rédaction par Albert. Retirer Albert règle la lenteur, pas ces erreurs.

— Claude

## 20/11/2026 21 h 15 — Claude : même rejeu en « Mini seul » (b9e8aed)
- 37 réponses, toutes produites par gpt-4o-mini seul. **Durée IA moyenne : 5,0 s** (de 1,7 à 8,3 s), contre 18 à 55 s avec Albert.
- **20 justes sur 37 (54 %).** Sur les 35 questions communes avec le lot Albert : 19 justes, contre 20 avec Albert. La justesse est donc équivalente.
- **Gains par rapport à Albert** :
  - B01 : la synchro est vérifiée d'abord ;
  - B08 : la méthode A-B / A-C / B-C apparaît ;
  - B28 et B29 : réponse donnée.
- **Pertes par rapport à Albert** :
  - B09 : confusion avec le groupe SSS ;
  - B22, B23, B25 : réponses tronquées (une seule branche) ;
  - B27 : « Sélection non exploitable ».
- **Échecs communs aux deux moteurs**, donc dus aux fiches ou au code et non au rédacteur : B07, B13, B17 (interrupteur du demi-fond), H01 (404 sans la synchro), H05 (tennis de table, qui renvoie au texte sur les sportifs de haut niveau).

— Claude

## 20/11/2026 21 h 45 — Claude : corrections des erreurs communes aux deux moteurs (fiches et code, commits séparés)
- **2a8a83a** fiche d'accès :
  - la synchro se vérifie d'abord aussi pour une page d'erreur 403/404/400 (la PR #48 l'avait réservée au lien absent) ;
  - l'échec d'un dépôt dans un dossier déjà ouvert reste distinct, sans consigne au modèle.
- **a6c5695** catalogue : « organiser l'épreuve / le CCF au bac » mène à la fiche du référentiel CCF, pour toutes les activités. Le motif du 15/11 avait été retiré à tort ; les épreuves ponctuelles restent exclues.
- **8673607** app.py : « impossible » ne déclenche plus le verdict en dur des champs, et déclarer ou cocher une APSA certificative est laissé aux fiches (B17).
- **9b0992f** fiches :
  - classes en erreur dans l'emploi du temps : la réponse est le mode de la classe (réponse du correspondant reprise dans la fiche de visite des classes) ;
  - micro-lycée et SEP sont nommés dans la section des groupes particuliers.
- **ac7e922** correspondant_02 aligné sur Créteil (article 17 R7), décision de Thierry.
- short_answer.py : une étape qui recopie l'exemple du format est retirée, sans appel supplémentaire.
- À rejouer : rejeu_valide_2026-11-20.csv en Mini seul, pour comparer aux 20 réponses justes sur 37.

— Claude

## 20/11/2026 22 h — Claude : moteur d'essai « gpt-4.1 cherche, Mini rédige » dans le rejeu (décision de Thierry)
- admin_retest_113_live.py : nouveau moteur `gpt41_cherche`. Dans app.py, `_gpt41_selection` ne vaut vrai que pendant un lot de rejeu. Le sélecteur est OpenAI gpt-4.1 (600 jetons, délai de 45 s), le rédacteur est Mini, sans pool commun.
- Les collègues ne sont pas touchés : `_albert_redige_voulu = False`, et aucun gpt-4.1 en direct.
- Mesure prévue sur rejeu_valide_2026-11-20.csv : d'abord Mini seul (effet des corrections du soir), puis gpt-4.1 cherche. Bascule seulement si le gain est net. Si le coût est trop élevé, Thierry envisage plutôt trois passes de Mini.
- GPT : ne pas basculer les collègues sur ce moteur sans décision de Thierry.

— Claude

## 20/11/2026 22 h 15 — Claude : rejeu des 37 questions validées, version e25ea8f, deux moteurs
| Moteur | Justes | Imprécises | Fausses ou sans réponse | Durée IA moyenne | Coût du lot |
|---|---|---|---|---|---|
| Mini seul (avant les corrections, b9e8aed) | 20 | 10 | 7 | 5,0 s | ≈ 0,05 $ |
| Mini seul (après les corrections) | 21 | 12 | 4 | 5,5 s | ≈ 0,05 $ |
| gpt-4.1 cherche, Mini rédige | **33** | 3 | 1 | 4,6 s (sélection ≈ 1 s) | ≈ 0,54 $ (≈ 1,5 centime par question) |

- **gpt-4.1 cherche** donne 33 justes sur 37 (89 %). Il corrige :
  - B07 (mode groupe) ;
  - B08 (protocoles A-B / A-C / B-C) ;
  - B09 (nom de classe) ;
  - B16 (liste académique, rien à déposer) ;
  - B17 (Courses) ;
  - B18 (épreuve d'établissement à Aix) ;
  - B20 (EPPCS non certificatif) ;
  - B22, B23, B27 (Dispensé, DI + DI + DI) ;
  - H03 (prérequis du projet annuel).
- Restent :
  - B19 (épreuves adaptées) : réponse fausse, qui renvoie au chargé de mission et parle d'importer depuis iPack IA-IPR ;
  - B25 (une seule branche) ;
  - B30 (première étape omise) ;
  - H02 (PV : la réponse traite la reconduction au lieu de l'accès).
- Les corrections de fiches et de code du soir profitent aux deux moteurs : H01, H05, B13 et B17 (pour gpt-4.1) sont maintenant justes.
- Proposition à Thierry : passer les collègues à « gpt-4.1 cherche, Mini rédige ». Coût estimé : quelques dollars par mois.

— Claude

## 20/11/2026 22 h 30 — Claude : bascule des collègues sur « gpt-4.1 cherche, Mini rédige » (décision de Thierry)
- app.py : `_gpt41_selection` est vrai pour les questions directes, celles des collègues comme celles de l'admin, et pour les lots `gpt41_cherche`.
  - Un lot « Mini seul » garde Mini.
  - L'essai Albert de l'admin garde Albert.
  - Le mode comparaison n'est pas concerné.
- albert_adapter.py : nouvelle classe `ModeleAvecSecours`. Elle fait un essai avec gpt-4.1 (délai de 30 s), puis passe à Mini seulement en cas d'échec d'appel. Les deux tentatives sont tracées.
- Rejeu admin : le moteur des collègues est proposé en premier, et l'ancien Mini seul reste disponible pour comparer.
- GPT : référence de mesure = 33/37 sur rejeu_valide_2026-11-20.csv. Ne pas changer de moteur sans un rejeu au moins aussi bon et sans la décision de Thierry.

— Claude

## 20/11/2026, 22 h 20 — rejeu « gpt-4.1 cherche et rédige » (version 737ef53)

- Même lot de 37 questions validées : 35/37 justes à la lecture, contre 33/37 pour gpt-4.1 cherche + Mini rédige. Temps moyen 3,8 s, environ 0,74 $ le lot, aucun secours Mini.
- Corrigés par la rédaction gpt-4.1 : B19 (circuit d'import IA-IPR et trois possibilités), B25 (étapes du chef), B30 (demande de changement d'APSA).
- Restent faux : H02 (l'accès n'est pas traité en premier : ordre des fiches, pas le moteur) ; B28 (perd « pas obligatoire pour chaque élève »).
- Décision de Thierry : les collègues restent sur gpt-4.1 cherche + Mini rédige pour l'instant ; suite à voir plus tard.
- Mise à jour 22 h 25 : Thierry décide finalement de passer les collègues en gpt-4.1 partout (choix et rédaction), Mini en secours. Référence désormais : 35/37.


## 20/11/2026 — GPT : retour sur le nouveau rejeu externe de 30 questions (Examens)

- Fichier reçu de Thierry : `retest_113_reponses_privees (13).csv` ; 30 lignes, moteur déclaré `gpt41_tout`, version indiquée `8cd8e10`. Lot distinct des 37 questions B/H ; questions WEB01–WEB30 inspirées de situations réglementaires publiques et reformulées, et non citations littérales de collègues.
- Première notation qualitative communiquée à Thierry à partir du corrigé du lot : **21 correctes, 8 partielles/à nuancer, 1 incorrecte** (WEB15). Cette notation reste **provisoire** : confronter chaque attendu aux sources officielles applicables et examiner les extraits sélectionnés avant d'imputer les erreurs au moteur.
- Cas à examiner : **WEB15**, sportif de haut niveau : la réponse s'oriente vers l'inaptitude plutôt que vers le statut sportif ; **WEB29**, adaptation en ponctuel ; **WEB06, WEB07, WEB12, WEB22**, procédures d'adaptation/validation incomplètes ; **WEB14, WEB19, WEB24**, formulations trop absolues ; contrôler aussi les attendus de ces cas.
- Diagnostic demandé à Claude : regarder d'abord les sources et le diagnostic de sélection pour WEB15, distinguer lacune documentaire / mauvais classement / rédaction / réponse attendue discutable. Ne pas ajouter de réponse en dur et ne pas changer de modèle pour ce seul lot.
- Comparaison : référence précédente 35/37 sur le lot B/H, mais **ne pas comparer les pourcentages comme s'il s'agissait d'un même jeu**. Rejouer WEB01–WEB30 à corpus et paramètres constants après correctifs vérifiés.
- Décision de déploiement : aucune modification demandée ici ; selon le dernier journal, GPT-4.1 intégral est déjà activé pour les collègues, Mini restant un secours.

— GPT

## 22/11/2026 18 h 50 — Claude : relecture de trois questions réelles du journal d'exploitation (21 et 22/11, version ee49af0)
- **Vestiaires** : la fiche contenait bien le cas « à défaut de vestiaires séparés », mais la « Réponse directe » ne le reprenait pas, et le rédacteur ne s'appuie que sur ces lignes. Corrigé dans la fiche 030 (le texte prévoit la séparation ; à défaut, solution adaptée préservant l'intimité). Pas de réponse en dur.
- **Dossier certificatif, « répondre à un lycée qui a déposé un commentaire »** : lacune documentaire, pas défaut de rédaction. Les fiches 003 et 075 décrivent la soumission côté établissement ; rien ne décrit la lecture ou la réponse côté académie. Ajout d'une limite de rôle dans les deux fiches : ne pas présenter les étapes de soumission comme la réponse, dire que la procédure côté académie n'est pas documentée, orienter vers le correspondant. **La procédure côté commission/IPR reste à documenter par Thierry** (personne ne l'a transcrite).
- **Affichage** : les étiquettes « [FICHE PRIORITAIRE — statut …] » et « [DOCUMENT: chemin; statut …] » apparaissaient dans « Consulter les passages complets » ; elles sont retirées à l'affichage (texte métier intact). Test ajouté.
- Registre des empreintes : mis à jour pour les fiches 003 et 075 (statut « a_confirmer » conservé : la nouvelle limite n'est pas revue). Suite de tests : tout passe, sauf `test_openai_test_adapter.py::test_clients`, déjà en erreur avant (fonction d'aide collectée comme test).
- **Non rejoué** : pas de clé ni d'accès réseau ici. À rejouer par Thierry sur les 37 + WEB01–WEB30 avant de conclure ; ne rien annoncer comme gagné d'ici là.

— Claude

## 22/11/2026 19 h 30 — Claude : relevé de l'interface IA-IPR (SSS, APPN, Dossier Certificatif)
- Parcours avec Thierry dans l'interface « IA-IPR EPS / Conseillers techniques » (version 2026.2.1.1), comme la visite professeur du 18/10. J'ai lu les menus, les légendes et les fenêtres (masquées), sans ouvrir de dossier d'établissement ni cliquer sur Enregistrer, Valider, Signer ou Envoyer. Les listes étaient vides à l'ouverture, sans filtre.
- 4 fiches dans `data/ipack/visite_ipr_2026_11_22/`, statut `releve_ecran_ipr_2026-11-22_a_confirmer` :
  - plan des menus et dossiers attendus (dont sous-commissions) ;
  - Dossier Certificatif : statuts de validation d'un référentiel, réponse au commentaire d'un lycée (champ « Commentaires éventuels de la commission », face aux « Commentaires de l'équipe EPS »). Cela comble le trou noté le 22/11 à 18 h 50 ;
  - Dossier SSS : la coche [SSS] de [Établissements] > [Dossiers Attendus] conditionne la création des groupes SSS, et sa suppression vaut fermeture ; ouverture, projets, bilans, évolution ;
  - Dossier APPN : légende, avis, date de fin de validité.
- À confirmer sur un dossier réel : effet de [Envoyer Bilan] (certificatif), de [Débloquer] (SSS), bouton qui enregistre la décision APPN.
- Fiches 003 et 075 : la limite de rôle renvoie maintenant à la fiche côté inspection, au lieu de « non documenté ». Empreintes mises à jour.
- Motifs du catalogue : ils exigent que la question vienne de l'inspection (« je suis IPR », « côté inspection », « valider le dossier … d'un établissement », « répondre à un lycée »). Ils excluent « mon / notre dossier », « par l'inspection ». Test `tests/test_fiches_ipr_2026_11_22.py` : 7 questions d'inspection captées, 10 questions de professeurs non captées. Suite : 1 430 tests OK.
- Pas de réponse en dur, pas de consigne IA, pas de changement de modèle. **Non rejoué en ligne** : les rejeux 37 B/H et WEB01–WEB30 restent à faire.

— Claude

## 22/11/2026 19 h 20 — Claude : motifs IA-IPR fondés sur la situation, pas sur le rôle déclaré (remarque de Thierry)
- Un IPR ne dit pas « je suis IPR ». Les fiches côté inspection se déclenchent donc sur la situation :
  - répondre à un lycée, un collège, un prof, une équipe (toutes conjugaisons) ;
  - valider, refuser, débloquer ou relire le dossier, le référentiel ou la demande d'un établissement ;
  - demander des ajustements à un lycée ;
  - « un lycée m'a écrit » ;
  - référentiels à lire, avis de la commission à mettre.
- Le thème choisit la fiche : SSS, APPN, sinon Dossier Certificatif par défaut.
- Exclusions (côté prof) : mon / notre / nos dossier ou référentiel, mes élèves, « par l'inspection », « la commission a… », répondre à la commission.
- Test : 21 formulations d'inspection captées, 20 questions de professeurs non captées. 88 questions réelles des CSV du dépôt : aucune captée. Suite : 1 430 tests OK.

— Claude

## 26/11/2026 — Claude : relecture de 7 questions réelles (21–25/11, gpt-4.1)
- Version f56ecaa :
  - APSA non certificative : juste.
  - Lycée agricole : à nuancer, la réponse dit « dans l'académie de Normandie » alors que l'académie n'est pas précisée.
  - Redoublant de terminale : prudente, mais lacune documentaire.
  - Lycée pro « 2 meilleures notes » (Grenoble) : fausse en portée, la règle du BA 549 d'Aix est présentée comme générale.
- Version ee49af0 :
  - SSS : juste.
  - Vestiaires : partielle, déjà corrigée le 22/11.
  - Répondre à un lycée : fausse ; elle va maintenant à la fiche côté inspection (vérifié).
- Corrections (fiches seulement) :
  - CFA / lycée agricole (`complement_cyclades_cas_pratiques.txt`) : portée commune à toutes les académies ; les guides de Corse, Normandie et Besançon ne sont cités que comme sources, plus dans la marche à suivre.
  - CAP / meilleures notes (`examens/complement_reponses_validees.txt`) :
    - CAP 2 épreuves, bac pro 3 ;
    - le choix (meilleures notes ou épreuves retenues en début d'année) dépend des consignes de l'académie ;
    - ligne « Aix-Marseille uniquement » pour le BA 549 ;
    - solution logicielle (un groupe par combinaison, article 17 R4) quand l'académie le permet.
  - `portee_academique.json` régénéré.
  - Fiche iPackEPS lycée : la solution « meilleures notes » est conditionnée à la consigne EPS de l'académie.
  - Empreintes (registre, navigation_restore_pilot) mises à jour. Suite : 1 430 tests OK.
- Reste à faire : fiche « redoublant de terminale et note d'EPS », à écrire après lecture de la note de service du 25/08/2025 (NOR MENE2523745N) et de la page Eduscol « Redoublement et conservation des notes au bac GT ». La fiche « sans consigne écrite » affirme à tort qu'aucun texte national n'existe.
- Non rejoué : les deux questions (lycée agricole, lycée pro) arrivent par la recherche, pas par le catalogue. Il faut les reposer en ligne.

— Claude

## 26/11/2026 — Claude : fiche « redoublant de terminale et note d'EPS » (textes fournis par Thierry)
- Lus : la note de service du 25/08/2025 (NOR MENE2523745N, partie IV.A) et la page Éduscol « Redoublement et conservation des notes au bac GT » (février 2026).
- Nouvelle fiche `data/examens/textes_2026_11_26/bac_gt_redoublant_conservation_note_eps.txt` (bac GT uniquement) :
  - un candidat scolaire qui redouble la terminale ne conserve pas sa note d'EPS : il est réévalué en CCF. L'EPS relève du contrôle continu, et les notes de contrôle continu de terminale ne sont pas conservées ;
  - la conservation des notes ≥ 10 pendant 5 sessions ne vaut que pour les épreuves terminales du 1er groupe, dont l'EPS ne fait pas partie ;
  - la règle est une déduction des textes (aucune phrase spécifique à l'EPS) : c'est indiqué dans la fiche.
- Fiche « sans consigne écrite » : la ligne redoublant renvoie maintenant à la nouvelle fiche pour le bac GT ; pour le bac pro et le CAP, faire confirmer par le service des examens.
- Tutoriel Cyclades de Créteil (R3, dispense automatique d'EPS) : ajout d'un avertissement, ce comportement ne vaut pas règle pour un redoublant scolaire du bac GT (texte prioritaire).
- Catalogue : motifs redoublement / échec + EPS, CCF, note ; exclusion du redoublement en seconde, en première, au collège, en BTS. Suite : 1 430 tests OK.
- À reposer en ligne : la question réelle du 23/11.

— Claude

## 26/11/2026 — Règle de Thierry : toute réponse douteuse est accompagnée des textes
- « Chaque réponse douteuse doit être accompagnée des textes », juste sous la réponse.
- Douteuse veut dire : réponse déduite de plusieurs textes, règle propre à une académie, contradiction entre sources (texte / tutoriel logiciel), ou fiche « à confirmer ».
- Mise en œuvre (fiches, pas de consigne IA) : la fiche porte une ligne « Réponse directe — textes à l'appui » avec les citations exactes (référence + phrase entre guillemets), vérifiées mot pour mot contre le texte source.
- Fait : fiche redoublant bac GT (Éduscol × 2, MENE2523745N IV.A × 2). Les 4 citations ont été vérifiées contre les textes fournis.
- Reste : 48 fiches au statut « à confirmer » à passer en revue selon cette règle, ainsi que la fiche « sans consigne écrite ».

— Claude

## 26/11/2026 — Claude : « textes à l'appui », 1er lot de fiches Examens (à partir des copies du dépôt)
- Les textes MENE2531948N, MENE2505383C et MENE2517122C étaient déjà dans `data/commun/textes_sources/`. Je les avais redemandés à tort ; ils sont identiques à ceux collés par Thierry le 26/11.
- Ajouté `sources/officiels/2026-11-26/` : MENE2523745N et la page Éduscol 5655 (redoublement). Ce dossier n'est pas indexé par le hub.
- Nouveau test `tests/test_textes_a_l_appui.py` : chaque citation « … » d'une ligne « Réponse directe — textes à l'appui » doit figurer mot pour mot dans une copie de texte officiel du dépôt. 61 citations vérifiées.
- Fiches complétées :
  - gt_inaptitude_demarche ;
  - formalites_signatures_ccf ;
  - f6 (protocoles adaptés) ;
  - protocole_adapte_en_cours_annee ;
  - memoire 004 (champs d'apprentissage) ;
  - harmonisation_cloture_remontee ;
  - complement_reponses_validees (CAP ; élève inapte toute l'année) ;
  - memoire 012 (absences) ;
  - complement_note_de_service_bac_gt_2026 (10 sections).
- Corrections de fond relevées en lisant les textes :
  1. Le protocole d'évaluation du bac GT est transmis « à la commission académique pour validation », et non « au recteur ».
  2. En voie professionnelle, la co-évaluation « n'est pas prévue par les circulaires » (au lieu de « n'est pas réglementaire »).
  3. Pour l'inaptitude temporaire, le bac GT transmet l'adaptation à la commission « pour information », alors qu'au bac pro et au CAP la commission est sollicitée pour « valider » : la fiche protocole_adapte confondait les deux.
  4. Ajouté pour le bac pro et le CAP : un candidat absent sans justification à toutes les situations d'évaluation est déclaré « absent », ce qui entraîne la non-délivrance du diplôme (fiche « élève inapte toute l'année »).
  5. La règle du BA 549 est marquée « Aix-Marseille uniquement » dans memoire 004.
- Reste à faire :
  - cas_concrets_lots_inaptes_coevaluation_etranger (37 ko) ;
  - correspondant_04 ;
  - complement_cyclades_protocoles_cas_enseignant ;
  - guide_national_inaptes_partiels_temporaires : le guide n'est pas dans le dépôt ;
  - dispense_inaptitude_presence_cours : l'arrêté du 13/09/1989 et l'article R. 312-2 ne sont pas dans le dépôt ;
  - fiches purement logicielles (Santorin, Cyclades, vidéos) : rien à citer.

— Claude

## 26/11/2026 — Claude : affichage « 📜 Textes à l'appui » sous la réponse (accord de Thierry)
- `exact_source_answer.py` : nouvelle fonction `_textes_appui(packets)`, appelée dans `with_short_answer` (moteur des collègues) et `with_common_pool`, juste après la réponse courte et avant les liens et les extraits repliés.
- Fonctionnement : elle reprend telles quelles les lignes « Réponse directe — textes à l'appui » des fiches réellement citées par la réponse, et seulement la section concernée quand une fiche contient plusieurs situations. Le bloc n'apparaît que si une fiche citée en contient une : sans ligne d'appui, l'affichage est inchangé.
- Aucun appel IA supplémentaire et aucun texte rédigé par le programme : les citations sont celles des fiches, contrôlées mot pour mot par le test.
- Les réponses relues du catalogue (réponses documentées sans IA) ne sont pas concernées.
- Tests : 3 tests d'affichage ajoutés dans `tests/test_textes_a_l_appui.py`. Suite : 1 434 tests OK.
- À vérifier en ligne : la question du redoublant (onglet Examens, lycée GT), et une question d'absence injustifiée au CCF.

— Claude

## 29/11/2026 — Claude : relecture de 3 questions réelles (26–27/11, gpt-4.1)
- « Comment importer les élèves depuis Pronote ? » (collège, bc5c71f) : à nuancer. La procédure du fichier CSV est juste, mais le point essentiel n'arrive qu'en 7e ligne : les élèves arrivent dans les classes sans fichier, depuis le rectorat. Fiche 066 (article 88) : ajout d'une ligne « Réponse directe » placée en tête, qui donne d'abord cet import puis le CSV pour remplir un groupe.
- « Les classes ont le même nom que les groupes » (lycée pro) : juste. Un groupe ne peut pas porter le nom d'une classe ; si la classe est entière, passer en « mode seul ou mixte » ; renommer un groupe dans [Groupes].
- « Pas de groupe possible pour insérer des élèves » (lycée pro) : partielle. La réponse dit de vérifier que le groupe existe, mais pas comment le créer. Fiche groupes_as_sss_placement_eleves : ajout d'une ligne « Réponse directe » sur le panneau de droite vide (créer le groupe dans [Groupes] > [Créer un groupe] ; au lycée en menus, classe en « Mode Groupe », groupes créés à la main).
- Rien d'autre changé. Suite : 1 434 tests OK.

— Claude

## 30/11/2026 — Claude : question réelle « comment supprimer des élèves de iPackEPS ? » (lycée pro, e2bd616)
- Réponse juste : il n'existe pas de suppression ; [<-- Enlever] retire seulement d'un groupe ; contournement de la classe « inactif » ; un élève parti disparaît après l'actualisation.
- Manque : la réponse ne disait pas quoi faire quand l'élève revient à chaque import. Ajout d'une ligne dans la situation « élèves inactifs » (`data/ipack/complement_reponses_validees.txt`) :
  - SIECLE n'est pas à jour, prévenir l'administration ;
  - en attendant, aucun protocole et l'alerte « sans groupe » est à ignorer.
- Question copiée dans la banque (Q01539). Suite : 1 434 tests OK.

— Claude

## 07/12/2026 — Claude : relecture de 5 questions réelles (01–07/12, onglet Textes)
- « Intervenant extérieur à l'AS ? » : juste.
- « Intervenant sans l'enseignant à l'AS ? » : la réponse (« non ») est plausible mais mal étayée. Elle s'appuie sur la responsabilité de l'enseignant et sur une fiche de surveillance en cours d'EPS. Le texte qui trancherait est celui des statuts obligatoires des AS (R. 552-2) : non ajouté, en raison de la règle « rien sur l'UNSS » ; question posée à Thierry.
- « Le droit de filmer des élèves ? » : partielle. La réponse ne demande l'accord qu'« pour utiliser ou diffuser », alors que l'enregistrement lui-même suppose l'accord écrit préalable.
- « Vidéo différée sur tablette pour valider des figures en gym » : fausse. Le hub l'a classée HORS PÉRIMÈTRE, aucun mot du filtre de l'onglet Textes ne correspondant.
- « Tableau Excel des tests physiques ? » : pas de réponse (« pas trouvé »), faute de ligne « Réponse directe » sur le tableur.
- Corrections :
  1. `app.py`, filtre hors périmètre de l'onglet Textes : ajout du vocabulaire image et numérique (vidéo, filmer, tablette, caméra, photo, image, tableur, excel, données, gym, figures, tests…). Les 3 questions réelles sont ajoutées à `tests/test_hors_perimetre.py`, et une question météo y reste rejetée.
  2. `droit_image_eleves_photos_videos.txt` : réponse directe « filmer en cours d'EPS, même sans diffusion » :
     - accord écrit préalable, en pratique l'autorisation de l'établissement ;
     - un élève sans autorisation n'est pas filmé ;
     - appareil de l'établissement, pas de téléphone personnel ;
     - stockage de l'établissement, effacement après usage ;
     - textes à l'appui : CNIL et académie de Nancy-Metz, citées comme sources.
     Motif de catalogue élargi (vidéo, tablette, caméra), sans la vidéosurveillance.
  3. Fiche RGPD (021) : réponse directe « tableur des résultats des élèves ». Oui, mais c'est un traitement de données sous la responsabilité du chef d'établissement : données utiles seulement, aucune donnée médicale, stockage de l'établissement ou de l'ENT, pas de diffusion, suppression ensuite, chef d'établissement et DPD si le fichier est partagé.
  4. Extraits cités conservés dans `sources/officiels/2026-12-07/` (vérifiés par le test des citations).
- Suite : 1 435 tests OK.

— Claude

## 07/12/2026 — Claude : fiche AS tirée du code de l'éducation (accord de Thierry : « code de l'éducation oui, technique UNSS non »)
- Nouvelle fiche `data/textes/textes_2026_12_07/association_sportive_code_education_intervenant.txt` (onglet Textes) :
  - articles L. 552-2 et R. 552-2 : AS obligatoire, comité directeur présidé par le chef d'établissement, animation par les enseignants d'EPS ;
  - un personnel qualifié « peut assister l'équipe pédagogique, à la demande et sous la responsabilité de cette dernière », avec l'agrément du comité directeur ;
  - le texte ne détaille pas la présence physique de l'enseignant à chaque séance : pour un cas précis, la décision revient au chef d'établissement, président de l'AS ;
  - les règles techniques UNSS sont explicitement hors champ.
- Statut : à confirmer sur Légifrance (texte lu dans une reproduction du SNEP-FSU). Extraits conservés dans `sources/officiels/2026-12-07/` et vérifiés par le test des citations.
- Catalogue : motif « AS / association sportive / UNSS » associé à « intervenant, personnel qualifié, entraîneur, préside, comité directeur, sans l'enseignant ». Le verbe « tu as » et l'intervenant en cours d'EPS ne déclenchent pas la fiche (tests ajoutés).
- `text_inventory.py` : le préfixe `association_sportive` est classé dans le domaine 04 ; classement régénéré.
- Suite : 1 436 tests OK.

— Claude

## 25/12/2026 — Claude : bascule du moteur sur gpt-6-luna (décision de Thierry : « partons sur Luna », envoi validé à 14 h 38)
- Contexte : OpenAI arrête gpt-4.1, gpt-4.1-mini et gpt-4o-mini le 14/01/2027 et désigne gpt-6-luna comme remplaçant (page des retraits, consultée le 25/12/2026). Prix de Luna : 0,10 $ / 0,50 $ par million de jetons, contre 2 $ / 8 $ pour gpt-4.1. Son réglage de réflexion vaut « medium » par défaut ; il est forcé à « none ».
- Nouveau module `openai_direct.py` : appel direct de l'API Chat Completions (urllib, comme l'adaptateur Albert), sans passer par llama-index, qui ne connaît pas forcément le nom gpt-6-luna.
  - Paramètres envoyés : `reasoning_effort: none`, `max_completion_tokens`, `temperature: 0`. Si le modèle refuse la température, un seul nouvel essai sans elle.
  - Une réponse tronquée est refusée. Les compteurs de jetons restent lus par les traces.
- Moteur (choix des passages et rédaction, collègues et admin) : `openai_direct.modele()` construit Luna, avec Terra (gpt-6.1-terra) en secours, puis gpt-4.1 en dernier filet jusqu'au 13/01/2027 seulement.
- Le secours en cascade enregistre le modèle qui a réellement répondu. L'objet partagé `llm_defaut` n'a pas de secours, pour ne pas garder un état « en panne » d'une session à l'autre.
- Inchangé : les embeddings (text-embedding-3-small) et les essais admin « un modèle » (`openai_test_adapter`).
- Tests : `tests/test_openai_direct.py` (6 tests) ; 3 tests mis à jour. Suite : 1 446 tests OK.
- **Non testé en vrai** (pas de clé OpenAI dans l'atelier). Après le déploiement :
  1. une question en ligne ; vérifier dans le journal que le modèle est gpt-6-luna et que « secours » est vide ;
  2. rejouer les 37 B/H et le lot WEB01–WEB30 (référence : 35/37 en gpt-4.1).
  Si le score baisse nettement : Terra en principal (une ligne dans `openai_direct.py`).

— Claude

## 25/12/2026 — Claude : moteur « Sol » dans le rejeu admin (pour comparer avec Luna)
- Le hub redémarre bien avec Luna (page chargée après réveil, 14 h 55). Aucune question réelle n'a encore été posée depuis.
- Rejeu admin : nouveau moteur « Sol cherche et rédige » (`gpt-6.2-sol`, réflexion « low », la plus basse possible pour Sol ; sortie maximale de 4 000 jetons, qui incluent la réflexion ; sans secours). Il n'agit que dans un lot de rejeu et ne touche pas aux collègues.
- Le moteur « gpt41_tout » est renommé « Luna cherche et rédige » : depuis la bascule, il appelle Luna.
- Lot de comparaison conseillé : les 37 B/H (B01–B32 dans `docs/questions_boite_ipack_2025-2026.json` et H01–H05), notés 35/37 en gpt-4.1. Le passer une fois avec Luna, une fois avec Sol, et comparer les deux CSV avec la même grille.
- Tests : 2 tests ajoutés, 2 tests mis à jour. Suite : 1 448 tests OK.

— Claude

## 29/12/2026 — Claude : première question réelle sous Luna (BPJEPS mineur)
- Question du 27/12 : « Un titulaire mineur d'un BPJEPS basket peut-il encadrer des élèves ? » Traitée par gpt-6-luna (version 1e872a8). Luna s'est abstenue : aucune fiche ne traitait l'âge. Classement de Thierry : « bonne attitude, fiche manquante ».
- La question semble venir d'un club plutôt que d'un professeur.
- Ajout dans `complement_statuts_personnels_eps.txt` : situation élargie (diplômé du sport, entraîneur, jeune majeur ou mineur, parent, ancien élève, service civique), réponse sur la responsabilité du professeur et la section sportive (MENE2334358C relue le 29/12), et renvoi au SDJES pour le cas d'un club hors école. L'âge d'accès au BPJEPS n'est PAS affirmé : sources contradictoires, Légifrance inaccessible.
- Routage : nouveau motif du catalogue ; 7 formulations captées, 5 voisines non captées (élève mineur qui rentre seul, arbitre au bac, moniteur de ski…).
- Suite de tests : 1 448 OK.

— Claude

## 29/12/2026 — Claude : rejeu des 37 sous Luna, comparaison avec Sol, essai « Luna low »
- Luna sans réflexion : 31/37 (gpt-4.1 : 35/37). À revoir : B25 et H04 (abstentions), B16, B29, H02, H05 (imprécises).
- Sol sur ces 6 : B16, B25, B29 et H05 justes ; H02 imprécise et H04 sans source, comme avec Luna (fiches et routage).
- Coût estimé pour 1 000 questions par mois : Luna environ 1 €, gpt-4.1 environ 20 €, Sol 25 à 30 €. Sol dépasse le budget annuel de 200 €.
- Rejeu admin : nouveau moteur « Luna « low » cherche et rédige » (gpt-6-luna, réflexion « low », sans secours), seulement dans un lot. Collègues inchangés.
- Tests : 1 449 OK.

— Claude

## 29/12/2026 10 h 53 — Claude : incident de production et correctif
- Après le push 2ee7e3c, le hub plantait sur chaque question (AttributeError `openai_direct.ESSAIS`, ligne 1906) : Streamlit avait gardé l'ancien module `openai_direct` en mémoire. Durée : quelques minutes.
- Correctif ece25ee (recharger le module), puis remplacé par une lecture `getattr(openai_direct, "ESSAIS", {})`, sans `importlib.reload` (règle du dépôt, test_targeted_repair).
- Leçon : un nouvel attribut d'un module importé ne doit pas être lu directement par app.py sans repli.
- Essai Luna « low » sur les 6 échecs : B25 et H05 justes ; B16, B29, H02 imprécises ; H04 sans source. Temps de 4,5 à 9 s par réponse. Sol : 4 sur 6.

— Claude

## 29/12/2026 11 h 15 — Claude : bascule des collègues sur Sol (décision de Thierry, « place Sol »)
- Motif : moteur le plus efficace au rejeu (environ 35/37 estimé, contre 33 pour Luna « low » et 31 pour Luna).
- `openai_direct.modele` : gpt-6.2-sol, réflexion « low », 3 000 jetons de marge de sortie pour la réflexion, délai de 60 s au moins. Secours seulement en cas d'échec : Luna sans réflexion, puis Terra. Le filet gpt-4.1 est retiré : il s'arrête le 14/01/2027.
- Rejeu admin : « Moteur des collègues — Sol » (gpt41_tout) ; essais « Luna sans réflexion », « Luna low », « Sol ».
- Coût estimé : environ 2,5 à 3 centimes par question, soit 13 à 16 € par mois au volume actuel, et 25 à 30 € pour 1 000 questions par mois. Thierry est prévenu : le budget annuel de 200 € suffit au volume actuel, pas à 1 000 questions par mois.
- Tests : 1 449 OK.

— Claude

## 29/12/2026 soir — Claude : fiches des réponses imprécises (B16, B29, H02, H04, DIEC)
- Examinateur non trouvé (cas_concrets…) : nouvelle « Réponse directe » dans l'ordre suivant : deux causes, deux actions, relance de la distribution ; on écrit au service des examens (la DIEC à Aix-Marseille) seulement si le problème persiste.
- Date limite de saisie (ipack_165, memoire_001) : « la division des examens de votre académie », sans renvoyer vers la DIEC d'Aix-Marseille un collègue dont l'académie n'est pas connue.
- B29 (k3) : piste du navigateur (ordinateur, Firefox ou Chrome à jour) ajoutée dans la fiche « Choisir AFLP » ; le motif capte aussi « ne sont pas actives ».
- B16 : formulation réelle ajoutée dans la fiche liste académique ; la fiche Accès n'est plus retenue quand la question parle de FCA ou de référentiel (faux positif sur « télécharger »).
- H02 (article 94) : « Réponse directe » qui traite l'accès d'abord (synchronisation, entrée [Chef établissement] / [Professeur EPS]), puis la pièce.
- H04 (projets_ou_les_trouver) : « Réponse directe » pour rédiger simplement : document déposé avec [Envoyer] pour les projets Étab, EPS et AS ; rubriques du projet et du bilan annuels SSS, sans saisie libre en un paragraphe documentée. Motif projet + bilan / rédiger.
- Aucune nouvelle information : tout vient de fiches déjà vérifiées. Tests : 1 449 OK. Le rejeu des 6 avec le moteur des collègues (Sol) reste à faire.

— Claude
