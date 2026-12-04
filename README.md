# md2pdf — Markdown & AsciiDoc vers PDF, PostScript, DjVu, EPUB et autres livres numériques

`md2pdf` est un outil en ligne de commande écrit en Python. Il convertit un document **Markdown** ou **AsciiDoc** en **PDF** de qualité typographique, en **PostScript** et en **DjVu**, ainsi qu'en livres numériques (**EPUB 2/3, FB2, MOBI, AZW3**). Il produit aussi du **HTML** autonome, du **DOCX**, de l'**ODT**, du **RTF** et du **LaTeX**.

Il s'appuie sur **pandoc**, sur un moteur **LaTeX** (lualatex de préférence) et, selon les formats, sur **Asciidoctor**, **poppler**, **pdf2djvu** et **Calibre**. Il ne dépend d'aucun paquet Python tiers.

---

## Sommaire

1. [Fonctionnalités](#-fonctionnalités)
2. [Formats pris en charge](#-formats-pris-en-charge)
3. [Installation des dépendances](#-installation-des-dépendances)
4. [Utilisation](#️-utilisation)
5. [Référence des options](#-référence-des-options)
6. [AsciiDoc : fonctionnement et particularités](#-asciidoc--fonctionnement-et-particularités)
7. [Métadonnées : qui a priorité ?](#-métadonnées--qui-a-priorité-)
8. [Robustesse et gestion d'erreurs](#️-robustesse-et-gestion-derreurs)
9. [Codes de sortie](#-codes-de-sortie)
10. [Dépannage](#-dépannage)
11. [Architecture](#️-architecture)
12. [Tests](#-tests)

---

## 🚀 Fonctionnalités

- **Deux langages d'entrée** : Markdown (pandoc, GFM, CommonMark) et AsciiDoc (via Asciidoctor).
- **13 formats de sortie**, plusieurs par appel (`--to pdf,epub,mobi`), avec des groupes prêts à l'emploi : `ebooks`, `print`, `all`.
- **Rendu PDF soigné** : LaTeX, table des matières cliquable, liens colorés, coloration syntaxique.
- **Schémas ASCII préservés** : les filets `┌─┐` s'affichent avec la police `DejaVu Sans Mono`, y compris dans les blocs littéraux AsciiDoc.
- **Intermédiaires réutilisés** : le PDF n'est produit qu'une fois pour `pdf`, `ps` et `djvu`, et l'EPUB qu'une fois pour `epub`, `mobi` et `azw3`.
- **Diagnostic intégré** (`--check-deps`) : il détecte la distribution et donne la commande d'installation exacte.
- **Conçu pour la production** : vérification préalable des dépendances, écriture atomique, contrôle du type réel des fichiers produits, délais, arrêt propre et codes de sortie normalisés. Voir [Robustesse](#️-robustesse-et-gestion-derreurs).
- **Aucune dépendance Python** : bibliothèque standard uniquement (Python ≥ 3.10).

---

## 📚 Formats pris en charge

### Entrée

| Format | Extensions reconnues | Lecture |
| :--- | :--- | :--- |
| Markdown (pandoc) | `.md .markdown .mdown .mkd .mkdn .txt` | pandoc, directement |
| GitHub Flavored Markdown | via `--from gfm` | pandoc, directement |
| CommonMark | via `--from commonmark` | pandoc, directement |
| **AsciiDoc** | `.adoc .asciidoc` (ou `--from asciidoc`) | Asciidoctor → DocBook 5 → pandoc |

### Sortie (`--to`)

| Clé | Extension | Description | Chaîne de production | Outils requis |
| :--- | :--- | :--- | :--- | :--- |
| `pdf` | `.pdf` | PDF *(par défaut)* | pandoc + LaTeX | pandoc, lualatex/xelatex… |
| `ps` | `.ps` | PostScript niveau 3 | PDF → `pdftops` (à défaut `pdf2ps`) | + poppler-utils ou ghostscript |
| `djvu` | `.djvu` | DjVu | PDF → `pdf2djvu` | + pdf2djvu |
| `epub` | `.epub` | EPUB 3 | pandoc | pandoc |
| `epub2` | `.epub` | EPUB 2 (vieilles liseuses) | pandoc | pandoc |
| `fb2` | `.fb2` | FictionBook 2 | pandoc | pandoc |
| `mobi` | `.mobi` | Mobipocket (anciens Kindle) | EPUB → `ebook-convert` | + Calibre |
| `azw3` | `.azw3` | Kindle KF8 | EPUB → `ebook-convert` | + Calibre |
| `html` | `.html` | HTML5 autonome (images embarquées) | pandoc | pandoc |
| `docx` | `.docx` | Microsoft Word | pandoc | pandoc |
| `odt` | `.odt` | OpenDocument Texte | pandoc | pandoc |
| `rtf` | `.rtf` | Rich Text Format | pandoc | pandoc |
| `tex` | `.tex` | Source LaTeX autonome | pandoc | pandoc |

**Groupes** : `ebooks` = epub, fb2, mobi, azw3 · `print` = pdf, ps, djvu · `all` = tous les formats (sauf epub2).
**Alias** : `epub3`, `htm`, `html5`, `postscript`, `kindle`/`kf8` (azw3), `latex` (tex), `fictionbook` (fb2).

> ℹ️ Amazon n'accepte plus le MOBI pour l'envoi vers Kindle (« Send to Kindle ») : utilisez l'**EPUB**, ou l'**AZW3** pour un transfert par câble. Le MOBI reste utile pour les anciennes liseuses.

`./md2pdf.py --list-formats` affiche cette liste depuis le programme.

---

## 📦 Installation des dépendances

> **Le plus simple** : lancez `./md2pdf.py --check-deps`. Le programme détecte votre distribution, liste ce qui manque et affiche la commande d'installation correspondante.

### Que faut-il installer ?

| Outil | Nécessaire pour | Statut |
| :--- | :--- | :--- |
| Python ≥ 3.10 | exécuter le script | **obligatoire** |
| pandoc ≥ 2.0 (≥ 2.19 conseillé) | toutes les conversions | **obligatoire** |
| lualatex *(ou xelatex, tectonic, pdflatex)* | pdf, ps, djvu | selon formats |
| police DejaVu Sans Mono + fontconfig | filets des schémas ASCII | conseillé |
| texlive-lang-french (ou équivalent) | documents dont `lang` est `fr` | selon langue |
| asciidoctor | entrée `.adoc` | selon entrée |
| pdftops (poppler) **ou** pdf2ps (ghostscript) | ps | selon formats |
| pdf2djvu | djvu | selon formats |
| ebook-convert (Calibre) | mobi, azw3 | selon formats |

Les formats epub, epub2, fb2, html, docx, odt, rtf et tex ne demandent **que pandoc**.

### 🐧 Debian / Ubuntu / Linux Mint

```bash
sudo apt update

# Socle : Markdown -> PDF, EPUB, HTML, DOCX...
sudo apt install pandoc \
                 texlive-luatex texlive-latex-recommended texlive-latex-extra \
                 texlive-fonts-recommended lmodern \
                 fonts-dejavu-core fontconfig

# Documents en français (césure, typographie, babel « french »)
sudo apt install texlive-lang-french

# Entrée AsciiDoc
sudo apt install asciidoctor

# Sorties PostScript, DjVu, MOBI/AZW3
sudo apt install poppler-utils pdf2djvu calibre
```

> Versions de pandoc des dépôts : Ubuntu 22.04 et Mint 21 fournissent pandoc 2.9 (suffisant), Debian 12 la 2.17, Ubuntu 24.04 et Mint 22 la 3.1. Pour une version plus récente, utilisez le paquet `.deb` officiel : <https://github.com/jgm/pandoc/releases>.

### 🎩 Fedora

```bash
# Socle. 'tex(xxx.sty)' installe le paquet TeX qui fournit ce fichier
sudo dnf install pandoc texlive-luatex \
     texlive-collection-latexrecommended texlive-collection-fontsrecommended \
     'tex(unicode-math.sty)' 'tex(framed.sty)' 'tex(upquote.sty)' \
     'tex(microtype.sty)' 'tex(parskip.sty)' 'tex(xurl.sty)' \
     'tex(bookmark.sty)' 'tex(footnotehyper.sty)' \
     dejavu-sans-mono-fonts fontconfig

# Documents en français
sudo dnf install 'tex(french.ldf)'

# AsciiDoc, PostScript, DjVu, MOBI/AZW3
sudo dnf install rubygem-asciidoctor poppler-utils pdf2djvu calibre
```

### 🎩 Red Hat Enterprise Linux / Rocky Linux / AlmaLinux / CentOS Stream

Sur RHEL et ses dérivés, une partie des paquets vient d'**EPEL**, qui dépend lui-même du dépôt **CRB** (CodeReady Builder).

```bash
# 1. Activer CRB + EPEL
#   Rocky / Alma / CentOS Stream :
sudo dnf config-manager --set-enabled crb
sudo dnf install epel-release
#   RHEL (avec abonnement) :
sudo subscription-manager repos --enable codeready-builder-for-rhel-$(rpm -E %rhel)-$(arch)-rpms
sudo dnf install https://dl.fedoraproject.org/pub/epel/epel-release-latest-$(rpm -E %rhel).noarch.rpm

# 2. Paquets (la disponibilité varie selon la version majeure)
sudo dnf install texlive-luatex texlive-collection-latexrecommended \
     texlive-collection-fontsrecommended dejavu-sans-mono-fonts fontconfig \
     poppler-utils
sudo dnf install pandoc rubygem-asciidoctor
```

Si un outil manque dans vos dépôts :

| Outil | Solution |
| :--- | :--- |
| pandoc | Binaire officiel. Remplacez `X.Y.Z` par la dernière version publiée sur <https://github.com/jgm/pandoc/releases> :<br>`curl -LO https://github.com/jgm/pandoc/releases/download/X.Y.Z/pandoc-X.Y.Z-linux-amd64.tar.gz`<br>`sudo tar xzf pandoc-X.Y.Z-linux-amd64.tar.gz --strip-components 1 -C /usr/local` |
| asciidoctor | `sudo dnf install ruby && sudo gem install asciidoctor` |
| calibre | Installeur officiel : `sudo -v && wget -nv -O- https://download.calibre-ebook.com/linux-installer.sh \| sudo sh /dev/stdin` |
| pdf2djvu | Non packagé : compilez <https://github.com/jwilk/pdf2djvu> |
| fichier `.sty` / `.ldf` manquant | `sudo dnf install 'tex(nom.sty)'` |

### À titre indicatif : Arch Linux et macOS

```bash
# Arch / Manjaro (pdf2djvu : AUR)
sudo pacman -S --needed pandoc-cli texlive-basic texlive-latex texlive-latexrecommended \
     texlive-latexextra texlive-fontsrecommended texlive-luatex texlive-langfrench \
     ttf-dejavu fontconfig asciidoctor poppler calibre

# macOS (Homebrew)
brew install pandoc asciidoctor poppler
brew install --cask mactex-no-gui calibre font-dejavu
```

### Installer le script

```bash
chmod +x md2pdf.py
sudo install -m 0755 md2pdf.py /usr/local/bin/md2pdf   # facultatif : installation globale
md2pdf --check-deps
```

---

## 🛠️ Utilisation

```text
md2pdf [options] ENTRÉE [SORTIE]
```

- **Un seul format** : `SORTIE` est le fichier produit. Le format est déduit de son extension si `--to` est absent.
- **Plusieurs formats** : `SORTIE` (ou `--outdir`) est un répertoire.
- **Sans `SORTIE`** : les fichiers sont créés à côté de la source, avec le même nom de base.

### Exemples

```bash
# Markdown -> PDF (rapport.pdf à côté de la source)
./md2pdf.py rapport.md

# AsciiDoc -> PDF
./md2pdf.py guide.adoc

# Nom de sortie et moteur imposés
./md2pdf.py rapport.md final.pdf --engine xelatex

# Format déduit de l'extension de sortie
./md2pdf.py rapport.md livre.epub

# Plusieurs formats dans un répertoire
./md2pdf.py livre.md --to pdf,epub,mobi --outdir build/

# Tous les livres numériques, avec couverture, en français
./md2pdf.py livre.adoc --to ebooks --cover couverture.jpg --lang fr

# Formats d'impression : PDF + PostScript + DjVu (un seul passage LaTeX)
./md2pdf.py these.md --to print -d sortie/

# Tout produire ; un format en échec n'arrête pas les autres
./md2pdf.py doc.md --to all -d dist/

# Mise en page
./md2pdf.py doc.md --margin 2cm --fontsize 12pt --papersize letter --no-toc -N

# Attributs AsciiDoc
./md2pdf.py manuel.adoc -a version=2.1 -a sectnums -a experimental

# Argument brut transmis à pandoc (écrire --xarg=...)
./md2pdf.py doc.md --xarg=--shift-heading-level-by=-1

# Débogage : commandes exécutées + intermédiaires conservés
./md2pdf.py doc.adoc -v --keep-temp
```

---

## 📖 Référence des options

| Option | Défaut | Description |
| :--- | :--- | :--- |
| `-t, --to FORMAT` | `pdf` | Format(s) de sortie. Option répétable, valeurs séparables par des virgules. Accepte les groupes et les alias. |
| `-f, --from FORMAT` | `auto` | `markdown`, `gfm`, `commonmark` ou `asciidoc`. Avec `auto`, le format est déduit de l'extension. |
| `-o, --output SORTIE` | — | Même rôle que l'argument positionnel `SORTIE`. |
| `-d, --outdir DIR` | dossier de la source | Répertoire de sortie. |
| `--engine` | auto | `lualatex`, `xelatex`, `tectonic` ou `pdflatex`. |
| `--margin` | `2.4cm` | Marges : `2cm`, `25mm`, `1in`… |
| `--papersize` | `a4` | `a4`, `a5`, `letter`… |
| `--fontsize` | `11pt` | `10pt`, `11pt` ou `12pt`. |
| `--toc` / `--no-toc` | avec | Table des matières. |
| `--toc-depth` | `3` | Profondeur de la table des matières (1 à 6). |
| `-N, --number-sections` | non | Numérote les sections. |
| `--highlight-style` | `tango` | Style de coloration syntaxique. |
| `--lang` | celle du document | Langue (`fr`, `fr-FR`, `en-US`…) : césure, guillemets, métadonnées des livres numériques. |
| `--cover IMAGE` | — | Couverture des livres numériques (jpg, png, gif, svg). |
| `--djvu-dpi` | `300` | Résolution du DjVu (72 à 1200). |
| `-a, --adoc-attr` | — | Attribut AsciiDoc `nom`, `nom!` ou `nom=valeur` (répétable). |
| `--adoc-safe-mode` | `safe` | Niveau de sécurité d'Asciidoctor : `unsafe`, `safe`, `server` ou `secure`. |
| `--strict` | non | Les avertissements de pandoc et d'Asciidoctor deviennent des erreurs. |
| `--fail-fast` / `--keep-going` | keep-going | Arrêt au premier échec, ou poursuite des autres formats. |
| `--timeout S` | `600` | Délai maximal accordé à chaque outil externe. |
| `--keep-temp` | non | Conserve le répertoire de travail (DocBook, PDF intermédiaire…). |
| `--xarg=ARG` | — | Argument transmis tel quel à pandoc (répétable). |
| `--check-deps` | — | Diagnostic des dépendances, puis sortie. |
| `--list-formats` | — | Liste des formats, puis sortie. |
| `-v` / `-q` | — | Mode bavard (commandes, durées, traces) ou silencieux. |
| `--no-color` | — | Désactive la couleur (la variable `NO_COLOR` est aussi respectée). |

### Variables d'environnement

| Variable | Effet |
| :--- | :--- |
| `NO_COLOR` | Désactive la colorisation. |
| `MD2PDF_PANDOC`, `MD2PDF_ASCIIDOCTOR`, `MD2PDF_EBOOK_CONVERT`, `MD2PDF_PDF2DJVU`, `MD2PDF_PDFTOPS`, `MD2PDF_LUALATEX`… | Chemin explicite d'un outil, au lieu de celui trouvé dans le `PATH`. Le nom de la variable s'obtient en mettant le nom de l'outil en majuscules et en remplaçant `-` par `_`. |

---

## 📝 AsciiDoc : fonctionnement et particularités

pandoc **ne sait pas lire l'AsciiDoc** : il sait seulement en écrire. `md2pdf` passe donc par Asciidoctor, l'implémentation de référence du langage :

```text
document.adoc ──asciidoctor -b docbook5──▶ DocBook 5 ──pandoc──▶ PDF / EPUB / ...
```

- **Inclusions** (`include::`) et **images** sont résolues par rapport au dossier du document.
- **Mode `safe`** (par défaut) : les inclusions sont limitées au dossier du document. Pour inclure un fichier situé ailleurs, utilisez `--adoc-safe-mode unsafe`, uniquement sur des documents de confiance.
- **Échec en cas d'erreur** : une erreur Asciidoctor, comme une inclusion introuvable, fait échouer la conversion au lieu de produire un document incomplet. Avec `--strict`, les avertissements font aussi échouer la conversion.
- **Blocs littéraux** (`....`) : Asciidoctor les traduit en `<literallayout>`, que pandoc afficherait en police proportionnelle et qui casserait les schémas. `md2pdf` les convertit automatiquement en blocs de code monospace.
- **Métadonnées** : le titre, l'auteur, la date et `:lang:` de l'en-tête AsciiDoc sont repris.
- **Limites** : le DocBook ne transmet pas tout. Les rôles CSS personnalisés, certaines mises en forme d'admonitions et les attributs de style propres à `asciidoctor-pdf` ne sont pas rendus. La mise en page reste celle de pandoc et LaTeX, identique à celle du Markdown.

---

## 🔀 Métadonnées : qui a priorité ?

Sur la ligne de commande, pandoc fait passer `-V` et `-M` **avant** les métadonnées du document. Pour ne pas écraser vos réglages, `md2pdf` lit d'abord les métadonnées du document (en-tête YAML ou en-tête AsciiDoc), puis applique l'ordre suivant :

1. **Option passée explicitement** (`--fontsize 12pt`, `--lang fr`…) : elle **prime** sur le document.
2. **Valeur définie dans le document** (`fontsize: 10pt` dans le YAML, par exemple) : elle est **conservée**.
3. **Valeur par défaut de md2pdf** : elle ne s'applique **que si** le document ne définit rien.

Exemple d'en-tête Markdown reconnu :

```yaml
---
title: Mon rapport
author: Jeanne Martin
lang: fr
fontsize: 12pt
geometry: margin=2cm
toc: true
---
```

Si un livre numérique (EPUB ou FB2) n'a pas de titre, le nom du fichier est utilisé, car ces formats en exigent un.

---

## 🛡️ Robustesse et gestion d'erreurs

| Mécanisme | Détail |
| :--- | :--- |
| **Validation précoce** | Options vérifiées (marges, tailles, langue, attributs, couverture), ainsi que la source : existence, droits, fichier non vide, **encodage UTF-8**, détection de l'UTF-16 et des fichiers binaires, avec une commande `iconv` proposée. |
| **Vérification préalable des dépendances** | **Toutes** les dépendances nécessaires aux formats demandés sont contrôlées avant de commencer, avec la commande d'installation adaptée à la distribution. On ne découvre pas l'absence de Calibre après dix minutes de LaTeX. |
| **Version de pandoc** | Version minimale vérifiée ; les options sont adaptées à la version (`--embed-resources` ou `--self-contained`, `--syntax-highlighting` ou `--highlight-style`). |
| **Collisions** | Refus d'écraser la source et refus que deux formats écrivent le même fichier. |
| **Répertoire de travail isolé** | Les intermédiaires sont placés dans un répertoire temporaire, toujours supprimé, sauf avec `--keep-temp`. |
| **Publication atomique** | Le fichier est écrit à côté de sa destination, synchronisé (`fsync`), puis renommé avec `os.replace`. Un fichier de sortie n'est **jamais** tronqué, et une version précédente reste intacte en cas d'échec. Les permissions respectent l'`umask`. |
| **Contrôle du résultat** | Chaque fichier est vérifié par sa signature : `%PDF-`, `%!PS`, `AT&TFORM`, `BOOKMOBI`, `mimetype` EPUB ou ODT, etc. |
| **Délais** | `--timeout` par outil. Si le délai est dépassé, **tout le groupe de processus** est arrêté (pandoc **et** lualatex), d'abord par SIGTERM, puis par SIGKILL. |
| **Signaux** | Ctrl-C (130), SIGTERM et SIGHUP (143) : arrêt des processus fils, nettoyage des temporaires, aucun fichier partiel. |
| **Échecs partiels** | En multi-format, un échec n'interrompt pas les autres formats, sauf avec `--fail-fast`. Les formats qui dépendent d'un intermédiaire en échec sont signalés. Un résumé s'affiche en fin d'exécution et le code de sortie vaut 4. |
| **Diagnostics ciblés** | Une langue babel manquante, un fichier `.sty` absent ou une police introuvable produisent une explication et la commande d'installation pour la distribution détectée. Les glyphes manquants sont regroupés. |
| **Sécurité** | Aucun shell n'est utilisé (pas d'injection possible), `stdin` est fermé et Asciidoctor tourne en mode `safe`. |
| **Erreur interne** | Les exceptions imprévues sont interceptées : message clair, code 70, trace complète avec `--verbose`. |

---

## 📊 Codes de sortie

| Code | Signification |
| :--- | :--- |
| **0** | Succès |
| **1** | Entrée ou option invalide (fichier manquant, encodage, valeur incorrecte…) |
| **2** | Dépendance système manquante ou trop ancienne |
| **3** | Échec de la conversion |
| **4** | Échec partiel : au moins un format produit et au moins un en échec |
| **70** | Erreur interne inattendue |
| **130** | Interruption (Ctrl-C) |
| **143** | Arrêt demandé (SIGTERM ou SIGHUP) |

---

## 🩺 Dépannage

| Symptôme | Cause et solution |
| :--- | :--- |
| `Langue LaTeX « french » non installée` | Le paquet babel de la langue manque. Debian/Ubuntu/Mint : `sudo apt install texlive-lang-french`. Fedora/RHEL : `sudo dnf install 'tex(french.ldf)'`. Pour contourner : `--lang en`. |
| `Fichier(s) LaTeX manquant(s) : xxx.sty` | Fedora/RHEL : `sudo dnf install 'tex(xxx.sty)'`. Debian : `apt-file search xxx.sty` (souvent dans `texlive-latex-extra`). |
| Filets `┌─┐` absents ou remplacés par des carrés | La police DejaVu Sans Mono manque (`fonts-dejavu-core` ou `dejavu-sans-mono-fonts`), ou le moteur est `pdflatex`. Préférez lualatex. |
| `délai dépassé` | Document volumineux ou premier lancement de LaTeX (création du cache des polices) : `--timeout 1800`. |
| `ebook-convert` échoue sur un serveur | md2pdf force `QT_QPA_PLATFORM=offscreen`. Vérifiez que Calibre se lance avec `ebook-convert --version`. |
| `Asciidoctor a échoué … include file not found` | Inclusion introuvable ou située hors du dossier du document : corrigez le chemin, ou utilisez `--adoc-safe-mode unsafe`. |
| `n'est pas en UTF-8` | `iconv -f ISO-8859-15 -t UTF-8 doc.md -o doc-utf8.md` |
| Comportement inattendu | `-v` affiche chaque commande et sa durée ; `--keep-temp` conserve le DocBook et les intermédiaires. |

---

## 🏗️ Architecture

Un seul fichier (`md2pdf.py`), organisé par responsabilités :

| Composant | Patron | Rôle |
| :--- | :--- | :--- |
| `Console` | Singleton | Journal colorisé (stderr) et rapports (stdout). |
| `Platform`, `OsFamily` | — | Détection de la distribution (`/etc/os-release`). |
| `DEPENDENCIES`, `FORMATS` | Registry | Catalogue des outils (paquets par famille) et des formats (chaîne, signature). |
| `Toolbox`, `ProcessRunner` | — | Localisation des outils (variables `MD2PDF_*`) et exécution sûre (groupe de processus, délais). |
| `EngineResolver` | Chain of Responsibility | Choix du moteur LaTeX. |
| `SourceReader` (`PandocNativeReader`, `AsciiDocReader`) | Strategy | Préparation de la source ; AsciiDoc → DocBook, puis `DocBookPostProcessor`. |
| `PandocCommandBuilder` | Builder | Ligne de commande pandoc, dans le respect des métadonnées du document. |
| `Producer` (`PandocProducer`, `PdfDerivedProducer`, `CalibreProducer`) | Strategy | Production de chaque format, intermédiaires mis en cache. |
| `Publisher` | — | Publication atomique. |
| `DocumentConverter` | Facade | Orchestration : validation → vérification des dépendances → préparation → production → contrôle → publication. |
| `Doctor`, `Cli` | — | Diagnostic et interface en ligne de commande. |

Pour ajouter un format, déclarez un `FormatSpec` dans `FORMATS` (avec son éventuel format intermédiaire, ses dépendances et sa signature) et, si besoin, un `Producer`.

---

## 🧪 Tests

```bash
python3 -m unittest discover -s tests -v
```

- Les **tests unitaires** n'ont besoin d'aucun outil externe : détection des formats et des distributions, conseils d'installation, Builder, post-traitement DocBook, signatures, délais, validation.
- Les **tests d'intégration** sont ignorés automatiquement si l'outil requis manque : pandoc, LaTeX, Asciidoctor ou pdftops. Calibre et pdf2djvu y sont **simulés** par de faux exécutables, ce qui permet de tester l'enchaînement mobi/azw3/djvu partout.
- Pour pointer vers un Asciidoctor installé hors du `PATH` : `MD2PDF_ASCIIDOCTOR=/chemin/asciidoctor python3 -m unittest ...`.

---

## ⚖️ Licence & Auteur

- **Auteur** : LinuXMaine.org
- **Licence** : MIT
