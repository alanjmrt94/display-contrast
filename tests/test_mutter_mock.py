"""Apply con Mutter mockeado (sin D-Bus real de sesión)."""
from __future__ import annotations

import unittest
from unittest import mock

import dbus

from display_contrast.mutter import apply


class FakeDisplayConfig:
    def __init__(self) -> None:
        self.gamma_sets: list[int] = []
        ramp = [dbus.UInt16(i * 257) for i in range(256)]
        self._ramp = ramp

    def GetCurrentState(self):
        return (1,)

    def GetResources(self):
        # CRTC: id, ..., width, height, current_mode
        crtc = (0, 0, 0, 0, 1920, 1080, 0)
        output = (0, 0, 0, 0, 0, 0, 0, {})
        return (1, [crtc], [output])

    def GetCrtcGamma(self, _serial, _idx):
        return (self._ramp, self._ramp, self._ramp)

    def SetCrtcGamma(self, _serial, idx, _r, _g, _b):
        self.gamma_sets.append(int(idx))

    def SetOutputCTM(self, *_args):
        return None


class ApplyMockTests(unittest.TestCase):
    def test_apply_writes_gamma_on_active_crtc(self) -> None:
        fake = FakeDisplayConfig()
        with (
            mock.patch("display_contrast.mutter.mutter", return_value=fake),
            mock.patch(
                "display_contrast.session.gammastep_running", return_value=False
            ),
            mock.patch(
                "display_contrast.session.enforce_gammastep_policy",
                return_value="override",
            ),
            mock.patch(
                "display_contrast.mutter.load_state",
                return_value={"gammastep_mode": "override"},
            ),
        ):
            applied = apply(
                contrast=1.1,
                gamma=0.0,
                brightness=0.0,
                saturation=1.0,
                night_light=None,
                save=False,
            )
        self.assertEqual(applied, 1)
        self.assertEqual(fake.gamma_sets, [0])

    def test_apply_fails_when_no_gamma_written(self) -> None:
        fake = FakeDisplayConfig()

        def boom(*_a, **_k):
            raise RuntimeError("no gamma")

        fake.SetCrtcGamma = boom  # type: ignore[method-assign]
        with (
            mock.patch("display_contrast.mutter.mutter", return_value=fake),
            mock.patch(
                "display_contrast.session.gammastep_running", return_value=False
            ),
            mock.patch(
                "display_contrast.mutter.load_state",
                return_value={"gammastep_mode": "override"},
            ),
        ):
            with self.assertRaises(RuntimeError):
                apply(gamma=-3, night_light=None, save=False)


if __name__ == "__main__":
    unittest.main()
