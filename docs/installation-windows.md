# Installation Windows

## Lancement sans commande

Double-cliquer sur `VOXFORGE AI.exe` ou sur le raccourci du Bureau. Le service Python est embarqué : Python, Node.js, Rust et Visual Studio ne sont pas nécessaires pour lancer cet exécutable compilé. WebView2 reste nécessaire.

Le moteur complet déjà installé sur ce PC est découvert dans `.local/wokada-v1/MMVCServerSIO`, à côté de l’exécutable. Pour déplacer l’application, conserver le dossier du moteur avec elle ; un dossier `engine/` est également reconnu. Ne pas copier uniquement l’exécutable sur un autre PC en laissant les bibliothèques et les poids du moteur derrière.

VOXFORGE lance le serveur en arrière-plan sans son client Electron. Il attend `/info` avant de charger la voix et ferme les processus qu’il a créés à la sortie. Un moteur déjà actif est réutilisé et reste sous le contrôle de son propriétaire. Les modèles importés et réglages du moteur géré sont dans `%LOCALAPPDATA%/VOXFORGE AI/engine` ; les logs sont dans `engine/server.log`. Le service embarqué est extrait dans `%LOCALAPPDATA%/ai.voxforge.desktop/runtime`.

Le profil réglé sur ce PC sélectionne le `.pth` `EmmanuelMacron`, DirectML, le microphone BlackShark et la sortie **CABLE Input**, à 48 kHz, avec 8192 échantillons, quatre places en file et deux blocs de réserve de lecture. Sur Radeon / DirectML, le premier chargement exporte automatiquement une copie ONNX validée, réutilisée ensuite. Le fichier `.pth` d’origine et son entrée de bibliothèque sont conservés. Les callbacks de sortie de 512 échantillons évitent d’envoyer de gros blocs au tampon VB-CABLE.

## Outils de développement

Installer explicitement Python 3.12 x64 depuis python.org, Node.js 22/24 depuis nodejs.org, Rust depuis rustup.rs et Visual Studio Build Tools avec **Développement Desktop C++ / SDK Windows**. Tauri nécessite WebView2 ; Windows 11 le fournit habituellement, à vérifier sur le PC. Les scripts de ce dépôt n’installent pas silencieusement ces outils.

Exécuter `scripts/install.ps1`, puis `scripts/start.ps1`. Le service Python est un processus enfant géré par Tauri ; son port est dynamique et son jeton aléatoire est transmis par stdin. Il s’arrête à la fermeture du desktop. Les réglages sont dans `%LOCALAPPDATA%\VOXFORGE AI`, sauf surcharge `VOXFORGE_DATA_DIR`.

## Moteur w-okada

Référence officielle : <https://github.com/w-okada/voice-changer>. Le connecteur actuel cible les handlers **v1** inspectés au commit `d8ef15799470193f7c8176ef471245753a656626`. Il ne suppose aucune API v2.

Télécharger explicitement une distribution **v1 Windows ONNX / DirectML** depuis les liens du projet officiel. Sa documentation renvoie notamment vers <https://huggingface.co/wok000/vcclient000>. Choisir une archive v1, lire ses conditions et vérifier la signature ou le checksum publié lorsqu’il existe. La taille, le contenu et les licences dépendent de l’archive : aucun résultat de téléchargement ni version binaire validée n’est annoncé ici. **Les nouvelles distributions vcclient v2 ne sont pas automatiquement compatibles avec ce connecteur.**

Décompresser dans un dossier neuf. Ne pas écraser une installation existante. Utiliser les instructions de cette distribution pour la démarrer localement sur le port 18888. Laisser **audio serveur désactivé** : la capture et la restitution appartiennent à VOXFORGE. Ne pas utiliser un autre client de conversion simultanément avec le même moteur.

La compilation source du moteur utilise un environnement Python distinct ; les anciens pins de son `server/requirements.txt` ne sont pas ceux de VOXFORGE et comprennent ONNX Runtime GPU/CUDA. **Ne pas installer ce fichier dans `.venv` VOXFORGE**. La documentation de développement du commit étudié vise Python 3.10 et ne garantit pas le fonctionnement source Windows natif. La distribution Windows officielle est la voie à tester d’abord.

Dans VOXFORGE, **Vérifier la connexion** contrôle `/info` et la structure des slots ; **Charger le modèle** importe vos fichiers et applique les réglages. Le slot doit être déclaré libre par le moteur ; aucun slot déclaré occupé ne sera remplacé. Ces actions écrivent dans le répertoire de modèles du moteur et peuvent modifier ses réglages persistants.

## Modèle vocal

Aucun modèle n’est embarqué ni téléchargé. Importer une voix personnelle ou un modèle dont la licence et les autorisations permettent l’usage prévu. Consigner cette provenance dans l’import.

- `.onnx` : export RVC w-okada avec F0, entrées `feats`, `p_len`, `pitch`, `pitchf`, `sid`, sortie `audio` et métadonnées `metadata`. Une validation de structure n’atteste pas la qualité vocale.
- `.pth` : source de confiance obligatoire. Le moteur upstream emploie `torch.load`. Sur Radeon / DirectML, VOXFORGE charge le checkpoint sur CPU en float32 pour l’exporteur du moteur, valide le graphe résultant et conserve une copie ONNX interne associée au SHA-256 du fichier source. Cela utilise les architectures RVC prises en charge par cet exporteur.
- `.index` : sélectionner l’index correspondant lors de l’import desktop. Un taux d’index non nul sans index est refusé.

Avec une Radeon, sélectionner le `.pth` ou un ONNX compatible et **Exiger DirectML**, puis consulter le rapport de pipeline. Si DirectML échoue, conserver les logs ; tester le CPU explicitement avec l’adaptateur −1 en décochant **Exiger DirectML**. Les extracteurs HuBERT/F0 et le synthétiseur peuvent utiliser des backends différents.

## VB-CABLE et Discord

Pilote officiel : <https://vb-audio.com/Cable/>. Il a été installé séparément sur ce PC ; **VB-Audio Virtual Cable — CABLE Output** apparaît désormais dans la liste des entrées Discord. Sur un autre PC, installer le pilote signé selon les instructions du fournisseur et redémarrer si demandé. L’exécutable VOXFORGE n’embarque pas l’installateur du pilote.

- VOXFORGE : vrai microphone → sortie **CABLE Input**.
- Discord : entrée **CABLE Output** → sortie casque.
- Monitoring VOXFORGE : casque, distinct de CABLE Input.

Choisir de préférence les entrées **Windows WASAPI** dans la liste. La fréquence doit être disponible sur tous les périphériques sélectionnés. Pour le premier test, configurer 48 kHz. Les identifiants audio peuvent changer après déconnexion ; l’application vérifie également le nom et le backend enregistrés et exige une nouvelle sélection s’ils diffèrent.

Dans **Mixer**, « Stabiliser le volume de la voix IA » compense progressivement les sorties faibles du modèle. Le seuil de silence ferme le signal avec un maintien de 150 ms et un relâchement de 80 ms. Le pitch à zéro conserve la hauteur demandée au moteur, sans transposition supplémentaire. Dans **Settings**, la réserve de lecture absorbe les variations de calcul ; la réduire peut provoquer des coupures. Les petits tampons WASAPI sont indépendants de la taille des blocs d’inférence.

Le moteur géré utilise une copie de ContentVec dans `engine/onnx` avec deux threads CPU. Les poids et le graphe de calcul restent identiques à l’original ; seules des métadonnées de session ONNX Runtime sont ajoutées. Le cache dépend du SHA-256 de la source. Cela ne modifie pas une installation w-okada extérieure à l’application.

## Désinstallation

Fermer VOXFORGE et le moteur. Désinstaller le desktop via les paramètres Applications Windows si un installateur a été utilisé. En mode développement, supprimer le dossier du projet après avoir sauvegardé vos fichiers.

Les modèles/profils dans `%LOCALAPPDATA%\VOXFORGE AI` sont conservés ; leur suppression est une action distincte, facultative. Désinstaller VB-CABLE uniquement avec la procédure officielle si vous n’en avez plus besoin. Les scripts ne suppriment pas vos enregistrements d’origine ni une installation w-okada externe.
