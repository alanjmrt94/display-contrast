"""Curvas de LUT: contraste, gamma, viveza, sombras y CTM."""

from __future__ import annotations

import dbus

GAMMA_MIN = 0.1

GAMMA_MAX = 5.0


def clamp_gamma(gamma: float) -> float:
    """Gamma usable: mayor que 0 y dentro de un rango razonable."""
    try:
        value = float(gamma)
    except (TypeError, ValueError):
        return 1.0
    if value != value:  # NaN
        return 1.0
    return max(GAMMA_MIN, min(GAMMA_MAX, value))


def _as_float(value, default: float) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    if out != out:
        return default
    return out


def _as_bool(value, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        low = value.strip().lower()
        if low in ("1", "true", "yes", "on"):
            return True
        if low in ("0", "false", "no", "off"):
            return False
    return default


def tone_map(x: float, contrast: float, gamma: float, brightness: float) -> float:
    y = (x - 0.5) * contrast + 0.5 + brightness
    y = max(0.0, min(1.0, y))
    gamma = clamp_gamma(gamma)
    if gamma != 1.0 and y > 0.0:
        y = y ** (1.0 / gamma)
    return y


def apply_shadows_lift(y: float, shadows: float) -> float:
    """Levanta negros sin saturar blancos. shadows 0 = neutro."""
    s = max(0.0, min(0.35, float(shadows)))
    if s < 1e-6:
        return y
    return max(0.0, min(1.0, y + s * (1.0 - y) ** 2))


def apply_viveza_curve(y: float, saturation: float) -> float:
    """Curva S agresiva para Viveza (distinta del contraste lineal).

    sat=1 neutro; >1 mas punch en medios; <1 mas lavado.
    """
    s = max(0.05, float(saturation))
    if abs(s - 1.0) < 1e-6:
        return y
    # Mas marcada que un contraste suave: sat 1.5 → k≈2.6
    k = max(0.2, 1.0 + (s - 1.0) * 2.6)
    if y <= 0.0 or y >= 1.0:
        return y
    if y < 0.5:
        return 0.5 * (2.0 * y) ** k
    return 1.0 - 0.5 * (2.0 * (1.0 - y)) ** k


def make_rgb_luts(
    size: int,
    contrast: float,
    gamma: float,
    brightness: float,
    saturation: float,
    tint: float = 0.0,
    rgb_gain: tuple[float, float, float] | None = None,
    warmth: float = 0.0,
    shadows: float = 0.0,
) -> tuple:
    """Contraste (lineal) + Viveza (S + magenta/verde) + Tinte (azul/ambar).

    - Contraste: expande todos los canales igual desde 0.5
    - Viveza: curva S fuerte + toque magenta↔verde (croma)
    - Tinte: eje distinto ámbar↔azul (R vs B), independiente
    - Calidez (warmth): ámbar/azul suave solo por LUT (no gsettings)
    - Sombras: levanta negros
    """
    s = max(0.0, float(saturation))
    t = max(-1.0, min(1.0, float(tint)))
    w = max(-1.0, min(1.0, float(warmth)))

    # Croma de viveza: >1 empuja magenta (R/B↑ G↓); <1 al reves (mas verdoso/lavado)
    chroma = (s - 1.0) * 0.62
    c_r = 1.0 + chroma * 0.58
    c_g = 1.0 - chroma * 0.52
    c_b = 1.0 + chroma * 0.64

    # Tinte ámbar (+) / azul (−) como ganancia: en tema oscuro el contraste
    # alrededor de 0.5 invertía el color (día se veía rojizo, noche azulado).
    g_r = 1.0 + t * 0.48
    g_g = 1.0 + t * 0.06
    g_b = 1.0 - t * 0.52

    # Calidez experimental (más suave que tinte)
    g_r += w * 0.22
    g_g += w * 0.04
    g_b -= w * 0.26

    gr, gg, gb = rgb_gain if rgb_gain is not None else (1.0, 1.0, 1.0)
    g_r *= max(0.2, min(2.5, float(gr)))
    g_g *= max(0.2, min(2.5, float(gg)))
    g_b *= max(0.2, min(2.5, float(gb)))

    c_r = max(0.2, min(2.6, c_r))
    c_g = max(0.2, min(2.6, c_g))
    c_b = max(0.2, min(2.6, c_b))
    g_r = max(0.2, min(2.6, g_r))
    g_g = max(0.2, min(2.6, g_g))
    g_b = max(0.2, min(2.6, g_b))

    def chan_lut(chroma_f: float, gain: float) -> "dbus.Array":
        values = []
        denom = max(size - 1, 1)
        for i in range(size):
            x = i / denom
            y = tone_map(x, contrast, gamma, brightness)
            y = apply_viveza_curve(y, saturation)
            y = apply_shadows_lift(y, shadows)
            y = 0.5 + (y - 0.5) * chroma_f
            y *= gain
            y = max(0.0, min(1.0, y))
            values.append(dbus.UInt16(int(round(y * 65535.0))))
        return dbus.Array(values, signature="q")

    return chan_lut(c_r, g_r), chan_lut(c_g, g_g), chan_lut(c_b, g_b)


def s31_32_sign_magnitude(value: float) -> int:
    """S31.32 sign-magnitude (formato RandR/Mutter CTM)."""
    temp = int(round(abs(value) * (1 << 32))) & 0x7FFFFFFFFFFFFFFF
    if value < 0:
        temp |= 1 << 63
    return temp


def saturation_ctm(sat: float) -> tuple:
    r, g, b = 0.2126, 0.7152, 0.0722
    m00 = r + (1 - r) * sat
    m01 = g * (1 - sat)
    m02 = b * (1 - sat)
    m10 = r * (1 - sat)
    m11 = g + (1 - g) * sat
    m12 = b * (1 - sat)
    m20 = r * (1 - sat)
    m21 = g * (1 - sat)
    m22 = b + (1 - b) * sat
    c = s31_32_sign_magnitude
    return (
        c(m00),
        c(m01),
        c(m02),
        c(m10),
        c(m11),
        c(m12),
        c(m20),
        c(m21),
        c(m22),
    )
