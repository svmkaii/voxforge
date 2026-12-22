# État de livraison

La version 0.1 est une première implémentation de la chaîne et de ses outils de gestion. Elle ne satisfait pas encore l’ensemble des critères d’acceptation du prompt maître.

## Vérifications dans cet environnement

Les résultats finaux exécutés sont enregistrés dans `docs/resultats-validation.md`. Les tests de protocole utilisent des doubles contrôlés et les tests ONNX structurels utilisent un graphe non vocal ; ils ne prouvent pas une conversion vocale réelle. Le navigateur teste le service réel avec une base temporaire.

## Prérequis externes pour la chaîne principale

1. Un moteur w-okada v1 opérationnel, compatible avec le contrat inspecté.
2. Un modèle vocal RVC dont les droits et la licence sont identifiés ; pour AMD, un export ONNX compatible et les poids HuBERT/F0 nécessaires dans le moteur.
3. Windows 11 avec le vrai microphone, la RX 7900 XT, son pilote AMD et VB-CABLE.
4. Exécution et écoute des conversions, puis validation dans Discord.

L’utilisateur a indiqué ne disposer ni de moteur ni de modèle. Aucun poids vocal ou moteur complet n’a donc été installé ou testé dans le cloud. Les instructions de téléchargement sont explicites et renvoient aux sources officielles ; aucune archive non choisie n’est téléchargée automatiquement.

## Travail restant

- Validation Windows de la capture, du monitoring, de DirectML sur RVC, du routage Discord et du comportement en jeu/veille.
- Exécution du packaging Windows et de l’installation dans un profil propre.
- Profilage GPU par opération, utilisation GPU/VRAM, priorité audio et compensation de dérive d’horloge.
- Mesure physique complète de bout en bout, qualité du français et stabilité prolongée.
- Voice Studio : collecte et préparation des datasets, entraînement réellement validé CPU/AMD/ROCm, checkpoints et export.
- Soundboard, ses raccourcis, mixage, autres raccourcis de navigation vocale, divulgation vocale automatique, ASIO/exclusif, EQ et réduction de bruit.

L’entraînement n’est **pas** présenté comme accéléré DirectML : le support d’inférence ONNX ne démontre pas celui d’un pipeline d’entraînement RVC. Le dépôt officiel RVC étudié comporte aujourd’hui un support DirectML/PyTorch distinct, qui doit être audité et testé avant intégration. Le workflow demandé impose de valider d’abord la conversion en direct ; aucun faux bouton d’entraînement n’a été ajouté.
