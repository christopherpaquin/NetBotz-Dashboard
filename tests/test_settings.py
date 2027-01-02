import re
from pathlib import Path

import pytest

from netbotz_dashboard.settings import CHOICES, Conflict, Settings, SettingsError, parse, validate

EXAMPLE = (Path(__file__).parent.parent / "dashboard.conf-example").read_text()


@pytest.fixture
def conf(tmp_path):
    path = tmp_path / "dashboard.conf"
    path.write_text(EXAMPLE)
    return path


def body(settings):
    return {k: settings[k] for k in ("display", "camera", "layout")}


def test_example_equals_the_defaults():
    assert parse(EXAMPLE) == validate({}) == parse("")


def test_save_keeps_comments_and_backs_up(conf):
    text = EXAMPLE.replace("# C or F", "# my own note")
    conf.write_text(text.replace("[layout]\n", "[layout]\nmotion = 1 1 6 4\n"))
    s = Settings(conf)
    now = s.current()
    new = body(now)
    new["display"]["temperature"] = "F"
    new["layout"] = {"camera": [1, 1, 7, 6], "chart:nbAlinkEnc_0_6_TEMP": [8, 1, 5, 4]}
    s.save(new, now["version"])
    text = conf.read_text()
    assert "# my own note\ntemperature = F\n" in text and "motion =" not in text
    assert "chart:nbAlinkEnc_0_6_TEMP = 8 1 5 4" in text
    assert body(s.current()) == new
    (backup,) = conf.parent.glob("dashboard.conf.bak-*")
    assert "motion = 1 1 6 4" in backup.read_text()


def test_two_people_saving_do_not_overwrite_each_other(conf):
    s = Settings(conf)
    first = s.current()
    new = body(first)
    new["display"]["title"] = "One"
    s.save(new, first["version"])
    with pytest.raises(Conflict):
        s.save(new, first["version"])


def test_broken_hand_edit_keeps_last_good_settings_and_blocks_saving(conf):
    s = Settings(conf)
    conf.write_text(EXAMPLE.replace("title = auto", "title = Rack"))
    s.current()
    conf.write_text("[display]\ntemperature = K\n")
    now = s.current()
    assert now["display"]["title"] == "Rack" and "temperature" in now["error"]
    with pytest.raises(Conflict):
        s.save(body(now), now["version"])
    assert "temperature = K" in conf.read_text()


def test_backups_are_limited(conf):
    s = Settings(conf)
    for i in range(15):
        now = s.current()
        new = body(now)
        new["display"]["title"] = f"t{i}"
        s.save(new, now["version"])
    assert len(list(conf.parent.glob("*.bak-*"))) == 10


@pytest.mark.parametrize(
    "bad",
    [
        {"display": {"title": "a\nrotate = 5"}},
        {"display": {"title": "a\x00"}},
        {"display": {"time_zone": "../../etc/passwd"}},
        {"display": {"password": "x"}},
        {"camera": {"rotate": 45}},
        {"camera": {"refresh": 0}},
        {"layout": {"camera": [1, 1, 13, 1]}},
        {"layout": {"camera": [1, 1, 1]}},
        {"layout": {"camera": [1, 1, 1, True]}},
        {"layout": {"chart:a = 1\n[x]": [1, 1, 1, 1]}},
        {"env": {}},
        [],
        None,
    ],
)
def test_bad_settings_are_refused(bad):
    with pytest.raises(SettingsError):
        validate(bad)


STATIC = Path(__file__).parent.parent / "netbotz_dashboard" / "static"


def luminance(color):
    color = color[1:] if len(color) == 7 else "".join(c * 2 for c in color[1:])
    parts = [int(color[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    parts = [p / 12.92 if p <= 0.04045 else ((p + 0.055) / 1.055) ** 2.4 for p in parts]
    return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]


def contrast(a, b):
    low, high = sorted((luminance(a), luminance(b)))
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize("theme", [t for t in CHOICES["display", "theme"] if t != "auto"])
def test_every_theme_is_offered_complete_and_readable(theme):
    assert f'["{theme}", ' in (STATIC / "app.js").read_text()
    css = (STATIC / "style.css").read_text()
    (rule,) = re.findall(rf"^\[data-theme={theme}\] {{(.*)}}$", css, re.M)
    colors = dict(re.findall(r"--([a-z0-9-]+):(#[0-9a-f]+);", rule))
    for name, least in (("ink", 7), ("ink2", 4.5), ("title", 4.5), ("series", 3), ("series2", 3),
                        ("series3", 3), ("good", 3), ("warn", 3), ("critical", 3)):  # fmt: skip
        color = colors.get(name, colors["ink"]) if name == "title" else colors[name]
        assert contrast(color, colors["surface"]) >= least, name
    assert contrast(colors["ink"], colors["page"]) >= 7
    assert contrast(colors["on-series"], colors["series"]) >= 3
    if "head" in colors:
        assert contrast(colors["head-ink"], colors["head"]) >= 4.5


@pytest.mark.parametrize(
    "bad",
    [{"camera": {"size": "big"}}, {"camera": {"size": "640x480\nx"}}, {"phone": {"order": [5]}},
     {"phone": {"order": ["x y"]}}, {"phone": {"hidden": ["nope"]}}, {"phone": {"other": []}}],
)  # fmt: skip
def test_bad_camera_size_and_phone_settings(bad):
    with pytest.raises(SettingsError):
        validate(bad)


def test_phone_settings_survive_the_file(conf):
    s = Settings(conf)
    now = s.current()
    s.save({"phone": {"order": ["motion", "value:a@b", "motion"], "hidden": []}}, now["version"])
    assert s.current()["phone"] == {"order": ["motion", "value:a@b"], "hidden": []}
    assert "order = motion value:a@b\n" in conf.read_text()
