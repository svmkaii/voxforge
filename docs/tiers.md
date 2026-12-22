# Sources et licences

## Code étudié

- w-okada/voice-changer : <https://github.com/w-okada/voice-changer/tree/d8ef15799470193f7c8176ef471245753a656626>, licence MIT. Copie complète dans `licenses/w-okada-MIT.txt`. Les deux handlers de tests sont repris sans modification et sont identifiés dans `tests/vendor/README.md`. Aucun moteur complet ni poids n’est redistribué.
- RVC-Project/Retrieval-based-Voice-Conversion-WebUI : commit `81eed5e8f68b6bed1789f682fe78cdd324495afc`, licence MIT, copie dans `licenses/RVC-MIT.txt`. Référence d’architecture et d’étude du support AMD ; aucun code d’entraînement n’est intégré.
- Contraintes DirectML : <https://onnxruntime.ai/docs/execution-providers/DirectML-ExecutionProvider.html>. Un test ONNX séparé respecte sessions séquentielles et absence de memory patterns.
- VB-CABLE : <https://vb-audio.com/Cable/>. Pilote externe soumis à ses propres conditions ; il n’est pas redistribué ni installé par ce dépôt.

Les licences des modèles, jeux de données, HuBERT et RMVPE ne se déduisent pas de celles des logiciels. L’utilisateur doit sélectionner explicitement des fichiers autorisés et consigner source/licence/provenance. Il n’existe aucun modèle de test vocal embarqué.

## Dépendances distribuées

Les versions exactes sont conservées dans `uv.lock`, `package-lock.json` et `apps/desktop/src-tauri/Cargo.lock`. Avant distribution d’un installateur, inventorier les notices de ces dépendances et des bibliothèques natives incluses (notamment PortAudio et libsndfile, ainsi que ONNX Runtime). Préserver les obligations de leurs licences. Le packaging Windows n’a pas encore été exécuté ; les notices complètes d’un artefact final ne sont donc pas annoncées comme vérifiées.

Le code original VOXFORGE est sous MIT (`LICENSE`). Aucune revendication de droits sur les modèles ou voix externes n’y est incluse.
