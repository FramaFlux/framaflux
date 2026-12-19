from framaflux import __tagline__, __version__, brand


def test_version_is_set() -> None:
    assert __version__
    assert __tagline__ == "Edit video at the speed of thought!"


def test_style_respects_color_switch() -> None:
    brand.set_color(False)
    try:
        assert brand.style("gold", brand.GOLD) == "gold"
        assert brand.gold("gold") == "gold"
    finally:
        brand.set_color(None)


def test_banner_contains_wordmark() -> None:
    brand.set_color(False)
    try:
        text = brand.banner()
        assert "F R A M A F L U X" in text
        assert "Edit video at the speed of thought!" in text
    finally:
        brand.set_color(None)
