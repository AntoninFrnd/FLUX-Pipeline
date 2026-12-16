"""The .tx conform: texture roles, UDIM expansion, colorspace choice, real tiny conforms and the skip key.

Pixel work uses OpenImageIO on small synthetic images, so conversion, mips, tiles and the skip are real.
"""

from __future__ import annotations

import importlib.util
import os
import tempfile
import unittest
from pathlib import Path

from flux_publisher.core.textures import classify_role, is_texture_source
from flux_publisher.infrastructure import texture_tx as tx

HAS_OIIO = importlib.util.find_spec("OpenImageIO") is not None
if HAS_OIIO:
    import OpenImageIO as oiio  # noqa: N813  OpenImageIO's usual alias


def _make_image(path: Path, res: int = 128, fmt: str = "uint8") -> None:
    """Write a small NON-constant image (noise), so make_texture keeps mips."""
    spec = oiio.ImageSpec(res, res, 3, fmt)
    buf = oiio.ImageBuf(spec)
    oiio.ImageBufAlgo.noise(buf, "uniform", 0.0, 1.0, False, 1)
    if not buf.write(str(path)):
        raise RuntimeError(oiio.geterror())


def _mips_and_tiles(tx: Path):
    inp = oiio.ImageInput.open(str(tx))
    spec = inp.spec()
    tile = (spec.tile_width, spec.tile_height)
    mips = 0
    while inp.seek_subimage(0, mips):
        mips += 1
    desc = spec.getattribute("ImageDescription")
    inp.close()
    return mips, tile, desc


class TextureSourceTests(unittest.TestCase):
    def test_images_conform_and_tx_never(self):
        self.assertTrue(is_texture_source(Path("a.PNG")))
        self.assertFalse(is_texture_source(Path("a.tx")))
        self.assertFalse(is_texture_source(Path("a.psd")))


class ClassifyRoleTests(unittest.TestCase):
    """Role is read from the filename; unknown names stay data (never gamma-shift)."""

    def test_color_data_and_unknown(self):
        self.assertEqual(classify_role(Path("T_rock_BaseColor.1001.exr")), "color")
        self.assertEqual(classify_role(Path("hero_albedo.png")), "color")
        self.assertEqual(classify_role(Path("rock_Normal.exr")), "data")
        self.assertEqual(classify_role(Path("skin_Roughness.tif")), "data")
        self.assertEqual(classify_role(Path("caiman_wholebody.exr")), "data")


class ExpandInputsTests(unittest.TestCase):
    """A UDIM pattern, a folder, and a single file each expand correctly."""

    def test_udim_folder_and_file(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for udim in (1001, 1002):
                (root / f"rock.{udim}.exr").write_bytes(b"x")
            (root / "note.txt").write_bytes(b"x")

            udim = tx.expand_inputs(str(root / "rock.<UDIM>.exr"))
            self.assertEqual([p.name for p in udim], ["rock.1001.exr", "rock.1002.exr"])

            folder = tx.expand_inputs(str(root))
            self.assertEqual(
                [p.name for p in folder],  # note.txt is not an image
                ["rock.1001.exr", "rock.1002.exr"],
            )

            one = tx.expand_inputs(str(root / "rock.1001.exr"))
            self.assertEqual([p.name for p in one], ["rock.1001.exr"])


@unittest.skipUnless(HAS_OIIO, "OpenImageIO missing")
class ResolveColorspaceTests(unittest.TestCase):
    """Conversion happens only for a color map in an integer container."""

    def _two_real_spaces(self):
        cfg = oiio.ColorConfig()
        names = list(cfg.getColorSpaceNames())
        if len(names) < 2:
            self.skipTest("OIIO color config has too few spaces")
        return names[0], names[1]

    def test_color_integer_converts(self):
        a, b = self._two_real_spaces()
        self.assertEqual(tx.resolve_colorspaces("color", True, a, b), (a, b))

    def test_data_or_float_never_converts(self):
        a, b = self._two_real_spaces()
        self.assertEqual(tx.resolve_colorspaces("data", True, a, b), (None, None))
        self.assertEqual(tx.resolve_colorspaces("color", False, a, b), (None, None))

    def test_unresolved_space_is_left_raw(self):
        self.assertEqual(
            tx.resolve_colorspaces("color", True, "no_such_space", "nope"),
            (None, None),
        )

    def test_role_resolves_to_concrete_space(self):
        cfg = oiio.ColorConfig()
        names = set(cfg.getColorSpaceNames())
        try:
            concrete = cfg.getColorSpaceNameByRole("scene_linear")
        except Exception:  # noqa: BLE001  an OIIO config without the role raises its own types
            concrete = None
        if not concrete or concrete not in names:
            self.skipTest("no scene_linear role in this OIIO config")
        self.assertEqual(tx.resolve_space(cfg, names, "scene_linear"), concrete)


@unittest.skipUnless(HAS_OIIO, "OpenImageIO missing")
class ConformOneTests(unittest.TestCase):
    """Real tiny conforms: mip/tile, provenance stamp, and the skip key."""

    def test_data_map_is_raw_and_tiled_mipped(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "rock_Normal.exr"
            _make_image(src, 128, "half")
            r = tx.conform_one(src, out_dir=Path(d) / "out")
            self.assertEqual(r.status, "converted")
            self.assertEqual(r.role, "data")
            self.assertEqual(r.colorspace, "raw")
            mips, tile, desc = _mips_and_tiles(r.dst)
            self.assertGreater(mips, 1)
            self.assertEqual(tile, (64, 64))
            self.assertIn("src_sha1=", desc)
            self.assertIn("role=data", desc)

    def test_color_int_map_is_marked_color(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "hero_BaseColor.png"
            _make_image(src, 128, "uint8")
            r = tx.conform_one(src, out_dir=Path(d) / "out")
            self.assertEqual(r.status, "converted")
            self.assertEqual(r.role, "color")
            _, _, desc = _mips_and_tiles(r.dst)
            self.assertIn("role=color", desc)

    def test_no_colorconvert_forces_raw(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "hero_BaseColor.png"
            _make_image(src, 64, "uint8")
            r = tx.conform_one(src, out_dir=Path(d) / "out", colorconvert=False)
            self.assertEqual(r.colorspace, "raw")


@unittest.skipUnless(HAS_OIIO, "OpenImageIO missing")
class SkipIfUnchangedTests(unittest.TestCase):
    """Second run skips; touching mtime still skips; a byte change reconverts."""

    def test_skip_touch_and_reconvert(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "rock_Normal.exr"
            out = Path(d) / "out"
            _make_image(src, 96, "half")

            self.assertEqual(tx.conform_one(src, out_dir=out).status, "converted")
            self.assertEqual(tx.conform_one(src, out_dir=out).status, "skipped")

            os.utime(src, None)  # mtime only; content hash unchanged
            self.assertEqual(tx.conform_one(src, out_dir=out).status, "skipped")

            with open(src, "ab") as fh:
                fh.write(b"\x00")  # real byte change
            self.assertEqual(tx.conform_one(src, out_dir=out).status, "converted")
