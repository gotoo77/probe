# Probe

Probe est un atelier CLI local pour observer le comportement de modèles Ollama, soit en chat, soit depuis stdin, soit depuis des prompts Markdown versionnés.

## Principes

- prompts Markdown lisibles et versionnés par Git ;
- `fzf` utilisé lorsqu'il est disponible, menu numérique sinon ;
- aucune base de données ;
- Ollama appelé par son API HTTP locale ;
- `clone` crée une variante fonctionnelle ;
- Git conserve l'évolution temporelle d'un même prompt.
- Probe aide à observer les modèles, pas à leur attribuer une note.

## Installation

```bash
uv sync --extra dev
```

Dépendances système recommandées :

```bash
sudo dnf install fzf git
```

Ollama doit être installé et démarré séparément.

## Usage

Le mode par défaut ouvre un chat persistant :

```bash
probe
```

Le chat garde l'historique pendant la session, se termine avec `/quit`, `/exit`,
`Ctrl+D`, `Ctrl+C`, ou après le timeout d'inactivité configuré.

Commandes utiles dans le chat :

```text
/help     affiche l'aide
/model    affiche le modèle courant
/resource affiche la ressource active et ses capacités
/metrics  affiche les dernières métriques
/clear    nettoie l'écran
/quit     termine la session
```

Le mode normal affiche des métriques sobres. `probe chat --verbose` ajoute les
détails complets après chaque réponse.

Rendu attendu :

```text
────────────────────────────────────────────────
Probe · gemma3:4b
Ollama · local · gemma3:4b
/help  /resource  /metrics  /clear  /quit  /model
────────────────────────────────────────────────

You
> raconte une blague

Assistant

Pourquoi les canards...

────────────────────────────
542ms · 19 tok · 75 tok/s
```

L'ancien menu d'actions reste disponible :

```bash
probe menu
```

Exécuter un scénario enregistré :

```bash
probe run
probe run demo/reasoning/01-interrupteurs --model qwen3:4b
probe run demo/evaluation/acronymes-techniques --model mistral:latest
probe run demo/engineering/architecture-minimale --input idee.txt
probe run demo/reasoning/01-interrupteurs --model qwen3:4b --no-save
```

Usage naïf depuis stdin :

```bash
echo "Explique uv en trois phrases." | probe ask --model qwen3:4b
cat prompt.txt | probe ask --model qwen3:4b
echo "Explique uv en trois phrases." | PROBE_MODEL=qwen3:4b probe ask
cat prompt.txt | probe run - --model qwen3:4b
```

Lancer une characterization campaign :

```bash
probe characterize demo/evaluation --model mistral:latest --repeat 5
probe characterize demo/evaluation/acronymes-techniques --model qwen3:4b
```

Lancer la suite Foundation :

```bash
ollama pull smollm2:360m
ollama list
probe experiment foundation --model smollm2:360m
probe experiment foundation --model smollm2:360m --repeat 1 --timeout 60
probe experiment foundation --model smollm2:360m --no-conversation
probe experiment --model smollm2:360m --case instruction.exact_yes foundation
probe experiment --model smollm2:360m --category instruction_following foundation
```

Indexer des runs Foundation terminés pour comparaison transversale :

```bash
probe index runs --database probe.sqlite
probe export csv --database probe.sqlite --output foundation-attempts.csv
probe export csv --database probe.sqlite --view unstable-cases --output unstable-cases.csv
probe compare --database probe.sqlite --output comparison.md
probe compare --database probe.sqlite --model qwen3:4b --configs --output qwen-configs.md
```

`probe.sqlite` est une projection analytique reconstructible. Les artefacts du
run restent la source autoritative.

Gérer les prompts :

```bash
probe list
probe new traduction-fr-japonais
probe new myprompts/traduction-fr-japonais
probe edit
probe clone demo/reasoning/01-interrupteurs myprompts/01-interrupteurs-concis
probe history
probe diff
```

Lister les modèles :

```bash
probe models
```

Depuis un autre répertoire :

```bash
probe --home ~/dev/probe-llm-chat run
```

ou :

```bash
export PROBE_HOME=~/dev/probe-llm-chat
probe
```

## Format d'un prompt

```markdown
---
title: Traduction française vers japonais
tags: [translation, japanese]
language: fr
---

Traduis le texte fourni en japonais naturel.
```

Le parseur intégré accepte volontairement un front matter minimal sans dépendance YAML.

## Organisation locale

```text
prompts/
  demo/        # prompts d'exemple versionnés
  myprompts/   # prompts personnels ignorés par Git
runs/          # sorties sauvegardées ignorées par Git
characterizations/ # campagnes d'observation ignorées par Git
```

Les prompts `demo/evaluation/` servent à observer des comportements de modèles, par
exemple la désambiguïsation d'acronymes techniques comme LLM, RAG, MCP, JSON,
AST, ADR, CLI ou API.

## Characterization

Probe parle de characterization plutôt que de benchmark.

La vision long terme du sous-système d'évaluation est documentée dans
[`docs/evaluation-framework.md`](docs/evaluation-framework.md).
Une revue architecturale de Probe comme observatoire cognitif est disponible dans
[`docs/cognitive-observatory-review.md`](docs/cognitive-observatory-review.md).
La revue d'alignement entre le pilote micro-model et les concepts documentés est
dans [`docs/pilot-concept-alignment-review.md`](docs/pilot-concept-alignment-review.md).
L'index analytique reconstructible est décrit dans
[`docs/analytical-index.md`](docs/analytical-index.md).

Une fixture est un prompt versionné qui expose un comportement observable. Une
execution produit une réponse brute, des métriques et des métadonnées. Une
characterization campaign regroupe plusieurs executions pour un modèle, une date
et un ensemble de fixtures.

Le résultat d'une campagne est stocké dans `characterizations/` :

```text
characterizations/
  2026-07-18-mistral-latest/
    manifest.json
    summary.md
    demo/evaluation/acronymes-techniques/repeat-1.md
```

`summary.md` contient des statistiques d'exécution, une matrice de revue, une
section `Observed behaviour` et une section `Interpretation limits`. Probe ne
produit pas de score ni de classement : les conclusions restent humaines.

`probe new nom-simple` crée par défaut `prompts/myprompts/nom-simple.md`.

`runs/` est peuplé par défaut pour les exécutions `run` et `ask` :

```bash
probe run demo/reasoning/01-interrupteurs --model qwen3:4b
echo "Explique uv." | probe ask --model qwen3:4b
```

Utilise `--no-save` pour désactiver explicitement la persistance d'une exécution.
Chaque run sauvegardé est un Markdown horodaté avec le prompt source, le modèle et la réponse.

Le mode interactif `probe` sauvegarde automatiquement dans `runs/interactive/` selon la
configuration projet.

## Foundation Qualification Suite

`probe experiment foundation` exécute la suite publique
`foundation_capabilities`. Son nom historique reste
`micro_model_capabilities@0.1.0`, et `probe experiment micro-model` reste accepté
comme alias de compatibilité.

Cette suite est une suite de qualification : elle vérifie le plancher de
capacités attendu d'un LLM, pas seulement les micro-modèles. Sur un petit modèle
local comme `smollm2:360m`, elle cartographie les capacités minimales présentes,
absentes ou instables. Sur un modèle plus large, elle devient surtout une suite
de non-régression et de discipline de sortie.

Ce n'est pas un benchmark comparatif. Le rapport formule les résultats comme des
observations situées : dans cette suite, avec cette configuration, ce provider et
ce modèle.

Par défaut :

- provider : Ollama local ;
- modèle : `smollm2:360m` ;
- température : `0.0` ;
- répétitions : `3` ;
- warmup : `Réponds uniquement par OK.` ;
- conversation memory : activée.

La commande affiche une progression flushée avant chaque appel modèle, puis un
résultat `PASS`, `FAIL`, `MANUAL` ou `ERROR`. Un timeout ou une erreur provider
sur un cas est persisté dans `results.jsonl`, puis la suite continue. `Ctrl+C`
interrompt proprement la campagne, finalise `manifest.json` avec le statut
`interrupted`, conserve les résultats déjà écrits et affiche le chemin du run
partiel.

`--timeout` est transmis à `urllib.request.urlopen()` pour chaque invocation
provider. C'est donc un timeout réseau par opération de socket côté HTTP Ollama,
pas une garantie de durée globale stricte pour tout le benchmark.

Les évaluations fermées (`exact_match`, `one_of`, `integer_match`) utilisent une
limite de génération prudente côté Ollama afin d'éviter qu'un modèle qui ignore
"réponds uniquement" produise inutilement de longues réponses. La limite par
défaut est `num_predict=16` pour les modèles classiques, mais Probe utilise
automatiquement `512` pour les modèles à raisonnement détectés comme `qwen3` ou
`deepseek-r1`, afin de ne pas couper la génération pendant la phase `thinking`.
La valeur effective est conservée dans `configuration.json`. Tu peux la forcer
avec `--closed-output-limit`, et un cas peut encore surcharger cette limite avec
`max_output_tokens` dans son bloc `evaluation`.

Chaque lancement est persisté dans `runs/` :

```text
runs/
  foundation--ollama--qwen3-4b--r3--t0--conv--20260718T203918Z--cfg-7ac291e4/
    configuration.json
    manifest.json
    results.jsonl
    report.md
    raw/
      instruction.exact_yes-001.txt
```

Le nom du dossier expose les paramètres qui servent à reconnaître un run :
suite publique, provider, modèle, répétitions, température, mode conversationnel,
timestamp et empreinte courte de la configuration effective. Le fichier
`configuration.json` reste la source complète, avec `run_id` et
`configuration_fingerprint`.

`results.jsonl` conserve la réponse brute, la réponse normalisée, la taille de
réponse, les métriques du provider, les timestamps et l'évaluation déterministe.
Il conserve aussi `provider_observation`, un résumé structuré de ce que
l'adaptateur provider a réellement vu. Pour Ollama, cela inclut notamment
`done_reason`, le nombre de tokens générés, la présence d'un champ `thinking` et
la distinction entre contenu visible vide et tokens générés sans réponse finale.
`report.md` agrège les catégories : instruction following, classification,
language detection, extraction, transformation, math élémentaire, connaissance
élémentaire, JSON, résumé à revue manuelle, résistance à l'hallucination,
mémoire conversationnelle et sensibilité à la formulation.

Les évaluateurs sont déterministes : `exact_match`, `normalized_exact_match`,
`one_of`, `regex`, `integer_match`, `json_parse`, `json_semantic_match`,
`contains_required_terms` et `manual_review`. Les cas ambigus restent explicitement
marqués pour revue humaine.

Pour ajouter un cas, modifie `suites/micro_model_capabilities.json` avec un `id`
stable, une `category`, un `level`, le `prompt` brut et une `evaluation`. Garde
les évaluations automatiques modestes : une réponse fermée avec du texte parasite
doit rester un échec de format, même si elle contient le bon mot.

Pour interpréter un taux de réussite, regarde toujours la catégorie, le nombre de
répétitions, les codes d'échec et les sorties brutes. Un statut
`reliable_candidate` signifie seulement que les cas simples testés sont passés
dans cette exécution ; il ne prouve pas qu'un usage logiciel soit justifié face à
une règle déterministe classique.

Probe possède la suite, les cas, les répétitions, les évaluateurs, l'agrégation
et les rapports. Noema reste la couche de session, rendu et abstraction de
ressource utilisée par le chat ; cette suite n'a pas besoin de modifier le coeur
Noema pour produire ses artefacts.

## Configuration

Les valeurs projet vivent dans `pyproject.toml` :

```toml
[tool.probe]
runs_dir = "runs"
interactive_runs_dir = "runs/interactive"
characterizations_dir = "characterizations"
save_runs = true
save_interactive = true
chat_timeout_seconds = 900
response_prefix = true
chat_response_prefix = false
color_output = "auto"
assistant_color = "cyan"
verbosity = "normal"
```

Tu peux créer un `probe.local.toml` ignoré par Git pour tes réglages personnels :

```toml
default_model = "qwen3:4b"
save_runs = true
save_interactive = true
interactive_runs_dir = "runs/gduval"
chat_timeout_seconds = 0
response_prefix = true
chat_response_prefix = false
color_output = "always"
assistant_color = "green"
verbosity = "debug"
```

`color_output` accepte `auto`, `always` ou `never`. `assistant_color` accepte
`black`, `red`, `green`, `yellow`, `blue`, `magenta`, `cyan` ou `white`.

La configuration effective se vérifie avec :

```bash
uv run probe config
```

## Qualité

```bash
uv run pytest
make quality
uv build
```

La chaîne vérifie :

- format Ruff ;
- lint Ruff ;
- typage strict mypy ;
- tests Pytest ;
- construction sdist + wheel avec `uv build`.

## `.devmenu.json`

Le fichier fourni expose les commandes d'installation, exécution, tests, couverture, Ruff, mypy, qualité complète et construction du wheel. Le champ `$schema` est indicatif : adapte-le si ton installation DevMenu utilise une autre URL ou un autre dialecte.
