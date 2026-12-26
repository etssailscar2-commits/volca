"""Profils d'export G-code VOLCA CUT.

Le profil NC Studio fourni reste volontairement ISO générique : les dialectes
NC Studio varient selon version, carte et configuration machine. Aucun code
spécifique non confirmé (G43, M-codes auxiliaires, cycles) n'est injecté.
"""
from dataclasses import dataclass

@dataclass(frozen=True)
class PostProfile:
    key: str
    label: str
    extension: str
    units: str = "mm"
    supports_standard_tool_change: bool = True
    machine_validated: bool = False
    warning: str = ""

PROFILES = {
    "iso_tap": PostProfile("iso_tap", "ISO G-code (mm) — .tap", ".tap"),
    "iso_nc": PostProfile("iso_nc", "ISO G-code (mm) — .nc", ".nc"),
    "ncstudio_iso": PostProfile(
        "ncstudio_iso", "NC Studio (ISO générique, à valider) — .nc", ".nc",
        warning=("Profil ISO générique destiné à NC Studio. Vérifier la version du "
                 "contrôleur, les M-codes, le changement d'outil et les origines "
                 "sur la machine avant tout usinage.")
    ),
}

def get_profile(value):
    raw = str(value or "").strip()
    if raw in PROFILES:
        return PROFILES[raw]
    for profile in PROFILES.values():
        if raw == profile.label:
            return profile
    # Compatibilité avec les anciens projets enregistrant le libellé ISO.
    if raw.endswith(".nc"):
        return PROFILES["iso_nc"]
    return PROFILES["iso_tap"]

def validate_profile_settings(settings):
    profile = get_profile(settings.get("postprocessor", "iso_tap"))
    warnings = []
    if profile.key == "ncstudio_iso":
        warnings.append(profile.warning)
    if profile.key == "ncstudio_iso" and any(
        str(settings.get(k, "0")).strip() not in ("", "0")
        for k in ("led_tool_number", "groove_tool_number", "cut_tool_number", "profile_tool_number", "drill_tool_number")
    ):
        warnings.append("Le changement Tn M6 est émis au format ISO standard et doit être confirmé sur votre NC Studio.")
    return warnings
