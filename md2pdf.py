#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
md2pdf — Convertisseur de documents Markdown / AsciiDoc vers PDF, PostScript,
DjVu, EPUB et autres formats de livres numériques.

Le document source (Markdown ou AsciiDoc) est converti par pandoc ; le PDF est
composé par un moteur LaTeX (lualatex de préférence) avec une police
monospace couvrant les caractères de filets (─ ┌ ┘) des schémas « ASCII-art ».

Formats d'entrée
----------------
    Markdown  (.md .markdown .mdown .mkd .mkdn .txt) ... lu nativement par pandoc
    GFM / CommonMark (via --from)  ..................... lu nativement par pandoc
    AsciiDoc  (.adoc .asciidoc) ........................ Asciidoctor -> DocBook 5
                                                         -> pandoc

    pandoc ne sait PAS lire l'AsciiDoc : le document est d'abord converti en
    DocBook 5 par Asciidoctor (référence du langage), puis lu par pandoc.
    Les blocs littéraux (« .... ») sont remis en police monospace au passage.

Formats de sortie (option --to, répétable, séparateurs « , » acceptés)
---------------------------------------------------------------------
    pdf    PDF (pandoc + LaTeX)                       [défaut]
    ps     PostScript niveau 3 (PDF -> pdftops, à défaut pdf2ps)
    djvu   DjVu (PDF -> pdf2djvu)
    epub   EPUB 3 (pandoc)            epub2  EPUB 2 (pandoc)
    fb2    FictionBook 2 (pandoc)
    mobi   Mobipocket (EPUB -> ebook-convert de Calibre)
    azw3   Kindle KF8 (EPUB -> ebook-convert de Calibre)
    html   HTML5 autonome, ressources embarquées (pandoc)
    docx   Word · odt  OpenDocument · rtf  RTF · tex  source LaTeX
    Groupes : ebooks (epub, fb2, mobi, azw3), print (pdf, ps, djvu), all.

Architecture (orientée objet, patrons de conception)
----------------------------------------------------
    Singleton ................ Console (sortie colorisée centralisée)
    Chain of Responsibility .. EngineResolver (sélection du moteur LaTeX)
    Builder .................. PandocCommandBuilder
    Strategy ................. SourceReader (Markdown / AsciiDoc) et
                               Producer (pandoc / PDF dérivé / Calibre)
    Registry ................. FORMATS, DEPENDENCIES
    Facade ................... DocumentConverter (orchestration)

Robustesse
----------
    - vérification de TOUTES les dépendances avant de commencer (fail-fast),
      avec la commande d'installation adaptée à la distribution détectée ;
    - travail dans un répertoire temporaire, publication ATOMIQUE des
      fichiers (jamais de fichier de sortie tronqué) ;
    - contrôle du type réel de chaque fichier produit (octets magiques) ;
    - délai maximal par outil externe ; arrêt propre de toute l'arborescence
      de processus (groupe de processus) sur délai, Ctrl-C ou SIGTERM ;
    - en multi-format, un échec n'interrompt pas les autres formats
      (sauf --fail-fast) ; un résumé final est affiché ;
    - les métadonnées du document (YAML, en-tête AsciiDoc) priment sur les
      valeurs par défaut ; seules les options passées explicitement sur la
      ligne de commande les écrasent.

Utilisation
-----------
    ./md2pdf.py document.md
    ./md2pdf.py document.adoc
    ./md2pdf.py document.md sortie.pdf --engine xelatex
    ./md2pdf.py document.md --to pdf,epub,mobi --outdir build/
    ./md2pdf.py livre.adoc --to ebooks --cover couverture.jpg --lang fr
    ./md2pdf.py --check-deps
    ./md2pdf.py --list-formats

Codes de sortie
---------------
    0    succès
    1    erreur d'entrée / de validation des options
    2    dépendance manquante ou trop ancienne
    3    échec de la conversion
    4    échec partiel (au moins un format produit, au moins un en échec)
    70   erreur interne inattendue
    130  interruption utilisateur (Ctrl-C)
    143  arrêt demandé (SIGTERM / SIGHUP)

Variables d'environnement
-------------------------
    NO_COLOR                désactive la colorisation
    MD2PDF_<OUTIL>          chemin explicite d'un outil, ex. MD2PDF_PANDOC,
                            MD2PDF_ASCIIDOCTOR, MD2PDF_EBOOK_CONVERT,
                            MD2PDF_PDF2DJVU, MD2PDF_LUALATEX...

Python 3.10+, bibliothèque standard uniquement. Voir README.md pour les
dépendances système par distribution.

Auteur : LinuXMaine.org — Licence : MIT
"""

from __future__ import annotations

import sys

if sys.version_info < (3, 10):  # pragma: no cover - garde de compatibilité
    sys.stderr.write(
        "md2pdf : Python 3.10 ou supérieur est requis "
        "(version détectée : %d.%d).\n" % sys.version_info[:2]
    )
    sys.exit(1)

import argparse
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import tempfile
import time
import traceback
import xml.etree.ElementTree as ET
import zipfile
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Callable, Final, Mapping, Optional, Sequence

# --------------------------------------------------------------------------- #
#  Métadonnées et constantes                                                   #
# --------------------------------------------------------------------------- #

APP_NAME: Final[str] = "md2pdf"
APP_VERSION: Final[str] = "3.0.0"
AUTHOR: Final[str] = "LinuXMaine.org"

#: Moteurs LaTeX testés, par ordre de préférence décroissant.
ENGINE_PREFERENCE: Final[tuple[str, ...]] = ("lualatex", "xelatex", "tectonic", "pdflatex")

#: Moteurs sachant exploiter les polices système (fontspec).
FONT_CAPABLE_ENGINES: Final[frozenset[str]] = frozenset({"lualatex", "xelatex", "tectonic"})

#: Police monospace contenant les glyphes de filets (─ ┌ ┘) des schémas ASCII.
MONO_FONT: Final[str] = "DejaVu Sans Mono"

#: Versions minimales / seuils de fonctionnalités des outils externes.
MIN_PANDOC_VERSION: Final[tuple[int, ...]] = (2, 0)
PANDOC_EMBED_RESOURCES_SINCE: Final[tuple[int, ...]] = (2, 19)
PANDOC_SYNTAX_HIGHLIGHTING_SINCE: Final[tuple[int, ...]] = (3, 8)
ASCIIDOCTOR_FAILURE_LEVEL_SINCE: Final[tuple[int, ...]] = (1, 5, 7)

#: Délais (secondes).
DEFAULT_TIMEOUT: Final[int] = 600
PROBE_TIMEOUT: Final[int] = 60
KILL_GRACE_PERIOD: Final[float] = 5.0

#: Nombre de lignes de stderr d'un outil reprises dans un message d'erreur.
STDERR_TAIL_LINES: Final[int] = 15

#: Valeurs par défaut des options de mise en page. Elles ne s'appliquent que
#: si le document ne définit pas déjà la variable correspondante.
DEFAULTS: Final[Mapping[str, object]] = {
    "toc": True,
    "toc_depth": 3,
    "margin": "2.4cm",
    "papersize": "a4",
    "fontsize": "11pt",
    "highlight_style": "tango",
    "djvu_dpi": 300,
    "adoc_safe_mode": "safe",
}

HIGHLIGHT_STYLES: Final[tuple[str, ...]] = (
    "pygments", "tango", "espresso", "zenburn", "kate", "monochrome", "breezedark", "haddock",
)
ADOC_SAFE_MODES: Final[tuple[str, ...]] = ("unsafe", "safe", "server", "secure")
COVER_SUFFIXES: Final[frozenset[str]] = frozenset({".jpg", ".jpeg", ".png", ".gif", ".svg"})

_MARGIN_RE: Final = re.compile(r"^\d+(\.\d+)?(cm|mm|in|pt|bp|pc|em|ex)$")
_FONTSIZE_RE: Final = re.compile(r"^\d+(\.\d+)?pt$")
_PAPERSIZE_RE: Final = re.compile(r"^[A-Za-z][A-Za-z0-9]*$")
_LANG_RE: Final = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$")
_ADOC_ATTR_RE: Final = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_-]*!?(=.*)?$", re.DOTALL)
_VERSION_RE: Final = re.compile(r"(\d+)\.(\d+)(?:\.(\d+))?")
_MISSING_STY_RE: Final = re.compile(r"File [`']([^'`]+\.(?:sty|cls|def|fd))' not found")
_BABEL_LANG_RE: Final = re.compile(
    r"Package babel Error: Unknown option [`']([A-Za-z-]+)'|"
    r"language definition file ([A-Za-z-]+)\.ldf was not found")

#: Paquets Debian/Ubuntu/Mint fournissant les langues babel les plus courantes.
_DEBIAN_BABEL_PACKAGES: Final[Mapping[str, str]] = {
    **dict.fromkeys(("french", "francais", "acadian", "canadien"), "texlive-lang-french"),
    **dict.fromkeys(("german", "ngerman", "austrian", "naustrian"), "texlive-lang-german"),
    **dict.fromkeys(("spanish", "catalan", "galician", "basque"), "texlive-lang-spanish"),
    "italian": "texlive-lang-italian",
    **dict.fromkeys(("portuguese", "brazilian", "portuges", "brazil"), "texlive-lang-portuguese"),
    **dict.fromkeys(("russian", "ukrainian", "bulgarian", "serbian"), "texlive-lang-cyrillic"),
    "polish": "texlive-lang-polish", "czech": "texlive-lang-czechslovak",
    "slovak": "texlive-lang-czechslovak", "greek": "texlive-lang-greek",
    "arabic": "texlive-lang-arabic",
}
_MISSING_CHAR_RE: Final = re.compile(r"Missing character: There is no (\S+)")


# --------------------------------------------------------------------------- #
#  Codes de sortie                                                             #
# --------------------------------------------------------------------------- #


class ExitCode(int, Enum):
    """Codes de sortie normalisés du programme."""

    SUCCESS = 0
    INPUT_ERROR = 1
    DEPENDENCY_ERROR = 2
    CONVERSION_ERROR = 3
    PARTIAL_FAILURE = 4
    INTERNAL_ERROR = 70
    INTERRUPTED = 130
    TERMINATED = 143


# --------------------------------------------------------------------------- #
#  Hiérarchie d'exceptions                                                     #
# --------------------------------------------------------------------------- #


class Md2PdfError(Exception):
    """Exception de base du programme ; porte un code de sortie et une astuce."""

    exit_code: ExitCode = ExitCode.CONVERSION_ERROR

    def __init__(self, message: str, *, hint: Optional[str] = None) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint


class InputValidationError(Md2PdfError):
    """Fichier d'entrée ou option invalide."""

    exit_code = ExitCode.INPUT_ERROR


class DependencyError(Md2PdfError):
    """Un outil système requis est introuvable ou trop ancien."""

    exit_code = ExitCode.DEPENDENCY_ERROR


class EngineNotFoundError(DependencyError):
    """Aucun moteur LaTeX utilisable n'a été trouvé."""


class ConversionError(Md2PdfError):
    """Un outil de conversion a échoué ou produit un résultat invalide."""

    exit_code = ExitCode.CONVERSION_ERROR


class TerminationRequested(Exception):
    """Levée par le gestionnaire de SIGTERM / SIGHUP pour un arrêt propre."""

    def __init__(self, signum: int) -> None:
        super().__init__(f"signal {signum}")
        self.signum = signum


# --------------------------------------------------------------------------- #
#  Console colorisée — patron Singleton                                        #
# --------------------------------------------------------------------------- #


class Ansi:
    """Séquences d'échappement ANSI."""

    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    RED = "\033[31m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    BLUE = "\033[34m"
    MAGENTA = "\033[35m"
    CYAN = "\033[36m"
    GREY = "\033[90m"


class LogLevel(Enum):
    """Niveaux de journalisation, avec libellé et couleur associés."""

    DEBUG = ("DEBUG", Ansi.GREY)
    INFO = ("INFO", Ansi.CYAN)
    SUCCESS = ("OK", Ansi.GREEN)
    WARNING = ("WARN", Ansi.YELLOW)
    ERROR = ("ERREUR", Ansi.RED)

    def __init__(self, label: str, color: str) -> None:
        self.label = label
        self.color = color


class Console:
    """
    Façade de sortie — patron *Singleton*.

    Les messages de journal vont sur stderr ; les rapports demandés
    explicitement (--check-deps, --list-formats) vont sur stdout. La
    colorisation est désactivée hors terminal, si NO_COLOR est définie,
    si TERM=dumb, ou sur demande (--no-color).
    """

    _instance: Optional["Console"] = None

    def __new__(cls) -> "Console":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self) -> None:
        if getattr(self, "_initialized", False):
            return
        self._initialized = True
        self._verbose = False
        self._quiet = False
        self._color = self._supports_color()

    def configure(
        self, *, verbose: bool = False, quiet: bool = False, color: Optional[bool] = None
    ) -> "Console":
        """Règle verbosité et colorisation ; retourne self (chaînage)."""
        self._verbose = verbose
        self._quiet = quiet
        if color is not None:
            self._color = color
        return self

    @property
    def verbose(self) -> bool:
        return self._verbose

    @staticmethod
    def _supports_color() -> bool:
        if os.environ.get("NO_COLOR") is not None:
            return False
        if os.environ.get("TERM", "") == "dumb":
            return False
        try:
            return sys.stderr.isatty()
        except (AttributeError, ValueError):
            return False

    def paint(self, text: str, *styles: str, stream=None) -> str:
        """Colorise *text* si le flux cible (stderr par défaut) le permet."""
        stream = stream or sys.stderr
        try:
            tty = stream.isatty()
        except (AttributeError, ValueError):
            tty = False
        if not self._color or not styles or not tty:
            return text
        return "".join(styles) + text + Ansi.RESET

    @staticmethod
    def _write(text: str, stream) -> None:
        try:
            print(text, file=stream, flush=True)
        except BrokenPipeError:  # sortie redirigée vers un tube fermé (| head)
            pass
        except UnicodeEncodeError:
            enc = getattr(stream, "encoding", None) or "ascii"
            print(text.encode(enc, "replace").decode(enc), file=stream, flush=True)

    def _emit(self, level: LogLevel, message: str) -> None:
        if self._quiet and level not in (LogLevel.ERROR, LogLevel.WARNING):
            return
        if level is LogLevel.DEBUG and not self._verbose:
            return
        tag = self.paint(f"{level.label:>6}", Ansi.BOLD, level.color)
        prefix = self.paint(f"[{APP_NAME}]", Ansi.DIM)
        self._write(f"{prefix} {tag}  {message}", sys.stderr)

    def debug(self, message: str) -> None:
        self._emit(LogLevel.DEBUG, message)

    def info(self, message: str) -> None:
        self._emit(LogLevel.INFO, message)

    def success(self, message: str) -> None:
        self._emit(LogLevel.SUCCESS, message)

    def warning(self, message: str) -> None:
        self._emit(LogLevel.WARNING, message)

    def error(self, message: str, *, hint: Optional[str] = None) -> None:
        self._emit(LogLevel.ERROR, self.paint(message, Ansi.BOLD))
        if hint:
            for index, line in enumerate(hint.splitlines()):
                label = "Astuce : " if index == 0 else "         "
                self._emit(LogLevel.INFO, self.paint(label + line, Ansi.DIM))

    def plain(self, text: str = "") -> None:
        """Écrit sur stdout (rapports), quelle que soit la verbosité."""
        self._write(text, sys.stdout)


# --------------------------------------------------------------------------- #
#  Détection de la plate-forme                                                 #
# --------------------------------------------------------------------------- #


class OsFamily(Enum):
    """Familles de systèmes partageant un gestionnaire de paquets."""

    DEBIAN = ("debian", "Debian / Ubuntu / Linux Mint", "sudo apt install")
    FEDORA = ("fedora", "Fedora", "sudo dnf install")
    RHEL = ("rhel", "RHEL / Rocky / AlmaLinux / CentOS Stream", "sudo dnf install")
    ARCH = ("arch", "Arch Linux / Manjaro", "sudo pacman -S --needed")
    MACOS = ("macos", "macOS (Homebrew)", "brew install")
    UNKNOWN = ("unknown", "système non reconnu", "")

    def __init__(self, key: str, label: str, installer: str) -> None:
        self.key = key
        self.label = label
        self.installer = installer


_FAMILY_IDS: Final[Mapping[str, OsFamily]] = {
    **dict.fromkeys(
        ("debian", "ubuntu", "linuxmint", "mint", "pop", "elementary", "raspbian",
         "kali", "zorin", "neon", "devuan", "mx"), OsFamily.DEBIAN),
    "fedora": OsFamily.FEDORA,
    **dict.fromkeys(
        ("rhel", "centos", "rocky", "almalinux", "ol", "eurolinux", "circle"), OsFamily.RHEL),
    **dict.fromkeys(("arch", "manjaro", "endeavouros", "garuda", "artix"), OsFamily.ARCH),
}


@dataclass(frozen=True, slots=True)
class Platform:
    """Système d'exploitation détecté (sert à proposer les bons paquets)."""

    family: OsFamily
    pretty_name: str

    @classmethod
    def detect(cls, os_release: Path = Path("/etc/os-release")) -> "Platform":
        if sys.platform == "darwin":
            return cls(OsFamily.MACOS, "macOS")
        fields = cls._read_os_release(os_release)
        pretty = fields.get("PRETTY_NAME") or fields.get("NAME") or sys.platform
        candidates = [fields.get("ID", "")] + fields.get("ID_LIKE", "").split()
        for candidate in candidates:
            family = _FAMILY_IDS.get(candidate.lower())
            if family is not None:
                return cls(family, pretty)
        return cls(OsFamily.UNKNOWN, pretty)

    @staticmethod
    def _read_os_release(path: Path) -> dict[str, str]:
        fields: dict[str, str] = {}
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return fields
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            fields[key.strip()] = value.strip().strip("\"'")
        return fields


# --------------------------------------------------------------------------- #
#  Catalogue des dépendances système — patron Registry                         #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Dependency:
    """Un outil système, ses binaires possibles et ses paquets par famille."""

    key: str
    label: str
    binaries: tuple[str, ...]
    purpose: str
    packages: Mapping[OsFamily, str]
    fallback: str = ""
    optional: bool = False

    def install_hint(self, platform: Platform) -> str:
        package = self.packages.get(platform.family)
        if package and platform.family.installer:
            return f"{platform.family.installer} {package}"
        return self.fallback or "Installez « " + " ou ".join(self.binaries) + " »."


_RHEL_NOTE: Final[str] = (
    "Sur RHEL et dérivés, activez d'abord CRB et EPEL :\n"
    "  Rocky / Alma : sudo dnf config-manager --set-enabled crb && "
    "sudo dnf install epel-release\n"
    "  RHEL         : sudo subscription-manager repos --enable "
    "codeready-builder-for-rhel-$(rpm -E %rhel)-$(arch)-rpms && sudo dnf install "
    "https://dl.fedoraproject.org/pub/epel/epel-release-latest-$(rpm -E %rhel).noarch.rpm"
)

_FEDORA_TEX: Final[str] = (
    "texlive-luatex texlive-collection-latexrecommended "
    "texlive-collection-fontsrecommended 'tex(unicode-math.sty)' 'tex(framed.sty)' "
    "'tex(french.ldf)' "
    "'tex(upquote.sty)' 'tex(microtype.sty)' 'tex(parskip.sty)' 'tex(xurl.sty)' "
    "'tex(bookmark.sty)' 'tex(footnotehyper.sty)'"
)

DEPENDENCIES: Final[Mapping[str, Dependency]] = {
    "pandoc": Dependency(
        "pandoc", "pandoc", ("pandoc",), "obligatoire (toutes conversions)",
        {
            OsFamily.DEBIAN: "pandoc",
            OsFamily.FEDORA: "pandoc",
            OsFamily.RHEL: "pandoc",
            OsFamily.ARCH: "pandoc-cli",
            OsFamily.MACOS: "pandoc",
        },
        fallback="Binaire officiel : https://github.com/jgm/pandoc/releases",
    ),
    "latex": Dependency(
        "latex", "moteur LaTeX", ENGINE_PREFERENCE, "sorties pdf, ps, djvu",
        {
            OsFamily.DEBIAN: "texlive-luatex texlive-latex-recommended "
                             "texlive-latex-extra texlive-fonts-recommended lmodern "
                             "texlive-lang-french",
            OsFamily.FEDORA: _FEDORA_TEX,
            OsFamily.RHEL: _FEDORA_TEX,
            OsFamily.ARCH: "texlive-basic texlive-latex texlive-latexrecommended "
                           "texlive-latexextra texlive-fontsrecommended texlive-luatex",
            OsFamily.MACOS: "--cask mactex-no-gui",
        },
        fallback="Installez TeX Live (https://tug.org/texlive/) ou tectonic.",
    ),
    "font": Dependency(
        "font", f"police {MONO_FONT}", (), "schémas ASCII (filets) dans le PDF",
        {
            OsFamily.DEBIAN: "fonts-dejavu-core",
            OsFamily.FEDORA: "dejavu-sans-mono-fonts",
            OsFamily.RHEL: "dejavu-sans-mono-fonts",
            OsFamily.ARCH: "ttf-dejavu",
            OsFamily.MACOS: "--cask font-dejavu",
        },
        optional=True,
    ),
    "fontconfig": Dependency(
        "fontconfig", "fontconfig (fc-list)", ("fc-list",), "détection de la police",
        {f: "fontconfig" for f in (OsFamily.DEBIAN, OsFamily.FEDORA, OsFamily.RHEL,
                                   OsFamily.ARCH, OsFamily.MACOS)},
        optional=True,
    ),
    "asciidoctor": Dependency(
        "asciidoctor", "Asciidoctor", ("asciidoctor",), "entrée AsciiDoc (.adoc)",
        {
            OsFamily.DEBIAN: "asciidoctor",
            OsFamily.FEDORA: "rubygem-asciidoctor",
            OsFamily.RHEL: "rubygem-asciidoctor",
            OsFamily.ARCH: "asciidoctor",
            OsFamily.MACOS: "asciidoctor",
        },
        fallback="sudo gem install asciidoctor   (nécessite Ruby)",
    ),
    "postscript": Dependency(
        "postscript", "pdftops / pdf2ps", ("pdftops", "pdf2ps"), "sortie ps",
        {
            OsFamily.DEBIAN: "poppler-utils",
            OsFamily.FEDORA: "poppler-utils",
            OsFamily.RHEL: "poppler-utils",
            OsFamily.ARCH: "poppler",
            OsFamily.MACOS: "poppler",
        },
        fallback="Installez poppler-utils (pdftops) ou ghostscript (pdf2ps).",
    ),
    "pdf2djvu": Dependency(
        "pdf2djvu", "pdf2djvu", ("pdf2djvu",), "sortie djvu",
        {
            OsFamily.DEBIAN: "pdf2djvu",
            OsFamily.FEDORA: "pdf2djvu",
        },
        fallback="Non packagé sur ce système : compilez https://github.com/jwilk/pdf2djvu",
    ),
    "calibre": Dependency(
        "calibre", "Calibre (ebook-convert)", ("ebook-convert",), "sorties mobi, azw3",
        {
            OsFamily.DEBIAN: "calibre",
            OsFamily.FEDORA: "calibre",
            OsFamily.ARCH: "calibre",
            OsFamily.MACOS: "--cask calibre",
        },
        fallback=(
            "Installeur officiel : sudo -v && wget -nv -O- "
            "https://download.calibre-ebook.com/linux-installer.sh | sudo sh /dev/stdin"
        ),
    ),
}


def babel_language_hint(language: str, platform: Platform) -> str:
    """Commande installant le support babel d'une langue (ex. french)."""
    if platform.family in (OsFamily.FEDORA, OsFamily.RHEL):
        return f"sudo dnf install 'tex({language}.ldf)'"
    if platform.family is OsFamily.DEBIAN:
        package = _DEBIAN_BABEL_PACKAGES.get(language.lower(), "texlive-lang-european")
        return f"sudo apt install {package}"
    if platform.family is OsFamily.ARCH:  # mêmes collections TeX Live, autre nommage
        package = _DEBIAN_BABEL_PACKAGES.get(language.lower(), "texlive-lang-european")
        return f"sudo pacman -S --needed {package.replace('texlive-lang-', 'texlive-lang')}"
    return f"Installez le support babel « {language} » de votre distribution TeX."


def latex_package_hint(filename: str, platform: Platform) -> str:
    """Commande permettant d'installer le paquet fournissant un .sty manquant."""
    if platform.family in (OsFamily.FEDORA, OsFamily.RHEL):
        return f"sudo dnf install 'tex({filename})'"
    if platform.family is OsFamily.DEBIAN:
        return (f"Cherchez le paquet : apt-file search {filename}   "
                "(souvent texlive-latex-extra)")
    if platform.family is OsFamily.ARCH:
        return f"Cherchez le paquet : pacman -F {filename}"
    return f"Installez le paquet TeX fournissant {filename} (tlmgr install ...)."


# --------------------------------------------------------------------------- #
#  Localisation des outils et exécution des processus                          #
# --------------------------------------------------------------------------- #


class Toolbox:
    """
    Localise les exécutables externes.

    La variable d'environnement MD2PDF_<NOM> (ex. MD2PDF_EBOOK_CONVERT)
    permet d'imposer un chemin ; sinon le PATH est consulté.
    """

    def __init__(self, environ: Optional[Mapping[str, str]] = None) -> None:
        self._environ = os.environ if environ is None else environ
        self._cache: dict[str, Optional[str]] = {}

    @staticmethod
    def env_var(name: str) -> str:
        return "MD2PDF_" + re.sub(r"[^A-Za-z0-9]", "_", name).upper()

    def find(self, name: str) -> Optional[str]:
        if name in self._cache:
            return self._cache[name]
        override = self._environ.get(self.env_var(name))
        if override:
            path = override if os.path.isfile(override) and os.access(override, os.X_OK) else None
        else:
            path = shutil.which(name)
        self._cache[name] = path
        return path

    def find_any(self, names: Sequence[str]) -> Optional[tuple[str, str]]:
        """Premier outil disponible parmi *names* : (nom, chemin)."""
        for name in names:
            path = self.find(name)
            if path:
                return name, path
        return None


@dataclass(frozen=True, slots=True)
class ProcessResult:
    """Résultat d'un processus externe terminé."""

    command: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str
    duration: float

    def tail(self, lines: int = STDERR_TAIL_LINES) -> str:
        text = (self.stderr or self.stdout or "").strip()
        useful = [line.rstrip() for line in text.splitlines()
                  if line.strip() and not line.lstrip().startswith(("Type  H", "See the "))]
        return "\n".join(useful[-lines:])


class ProcessRunner:
    """
    Exécute un outil externe de façon sûre.

    - pas de shell (aucune injection possible) ; stdin fermé ;
    - le processus est placé dans son propre groupe : en cas de délai
      dépassé, de Ctrl-C ou de SIGTERM, TOUTE l'arborescence (pandoc et le
      moteur LaTeX qu'il lance) est arrêtée (SIGTERM puis SIGKILL) ;
    - sorties décodées en UTF-8 de façon tolérante.
    """

    _POSIX: Final[bool] = os.name == "posix"

    def __init__(self, console: Console) -> None:
        self._console = console

    def run(
        self,
        command: Sequence[str],
        *,
        timeout: float,
        cwd: Optional[Path] = None,
        env: Optional[Mapping[str, str]] = None,
    ) -> ProcessResult:
        cmd = tuple(str(part) for part in command)
        self._console.debug("$ " + shlex.join(cmd))
        full_env = None
        if env:
            full_env = dict(os.environ)
            full_env.update(env)
        started = time.monotonic()
        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=str(cwd) if cwd else None,
                env=full_env,
                start_new_session=self._POSIX,
            )
        except FileNotFoundError as exc:
            raise DependencyError(f"Exécutable introuvable : {cmd[0]}") from exc
        except PermissionError as exc:
            raise DependencyError(f"Exécutable non autorisé : {cmd[0]} ({exc})") from exc
        except OSError as exc:
            raise ConversionError(f"Impossible de lancer {cmd[0]} : {exc}") from exc

        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            self._terminate(proc)
            raise ConversionError(
                f"{Path(cmd[0]).name} : délai dépassé ({timeout:.0f} s).",
                hint="Augmentez le délai avec --timeout SECONDES.",
            ) from exc
        except BaseException:
            # Ctrl-C, SIGTERM... : on ne laisse aucun processus orphelin.
            self._terminate(proc)
            raise

        result = ProcessResult(
            command=cmd,
            returncode=proc.returncode,
            stdout=out.decode("utf-8", errors="replace"),
            stderr=err.decode("utf-8", errors="replace"),
            duration=time.monotonic() - started,
        )
        self._console.debug(
            f"  -> code {result.returncode} en {result.duration:.1f} s"
        )
        return result

    def _terminate(self, proc: subprocess.Popen) -> None:
        if proc.poll() is not None:
            return
        for sig, wait in ((signal.SIGTERM, KILL_GRACE_PERIOD), (signal.SIGKILL, KILL_GRACE_PERIOD)):
            try:
                if self._POSIX:
                    os.killpg(proc.pid, sig)
                else:  # pragma: no cover - non POSIX
                    proc.kill()
            except (ProcessLookupError, PermissionError):
                return
            try:
                proc.communicate(timeout=wait)
                return
            except subprocess.TimeoutExpired:
                continue
            except (OSError, ValueError):
                return


def parse_version(text: str) -> Optional[tuple[int, ...]]:
    """Extrait le premier numéro de version « X.Y[.Z] » d'un texte."""
    match = _VERSION_RE.search(text or "")
    if not match:
        return None
    return tuple(int(part) for part in match.groups() if part is not None)


def format_version(version: Optional[tuple[int, ...]]) -> str:
    return ".".join(map(str, version)) if version else "?"


#: Option d'affichage de la version, pour les outils ne suivant pas « --version ».
_VERSION_FLAGS: Final[Mapping[str, str]] = {"pdftops": "-v", "pdf2ps": "--help"}


def probe_version(runner: ProcessRunner, path: str) -> Optional[tuple[int, ...]]:
    """Version d'un outil (« --version » par défaut) ; None si indéterminable."""
    flag = _VERSION_FLAGS.get(Path(path).name, "--version")
    try:
        result = runner.run([path, flag], timeout=PROBE_TIMEOUT)
    except Md2PdfError:
        return None
    first_line = (result.stdout or result.stderr).strip().splitlines()
    return parse_version(first_line[0]) if first_line else None


def font_available(toolbox: Toolbox, runner: ProcessRunner, font: str) -> Optional[bool]:
    """True/False si fc-list répond ; None si on ne peut pas savoir."""
    fc_list = toolbox.find("fc-list")
    if not fc_list:
        return None
    try:
        result = runner.run([fc_list, ":", "family"], timeout=PROBE_TIMEOUT)
    except Md2PdfError:
        return None
    if result.returncode != 0:
        return None
    return font.lower() in result.stdout.lower()


# --------------------------------------------------------------------------- #
#  Formats d'entrée et de sortie                                               #
# --------------------------------------------------------------------------- #


class InputFormat(Enum):
    """Formats d'entrée pris en charge."""

    MARKDOWN = ("markdown", "Markdown (dialecte pandoc)",
                (".md", ".markdown", ".mdown", ".mkd", ".mkdn", ".txt"))
    GFM = ("gfm", "GitHub Flavored Markdown", ())
    COMMONMARK = ("commonmark", "CommonMark", ())
    ASCIIDOC = ("asciidoc", "AsciiDoc (via Asciidoctor)", (".adoc", ".asciidoc"))

    def __init__(self, key: str, label: str, suffixes: tuple[str, ...]) -> None:
        self.key = key
        self.label = label
        self.suffixes = suffixes

    @classmethod
    def from_key(cls, key: str) -> "InputFormat":
        for member in cls:
            if member.key == key:
                return member
        raise InputValidationError(f"Format d'entrée inconnu : {key}")

    @classmethod
    def from_suffix(cls, suffix: str) -> Optional["InputFormat"]:
        suffix = suffix.lower()
        for member in cls:
            if suffix in member.suffixes:
                return member
        return None


class Backend(Enum):
    """Mode de production d'un format de sortie."""

    PANDOC = "pandoc"
    FROM_PDF = "pdf"          # dérivé du PDF
    CALIBRE = "calibre"       # dérivé de l'EPUB par Calibre


def _zip_member_equals(path: Path, member: str, expected: bytes) -> bool:
    try:
        with zipfile.ZipFile(path) as archive:
            return archive.read(member).strip() == expected
    except (zipfile.BadZipFile, KeyError, OSError):
        return False


def _zip_has_member(path: Path, member: str) -> bool:
    try:
        with zipfile.ZipFile(path) as archive:
            return member in archive.namelist()
    except (zipfile.BadZipFile, OSError):
        return False


def _head(path: Path, size: int = 65536) -> bytes:
    with path.open("rb") as handle:
        return handle.read(size)


@dataclass(frozen=True)
class FormatSpec:
    """Description d'un format de sortie."""

    key: str
    extension: str
    label: str
    backend: Backend
    pandoc_writer: Optional[str] = None
    #: Format intermédiaire dont celui-ci est dérivé (« pdf », « epub »).
    derived_from: Optional[str] = None
    #: Dépendances (clés de DEPENDENCIES) propres à ce format.
    requires: tuple[str, ...] = ()
    #: Contrôle du contenu produit : renvoie True si le fichier est valide.
    check: Callable[[Path], bool] = field(default=lambda p: True, repr=False)


FORMATS: Final[Mapping[str, FormatSpec]] = {
    "pdf": FormatSpec("pdf", ".pdf", "PDF (pandoc + LaTeX)", Backend.PANDOC, "latex",
                      requires=("latex",), check=lambda p: _head(p, 8).startswith(b"%PDF-")),
    "ps": FormatSpec("ps", ".ps", "PostScript niveau 3", Backend.FROM_PDF,
                     derived_from="pdf", requires=("postscript",),
                     check=lambda p: _head(p, 8).startswith(b"%!PS")),
    "djvu": FormatSpec("djvu", ".djvu", "DjVu", Backend.FROM_PDF,
                       derived_from="pdf", requires=("pdf2djvu",),
                       check=lambda p: _head(p, 16).startswith(b"AT&TFORM")),
    "epub": FormatSpec("epub", ".epub", "EPUB 3", Backend.PANDOC, "epub3",
                       check=lambda p: _zip_member_equals(p, "mimetype", b"application/epub+zip")),
    "epub2": FormatSpec("epub2", ".epub", "EPUB 2", Backend.PANDOC, "epub2",
                        check=lambda p: _zip_member_equals(p, "mimetype", b"application/epub+zip")),
    "fb2": FormatSpec("fb2", ".fb2", "FictionBook 2", Backend.PANDOC, "fb2",
                      check=lambda p: b"<FictionBook" in _head(p, 4096)),
    "mobi": FormatSpec("mobi", ".mobi", "Mobipocket (Kindle ancien)", Backend.CALIBRE,
                       derived_from="epub", requires=("calibre",),
                       check=lambda p: _head(p, 68)[60:68] == b"BOOKMOBI"),
    "azw3": FormatSpec("azw3", ".azw3", "Kindle KF8 (AZW3)", Backend.CALIBRE,
                       derived_from="epub", requires=("calibre",),
                       check=lambda p: _head(p, 68)[60:68] == b"BOOKMOBI"),
    "html": FormatSpec("html", ".html", "HTML5 autonome", Backend.PANDOC, "html5",
                       check=lambda p: b"<html" in _head(p, 8192).lower()),
    "docx": FormatSpec("docx", ".docx", "Microsoft Word", Backend.PANDOC, "docx",
                       check=lambda p: _zip_has_member(p, "[Content_Types].xml")),
    "odt": FormatSpec("odt", ".odt", "OpenDocument Texte", Backend.PANDOC, "odt",
                      check=lambda p: _zip_member_equals(
                          p, "mimetype", b"application/vnd.oasis.opendocument.text")),
    "rtf": FormatSpec("rtf", ".rtf", "Rich Text Format", Backend.PANDOC, "rtf",
                      check=lambda p: _head(p, 8).startswith(b"{\\rtf")),
    "tex": FormatSpec("tex", ".tex", "Source LaTeX autonome", Backend.PANDOC, "latex",
                      check=lambda p: b"\\documentclass" in _head(p)),
}

FORMAT_ALIASES: Final[Mapping[str, str]] = {
    "epub3": "epub", "htm": "html", "html5": "html", "postscript": "ps",
    "kindle": "azw3", "kf8": "azw3", "latex": "tex", "fictionbook": "fb2",
}

FORMAT_GROUPS: Final[Mapping[str, tuple[str, ...]]] = {
    "ebooks": ("epub", "fb2", "mobi", "azw3"),
    "print": ("pdf", "ps", "djvu"),
    "all": tuple(k for k in FORMATS if k != "epub2"),
}

_EXTENSION_TO_FORMAT: Final[Mapping[str, str]] = {
    **{spec.extension: key for key, spec in FORMATS.items() if key != "epub2"},
    ".htm": "html",
}


def parse_format_list(values: Optional[Sequence[str]]) -> list[str]:
    """Normalise « --to pdf,epub --to ebooks » en liste ordonnée sans doublon."""
    result: list[str] = []
    for value in values or ():
        for token in value.split(","):
            token = token.strip().lower()
            if not token:
                continue
            token = FORMAT_ALIASES.get(token, token)
            keys = FORMAT_GROUPS.get(token, (token,))
            for key in keys:
                if key not in FORMATS:
                    raise InputValidationError(
                        f"Format de sortie inconnu : « {token} ».",
                        hint="Formats disponibles : " + ", ".join(FORMATS)
                        + " ; groupes : " + ", ".join(FORMAT_GROUPS)
                        + " (voir --list-formats).",
                    )
                if key not in result:
                    result.append(key)
    return result


def format_from_extension(path: Path) -> Optional[str]:
    return _EXTENSION_TO_FORMAT.get(path.suffix.lower())


# --------------------------------------------------------------------------- #
#  Options de conversion (objet de valeur)                                     #
# --------------------------------------------------------------------------- #


@dataclass(slots=True)
class ConversionOptions:
    """Paramètres d'une conversion, validés par OptionsValidator."""

    source: Path
    outputs: dict[str, Path]
    input_format: Optional[InputFormat] = None
    engine: Optional[str] = None
    toc: bool = True
    toc_depth: int = 3
    number_sections: bool = False
    margin: str = "2.4cm"
    papersize: str = "a4"
    fontsize: str = "11pt"
    highlight_style: str = "tango"
    mono_font: str = MONO_FONT
    lang: Optional[str] = None
    cover: Optional[Path] = None
    djvu_dpi: int = 300
    adoc_attributes: tuple[str, ...] = ()
    adoc_safe_mode: str = "safe"
    strict: bool = False
    fail_fast: bool = False
    timeout: int = DEFAULT_TIMEOUT
    keep_temp: bool = False
    extra_args: tuple[str, ...] = ()
    #: Noms des options passées explicitement : elles priment sur le document.
    explicit: frozenset[str] = frozenset()


class OptionsValidator:
    """Valide les options avant tout travail (erreurs claires et précoces)."""

    def __init__(self, console: Console) -> None:
        self._console = console

    def validate(self, opts: ConversionOptions) -> None:
        if not opts.outputs:
            raise InputValidationError("Aucun format de sortie demandé.")
        if not 1 <= opts.toc_depth <= 6:
            raise InputValidationError(
                f"--toc-depth doit être compris entre 1 et 6 (reçu : {opts.toc_depth}).")
        if not _MARGIN_RE.match(opts.margin):
            raise InputValidationError(
                f"Marge invalide : « {opts.margin} ».", hint="Exemples : 2cm, 25mm, 1in.")
        if not _FONTSIZE_RE.match(opts.fontsize):
            raise InputValidationError(
                f"Taille de police invalide : « {opts.fontsize} ».", hint="Exemples : 10pt, 11pt, 12pt.")
        if opts.fontsize not in ("10pt", "11pt", "12pt"):
            self._console.warning(
                f"La classe LaTeX « article » ne gère que 10pt, 11pt et 12pt : "
                f"« {opts.fontsize} » risque d'être ignoré.")
        if not _PAPERSIZE_RE.match(opts.papersize):
            raise InputValidationError(
                f"Format de papier invalide : « {opts.papersize} ».", hint="Exemples : a4, a5, letter.")
        if opts.lang is not None and not _LANG_RE.match(opts.lang):
            raise InputValidationError(
                f"Code de langue invalide : « {opts.lang} ».", hint="Exemples : fr, fr-FR, en-US.")
        if opts.timeout <= 0:
            raise InputValidationError("--timeout doit être strictement positif.")
        if not 72 <= opts.djvu_dpi <= 1200:
            raise InputValidationError("--djvu-dpi doit être compris entre 72 et 1200.")
        for attr in opts.adoc_attributes:
            if not _ADOC_ATTR_RE.match(attr):
                raise InputValidationError(
                    f"Attribut AsciiDoc invalide : « {attr} ».",
                    hint="Formes acceptées : nom, nom!, nom=valeur.")
        if opts.cover is not None:
            self._validate_cover(opts.cover)
        self._validate_outputs(opts)

    @staticmethod
    def _validate_cover(cover: Path) -> None:
        if not cover.is_file():
            raise InputValidationError(f"Image de couverture introuvable : {cover}")
        if cover.suffix.lower() not in COVER_SUFFIXES:
            raise InputValidationError(
                f"Format de couverture non pris en charge : {cover.suffix}",
                hint="Utilisez une image " + ", ".join(sorted(COVER_SUFFIXES)) + ".")
        if not os.access(cover, os.R_OK):
            raise InputValidationError(f"Image de couverture non lisible : {cover}")

    def _validate_outputs(self, opts: ConversionOptions) -> None:
        seen: dict[Path, str] = {}
        source = opts.source.resolve()
        for key, path in opts.outputs.items():
            resolved = path.resolve()
            if resolved == source:
                raise InputValidationError(
                    f"La sortie {key} écraserait le fichier source : {path}")
            if resolved in seen:
                raise InputValidationError(
                    f"Les formats « {seen[resolved]} » et « {key} » écriraient le même "
                    f"fichier : {path}",
                    hint="Lancez deux conversions distinctes ou changez la sortie.")
            seen[resolved] = key
            if resolved.is_dir():
                raise InputValidationError(f"La sortie est un répertoire : {path}")
            if resolved.exists() and not os.access(resolved, os.W_OK):
                raise InputValidationError(f"Fichier de sortie non inscriptible : {path}")
            expected = FORMATS[key].extension
            if path.suffix.lower() != expected and not (key == "html" and path.suffix.lower() == ".htm"):
                self._console.warning(
                    f"La sortie {key} « {path.name} » n'a pas l'extension attendue {expected}.")


# --------------------------------------------------------------------------- #
#  Résolution du moteur LaTeX — patron Chain of Responsibility                 #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class Engine:
    """Moteur LaTeX résolu."""

    name: str
    path: str
    supports_system_fonts: bool


class EngineHandler:
    """Maillon de la chaîne : sait fournir un moteur précis s'il est installé."""

    def __init__(self, name: str, finder: Callable[[str], Optional[str]]) -> None:
        self._name = name
        self._finder = finder
        self._next: Optional[EngineHandler] = None

    def set_next(self, handler: "EngineHandler") -> "EngineHandler":
        self._next = handler
        return handler

    def resolve(self, requested: Optional[str]) -> Engine:
        """
        - moteur demandé : seul le maillon correspondant répond (ou échoue) ;
        - sinon : le premier moteur disponible dans l'ordre de préférence.
        """
        if requested is not None and requested != self._name:
            return self._delegate(requested)
        path = self._finder(self._name)
        if path:
            return Engine(self._name, path, self._name in FONT_CAPABLE_ENGINES)
        if requested is not None:
            raise EngineNotFoundError(
                f"Le moteur LaTeX demandé « {self._name} » est introuvable.",
                hint="Installez-le ou choisissez un autre moteur via --engine.")
        return self._delegate(requested)

    def _delegate(self, requested: Optional[str]) -> Engine:
        if self._next is not None:
            return self._next.resolve(requested)
        raise EngineNotFoundError("Aucun moteur LaTeX utilisable n'a été trouvé.")


class EngineResolver:
    """Construit et exécute la chaîne de résolution des moteurs."""

    def __init__(self, finder: Callable[[str], Optional[str]],
                 preference: Sequence[str] = ENGINE_PREFERENCE) -> None:
        handlers = [EngineHandler(name, finder) for name in preference]
        for current, following in zip(handlers, handlers[1:]):
            current.set_next(following)
        self._chain = handlers[0]

    def resolve(self, requested: Optional[str]) -> Engine:
        return self._chain.resolve(requested)


# --------------------------------------------------------------------------- #
#  Lecture de la source — patron Strategy                                      #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class PreparedSource:
    """Source prête à être lue par pandoc."""

    path: Path
    pandoc_format: str
    base_dir: Path


class SourceReader(ABC):
    """Prépare un document source pour pandoc."""

    #: Dépendances (clés de DEPENDENCIES) nécessaires à ce lecteur.
    requires: tuple[str, ...] = ()

    @abstractmethod
    def prepare(self, source: Path, workdir: Path) -> PreparedSource:
        """Retourne la source à donner à pandoc (éventuellement convertie)."""


class PandocNativeReader(SourceReader):
    """Formats lus directement par pandoc (Markdown, GFM, CommonMark)."""

    def __init__(self, pandoc_format: str) -> None:
        self._format = pandoc_format

    def prepare(self, source: Path, workdir: Path) -> PreparedSource:
        return PreparedSource(source, self._format, source.parent)


class DocBookPostProcessor:
    """
    Corrige le DocBook 5 produit par Asciidoctor avant lecture par pandoc.

    Asciidoctor traduit un bloc littéral (« .... ») en
    <literallayout class="monospaced">, que pandoc lit comme un paragraphe en
    police proportionnelle : les schémas ASCII seraient détruits. On le
    transforme en <programlisting>, rendu en bloc de code monospace.
    """

    NS: Final[str] = "http://docbook.org/ns/docbook"

    def process(self, path: Path) -> int:
        ET.register_namespace("", self.NS)
        ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
        try:
            tree = ET.parse(path)
        except (ET.ParseError, OSError) as exc:
            raise ConversionError(f"DocBook intermédiaire illisible : {exc}") from exc
        changed = 0
        for element in tree.iter(f"{{{self.NS}}}literallayout"):
            if element.get("class") == "monospaced":
                element.tag = f"{{{self.NS}}}programlisting"
                del element.attrib["class"]
                changed += 1
        if changed:
            try:
                tree.write(path, encoding="utf-8", xml_declaration=True)
            except OSError as exc:
                raise ConversionError(f"Écriture du DocBook impossible : {exc}") from exc
        return changed


class AsciiDocReader(SourceReader):
    """AsciiDoc -> DocBook 5 (Asciidoctor) -> pandoc."""

    requires = ("asciidoctor",)

    def __init__(self, console: Console, toolbox: Toolbox, runner: ProcessRunner,
                 opts: ConversionOptions) -> None:
        self._console = console
        self._toolbox = toolbox
        self._runner = runner
        self._opts = opts

    def prepare(self, source: Path, workdir: Path) -> PreparedSource:
        binary = self._toolbox.find("asciidoctor")
        if not binary:  # normalement déjà vérifié par le contrôle préalable
            raise DependencyError("Asciidoctor est introuvable.")
        output = workdir / (source.stem + ".docbook.xml")
        command = [binary, "--backend", "docbook5", "--safe-mode", self._opts.adoc_safe_mode,
                   "--base-dir", str(source.parent)]
        version = probe_version(self._runner, binary)
        self._console.debug(f"Asciidoctor {format_version(version)}")
        if version is None or version >= ASCIIDOCTOR_FAILURE_LEVEL_SINCE:
            command += ["--failure-level", "WARN" if self._opts.strict else "ERROR"]
        if self._opts.lang:
            command += ["--attribute", f"lang={self._opts.lang}"]
        for attribute in self._opts.adoc_attributes:
            command += ["--attribute", attribute]
        # Sortie sur stdout : en mode « safe », Asciidoctor refuse d'écrire hors du
        # dossier du document (jail) ; c'est donc nous qui écrivons le fichier.
        command += ["--out-file", "-", str(source)]

        self._console.info("AsciiDoc -> DocBook (Asciidoctor)")
        result = self._runner.run(command, timeout=self._opts.timeout, cwd=source.parent)
        if result.returncode == 0:
            report_tool_messages(self._console, "asciidoctor", result.stderr)
        else:
            raise ConversionError(
                "Asciidoctor a échoué (erreur dans le document AsciiDoc ?).",
                hint=(result.stderr.strip() and result.tail()) or "Aucun message fourni par Asciidoctor.")
        if not result.stdout.strip():
            raise ConversionError("Asciidoctor n'a produit aucun DocBook.")
        try:
            output.write_text(result.stdout, encoding="utf-8")
        except OSError as exc:
            raise ConversionError(f"Écriture du DocBook impossible : {exc}") from exc
        fixed = DocBookPostProcessor().process(output)
        if fixed:
            self._console.debug(f"{fixed} bloc(s) littéral(aux) remis en monospace")
        return PreparedSource(output, "docbook", source.parent)


def report_tool_messages(console: Console, tool: str, stderr: str, *, shown: int = 5) -> None:
    """Résume les avertissements d'un outil (glyphes manquants regroupés)."""
    if not stderr:
        return
    missing = sorted(set(_MISSING_CHAR_RE.findall(stderr)))
    if missing:
        console.warning(
            f"{tool} : {len(missing)} caractère(s) absent(s) de la police : "
            + " ".join(missing[:25]) + (" ..." if len(missing) > 25 else ""))
    lines: list[str] = []
    for raw in stderr.splitlines():
        line = raw.strip()
        if not line or "Missing character" in line:
            continue
        if re.search(r"\b(WARNING|WARN|ERROR)\b", line) and line not in lines:
            lines.append(line)
    if not lines:
        return
    console.warning(f"{tool} : {len(lines)} avertissement(s)")
    for index, line in enumerate(lines):
        (console.warning if index < shown else console.debug)("  " + line)


# --------------------------------------------------------------------------- #
#  Construction de la commande pandoc — patron Builder                         #
# --------------------------------------------------------------------------- #


class PandocCommandBuilder:
    """
    Assemble la ligne de commande pandoc.

    Une variable/métadonnée « par défaut » n'est PAS posée si le document la
    définit déjà (en-tête YAML ou AsciiDoc) : pandoc donne en effet la
    priorité à -V / -M sur le document. Seules les valeurs forcées (options
    explicites de l'utilisateur) écrasent le document.
    """

    def __init__(self, pandoc: str, prepared: PreparedSource, output: Path,
                 writer: Optional[str], document_meta: frozenset[str]) -> None:
        self._meta = document_meta
        self.skipped: list[str] = []
        self._args: list[str] = [pandoc, str(prepared.path), "--from", prepared.pandoc_format]
        if writer:
            self._args += ["--to", writer]
        resource_path = os.pathsep.join(dict.fromkeys([str(prepared.base_dir), os.getcwd()]))
        self._args += ["--output", str(output), "--standalone",
                       f"--resource-path={resource_path}"]

    def _defined(self, key: str, force: bool) -> bool:
        if not force and key in self._meta:
            self.skipped.append(key)
            return True
        return False

    def variable(self, key: str, value: str, *, force: bool = False) -> "PandocCommandBuilder":
        if not self._defined(key, force):
            self._args += ["--variable", f"{key}={value}"]
        return self

    def metadata(self, key: str, value: str, *, force: bool = False) -> "PandocCommandBuilder":
        if not self._defined(key, force):
            self._args += ["--metadata", f"{key}={value}"]
        return self

    def flag(self, *flags: str) -> "PandocCommandBuilder":
        self._args += list(flags)
        return self

    def build(self) -> list[str]:
        return list(self._args)


# --------------------------------------------------------------------------- #
#  Contexte de construction et producteurs — patron Strategy                   #
# --------------------------------------------------------------------------- #


@dataclass
class BuildContext:
    """État partagé par les producteurs pendant une conversion."""

    options: ConversionOptions
    prepared: PreparedSource
    workdir: Path
    pandoc: str
    pandoc_version: Optional[tuple[int, ...]]
    platform: Platform
    document_meta: frozenset[str] = frozenset()
    engine: Optional[Engine] = None
    font_ok: Optional[bool] = None
    #: Fichiers déjà produits dans workdir, par format (cache des intermédiaires).
    artifacts: dict[str, Path] = field(default_factory=dict)

    def work_path(self, key: str) -> Path:
        spec = FORMATS[key]
        suffix = spec.extension if key != "epub2" else ".epub2.epub"
        return self.workdir / (self.options.source.stem + suffix)


class Producer(ABC):
    """Produit un format de sortie dans le répertoire de travail."""

    def __init__(self, console: Console, toolbox: Toolbox, runner: ProcessRunner) -> None:
        self._console = console
        self._toolbox = toolbox
        self._runner = runner

    @abstractmethod
    def produce(self, spec: FormatSpec, ctx: BuildContext, target: Path,
                source: Optional[Path]) -> None:
        """Écrit *target* ; *source* est l'intermédiaire éventuel (PDF, EPUB)."""

    def _check_result(self, tool: str, result: ProcessResult, target: Path,
                      hint: Optional[str] = None) -> None:
        if result.returncode != 0:
            raise ConversionError(f"{tool} a échoué (code {result.returncode}).",
                                  hint=hint or result.tail() or None)
        if not target.is_file() or target.stat().st_size == 0:
            raise ConversionError(f"{tool} n'a produit aucun fichier.",
                                  hint=result.tail() or None)


class PandocProducer(Producer):
    """Formats écrits directement par pandoc (pdf, epub, fb2, html...)."""

    _TITLED_WRITERS: Final[frozenset[str]] = frozenset({"epub3", "epub2", "fb2"})

    def produce(self, spec: FormatSpec, ctx: BuildContext, target: Path,
                source: Optional[Path]) -> None:
        opts = ctx.options
        builder = PandocCommandBuilder(ctx.pandoc, ctx.prepared, target,
                                       spec.pandoc_writer, ctx.document_meta)
        explicit = opts.explicit.__contains__

        if spec.key in ("pdf", "tex"):
            self._latex_options(builder, ctx)
        if (opts.toc and "toc" not in ctx.document_meta) or (explicit("toc") and opts.toc):
            builder.flag("--toc", f"--toc-depth={opts.toc_depth}")
        if opts.number_sections:
            builder.flag("--number-sections")
        builder.flag(*self._highlight_flags(ctx))
        if opts.lang:
            builder.metadata("lang", opts.lang, force=True)
        if spec.pandoc_writer in self._TITLED_WRITERS:
            builder.metadata("title", opts.source.stem)
        if spec.key == "html":
            if "title" not in ctx.document_meta:
                builder.metadata("pagetitle", opts.source.stem)
            embed = (ctx.pandoc_version or (0,)) >= PANDOC_EMBED_RESOURCES_SINCE
            builder.flag("--embed-resources" if embed else "--self-contained")
        if spec.pandoc_writer in ("epub3", "epub2") and opts.cover:
            builder.flag(f"--epub-cover-image={opts.cover.resolve()}")
        if opts.strict:
            builder.flag("--fail-if-warnings")
        builder.flag(*opts.extra_args)

        command = builder.build()
        if builder.skipped:
            self._console.debug("Défini par le document, non écrasé : "
                                + ", ".join(sorted(set(builder.skipped))))
        self._console.info(f"pandoc -> {spec.key}")
        result = self._runner.run(command, timeout=opts.timeout, cwd=ctx.prepared.base_dir)
        report_tool_messages(self._console, "pandoc", result.stderr)
        self._check_result("pandoc", result, target, hint=self._failure_hint(result, ctx))

    def _latex_options(self, builder: PandocCommandBuilder, ctx: BuildContext) -> None:
        opts = ctx.options
        explicit = opts.explicit.__contains__
        if ctx.engine is not None:
            builder.flag(f"--pdf-engine={ctx.engine.path}")
        builder.variable("papersize", opts.papersize, force=explicit("papersize"))
        builder.variable("geometry", f"margin={opts.margin}", force=explicit("margin"))
        builder.variable("fontsize", opts.fontsize, force=explicit("fontsize"))
        for key, value in (("colorlinks", "true"), ("linkcolor", "RoyalBlue"),
                           ("urlcolor", "RoyalBlue"), ("toccolor", "black")):
            builder.variable(key, value)
        capable = ctx.engine is None or ctx.engine.supports_system_fonts
        if capable and ctx.font_ok is not False:
            builder.variable("monofont", opts.mono_font)
            builder.variable("monofontoptions", "Scale=0.85")

    @staticmethod
    def _highlight_flags(ctx: BuildContext) -> tuple[str, ...]:
        style = ctx.options.highlight_style
        if (ctx.pandoc_version or (0,)) >= PANDOC_SYNTAX_HIGHLIGHTING_SINCE:
            return (f"--syntax-highlighting={style}",)
        return (f"--highlight-style={style}",)

    @staticmethod
    def _failure_hint(result: ProcessResult, ctx: BuildContext) -> Optional[str]:
        if result.returncode == 0:
            return None
        tail = result.tail()
        babel = {a or b for a, b in _BABEL_LANG_RE.findall(result.stderr)}
        if babel:
            language = sorted(babel)[0]
            return (f"Langue LaTeX « {language} » non installée (métadonnée lang du document "
                    f"ou --lang).\n{babel_language_hint(language, ctx.platform)}\n"
                    "Ou forcez une autre langue : --lang en")
        missing = sorted(set(_MISSING_STY_RE.findall(result.stderr)))
        if missing:
            lines = [f"Fichier(s) LaTeX manquant(s) : {', '.join(missing)}"]
            lines += [latex_package_hint(name, ctx.platform) for name in missing]
            return "\n".join(lines)
        if "Unknown writer" in tail or "Unknown output format" in tail:
            return tail + "\nVotre version de pandoc est sans doute trop ancienne pour ce format."
        return tail or None


class PdfDerivedProducer(Producer):
    """PostScript (pdftops / pdf2ps) et DjVu (pdf2djvu) à partir du PDF."""

    def produce(self, spec: FormatSpec, ctx: BuildContext, target: Path,
                source: Optional[Path]) -> None:
        assert source is not None
        timeout = ctx.options.timeout
        if spec.key == "ps":
            found = self._toolbox.find_any(("pdftops", "pdf2ps"))
            if not found:
                raise DependencyError("Ni pdftops ni pdf2ps n'est disponible.")
            name, path = found
            command = ([path, "-level3", str(source), str(target)] if name == "pdftops"
                       else [path, str(source), str(target)])
        elif spec.key == "djvu":
            path = self._toolbox.find("pdf2djvu")
            if not path:
                raise DependencyError("pdf2djvu est introuvable.")
            name = "pdf2djvu"
            command = [path, f"--dpi={ctx.options.djvu_dpi}", "-o", str(target), str(source)]
        else:  # pragma: no cover - garde de cohérence du registre
            raise ConversionError(f"Format non dérivable du PDF : {spec.key}")
        self._console.info(f"{name} -> {spec.key}")
        result = self._runner.run(command, timeout=timeout, cwd=ctx.workdir)
        report_tool_messages(self._console, name, result.stderr)
        self._check_result(name, result, target)


class CalibreProducer(Producer):
    """MOBI / AZW3 à partir de l'EPUB, via ebook-convert (Calibre)."""

    def produce(self, spec: FormatSpec, ctx: BuildContext, target: Path,
                source: Optional[Path]) -> None:
        assert source is not None
        path = self._toolbox.find("ebook-convert")
        if not path:
            raise DependencyError("ebook-convert (Calibre) est introuvable.")
        self._console.info(f"ebook-convert -> {spec.key}")
        # Calibre est une application Qt : forcer le rendu hors écran évite un
        # échec sur serveur sans affichage (CI, SSH).
        result = self._runner.run([path, str(source), str(target)],
                                  timeout=ctx.options.timeout, cwd=ctx.workdir,
                                  env={"QT_QPA_PLATFORM": "offscreen"})
        self._check_result("ebook-convert", result, target)


# --------------------------------------------------------------------------- #
#  Publication atomique                                                        #
# --------------------------------------------------------------------------- #


def _current_umask() -> int:
    mask = os.umask(0o022)
    os.umask(mask)
    return mask


class Publisher:
    """
    Copie un fichier produit vers sa destination de façon atomique : écriture
    dans un fichier temporaire du répertoire cible, fsync, puis os.replace().
    Un fichier de sortie existant n'est donc jamais laissé tronqué.
    """

    def __init__(self) -> None:
        self._mode = 0o666 & ~_current_umask()

    def publish(self, produced: Path, destination: Path) -> None:
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise InputValidationError(
                f"Impossible de créer le dossier de sortie {destination.parent} : {exc}") from exc
        tmp_name: Optional[str] = None
        try:
            fd, tmp_name = tempfile.mkstemp(dir=destination.parent,
                                            prefix=f".{destination.name}.", suffix=".part")
            with os.fdopen(fd, "wb") as out, produced.open("rb") as src:
                shutil.copyfileobj(src, out, length=1 << 20)
                out.flush()
                os.fsync(out.fileno())
            os.chmod(tmp_name, self._mode)
            os.replace(tmp_name, destination)
            tmp_name = None
        except OSError as exc:
            raise ConversionError(f"Écriture de {destination} impossible : {exc}") from exc
        finally:
            if tmp_name is not None:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass


# --------------------------------------------------------------------------- #
#  Orchestrateur — patron Facade                                               #
# --------------------------------------------------------------------------- #


@dataclass(slots=True)
class FormatResult:
    """Issue de la production d'un format."""

    key: str
    status: str                      # "ok", "échec", "ignoré"
    path: Optional[Path] = None
    size: int = 0
    error: Optional[Md2PdfError] = None


@dataclass(slots=True)
class ConversionReport:
    results: list[FormatResult]

    @property
    def succeeded(self) -> list[FormatResult]:
        return [r for r in self.results if r.status == "ok"]

    @property
    def failed(self) -> list[FormatResult]:
        return [r for r in self.results if r.status != "ok"]


class DocumentConverter:
    """
    Point d'entrée de haut niveau : validation, contrôle des dépendances,
    préparation de la source, production de chaque format (avec réutilisation
    des intermédiaires PDF / EPUB), contrôle et publication atomique.
    """

    def __init__(self, console: Optional[Console] = None, toolbox: Optional[Toolbox] = None,
                 platform: Optional[Platform] = None) -> None:
        self._console = console or Console()
        self._toolbox = toolbox or Toolbox()
        self._platform = platform or Platform.detect()
        self._runner = ProcessRunner(self._console)
        self._producers: Mapping[Backend, Producer] = {
            Backend.PANDOC: PandocProducer(self._console, self._toolbox, self._runner),
            Backend.FROM_PDF: PdfDerivedProducer(self._console, self._toolbox, self._runner),
            Backend.CALIBRE: CalibreProducer(self._console, self._toolbox, self._runner),
        }

    # ---- API publique ----------------------------------------------------- #

    def run(self, opts: ConversionOptions) -> ConversionReport:
        OptionsValidator(self._console).validate(opts)
        self._validate_source(opts.source)
        input_format = self._detect_input_format(opts)
        reader = self._make_reader(input_format, opts)
        pandoc, pandoc_version = self._require_pandoc()
        engine = self._preflight(opts, reader)

        self._console.info(f"Source : {opts.source} ({input_format.label})")
        workdir_cm = self._workdir(opts.keep_temp)
        with workdir_cm as workdir_name:
            workdir = Path(workdir_name)
            prepared = reader.prepare(opts.source.resolve(), workdir)
            ctx = BuildContext(
                options=opts, prepared=prepared, workdir=workdir, pandoc=pandoc,
                pandoc_version=pandoc_version, platform=self._platform, engine=engine,
                document_meta=self._document_metadata(pandoc, prepared),
            )
            if engine is not None or "tex" in opts.outputs:
                ctx.font_ok = self._check_font(ctx)
            report = self._produce_all(ctx)
        return report

    # ---- Validation -------------------------------------------------------- #

    def _validate_source(self, source: Path) -> None:
        if not source.exists():
            raise InputValidationError(f"Fichier introuvable : {source}")
        if not source.is_file():
            raise InputValidationError(f"Ce n'est pas un fichier : {source}")
        if not os.access(source, os.R_OK):
            raise InputValidationError(f"Fichier non lisible : {source}")
        try:
            data = source.read_bytes()
        except OSError as exc:
            raise InputValidationError(f"Lecture impossible de {source} : {exc}") from exc
        if not data.strip():
            raise InputValidationError(f"Fichier vide : {source}")
        if data.startswith((b"\xff\xfe", b"\xfe\xff")):
            raise InputValidationError(
                f"{source.name} est encodé en UTF-16 ; UTF-8 est requis.",
                hint=f"iconv -f UTF-16 -t UTF-8 {shlex.quote(str(source))} -o sortie.md")
        try:
            data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise InputValidationError(
                f"{source.name} n'est pas en UTF-8 (octet invalide à la position {exc.start}).",
                hint=f"Convertissez-le : iconv -f ISO-8859-15 -t UTF-8 "
                     f"{shlex.quote(str(source))} -o converti{source.suffix}") from exc
        if b"\x00" in data[:8192]:
            raise InputValidationError(f"{source.name} semble être un fichier binaire.")

    def _detect_input_format(self, opts: ConversionOptions) -> InputFormat:
        if opts.input_format is not None:
            return opts.input_format
        detected = InputFormat.from_suffix(opts.source.suffix)
        if detected is None:
            self._console.warning(
                f"Extension « {opts.source.suffix or '(aucune)'} » non reconnue : lecture en "
                "Markdown (précisez --from asciidoc si besoin).")
            return InputFormat.MARKDOWN
        return detected

    def _make_reader(self, fmt: InputFormat, opts: ConversionOptions) -> SourceReader:
        if fmt is InputFormat.ASCIIDOC:
            return AsciiDocReader(self._console, self._toolbox, self._runner, opts)
        return PandocNativeReader(fmt.key)

    # ---- Dépendances -------------------------------------------------------- #

    def _require_pandoc(self) -> tuple[str, Optional[tuple[int, ...]]]:
        dep = DEPENDENCIES["pandoc"]
        path = self._toolbox.find("pandoc")
        if not path:
            raise DependencyError("pandoc est introuvable.", hint=dep.install_hint(self._platform))
        version = probe_version(self._runner, path)
        if version is None:
            self._console.warning("Version de pandoc indéterminée.")
        elif version < MIN_PANDOC_VERSION:
            raise DependencyError(
                f"pandoc {format_version(version)} est trop ancien "
                f"(minimum {format_version(MIN_PANDOC_VERSION)}).",
                hint=dep.fallback)
        self._console.debug(f"pandoc {format_version(version)} : {path}")
        return path, version

    def _needed_dependencies(self, opts: ConversionOptions, reader: SourceReader) -> list[str]:
        needed: list[str] = list(reader.requires)
        for key in opts.outputs:
            chain = [key]
            while FORMATS[chain[-1]].derived_from:
                chain.append(FORMATS[chain[-1]].derived_from)  # type: ignore[arg-type]
            for item in chain:
                for dep in FORMATS[item].requires:
                    if dep not in needed:
                        needed.append(dep)
        return needed

    def _preflight(self, opts: ConversionOptions, reader: SourceReader) -> Optional[Engine]:
        """Vérifie TOUTES les dépendances avant de commencer ; résout le moteur."""
        missing: list[Dependency] = []
        engine: Optional[Engine] = None
        for key in self._needed_dependencies(opts, reader):
            dep = DEPENDENCIES[key]
            if key == "latex":
                try:
                    engine = EngineResolver(self._toolbox.find).resolve(opts.engine)
                except EngineNotFoundError as exc:
                    if opts.engine:
                        raise
                    missing.append(dep)
                    self._console.debug(str(exc))
                continue
            if not self._toolbox.find_any(dep.binaries):
                missing.append(dep)
        if missing:
            raise DependencyError(
                "Dépendance(s) manquante(s) : " + ", ".join(
                    f"{d.label} ({d.purpose})" for d in missing),
                hint=self._install_instructions(missing))
        if engine is not None:
            self._console.info(f"Moteur LaTeX : {engine.name}")
            if not engine.supports_system_fonts:
                self._console.warning(
                    f"{engine.name} n'exploite pas les polices système : les schémas ASCII "
                    "et caractères Unicode risquent d'échouer ; préférez lualatex.")
        return engine

    def _install_instructions(self, deps: Sequence[Dependency]) -> str:
        family = self._platform.family
        lines = [f"Système détecté : {self._platform.pretty_name} ({family.label})"]
        packaged = [d.packages[family] for d in deps if family in d.packages]
        if packaged and family.installer:
            if family is OsFamily.RHEL:
                lines.append(_RHEL_NOTE)
            lines.append(f"{family.installer} {' '.join(packaged)}")
        for dep in deps:
            if family not in dep.packages or not family.installer:
                lines.append(f"{dep.label} : {dep.install_hint(self._platform)}")
        lines.append(f"Diagnostic complet : {APP_NAME} --check-deps")
        return "\n".join(lines)

    def _check_font(self, ctx: BuildContext) -> Optional[bool]:
        available = font_available(self._toolbox, self._runner, ctx.options.mono_font)
        if available is False:
            self._console.warning(
                f"Police « {ctx.options.mono_font} » absente : les filets des schémas ASCII "
                f"risquent de manquer. {DEPENDENCIES['font'].install_hint(self._platform)}")
        elif available is None:
            self._console.debug("fc-list indisponible : présence de la police non vérifiée.")
        return available

    # ---- Production ---------------------------------------------------------- #

    @staticmethod
    def _workdir(keep: bool):
        if keep:
            from contextlib import nullcontext
            path = tempfile.mkdtemp(prefix=f"{APP_NAME}-")
            Console().info(f"Fichiers intermédiaires conservés dans : {path}")
            return nullcontext(path)
        return tempfile.TemporaryDirectory(prefix=f"{APP_NAME}-")

    def _document_metadata(self, pandoc: str, prepared: PreparedSource) -> frozenset[str]:
        """Clés de métadonnées définies par le document (non bloquant)."""
        try:
            result = self._runner.run(
                [pandoc, str(prepared.path), "--from", prepared.pandoc_format, "--to", "json"],
                timeout=PROBE_TIMEOUT, cwd=prepared.base_dir)
            if result.returncode != 0:
                raise ConversionError(result.tail())
            meta = json.loads(result.stdout).get("meta", {})
            keys = frozenset(meta) if isinstance(meta, dict) else frozenset()
        except (Md2PdfError, ValueError, AttributeError) as exc:
            if isinstance(exc, ConversionError) and exc.message:
                # Erreur de lecture : pandoc la signalera clairement ensuite.
                self._console.debug(f"Analyse des métadonnées impossible : {exc.message}")
            return frozenset()
        if keys:
            self._console.debug("Métadonnées du document : " + ", ".join(sorted(keys)))
        return keys

    def _produce_all(self, ctx: BuildContext) -> ConversionReport:
        publisher = Publisher()
        failures: dict[str, Md2PdfError] = {}
        results: list[FormatResult] = []
        for key, destination in ctx.options.outputs.items():
            try:
                produced = self._build(key, ctx, failures)
                spec = FORMATS[key]
                if not spec.check(produced):
                    raise ConversionError(
                        f"Le fichier {key} produit est invalide (signature inattendue).")
                publisher.publish(produced, destination)
                size = destination.stat().st_size
                self._console.success(f"{key:<5} -> {destination} ({_human_size(size)})")
                results.append(FormatResult(key, "ok", destination, size))
            except (KeyboardInterrupt, TerminationRequested):
                raise
            except Md2PdfError as err:
                failures.setdefault(key, err)
                if ctx.options.fail_fast or len(ctx.options.outputs) == 1:
                    raise
                self._console.error(f"{key} : {err.message}", hint=err.hint)
                results.append(FormatResult(key, "échec", destination, error=err))
        return ConversionReport(results)

    def _build(self, key: str, ctx: BuildContext, failures: dict[str, Md2PdfError]) -> Path:
        """Produit *key* dans workdir (récursif sur les intermédiaires, mis en cache)."""
        if key in ctx.artifacts:
            return ctx.artifacts[key]
        if key in failures:
            raise ConversionError(f"Intermédiaire {key} en échec : {failures[key].message}")
        spec = FORMATS[key]
        source: Optional[Path] = None
        if spec.derived_from:
            source = self._build(spec.derived_from, ctx, failures)
        target = ctx.work_path(key)
        try:
            self._producers[spec.backend].produce(spec, ctx, target, source)
        except Md2PdfError as err:
            failures[key] = err
            raise
        ctx.artifacts[key] = target
        return target


def _human_size(size: int) -> str:
    value = float(size)
    for unit in ("o", "Ko", "Mo", "Go"):
        if value < 1024 or unit == "Go":
            return f"{value:.0f} {unit}" if unit == "o" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} o"  # pragma: no cover


# --------------------------------------------------------------------------- #
#  Diagnostic des dépendances (--check-deps)                                   #
# --------------------------------------------------------------------------- #


class Doctor:
    """Affiche l'état de toutes les dépendances et comment les installer."""

    def __init__(self, console: Console, toolbox: Optional[Toolbox] = None,
                 platform: Optional[Platform] = None) -> None:
        self._console = console
        self._toolbox = toolbox or Toolbox()
        self._platform = platform or Platform.detect()
        self._runner = ProcessRunner(console)

    def run(self) -> int:
        c = self._console
        ok_mark = c.paint("✔", Ansi.GREEN, stream=sys.stdout)
        ko_mark = c.paint("✘", Ansi.RED, stream=sys.stdout)
        opt_mark = c.paint("•", Ansi.YELLOW, stream=sys.stdout)
        family = self._platform.family
        c.plain(c.paint(f"{APP_NAME} {APP_VERSION} — diagnostic des dépendances",
                        Ansi.BOLD, stream=sys.stdout))
        c.plain(f"Système : {self._platform.pretty_name}  [{family.label}]")
        c.plain(f"Python  : {sys.version.split()[0]}  {ok_mark}")
        c.plain("")

        missing: list[Dependency] = []
        required_missing = False
        for dep in DEPENDENCIES.values():
            present, detail = self._status(dep)
            if present:
                mark = ok_mark
            else:
                mark = opt_mark if dep.optional else ko_mark
                missing.append(dep)
                required_missing |= dep.key == "pandoc"
            c.plain(f" {mark} {dep.label:<26} {detail:<34} {dep.purpose}")

        if missing:
            c.plain("")
            c.plain(c.paint("Pour installer les éléments manquants :", Ansi.BOLD, stream=sys.stdout))
            if family is OsFamily.RHEL:
                c.plain(_RHEL_NOTE)
            packaged = [d.packages[family] for d in missing if family in d.packages]
            if packaged and family.installer:
                c.plain(f"  {family.installer} {' '.join(packaged)}")
            for dep in missing:
                if family not in dep.packages or not family.installer:
                    c.plain(f"  {dep.label} : {dep.install_hint(self._platform)}")
        else:
            c.plain("")
            c.plain("Toutes les dépendances sont présentes.")
        return ExitCode.DEPENDENCY_ERROR.value if required_missing else ExitCode.SUCCESS.value

    def _status(self, dep: Dependency) -> tuple[bool, str]:
        if dep.key == "font":
            state = font_available(self._toolbox, self._runner, MONO_FONT)
            return (state is True, {True: "présente", False: "absente",
                                    None: "non vérifiable (fc-list)"}[state])
        if dep.key == "latex":
            found = [n for n in ENGINE_PREFERENCE if self._toolbox.find(n)]
            return (bool(found), ", ".join(found) if found else "aucun")
        found = self._toolbox.find_any(dep.binaries)
        if not found:
            return False, "absent"
        name, path = found
        version = probe_version(self._runner, path)
        detail = f"{name} {format_version(version)}"
        if dep.key == "pandoc" and version and version < MIN_PANDOC_VERSION:
            return False, detail + " (trop ancien)"
        return True, detail


def list_formats(console: Console) -> int:
    console.plain("Formats de sortie (--to) :")
    for key, spec in FORMATS.items():
        via = {Backend.PANDOC: "pandoc", Backend.FROM_PDF: f"PDF -> {', '.join(DEPENDENCIES[spec.requires[0]].binaries) if spec.requires else ''}",
               Backend.CALIBRE: "EPUB -> ebook-convert"}[spec.backend]
        console.plain(f"  {key:<6} {spec.extension:<6} {spec.label:<28} via {via}")
    console.plain("Groupes :")
    for name, keys in FORMAT_GROUPS.items():
        console.plain(f"  {name:<6} {', '.join(keys)}")
    console.plain("Alias : " + ", ".join(f"{a}={k}" for a, k in FORMAT_ALIASES.items()))
    console.plain("Formats d'entrée (--from) :")
    for fmt in InputFormat:
        console.plain(f"  {fmt.key:<11} {fmt.label:<30} {' '.join(fmt.suffixes)}")
    return ExitCode.SUCCESS.value


# --------------------------------------------------------------------------- #
#  Interface en ligne de commande                                              #
# --------------------------------------------------------------------------- #


_EPILOG = f"""\
exemples :
  {APP_NAME} rapport.md                         -> rapport.pdf
  {APP_NAME} guide.adoc                         -> guide.pdf (via Asciidoctor)
  {APP_NAME} rapport.md final.pdf --engine xelatex
  {APP_NAME} livre.md --to pdf,epub,mobi --outdir build/
  {APP_NAME} livre.adoc --to ebooks --cover couv.jpg --lang fr
  {APP_NAME} doc.md --to all --outdir dist/ --keep-going
  {APP_NAME} doc.md --xarg=--shift-heading-level-by=-1
  {APP_NAME} --check-deps

codes de sortie : 0 succès · 1 entrée invalide · 2 dépendance manquante ·
3 conversion échouée · 4 échec partiel · 70 erreur interne · 130 Ctrl-C ·
143 SIGTERM

{APP_NAME} {APP_VERSION} — {AUTHOR} — licence MIT
"""


class Cli:
    """Analyse les arguments et pilote l'orchestrateur."""

    def __init__(self) -> None:
        self._console = Console()
        self._parser = self._build_parser()

    @staticmethod
    def _build_parser() -> argparse.ArgumentParser:
        p = argparse.ArgumentParser(
            prog=APP_NAME,
            description="Convertit un document Markdown ou AsciiDoc en PDF, PostScript, "
                        "DjVu, EPUB, FB2, MOBI, AZW3, HTML, DOCX, ODT, RTF ou LaTeX.",
            epilog=_EPILOG,
            formatter_class=argparse.RawDescriptionHelpFormatter,
            add_help=False,
        )
        p._positionals.title = "arguments"
        p._optionals.title = "options générales"
        p.add_argument("-h", "--help", action="help", help="afficher cette aide et quitter")
        p.add_argument("input", nargs="?", help="document source (.md, .adoc, ...)")
        p.add_argument("output", nargs="?", default=None,
                       help="fichier de sortie (un seul format) ou répertoire (plusieurs "
                            "formats) ; défaut : à côté de la source")

        g = p.add_argument_group("formats")
        g.add_argument("-t", "--to", action="append", metavar="FORMAT",
                       help="format(s) de sortie, répétable ou séparés par des virgules "
                            "(défaut : déduit de l'extension de sortie, sinon pdf)")
        g.add_argument("-f", "--from", dest="from_format", default="auto",
                       choices=["auto"] + [f.key for f in InputFormat],
                       help="format d'entrée (défaut : auto, d'après l'extension)")
        g.add_argument("-o", "--output", dest="output_opt", default=None, metavar="SORTIE",
                       help="équivalent de l'argument positionnel « output »")
        g.add_argument("-d", "--outdir", type=Path, default=None,
                       help="répertoire de sortie (défaut : celui de la source)")
        g.add_argument("--list-formats", action="store_true",
                       help="lister les formats d'entrée et de sortie puis quitter")

        g = p.add_argument_group("mise en page (PDF / PS / DjVu / LaTeX)")
        g.add_argument("--engine", choices=ENGINE_PREFERENCE, default=None,
                       help="moteur LaTeX (défaut : le premier disponible parmi "
                            + ", ".join(ENGINE_PREFERENCE) + ")")
        g.add_argument("--margin", default=None, help=f"marges (défaut : {DEFAULTS['margin']})")
        g.add_argument("--papersize", default=None,
                       help=f"format de papier (défaut : {DEFAULTS['papersize']})")
        g.add_argument("--fontsize", default=None,
                       help=f"taille de police : 10pt, 11pt, 12pt (défaut : {DEFAULTS['fontsize']})")
        g.add_argument("--djvu-dpi", type=int, default=DEFAULTS["djvu_dpi"],
                       help=f"résolution du DjVu (défaut : {DEFAULTS['djvu_dpi']})")

        g = p.add_argument_group("contenu")
        toc = g.add_mutually_exclusive_group()
        toc.add_argument("--toc", dest="toc", action="store_true", default=None,
                         help="forcer la table des matières (défaut : oui)")
        toc.add_argument("--no-toc", dest="toc", action="store_false", default=None,
                         help="sans table des matières")
        g.add_argument("--toc-depth", type=int, default=None,
                       help=f"profondeur de la table des matières, 1-6 (défaut : {DEFAULTS['toc_depth']})")
        g.add_argument("-N", "--number-sections", action="store_true", help="numéroter les sections")
        g.add_argument("--highlight-style", choices=HIGHLIGHT_STYLES, default=None,
                       help=f"coloration syntaxique (défaut : {DEFAULTS['highlight_style']})")
        g.add_argument("--lang", default=None, help="langue du document (ex. fr, en-US)")
        g.add_argument("--cover", type=Path, default=None,
                       help="image de couverture des livres numériques (jpg, png, gif, svg)")

        g = p.add_argument_group("AsciiDoc")
        g.add_argument("-a", "--adoc-attr", action="append", default=None, metavar="NOM[=VAL]",
                       help="attribut AsciiDoc transmis à Asciidoctor (répétable)")
        g.add_argument("--adoc-safe-mode", choices=ADOC_SAFE_MODES, default=DEFAULTS["adoc_safe_mode"],
                       help="niveau de sécurité Asciidoctor (défaut : safe ; « unsafe » autorise "
                            "les inclusions hors du dossier du document)")

        g = p.add_argument_group("exécution")
        g.add_argument("--strict", action="store_true",
                       help="traiter les avertissements pandoc/Asciidoctor comme des erreurs")
        run = g.add_mutually_exclusive_group()
        run.add_argument("--fail-fast", action="store_true",
                         help="s'arrêter au premier format en échec")
        run.add_argument("--keep-going", action="store_true",
                         help="continuer les autres formats en cas d'échec (défaut)")
        g.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT,
                       help=f"délai maximal par outil externe, en secondes (défaut : {DEFAULT_TIMEOUT})")
        g.add_argument("--keep-temp", action="store_true",
                       help="conserver les fichiers intermédiaires (débogage)")
        g.add_argument("--xarg", dest="passthrough", action="append", default=None, metavar="ARG",
                       help="argument passé tel quel à pandoc (répétable ; écrire --xarg=--opt)")
        g.add_argument("--check-deps", action="store_true",
                       help="diagnostiquer les dépendances système puis quitter")

        g = p.add_argument_group("affichage")
        verbosity = g.add_mutually_exclusive_group()
        verbosity.add_argument("-v", "--verbose", action="store_true", help="mode bavard")
        verbosity.add_argument("-q", "--quiet", action="store_true", help="mode silencieux")
        g.add_argument("--no-color", action="store_true", help="désactiver la colorisation")
        g.add_argument("--version", action="version", version=f"{APP_NAME} {APP_VERSION}",
                       help="afficher la version et quitter")
        return p

    # ---- Traduction des arguments en options -------------------------------- #

    def _resolve_outputs(self, ns: argparse.Namespace, source: Path) -> dict[str, Path]:
        formats = parse_format_list(ns.to)
        if ns.output and ns.output_opt:
            raise InputValidationError("Sortie indiquée deux fois (argument et -o).")
        raw_output = ns.output or ns.output_opt
        output = Path(raw_output).expanduser() if raw_output else None
        outdir = ns.outdir.expanduser() if ns.outdir else None

        if not formats:
            inferred = format_from_extension(output) if output and not output.is_dir() else None
            if output and not output.is_dir() and inferred is None:
                self._console.warning(
                    f"Extension de « {output.name} » non reconnue : format pdf retenu "
                    "(précisez --to).")
            formats = [inferred or "pdf"]

        if len(formats) == 1:
            key = formats[0]
            name = source.stem + (FORMATS[key].extension)
            if output is not None:
                if outdir is not None:
                    raise InputValidationError("Indiquez soit un fichier de sortie, soit --outdir.")
                path = output / name if output.is_dir() else output
            else:
                path = (outdir or source.parent) / name
            return {key: path}

        if output is not None and outdir is not None:
            raise InputValidationError("Indiquez soit un répertoire de sortie, soit --outdir.")
        directory = output or outdir or source.parent
        if directory.exists() and not directory.is_dir():
            raise InputValidationError(
                f"Avec plusieurs formats, la sortie doit être un répertoire : {directory}")
        outputs: dict[str, Path] = {}
        for key in formats:
            suffix = FORMATS[key].extension
            if key == "epub2" and "epub" in formats:
                suffix = ".epub2.epub"
            outputs[key] = directory / (source.stem + suffix)
        return outputs

    def _to_options(self, ns: argparse.Namespace) -> ConversionOptions:
        source = Path(ns.input).expanduser()
        explicit = {name for name in ("margin", "papersize", "fontsize", "toc", "toc_depth",
                                      "highlight_style") if getattr(ns, name) is not None}

        def pick(name: str):
            value = getattr(ns, name)
            return DEFAULTS[name] if value is None else value

        return ConversionOptions(
            source=source,
            outputs=self._resolve_outputs(ns, source),
            input_format=None if ns.from_format == "auto" else InputFormat.from_key(ns.from_format),
            engine=ns.engine,
            toc=bool(pick("toc")),
            toc_depth=int(pick("toc_depth")),
            number_sections=ns.number_sections,
            margin=str(pick("margin")),
            papersize=str(pick("papersize")),
            fontsize=str(pick("fontsize")),
            highlight_style=str(pick("highlight_style")),
            lang=ns.lang,
            cover=ns.cover.expanduser() if ns.cover else None,
            djvu_dpi=ns.djvu_dpi,
            adoc_attributes=tuple(ns.adoc_attr or ()),
            adoc_safe_mode=ns.adoc_safe_mode,
            strict=ns.strict,
            fail_fast=ns.fail_fast,
            timeout=ns.timeout,
            keep_temp=ns.keep_temp,
            extra_args=tuple(ns.passthrough or ()),
            explicit=frozenset(explicit),
        )

    # ---- Exécution ----------------------------------------------------------- #

    def execute(self, argv: Optional[Sequence[str]] = None) -> int:
        ns = self._parser.parse_args(argv)
        self._console.configure(verbose=ns.verbose, quiet=ns.quiet,
                                color=False if ns.no_color else None)
        try:
            if ns.check_deps:
                return Doctor(self._console).run()
            if ns.list_formats:
                return list_formats(self._console)
            if not ns.input:
                self._parser.error("le document source est obligatoire")
            options = self._to_options(ns)
            report = DocumentConverter(self._console).run(options)
            return self._summarize(report)
        except Md2PdfError as err:
            self._console.error(err.message, hint=err.hint)
            return err.exit_code.value
        except KeyboardInterrupt:
            self._console.error("Interrompu par l'utilisateur.")
            return ExitCode.INTERRUPTED.value
        except TerminationRequested as term:
            self._console.error(f"Arrêt demandé (signal {term.signum}).")
            return ExitCode.TERMINATED.value
        except Exception as exc:  # noqa: BLE001 - dernier rempart, jamais de trace brute
            self._console.error(
                f"Erreur interne inattendue : {type(exc).__name__}: {exc}",
                hint=None if self._console.verbose else "Relancez avec --verbose pour la trace complète.")
            if self._console.verbose:
                traceback.print_exc()
            return ExitCode.INTERNAL_ERROR.value

    def _summarize(self, report: ConversionReport) -> int:
        failed, succeeded = report.failed, report.succeeded
        if not failed:
            return ExitCode.SUCCESS.value
        self._console.warning(
            f"{len(succeeded)} format(s) produit(s), {len(failed)} en échec : "
            + ", ".join(r.key for r in failed))
        return (ExitCode.PARTIAL_FAILURE if succeeded else ExitCode.CONVERSION_ERROR).value


def _install_signal_handlers() -> None:
    """SIGTERM / SIGHUP -> exception, pour nettoyer (processus fils, temporaires)."""

    def handler(signum: int, _frame) -> None:
        raise TerminationRequested(signum)

    for name in ("SIGTERM", "SIGHUP"):
        sig = getattr(signal, name, None)
        if sig is not None:
            try:
                signal.signal(sig, handler)
            except (ValueError, OSError):  # hors thread principal
                pass


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Point d'entrée du programme."""
    _install_signal_handlers()
    return Cli().execute(argv)


if __name__ == "__main__":
    sys.exit(main())
