import unittest

from grubthemekit.theme import append_component, parse, referenced_fonts, referenced_images, set_global
from helpers import THEME_TXT


class ParseTest(unittest.TestCase):
    def test_globals_and_components(self):
        theme = parse(THEME_TXT)
        self.assertEqual(theme.errors, [])
        self.assertEqual(theme.get_global("desktop-image"), "background.png")
        self.assertEqual([c for c, _ in theme.components], ["boot_menu", "label"])

    def test_hash_inside_value_is_not_a_comment(self):
        theme = parse(THEME_TXT)
        colors = [p.value for p in theme.props if p.name == "item_color"]
        self.assertEqual(colors, ["#cccccc"])

    def test_references(self):
        theme = parse(THEME_TXT)
        self.assertEqual({p.value for p in referenced_images(theme)}, {"background.png", "select_*.png"})
        self.assertEqual([p.value for p in referenced_fonts(theme)], ["Unifont Regular 16"])

    def test_nested_components(self):
        theme = parse('+ vbox {\n  left = 10\n  + label { text = "a" }\n  + image { file = "x.png" }\n}\n')
        self.assertEqual(theme.errors, [])
        image = [p for p in theme.props if p.name == "file"][0]
        self.assertEqual(image.component, ("vbox", "image"))

    def test_errors(self):
        self.assertTrue(any("not closed" in e for e in parse('+ label {\n text = "x"\n').errors))
        self.assertTrue(any("unknown component" in e for e in parse("+ banana {\n}\n").errors))
        self.assertTrue(any("without a matching" in e for e in parse("}\n").errors))
        self.assertTrue(any("use ':'" in e for e in parse("desktop-image = \"a.png\"\n").errors))


class EditTest(unittest.TestCase):
    def test_set_global_replaces_in_place(self):
        text = set_global(THEME_TXT, "desktop-image", "new.jpg")
        self.assertEqual(parse(text).get_global("desktop-image"), "new.jpg")
        self.assertEqual(text.count("desktop-image"), 1)
        self.assertIn("# test theme", text)

    def test_set_global_inserts_before_first_component(self):
        text = set_global(THEME_TXT, "title-color", "#ffffff")
        self.assertLess(text.index("title-color"), text.index("+ boot_menu"))
        self.assertEqual(parse(text).errors, [])

    def test_set_global_escapes_quotes(self):
        text = set_global(THEME_TXT, "title-text", 'Say "hi"')
        self.assertEqual(parse(text).get_global("title-text"), 'Say "hi"')

    def test_append_component(self):
        text = append_component(THEME_TXT, "image", {"left": "50%-64", "top": "40", "file": "logo.png"})
        theme = parse(text)
        self.assertEqual(theme.errors, [])
        self.assertIn("logo.png", {p.value for p in referenced_images(theme)})
        self.assertIn("left = 50%-64", text)


if __name__ == "__main__":
    unittest.main()
