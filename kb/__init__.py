"""Local RAG knowledge base for the Graphwar assistant repository.

The package is deliberately dependency-free: it only uses the Python standard
library, and the index is a SQLite file under ``.kb/`` at the repository root.

Typical use, from the repository root::

    py -3 -m kb update          # build or refresh the index
    py -3 -m kb search "世界 x 语义" --top-k 5
    py -3 -m kb check           # validate the maintenance contract
    py -3 -m kb serve           # MCP stdio server for agent clients
"""

from __future__ import annotations

# Version of the on-disk index layout.  Bump when the SQLite schema changes so
# that ``kb update`` rebuilds instead of reading an incompatible index.
SCHEMA_VERSION = 1

# Version of the chunking rules.  Bump when chunk boundaries change so that a
# plain ``kb update`` rebuilds every file instead of keeping stale chunks.
CHUNKER_VERSION = 1

# Version of tokenisation / field weighting / posting construction.  Bump when
# changing how tokens are produced or weighted; it is part of ``settings_sig``
# so an ordinary ``kb update`` rebuilds the index instead of reusing postings
# produced by the old code.
TOKENIZER_VERSION = 1

__version__ = "1.0.0"


class KbError(RuntimeError):
    """A user-facing knowledge-base error (bad config, missing index, ...)."""
