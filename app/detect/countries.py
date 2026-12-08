"""Country code tables: FIPS 10-4 -> ISO3, ISO2 -> ISO3, ISO3 -> name and ISO numeric.

Pure data and pure functions, no I/O.

GDELT uses FIPS 10-4 two-letter codes (for example IR = Iran, CH = China,
NI = Nigeria, VM = Vietnam), which differ from ISO 3166 in many places.
Unknown FIPS codes return None and are never guessed.

ISO numeric codes are zero-padded 3-digit strings so they match the `id`
property of the world-atlas topojson. Kosovo has no ISO numeric code (and no
id in world-atlas), so its `iso_num` is None.
"""
from __future__ import annotations

import re

# iso3 iso2 numeric fips name   ("-" = none)
_TABLE = """
AFG AF 004 AF Afghanistan
ALA AX 248 - Åland Islands
ALB AL 008 AL Albania
DZA DZ 012 AG Algeria
ASM AS 016 AQ American Samoa
AND AD 020 AN Andorra
AGO AO 024 AO Angola
AIA AI 660 AV Anguilla
ATA AQ 010 AY Antarctica
ATG AG 028 AC Antigua and Barbuda
ARG AR 032 AR Argentina
ARM AM 051 AM Armenia
ABW AW 533 AA Aruba
AUS AU 036 AS Australia
AUT AT 040 AU Austria
AZE AZ 031 AJ Azerbaijan
BHS BS 044 BF Bahamas
BHR BH 048 BA Bahrain
BGD BD 050 BG Bangladesh
BRB BB 052 BB Barbados
BLR BY 112 BO Belarus
BEL BE 056 BE Belgium
BLZ BZ 084 BH Belize
BEN BJ 204 BN Benin
BMU BM 060 BD Bermuda
BTN BT 064 BT Bhutan
BOL BO 068 BL Bolivia
BES BQ 535 - Caribbean Netherlands
BIH BA 070 BK Bosnia and Herzegovina
BWA BW 072 BC Botswana
BVT BV 074 BV Bouvet Island
BRA BR 076 BR Brazil
IOT IO 086 IO British Indian Ocean Territory
BRN BN 096 BX Brunei
BGR BG 100 BU Bulgaria
BFA BF 854 UV Burkina Faso
BDI BI 108 BY Burundi
CPV CV 132 CV Cabo Verde
KHM KH 116 CB Cambodia
CMR CM 120 CM Cameroon
CAN CA 124 CA Canada
CYM KY 136 CJ Cayman Islands
CAF CF 140 CT Central African Republic
TCD TD 148 CD Chad
CHL CL 152 CI Chile
CHN CN 156 CH China
CXR CX 162 KT Christmas Island
CCK CC 166 CK Cocos (Keeling) Islands
COL CO 170 CO Colombia
COM KM 174 CN Comoros
COG CG 178 CF Republic of the Congo
COD CD 180 CG DR Congo
COK CK 184 CW Cook Islands
CRI CR 188 CS Costa Rica
CIV CI 384 IV Côte d'Ivoire
HRV HR 191 HR Croatia
CUB CU 192 CU Cuba
CUW CW 531 UC Curaçao
CYP CY 196 CY Cyprus
CZE CZ 203 EZ Czechia
DNK DK 208 DA Denmark
DJI DJ 262 DJ Djibouti
DMA DM 212 DO Dominica
DOM DO 214 DR Dominican Republic
ECU EC 218 EC Ecuador
EGY EG 818 EG Egypt
SLV SV 222 ES El Salvador
GNQ GQ 226 EK Equatorial Guinea
ERI ER 232 ER Eritrea
EST EE 233 EN Estonia
SWZ SZ 748 WZ Eswatini
ETH ET 231 ET Ethiopia
FLK FK 238 FK Falkland Islands
FRO FO 234 FO Faroe Islands
FJI FJ 242 FJ Fiji
FIN FI 246 FI Finland
FRA FR 250 FR France
GUF GF 254 FG French Guiana
PYF PF 258 FP French Polynesia
ATF TF 260 FS French Southern Territories
GAB GA 266 GB Gabon
GMB GM 270 GA Gambia
GEO GE 268 GG Georgia
DEU DE 276 GM Germany
GHA GH 288 GH Ghana
GIB GI 292 GI Gibraltar
GRC GR 300 GR Greece
GRL GL 304 GL Greenland
GRD GD 308 GJ Grenada
GLP GP 312 GP Guadeloupe
GUM GU 316 GQ Guam
GTM GT 320 GT Guatemala
GGY GG 831 GK Guernsey
GIN GN 324 GV Guinea
GNB GW 624 PU Guinea-Bissau
GUY GY 328 GY Guyana
HTI HT 332 HA Haiti
HMD HM 334 HM Heard Island and McDonald Islands
VAT VA 336 VT Vatican City
HND HN 340 HO Honduras
HKG HK 344 HK Hong Kong
HUN HU 348 HU Hungary
ISL IS 352 IC Iceland
IND IN 356 IN India
IDN ID 360 ID Indonesia
IRN IR 364 IR Iran
IRQ IQ 368 IZ Iraq
IRL IE 372 EI Ireland
IMN IM 833 IM Isle of Man
ISR IL 376 IS Israel
ITA IT 380 IT Italy
JAM JM 388 JM Jamaica
JPN JP 392 JA Japan
JEY JE 832 JE Jersey
JOR JO 400 JO Jordan
KAZ KZ 398 KZ Kazakhstan
KEN KE 404 KE Kenya
KIR KI 296 KR Kiribati
PRK KP 408 KN North Korea
KOR KR 410 KS South Korea
XKX XK --- KV Kosovo
KWT KW 414 KU Kuwait
KGZ KG 417 KG Kyrgyzstan
LAO LA 418 LA Laos
LVA LV 428 LG Latvia
LBN LB 422 LE Lebanon
LSO LS 426 LT Lesotho
LBR LR 430 LI Liberia
LBY LY 434 LY Libya
LIE LI 438 LS Liechtenstein
LTU LT 440 LH Lithuania
LUX LU 442 LU Luxembourg
MAC MO 446 MC Macau
MDG MG 450 MA Madagascar
MWI MW 454 MI Malawi
MYS MY 458 MY Malaysia
MDV MV 462 MV Maldives
MLI ML 466 ML Mali
MLT MT 470 MT Malta
MHL MH 584 RM Marshall Islands
MTQ MQ 474 MB Martinique
MRT MR 478 MR Mauritania
MUS MU 480 MP Mauritius
MYT YT 175 MF Mayotte
MEX MX 484 MX Mexico
FSM FM 583 FM Micronesia
MDA MD 498 MD Moldova
MCO MC 492 MN Monaco
MNG MN 496 MG Mongolia
MNE ME 499 MJ Montenegro
MSR MS 500 MH Montserrat
MAR MA 504 MO Morocco
MOZ MZ 508 MZ Mozambique
MMR MM 104 BM Myanmar
NAM NA 516 WA Namibia
NRU NR 520 NR Nauru
NPL NP 524 NP Nepal
NLD NL 528 NL Netherlands
NCL NC 540 NC New Caledonia
NZL NZ 554 NZ New Zealand
NIC NI 558 NU Nicaragua
NER NE 562 NG Niger
NGA NG 566 NI Nigeria
NIU NU 570 NE Niue
NFK NF 574 NF Norfolk Island
MKD MK 807 MK North Macedonia
MNP MP 580 CQ Northern Mariana Islands
NOR NO 578 NO Norway
OMN OM 512 MU Oman
PAK PK 586 PK Pakistan
PLW PW 585 PS Palau
PSE PS 275 GZ Palestine
PAN PA 591 PM Panama
PNG PG 598 PP Papua New Guinea
PRY PY 600 PA Paraguay
PER PE 604 PE Peru
PHL PH 608 RP Philippines
PCN PN 612 PC Pitcairn Islands
POL PL 616 PL Poland
PRT PT 620 PO Portugal
PRI PR 630 RQ Puerto Rico
QAT QA 634 QA Qatar
REU RE 638 RE Réunion
ROU RO 642 RO Romania
RUS RU 643 RS Russia
RWA RW 646 RW Rwanda
BLM BL 652 TB Saint Barthélemy
SHN SH 654 SH Saint Helena
KNA KN 659 SC Saint Kitts and Nevis
LCA LC 662 ST Saint Lucia
MAF MF 663 RN Saint Martin
SPM PM 666 SB Saint Pierre and Miquelon
VCT VC 670 VC Saint Vincent and the Grenadines
WSM WS 882 WS Samoa
SMR SM 674 SM San Marino
STP ST 678 TP São Tomé and Príncipe
SAU SA 682 SA Saudi Arabia
SEN SN 686 SG Senegal
SRB RS 688 RI Serbia
SYC SC 690 SE Seychelles
SLE SL 694 SL Sierra Leone
SGP SG 702 SN Singapore
SXM SX 534 NN Sint Maarten
SVK SK 703 LO Slovakia
SVN SI 705 SI Slovenia
SLB SB 090 BP Solomon Islands
SOM SO 706 SO Somalia
ZAF ZA 710 SF South Africa
SGS GS 239 SX South Georgia and the South Sandwich Islands
SSD SS 728 OD South Sudan
ESP ES 724 SP Spain
LKA LK 144 CE Sri Lanka
SDN SD 729 SU Sudan
SUR SR 740 NS Suriname
SJM SJ 744 SV Svalbard and Jan Mayen
SWE SE 752 SW Sweden
CHE CH 756 SZ Switzerland
SYR SY 760 SY Syria
TWN TW 158 TW Taiwan
TJK TJ 762 TI Tajikistan
TZA TZ 834 TZ Tanzania
THA TH 764 TH Thailand
TLS TL 626 TT Timor-Leste
TGO TG 768 TO Togo
TKL TK 772 TL Tokelau
TON TO 776 TN Tonga
TTO TT 780 TD Trinidad and Tobago
TUN TN 788 TS Tunisia
TUR TR 792 TU Turkey
TKM TM 795 TX Turkmenistan
TCA TC 796 TK Turks and Caicos Islands
TUV TV 798 TV Tuvalu
UGA UG 800 UG Uganda
UKR UA 804 UP Ukraine
ARE AE 784 AE United Arab Emirates
GBR GB 826 UK United Kingdom
USA US 840 US United States
UMI UM 581 - U.S. Minor Outlying Islands
URY UY 858 UY Uruguay
UZB UZ 860 UZ Uzbekistan
VUT VU 548 NH Vanuatu
VEN VE 862 VE Venezuela
VNM VN 704 VM Vietnam
VGB VG 092 VI British Virgin Islands
VIR VI 850 VQ U.S. Virgin Islands
WLF WF 876 WF Wallis and Futuna
ESH EH 732 WI Western Sahara
YEM YE 887 YM Yemen
ZMB ZM 894 ZA Zambia
ZWE ZW 716 ZI Zimbabwe
"""

# Extra FIPS codes that map onto an ISO3 already in the table.
_EXTRA_FIPS = {
    "WE": "PSE",  # West Bank
    "GZ": "PSE",  # Gaza Strip
    "JN": "SJM",  # Jan Mayen
}

ISO3_INFO: dict[str, dict] = {}
FIPS_TO_ISO3: dict[str, str] = {}
ISO2_TO_ISO3: dict[str, str] = {}

for _line in _TABLE.strip().splitlines():
    _iso3, _iso2, _num, _fips, _name = _line.split(" ", 4)
    ISO3_INFO[_iso3] = {
        "iso3": _iso3,
        "iso2": _iso2,
        "iso_num": None if _num == "---" else _num,
        "fips": None if _fips == "-" else _fips,
        "name": _name,
    }
    ISO2_TO_ISO3[_iso2] = _iso3
    if _fips != "-":
        FIPS_TO_ISO3[_fips] = _iso3
FIPS_TO_ISO3.update(_EXTRA_FIPS)

# Pseudo-country used for euro-area indicators (not a real ISO3).
EMU = "EMU"
EXTRA_NAMES = {EMU: "Euro area"}


def fips_to_iso3(code: str | None) -> str | None:
    """FIPS 10-4 two-letter code -> ISO3, or None when unknown (never guessed)."""
    if not code:
        return None
    return FIPS_TO_ISO3.get(code.strip().upper())


def iso2_to_iso3(code: str | None) -> str | None:
    if not code:
        return None
    return ISO2_TO_ISO3.get(code.strip().upper())


def is_iso3(code: str | None) -> bool:
    return bool(code) and code in ISO3_INFO


def country_name(iso3: str) -> str:
    info = ISO3_INFO.get(iso3)
    if info:
        return info["name"]
    return EXTRA_NAMES.get(iso3, iso3)


def iso_numeric(iso3: str) -> str | None:
    info = ISO3_INFO.get(iso3)
    return info["iso_num"] if info else None


# ---------------------------------------------------------------- name matching

# Names that are also ordinary English words or US states: matching them in
# free text would create false tags, so they are only matched via explicit aliases.
_AMBIGUOUS = {"GEO", "JEY", "BES", "UMI", "ALA", "CUW"}

_ALIASES = {
    "Russian Federation": "RUS",
    "United States of America": "USA",
    "U.S.": "USA",
    "USA": "USA",
    "UK": "GBR",
    "U.K.": "GBR",
    "Britain": "GBR",
    "Great Britain": "GBR",
    "UAE": "ARE",
    "Republic of Korea": "KOR",
    "Democratic People's Republic of Korea": "PRK",
    "DPRK": "PRK",
    "Democratic Republic of the Congo": "COD",
    "DR Congo": "COD",
    "DRC": "COD",
    "Congo-Brazzaville": "COG",
    "Türkiye": "TUR",
    "Turkiye": "TUR",
    "Cote d'Ivoire": "CIV",
    "Ivory Coast": "CIV",
    "Czech Republic": "CZE",
    "Burma": "MMR",
    "East Timor": "TLS",
    "Swaziland": "SWZ",
    "Syrian Arab Republic": "SYR",
    "Viet Nam": "VNM",
    "Cape Verde": "CPV",
    "Occupied Palestinian Territory": "PSE",
    "State of Palestine": "PSE",
    "Palestinian": "PSE",
    "Gaza": "PSE",
    "West Bank": "PSE",
    "Holy See": "VAT",
    "Macedonia": "MKD",
    "Macao": "MAC",
    "Iran (Islamic Republic of)": "IRN",
    "United Republic of Tanzania": "TZA",
    "Republic of Moldova": "MDA",
    "Georgia (country)": "GEO",
    "Falklands": "FLK",
    "Timor Leste": "TLS",
    "Bahamas, The": "BHS",
}

_NAME_TO_ISO3: dict[str, str] = {}
for _iso, _info in ISO3_INFO.items():
    if _iso in _AMBIGUOUS:
        continue
    _NAME_TO_ISO3[_info["name"]] = _iso
_NAME_TO_ISO3.update(_ALIASES)
# "Congo" alone is ambiguous (two countries) and is deliberately not matched.

_NAME_RE = re.compile(
    r"(?<![\w])(?:"
    + "|".join(re.escape(n) for n in sorted(_NAME_TO_ISO3, key=lambda s: (-len(s), s)))
    + r")(?![\w])"
)


# Longer place names that contain a country name but are not that country.
_SUPPRESS_RE = re.compile(
    r"Northern Ireland|New Mexico|Gulf of Mexico|New Jersey|(?<!Papua )New Guinea|South Georgia|Niger Delta"
)
# Names that are also common personal names: skip when they look like one.
_PERSON_RISK = {"Chad", "Jordan", "Georgia", "Jersey"}
_CAP_WORD_AFTER = re.compile(r"[ ]+([A-Z][a-z]+)")
_CAP_WORD_BEFORE = re.compile(r"([A-Z][a-z]+)[ ]+$")


def find_countries(text: str | None) -> list[str]:
    """ISO3 codes whose English names appear in `text`, in order of first appearance.

    Conservative on purpose: case-sensitive, longest name wins at a position, matches inside
    longer place names (Northern Ireland, New Mexico, ...) are ignored, and a few names that are
    also personal names (Chad, Jordan) are skipped when next to another capitalised word that is
    not itself a country ("Chad Smith", "Michael Jordan", but "Chad Sudan border" keeps Chad).
    When unsure it does not tag.
    """
    if not text:
        return []
    blocked = [m.span() for m in _SUPPRESS_RE.finditer(text)]
    seen: list[str] = []
    for m in _NAME_RE.finditer(text):
        name = m.group(0)
        if any(a < m.end() and m.start() < b for a, b in blocked):
            continue  # inside a longer place name such as "New Mexico"
        if name in _PERSON_RISK:
            nxt = _CAP_WORD_AFTER.match(text, m.end())
            if nxt and not _NAME_RE.match(text, nxt.start(1)):
                continue
            prv = _CAP_WORD_BEFORE.search(text[: m.start()])
            if prv and prv.group(1) not in _NAME_TO_ISO3 and prv.group(1) not in ("The", "In", "At", "Of", "And"):
                continue
        iso = _NAME_TO_ISO3[name]
        if iso not in seen:
            seen.append(iso)
    return seen
