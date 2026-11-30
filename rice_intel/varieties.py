"""Map customs codes to stable rice 'variety groups' (basmati excluded).

India renumbered its 8-digit rice codes in 2025 (e.g. basmati 10063020 -> 10063092,
parboiled 10063010 -> 10063019). Grouping old and new codes keeps the series continuous.
"""

PARBOILED = "Parboiled (non-basmati)"
WHITE = "White / raw non-basmati"
BROKEN = "Broken rice"
PADDY_BROWN = "Paddy & brown (husked)"
MILLED_ALL = "Milled rice, all types"  # HS 100630 when no finer split exists

INDIA_CODES = {
    # code: (variety, description, in force)
    "10063010": (PARBOILED, "Rice parboiled", "to 2024"),
    "10063011": (PARBOILED, "Parboiled rice, GI recognised", "2025-"),
    "10063019": (PARBOILED, "Parboiled, other", "2025-"),
    "10063090": (WHITE, "Rice other than parboiled (excl. basmati)", "to 2024"),
    "10063091": (WHITE, "Rice, GI recognised (non-parboiled)", "2025-"),
    "10063099": (WHITE, "Other semi/wholly milled rice", "2025-"),
    "10064000": (BROKEN, "Broken rice", "all"),
    "10061090": (PADDY_BROWN, "Rice in husk (paddy), other", "all"),
    "10062000": (PADDY_BROWN, "Husked (brown) rice", "all"),
}

HS6 = {
    "100610": (PADDY_BROWN, "Rice in the husk (paddy)"),
    "100620": (PADDY_BROWN, "Husked (brown) rice"),
    "100630": (MILLED_ALL, "Semi/wholly milled rice (white, fragrant, glutinous, parboiled)"),
    "100640": (BROKEN, "Broken rice"),
}

INDIA_VARIETIES = [PARBOILED, WHITE, BROKEN, PADDY_BROWN]

# Basmati is deliberately out of scope (not a competitor for Benin's mills).
# These codes are never downloaded and never counted in any total.
EXCLUDED_CODES = {"10063020": "Basmati rice (to 2024)", "10063012": "Parboiled basmati rice",
                  "10063092": "Basmati rice"}

# Indian export-policy regimes. Used as a model input so a ban period isn't
# mistaken for normal demand, and as a "what if restrictions return" scenario.
# Months are inclusive (YYYY-MM).
INDIA_RESTRICTIONS = {
    BROKEN: [("2022-10", "2025-02", "Export ban 9 Sep 2022 - 7 Mar 2025")],
    WHITE: [("2022-10", "2023-07", "20% export duty from 9 Sep 2022"),
            ("2023-08", "2024-09", "Export ban 20 Jul 2023 - 28 Sep 2024")],
    PARBOILED: [("2023-09", "2024-10", "20% export duty 25 Aug 2023 - 22 Oct 2024")],
}


def variety_of(code: str) -> str:
    if code in INDIA_CODES:
        return INDIA_CODES[code][0]
    return HS6.get(code[:6], (MILLED_ALL, ""))[0]
