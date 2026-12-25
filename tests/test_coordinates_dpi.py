"""Tests for DPI-independent coordinate mapping and multi-monitor offsets."""

import pytest

from skydive.screen.capture import MonitorInfo, norm_to_logical, norm_to_physical


@pytest.mark.parametrize(
    "dpi_scale,phys_w,phys_h",
    [
        (1.0, 1920, 1080),
        (1.25, 2400, 1350),
        (1.5, 2880, 1620),
        (2.0, 3840, 2160),
    ],
)
def test_norm_to_physical_and_logical_across_dpi(dpi_scale: float, phys_w: int, phys_h: int):
    mon = MonitorInfo(index=1, left=0, top=0, width=phys_w, height=phys_h)
    log_w = int(round(phys_w / dpi_scale))
    log_h = int(round(phys_h / dpi_scale))

    assert norm_to_physical(0, 0, mon) == (0, 0)
    assert norm_to_physical(1000, 1000, mon) == (phys_w - 1, phys_h - 1)

    px, py = norm_to_physical(500, 500, mon)
    lx, ly = norm_to_logical(500, 500, log_w, log_h)

    # Physical / logical ratio matches DPI scale within 1 pixel rounding tolerance
    assert abs((px / lx) - dpi_scale) < 0.02
    assert abs((py / ly) - dpi_scale) < 0.02


def test_multimonitor_negative_and_positive_offsets():
    left_mon = MonitorInfo(index=2, left=-1920, top=0, width=1920, height=1080)
    assert norm_to_physical(0, 0, left_mon) == (-1920, 0)
    assert norm_to_physical(500, 500, left_mon) == (-960, 540)
    assert norm_to_physical(1000, 1000, left_mon) == (-1, 1079)

    right_mon = MonitorInfo(index=3, left=2560, top=120, width=1280, height=720)
    assert norm_to_physical(0, 0, right_mon) == (2560, 120)
    assert norm_to_physical(500, 500, right_mon) == (3200, 480)
