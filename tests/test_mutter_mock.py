"""Apply con Mutter mockeado (sin D-Bus real de sesión)."""
from __future__ import annotations

import unittest
from unittest import mock

import dbus

from display_contrast import mutter as mutter_mod
from display_contrast.mutter import apply, lut_settle_needed, set_night_light, settle_lut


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
        # Varios context managers en un solo with: compatible con Python 3.8 (Focal).
        with mock.patch(
            "display_contrast.mutter.mutter", return_value=fake
        ), mock.patch(
            "display_contrast.session.gammastep_running", return_value=False
        ), mock.patch(
            "display_contrast.session.enforce_gammastep_policy",
            return_value="override",
        ), mock.patch(
            "display_contrast.mutter.load_state",
            return_value={"gammastep_mode": "override"},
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
        with mock.patch(
            "display_contrast.mutter.mutter", return_value=fake
        ), mock.patch(
            "display_contrast.session.gammastep_running", return_value=False
        ), mock.patch(
            "display_contrast.mutter.load_state",
            return_value={"gammastep_mode": "override"},
        ):
            with self.assertRaises(RuntimeError):
                apply(gamma=-3, night_light=None, save=False)

    def test_apply_sets_night_light_before_gamma(self) -> None:
        fake = FakeDisplayConfig()
        order: list[str] = []
        orig_set = fake.SetCrtcGamma

        def track_gamma(*args, **kwargs):
            order.append("gamma")
            return orig_set(*args, **kwargs)

        fake.SetCrtcGamma = track_gamma  # type: ignore[method-assign]

        def track_night(_kelvin):
            order.append("night")
            return True

        with mock.patch(
            "display_contrast.mutter.mutter", return_value=fake
        ), mock.patch(
            "display_contrast.session.gammastep_running", return_value=False
        ), mock.patch(
            "display_contrast.mutter.load_state",
            return_value={"gammastep_mode": "override"},
        ), mock.patch(
            "display_contrast.mutter.set_night_light", side_effect=track_night
        ):
            apply(night_light=False, save=False)
        self.assertEqual(order[:2], ["night", "gamma"])


class NightLightTests(unittest.TestCase):
    def test_skip_when_already_disabled(self) -> None:
        with mock.patch(
            "display_contrast.mutter._gsettings_get", return_value="false"
        ), mock.patch("display_contrast.mutter.subprocess.run") as run:
            changed = set_night_light(False)
        self.assertFalse(changed)
        run.assert_not_called()

    def test_disable_when_enabled(self) -> None:
        with mock.patch(
            "display_contrast.mutter._gsettings_get", return_value="true"
        ), mock.patch("display_contrast.mutter.subprocess.run") as run:
            changed = set_night_light(False)
        self.assertTrue(changed)
        run.assert_called()


class LutSettleTests(unittest.TestCase):
    def test_settle_only_when_night_light_changed(self) -> None:
        mutter_mod._night_light_changed = False
        self.assertFalse(lut_settle_needed())
        mutter_mod._night_light_changed = True
        self.assertTrue(lut_settle_needed())
        mutter_mod._night_light_changed = False

    def test_settle_reapplies_until_gamma_holds(self) -> None:
        calls = {"n": 0}

        def reapply() -> None:
            calls["n"] += 1

        with mock.patch(
            "display_contrast.mutter.wait_for_gamma_stable"
        ), mock.patch(
            "display_contrast.mutter.gamma_fingerprint", return_value=(1, 2, 3, 4)
        ), mock.patch(
            "display_contrast.mutter._gamma_held", side_effect=[False, True]
        ):
            settle_lut(reapply)
        self.assertEqual(calls["n"], 2)


if __name__ == "__main__":
    unittest.main()
