# Mutter DisplayConfig — uso en display-contrast

Interfaz D-Bus de sesión: `org.gnome.Mutter.DisplayConfig` en `/org/gnome/Mutter/DisplayConfig`.

## Operaciones principales

| Método | Uso en la app |
|--------|----------------|
| `GetResources` | Listar CRTCs / outputs |
| `GetCrtcGamma` | Tamaño de LUT y estado |
| `SetCrtcGamma` | Aplicar LUT R/G/B (contraste, gamma, viveza, tinte, ganancia RGB) |
| `SetOutputCTM` | Matriz de color (saturación) si `supports-color-transform` o forzado |
| Propiedad `Backlight` | Brillo actual en escala GNOME (`min`/`max`/`value`) |
| `SetBacklight` | Escribir el valor crudo del panel; `ChangeBacklight` queda de respaldo |
| `GetCurrentState` / `ApplyMonitorsConfig` | Listar modos y cambiar resolución/frecuencia (experimental) |

## Modelo de color de la app

1. **Contraste** — expansión lineal alrededor de 0.5 + brillo software.
2. **Viveza** — curva S + empujón magenta/verde en los canales.
3. **Tinte** — ganancia ámbar ↔ azul (R vs B), independiente de viveza. No se aplica como contraste alrededor de 0.5, porque en tema oscuro invertía frío y cálido.
4. **Gamma** — exponente sobre la curva de tono.
5. **CTM** — matriz de saturación clásica (luma Rec.709) cuando el driver lo permite.
6. **Calidez / sombras** (experimentales) — solo LUT; no usan gsettings.
7. `SetCrtcGamma` solo en **CRTCs activos** (`current_mode >= 0`).

Estado persistente: `~/.config/display-contrast.json`.

## Luz nocturna

Se controla vía `gsettings` (`org.gnome.settings-daemon.plugins.color`), no vía Mutter gamma. Los presets pueden pedir `off` o una temperatura Kelvin.

## Riesgos de las opciones experimentales

- **Modo / frecuencia** (`ApplyMonitorsConfig`): un modo que el panel no acepta puede dejar la pantalla en negro hasta reiniciar o restaurar. Probalo primero en una sesión descartable.
- **CTM forzado**: si el driver no soporta matriz de color, forzarla puede no tener efecto o verse mal. Muchos eDP Intel no exponen CTM; la viveza sigue yendo por LUT.
- **Calidez / sombras / ganancia RGB**: solo LUT. Otra app (gammastep, redshift, `gsd-color`) puede pisar el resultado.

Estas opciones no son el default del producto. El restore al login reaplica el estado guardado; si un modo experimental dejó la sesión rara, `display-contrast restore` o un logout suelen alcanzar.

## Notas de hardware

- En muchos eDP Intel bajo Wayland, `supports-color-transform` es falso: la viveza depende de la LUT.
- El backlight se lee y escribe en la escala de GNOME: `(value - min) / (max - min)`. El porcentaje lineal de sysfs no coincide con las teclas de brillo.
- `+`/`−` redondean a múltiplos de 10, salvo el piso de 1%. El slider acepta cualquier entero. El brillo se autoguarda; no hace falta Guardar.
