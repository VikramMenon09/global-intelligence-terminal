"""FIPS 10-4 / ISO tables (ARCHITECTURE.md section 2): GDELT codes differ from ISO in many places."""
from __future__ import annotations

import re
from collections import Counter

import pytest

from app.detect import countries
from app.detect.countries import (ISO3_INFO, country_name, find_countries, fips_to_iso3, is_iso3, iso2_to_iso3,
                                  iso_numeric)


@pytest.mark.parametrize("fips, iso3", [
    ("IR", "IRN"), ("CH", "CHN"), ("IS", "ISR"), ("NI", "NGA"), ("VM", "VNM"), ("UK", "GBR"), ("GM", "DEU"),
    ("SF", "ZAF"), ("JA", "JPN"), ("RS", "RUS"), ("AS", "AUS"), ("AU", "AUT"), ("SZ", "CHE"), ("EI", "IRL"),
    ("KS", "KOR"), ("KN", "PRK"),
    # more codes that differ from ISO 3166 alpha-2
    ("NG", "NER"), ("IZ", "IRQ"), ("UP", "UKR"), ("TU", "TUR"), ("SP", "ESP"), ("SU", "SDN"), ("OD", "SSD"),
    ("BM", "MMR"), ("LY", "LBY"), ("LE", "LBN"), ("SW", "SWE"), ("SN", "SGP"), ("PO", "PRT"), ("PK", "PAK"),
    ("IN", "IND"), ("ID", "IDN"), ("US", "USA"), ("EZ", "CZE"), ("WE", "PSE"), ("GZ", "PSE"),
])
def test_fips_to_iso3_for_the_confusing_codes(fips, iso3):
    assert fips_to_iso3(fips) == iso3


def test_fips_lookup_is_case_and_space_insensitive_and_never_guesses():
    assert fips_to_iso3(" ir ") == "IRN"
    assert fips_to_iso3("ZZ") is None
    assert fips_to_iso3("") is None
    assert fips_to_iso3(None) is None


@pytest.mark.parametrize("iso2, iso3", [("GB", "GBR"), ("DE", "DEU"), ("IR", "IRN"), ("CH", "CHE"), ("AU", "AUS"), ("AT", "AUT")])
def test_iso2_to_iso3(iso2, iso3):
    # note: ISO "CH" is Switzerland, FIPS "CH" is China
    assert iso2_to_iso3(iso2) == iso3
    assert iso2_to_iso3("XX") is None and iso2_to_iso3(None) is None


def _table_rows():
    return [line.split(" ", 4) for line in countries._TABLE.strip().splitlines()]


def test_table_has_no_duplicate_codes():
    rows = _table_rows()
    for idx, label in ((0, "iso3"), (1, "iso2"), (2, "numeric"), (3, "fips")):
        vals = [r[idx] for r in rows if r[idx] not in ("-", "---")]
        dupes = [v for v, n in Counter(vals).items() if n > 1]
        assert not dupes, f"duplicate {label} codes in the table: {dupes}"


def test_every_row_is_well_formed():
    rows = _table_rows()
    assert len(rows) >= 240
    for iso3, iso2, num, fips, name in rows:
        assert re.fullmatch(r"[A-Z]{3}", iso3), iso3
        assert re.fullmatch(r"[A-Z]{2}", iso2), (iso3, iso2)
        assert num == "---" or re.fullmatch(r"\d{3}", num), (iso3, num)
        assert fips == "-" or re.fullmatch(r"[A-Z]{2}", fips), (iso3, fips)
        assert name.strip()


def test_iso_num_is_a_three_character_zero_padded_string():
    for iso3, info in ISO3_INFO.items():
        num = info["iso_num"]
        if num is None:
            continue
        assert isinstance(num, str) and len(num) == 3 and num.isdigit(), (iso3, num)
    assert iso_numeric("AFG") == "004"
    assert iso_numeric("ALB") == "008"
    assert iso_numeric("IRN") == "364"
    assert iso_numeric("USA") == "840"
    assert iso_numeric("ZZZ") is None


def test_numeric_codes_match_the_world_atlas_ids_for_well_known_countries():
    # ISO 3166-1 numeric: Nigeria 566, China 156, Japan 392, Brazil 076
    assert (iso_numeric("NGA"), iso_numeric("CHN"), iso_numeric("JPN"), iso_numeric("BRA")) == ("566", "156", "392", "076")


def test_names_and_the_euro_area_pseudo_country():
    assert country_name("NGA") == "Nigeria"
    assert country_name("EMU") == "Euro area"
    assert country_name("QQQ") == "QQQ"
    assert is_iso3("NGA") and not is_iso3("EMU") and not is_iso3(None)


def test_every_fips_value_maps_to_a_known_iso3():
    assert set(countries.FIPS_TO_ISO3.values()) <= set(ISO3_INFO)


def test_find_countries_longest_name_wins_and_order_is_first_appearance():
    assert find_countries("Floods in South Sudan and Yemen") == ["SSD", "YEM"]
    assert find_countries("Sudan then Yemen then Sudan") == ["SDN", "YEM"]


def test_find_countries_is_case_sensitive_so_common_words_do_not_match():
    assert find_countries("a chad in jordan") == []
    assert find_countries("") == [] and find_countries(None) == []
