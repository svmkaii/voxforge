# Résultats exécutés — 8 octobre 2026

Hôte : Linux Debian 13 x86_64 ; Python 3.12.14, Node 24.19.0, Rust 1.90.0. Aucun microphone, périphérique VB-CABLE ni GPU Windows présent. Les commandes ont conservé leur code de sortie ; aucune assertion n’a été désactivée.

| Vérification | Résultat exécuté |
|---|---|
| Ruff (`services`, `scripts`, `tests`, hors références officielles inchangées) | Succès |
| Pytest | **39 tests réussis**, aucune erreur ; un avertissement de dépréciation AnyIO/Starlette |
| Vitest | **4 tests réussis** |
| TypeScript + Vite production | Succès ; interface compilée dans `dist/` |
| Rust `cargo check --locked --target x86_64-pc-windows-gnu -j 4` | Succès, y compris API Windows DXGI/D3D12 et hôte Tauri ; vérification de compilation, sans exécution Windows ni linkage d’un installateur |
| Playwright / Chromium système | **3 tests réussis** sur le service réel ; chargement, profils persistants, import protégé, erreurs matérielles et opération ONNX CPU |
| ONNX CPU | Opération Add réellement exécutée, résultat numérique vérifié |
| Transport RVC | PCM binaire Socket.IO et REST testés contre les deux handlers officiels non modifiés, avec un double de moteur déterministe |
| Service compilé | `/api/health`, `/api/status`, `/api/diagnostics` et interface HTTP vérifiés ; zéro périphérique audio détecté |
| Scripts de service cloud | Démarrage, réutilisation du processus existant, arrêt et nouveau démarrage vérifiés après correction du cas de processus zombie |
| Références tierces | Copies des deux handlers comparées octet par octet au commit officiel étudié |
| État Git | Dépôt initial sans commits ni fichiers ; uniquement les nouveaux fichiers de développement attendus. Pas de push GitHub |

**Non exécutés** : inférence d’un véritable modèle vocal, capture d’un microphone physique, WASAPI matériel, DirectML RVC sur RX 7900 XT, routage VB-CABLE/Discord, tests en jeu, qualité du français, latence physique complète, packaging et installation Windows. Les scripts PowerShell et le workflow CI sont fournis mais n’ont pas été exécutés sous Windows.

Le graphe ONNX de diagnostic et les fixtures de tests ne sont pas des voix IA et n’apparaissent pas dans la bibliothèque de production. Aucun moteur complet, modèle vocal ni jeu de données n’a été téléchargé. Les fonctionnalités Voice Studio, entraînement et soundboard restent non implémentées.

Le script d’installation cloud et les instructions de démarrage sont sauvegardés séparément dans le brouillon de configuration. Cette sauvegarde n’est ni une publication ni une validation de restauration dans une nouvelle tâche.
