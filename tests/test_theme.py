from ui.theme import COLORS, stylesheet


def test_stylesheet_replaces_every_color_token():
    qss = stylesheet()
    assert "$" not in qss
    for value in COLORS.values():
        assert value in qss
