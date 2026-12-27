# FPLUC v1.1.3: scientific documentation record

## Scope and attribution

Streamlit adaptation: Mohammad Shaito, Ph.D. Original research: Qianjin Zheng and Adnan Rajib, H2I Lab, University of Texas at Arlington. See the original notebook link in the application. Preserve existing licensing and attribution. This initial record is based on the repository README and prior development records, not a new source audit.

## Scientific workflow

Equal-area categorical raster comparison; GFPLAIN250 mask; comparable-cell denominator; harmonized class transitions; optional legacy positive-code difference.

Relevant code: analysis.py, processing.py, sources.py, exports.py, visualization.py, jobs.py, app.py. See the repository README for existing installation, workflow and deployment instructions. Exact function-level equations, units and notebook-cell correspondence require source review before certification.

## Historical validation and limitations

Prior Fort Worth 250 m benchmark: 147 mapped cells, 5 changed, 0.3125 km² changed; 3.40% of comparable floodplain. Prior display regression preserved exports; current live rerun pending.

These are historical results, not tests rerun for this documentation commit. Do not interpret regression parity as independent scientific accuracy.

## Reproducibility checklist

- Record commit SHA, Python version and installed dependency versions.
- Record source dataset identifiers, retrieval date, input parameters, units and spatial or temporal coverage.
- Archive input fixtures, output tables and applicable raster metadata; exclude credentials and private inputs.
- Run existing repository tests and compare identical-input outputs against the baseline.
- Before changing Python comments or docstrings, compare parsed executable ASTs, compile both revisions and rerun regression tests. Record failures and skipped checks explicitly.

## Change control

This initial documentation file adds no executable code. Keep production main unchanged until review. Detailed function documentation, verified notebook mapping and fresh regression results are pending.
