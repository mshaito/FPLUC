"""Shared scientific and application settings.

This file is the reference for dataset names, allowable years, grid spacings,
color-class identification numbers, resource limits and release number.
Changing these constants can affect every analysis. In particular, the
category numbers are arbitrary labels, not measures of urbanization or risk.
"""

# Use the officially cataloged image, not a mosaic of community-hosted tiles.
# The catalog specifies a band named "flood" with valid pixel value 0.
# The source validity mask distinguishes mapped floodplain from background.
GFP_ASSET = "IAHS/GFPLAIN250/v0"
GFP_LATITUDE_RANGE = (-56, 60)  # Catalog extent; not a guarantee of full coverage.
HIGH_FLOODPLAIN_PCT = 90.0  # Review threshold, not a scientific validity cutoff.
# Public sources of land cover data; no credentials belong in this file.
USGS_LOOKUP = (
    "https://drive.google.com/file/d/1C_0bSvaPMj_7u3qhNitBQUb-F0mOPxRs/view?usp=drive_link"
)
NLCD_BASE = "https://www.mrlc.gov/downloads/sciweb1/shared/mrlc/data-bundles/"
CDS_URL = "https://cds.climate.copernicus.eu/api"
# EPSG:6933 is an equal-area coordinate reference system. A 250 m cell
# covers 250 x 250 square meters (0.0625 km²), regardless of location.
GRID_CRS = "EPSG:6933"  # Equal-area, usable globally between 86°S and 86°N.
GRID_SCALE = 250
# Allow larger cells to reduce resource demands; not greater source accuracy.
GRID_RESOLUTIONS = (250, 300, 500, 1000)
# Shared Streamlit resources are finite, so cap input and grid sizes.
MAX_ANALYSIS_CELLS = 2_000_000
MAX_UPLOAD_BYTES = 200 * 1024 * 1024
VERSION = "1.1.2"
# Use an explicit missing/outside value distinct from the two change codes.
NODATA_CHANGE = 255

# The earliest and latest years supported by each product or class scheme.
SOURCES = {
    "USGS": (1941, 2000),
    "NLCD": (1985, 2025),
    "ESA": (1992, 2022),
    "Harmonized": (1900, 2100),
}
# These seven broad land cover labels are retained from the original tool.
CLASS_NAMES = {
    1: "Water / ice",
    2: "Developed",
    3: "Barren",
    4: "Forest",
    5: "Shrub / herbaceous",
    6: "Agriculture",
    7: "Wetlands",
}
# Map raw codes simultaneously (not by repeatedly modifying the same array).
RECLASS = {
    # Raw USGS product code -> common seven-class code.
    "USGS": {
        1: 1, 2: 2, 3: 2, 4: 2, 5: 2, 6: 2, 7: 3, 8: 4, 9: 4,
        10: 4, 11: 5, 12: 5, 13: 6, 14: 5, 15: 7, 16: 7, 17: 1,
    },
    # Raw NLCD categories, including developed intensity levels, are grouped.
    "NLCD": {
        11: 1, 12: 1, 21: 2, 22: 2, 23: 2, 24: 2, 31: 3,
        41: 4, 42: 4, 43: 4, 51: 5, 52: 5, 71: 5,
        81: 6, 82: 6, 90: 7, 95: 7,
    },
    # Raw ESA/C3S LCCS categories -> common seven-class groups.
    "ESA": {
        10: 6, 11: 6, 12: 6, 20: 6, 30: 6, 40: 6,
        50: 4, 60: 4, 61: 4, 62: 4, 70: 4, 71: 4, 72: 4,
        80: 4, 81: 4, 82: 4, 90: 4, 100: 4,
        110: 5, 120: 5, 121: 5, 122: 5, 130: 5, 140: 5,
        150: 5, 151: 5, 152: 5, 153: 5, 160: 4, 170: 4,
        180: 7, 190: 2, 200: 3, 201: 3, 202: 3, 210: 1, 220: 1,
    },
}



# An already harmonized input requires no changes to category labels.
RECLASS["Harmonized"] = {code: code for code in CLASS_NAMES}
