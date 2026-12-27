# Floodplain Land Use Change (FPLUC) v1.1.3

An interactive Streamlit adaptation of *Detection of Floodplain Land Use Change Using Web-based Python Programming*, originally developed by Qianjin Zheng and Adnan Rajib, Hydrology and Hydroinformatics Innovation (H2I) Lab, University of Texas at Arlington.

**Streamlit adaptation developed by [Mohammad Shaito, PhD](https://sites.google.com/view/mohammad-shaito/).**

Live app: [Floodplain Land Use Change](https://fplucv1.streamlit.app/). This package is the v1.1.3 display-only update; the live app changes only when you deploy it.

## What changed in v1.1.3 (shared HydroForecast visual design)

- Adopt the same navy-to-teal header, teal control accent, light blue-gray sidebar, text color, page width, metric cards and mobile sidebar hint as [HydroForecast v2.0](https://hydroforecastv2.streamlit.app/).
- Separate Streamlit development credit (Mohammad Shaito, PhD alumnus of CSE@UTA) from the original H2I Lab research attribution (Civil Engineering, UTA); link directly to the original Google Colab notebook in the header and About panel.
- Consolidate the workflow, scientific methodology, limitations and prior improvements in an About and how to use FPLUC panel.
- Show the developer-supplied, clickable CSE@UTA logo under the developer's academic background and the clickable Civil Engineering department signature under the original H2I research credit. Both logos open their official UTA department websites in a new tab. The full original artwork scales proportionally with responsive padding, without extra click-instruction captions. H2I remains credited by name and link; no separate lab logo is used. See [assets/branding/README.md](assets/branding/README.md) for sources, permissions and filenames.
- Preserve all source, authentication, scientific algorithms, analysis grid, class definitions, visualization layers, GeoTIFFs and export schemas. Only the release identifier changes in the exported provenance.

## Previous v1.1.2 (map display correction)

- Fix a display-only reprojection error that painted some transparent, non-floodplain cells as mapped floodplain or other nonzero land-cover/change categories. All category codes, including zero, now survive nearest-neighbor display reprojection without being confused with missing source coverage.
- Apply the correction consistently to the selected-area floodplain preview, all four result map layers and the exported HTML map. Preserve the independent boundary outline and mutually exclusive radio-button controls.
- Scientific grid alignment, Earth Engine authentication and retrieval, source class mappings, comparable-cell logic, area calculations, transition statistics and GeoTIFF export are unchanged. The version number in the header and exported provenance is now 1.1.2.
- Regression test checks exact rendered PNG pixels against independent coordinate-to-source-cell sampling, including interior background, empty floodplain and missing comparable cells.

The v1.1.1 live Fort Worth test (December 27, 2026, Annual NLCD 1985 to 2022, 250 m) reported 147 mapped floodplain cells, 142 unchanged cells and 5 changed cells (9.1875 km² mapped and 0.3125 km² changed; 3.40% of comparable area). The export was correct, but the map overstated the mapped area. The deployed v1.1.2 test on the identical boundary reported the same scientific results. Its four HTML overlays matched the independently sampled raster mask at every display pixel, and all four GeoTIFFs, vector outputs, class comparison and transition CSVs were byte-for-byte identical to v1.1.1.

## Previous v1.1.1 improvements

- Only detected change opens on the result map. Native Leaflet radio controls switch among detected change, floodplain, initial land cover and final land cover without overlapping them. Basemap and study boundary remain independently selectable.
- Display pixels are clipped to the study boundary; v1.1.2 corrects the remaining internal-background transparency defect. The scientific raster and cell-center calculations are unchanged.
- Online floodplain retrieval uses the documented official Earth Engine image, IAHS/GFPLAIN250/v0, instead of the community mosaic. Only valid zero-valued pixels are mapped to 1, before any masked areas are filled with 0. The same expression drives optional global tiles and selected-area extraction. No silent fallback to the previous asset.
- Show study-grid area, mapped-cell count and floodplain percentage in preview, results and metadata. A review notice appears at 90% or higher, not an error and not a scientific cutoff. A zero result is permitted in preview, but the change analysis halts if there is no mapped floodplain.
- All eight Python modules and the test file include expanded plain-language comments and reading guidance. See [CODE_GUIDE.md](CODE_GUIDE.md).
- Scientific land cover mappings, change rules, NLCD WCS access and original developer credits are preserved.

## Existing v1.1 capabilities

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
4. Reboot the app if necessary. Confirm the new navy/teal header says FPLUC v1.1.3. A first cold start may take time while the dependencies install.
5. Smoke-test a larger Dallas-area polygon around the Trinity River corridor and adjacent upland areas. Select Annual NLCD, 1985 and 2022, 250 m, and the cropped WCS option. Preview the selected floodplain, check the mapped percentage and its spatial pattern, then run the analysis. Check the four result tabs and downloaded ZIP. Also try a smaller upland-only area in preview mode. A zero result is permitted but does not demonstrate zero flood risk. Use an independent authoritative map (e.g. [FEMA Flood Map Service Center](https://msc.fema.gov/)) for comparison in the US. FEMA's regulatory and GFPLAIN's geomorphological methods differ, so expect differences.
6. This patch does not change the official floodplain asset or authentication. The prior live v1.1.2 Fort Worth extraction succeeded with authenticated equal-area WKT. After deploying v1.1.3, repeat the small mixed-coverage case and compare the map with the GeoTIFF before research use.

For local online mode, copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` and replace placeholders privately:

- `EE_PROJECT`: Earth Engine-registered Google Cloud project ID.
- `EE_SERVICE_ACCOUNT_JSON`: complete service-account JSON (triple-single-quoted TOML string or secret table). Alternatively use authorized Google application-default credentials locally.
- `CDS_KEY`: Copernicus CDS personal access token (required only for online ESA/C3S).

Enable the [Earth Engine API](https://developers.google.com/earth-engine/guides/access), grant the service account the required Earth Engine access, and ensure the official GFPLAIN image is accessible. For CDS, accept the satellite-land-cover dataset terms and configure [CDS API access](https://cds.climate.copernicus.eu/how-to-api). Visitors are never asked for these credentials.

## Data

| Source | Year range configured | Coverage and method |
| --- | --- | --- |
| GFPLAIN250m | Static | Geomorphological floodplain map; official IAHS/GFPLAIN250/v0 between 56°S and 60°N; authenticated Earth Engine computePixels |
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

The floodplain mask represents mapped geomorphological floodplain, not a regulatory delineation, predicted flood extent or risk. The denominator for mapped floodplain / study area is all cells whose centers lie within the selected polygon; this is distinct from the comparable land-cover coverage percentage. Masked or absent source data means not mapped, not proven upland. Review high mapped percentages relative to an independent map. A class comparison requires valid land cover in both dates. The result reports change area divided by both comparable floodplain area and total mapped floodplain area, plus comparable coverage. All matrix cells and the chart use comparable cells only.

The default rule counts every unequal category, including decreases in numeric codes. The optional legacy rule counts only a positive numeric difference. The category codes are not ordinal severity or risk measures. In either mode the matrix shows all class-to-class transitions. Intra-class or intermediate changes between the two dates are not detected. A coarser target grid can miss small features and does not improve the accuracy of the source products. Results are grid estimates and may differ from original notebook outputs.

The analysis is capped at 2,000,000 target cells, maximum dimension 9,900; the WCS crop is additionally capped at 20,000,000 native cells. Larger requests may need a coarser grid, smaller study area, or clipped local inputs. National archives and CDS data have size/storage limits; large downloads may not fit shared-cloud resources. Vector exports are capped by complexity, retaining complete GeoTIFFs and an omission note if necessary. HTML previews are resampled and clipped for display, not for area calculation. Map search, basemaps and global tiles require external map services.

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

The included offline tests cover alignment including internal masks and nodata, reclassification, all 49 class transitions and both change rules, grid resolutions, a mock Earth Engine projection fallback, a local end-to-end background job and GIS ZIP, Streamlit UI smoke testing, a simulated official zero-valued masked floodplain image, a wider synthetic mixed/empty floodplain, generated map controls/PNG transparency, and exact category/alpha pixel equivalence to independent nearest-cell sampling. Live MRLC WCS downloads were tested for 1985, 2022 and 2025 during v1.1 development; its retrieval pathway remains unchanged. The deployed v1.1.1 and v1.1.2 apps successfully extracted the official IAHS image with authenticated equal-area WKT and completed the same Fort Worth NLCD comparison. v1.1.3 is a display-only package for deployment; its online data access has not been retested on the public site. The nationwide archive, original USGS lookup and CDS were not verified live. Verify these with owner credentials and actual source data after deployment. Testing does not establish the scientific accuracy of source products.

## References and official resources

- [Original H2I Floodplain Land Use Change notebook](https://colab.research.google.com/drive/1vmIaUCkL66CoTv4rNRIWpJXYXp4TlAKd?usp=sharing)
- Nardi et al. (2019), [GFPLAIN250m](https://doi.org/10.1038/sdata.2018.309); [official Earth Engine catalog](https://developers.google.com/earth-engine/datasets/catalog/IAHS_GFPLAIN250_v0)
- [USGS historical land cover](https://doi.org/10.5066/F7KK99RR)
- [Annual NLCD Collection 1.2](https://www.usgs.gov/centers/eros/news/annual-nlcd-collection-12-now-available); [MRLC data services](https://www.mrlc.gov/data-services-page)
- [Copernicus CDS satellite land cover](https://cds.climate.copernicus.eu/datasets/satellite-land-cover)
- [Earth Engine PixelGrid specification](https://developers.google.com/earth-engine/reference/rest/v1/PixelGrid)
- [Streamlit Community Cloud deployment](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app)

