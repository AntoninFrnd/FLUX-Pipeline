# features — the business features of the FLUX backend.
#
# Some features are now doors over a brick that left for bricks/ (flux_dispatcher...). Importing core
# first puts the src folder of those bricks on sys.path (core/__init__.py), whatever a caller imports first.
import core  # noqa: F401
