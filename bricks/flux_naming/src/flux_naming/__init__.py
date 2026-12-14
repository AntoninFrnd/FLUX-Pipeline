"""flux_naming — the FLUX file and token convention as a pure lib (ADR 0097).

Stdlib only: imports nothing from FLUX, enforced by the import-linter contract `flux-naming-is-pure`
(backend/.importlinter). Python 3.10 syntax at most: DCC-side scripts import it inside Maya 2024.
Import the module you need:

- constants: naming / token defaults (re-exported by FLUX's core.constants)
- naming:    token formatting, file name building / parsing / validation
- tokens:    tokens.json document shape (value lists, defaults, lookups), no I/O
- layout:    project folder template, pure path building

Reading and writing tokens.json belongs to the host (FLUX: core.tokens_store).
"""
