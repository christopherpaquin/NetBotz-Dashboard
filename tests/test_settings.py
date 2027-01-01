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
    conf.write_text(EXAMPLE.replace("# C or F", "# my own note") + "motion = 1 1 6 4\n")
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
    conf.write_text(EXAMPLE.replace("title = NetBotz", "title = Rack"))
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


def test_every_theme_is_styled_and_offered():
    static = Path(__file__).parent.parent / "netbotz_dashboard" / "static"
    css, page = (static / "style.css").read_text(), (static / "index.html").read_text()
    for theme in CHOICES["display", "theme"]:
        assert f'<option value="{theme}">' in page
        assert theme == "auto" or f":root[data-theme={theme}]" in css
