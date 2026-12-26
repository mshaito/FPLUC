"""Dataset, grid and seven-class definitions shared by the application."""

GFP_COLLECTION = "projects/sat-io/open-datasets/GFPLAIN250"
USGS_LOOKUP = (
    "https://drive.google.com/file/d/1C_0bSvaPMj_7u3qhNitBQUb-F0mOPxRs/view?usp=drive_link"
)
NLCD_BASE = "https://www.mrlc.gov/downloads/sciweb1/shared/mrlc/data-bundles/"
CDS_URL = "https://cds.climate.copernicus.eu/api"
GRID_CRS = "EPSG:6933"  # Equal-area, usable globally between 86°S and 86°N.
GRID_SCALE = 250
GRID_RESOLUTIONS = (250, 300, 500, 1000)
MAX_ANALYSIS_CELLS = 2_000_000
MAX_UPLOAD_BYTES = 200 * 1024 * 1024
VERSION = "1.1"
NODATA_CHANGE = 255

SOURCES = {
    "USGS": (1941, 2000),
    "NLCD": (1985, 2025),
    "ESA": (1992, 2022),
    "Harmonized": (1900, 2100),
}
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
    "USGS": {
        1: 1, 2: 2, 3: 2, 4: 2, 5: 2, 6: 2, 7: 3, 8: 4, 9: 4,
        10: 4, 11: 5, 12: 5, 13: 6, 14: 5, 15: 7, 16: 7, 17: 1,
    },
    "NLCD": {
        11: 1, 12: 1, 21: 2, 22: 2, 23: 2, 24: 2, 31: 3,
        41: 4, 42: 4, 43: 4, 51: 5, 52: 5, 71: 5,
        81: 6, 82: 6, 90: 7, 95: 7,
    },
    "ESA": {
        10: 6, 11: 6, 12: 6, 20: 6, 30: 6, 40: 6,
        50: 4, 60: 4, 61: 4, 62: 4, 70: 4, 71: 4, 72: 4,
        80: 4, 81: 4, 82: 4, 90: 4, 100: 4,
        110: 5, 120: 5, 121: 5, 122: 5, 130: 5, 140: 5,
        150: 5, 151: 5, 152: 5, 153: 5, 160: 4, 170: 4,
        180: 7, 190: 2, 200: 3, 201: 3, 202: 3, 210: 1, 220: 1,
    },
}



RECLASS["Harmonized"] = {code: code for code in CLASS_NAMES}
