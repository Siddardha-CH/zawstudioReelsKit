import unittest
from unittest import mock

from reelskit.film import libplacebo
from reelskit.film.clip_chain import ClipChain, VideoColors, missing_tags, stated_colors, to_bt709


class ClipChainTests(unittest.TestCase):
    def test_treatments_follow_one_order_however_they_are_given(self) -> None:
        chain = ClipChain(
            fit=["scale=9:16", "crop=9:16"],
            stabilize=["vidstabtransform"],
            frame_rate=["setpts=PTS", "fps=30"],
            colors=["zscale=p=bt709"],
        )
        self.assertEqual(str(chain), "setpts=PTS,fps=30,zscale=p=bt709,vidstabtransform,scale=9:16,crop=9:16")

    def test_missing_treatment_leaves_no_filter(self) -> None:
        self.assertEqual(str(ClipChain(["fps=30"])), "fps=30")
        self.assertEqual(str(ClipChain(["fps=30"], fit=["scale=9:16"])), "fps=30,scale=9:16")


class ColorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.usable = self.enterContext(mock.patch.object(libplacebo, "is_usable", return_value=False))

    def test_only_stated_tags_count(self) -> None:
        stream = {"color_space": "bt2020nc", "color_primaries": "unknown"}
        colors = VideoColors(**stated_colors(stream))
        self.assertEqual((colors.matrix, colors.primaries, colors.transfer), ("bt2020nc", None, None))

    def test_transfer_makes_hdr_and_primaries_make_wide_colors(self) -> None:
        for transfer, primaries, expected in (
            ("arib-std-b67", None, (True, True)),
            ("smpte2084", "bt2020", (True, True)),
            ("bt709", "smpte432", (False, True)),
            ("bt709", "bt709", (False, False)),
            (None, None, (False, False)),
        ):
            with self.subTest(transfer=transfer, primaries=primaries):
                colors = VideoColors(transfer=transfer, primaries=primaries)
                self.assertEqual((colors.is_hdr, colors.has_wide_colors), expected)

    def test_only_missing_tags_are_added(self) -> None:
        hdr = VideoColors(transfer="smpte2084", primaries="bt2020")
        self.assertEqual(missing_tags(hdr, (640, 360)), ["setparams=colorspace=bt2020nc"])
        normal = VideoColors(matrix="bt709", primaries="bt709", transfer="bt709")
        self.assertEqual(missing_tags(normal, (640, 360)), [])

    def test_normal_video_is_not_converted(self) -> None:
        self.usable.return_value = True
        self.assertEqual(to_bt709(VideoColors()), [])
        self.assertEqual(to_bt709(VideoColors(matrix="bt709", primaries="bt709", transfer="bt709")), [])
        self.usable.assert_not_called()

    def test_hdr_white_and_peak_follow_bt2408(self) -> None:
        filters = to_bt709(VideoColors(transfer="smpte2084"))
        self.assertIn("zscale=t=linear:npl=203", filters)
        self.assertEqual(
            filters[-3:],
            [f"tonemap=mobius:param=0.6:desat=0:peak={1000 / 203:.4f}", "zscale=t=bt709:r=full", "format=gbrp"],
        )

    def test_hlg_keeps_its_hues(self) -> None:
        self.assertIn("zscale=t=linear:npl=203:agamma=0", to_bt709(VideoColors(transfer="arib-std-b67")))

    def test_wide_colors_keep_their_highlights(self) -> None:
        self.usable.return_value = True
        filters = to_bt709(VideoColors(primaries="smpte432"))
        self.assertIn("zscale=p=bt709", filters)
        self.assertNotIn("tonemap", " ".join(filters))

    def test_libplacebo_converts_hdr_when_it_works(self) -> None:
        self.usable.return_value = True
        for transfer in ("arib-std-b67", "smpte2084"):
            self.assertEqual(to_bt709(VideoColors(transfer=transfer)), libplacebo.to_bt709())


if __name__ == "__main__":
    unittest.main()
