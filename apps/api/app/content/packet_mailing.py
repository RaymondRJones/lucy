"""USCIS lockbox mailing guidance for packets."""

from __future__ import annotations

from typing import Any

PACKET_MAILING_VERIFIED_ON = "2026-12-31"
PACKET_MAILING_SOURCE_LAST_REVIEWED = "2026-12-01"
PACKET_MAILING_SOURCE_URL = (
    "https://www.uscis.gov/forms/all-forms/"
    "uscis-lockbox-filing-locations-chart-for-certain-family-based-forms"
)
I130_FILING_ADDRESS_SOURCE_URL = "https://www.uscis.gov/i-130-addresses"
I765_FILING_ADDRESS_SOURCE_URL = "https://www.uscis.gov/i-765-addresses"
I131_FILING_ADDRESS_SOURCE_URL = "https://www.uscis.gov/i-131-addresses"
I485_FILING_ADDRESS_SOURCE_URL = (
    "https://www.uscis.gov/forms/all-forms/"
    "direct-filing-addresses-for-form-i-485-application-to-register-permanent-residence-or-adjust-status"
)
# Checked 2026-12-31 at PACKET_MAILING_SOURCE_URL. The Form I-130 and I-765 address pages send Forms I-130 and I-765 filed
# with a family-based Form I-485 to this chart.
LOCKBOX_ADDRESS_NOTE = (
    "USCIS changed the filing locations for family-based forms on Dec. 1, 2026. It accepts forms sent to a prior location "
    "only if they are postmarked on or before Jan. 4, 2027. Confirm this address on the live USCIS chart before mailing."
)

# "Last Reviewed/Updated" on each address page, verified 2026-12-31. A change means addresses need rechecking.
ADDRESS_SOURCES_LAST_REVIEWED = {
    PACKET_MAILING_SOURCE_URL: PACKET_MAILING_SOURCE_LAST_REVIEWED,
    I130_FILING_ADDRESS_SOURCE_URL: "2026-11-10",
    I765_FILING_ADDRESS_SOURCE_URL: "2026-12-29",
    I131_FILING_ADDRESS_SOURCE_URL: "2026-12-15",
    I485_FILING_ADDRESS_SOURCE_URL: "2026-11-10",
}

LOCATION_LABELS = {
    "AL": "Alabama",
    "AK": "Alaska",
    "AS": "American Samoa",
    "AZ": "Arizona",
    "AR": "Arkansas",
    # Military mail codes, labeled as the USCIS chart prints them.
    "AA": "Armed Forces \u2013 America",
    "AE": "Armed Forces \u2013 Europe",
    "AP": "Armed Forces \u2013 Pacific",
    "CA": "California",
    "CO": "Colorado",
    "CT": "Connecticut",
    "DE": "Delaware",
    "DC": "District of Columbia",
    "FL": "Florida",
    "GA": "Georgia",
    "GU": "Guam",
    "HI": "Hawaii",
    "ID": "Idaho",
    "IL": "Illinois",
    "IN": "Indiana",
    "IA": "Iowa",
    "KS": "Kansas",
    "KY": "Kentucky",
    "LA": "Louisiana",
    "ME": "Maine",
    "MH": "Marshall Islands",
    "MD": "Maryland",
    "MA": "Massachusetts",
    "MI": "Michigan",
    "FM": "Micronesia",
    "MN": "Minnesota",
    "MS": "Mississippi",
    "MO": "Missouri",
    "MT": "Montana",
    "NE": "Nebraska",
    "NV": "Nevada",
    "NH": "New Hampshire",
    "NJ": "New Jersey",
    "NM": "New Mexico",
    "NY": "New York",
    "NC": "North Carolina",
    "ND": "North Dakota",
    "MP": "Commonwealth of the Northern Mariana Islands",
    "OH": "Ohio",
    "OK": "Oklahoma",
    "OR": "Oregon",
    "PW": "Palau",
    "PA": "Pennsylvania",
    "PR": "Puerto Rico",
    "RI": "Rhode Island",
    "SC": "South Carolina",
    "SD": "South Dakota",
    "TN": "Tennessee",
    "TX": "Texas",
    "UT": "Utah",
    "VT": "Vermont",
    "VI": "U.S. Virgin Islands",
    "VA": "Virginia",
    "WA": "Washington",
    "WV": "West Virginia",
    "WI": "Wisconsin",
    "WY": "Wyoming",
}

LOCATION_ALIASES = {
    label.lower(): code for code, label in LOCATION_LABELS.items()
}
LOCATION_ALIASES.update(
    {
        "northern mariana islands": "MP",
        "commonwealth of northern mariana islands": "MP",
        "cnmi": "MP",
        "us virgin islands": "VI",
        "u.s. virgin islands": "VI",
        "virgin islands": "VI",
        "washington dc": "DC",
        "washington, dc": "DC",
    }
)

LOCKBOXES: dict[str, dict[str, Any]] = {
    "dallas": {
        "lockbox": "USCIS Dallas Lockbox",
        "usps_address_lines": [
            "USCIS",
            "Attn: AOS",
            "P.O. Box 650288",
            "Dallas, TX 75265-0288",
        ],
        "private_carrier_address_lines": [
            "USCIS",
            "Attn: AOS (Box 650288)",
            "2501 S. State Hwy. 121 Business",
            "Suite 400",
            "Lewisville, TX 75067-8003",
        ],
    },
    "phoenix": {
        "lockbox": "USCIS Phoenix Lockbox",
        "usps_address_lines": [
            "USCIS",
            "Attn: AOS",
            "P.O. Box 20500",
            "Phoenix, AZ 85036-0500",
        ],
        "private_carrier_address_lines": [
            "USCIS",
            "Attn: AOS (Box 20500)",
            "2108 E. Elliot Rd.",
            "Tempe, AZ 85284-1806",
        ],
    },
    "chicago": {
        "lockbox": "USCIS Chicago Lockbox",
        "usps_address_lines": [
            "USCIS",
            "Attn: AOS",
            "P.O. Box 805887",
            "Chicago, IL 60680",
        ],
        "private_carrier_address_lines": [
            "USCIS",
            "Attn: AOS (Box 805887)",
            "131 S. Dearborn St., 3rd Floor",
            "Chicago, IL 60603-5517",
        ],
    },
}

# In the chart's order, which the daily check compares word for word.
LOCKBOX_BY_LOCATION = {
    "GA": "dallas",
    "MS": "dallas",
    "TX": "dallas",
    "VA": "dallas",
    "WV": "dallas",
    "AL": "phoenix",
    "AK": "phoenix",
    "AZ": "phoenix",
    "AR": "phoenix",
    "CO": "phoenix",
    "HI": "phoenix",
    "ID": "phoenix",
    "KS": "phoenix",
    "KY": "phoenix",
    "LA": "phoenix",
    "MT": "phoenix",
    "NE": "phoenix",
    "NV": "phoenix",
    "NM": "phoenix",
    "NY": "phoenix",
    "ND": "phoenix",
    "OK": "phoenix",
    "OR": "phoenix",
    "SD": "phoenix",
    "TN": "phoenix",
    "UT": "phoenix",
    "WA": "phoenix",
    "WY": "phoenix",
    "AS": "chicago",
    "AA": "chicago",
    "AE": "chicago",
    "AP": "chicago",
    "CA": "chicago",
    "MP": "chicago",
    "CT": "chicago",
    "DE": "chicago",
    "DC": "chicago",
    "FL": "chicago",
    "GU": "chicago",
    "IL": "chicago",
    "IN": "chicago",
    "IA": "chicago",
    "ME": "chicago",
    "MH": "chicago",
    "MD": "chicago",
    "MA": "chicago",
    "MI": "chicago",
    "FM": "chicago",
    "MN": "chicago",
    "MO": "chicago",
    "NH": "chicago",
    "NJ": "chicago",
    "NC": "chicago",
    "OH": "chicago",
    "PW": "chicago",
    "PA": "chicago",
    "PR": "chicago",
    "RI": "chicago",
    "SC": "chicago",
    "VI": "chicago",
    "VT": "chicago",
    "WI": "chicago",
}

PRIVATE_CARRIER_VALUES = {"private", "fedex", "ups", "dhl", "carrier"}


def normalize_mailing_location(value: str | None) -> str | None:
    if value is None:
        return None
    raw = value.strip()
    if not raw:
        return None
    upper = raw.upper()
    if upper in LOCATION_LABELS:
        return upper
    return LOCATION_ALIASES.get(" ".join(raw.lower().split()))


def mailing_recommendation_for_location(value: str | None, carrier: str = "usps") -> dict[str, Any] | None:
    location_code = normalize_mailing_location(value)
    if location_code is None:
        return None
    lockbox_key = LOCKBOX_BY_LOCATION.get(location_code)
    if lockbox_key is None:
        return None

    lockbox = LOCKBOXES[lockbox_key]
    carrier_key = "private" if carrier.lower() in PRIVATE_CARRIER_VALUES else "usps"
    address_key = "private_carrier_address_lines" if carrier_key == "private" else "usps_address_lines"
    return {
        "location_code": location_code,
        "location_label": LOCATION_LABELS[location_code],
        "carrier": carrier_key,
        "lockbox": lockbox["lockbox"],
        "address_lines": lockbox[address_key],
        "usps_address_lines": lockbox["usps_address_lines"],
        "private_carrier_address_lines": lockbox["private_carrier_address_lines"],
        "source_url": PACKET_MAILING_SOURCE_URL,
        "related_source_urls": [
            I485_FILING_ADDRESS_SOURCE_URL,
            I130_FILING_ADDRESS_SOURCE_URL,
            I765_FILING_ADDRESS_SOURCE_URL,
            I131_FILING_ADDRESS_SOURCE_URL,
        ],
        "source_last_reviewed": PACKET_MAILING_SOURCE_LAST_REVIEWED,
        "verified_on": PACKET_MAILING_VERIFIED_ON,
        "note": (
            "For family-based Forms I-130, I-131, I-485, I-765, I-824, or I-864, "
            "USCIS routes the packet by where the filer lives and the delivery method. "
            "The separate addresses USCIS lists for Form I-130 filed alone do not apply to this packet. "
            f"{LOCKBOX_ADDRESS_NOTE}"
        ),
    }
