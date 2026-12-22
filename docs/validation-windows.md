# Validation Windows / RX 7900 XT / Discord

Toutes les cases suivantes restent **non exécutées sur le PC cible**. Consigner la date, les versions des pilotes/moteurs/modèles et les résultats ; ne pas remplacer les observations par les objectifs de latence.

## 1. Installation et audio naturel

- Exécuter `scripts/install.ps1` puis `scripts/verify.ps1`. Conserver les codes d’erreur et les journaux.
- Lancer Tauri. Confirmer le nom exact de la Radeon, la mémoire dédiée DXGI et la version du pilote dans Performance.
- Actualiser les périphériques. Sélectionner le microphone physique, **CABLE Input (WASAPI)** et le casque pour le monitoring. Configurer 48 kHz partout.
- Passer en voix naturelle et démarrer. Parler : le niveau d’entrée doit varier, la sortie ne doit pas rester silencieuse, l’écoute casque doit être intelligible.
- Tester le mute : aucune voix ne doit sortir, même avec des blocs déjà en file. Désactiver/réactiver le monitoring entre deux flux.
- Arrêter puis changer de microphone. Débrancher le microphone pendant un flux : vérifier l’arrêt et le diagnostic, puis reconnecter et resélectionner.
- Tester un périphérique occupé ou une fréquence non prise en charge : une erreur doit être visible, aucun succès annoncé.
- Exécuter la boucle VB-CABLE dans Performance, flux arrêté. Le signal doit revenir avec une corrélation fiable. Cette mesure **exclut l’IA et Discord**.

## 2. Inférence RVC

- Installer séparément un moteur w-okada **v1** et un modèle RVC autorisé ; noter leur source, version, licence et SHA-256. Aucun modèle légalement choisi n’a encore été fourni pour ce projet.
- Audio serveur w-okada désactivé, aucun autre client actif. Vérifier la connexion, importer le modèle, charger avec CPU (adaptateur −1).
- Tester un enregistrement autorisé WAV/FLAC depuis AI Engine. Écouter le WAV produit : les mots, le français, les consonnes, l’intonation et la cible vocale doivent être évalués humainement. Une sortie non nulle ne valide pas sa qualité.
- Tester un modèle corrompu et un ONNX incompatible : import/chargement refusé, message visible.
- Charger l’ONNX compatible avec adaptateur GPU et **Exiger DirectML**. Confirmer `DmlExecutionProvider` dans l’inferencer RVC et vérifier séparément l’embedder/F0. Une erreur ou un repli CPU ne doit pas être présenté comme un succès AMD.
- Démarrer le flux IA. Vérifier que la voix change réellement et que le contrôle de voix naturelle permet un retour clair sans fuite des anciens paquets.
- Stopper, sélectionner un autre modèle puis redémarrer. Le changement à chaud entre deux modèles n’est pas pris en charge par cette version.
- Tester l’absence du moteur et son arrêt pendant la session : sortie coupée, erreur visible, aucune voix naturelle envoyée implicitement.

## 3. Comparaison CPU / DirectML

Après import et configuration du moteur, depuis la racine :

```powershell
.venv\Scripts\python.exe scripts\convert.py extrait-autorise.wav resultat.wav --model-id ID_DU_MODELE --benchmark-directml
```

Les deux passes utilisent le même extrait, modèle et paramètres de blocs. Elles mesurent les allers-retours après préchauffage et produisent deux fichiers réels. Le passage DirectML est refusé si le fournisseur demandé n’est pas déclaré ; ce test ne profile pas la répartition de chaque opération du moteur. Noter aussi le backend HuBERT/F0.

Comparer qualité, moyenne/max moteur, incidents et impact CPU. Répéter avec un jeu utilisant le GPU. **Aucun résultat RX 7900 XT ni <100/150 ms n’est fourni avant ces essais.**

## 4. Discord et sessions longues

- Entrée Discord **CABLE Output**, sortie **casque**. Vérifier le signal dans son test micro, puis avec un interlocuteur averti de la voix synthétique.
- Vérifier l’absence d’écho et de boucle. Si les traitements Discord dégradent la voix, comparer ses options de suppression de bruit, gain automatique et détection vocale ; conserver la configuration qui fonctionne sur ce PC.
- Conversation de 30 minutes, silence, débit rapide en français et changement naturel/IA. Observer pertes de blocs, sous-alimentations et stabilité.
- Répéter pendant un jeu, minimiser VOXFORGE, tester les raccourcis, puis veille/réveil Windows. Une veille peut nécessiter l’arrêt et le redémarrage du flux dans cette version.
- Mesurer la latence perçue et consigner les métriques internes. Pour la latence physique complète, une capture synchronisée du signal d’origine et reçu via toute la chaîne est nécessaire. La version 0.1 **n’implémente pas encore une mesure IA/Discord complète** ; ne pas sommer les compteurs pour la prétendre mesurée.

## 5. Packaging et fonctionnement hors ligne

- Exécuter `scripts/build.ps1` sur Windows et installer l’artefact dans un profil propre.
- Vérifier que le service Python embarqué démarre sans Python global, et qu’il s’arrête à la fermeture du desktop.
- Avec le moteur, les modèles, les dépendances et le pilote déjà installés, déconnecter Internet : vérifier que les opérations locales restent utilisables.
- Vérifier les notices des dépendances et les obligations de distribution avant de partager l’installateur. L’artefact n’est pas signé par ce projet.

Voice Studio, entraînement et soundboard ne sont pas couverts : ils ne sont pas encore implémentés. Leur développement suit la validation de la chaîne principale demandée.
