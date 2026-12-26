"""Write reproducible GIS raster, vector, table, map and metadata outputs."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pandas as pd

from analysis import write_raster, polygonize_value, VectorLimitError
from config import CLASS_NAMES, NODATA_CHANGE
from visualization import CLASS_COLORS, CHANGE_COLORS, FLOOD_COLOR, tiff_palette


def save_vector(output, stem, array, value, grid, notes):
    """Save the shapefile or an honest omission/empty indicator."""
    try:
        gdf = polygonize_value(array,value,grid)
    except VectorLimitError as exc:
        notes.append(f"{stem}: {exc}")
        (output / f"{stem}_vector_note.txt").write_text(str(exc), encoding="utf-8")
        return
    if gdf.empty:
        (output / f"{stem}.geojson").write_text(
            '{"type":"FeatureCollection","features":[]}',encoding="utf-8")
    else:
        gdf.to_file(output / f"{stem}.shp",index=False)


def create_results(output, aoi, flood, initial, final, change, grid, matrix, count_matrix,
                   classes, summary, metadata, map_html):
    """Generate a single result bundle; keep full-resolution scientific rasters."""
    output.mkdir(parents=True,exist_ok=True)
    notes = []
    aoi.to_file(output / "boundary_GCS.shp",index=False)
    aoi.to_file(output / "boundary.geojson",driver="GeoJSON",index=False)
    write_raster(output / "floodplain.tif",flood,grid,0,tiff_palette({1:FLOOD_COLOR}))
    write_raster(output / "landuse_initial.tif",initial,grid,0,tiff_palette(CLASS_COLORS))
    write_raster(output / "landuse_final.tif",final,grid,0,tiff_palette(CLASS_COLORS))
    write_raster(output / "Final_Map.tif",change,grid,NODATA_CHANGE,
                 tiff_palette({1:CHANGE_COLORS[1],2:CHANGE_COLORS[2]}))
    save_vector(output,"floodplain",flood,1,grid,notes)
    save_vector(output,"Final_Map",change,2,grid,notes)
    pd.DataFrame([summary]).to_csv(output / "summary.csv",index=False)
    matrix.to_csv(output / "transition_matrix_km2.csv")
    count_matrix.to_csv(output / "transition_matrix_cells.csv")
    classes.to_csv(output / "landcover_comparison.csv",index=False)
    pd.DataFrame(CLASS_NAMES.items(),columns=["value","land_cover_class"]).to_csv(
        output / "landcover_legend.csv",index=False)
    (output / "CNC_Map.html").write_text(map_html,encoding="utf-8")
    (output / "metadata.json").write_text(json.dumps({**metadata,"vector_export_notes":notes},indent=2,allow_nan=False),
                                         encoding="utf-8")
    (output / "raster_codes.txt").write_text(
        "floodplain.tif: 1=mapped floodplain; 0=outside or not mapped (nodata).\n"
        "landuse_initial.tif / landuse_final.tif: values 1 to 7 are harmonized classes; 0 is unknown/outside.\n"
        "Final_Map.tif: 2=detected change, 1=comparable but not counted under the selected rule, 255=outside/unknown.\n"
        "The transition matrix and class comparison use only matched valid cells, and report all category transitions even when the positive-difference rule is selected.\n"
        "Blue floodplain and class colors are display conventions only. The HTML map is downsampled for display; use GeoTIFFs for measurement.\n"
        "Full floodplain and both-years-comparable denominators are reported separately. Unknowns are not counted as unchanged.\n"
        "Data are grid estimates, not regulatory flood boundaries or hazard predictions.\n",
        encoding="utf-8")
    archive = Path(shutil.make_archive(str(output),"zip",root_dir=output.parent,base_dir=output.name))
    return archive.read_bytes(), archive.name, notes
