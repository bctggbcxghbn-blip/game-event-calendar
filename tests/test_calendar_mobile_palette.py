"""Design-token and non-colour cue regressions for the calendar palette."""
import re
from pathlib import Path
import unittest


HTML = (Path(__file__).resolve().parents[1] / "index.html").read_text(encoding="utf-8")


def rgb(hex_color):
    return tuple(int(hex_color[i:i+2], 16) / 255 for i in (1, 3, 5))


def luminance(values):
    def linear(v):
        return v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4
    return sum(weight * linear(v) for weight, v in zip((.2126, .7152, .0722), values))


def contrast(a, b):
    lo, hi = sorted((luminance(a), luminance(b)))
    return (hi + .05) / (lo + .05)


def mixed(a, b, ratio):
    return tuple(x * ratio + y * (1 - ratio) for x, y in zip(a, b))


class PaletteTests(unittest.TestCase):
    def test_all_event_fills_meet_four_point_five_for_label_text(self):
        type_table = re.search(r"const T=\{(.*?)\};", HTML).group(1)
        bar_colors = re.search(r"function barColor\(e\)\{([^\n]*)\}", HTML).group(1)
        accents = re.findall(r"#[0-9a-f]{6}", type_table + bar_colors)
        self.assertEqual(len(accents), 9)
        css = HTML.split("/* Readable labels", 1)[1].split("</style>", 1)[0]
        for is_light, selector in [(False, r"\.wrap"), (True, r"\.wrap\.light")]:
            palette = re.search(selector + r"\s*\{([^}]+)\}", css).group(1)
            surface = rgb(re.search(r"--bar-surface:(#[0-9a-f]{6})", palette).group(1)) if not is_light else rgb("#ffffff")
            ratio = int(re.search(r"--bar-tint:(\d+)%", palette).group(1)) / 100
            text = rgb("#17283b" if is_light else "#eff7ff")
            event_fills = [mixed(rgb(color), surface, ratio) for color in accents]
            for background in event_fills + [surface]:
                with self.subTest(light=is_light, bg=background):
                    self.assertGreaterEqual(contrast(text, background), 4.5)

    def test_filter_state_not_color_only_and_keyboard_focus_restored(self):
        for state in ('aria-pressed="§{enabledGames.has(k)}"', 'aria-pressed="§{enabledTypes.has(k)}"'):
            self.assertIn(state.replace('§', chr(36)), HTML)
        self.assertIn("'✓':'−'", HTML)
        self.assertIn('border-style:dashed', HTML)
        self.assertIn('outline:2px solid var(--focus-ring)', HTML)
        self.assertEqual(HTML.count('focus({preventScroll:true})'), 2)

    def test_bar_accessible_label_and_visual_legend(self):
        self.assertIn('function barAccessibleLabel(e)', HTML)
        self.assertIn('barAccessibleLabel(e),review', HTML)
        self.assertIn('class="bar-game" aria-hidden="true"', HTML)
        self.assertIn('左の色：', HTML)
        self.assertIn('背景色：', HTML)
        self.assertIn('@container (min-width:170px)', HTML)
        self.assertIn('min-height:40px', HTML)


if __name__ == '__main__':
    unittest.main()
