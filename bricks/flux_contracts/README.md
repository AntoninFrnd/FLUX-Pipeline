# flux-contracts

Interfaces that FLUX bricks depend on. A brick imports these contracts, never another brick;
a provider (FLUX native, Kitsu, ...) implements them on a backend.

* `Profile`: stable keys (`step:anim`, `type:char`) to label, plural, icon, color.
* `Entities`: projects, typed and nested entities (asset, sequence, shot), their tasks.
* `Locations`: entity reference + traits + version (`live`, `vNNN`) to a path, list of versions.

Pure stdlib, Python 3.11 or later, no I/O. Not frozen: a contract is frozen only once two real
providers implement it.

Tests (from this folder): `python -m unittest discover -s tests -t tests`.
