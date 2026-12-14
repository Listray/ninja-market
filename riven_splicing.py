SPLICED_RECIPES = {
    "blast": (("heat_damage", "cold_damage"),),
    "corrosive": (("toxin_damage", "electric_damage"),),
    "viral": (("toxin_damage", "cold_damage"),),
    "gas": (("toxin_damage", "heat_damage"),),
    "radiation": (("heat_damage", "electric_damage"),),
    "magnetic": (("electric_damage", "cold_damage"),),
    "damage_to_orokin": (("damage_vs_corpus", "damage_vs_grineer"),),
    "damage_to_techrot": (("damage_vs_corpus", "damage_vs_infested"),),
    "damage_to_scaldra": (("damage_vs_infested", "damage_vs_grineer"),),
    "melee_damage_on_heavy_attack": (("channeling_efficiency", "chance_to_gain_extra_combo_count"),),
    "heavy_attack_wind_up_speed": (("channeling_efficiency", "combo_duration"),),
    "parry_angle": (("fire_rate_/_attack_speed", "range"),),
    "slam_attack_damage": (("base_damage_/_melee_damage", "fire_rate_/_attack_speed"),),
    "weak_point_damage": (
        ("base_damage_/_melee_damage", "zoom"),
        ("base_damage_/_melee_damage", "multishot"),
    ),
    "weak_point_critical_chance": (
        ("critical_chance", "zoom"),
        ("critical_chance", "multishot"),
    ),
    "ammo_efficiency": (
        ("magazine_capacity", "reload_speed"),
        ("recoil", "ammo_maximum"),
    ),
    "magazine_reloaded_s_when_holstered": (
        ("ammo_maximum", "reload_speed"),
        ("ammo_maximum", "magazine_capacity"),
    ),
    "status_damage": (("base_damage_/_melee_damage", "status_chance"),),
}

SPLICED_STATS = frozenset(SPLICED_RECIPES)
