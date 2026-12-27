import unittest

from reelskit.film.clip_chain import ClipChain, to_bt709


class ClipChainTests(unittest.TestCase):
    def test_treatments_follow_one_order_however_they_are_given(self) -> None:
        chain = ClipChain(
            fit=["scale=9:16", "crop=9:16"], frame_rate=["setpts=PTS", "fps=30"], colors=["zscale=p=bt709"]
        )
        self.assertEqual(str(chain), "setpts=PTS,fps=30,zscale=p=bt709,scale=9:16,crop=9:16")

    def test_missing_treatment_leaves_no_filter(self) -> None:
        self.assertEqual(str(ClipChain(["fps=30"])), "fps=30")
        self.assertEqual(str(ClipChain(["fps=30"], fit=["scale=9:16"])), "fps=30,scale=9:16")


class ColorTests(unittest.TestCase):
    def test_hdr_white_and_peak_follow_bt2408(self) -> None:
        filters = to_bt709(is_hdr=True)
        self.assertIn("zscale=t=linear:npl=203", filters)
        self.assertEqual(
            filters[-3:], [f"tonemap=mobius:peak={1000 / 203:.4f}", "zscale=t=bt709:r=full", "format=gbrp"]
        )

    def test_wide_colors_keep_their_highlights(self) -> None:
        filters = to_bt709(is_hdr=False)
        self.assertIn("zscale=p=bt709", filters)
        self.assertNotIn("tonemap", " ".join(filters))


if __name__ == "__main__":
    unittest.main()
