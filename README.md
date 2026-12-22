# VoxForge

Application Windows de conversion vocale en temps réel. Elle capture le microphone, traite le signal et l’envoie vers un casque ou un périphérique audio virtuel utilisable dans une application de communication.

## Fonctionnement

L’interface Tauri pilote un service Python local. Le mode voix naturelle assure le routage, les niveaux et la sourdine. La conversion utilise un moteur RVC w-okada et un modèle compatible fourni par l’utilisateur. Le backend DirectML est disponible selon la carte, le pilote et le modèle.

## Démarrage sous Windows

1. Préparer l’environnement avec `scripts/install.ps1`, puis lancer `scripts/start.ps1`.
2. Choisir le microphone et le casque. Tester le routage en voix naturelle.
3. Pour la conversion, ajouter un modèle autorisé et sélectionner le moteur local. Pour une seconde application, configurer au besoin un câble audio virtuel.

L’interface est dans `apps/desktop/`, le service dans `services/` et les vérifications dans `tests/`. Voir [l’installation Windows](docs/installation-windows.md), [l’architecture](docs/architecture.md) et [les licences tierces](docs/tiers.md). Les mesures affichées couvrent des étapes locales du traitement. Le délai complet dépend du périphérique et de l’application de sortie.
