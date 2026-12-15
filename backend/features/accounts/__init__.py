# features/accounts - artist accounts. The engine is the flux_accounts brick (bricks/flux_accounts); api.py is the
# door that plugs FLUX into it. Per-project roles (lead, supervisor entry) live in features/roles, which depends on
# this package. A safeguard between artists who trust each other, never a security boundary: anyone with write access
# to the shared FLUX folder can edit these files.
