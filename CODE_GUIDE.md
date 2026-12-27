# Reading the FPLUC v1.1.3 code without a computer science background

**Streamlit adaptation developed by [Mohammad Shaito, PhD](https://sites.google.com/view/mohammad-shaito/).** Original Python tool: Qianjin Zheng and Adnan Rajib, H2I Lab, University of Texas at Arlington.

The application follows the same basic research workflow as a conventional GIS analysis. The software divides the work among eight Python files. The source contains explanatory comments (lines starting with `#`) and explanatory text at the beginning of files and functions (called docstrings). They explain what the instructions do and why they are needed, rather than merely repeating the Python syntax.

## Suggested reading order

| File | What it does, in ordinary language |
| --- | --- |
| app.py | Web page, settings, map drawing, help tooltips, and displays the results. Start here. |
| config.py | Lists the datasets, supported years, grid resolutions, category definitions and mapping of original classes to seven broader groups. |
| processing.py | The entire analysis workflow, in chronological order. |
| sources.py | Downloads the three input products securely or prepares provider data. |
| analysis.py | Builds the analysis grid, aligns rasters, applies the floodplain and land cover class rules, calculates changes and creates tables. |
| visualization.py | Gives the outputs colors, makes interactive maps and separates the map layers. |
| exports.py | Saves scientific rasters, vectors, tables, provenance and maps into a ZIP. |
| jobs.py | Keeps the interface responsive, tracks elapsed time and handles cancellation. |
| tests/test_fpluc.py | Verifies known example results and guards against software regressions. |

## The scientific workflow

1. A researcher draws or uploads a polygon, chooses two years, the land cover provider, and the analysis resolution. The app verifies that the inputs are suitable.
2. The polygon is transformed to an equal-area coordinate system (EPSG:6933) and assigned to an aligned cell grid. At 250 m, every whole cell represents 62,500 m² or 0.0625 km².
3. The official GFPLAIN250 Earth Engine image has a documented band called `flood` with valid value zero. The code first identifies valid zeros and preserves the source mask; afterward it converts those cells to 1 (mapped floodplain) and masked/background cells to 0 (not mapped). Value zero in our result is not a guarantee of absence of floodplain or hazard. Local inputs instead must already use the 1/0 convention.
4. Obtain the initial and final categorical land cover products. MRLC's WCS mode retrieves a smaller native 30 m crop, not a colored basemap picture. Nearest-neighbor resampling aligns categorical data so class labels are not averaged.
5. Use the original class lookup tables to classify the products into seven categories. Compare a cell only if it is in mapped floodplain and both dates have a recognized class. A change between two classes is counted irrespective of code direction by default. The optional legacy positive-difference rule does not indicate severity.
6. Count whole cells and multiply by their area. Use the 7-by-7 transition matrix to count each initial/final category pairing. Row sums report the initial area and column sums report the final area; diagonal cells represent unchanged classes.
7. Draw the selected analytical layer and export reproducible data. The browser colors and display clipping are for visualization only. v1.1.2 temporarily shifts the display category codes before reprojection so real zero-valued background cells remain transparent; the original analysis arrays stay unchanged. Use the GeoTIFF and CSV for measurements.

## Four related percentages

Suppose a synthetic study contains 100 equally sized grid cells. 40 are mapped floodplain, 32 of those contain recognized land cover at both dates, and 8 of the comparable cells changed.

| Metric | Calculation | Example |
| --- | --- | --- |
| Mapped floodplain / study grid | 40 / 100 × 100 | 40% |
| Comparable coverage / mapped floodplain | 32 / 40 × 100 | 80% |
| Change / comparable | 8 / 32 × 100 | 25% |
| Change / mapped floodplain | 8 / 40 × 100 | 20% |

Missing land cover does not count as unchanged. A high mapped floodplain percentage may be legitimate for a deliberately floodplain-focused area. The 90% alert is only a reminder to review the result, not an automatic rejection or adjustment.

## A few programming terms

- **Function:** Named instructions that perform one task, such as computing a percentage.
- **Array:** A grid of numbers; a raster is an array whose cell locations are known.
- **Dictionary:** Named values, such as a table relating NLCD codes to broad land cover classes.
- **Mask / nodata:** Information about cells that should be excluded. A numerical value of zero and missing data are not always the same thing.
- **CRS / projection:** Rules connecting geographic coordinates to real locations; equal-area grids permit area estimates.
- **API:** A data-provider interface to request geographic data.
- **Provenance:** Source, date, access method, coordinate system, processing assumptions, and other information necessary to interpret or reproduce results.
- **Background worker:** Runs the analysis separately from the webpage so progress and elapsed time can update.
- **Automated test:** A small controlled example with known expected output; it checks the software but does not validate the scientific source data.

## Deployment validation

After updating the existing FPLUC repository and opening the app at [fplucv1.streamlit.app](https://fplucv1.streamlit.app/), check that the header shows v1.1.3. Preview a wide study area including both the Trinity River corridor in Dallas and surrounding uplands, then preview a smaller upland-only area. Review the geographic pattern and mapped percentages. If the preview shows all cells mapped, compare the result with the official GFPLAIN source and an independent dataset. The app's new notice helps flag whole-area coverage but cannot decide whether it is correct.

Independently review the study against the [FEMA Flood Map Service Center](https://msc.fema.gov/) as a contextual reference in the US. GFPLAIN is geomorphological, while FEMA maps are regulatory flood hazard information; they need not coincide. A formal scientific validation would require a defined, appropriate reference dataset, harmonized scale/definitions and quantitative accuracy assessment.

### References

- [Official GFPLAIN250m Earth Engine catalog](https://developers.google.com/earth-engine/datasets/catalog/IAHS_GFPLAIN250_v0)
- [Nardi et al. (2019), GFPLAIN250m](https://doi.org/10.1038/sdata.2018.309)
- [MRLC data services](https://www.mrlc.gov/data-services-page)
- [Leaflet layers control](https://leafletjs.com/reference.html#control-layers)
- [Streamlit documentation](https://docs.streamlit.io/)
