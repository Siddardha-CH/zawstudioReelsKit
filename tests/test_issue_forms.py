import json
import re
import unittest

from support import ROOT

FORMS = ROOT / ".github/ISSUE_TEMPLATE"
KNOWN_LABELS = frozenset({"area: skills", "bug", "enhancement", "question"})


class IssueFormTests(unittest.TestCase):
    def test_every_form_uses_known_labels(self) -> None:
        forms = sorted(set(FORMS.glob("*.yml")) - {FORMS / "config.yml"})
        self.assertTrue(forms)
        for form in forms:
            with self.subTest(form=form.name):
                labels = re.findall(r"^labels: (\[.+\])$", form.read_text(encoding="utf-8"), re.MULTILINE)
                self.assertEqual(len(labels), 1)
                self.assertLessEqual(set(json.loads(labels[0])), KNOWN_LABELS)

    def test_menu_does_not_link_to_the_disabled_discussions(self) -> None:
        self.assertNotIn("/discussions", (FORMS / "config.yml").read_text(encoding="utf-8"))
