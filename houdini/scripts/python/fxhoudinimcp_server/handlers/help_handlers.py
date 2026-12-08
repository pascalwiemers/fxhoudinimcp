"""Documentation handlers for FXHoudini-MCP.

Full-text search and page retrieval over the documentation that Houdini
itself ships in $HFS/houdini/help (nodes, VEX, expressions, HOM,
Solaris, TOPs, character, general reference). Because everything is
read from the RUNNING Houdini's install, the docs are always
version-exact and need no network — and on builds that ship without
local help, the tools degrade into a clear error instead of guessing.
"""

from __future__ import annotations

# Built-in
import os
import re
import threading
import zipfile
from collections import OrderedDict
from difflib import get_close_matches
from typing import Any

# Third-party
import hou

# Internal
from fxhoudinimcp_server.dispatcher import register_handler

###### Corpus access

# Scopes are discovered from the install, not listed here. Houdini 22.0 ships 47
# help archives and a hardcoded nine served only 27.6 of 34.3 MB of text. What it
# left out was exactly the workflow documentation this server tells the assistant
# to read before improvising: pyro/, fluid/, vellum/, destruction/, model/,
# assets/, copy/ and the rest. Reading the directory also means a corpus SideFX
# adds in a later release is served without a code change.
#
# One entry per archive, so scope names are the archive stems: "pyro", "vellum".
#
# Not every corpus is zipped. Copernicus, MPM, heightfields and the machine
# learning docs ship as plain directories, so a zip-only loader could not reach
# COPs or MPM documentation at all, at any scope. Both layouts are read here.

# Directories under the help root that are not documentation. Serving them is
# not harmful but it is noise: the licence texts alone are 250 pages that match
# ordinary English words and would outrank real pages for common queries.
_NON_DOC_DIRS = frozenset({"files", "images", "videos", "licenses", "licensing"})

# scope -> {entry_path_without_ext: (original_text, lowercase_text)}
# Bounded LRU so scanning 47 help archives doesn't permanently pin ~100 MB in RAM.
_MAX_CACHED_SCOPES = 16
_CACHE: OrderedDict[str, dict[str, tuple[str, str]]] = OrderedDict()
_CACHE_LOCK = threading.Lock()


def _help_dir() -> str:
    """Help root of the running Houdini (separate function for tests).

    Reads ``os.environ["HFS"]`` first so help queries can run off Houdini's
    main UI thread without touching HOM.
    """
    hfs = os.environ.get("HFS")
    if not hfs:
        # hou.text.expandString, not hou.expandString: the latter is deprecated and
        # emits a DeprecationWarning on every call. Present since well before 20.5.
        hfs = hou.text.expandString("$HFS")
    return os.path.join(hfs, "houdini", "help")


def _available_scopes() -> list[str]:
    """Every documentation corpus the install ships, zipped or loose."""
    root = _help_dir()
    if not os.path.isdir(root):
        return []
    scopes = set()
    for name in os.listdir(root):
        path = os.path.join(root, name)
        if name.endswith(".zip") and os.path.isfile(path):
            scopes.add(name[:-4])
        # Only count a directory if it actually holds pages; several hold images
        # only, and an empty scope in the error message is just noise.
        elif (
            os.path.isdir(path)
            and name not in _NON_DOC_DIRS
            and any(file.endswith(".txt") for _, _, files in os.walk(path) for file in files)
        ):
            scopes.add(name)
    return sorted(scopes)


def _require_help() -> list[str]:
    scopes = _available_scopes()
    if not scopes:
        raise hou.OperationFailed(
            "This Houdini build ships no local help "
            f"({_help_dir()} contains no help archives). Use "
            "get_node_card for live node introspection, or consult "
            "https://www.sidefx.com/docs/houdini/ directly."
        )
    return scopes


def _read_zip(zip_path: str) -> dict[str, tuple[str, str]]:
    pages: dict[str, tuple[str, str]] = {}
    with zipfile.ZipFile(zip_path) as archive:
        for name in archive.namelist():
            if not name.endswith(".txt"):
                continue
            text = archive.read(name).decode("utf-8", "replace")
            pages[name[:-4]] = (text, text.lower())
    return pages


def _read_dir(root: str) -> dict[str, tuple[str, str]]:
    """Same shape as _read_zip, for corpora that ship unzipped."""
    pages: dict[str, tuple[str, str]] = {}
    for dirpath, _, files in os.walk(root):
        for name in files:
            if not name.endswith(".txt"):
                continue
            full = os.path.join(dirpath, name)
            # Keys must match the zip convention: forward slashes, relative to
            # the corpus root, no extension. Otherwise a path from search_help
            # would not round-trip through get_help_page on Windows.
            entry = os.path.relpath(full, root).replace(os.sep, "/")[:-4]
            try:
                with open(full, "rb") as handle:
                    text = handle.read().decode("utf-8", "replace")
            except OSError:
                continue
            pages[entry] = (text, text.lower())
    return pages


def _load_scope(scope: str) -> dict[str, tuple[str, str]]:
    with _CACHE_LOCK:
        if scope in _CACHE:
            _CACHE.move_to_end(scope)
            return _CACHE[scope]
    root = _help_dir()
    zip_path = os.path.join(root, f"{scope}.zip")
    dir_path = os.path.join(root, scope)
    if os.path.isfile(zip_path):
        pages = _read_zip(zip_path)
    elif os.path.isdir(dir_path):
        pages = _read_dir(dir_path)
    else:
        pages = {}
    with _CACHE_LOCK:
        _CACHE[scope] = pages
        _CACHE.move_to_end(scope)
        while len(_CACHE) > _MAX_CACHED_SCOPES:
            _CACHE.popitem(last=False)
    return pages


def _version_tuple(name: str) -> tuple[int, ...]:
    """Parse version suffix in 'sop/copytopoints--2.0' -> (2, 0)."""
    _, _, tail = name.partition("--")
    nums = re.findall(r"\d+", tail)
    return tuple(int(n) for n in nums) if nums else (0,)


def _title_of(text: str) -> str:
    # A node page opens with #type/#context/#internal/#icon/#since lines, so
    # its "= Pyro Solver =" is the seventh line: the first five came back "".
    for line in text.splitlines()[:20]:
        stripped = line.strip()
        if stripped.startswith("=") and stripped.endswith("=") and not stripped.startswith("=="):
            return stripped.strip("= ").strip()
    return ""


_PAGE_CAP = 20_000


def _sections_of(text: str) -> list[dict]:
    """Each "== Section ==" (level 1) and "~~ Subsection ~~" (level 2) with its offset.

    On a node page these are the parameter tabs and their folders: Wind and
    Buoyancy of the Pyro Solver are level 2, inside "== Shape ==".
    """
    sections = []
    offset = 0
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        for mark, level in (("==", 1), ("~~", 2)):
            if stripped.startswith(mark) and not stripped.startswith(mark + mark[0]):
                # "== Sourcing == (sourcing)" carries an anchor after the heading.
                title = stripped[2:].split(mark)[0].strip()
                if title:
                    sections.append({"title": title, "level": level, "offset": offset})
        offset += len(line)
    return sections


def _excerpt(text: str, lower: str, token: str, width: int = 220) -> str:
    index = lower.find(token)
    if index < 0:
        index = 0
    start = max(0, index - width // 3)
    snippet = text[start : start + width].replace("\n", " ").strip()
    return ("..." if start else "") + snippet


###### help.search_help


def search_help(
    query: str,
    scope: str = None,
    limit: int = 10,
    **_: Any,
) -> dict:
    """Full-text search over the running Houdini's shipped documentation.

    All query words must appear in a page; pages are ranked by hit
    count with strong boosts for filename and title matches.

    Args:
        query: Search words (e.g. "pyro shaping", "pcfind", "ramp parameter").
        scope: Restrict to one corpus — nodes, vex, expressions, hom,
            solaris, tops, character, ref, shelf. Default: all.
        limit: Max results.
    """
    _require_help()
    available = _available_scopes()
    tokens = [t for t in query.lower().split() if t]
    if not tokens:
        raise ValueError("query must contain at least one word")
    if scope is not None and scope not in available:
        raise ValueError(f"Unknown scope '{scope}'. Available: {available}")
    scopes = [scope] if scope else available

    hits: list[tuple[float, dict]] = []
    for scope_name in scopes:
        if scope_name not in available:
            continue
        for entry, (text, lower) in _load_scope(scope_name).items():
            counts = [lower.count(token) for token in tokens]
            if not all(counts):
                continue
            entry_lower = entry.lower()
            title = _title_of(text)
            title_lower = title.lower()
            score = float(sum(counts))
            score += 50.0 * sum(token in entry_lower for token in tokens)
            score += 20.0 * sum(token in title_lower for token in tokens)
            hits.append(
                (
                    score,
                    {
                        "path": f"{scope_name}/{entry}",
                        "title": title,
                        "score": round(score, 1),
                        "excerpt": _excerpt(text, lower, tokens[0]),
                    },
                )
            )

    hits.sort(key=lambda item: -item[0])
    return {
        "query": query,
        "scopes_searched": scopes,
        "total_matches": len(hits),
        "results": [hit for _, hit in hits[:limit]],
    }


register_handler("help.search_help", search_help)


###### help.get_help_page


def get_help_page(path: str, offset: int = 0, section: str | None = None, **_: Any) -> dict:
    """Fetch one documentation page by path (as returned by search_help).

    A page is served 20,000 characters at a time. nodes/sop/pyrosolver is
    50,925: it stopped in Fields, and Shape, Wind and Buoyancy could not be
    read at all. A longer page now names its `sections` with their
    offsets and `next_offset`; *offset* or *section* reads on from there.

    Args:
        path: "scope/entry", e.g. "nodes/sop/scatter", "vex/functions/noise",
            "expressions/ch". The .txt extension is optional.
        offset: Character offset to start from, e.g. a `next_offset`.
        section: A section title (or the start of one, any case) to start at;
            overrides *offset*.
    """
    _require_help()
    available = _available_scopes()
    normalized = path.strip().strip("/")
    if normalized.endswith(".txt"):
        normalized = normalized[:-4]
    scope, _, entry = normalized.partition("/")
    if scope not in available:
        # Common LLM shortcut: "sop/scatter" or "lop/karmarendersettings" -> "nodes/..."
        if "nodes" in available and scope in (
            "sop",
            "lop",
            "dop",
            "obj",
            "vop",
            "cop",
            "cop2",
            "top",
            "out",
            "chop",
            "shop",
        ):
            scope = "nodes"
            entry = normalized
        else:
            raise ValueError(
                f"Unknown scope '{scope}'. Paths look like 'nodes/sop/scatter', "
                f"'vex/functions/noise' or 'pyro/lookdev'. Available scopes: "
                f"{available}"
            )
    pages = _load_scope(scope)
    if entry not in pages:
        lowered = {name.lower(): name for name in pages}
        actual = lowered.get(entry.lower())
        if actual is None:
            # Resolve versioned Houdini node doc pages like sop/copytopoints -> sop/copytopoints--2.0
            prefix = entry.lower() + "--"
            versioned = [orig for low, orig in lowered.items() if low.startswith(prefix)]
            if versioned:
                actual = max(versioned, key=_version_tuple)
        if actual is None:
            close = get_close_matches(entry, sorted(pages), n=5, cutoff=0.4)
            raise ValueError(f"No page '{entry}' in {scope}. Close matches: {close}")
        entry = actual

    text = pages[entry][0]
    sections = _sections_of(text)
    if section is not None:
        wanted = str(section).strip().lower()
        found = [s for s in sections if s["title"].lower() == wanted] or [
            s for s in sections if s["title"].lower().startswith(wanted)
        ]
        if not found:
            raise ValueError(
                f"No section {section!r} in {scope}/{entry}. Its sections: {[s['title'] for s in sections]}"
            )
        offset = found[0]["offset"]
    offset = int(offset or 0)
    if offset < 0 or (offset and offset >= len(text)):
        raise ValueError(f"offset {offset} is outside {scope}/{entry} (length {len(text)}).")
    end = offset + _PAGE_CAP
    if end < len(text):
        # Cut at a line end, so the next read starts on a whole line.
        cut = text.rfind("\n", offset, end)
        end = cut + 1 if cut > offset else end
    reply = {
        "path": f"{scope}/{entry}",
        "title": _title_of(text),
        "length": len(text),
        "truncated": end < len(text),
        "text": text[offset:end],
    }
    if offset:
        reply["offset"] = offset
    if end < len(text):
        reply["next_offset"] = end
    if len(text) > _PAGE_CAP:
        reply["sections"] = sections
    return reply


register_handler("help.get_help_page", get_help_page)
