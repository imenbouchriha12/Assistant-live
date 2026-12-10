# Interview Copilot

**Assistant de préparation et d'entretien en direct pour Windows.**

Interview Copilot est une application de bureau (PySide6) qui prépare, accompagne
et débriefe vos entretiens : base de connaissances personnelle, profil vérifié,
réponses préparées, assistant live avec transcription, popup compact sous la
webcam, simulation d'entretien et espace projet de fin d'études (PFE).

L'application fonctionne avec **xAI Grok**, **Groq (offre gratuite)**, un modèle
local **Ollama**, les modèles gratuits **OpenRouter** ou tout endpoint
compatible OpenAI.

[![Version](https://img.shields.io/badge/version-1.1.3-6C5CE7)](https://github.com/imenbouchriha12/Assistant-live/releases)
[![Plateforme](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D4)](#prérequis)
[![Python](https://img.shields.io/badge/Python-3.11-3776AB)](https://www.python.org/downloads/release/python-3119/)

---

## Télécharger et installer

**Lien de setup Windows (recommandé) :**

> **[⬇ Télécharger InterviewCopilot-Setup.exe](https://github.com/imenbouchriha12/Assistant-live/releases/latest/download/InterviewCopilot-Setup.exe)**

Toutes les versions : [page des Releases](https://github.com/imenbouchriha12/Assistant-live/releases).

1. Téléchargez `InterviewCopilot-Setup.exe`.
2. Lancez l'installateur : installation **par utilisateur**, sans droits
   administrateur, avec raccourci dans le menu Démarrer (raccourci bureau en option).
3. Ouvrez **Interview Copilot** et configurez un fournisseur IA (voir
   [Configuration](#configuration-des-fournisseurs-ia)).

Ensuite, les mises à jour se font **depuis l'application** : Paramètres →
Mises à jour → Rechercher des mises à jour. La nouvelle version se télécharge et
s'installe silencieusement, puis l'application redémarre. Aucune désinstallation.

> Windows SmartScreen peut afficher un avertissement car l'installeur n'est pas
> signé. Cliquez sur **Informations complémentaires → Exécuter quand même**.
> Vos données restent dans `%APPDATA%\InterviewCopilot` et sont conservées après
> une désinstallation.

## Aperçu

| Tableau de bord | Assistant live |
| --- | --- |
| ![Tableau de bord](assets/docs/dashboard.png) | ![Assistant live](assets/docs/live-assistant.png) |
| **Base de connaissances** | **Projet de fin d'études** |
| ![Base de connaissances](assets/docs/knowledge-base.png) | ![PFE](assets/docs/pfe.png) |

## Fonctionnalités

- **Base de connaissances personnelle** — importez PDF, DOCX, TXT et Markdown
  (CV, portfolio, notes) ou ajoutez des entrées manuellement. Le contenu est
  découpé et indexé avec un modèle d'embedding local déterministe : l'indexation
  ne quitte jamais votre machine.
- **Profil vérifié** — chaque information (identité, formation, expériences,
  compétences, liens) est modifiable et confirmée individuellement. Les imports
  CV, GitHub et portfolio proposent des mises à jour sans écraser un champ déjà
  validé. Les réponses et simulations n'utilisent que des faits vérifiés.
- **Mémoire Q&R** — enregistrez des réponses préparées avec des variantes de
  formulation. Les questions identiques ou très proches sont servies sans appel
  au modèle.
- **Préparation d'entretien** — posez une question, obtenez une réponse à la
  première personne, ancrée dans vos documents, avec badges de source et de
  confiance, streaming, annulation et cache local.
- **Projet de fin d'études (PFE)** — décrivez le sujet, les outils et votre rôle,
  puis générez une analyse : pitch du projet, questions probables du recruteur et
  points de soutenance. Le tout est stocké comme connaissance vérifiée.
- **Assistant live** — transcription du microphone ou de l'audio système
  (loopback), détection automatique des questions, réponses ancrées suggérées en
  continu. Détecte aussi les questions posées sans point d'interrogation
  (« Vous avez déjà travaillé sur des projets d'IA »).
- **Popup compact** — fenêtre toujours au premier plan, placée automatiquement
  sous la webcam pour garder les yeux vers la caméra pendant un appel Google
  Meet. Taille du texte réglable (`Ctrl+` / `Ctrl−`) et défilement ligne par
  ligne avec les boutons haut/bas.
- **Questions réflexives** — pour « points forts », « points faibles », « où vous
  voyez-vous dans 5 ans », « comment gérez-vous le stress », etc. l'assistant
  répond de façon personnelle et directe, sans forcer un exemple et sans
  réutiliser celui d'une réponse précédente.
- **Simulation d'entretien** — cinq modes (RH, Technique, Présentation de
  projet, Stage, PFE complet), une question à la fois, réponses au micro ou au
  clavier, score de pertinence, clarté, exactitude technique et communication,
  suggestions d'amélioration et rapport de préparation. Entretiens en français et
  en anglais.
- **Tableau de bord, historique et paramètres** — statistiques d'usage,
  historique des sessions, choix des périphériques et modèles, interface FR / EN
  / AR (RTL) et stockage chiffré des clés API.
- **Mises à jour intégrées** — depuis Paramètres → Mises à jour, l'application
  vérifie la dernière Release GitHub, télécharge le nouvel installeur et
  l'exécute silencieusement. Elle se ferme, se met à jour et redémarre sans
  désinstallation ; vos données sont conservées.
- **Indépendant de Google Meet** — toute source audio capturée par un périphérique
  peut être utilisée (réunion, vidéo, micro), avec le consentement des
  participants.

## Prérequis

- **Windows 10 ou 11 (64 bits)**
- **Python 3.11** (uniquement pour l'installation depuis les sources)
- Un microphone pour les fonctions d'enregistrement (optionnel)
- Un fournisseur IA parmi :
  - **Groq** — clé gratuite sur <https://console.groq.com/keys> (recommandé :
    chat + transcription Whisper) ;
  - **xAI Grok** — clé sur <https://console.x.ai> (transcription temps réel) ;
  - **Ollama** — installation locale, sans clé (pas de transcription live) ;
  - **OpenRouter** — clés gratuites pour le chat (pas de transcription).

## Installation depuis les sources

```powershell
git clone https://github.com/imenbouchriha12/Assistant-live.git InterviewCopilot
cd InterviewCopilot

py -m venv .venv
.\.venv\Scripts\Activate.ps1
py -m pip install --upgrade pip
py -m pip install -r requirements.txt
```

Si PowerShell bloque l'activation du script, exécutez une fois
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, ou appelez directement
l'interpréteur : `.\.venv\Scripts\python.exe`.

Lancement :

```powershell
py main.py
```

## Configuration des fournisseurs IA

Ouvrez **Paramètres → Fournisseur IA** et choisissez un préréglage :

| Préréglage | URL de base | Modèle par défaut | Transcription |
| --- | --- | --- | --- |
| Groq (gratuit) | `https://api.groq.com/openai/v1` | `openai/gpt-oss-120b` | Groq Whisper |
| Ollama (local, gratuit) | `http://localhost:11434/v1` | `qwen2.5:7b` | non disponible |
| xAI Grok | `https://api.x.ai/v1` | `grok-4.7` | xAI temps réel |
| OpenRouter (modèles gratuits) | `https://openrouter.ai/api/v1` | `meta-llama/llama-3.3-70b-instruct:free` | non disponible |
| Personnalisé | toute URL compatible OpenAI | votre modèle | selon le service |

### Groq gratuit (recommandé)

1. Créez un compte gratuit sur <https://console.groq.com/keys> et copiez une clé.
2. Dans l'application, choisissez **Groq (gratuit)**, collez la clé et cliquez sur
   **Enregistrer**.
3. Cliquez sur **Tester la connexion**. L'offre gratuite inclut le chat et la
   transcription Whisper (par courts lots, car Groq expose une API batch et non
   WebSocket temps réel). Les limites du palier gratuit s'appliquent.

### Ollama local

1. Installez Ollama depuis <https://ollama.com/download>.
2. Récupérez un modèle, par exemple `ollama pull qwen2.5:7b`.
3. Dans l'application, choisissez **Ollama (local)** et enregistrez : aucune clé
   n'est nécessaire. Le chat fonctionne hors ligne ; la transcription live et
   fichier sont désactivées pour ce fournisseur.

### Clés via `.env`

Copiez `.env.example` vers `.env` dans le dossier du projet (ou à côté de
`InterviewCopilot.exe` pour la version installée) :

```dotenv
GROQ_API_KEY=gsk_...
# XAI_API_KEY=xai-...
# OPENROUTER_API_KEY=sk-or-...
```

Ordre de résolution d'une clé : stockage local chiffré du fournisseur, puis
variable d'environnement (`GROQ_API_KEY`, `XAI_API_KEY`, …). Les clés sont
stockées par fournisseur : changer de préréglage ne mélange pas les clés.

| Variable | Rôle |
| --- | --- |
| `INTERVIEW_COPILOT_DATA_DIR` | Remplace le dossier de données de l'application |
| `INTERVIEW_COPILOT_LOG_LEVEL` | Niveau de log (`DEBUG`, `INFO`, `WARNING`, …) |

Le fichier `.env` n'est jamais embarqué dans l'exécutable.

## Utilisation rapide

1. **Mon profil** — vérifiez vos informations et importez votre CV.
2. **Base de connaissances** — ajoutez vos projets, expériences et réponses
   préparées (ou importez PDF/DOCX/TXT/MD).
3. **Préparation** — entraînez-vous sur les questions probables.
4. **Assistant live** — démarrez une session, autorisez l'enregistrement
   (consentement), choisissez le micro ou l'audio système, puis lancez la réunion.
   Les questions détectées reçoivent une réponse ancrée ; le popup compact suit
   automatiquement quand Google Meet est au premier plan.
5. **Simulation** — passez un entretien blanc complet et consultez le rapport.

## Données locales

Au premier lancement, l'application crée ses fichiers dans :

```text
%APPDATA%\InterviewCopilot\
```

- `interview_copilot.db` — base SQLite (mode WAL)
- `settings.json` — préférences
- `secrets.json` — secrets chiffrés (DPAPI)
- `chroma\` — index vectoriel local
- `recordings\` — enregistrements WAV temporaires
- `logs\` — journaux rotatifs

## Tests

```powershell
py -m pip install -r requirements-dev.txt
py -m pytest
```

La suite couvre les parseurs, les prompts, la sécurité, le cache, le scoring,
l'import PDF/DOCX, la persistance SQLite, le contrat HTTP Grok (transport mock),
la transcription d'audio enregistré, la détection de questions, le matching
sémantique Q&R, la livraison asynchrone des signaux Qt et un démarrage complet de
la fenêtre hors écran.

Un smoke test UI hors écran génère des captures pour chaque page et chaque
langue :

```powershell
py tools/smoke_ui.py
```

## Construire l'exécutable et l'installeur

```powershell
.\build.ps1
# ou
build.bat
```

Le script vérifie les dépendances, lance la suite de tests (sauf
`-SkipTests`), construit un bundle PyInstaller via `InterviewCopilot.spec`, copie
`README.md` et `.env.example` à côté de l'exécutable, et produit :

```text
dist\InterviewCopilot\            → InterviewCopilot.exe
dist\InterviewCopilot-Windows-x64.zip
```

Pour générer l'installeur Windows avec [Inno Setup 6](https://jrsoftware.org/isinfo.php) :

```powershell
& "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" InterviewCopilot.iss
```

Sortie : `dist\InterviewCopilot-Setup.exe`. L'installeur ne demande pas de
droits administrateur et conserve vos données dans `%APPDATA%\InterviewCopilot`
après désinstallation. Le nom du fichier reste stable entre les versions, ce qui
permet à l'application de le retrouver automatiquement dans chaque Release.

## Confidentialité et sécurité

- Les appels API vont directement au fournisseur choisi (xAI, Groq, Ollama,
  OpenRouter ou endpoint personnalisé). Les requêtes xAI utilisent `store=False`.
- Les clés API sont stockées par fournisseur avec Windows DPAPI (repli Fernet sur
  les autres plateformes), jamais en clair, jamais journalisées, jamais
  embarquées dans l'exécutable.
- L'indexation et la recherche sémantique sont locales (embeddings déterministes
  par hachage) : aucun document n'est envoyé pour l'indexation.
- Les enregistrements exigent un consentement explicite. Les WAV temporaires sont
  supprimés après transcription, et l'enregistrement s'arrête en quittant la page
  de simulation ou l'assistant live.
- Les prompts sont ancrés dans vos documents : le modèle a pour consigne de ne
  jamais inventer de fait personnel.

## Structure du projet

```text
ai/               client Grok, prompts et workflows IA
app/              bootstrap QApplication, thème et hook d'exceptions
config/           constantes, chemins, réglages, catalogues de langue
core/             pont asynchrone, chiffrement, i18n, logs, exceptions
database/         connexion SQLite, schéma et dépôts
knowledge_base/   parseurs, extracteur, découpage, embeddings, index vectoriel
models/           dataclasses et énumérations du domaine
services/         racine de composition et services indépendants de la GUI
transcription/    capture audio, streaming, STT et détection de questions
ui/               pages, dialogues, widgets et thème
tests/            tests unitaires et d'intégration
tools/            smoke test UI hors écran
```

## Dépannage

- **« API key required »** — ajoutez la clé du fournisseur dans Paramètres (ou sa
  variable d'environnement, ex. `GROQ_API_KEY`), ou choisissez Ollama. Redémarrez
  l'application après avoir modifié `.env`.
- **Aucun microphone détecté** — vérifiez les paramètres de confidentialité
  Windows (Paramètres → Confidentialité → Microphone) et qu'un périphérique
  d'entrée est activé. Le périphérique se choisit dans Paramètres.
- **L'assistant n'entend pas la réunion** — sélectionnez l'audio système
  (loopback) et vérifiez que la réunion joue bien sur les haut-parleurs/casque
  sélectionné. Sans casque, le micro peut aussi capter le son.
- **Import PDF échoue** — les PDF protégés par mot de passe ou scannés (images)
  ne sont pas pris en charge. Utilisez un PDF texte ou un export DOCX/TXT.
- **Premier lancement lent** — ChromaDB est importé et préchauffé en arrière-plan
  après l'affichage de la fenêtre ; le premier index prend aussi plus de temps.
- **Journaux** — consultez `%APPDATA%\InterviewCopilot\logs\` ou le dossier défini
  par `INTERVIEW_COPILOT_DATA_DIR`.
