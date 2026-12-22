# Architecture et moteur AMD

```mermaid
flowchart LR
  UI[React / TypeScript] --> Host[Tauri / Rust]
  Host --> API[Service Python local authentifié]
  API --> DB[(SQLite / modèles locaux)]
  Mic[Microphone physique] --> Capture[PortAudio / WASAPI partagé]
  Capture --> Queue[File PCM bornée]
  Queue --> Worker[Worker gains / gate]
  Worker --> RVC[w-okada v1 : HuBERT + F0 + RVC + SOLA]
  RVC --> Out[Limiteur / file de sortie]
  Worker -->|voix naturelle explicite| Out
  Out --> Cable[CABLE Input]
  Cable --> Discord[CABLE Output / Discord]
  Out --> Monitor[Casque de monitoring]
```

Le moteur w-okada s’exécute séparément ; son installation ne fait pas partie du service empaqueté. Cela réutilise une chaîne RVC existante plutôt que d’inventer un contrat voix-vers-voix pour des graphes ONNX arbitraires. Le mode naturel est un vrai routage PCM indépendant, jamais présenté comme de l’IA.

## Modules

- `audio.py` : périphériques, streams, worker et files bornées.
- `engine.py` : transport et commandes w-okada, confirmation des réglages et du backend.
- `storage.py` : modèles, intégrité et profils SQLite.
- `offline.py` : conversion réelle d’un extrait WAV/FLAC via ce moteur.
- `diagnostics.py` et Rust : ONNX, WMI, DXGI, mémoire dédiée, création de périphérique D3D12.
- `latency.py` : mesure par corrélation de la boucle VB-CABLE sans conversion.
- `api.py` : service local, session, cycle de vie et opérations exposées à l’interface.

## Contrat inspecté

Au commit w-okada `d8ef15799470193f7c8176ef471245753a656626` :

| Route/événement | Usage |
|---|---|
| `GET /info` | `modelSlots`, `pipelineInfo`, réglages actifs |
| `POST /upload_file` | Multipart `file`, `filename` |
| `POST /load_model` | Forms `slot`, `isHalf`, JSON `params` avec kinds `rvcModel` / `rvcIndex` |
| `POST /update_settings` | Forms `key`, `val` ; application confirmée dans la réponse |
| Socket.IO namespace `/test`, `request_message` | Liste `[séquence, PCM int16 little-endian]` |
| événement `response` | `[séquence, PCM, durées moteur en secondes]` |
| `POST /test` | JSON `timestamp`, `buffer` base64 ; réponse `changedVoiceBase64` |

Les handlers officiels non modifiés sont utilisés comme références exécutables dans les tests, avec un double de moteur. Cela vérifie l’interopérabilité du protocole, pas une inférence RVC.

## DirectML

Le fournisseur ONNX réel est lu dans `pipelineInfo.inferencer.onnxExecutionProvider`. La sélection de l’adaptateur ou la présence d’une Radeon ne suffit pas à annoncer le GPU. Exiger DirectML refuse un autre fournisseur principal. Le rapport expose aussi l’embedder et l’extracteur F0 ; leur accélération ne se déduit pas de celle de RVC.

Le test local ONNX crée une session séquentielle, désactive les memory patterns et, pour DirectML, interdit le repli CPU. Il exécute effectivement une opération Add. **Ce petit test ne prouve pas la compatibilité des opérations du modèle RVC ni leur répartition CPU/GPU.** Le moteur externe possède ses propres sessions et options : VOXFORGE ne les modifie pas silencieusement. En cas d’erreur DirectML dans ce moteur, vérifier une distribution compatible et le modèle, puis tester le repli CPU explicitement.

Référence officielle des contraintes : <https://onnxruntime.ai/docs/execution-providers/DirectML-ExecutionProvider.html>. La page était inaccessible via la politique réseau de cet hôte ; les comportements de test ci-dessus ont été exécutés sur CPU. La compatibilité RX 7900 XT reste une validation matérielle.

La VRAM **totale dédiée** provient de DXGI. Elle n’est pas assimilée à la consommation du modèle. Le pilote provient de WMI. Utilisation GPU et VRAM consommée restent nulles : aucun chiffre simulé. Le code ONNX Runtime est sans CUDA obligatoire.

## Temps réel et limitations

L’inférence ne s’exécute jamais dans le callback audio. Les buffers de capture sont préalloués, les files sont bornées et les blocs trop anciens sont abandonnés avec compteurs. Les callbacks Python constituent du **temps réel souple**, avec GIL et quelques allocations ; ce n’est pas une implémentation native sans allocations. Il n’y a pas encore de priorité MMCSS explicite ni de compensation fine de dérive entre horloges de périphériques.

Le PCM est mono, répliqué sur les canaux de sortie. Les périphériques doivent accepter la fréquence choisie ; leur conversion implicite n’est pas activée. Le moteur réalise les rééchantillonnages RVC internes. Les conversions de fichiers utilisent soxr. Les copies/processus et le contexte moteur peuvent empêcher les objectifs de latence.

Les chiffres distinguent bloc, prétraitement, aller-retour moteur, durées rapportées par le moteur, délai callback/sortie et latences déclarées par les pilotes. Aucun de ces chiffres seul n’est une latence physique totale. La boucle VB-CABLE est sans IA. Une mesure IA/Discord de bout en bout nécessite encore une méthode et une validation sur le PC.

Une erreur de conversion coupe la sortie ; aucun repli automatique vers la voix naturelle. Une déconnexion de périphérique arrête le flux et impose une nouvelle sélection. Le mute agit également dans le callback de sortie. Le changement naturel/IA invalide les anciens paquets en file ; un changement de modèle exige l’arrêt puis le redémarrage.
