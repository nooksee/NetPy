"""First-launch defaults do not replace a resident's saved window geometry."""
import xml.etree.ElementTree as ET

from netpy_build.paths import REPO


def test_first_launch_window_is_centered_with_relative_dimensions():
    root = ET.parse(REPO / 'defaults/config/Windows2Local/WindowManager.wswmgr').getroot()
    joined = root.find('main-window/joined-properties').attrib
    assert (int(joined['width']), int(joined['height'])) == (0, 0)
    assert joined['relative-width'] == '0.70'
    assert joined['relative-height'] == '0.77'
    assert joined['centered-horizontally'] == joined['centered-vertically'] == 'true'
    assert joined['frame-state'] == '0'
