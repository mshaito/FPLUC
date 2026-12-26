"""Analysis workflow coordinator.

This file is the recipe for one analysis, from selecting a boundary to
obtaining rasters, comparing the two dates and preparing the ZIP. It calls the
specialist functions in sources.py, analysis.py, visualization.py and
exports.py. The work happens in a separate temporary folder for each visitor
so that simultaneous users cannot mix their input files or results.
"""

from __future__ import annotations

import hashlib
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

import sources
from config import VERSION, GRID_CRS, GFP_ASSET, HIGH_FLOODPLAIN_PCT, RECLASS, CLASS_NAMES, MAX_UPLOAD_BYTES
from analysis import (
    validate_selection, local_floodplain, align_landcover, change_map,
    area_stats, class_statistics, floodplain_coverage,
)
from visualization import make_result_map
from exports import create_results


def run_analysis(*, aoi, source, start, end, resolution, project, study_name,
                 increases_only, local_files, nlcd_method, report):
    """Run one isolated study. Only final tables, ZIP and HTML leave its temp folder."""
    # A monotonic clock measures elapsed time without being affected by clock
    # changes. The absence of local files means online retrieval was chosen.
    started = time.monotonic()
    local = local_files is not None
    report("Validating study boundary, years and analysis grid")
    grid = validate_selection(aoi, source, start, end, resolution, local)
    mode = "Positive class difference only (legacy comparison)" if increases_only else "Any harmonized class change"
    # The temporary working directory is automatically removed after the job.
    # Only the final downloadable ZIP, tables and map are retained.
    with tempfile.TemporaryDirectory(prefix="fpluc_") as temp:
        work = Path(temp)
        output = work / f"FPLUC_results_{study_name}"
        paths, landcover_provenance = [], []

        # Path A: the user provides all three raster inputs. No provider
        # credentials or remote floodplain retrieval are needed.
        if local:
            report("Validating and aligning uploaded GeoTIFFs")
            if len(local_files) != 3 or sum(len(item[1]) for item in local_files) > MAX_UPLOAD_BYTES:
                raise ValueError("Provide three GeoTIFFs, totalling no more than 200 MB.")
            # Record each input's filename and digital fingerprint (SHA-256)
            # so the exact source files can be identified later.
            records = []
            for index, (name, content) in enumerate(local_files):
                path = work / f"local_{index}.tif"
                path.write_bytes(content)
                records.append({
                    "filename": Path(name).name, "sha256":hashlib.sha256(content).hexdigest(),
                    "input_type":"Uploaded single-band GeoTIFF",
                })
                paths.append(path)
            flood, grid = local_floodplain(paths[0], aoi, grid)
            floodplain_provenance = {**records[0],"mask_convention":"1=mapped floodplain, 0=other or nodata"}
            landcover_provenance = [
                {**records[1],"year":start,"class_scheme":source},
                {**records[2],"year":end,"class_scheme":source},
            ]
            paths = paths[1:]
            report("Local floodplain mask prepared")
        # Path B: obtain the official floodplain mask, then land cover.
        else:
            report("Extracting global floodplain from Google Earth Engine")
            flood, grid = sources.export_floodplain(aoi, project, work/"fp.tif", resolution)
            floodplain_provenance = {
                "dataset":"GFPLAIN250m","earth_engine_asset":GFP_ASSET,
                "nominal_source_resolution_m":250,"mask_convention":"Official flood band: valid raw zero = mapped floodplain; preserved source mask; masked cells = 0 (not mapped, including possible gaps)",
                "reference":"https://doi.org/10.1038/sdata.2018.309",
            }
            report("Floodplain extracted. Preparing both land cover dates")
            if source == "USGS":
                paths, landcover_provenance = sources.download_usgs_pair((start,end),work,report=report)

        # Align both dates to the same grid and use the source-specific
        # class dictionary. For online NLCD/ESA, retrieve one year at a time.
        if paths:
            report(f"Aligning and classifying {start} land cover")
            initial = align_landcover(paths[0],grid,flood,source)
            report(f"Aligning and classifying {end} land cover")
            final = align_landcover(paths[1],grid,flood,source)
        else:
            # Handle one date at a time to lower peak temporary storage usage.
            arrays = []
            for year in (start,end):
                report(f"Retrieving {source} categorical land cover for {year}")
                if source == "NLCD":
                    path, provenance = sources.download_nlcd(year,work,aoi,nlcd_method,report)
                else:
                    path, provenance = sources.download_esa(year,work,aoi,report)
                report(f"Aligning and classifying {year} land cover")
                arrays.append(align_landcover(path,grid,flood,source))
                landcover_provenance.append(provenance)
                path.unlink(missing_ok=True)
            initial, final = arrays

        # Calculate change only on the common valid area, then summarize
        # changes, study coverage and all class-to-class transitions.
        report("Comparing aligned categories and measuring comparable coverage")
        change, comparable = change_map(initial,final,flood,increases_only)
        if not comparable.any():
            raise ValueError("No overlapping valid, recognized land cover cells exist within the mapped floodplain for both dates.")
        stats = {**area_stats(flood,change,comparable,grid), **floodplain_coverage(aoi,flood,grid)}
        matrix, count_matrix, classes = class_statistics(initial,final,comparable,grid)
        # Matrix represents all actual seven-class transitions. The legacy
        # positive-difference mode affects the change map/statistics only.
        all_transition_km2 = float(matrix.to_numpy().sum() - np.trace(matrix.to_numpy()))

        # Named numerical and method fields appear in the interface and CSV.
        summary = {
            "version":VERSION,"project":study_name,"source":source,
            "input_mode":"Local GeoTIFFs" if local else "Online datasets",
            "landcover_access":("Uploaded GeoTIFFs" if local else
                                ("MRLC WCS crop" if source=="NLCD" and nlcd_method=="wcs" else
                                 "MRLC Collection 1.2 archive" if source=="NLCD" else
                                 "Original USGS lookup" if source=="USGS" else "Copernicus CDS")),
            "initial_year":start,"final_year":end,"change_detection":mode,
            "grid_crs":GRID_CRS,"nominal_resolution_m":resolution,
            "floodplain_extraction":grid["floodplain_extraction"],
            **stats,"all_class_transition_km2":all_transition_km2,
            "review_high_floodplain_pct":stats["floodplain_pct_study"] >= HIGH_FLOODPLAIN_PCT,
        }
        report("Creating interactive maps and GIS export files")
        html = make_result_map(aoi,flood,initial,final,change,grid,stats,start,end,increases_only)
        # Provenance includes sources, years, CRS, grid size and assumptions
        # so another researcher can understand or replicate this analysis.
        metadata = {
            **summary,
            "created_utc":datetime.now(timezone.utc).isoformat(),
            "processing_seconds_before_export":round(time.monotonic()-started,2),
            "boundary_extent_wgs84":[float(v) for v in aoi.total_bounds],
            "grid":{"width":grid["width"],"height":grid["height"],
                    "affine":[float(v) for v in list(grid["transform"])[:6]],
                    "crs":grid["crs"].to_string(),"pixel_area_km2":stats["cell_area_km2"]},
            "floodplain_source":floodplain_provenance,
            "landcover_sources":landcover_provenance,
            "reclassification":{str(code):target for code,target in RECLASS[source].items()},
            "generalized_class_names":CLASS_NAMES,
            "resampling":"Nearest neighbor, cell-center inclusion; no finer source accuracy claimed",
            "comparison_denominator":"Only cells within mapped floodplain with recognized classes in both dates",
            "local_mask_valid_pct_aoi":grid.get("local_mask_valid_pct_aoi"),
            "warnings":[
                "The GFPLAIN250 mask is static and not a regulatory flood boundary.",
                "Masked or absent source data means not mapped, not known absence of flood hazard.",
                "The 90% study-grid floodplain review threshold is a screening prompt, not a validity criterion.",
                "A coarser grid can omit small features. Results differ from native-grid or original notebook artifacts.",
                "Matrix and comparison tables always include all seven-class transitions, even under the legacy rule.",
                "Changes within the same harmonized class, or intermediate changes reversed before the final date, are not detected.",
                "Source acquisition and classification errors may affect estimates; validate against appropriate reference areas.",
            ],
            "original_tool":"Qianjin Zheng and Adnan Rajib, H2I Lab, University of Texas at Arlington",
            "streamlit_developer":"Mohammad Shaito, PhD",
            "developer_portfolio":"https://sites.google.com/view/mohammad-shaito/",
        }
        # Export actual native analysis-grid GeoTIFFs along with the
        # browser preview, summary tables and metadata; return to the UI.
        archive, filename, notes = create_results(
            output,aoi,flood,initial,final,change,grid,matrix,count_matrix,classes,summary,metadata,html)
        report("Analysis and GIS archive completed")
        return {"summary":summary,"metadata":metadata,"matrix":matrix,"count_matrix":count_matrix,
                "classes":classes,"map_html":html,"archive":archive,"filename":filename,
                "notes":notes}
