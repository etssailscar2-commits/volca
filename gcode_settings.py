"""Validation et conversion des réglages de l'interface G-code."""


def parse_gcode_settings(raw_values):
    """Convertit les champs numériques en float et préserve les listes de choix.

    Les champs Oui/Non sont des valeurs textuelles, jamais des nombres.
    """
    settings = {}
    for key, raw_value in raw_values.items():
        raw = str(raw_value).strip()
        if (key == "postprocessor" or key.endswith("_path") or
                key.endswith("_pocket_strategy") or key.endswith("_ramp_enabled") or
                key.endswith("_pocket_finish") or key.endswith("_tabs_enabled")):
            settings[key] = raw
        else:
            try:
                settings[key] = float(raw.replace(",", "."))
            except (TypeError, ValueError):
                raise ValueError(f"Valeur numérique invalide pour {key} : {raw!r}.")
    return settings
