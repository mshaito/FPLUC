"""FPLUC v1.1 Streamlit interface (deploy this file from the repository root)."""

from __future__ import annotations

import hashlib
import logging
import re
import tempfile
import traceback
import zipfile
from pathlib import Path

import altair as alt
import geopandas as gpd
import pandas as pd
import streamlit as st
from shapely.geometry import shape
from streamlit_folium import st_folium

import sources
from analysis import normalized_aoi, load_uploaded_aoi, build_grid, validate_selection, local_floodplain, cell_area_km2
from config import VERSION, SOURCES, GRID_RESOLUTIONS, CLASS_NAMES, MAX_UPLOAD_BYTES
from jobs import JobCancelled, submit_job
from visualization import aoi_map, make_preview_map

APP_LOG = logging.getLogger("fpluc.app")
DEVELOPER = "Developed by **[Mohammad Shaito, PhD](https://sites.google.com/view/mohammad-shaito/)**"
SOURCE_LABELS = {
    "USGS":"USGS | modeled historical land cover (CONUS)",
    "NLCD":"Annual NLCD | land cover (CONUS)",
    "ESA":"ESA / C3S | global satellite land cover",
    "Harmonized":"Already harmonized | seven classes",
}
HELP = {
    "name":"Use up to 64 letters, numbers, underscores or hyphens. This name appears in the output ZIP.",
    "mode":"Online mode retrieves data using the app owner's server configuration. Local mode uses three georeferenced GeoTIFFs and needs no cloud credentials.",
    "source":"USGS 1941 to 2000 and Annual NLCD 1985 to 2025 cover the conterminous United States. ESA/C3S 1992 to 2022 is global where source coverage exists. Local mode can also use the seven harmonized class codes.",
    "year1":"The earlier land cover date. Available online years depend on the selected provider; uploaded raster dates are supplied by you.",
    "year2":"The later land cover date. It must be after the initial year; both products must use the same categorical source scheme.",
    "resolution":"250 m matches nominal GFPLAIN250 source spacing. 300, 500 and 1,000 m are optional coarser equal-area grids for resource limits. Coarser grids may miss small features and do not improve source accuracy.",
    "rule":"Any harmonized class change is recommended. The legacy option only counts transitions where the final numeric class code is greater, for methodological comparison; the code order is not a scientific measure of severity.",
    "method":"The official MRLC WCS retrieves a date-specific 30 m crop. The nationwide Collection 1.2 archive preserves the original retrieval pathway but is much larger. No silent switching between these methods.",
    "boundary":"Use the map search to find a location, then draw a rectangle or polygon; alternatively upload a complete polygon shapefile ZIP, shapefile components, or GeoJSON. The app dissolves all uploaded features.",
    "upload":"Upload exactly one complete polygon boundary. A shapefile needs .shp, .shx, .dbf and .prj components with matching names.",
    "fpfile":"A single-band georeferenced binary GeoTIFF: 1 = mapped floodplain, 0 = other/not mapped, with declared nodata if applicable. Raw GFPLAIN codes must be normalized first.",
    "lcfile":"A single-band georeferenced categorical GeoTIFF using the selected raw source class scheme, or harmonized codes 1 to 7. Do not upload continuous impervious percentages.",
    "global":"Optional worldwide map-tile layer. It needs separate Earth Engine map permissions. If unavailable, use the selected-area preview or run the main analysis.",
    "preview":"Extract the floodplain for the current boundary and selected resolution without retrieving two land cover datasets.",
    "run":"Retrieve or align three rasters, calculate matched-coverage statistics and export GIS results. Large source requests may take several minutes.",
    "cancel":"Ask the worker to stop at the next safe checkpoint. A remote provider call already in progress may have to finish or time out first.",
    "matrix":"Rows are initial classes, columns are final classes. All seven-class transitions are shown within valid matched coverage, regardless of the selected change rule.",
    "download":"ZIP includes georeferenced rasters, vector files where feasible, an HTML map, summary, comparison, matrix and source metadata.",
}


def format_elapsed(seconds):
    seconds = max(0,int(seconds))
    hours, rem = divmod(seconds,3600)
    minutes, secs = divmod(rem,60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"


def about_panel():
    with st.expander(f"About FPLUC v{VERSION}", expanded=False):
        st.markdown(
            "Floodplain Land Use Change (FPLUC) detects differences between two categorical "
            "land cover maps within mapped floodplains. It is intended for exploratory "
            "geospatial and environmental research."
        )
        st.markdown(DEVELOPER)
        st.markdown(
            "**Original Python-based tool:** Qianjin Zheng and Adnan Rajib, "
            "Hydrology and Hydroinformatics Innovation (H2I) Lab, University of Texas at Arlington."
        )
        st.markdown("""
**Data and references**
- [GFPLAIN250m, Nardi et al. (2019)](https://doi.org/10.1038/sdata.2018.309) and [Earth Engine Community Catalog](https://gee-community-catalog.org/projects/gfplain250/).
- [USGS modeled historical land cover](https://doi.org/10.5066/F7KK99RR) and [land cover projections](https://doi.org/10.5066/P95AK9HP).
- [Annual NLCD Collection 1.2](https://www.usgs.gov/centers/eros/news/annual-nlcd-collection-12-now-available) and [MRLC WCS data services](https://www.mrlc.gov/data-services-page).
- [ESA / C3S Copernicus satellite land cover](https://cds.climate.copernicus.eu/datasets/satellite-land-cover).
- [Earth Engine PixelGrid](https://developers.google.com/earth-engine/reference/rest/v1/PixelGrid).

**Method:** Harmonize source codes into seven groups; align categorical grids by nearest neighbor in EPSG:6933; detect differences only in cells with valid classes at both dates. Area is computed from cell size. The matrix uses comparable coverage, not the full boundary.

**Limitations:** GFPLAIN is static geomorphological mapping, not a flood prediction or regulatory map. A change within a harmonized category or between the two selected dates that reverses before the final date is not detected. The legacy rule is not an ordinal severity measure. Validate results before research or planning use.
""")
        st.caption("On a small screen, open the sidebar using the arrow at the upper left. Help icons beside each control explain how to use it.")


def job_panel():
    """Live elapsed clock. The fragment polls the background job every second."""
    job = st.session_state.get("job")
    if not job:
        return
    messages, progress, elapsed = job.snapshot()
    c1,c2 = st.columns([3,1])
    with c1:
        st.markdown("**" + ("Cancellation requested" if job.cancelling else "Running floodplain analysis") + "**")
    with c2:
        st.metric("Elapsed time", format_elapsed(elapsed), help="Monotonic wall-clock time from analysis submission.")
    with st.container(border=True):
        if messages:
            st.write(messages[-1] + (" | " + progress if progress else ""))
        with st.expander("Processing log",expanded=False):
            for message in messages:
                st.caption(message)
    if job.future.done():
        st.session_state["last_elapsed"] = elapsed
        try:
            st.session_state["analysis_result"] = job.future.result()
            st.session_state.pop("analysis_error",None)
        except JobCancelled as exc:
            st.session_state["analysis_error"] = str(exc)
        except (sources.EarthEngineConnectionError,sources.FloodplainExtractionError,sources.SourceRetrievalError,ValueError) as exc:
            st.session_state["analysis_error"] = str(exc)
        except Exception as exc:
            # Never output raw remote exceptions or credential values publicly.
            APP_LOG.error("Unexpected analysis failure (%s), last stage %s\n%s",
                          type(exc).__name__, messages[-1] if messages else "startup",
                          "".join(traceback.format_list(traceback.extract_tb(exc.__traceback__))))
            st.session_state["analysis_error"] = "Analysis could not finish at the reported stage (APP-901). Check the server's diagnostic log."
        st.session_state.pop("job",None)
        st.rerun()
    if st.button("Cancel analysis",key="cancel_job",help=HELP["cancel"],disabled=job.cancelling):
        job.cancel()
    if job.cancelling:
        st.info("Waiting for the current provider or processing step to reach a safe cancellation checkpoint.")


# A fragment gives a real live timer during provider requests and computation.
live_job_panel = st.fragment(run_every=1.0)(job_panel)


def selected_preview(aoi,resolution,project,local,upload):
    """Use authenticated computePixels for an AOI, or its uploaded binary mask."""
    grid = build_grid(aoi,resolution)
    with tempfile.TemporaryDirectory(prefix="fpluc_preview_") as temp:
        p = Path(temp)
        if local:
            if upload is None:
                raise ValueError("Upload a binary floodplain raster first.")
            path = p/"mask.tif"
            path.write_bytes(upload.getvalue())
            flood,grid = local_floodplain(path,aoi,grid)
        else:
            flood,grid = sources.export_floodplain(aoi,project,p/"mask.tif",resolution)
        return make_preview_map(aoi,flood,grid), float(flood.sum()*cell_area_km2(grid))


def render_map(html, height):
    # The HTML is generated by our own visualization module from normalized,
    # fixed-schema GIS data, never from uploaded HTML or user-provided markup.
    if hasattr(st, "iframe"):
        st.iframe(html, height=height)
    else:
        st.components.v1.html(html, height=height, scrolling=False)


def width_option():
    # Keep older Streamlit releases compatible while avoiding deprecated
    # sizing arguments on current releases.
    return {"width": "stretch"} if hasattr(st, "iframe") else {"use_container_width": True}


def display_results(result):
    s = result["summary"]
    st.subheader("3. Analysis results")
    st.caption(
        f"{s['project']} | {s['source']} | {s['initial_year']} to {s['final_year']} | "
        f"{s['nominal_resolution_m']} m | {s['change_detection']} | {s['landcover_access']}"
    )
    if "last_elapsed" in st.session_state:
        st.success(f"Analysis complete. Elapsed time: {format_elapsed(st.session_state['last_elapsed'])}")
    cols = st.columns(4)
    cols[0].metric("Mapped floodplain",f"{s['floodplain_km2']:,.2f} km²",help="Area of the binary mapped floodplain mask within the study boundary.")
    cols[1].metric("Comparable area",f"{s['comparable_km2']:,.2f} km²",help="Floodplain cells with recognized land cover classes in both years.")
    cols[2].metric("Detected change",f"{s['change_km2']:,.2f} km²",help="Area classified as change under the selected rule.")
    cols[3].metric("Change / comparable",f"{s['change_pct_comparable']:.2f}%",help="Detected change divided by matched valid floodplain area.")
    st.caption(f"Change / total mapped floodplain: {s['change_pct_floodplain']:.2f}%. "
               f"Comparable coverage: {s['coverage_pct']:.2f}%. "
               f"Full-grid cell area: {s['cell_area_km2']:.4f} km².")
    if s["coverage_pct"] < 99.99:
        st.warning("Some mapped floodplain cells lack recognized land cover in one or both years. "
                   "Use comparable coverage to interpret the percentage; missing cells are not counted as unchanged.")
    local_mask_valid = result["metadata"].get("local_mask_valid_pct_aoi")
    if local_mask_valid is not None and local_mask_valid < 99.99:
        st.warning(f"The uploaded floodplain mask has valid data in {local_mask_valid:.2f}% of boundary cells. Missing mask coverage is excluded, not assumed to represent absence of floodplain.")
    if s["change_km2"] == 0:
        st.info("No change was detected by the selected rule among comparable cells.")
    if s["change_detection"].startswith("Positive"):
        st.warning("Legacy positive-code rule is not a measure of change severity. "
                   "The transition matrix and class comparison still include all category transitions.")
    if result["notes"]:
        for note in result["notes"]:
            st.warning(note)

    tabs = st.tabs(["Interactive maps","Land cover comparison","Transition matrix","Data provenance"])
    with tabs[0]:
        st.caption("Use the map's layer control to switch between the floodplain, initial and final land cover and detected change. The HTML preview is downsampled; use GeoTIFFs for measurements.")
        render_map(result["map_html"],height=585)
    with tabs[1]:
        st.caption("The chart and table use exactly the same comparable cells at both dates.")
        frame = result["classes"]
        comparison = frame.melt(id_vars="Class",value_vars=["Initial (km²)","Final (km²)"],
                                var_name="Period",value_name="Area (km²)")
        comparison["Period"] = comparison["Period"].map({
            "Initial (km²)":str(s["initial_year"]), "Final (km²)":str(s["final_year"])})
        chart = alt.Chart(comparison).mark_bar(cornerRadiusEnd=3).encode(
            y=alt.Y("Class:N",sort=list(CLASS_NAMES.values()),title=None),
            yOffset=alt.YOffset("Period:N",sort=[str(s["initial_year"]),str(s["final_year"])]),
            x=alt.X("Area (km²):Q",title="Comparable land cover area (km²)"),
            color=alt.Color("Period:N",scale=alt.Scale(domain=[str(s["initial_year"]),str(s["final_year"])],
                                                        range=["#367bb5","#d58a35"]),legend=alt.Legend(title="Year")),
            tooltip=["Class:N","Period:N",alt.Tooltip("Area (km²):Q",format=",.3f")],
        ).properties(height=350)
        st.altair_chart(chart,**width_option())
        st.dataframe(frame.round(4),hide_index=True,**width_option())
    with tabs[2]:
        unit = st.radio("Matrix units",["Area (km²)","Number of grid cells"],horizontal=True,
                        key="matrix_units",help=HELP["matrix"])
        is_area = unit.startswith("Area")
        matrix = result["matrix"] if is_area else result["count_matrix"]
        st.caption("Rows = initial class; columns = final class. Diagonal = unchanged. "
                   f"All off-diagonal transitions total {s['all_class_transition_km2']:,.2f} km².")
        long = matrix.rename_axis("Initial").reset_index().melt(id_vars="Initial",var_name="Final",value_name="Value")
        heat = alt.Chart(long).mark_rect().encode(
            x=alt.X("Final:N",sort=list(CLASS_NAMES.values()),title="Final class",axis=alt.Axis(labelAngle=-35)),
            y=alt.Y("Initial:N",sort=list(CLASS_NAMES.values()),title="Initial class"),
            color=alt.Color("Value:Q",scale=alt.Scale(scheme="blues"),title=unit),
            tooltip=["Initial:N","Final:N",alt.Tooltip("Value:Q",format=",.3f" if is_area else ",d")],
        ).properties(height=370)
        st.altair_chart(heat,**width_option())
        st.dataframe(matrix.round(4) if is_area else matrix,**width_option())
    with tabs[3]:
        st.write("Floodplain retrieval:",s["floodplain_extraction"])
        st.json(result["metadata"],expanded=False)
    st.download_button("Download all GIS results (.zip)",result["archive"],
                       file_name=result["filename"],mime="application/zip",type="primary",help=HELP["download"])


def main():
    st.set_page_config(page_title="Floodplain Land Use Change | FPLUC v1.1",page_icon="🌊",layout="wide")
    st.title("Floodplain Land Use Change")
    st.markdown(DEVELOPER)
    st.caption(
        f"FPLUC v{VERSION} • Adapted from the original tool by Qianjin Zheng and Adnan Rajib, "
        "Hydrology and Hydroinformatics Innovation (H2I) Lab, University of Texas at Arlington."
    )
    about_panel()
    running = st.session_state.get("job") is not None
    project = sources.configured_ee_project()

    with st.sidebar:
        st.header("Project settings")
        name = st.text_input("Study name","MyStudy",help=HELP["name"],disabled=running)
        input_mode = st.radio("Data source mode",["Online datasets","Local GeoTIFFs"],
                              help=HELP["mode"],disabled=running)
        local = input_mode == "Local GeoTIFFs"
        available = ["NLCD","USGS","ESA"] + (["Harmonized"] if local else [])
        source = st.selectbox("Land cover dataset / class scheme",available,
                              format_func=lambda s:SOURCE_LABELS[s],key=f"dataset_{local}",
                              help=HELP["source"],disabled=running)
        lower,upper = SOURCES[source]
        start_default = 2000 if source=="Harmonized" else lower
        final_default = 2020 if source=="Harmonized" else (2022 if source=="NLCD" else upper)
        start = st.number_input("Initial year",min_value=lower,max_value=upper-1,
                                value=start_default,step=1,key=f"start_{source}",help=HELP["year1"],disabled=running)
        end = st.number_input("Final year",min_value=lower+1,max_value=upper,
                              value=final_default,step=1,key=f"end_{source}",help=HELP["year2"],disabled=running)
        resolution = st.selectbox("Analysis grid resolution",GRID_RESOLUTIONS,
                                  format_func=lambda n:f"{n:,} m" + (" (recommended)" if n==250 else ""),
                                  help=HELP["resolution"],disabled=running)
        rule = st.radio("Change detection",
                        ["Any harmonized class change","Positive class difference only (legacy notebook rule)"],
                        help=HELP["rule"],disabled=running)
        increases_only = rule.startswith("Positive")
        method = "wcs"
        if not local and source == "NLCD":
            method = st.selectbox("NLCD access method",["wcs","archive"],
                                  format_func=lambda m:"Cropped MRLC web coverage (recommended)" if m=="wcs" else "Nationwide C1.2 archive (large)",
                                  help=HELP["method"],disabled=running)
        st.caption("No sign-in is required for visitors. Local GeoTIFF mode also works without Earth Engine or CDS credentials.")

    if not local and not project:
        st.warning("The online floodplain data service is not configured (EE-101). "
                   "Use local GeoTIFF mode or contact the app administrator.")

    st.subheader("1. Study boundary")
    boundary_type=st.radio("Choose how to define your study area",["Draw on the map","Upload a boundary"],
                           horizontal=True,help=HELP["boundary"],disabled=running)
    aoi=None
    if boundary_type=="Upload a boundary":
        uploads=st.file_uploader("Study boundary file(s)",type=["zip","geojson","json","shp","shx","dbf","prj","cpg","fix","qix","sbn","sbx","xml"],
                                 accept_multiple_files=True,help=HELP["upload"],disabled=running)
        if uploads:
            try:
                aoi=load_uploaded_aoi(uploads)
                st.success("Study area loaded successfully.")
            except ValueError as exc:
                st.error(str(exc))
            except zipfile.BadZipFile:
                st.error("The uploaded ZIP is invalid or damaged.")
            except Exception:
                st.error("The boundary could not be opened. Verify file format, CRS and shapefile components.")
    else:
        col1,col2=st.columns([3,1],vertical_alignment="center")
        with col1:
            st.caption("Search for a city or place using the map's search icon, then draw a rectangle or polygon. The most recent drawing is used.")
        with col2:
            if not local and st.button("Show global floodplains",help=HELP["global"],
                                        disabled=running or not bool(project)):
                try:
                    with st.spinner("Loading global floodplain layer…"):
                        st.session_state["tile_url"]=sources.floodplain_preview(project)
                except (sources.EarthEngineConnectionError,sources.SourceRetrievalError) as exc:
                    st.error(str(exc))
                except Exception:
                    st.error("Global preview is unavailable. Use the selected-area preview instead.")
        map_state=st_folium(
            aoi_map(None if local else st.session_state.get("tile_url")),
            key="fpluc_draw_map",height=475,use_container_width=True,
            returned_objects=["all_drawings","last_active_drawing"],
        ) or {}
        drawings=map_state.get("all_drawings")
        if isinstance(drawings,list):
            if drawings:
                st.session_state["drawn_aoi"]=drawings[-1]
            else:
                st.session_state.pop("drawn_aoi",None)
        elif map_state.get("last_active_drawing"):
            st.session_state["drawn_aoi"]=map_state["last_active_drawing"]
        feature=st.session_state.get("drawn_aoi")
        if feature:
            try:
                aoi=normalized_aoi(gpd.GeoDataFrame(geometry=[shape(feature["geometry"])],crs="EPSG:4326"))
                st.success("Study area is ready.")
            except ValueError as exc:
                st.error(str(exc))
            except Exception:
                st.error("Invalid drawing. Draw a new rectangle or polygon.")

    valid=False
    if aoi is not None:
        west,south,east,north=aoi.total_bounds
        st.caption(f"Boundary extent: {west:.4f}°, {south:.4f}° to {east:.4f}°, {north:.4f}°")
        try:
            grid=validate_selection(aoi,source,int(start),int(end),resolution,local)
            valid=True
            st.caption(f"Target grid: {grid['width']:,} × {grid['height']:,} cells at {resolution:,} m.")
            if source=="NLCD" and not local and method=="wcs":
                sources.nlcd_wcs_request(aoi,int(start))
        except (ValueError,sources.SourceRetrievalError) as exc:
            valid=False
            st.warning(str(exc))

    local_files=None
    fp_upload=None
    if local:
        st.subheader("Local raster inputs")
        st.caption("All three single-band GeoTIFFs must be georeferenced. Combined upload limit: 200 MB.")
        fp_upload=st.file_uploader("Binary floodplain GeoTIFF",type=["tif","tiff"],key="fp_file",
                                   help=HELP["fpfile"],disabled=running)
        a_upload=st.file_uploader("Initial land cover GeoTIFF",type=["tif","tiff"],key="initial_file",
                                  help=HELP["lcfile"],disabled=running)
        b_upload=st.file_uploader("Final land cover GeoTIFF",type=["tif","tiff"],key="final_file",
                                  help=HELP["lcfile"],disabled=running)
        if all((fp_upload,a_upload,b_upload)):
            if sum(u.size for u in (fp_upload,a_upload,b_upload))>MAX_UPLOAD_BYTES:
                st.error("Combined GeoTIFF uploads exceed 200 MB.")
                valid=False
            else:
                local_files=[(u.name,u) for u in (fp_upload,a_upload,b_upload)]

    if aoi is not None:
        identity=f"{hashlib.sha256(aoi.geometry.iloc[0].wkb).hexdigest()}:{resolution}:{local}"
        if local and fp_upload:
            identity+=":"+str(getattr(fp_upload,"file_id",fp_upload.name))+":"+str(fp_upload.size)
        if st.button("Preview selected floodplain",help=HELP["preview"],
                     disabled=running or (local and fp_upload is None) or (not local and not project)):
            try:
                with st.spinner("Extracting selected-area floodplain preview…"):
                    html,area=selected_preview(aoi,resolution,project,local,fp_upload)
                st.session_state["selected_preview"]={"identity":identity,"html":html,"area":area}
            except (ValueError,sources.EarthEngineConnectionError,sources.FloodplainExtractionError,sources.SourceRetrievalError) as exc:
                st.error(str(exc))
            except Exception:
                st.error("The selected-area preview could not finish. Try a smaller boundary or check server logs.")
        preview=st.session_state.get("selected_preview")
        if preview and preview["identity"]==identity:
            with st.expander("Selected floodplain preview",expanded=True):
                st.caption(f"Mapped floodplain area: {preview['area']:,.2f} km² at {resolution} m.")
                render_map(preview["html"],height=420)

    st.subheader("2. Run analysis")
    st.caption("Cloud data retrieval may take several minutes. The elapsed-time display updates while the analysis runs.")
    if st.button("Run floodplain analysis",type="primary",help=HELP["run"],
                 disabled=running or not valid or (local and local_files is None) or (not local and not project)):
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}",name):
            st.error("Use 1 to 64 letters, digits, underscores or hyphens for the study name.")
        else:
            try:
                payload=[(filename,upload.getvalue()) for filename,upload in local_files] if local else None
                new_job=submit_job(aoi=aoi.copy(),source=source,start=int(start),end=int(end),resolution=resolution,
                                   project=project,study_name=name,increases_only=increases_only,
                                   local_files=payload,nlcd_method=method)
                st.session_state["job"]=new_job
                st.session_state.pop("analysis_result",None)
                st.session_state.pop("analysis_error",None)
                st.rerun()
            except RuntimeError as exc:
                st.error(str(exc))

    if st.session_state.get("job"):
        live_job_panel()
    else:
        if st.session_state.get("analysis_error"):
            st.error(st.session_state["analysis_error"])
        result=st.session_state.get("analysis_result")
        if result:
            display_results(result)


if __name__=="__main__":
    main()
