# flux_publisher

Publishes a work file into the pipe's versioned layout (ADR 0017, 0097): resolves its publish folder from its FLUX
name, has the store write the immutable `vNNN` and derive LIVE, adds the publish note, tells the journal and runs
the after-publish hooks. Also previews where a publish will land, reads the notes of a published file, and conforms
textures to mipped, tiled `.tx` with OpenImageIO. Imports only `flux_runtime` and `flux_naming` from FLUX
(import-linter contract `flux-publisher-imports-only-runtime-and-naming`).

| Layer | Holds |
| --- | --- |
| `core/ports.py` | `PublishStore` (the layout and its notes), `PublishJournal`, `AfterPublish` |
| `core/publish_names.py` | the logical publish name, compound extensions, which version a published name is |
| `core/textures.py` | conformable extensions, color / data role, UDIM patterns, `ConformResult`, `ConformSummary` |
| `infrastructure/texture_tx.py` | `conform_set`, `conform_one`, `expand_inputs`: OpenImageIO make_texture, hash skip, process pool |
| `services/publisher.py` | `Publisher`: `publish_file`, `copy_publish`, `finalize_publish` |
| `services/destination.py` | `DestinationPreview`: the Destination card, read-only |
| `services/notes.py` | `PublishNotes`: `publish_notes`, `file_log` |
| `ui/cli.py` | `flux-publisher conform INPUT...` (no publish store needed) |

The FLUX backend (`backend/features/publisher/api.py`) plugs in `core.publish_store` (resolve, layout, LIVE
pointers, modif_logs.json), the activity journal (`log_publish`) and the USD hooks (`after_usd_publish`). The store
stays in FLUX: its LIVE pointers are USD layers, part of the USD block rewritten later. OpenImageIO is optional:
without it only the conform fails, with an ImportError.
