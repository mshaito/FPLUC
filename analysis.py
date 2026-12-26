"""Scientific calculations and geographic raster processing.

A raster is a grid of cells. A GeoTIFF is a raster file that also stores its
location and coordinate system. A mask is a grid of yes/no values that selects
cells. The seven land cover classes are labels, not ordered risk levels.
This module turns the study boundary and input rasters into comparable
equal-area cells, computes areas and land cover transitions, and writes GIS
data. It contains no user-interface code. See CODE_GUIDE.md for a reading path.
"""

from __future__ import annotations

# Standard libraries handle files, ZIP archives and isolated temporary folders.
import io
import zipfile
import shutil
import tempfile
from pathlib import Path

# GeoPandas stores geographic features; NumPy handles grids; Pandas handles
# tables; Rasterio and Shapely handle raster projections and polygons.
import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from rasterio.features import geometry_mask, shapes
from rasterio.warp import Resampling
from rasterio.vrt import WarpedVRT
from shapely.geometry import mapping, box

from config import (
    GRID_CRS, GRID_SCALE, GRID_RESOLUTIONS, MAX_ANALYSIS_CELLS,
    MAX_UPLOAD_BYTES, NODATA_CHANGE, CLASS_NAMES, RECLASS, SOURCES, GFP_LATITUDE_RANGE,
)


def normalized_aoi(gdf):
    """Dissolve all valid polygon features into a WGS84 study area."""
    # Empty or unlocated boundary files cannot be used for geographic analysis.
    if gdf.empty:
        raise ValueError("The boundary contains no features.")
    if gdf.crs is None:
        raise ValueError("The boundary has no coordinate reference system. Supply its .prj file.")
    # Convert every input boundary to the same longitude/latitude system
    # (WGS84) before storing it.
    gdf = gdf.to_crs("EPSG:4326")
    gdf = gdf.loc[gdf.geometry.notna() & ~gdf.geometry.is_empty].copy()
    if gdf.empty or not gdf.geometry.geom_type.isin(["Polygon", "MultiPolygon"]).all():
        raise ValueError("The study boundary must contain polygon or multipolygon features.")
    if not gdf.geometry.is_valid.all():
        raise ValueError("The boundary contains invalid geometry. Repair it in a GIS and upload again.")
    # Merge the uploaded features into one study geometry so overlaps are
    # not counted twice.
    geom = gdf.geometry.union_all()
    west, south, east, north = geom.bounds
    if not (-180 <= west < east <= 180 and -86 <= south < north <= 86):
        raise ValueError("This analysis requires a valid boundary within 86°S and 86°N.")
    if east - west > 180:
        raise ValueError("Boundaries crossing the antimeridian must be split into separate studies.")
    if not geom.is_valid or geom.is_empty or geom.area <= 0:
        raise ValueError("The dissolved boundary is not a valid area.")
    return gpd.GeoDataFrame({"name": ["Study area"]}, geometry=[geom], crs="EPSG:4326")


def load_uploaded_aoi(uploads):
    """Read a capped shapefile ZIP, complete shapefile parts or one GeoJSON."""
    # Prevent huge inputs from exhausting the shared service's resources.
    if sum(u.size for u in uploads) > MAX_UPLOAD_BYTES:
        raise ValueError("Combined boundary uploads exceed 200 MB.")
    with tempfile.TemporaryDirectory(prefix="fpluc_aoi_") as temp:
        root = Path(temp)
        if len(uploads) == 1 and uploads[0].name.lower().endswith(".zip"):
            extensions = (".shp", ".dbf", ".shx", ".prj", ".cpg", ".fix", ".qix", ".sbn", ".sbx", ".shp.xml")
            # Extract only the necessary shapefile parts; discard directory
            # paths inside the archive to prevent writing elsewhere.
            with zipfile.ZipFile(io.BytesIO(uploads[0].getvalue())) as archive:
                selected = [m for m in archive.infolist() if not m.is_dir()
                            and Path(m.filename).name.lower().endswith(extensions)]
                if len(selected) > 50 or sum(m.file_size for m in selected) > MAX_UPLOAD_BYTES:
                    raise ValueError("The expanded shapefile archive exceeds the safe upload limits.")
                seen = set()
                for member in selected:
                    name = Path(member.filename).name
                    if name.lower() in seen:
                        raise ValueError("The ZIP contains duplicate shapefile component names.")
                    seen.add(name.lower())
                    with archive.open(member) as src, (root / name).open("wb") as dst:
                        shutil.copyfileobj(src, dst)
        else:
            seen = set()
            for uploaded in uploads:
                name = Path(uploaded.name).name
                if name.lower() in seen:
                    raise ValueError("Duplicate boundary component names.")
                seen.add(name.lower())
                (root / name).write_bytes(uploaded.getvalue())
        # Require one boundary dataset, not multiple unrelated files.
        candidates = [p for p in root.iterdir() if p.suffix.lower() in (".shp", ".geojson", ".json")]
        if len(candidates) != 1:
            raise ValueError("Upload exactly one complete shapefile or one GeoJSON file.")
        path = candidates[0]
        if path.suffix.lower() == ".shp":
            parts = {p.name.lower() for p in root.iterdir()}
            missing = [ext for ext in (".dbf", ".shx", ".prj") if (path.stem + ext).lower() not in parts]
            if missing:
                raise ValueError("Missing shapefile components: " + ", ".join(missing))
        return normalized_aoi(gpd.read_file(path))


def validate_selection(aoi, source, start, end, resolution, local=False):
    """Fail before remote retrieval for invalid dates, areas and analysis sizes."""
    if source not in SOURCES:
        raise ValueError("Select a valid land cover dataset or local class scheme.")
    # Verify both years fall in the available range and occur in time order.
    low, high = SOURCES[source]
    if not low <= start < end <= high:
        raise ValueError(f"Select two ordered years between {low} and {high}.")
    if not local and (aoi.total_bounds[1] < GFP_LATITUDE_RANGE[0] or aoi.total_bounds[3] > GFP_LATITUDE_RANGE[1]):
        raise ValueError("Online GFPLAIN is cataloged between 56°S and 60°N. Use local rasters outside this extent.")
    if not local and source == "Harmonized":
        raise ValueError("The harmonized class scheme is only available for local GeoTIFFs.")
    if not local and source in ("USGS", "NLCD"):
        # Conservative bounding box, not an official jurisdiction boundary. The
        # valid-pixel coverage test determines actual coverage after retrieval.
        if not box(-126, 23, -65, 51).covers(aoi.geometry.iloc[0]):
            raise ValueError("USGS and Annual NLCD online products require an area in or near the conterminous United States. Select ESA or use local data elsewhere.")
    return build_grid(aoi, resolution)


def build_grid(aoi, resolution=GRID_SCALE):
    """Snap a meter-based EPSG:6933 target grid outward to its global lattice."""
    if resolution not in GRID_RESOLUTIONS:
        raise ValueError("Choose one of the available analysis grid resolutions.")
    # The equal-area coordinate system uses meters. Snapping to a consistent
    # global lattice makes different studies reproducible at the same spacing.
    projected = aoi.to_crs(GRID_CRS)
    xmin, ymin, xmax, ymax = projected.total_bounds
    # Round outward so the grid covers the full study polygon.
    left = float(np.floor(xmin / resolution) * resolution)
    right = float(np.ceil(xmax / resolution) * resolution)
    bottom = float(np.floor(ymin / resolution) * resolution)
    top = float(np.ceil(ymax / resolution) * resolution)
    width = max(1, int(round((right - left) / resolution)))
    height = max(1, int(round((top - bottom) / resolution)))
    if width > 9900 or height > 9900 or width * height > MAX_ANALYSIS_CELLS:
        raise ValueError(
            "This boundary is too large for the selected grid. Choose a smaller area or coarser resolution."
        )
    return {
        "crs": rasterio.crs.CRS.from_string(GRID_CRS),
        "transform": rasterio.transform.from_origin(left, top, resolution, resolution),
        "width": width, "height": height, "resolution_m": resolution,
    }


def inside_mask(aoi, grid):
    """Include cells whose centers fall inside the projected study area."""
    # Select only cells whose centers fall inside the boundary. A cell
    # crossing the boundary is counted as a whole cell or excluded.
    geom = aoi.to_crs(grid["crs"]).geometry.iloc[0]
    return geometry_mask(
        [mapping(geom)], transform=grid["transform"],
        out_shape=(grid["height"], grid["width"]), invert=True,
    )


def _aligned_values(path, grid):
    """Warp only the requested grid; preserve categorical codes and nodata."""
    # Read spatial metadata before attempting alignment. A raster without
    # geographic coordinates cannot be safely compared.
    with rasterio.open(path) as src:
        if src.crs is None:
            raise ValueError("A source GeoTIFF has no CRS; use a properly georeferenced raster.")
        if src.count != 1:
            raise ValueError("Each source GeoTIFF must contain exactly one categorical raster band.")
        # WarpedVRT limits reading to the target footprint without loading a
        # national raster into RAM. A NaN destination separates nodata from
        # valid zero codes in user-supplied binary rasters.
        with WarpedVRT(
            src, crs=grid["crs"], transform=grid["transform"],
            width=grid["width"], height=grid["height"],
            dtype="float64", src_nodata=None, nodata=np.nan, resampling=Resampling.nearest,
            warp_mem_limit=64,
        ) as vrt:
            raw = vrt.read(1, masked=True).filled(np.nan)
        # Honor both the internal mask and the declared nodata value. GDAL
        # otherwise prioritizes declared nodata over a separate valid-data mask.
        if src.nodata is not None:
            raw[raw == src.nodata] = np.nan
    # Fractional values are incompatible with the discrete category codes.
    # Missing data (NaN) is handled separately from actual values.
    finite = np.isfinite(raw)
    if np.any(finite & (raw != np.rint(raw))):
        raise ValueError("Raster contains fractional values. Supply a categorical land cover (or binary floodplain) GeoTIFF, not impervious percentages or continuous data.")
    return raw


def local_floodplain(path, aoi, grid, *, allow_empty=False):
    """Read an explicitly binary floodplain mask (1=floodplain, 0=other)."""
    raw = _aligned_values(path, grid)
    inside = inside_mask(aoi, grid)
    finite = np.isfinite(raw) & inside
    if np.any(finite & ~np.isin(raw, [0, 1])):
        raise ValueError("Local floodplain raster must have values 0 and 1 only, apart from declared nodata.")
    # Map only valid 1-valued cells inside the study boundary as floodplain.
    flood = (inside & (raw == 1)).astype(np.uint8)
    if not inside.any():
        raise ValueError("The selected boundary contains no analysis cell centers. Draw a larger boundary.")
    if not flood.any() and not allow_empty:
        raise ValueError("No local floodplain cells with value 1 were found in the study area.")
    return flood, {
        **grid, "floodplain_extraction": "Local binary GeoTIFF; nearest-neighbor alignment",
        "local_mask_valid_pct_aoi": float(100 * finite.sum() / inside.sum()) if inside.any() else None,
    }


def reclassify(raw, source):
    """Simultaneous mapping avoids sequential replacement and code collision."""
    # Use 0 for unknown categories, then assign the seven common class IDs.
    # Read the original raw grid each time to avoid double-reclassification.
    result = np.zeros(raw.shape, dtype=np.uint8)
    for old, new in RECLASS[source].items():
        result[raw == old] = new
    return result


def align_landcover(path, grid, flood, source):
    """Nearest-neighbor alignment and reclassification; unknowns remain zero."""
    raw = _aligned_values(path, grid)
    result = reclassify(raw, source)
    # Land cover outside mapped floodplain does not contribute to results.
    result[flood != 1] = 0
    return result


def change_map(initial, final, flood, increases_only=False):
    """2=detected change, 1=comparable but not counted, 255=outside/unknown."""
    # Both dates must have a recognized class in a mapped floodplain cell.
    # Missing information is excluded, never treated as unchanged.
    comparable = (flood == 1) & (initial >= 1) & (initial <= 7) & (final >= 1) & (final <= 7)
    # Direct comparison prevents unsigned integer subtraction wraparound.
    changed = (final > initial) if increases_only else (final != initial)
    result = np.full(flood.shape, NODATA_CHANGE, dtype=np.uint8)
    result[comparable] = 1
    result[comparable & changed] = 2
    return result, comparable


def cell_area_km2(grid):
    # The transform describes a cell's dimensions in meters. Division by
    # 1,000,000 converts square meters to square kilometers.
    tr = grid["transform"]
    return abs(tr.a * tr.e - tr.b * tr.d) / 1_000_000


def floodplain_coverage(aoi, flood, grid):
    """Describe how much of the study rectangle or polygon is mapped floodplain.

    The denominator is the area of cells whose centers are inside the selected
    boundary, not the map's rectangular raster extent. A high proportion is a
    useful review flag; it is not automatically an error.
    """
    inside = inside_mask(aoi, grid)
    total = int(np.count_nonzero(inside))
    mapped = int(np.count_nonzero((flood == 1) & inside))
    if not total:
        raise ValueError("The selected boundary contains no analysis cell centers.")
    return {
        "study_grid_cells": total,
        "mapped_floodplain_cells": mapped,
        "study_grid_km2": total * cell_area_km2(grid),
        "floodplain_pct_study": 100.0 * mapped / total,
    }


def area_stats(flood, change, comparable, grid):
    """Calculate both percentage denominators and report missing coverage."""
    cell = cell_area_km2(grid)
    # Multiply the number of selected cells by the area of one grid cell.
    # Change/total floodplain and change/comparable use different denominators.
    area = np.count_nonzero(flood == 1) * cell
    changed = np.count_nonzero(change == 2) * cell
    covered = np.count_nonzero(comparable) * cell
    return {
        "cell_area_km2": float(cell),
        "floodplain_km2": float(area),
        "change_km2": float(changed),
        "comparable_km2": float(covered),
        "unclassified_floodplain_km2": float(area - covered),
        "change_pct_floodplain": float(100 * changed / area) if area else None,
        "change_pct_comparable": float(100 * changed / covered) if covered else None,
        "coverage_pct": float(100 * covered / area) if area else None,
    }


def class_statistics(initial, final, comparable, grid):
    """Report matched-coverage transition counts, areas and net class changes."""
    cell = cell_area_km2(grid)
    # Convert class IDs 1..7 to indices 0..6 for the matrix. The flattened
    # index initial*7+final represents one of the 49 possible transitions.
    a = initial[comparable].astype(np.int64) - 1
    b = final[comparable].astype(np.int64) - 1
    counts = np.bincount(a * 7 + b, minlength=49).reshape(7, 7)
    names = list(CLASS_NAMES.values())
    matrix = pd.DataFrame(counts * cell, index=names, columns=names)
    matrix.index.name = "Initial class"
    matrix.columns.name = "Final class"
    count_matrix = pd.DataFrame(counts, index=names, columns=names)
    count_matrix.index.name = "Initial class"
    count_matrix.columns.name = "Final class"
    # Row totals are initial areas and column totals are final areas.
    # The diagonal measures the area staying in the same category.
    initial_area = counts.sum(axis=1) * cell
    final_area = counts.sum(axis=0) * cell
    diag = np.diag(counts) * cell
    classes = pd.DataFrame({
        "Class": names, "Initial (km²)": initial_area, "Final (km²)": final_area,
        "Net change (km²)": final_area - initial_area,
        "Gain (km²)": final_area - diag, "Loss (km²)": initial_area - diag,
        "Unchanged (km²)": diag,
    })
    return matrix, count_matrix, classes


def write_raster(path, data, grid, nodata, palette=None):
    """Write a single-band georeferenced categorical raster."""
    # Store the scientific category numbers and coordinate system, not just
    # their colors. Color tables make the same data readable in GIS.
    with rasterio.open(
        path, "w", driver="GTiff", height=data.shape[0], width=data.shape[1],
        count=1, dtype="uint8", crs=grid["crs"], transform=grid["transform"],
        nodata=nodata, compress="deflate",
    ) as dst:
        dst.write(data.astype(np.uint8), 1)
        if palette:
            dst.write_colormap(1, palette)


class VectorLimitError(ValueError):
    """Avoid huge vector outputs on memory-limited shared servers."""


def polygonize_value(array, value, grid, max_features=50_000, max_vertices=1_500_000):
    """Polygonize selected raster cells; cap very fragmented vector output."""
    features, vertices = [], 0
    # Convert adjacent raster cells to polygon shapes. Limit very intricate
    # exports while keeping the full-resolution raster available.
    selected = array == value
    for geom, code in shapes(array, mask=selected, transform=grid["transform"]):
        vertices += sum(len(ring) for ring in geom["coordinates"])
        if len(features) >= max_features or vertices > max_vertices:
            raise VectorLimitError("Vector complexity exceeded the cloud-safe export limit; the full GeoTIFF is still available.")
        features.append({"geometry": geom, "properties": {"raster_val": int(code)}})
    if not features:
        return gpd.GeoDataFrame({"raster_val": []}, geometry=[], crs=grid["crs"])
    return gpd.GeoDataFrame.from_features(features, crs=grid["crs"])
