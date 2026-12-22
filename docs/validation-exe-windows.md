# Validation Windows du lancement intégré — 8 octobre 2026

Hôte : Windows 11 x64, Ryzen 5 9600X, Radeon RX 7900 XT, microphone BlackShark V3 Pro Chat et sortie BlackShark V3 Pro Game. Compilation avec Python 3.12.8, PyInstaller 6.13.0, Rust 1.92.0 et les outils MSVC présents sur le PC.

## Changements

- Exécutable Tauri avec service audio Python embarqué, sans terminal à lancer.
- Découverte et démarrage du moteur local w-okada v1.5.3.18a, attente de disponibilité, chargement du modèle au démarrage du flux et fermeture du moteur appartenant à l’application.
- Job Object Windows pour fermer le moteur si le service est tué, et surveillance du processus desktop.
- Réserve de deux blocs avant lecture, réamorçage après sous-alimentation et distinction entre attente initiale et incident audio.
- Préchauffage avec un signal non nul à la taille réelle des blocs, pour exercer l’inférence malgré le détecteur de silence du moteur. Refus explicite d’un réglage trop lent pour le temps réel.
- Recouvrement limité à 1024 échantillons. Copie ONNX exportée localement via le moteur ; original `.pth` conservé.

## Résultats exécutés

| Vérification | Résultat |
| --- | --- |
| Modèle original `.pth`, blocs de 4096 | Typiquement 112–140 ms de conversion pour 85,3 ms d’audio : retard inévitable |
| Modèle ONNX / DirectML, blocs de 8192, contexte 2048 | Une série de 20 conversions : médiane 77,8 ms, p95 109,4 ms, maximum 122,5 ms pour 170,7 ms d’audio |
| Flux matériel via le service source | 40 secondes, 233 blocs, aucun sous-remplissage de lecture, aucune perte de capture/sortie, aucun incident PortAudio |
| Flux matériel via le service PyInstaller | 15 secondes, 87 blocs, DirectML déclaré, aucun sous-remplissage ni bloc perdu |
| Pytest | 43 réussis, 1 ignoré, 1 avertissement de dépréciation AnyIO/Starlette |
| Vitest | 4 réussis |
| TypeScript et Vite production | Succès |
| Compilation Tauri Windows release | Succès, service embarqué |
| Lancement de l’exécutable à la racine | Fenêtre responsive, service extrait et lancé, moteur enfant présent, aucun client Electron w-okada ouvert |
| Interface native via WebView2 | Dashboard chargé avec service connecté et modèle ONNX sélectionné ; démarrage par le bouton, 10 secondes en DirectML sans bloc perdu, puis arrêt |
| Deuxième double-clic | Le second processus quitte ; une seule fenêtre VOXFORGE et un seul moteur restent actifs |
| Fermeture de la fenêtre | Moteur et service arrêtés ; surveillance du parent nettoie aussi le processus PyInstaller enfant |

Les tests matériels utilisent le microphone en direct sans enregistrement. Les compteurs vérifient le transport et la continuité des blocs ; ils ne constituent pas une écoute subjective de la qualité de la voix. La boucle complète Discord, la stabilité sur plusieurs heures et les performances pendant un jeu restent à valider. La réserve et les tampons WASAPI augmentent la latence ; aucune latence physique de bout en bout n’a été mesurée.

Le binaire local réutilise le dossier de moteur déjà présent. Ce travail ne produit pas une archive monofichier de plusieurs gigaoctets contenant tous les poids, ni une installation du pilote VB-CABLE sur un autre PC.

## Complément : sélection `.pth` et microphone virtuel

Le `.pth` sélectionné avec **Exiger DirectML** échouait parce que son chargement direct utilisait PyTorch. VOXFORGE prépare désormais le checkpoint de confiance sur CPU / float32, appelle l’exporteur ONNX de w-okada, valide le graphe et le conserve dans `models/<id>/optimized.onnx`. Le cache vérifie les SHA-256 de la source et de l’export. Le modèle visible et le fichier original restent des `.pth` ; l’exécution utilise la copie ONNX avec DirectML. La sélection d’une voix est aussi sauvegardée immédiatement depuis Dashboard et Voice Library.

Le pilote officiel signé VB-CABLE a été installé séparément sur ce PC. Windows et la liste des entrées Discord exposent **VB-Audio Virtual Cable — CABLE Output**. VOXFORGE utilise **CABLE Input (Windows WASAPI)** comme sortie, avec le microphone physique BlackShark comme entrée. Les callbacks de sortie de 512 échantillons et une latence PortAudio basse remplacent les callbacks de 8192 échantillons ; la taille des blocs d’inférence reste 8192. La capacité des files du profil local est de quatre blocs, avec deux blocs de réserve initiale.

| Vérification complémentaire | Résultat |
| --- | --- |
| `.pth` original sélectionné | Copie ONNX préparée et réutilisée ; rapport `source_format=pth`, `execution_format=onnx`, `optimized=true` |
| Fournisseur de synthèse | `DmlExecutionProvider` en premier dans le rapport réel du moteur |
| Boucle CABLE Input → CABLE Output sans IA | 112,7 ms, corrélation 1,0 ; mesure limitée au routage périphériques |
| Conversion d’un signal continu, puis microphone physique | 30 + 30 secondes, 351 blocs, aucun sous-remplissage, aucun bloc perdu en capture ou restitution, aucun incident PortAudio |
| Signal converti reçu sur CABLE Output | RMS maximal 0,0143, aucun incident de capture du câble ; aucun enregistrement conservé |
| Temps de conversion du signal continu | Dernier relevé 63,4 ms pour 170,7 ms d’audio ; ratio au préchauffage 0,455 |
| Régression Python | 49 tests réussis, 1 ignoré |
| Exécutable reconstruit, service embarqué | 20 secondes, 120 blocs, `.pth` sélectionné et exécuté en ONNX / DirectML, aucun incident ni bloc perdu |
| Sélection dans Voice Library | Passage ONNX → `.pth`, profil sauvegardé immédiatement ; sélection conservée après rechargement de l’interface |
| Build final | PyInstaller, TypeScript / Vite et Tauri Windows release réussis ; exécutable copié à la racine |

Le premier essai avec une capacité de trois blocs a perdu un bloc de restitution à la transition vers le microphone silencieux ; l’essai final avec quatre places n’en a perdu aucun. Ces essais locaux ne constituent ni une écoute subjective du modèle, ni une mesure de latence de l’appel Discord. La nouvelle entrée a été vérifiée dans Discord pendant qu’il utilisait encore le microphone BlackShark ; son choix reste à l’utilisateur pour son appel.

## Complément : parole, volume et concurrence avec un jeu

Le signal d’essai précédent ne suffisait pas à valider les pics sur de la parole. Une phrase française synthétisée localement avec Microsoft Paul est maintenant répétée dans le worker, au rythme des callbacks WASAPI réels. Les flux CABLE Input et casque sont ouverts simultanément, mais leurs données sont mises à zéro après le rendu de la FIFO : aucun test vocal n’est envoyé dans Discord et aucun microphone personnel n’est enregistré. Fortnite est resté ouvert ; un relevé Windows a observé 66 % d’utilisation de son moteur GPU 3D.

La capture accumule désormais les petits callbacks du pilote au lieu de demander à PortAudio des blocs de capture de 8192 avec une latence haute. Le maintien du seuil de silence est compté en échantillons, même lorsque sa durée traverse un bloc. Une enveloppe lissée stabilise le volume du modèle, fige son gain aux niveaux ambiants et précède un limiteur progressif. La conversion de fichiers applique la même chaîne. Aucun décalage de pitch supplémentaire n’est appliqué dans le profil vocal.

ContentVec utilisait les threads CPU par défaut d’ONNX Runtime. Une copie du graphe, identique en calcul et en poids, reçoit les métadonnées `ort_config` pour deux threads intra-op, un thread inter-op et une exécution séquentielle. Le moteur géré est lancé avec `ORT_LOAD_CONFIG_FROM_MODEL=1`. Le mécanisme est décrit et testé dans les [tests officiels ONNX Runtime](https://github.com/microsoft/onnxruntime/blob/main/onnxruntime/test/python/onnxruntime_test_python.py) ; la [documentation des threads](https://onnxruntime.ai/docs/performance/tune-performance/threading.html) explique leur concurrence. L’installation du moteur et ses poids d’origine restent intacts.

| Essai de parole de 40 secondes | Résultat |
| --- | --- |
| Avant limitation des threads, 8192 / contexte 4096 / index 0 | 232 blocs, 4 sous-remplissages sur chaque sortie, 2 pertes capture, 3 pertes restitution ; conversion médiane 123,1 ms, p95 336,5 ms, âge médian du bloc 897,3 ms |
| ContentVec limité, 6144 / contexte 4096 / index 0,25 / réserve 2 | 312 blocs, aucun sous-remplissage ni perte sur les deux sorties ; conversion médiane 66,1 ms, p95 118,7 ms, maximum 145,7 ms ; âge médian 382,9 ms |
| ContentVec limité, 8192 / contexte 4096 / index 0,25 / réserve 2 | 234 blocs, aucun sous-remplissage ni perte ; conversion médiane 73,4 ms, p95 115,9 ms, âge médian 510,5 ms |
| ContentVec limité, 6144 / contexte 4096 / index 0 / réserve 2 | 312 blocs, aucun sous-remplissage ni perte ; conversion médiane 69,8 ms, p95 106,8 ms, âge médian 416,2 ms |
| ContentVec limité, 4096 / contexte 4096 / index 0,25 / réserve 2 | 469 blocs, 1 sous-remplissage sur chaque sortie, aucune perte de bloc ; conversion médiane 53,9 ms, p95 85,8 ms, maximum 114,0 ms |

Le profil **Macron - naturel** retient 48 kHz, 6144 échantillons, contexte 4096, réserve de deux blocs, capacité de quatre blocs, RMVPE ONNX, pitch zéro, index 0,25, protection 0,5, seuil −65 dBFS et stabilisation du volume activée. L’ancien profil est sauvegardé séparément. Le modèle sélectionné est `EmmanuelMacron - ONNX`, qui dispose de l’index correspondant ; le `.pth` original et les autres voix sont conservés. Sélectionner une voix sans index remet automatiquement son taux d’index à zéro.

Sur l’essai à 4096, les blocs de parole au-dessus de −40 dBFS passent de −27,94 à −21,55 dBFS en moyenne énergétique après stabilisation, soit +6,40 dB. Le limiteur progressif traite 23 dépassements de son seuil sur environ 1,9 million d’échantillons, sans écrêtage dur. Cette mesure vérifie le gain, sans attester une ressemblance subjective.

Validation finale : **54 tests Python réussis, 1 ignoré ; 4 tests Vitest réussis**. PyInstaller, TypeScript / Vite et Tauri release compilent. Le nouvel exécutable lance le moteur avec le cache ContentVec, charge Macron ONNX / DirectML et traite 156 blocs en 20 secondes sans perte, incident PortAudio ni sous-remplissage. Ce dernier test utilise le mute pour ne pas transmettre le microphone dans l’appel ; les essais de parole ci-dessus exercent la conversion et les deux sorties avant leur mise à zéro. Les contrôles natifs de stabilisation du volume, taille 6144 et réserve 2 sont vérifiés, ainsi que la remise à zéro du taux d’index à la sélection d’egirl. Le profil Macron est ensuite restauré. La fermeture nettoie le service et le moteur.

Exécutable final `VOXFORGE AI.exe`, SHA-256 : `5F9A9B1041FB882DFDAE840B313279209710A8AD3E374CB573B6D649212D6913`.

Ces mesures comparent des essais successifs sous une charge variable. L’âge interne mesure le délai entre le début capturé du bloc et le callback de restitution ; il ne représente pas une latence acoustique ou Discord de bout en bout. Une écoute avec la voix réelle de l’utilisateur reste nécessaire pour juger le timbre et l’intonation. Aucun réglage ne garantit zéro latence ni une absence de coupure sous toute charge future.
