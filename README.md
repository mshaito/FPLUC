# Floodplain Land Use Change (FPLUC) v1.1

An interactive Streamlit adaptation of *Detection of Floodplain Land Use Change Using Web-based Python Programming*, originally developed by Qianjin Zheng and Adnan Rajib, Hydrology and Hydroinformatics Innovation (H2I) Lab, University of Texas at Arlington.

**Streamlit adaptation developed by [Mohammad Shaito, PhD](https://sites.google.com/view/mohammad-shaito/).**

Live app: [Floodplain Land Use Change](https://floodplain-land-use-change.streamlit.app/). This package is the proposed v1.1 source; the live URL changes only when you deploy it.

## What's new

- Modular source: app, data retrieval, geospatial analysis, processing, GIS exports, visualization, background jobs and common configuration.
- Search a place on the interactive map, then draw a rectangle or polygon, or upload one polygon boundary.
- Use online data or upload a binary floodplain raster and two categorical, georeferenced GeoTIFFs.
- Select a 250, 300, 500 or 1,000 m equal-area analysis grid (250 m default).
- Compare any difference between harmonized categories, or choose the original positive-code difference as an optional legacy comparison.
- Seven-by-seven transition matrix (area and counts), class comparison chart, net gains/losses and coverage statistics.
- Selected-area floodplain preview, optional global overlay, a live elapsed clock, processing status and cooperative cancellation.
- Official MRLC cropped Web Coverage Service (WCS) for Annual NLCD; explicitly select the original nationwide archive if needed. No silent provider switch.
- About dropdown, linked developer attribution, original authors' credit, and contextual help beside user options.
- GIS ZIP with rasters, shapefiles where feasible, CSV, HTML map and metadata.

## Install locally

Use Python 3.11 or 3.12 (tested with 3.12). From the extracted project root:

```bash
python -m venv .venv
# On macOS or Linux:
source .venv/bin/activate
# On Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
streamlit run app.py
```

Local raster mode does not require Earth Engine or Copernicus credentials.

## Deploy to GitHub and Streamlit Community Cloud

1. Extract this ZIP. Upload its **contents**, not the containing folder, to the existing GitHub repository root. Replace the previous app, README and requirements files; include every new Python module and the .streamlit configuration. Do not upload private credentials.
2. Keep the existing Streamlit deployment, main branch and entry point `app.py`. Use Python 3.11 or 3.12. Streamlit Community Cloud detects the changed requirements.
3. Keep the existing working secrets in the Streamlit Cloud advanced settings. No reason to regenerate a working Earth Engine key for this upgrade. If configuring a new deployment, use the names below; do not commit the real secrets file.
4. Reboot the app if necessary. Confirm the new header says FPLUC v1.1. A first cold start may take time while the dependencies install.
5. Smoke-test a small Dallas-area rectangle, select Annual NLCD, 1985 and 2022, 250 m, and the default cropped WCS option. Preview the selected floodplain; then run the analysis. Check the four result tabs and downloaded ZIP.

For local online mode, copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` and replace placeholders privately:

- `EE_PROJECT`: Earth Engine-registered Google Cloud project ID.
- `EE_SERVICE_ACCOUNT_JSON`: complete service-account JSON (triple-single-quoted TOML string or secret table). Alternatively use authorized Google application-default credentials locally.
- `CDS_KEY`: Copernicus CDS personal access token (required only for online ESA/C3S).

Enable the [Earth Engine API](https://developers.google.com/earth-engine/guides/access), grant the service account the required Earth Engine access, and ensure the community GFPLAIN asset is accessible. For CDS, accept the satellite-land-cover dataset terms and configure [CDS API access](https://cds.climate.copernicus.eu/how-to-api). Visitors are never asked for these credentials.

## Data

| Source | Year range configured | Coverage and method |
| --- | --- | --- |
| GFPLAIN250m | Static | Global geomorphological floodplain mask; authenticated Earth Engine computePixels |
| USGS modeled historical land cover | 1941 to 2000 | CONUS; original notebook year-to-raster lookup table |
| Annual NLCD | 1985 to 2025 | CONUS; nominal 30 m categorical land cover, default official MRLC WCS crop or Collection 1.2 archive |
| ESA/C3S | 1992 to 2022 | Global where the dataset is available; original CDS version split |
| Local GeoTIFF | Years supplied within selected class scheme; harmonized 1900 to 2100 | User-defined coverage; no cloud credentials |

The web coverage service is an official provider endpoint, but its published collection revision may change. The metadata records the requested date, grid and response extent. Use the explicitly pinned Collection 1.2 archive to reproduce a particular release if required. Provider availability, permissions, quotas and data availability can change.

### Local inputs

Select Local GeoTIFFs. Upload three single-band rasters with valid CRS and georeferencing. Combined uploads may not exceed 200 MB.

- Floodplain: binary values 1 (mapped floodplain) and 0 (other) with declared nodata where applicable. Do not upload raw GFPLAIN values without conversion.
- Initial and final land cover: both use the same raw USGS, NLCD or ESA class coding, or choose Harmonized for a raster already coded 1 through 7.
- Harmonized class names: 1 water/ice, 2 developed, 3 barren, 4 forest, 5 shrub/herbaceous, 6 agriculture, 7 wetlands.

Draw or upload a polygon covering the desired study area. Shapefile ZIPs must have .shp, .shx, .dbf and .prj files; a GeoJSON is also accepted. The app dissolves uploaded features into one geometry.

## Scientific method and limitations

The equal-area EPSG:6933 analysis grid is snapped to a global meter lattice. Categorical rasters are aligned using nearest-neighbor resampling. Pixel-center intersection defines boundary inclusion. The original seven-category reclassification dictionaries are preserved. Source classes that are not recognized are missing, not unchanged.

The floodplain mask defines potentially mapped floodplain, not a regulatory delineation, predicted flood extent or risk. A class comparison requires valid land cover in both dates. The result reports change area divided by both comparable floodplain area and total mapped floodplain area, plus comparable coverage. All matrix cells and the chart use comparable cells only.

The default rule counts every unequal category, including decreases in numeric codes. The optional legacy rule counts only a positive numeric difference. The category codes are not ordinal severity or risk measures. In either mode the matrix shows all class-to-class transitions. Intra-class or intermediate changes between the two dates are not detected. A coarser target grid can miss small features and does not improve the accuracy of the source products. Results are grid estimates and may differ from original notebook outputs.

The analysis is capped at 2,000,000 target cells, maximum dimension 9,900; the WCS crop is additionally capped at 20,000,000 native cells. Larger requests may need a coarser grid, smaller study area, or clipped local inputs. National archives and CDS data have size/storage limits; large downloads may not fit shared-cloud resources. Vector exports are capped by complexity, retaining complete GeoTIFFs and an omission note if necessary. HTML previews are downsampled for display. Map search, basemaps and global tiles require external map services.

## Outputs

- `floodplain.tif`, `landuse_initial.tif`, `landuse_final.tif`, `Final_Map.tif`
- Boundary, floodplain and changed-area shapefiles where feasible; empty vector or explanatory note where appropriate
- `summary.csv`, `landcover_comparison.csv`, `transition_matrix_km2.csv`, `transition_matrix_cells.csv`, `landcover_legend.csv`
- `metadata.json` with provenance, requested years, grid, coverage, mapping and (local mode) SHA-256 file hashes
- `raster_codes.txt` and `CNC_Map.html`

## Troubleshooting

- EE-101 to EE-199: owner-side project/authentication configuration. See server log for a fixed diagnostic explanation, without raw credentials.
- FP-201 to FP-208: GFPLAIN asset access, grid, quota or response issue. Try a smaller boundary. The app uses the same authenticated computePixels approach as the prior working application, with WKT and geographic fallback.
- FP-PREVIEW: global map layer unavailable. The optional layer uses a different permission pathway than the selected-area preview or actual analysis.
- WCS response unavailable or too large: reduce AOI, explicitly choose national archive, or provide local clipped GeoTIFFs. Both dates use the same method.
- No comparable cells: check the mask, raster coverage, class scheme and years. Unknown cells are not treated as unchanged.
- Cancel stops at safe checkpoints, not in the middle of a remote API call; it may need to wait for the provider timeout.

## Tests

```bash
python -m unittest discover -s tests -v
```

Seven included tests cover alignment including internal masks and nodata, class mapping, all 49 class transitions, both change rules, grid resolutions, mock Earth Engine projection fallback, local end-to-end background job and GIS ZIP, and a Streamlit UI smoke test. Live MRLC WCS downloads were also tested for 1985, 2022 and 2025 near Dallas, returning 30 m categorical GeoTIFFs in EPSG:5070 with different class distributions by date. The new version was not tested against an authenticated Earth Engine project, the nationwide archive, the USGS lookup or CDS. Verify these with owner credentials and actual source data after deployment. Testing does not establish the scientific accuracy of source products.

## References and official resources

- [Original H2I Floodplain Land Use Change notebook](https://tinyurl.com/CT-FPLU-change)
- Nardi et al. (2019), [GFPLAIN250m](https://doi.org/10.1038/sdata.2018.309); [Earth Engine Community Catalog](https://gee-community-catalog.org/projects/gfplain250/)
- [USGS historical land cover](https://doi.org/10.5066/F7KK99RR)
- [Annual NLCD Collection 1.2](https://www.usgs.gov/centers/eros/news/annual-nlcd-collection-12-now-available); [MRLC data services](https://www.mrlc.gov/data-services-page)
- [Copernicus CDS satellite land cover](https://cds.climate.copernicus.eu/datasets/satellite-land-cover)
- [Earth Engine PixelGrid specification](https://developers.google.com/earth-engine/reference/rest/v1/PixelGrid)
- [Streamlit Community Cloud deployment](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app)

