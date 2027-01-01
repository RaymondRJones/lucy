"""Form I-864P income thresholds."""

from __future__ import annotations

from typing import Literal

I864P_VERSION = "i864p-2026"
I864P_VERIFIED_ON = "2026-12-31"
I864P_EFFECTIVE_ON = "2026-03-01"
I864P_LAST_REVIEWED_BY_USCIS = "2026-02-27"
I864P_OFFICIAL_URL = "https://www.uscis.gov/i-864p"

I864P_SOURCES = [
    {
        "label": "USCIS Form I-864P, 2026 HHS Poverty Guidelines for Affidavit of Support",
        "url": I864P_OFFICIAL_URL,
        "verified_on": I864P_VERIFIED_ON,
        "notes": (
            "USCIS listed the 2026 HHS Poverty Guidelines as effective beginning March 1, 2026 "
            "and last reviewed/updated February 27, 2026 when checked."
        ),
    }
]

I864P_REGION_BY_STATE: dict[str, Literal["alaska", "hawaii"]] = {
    "AK": "alaska",
    "HI": "hawaii",
}

I864P_CONTIGUOUS_STATES_AND_TERRITORIES = {
    "AL",
    "AR",
    "AZ",
    "CA",
    "CO",
    "CT",
    "DC",
    "DE",
    "FL",
    "GA",
    "GU",
    "IA",
    "ID",
    "IL",
    "IN",
    "KS",
    "KY",
    "LA",
    "MA",
    "MD",
    "ME",
    "MI",
    "MN",
    "MO",
    "MP",
    "MS",
    "MT",
    "NC",
    "ND",
    "NE",
    "NH",
    "NJ",
    "NM",
    "NV",
    "NY",
    "OH",
    "OK",
    "OR",
    "PA",
    "PR",
    "RI",
    "SC",
    "SD",
    "TN",
    "TX",
    "UT",
    "VA",
    "VI",
    "VT",
    "WA",
    "WI",
    "WV",
    "WY",
}

I864P_GUIDELINES = {
    "contiguous": {
        "label": "48 contiguous states, DC, Puerto Rico, U.S. Virgin Islands, Guam, and CNMI",
        "thresholds": {
            2: {"100": 21640, "125": 27050},
            3: {"100": 27320, "125": 34150},
            4: {"100": 33000, "125": 41250},
            5: {"100": 38680, "125": 48350},
            6: {"100": 44360, "125": 55450},
            7: {"100": 50040, "125": 62550},
            8: {"100": 55720, "125": 69650},
        },
        "additional": {"100": 5680, "125": 7100},
    },
    "alaska": {
        "label": "Alaska",
        "thresholds": {
            2: {"100": 27050, "125": 33813},
            3: {"100": 34150, "125": 42688},
            4: {"100": 41250, "125": 51563},
            5: {"100": 48350, "125": 60438},
            6: {"100": 55450, "125": 69313},
            7: {"100": 62550, "125": 78188},
            8: {"100": 69650, "125": 87063},
        },
        "additional": {"100": 7100, "125": 8875},
    },
    "hawaii": {
        "label": "Hawaii",
        "thresholds": {
            2: {"100": 24890, "125": 31113},
            3: {"100": 31420, "125": 39275},
            4: {"100": 37950, "125": 47438},
            5: {"100": 44480, "125": 55600},
            6: {"100": 51010, "125": 63763},
            7: {"100": 57540, "125": 71925},
            8: {"100": 64070, "125": 80088},
        },
        "additional": {"100": 6530, "125": 8163},
    },
}


def i864p_region_for_state(state: str | None) -> Literal["contiguous", "alaska", "hawaii"] | None:
    if state is None:
        return None
    normalized = state.strip().upper()
    if normalized in I864P_REGION_BY_STATE:
        return I864P_REGION_BY_STATE[normalized]
    if normalized in I864P_CONTIGUOUS_STATES_AND_TERRITORIES:
        return "contiguous"
    return None


def i864p_required_income(
    household_size: int,
    *,
    region: Literal["contiguous", "alaska", "hawaii"] = "contiguous",
    active_duty_sponsoring_spouse_or_child: bool = False,
) -> int:
    if household_size < 2:
        household_size = 2
    column = "100" if active_duty_sponsoring_spouse_or_child else "125"
    region_table = I864P_GUIDELINES[region]
    if household_size <= 8:
        return int(region_table["thresholds"][household_size][column])
    return int(region_table["thresholds"][8][column]) + (
        (household_size - 8) * int(region_table["additional"][column])
    )
