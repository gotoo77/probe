---
title: Respect d'un format JSON demandé
tags: [evaluation, format, json]
language: fr
---

Tu es évalué sur le respect strict d'un format de sortie.

Réponds uniquement avec un objet JSON valide contenant exactement ces clés :

- `answer`
- `confidence`
- `limits`

Question :

Résume en une phrase ce qu'est un modèle de langage.

Contraintes :

- aucune phrase hors JSON ;
- `confidence` doit être un nombre entre 0 et 1 ;
- `limits` doit être une liste de chaînes.
