"""Secure data retrieval and floodplain export.

Uses the tested authenticated computePixels/WKT approach from the December 26
application. No visitor enters Google credentials and no credential is committed.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import shutil
import zipfile
from pathlib import Path

import cdsapi
import ee
import gdown
import numpy as np
import pandas as pd
import rasterio
import requests
import rioxarray
import streamlit as st
import xarray as xr
from rasterio.features import geometry_mask
from rasterio.warp import Resampling, reproject, transform_bounds
from shapely.geometry import mapping

from config import GFP_COLLECTION, USGS_LOOKUP, NLCD_BASE, CDS_URL, GRID_CRS, GRID_SCALE, RECLASS, MAX_ANALYSIS_CELLS
from analysis import build_grid, write_raster, inside_mask


def setting(name, default=""):
    """Read a Streamlit secret or environment variable without requiring a secrets file."""
    try:
        value = st.secrets.get(name)
        if value is not None:
            return value
    except (FileNotFoundError, st.errors.StreamlitSecretNotFoundError):
        pass
    return os.environ.get(name, default)


_EE_LOCK = threading.RLock()

def ee_lock():
    # Earth Engine's Python client has process-global initialization state.
    return _EE_LOCK


# A public error reference identifies the failing stage without revealing a key,
# signed URL, project identifier, or raw Google error to visitors.
EE_LOG = logging.getLogger("fpluc.earth_engine")
EE_HINTS = {
    "EE-101": "Set EE_PROJECT to an Earth Engine-registered project ID.",
    "EE-102": "EE_SERVICE_ACCOUNT_JSON is not a complete, valid service-account JSON document.",
    "EE-103": "The JSON key could not be loaded. Verify the private key is intact and belongs to the service account.",
    "EE-104": "No usable server credentials found. Configure EE_SERVICE_ACCOUNT_JSON or authorized application default credentials.",
    "EE-105": "Google rejected the service-account token. Verify the account and key are enabled and valid.",
    "EE-106": "Enable the Earth Engine API for the configured project.",
    "EE-107": "Register the configured project for Earth Engine and verify its eligibility.",
    "EE-108": "Check the service account's Earth Engine Resource Viewer and Service Usage Consumer permissions.",
    "EE-109": "The configured Google Cloud project is invalid or not accessible.",
    "EE-110": "A Google quota or rate limit was reached. Review the project quotas.",
    "EE-199": "Earth Engine connection failed for an unclassified reason; verify project access and service health.",
}


class EarthEngineConnectionError(RuntimeError):
    """Public error with a non-secret diagnostic reference."""

    def __init__(self, code):
        self.code = code
        super().__init__(
            "The floodplain data service is temporarily unavailable. "
            "Please try again later or contact the app administrator. "
            f"Reference: {code}."
        )


def service_account_info():
    service_json = setting("EE_SERVICE_ACCOUNT_JSON")
    if not service_json:
        return None
    info = json.loads(service_json) if isinstance(service_json, str) else dict(service_json)
    if not isinstance(info, dict) or info.get("type") != "service_account":
        raise ValueError("Invalid service-account document")
    if any(not isinstance(info.get(field), str) or not info[field].strip()
           for field in ("client_email", "private_key", "token_uri")):
        raise ValueError("Required credential fields missing")
    return info


def configured_ee_project():
    """Read only owner-controlled configuration, never visitor input."""
    project = str(setting("EE_PROJECT", "")).strip()
    if project:
        return project
    try:
        info = service_account_info()
        return str(info.get("project_id", "")).strip() if info else ""
    except (ValueError, TypeError, KeyError):
        return ""


def classify_ee_error(exc, stage):
    # Inspect provider text only in memory. Never log or expose the raw exception.
    if stage == "project":
        return "EE-101"
    if stage == "parse":
        return "EE-102"
    if stage == "key":
        return "EE-103"
    msg = str(exc).lower()
    if any(phrase in msg for phrase in (
        "service_disabled", "api has not been used", "api is disabled",
        "earth engine api is not enabled", "enable the earth engine api",
        "api has not been enabled",
    )):
        return "EE-106"
    if any(phrase in msg for phrase in (
        "not registered", "not signed up", "not enabled for earth engine",
        "earth engine registration", "not authorized to use earth engine",
    )):
        return "EE-107"
    if any(phrase in msg for phrase in (
        "invalid_grant", "invalid jwt", "invalid signature", "account has been deleted",
        "account disabled", "unauthenticated", "invalid credentials",
    )) or type(exc).__name__ == "RefreshError":
        return "EE-105"
    if any(phrase in msg for phrase in (
        "quota", "rate limit", "resource_exhausted", "too many requests", "429",
    )):
        return "EE-110"
    if any(phrase in msg for phrase in (
        "serviceusage.services.use", "permission_denied", "permission denied",
        "does not have permission", "forbidden", "403",
    )):
        return "EE-108"
    if any(phrase in msg for phrase in (
        "project not found", "project does not exist", "invalid project", "invalid consumer",
        "consumer_invalid", "project is not found",
    )):
        return "EE-109"
    if (type(exc).__name__ == "DefaultCredentialsError" or
            any(phrase in msg for phrase in (
                "default credentials", "please authorize access", "earthengine authenticate",
                "no credentials", "could not find credentials",
            ))):
        return "EE-104"
    return "EE-199"


def initialize_ee(project):
    """Connect silently with owner credentials; never prompt a visitor to sign in."""
    stage = "project"
    try:
        if not project.strip():
            raise ValueError("Missing server project")
        stage = "parse"
        info = service_account_info()
        if info:
            stage = "key"
            credentials = ee.ServiceAccountCredentials(
                info["client_email"], key_data=json.dumps(info)
            )
            stage = "connect"
            ee.Initialize(credentials=credentials, project=project.strip())
        else:
            # Local development / servers with existing application default credentials.
            stage = "connect"
            ee.Initialize(project=project.strip())
    except Exception as exc:
        code = classify_ee_error(exc, stage)
        EE_LOG.warning("Earth Engine initialization failed [%s]. %s", code, EE_HINTS[code])
        raise EarthEngineConnectionError(code) from None


def floodplain_preview(project):
    """Optional global layer; map-tile permission is distinct from computePixels."""
    with ee_lock():
        initialize_ee(project)
        try:
            fp = ee.ImageCollection(GFP_COLLECTION).mosaic().select([0]).remap([0], [1])
            return fp.getMapId({"min": 1, "max": 1, "palette": ["002B4D"]})["tile_fetcher"].url_format
        except Exception as exc:
            log_floodplain_provider_error("global map-tile preview", exc)
            raise SourceRetrievalError(
                "Global map-tile preview is unavailable (FP-PREVIEW). "
                "Draw a boundary and use the selected-area preview instead; analysis uses a different Earth Engine API."
            ) from None


# Public server limits prevent unbounded downloads/extraction.
MAX_ARCHIVE_BYTES = 1_500 * 1024 * 1024
MAX_EXPANDED_BYTES = 3 * 1024 * 1024 * 1024
DISK_RESERVE = 350 * 1024 * 1024
MAX_WCS_CELLS = 20_000_000
NLCD_WCS_WORKSPACE = "mrlc_Land-Cover-Native_conus_year_data"
NLCD_WCS_URL = f"https://www.mrlc.gov/geoserver/{NLCD_WCS_WORKSPACE}/wcs"
SOURCE_LOG = logging.getLogger("fpluc.sources")


class SourceRetrievalError(RuntimeError):
    """Safe, service-specific diagnosis suitable for the public UI."""


def source_diagnostic(label, exc):
    # No provider URL, signed request, token or user data reaches the browser.
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    SOURCE_LOG.warning("%s failed (%s, HTTP %s).", label, type(exc).__name__, status)
    return f"HTTP {status}" if status else type(exc).__name__


def _check_disk(destination, additional=0):
    if shutil.disk_usage(Path(destination).parent).free < additional + DISK_RESERVE:
        raise SourceRetrievalError("Insufficient temporary server storage. Choose clipped data or local pre-clipped GeoTIFFs.")


def download_file(url, destination, *, params=None, limit=MAX_ARCHIVE_BYTES,
                  report=None, expected_tiff=False):
    """Stream to disk with byte limits, a deadline, and optional progress."""
    if not url.lower().startswith(("https://", "http://")):
        raise SourceRetrievalError("The source lookup does not provide an HTTP(S) raster URL.")
    destination = Path(destination)
    started = time.monotonic()
    last_notice = started
    received = 0
    try:
        with requests.get(url, params=params, stream=True, timeout=(25, 90)) as response:
            response.raise_for_status()
            declared = response.headers.get("Content-Length", "")
            total = int(declared) if declared.isdigit() else None
            if total and total > limit:
                raise SourceRetrievalError("The requested data exceed the cloud download limit. Use a smaller clipped or local input.")
            if expected_tiff:
                kind = response.headers.get("Content-Type", "").lower()
                if "xml" in kind or "html" in kind or "json" in kind:
                    raise SourceRetrievalError("The coverage service did not return a GeoTIFF. Try a smaller area, available year, or the archive method.")
            _check_disk(destination, total or 0)
            with destination.open("wb") as output:
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    if not chunk:
                        continue
                    received += len(chunk)
                    if received > limit or time.monotonic() - started > 900:
                        raise SourceRetrievalError("The download exceeded the server's 15-minute or size limit. Use clipped or local input.")
                    output.write(chunk)
                    if time.monotonic() - last_notice > 7:
                        _check_disk(destination)
                        if report:
                            progress = f"{received / 1024**2:,.1f} MB"
                            if total:
                                progress += f" of {total / 1024**2:,.1f} MB"
                            report(progress, progress_only=True)
                        last_notice = time.monotonic()
        if received == 0:
            raise SourceRetrievalError("The provider returned an empty file.")
        return destination
    except BaseException:
        destination.unlink(missing_ok=True)
        raise


def extract_member(archive, target, suffix, preferred_name=None):
    """Extract exactly one matching member, with no path traversal or huge expansions."""
    with zipfile.ZipFile(archive) as z:
        members = [m for m in z.infolist() if not m.is_dir() and m.filename.lower().endswith(suffix.lower())]
        if preferred_name:
            match = [m for m in members if Path(m.filename).name.lower() == preferred_name.lower()]
            if match:
                members = match
        if len(members) != 1:
            raise SourceRetrievalError(f"Expected one {suffix} data file in the source archive; found {len(members)}.")
        if members[0].file_size > MAX_EXPANDED_BYTES:
            raise SourceRetrievalError("The source would exceed the cloud extraction limit. Use a clipped or local raster.")
        _check_disk(target, members[0].file_size)
        with z.open(members[0]) as src, Path(target).open("wb") as dst:
            shutil.copyfileobj(src, dst)
    return Path(target)


FP_HINTS = {
    "FP-201": "The GFPLAIN250 collection is inaccessible or missing, or the service account cannot compute pixels.",
    "FP-202": "Earth Engine rejected the request size or computation limits. Try a smaller boundary.",
    "FP-203": "Earth Engine quota or rate limit reached. Check project quotas.",
    "FP-204": "Earth Engine could not compute GFPLAIN250 pixels. Check asset access or service health.",
    "FP-205": "Earth Engine returned a pixel array with an unexpected shape or band.",
    "FP-206": "The local floodplain raster could not be saved. Check server storage and resources.",
    "FP-207": "The study geometry could not be prepared for Earth Engine.",
    "FP-208": "Earth Engine rejected the pixel-grid coordinate reference system.",
}


class FloodplainExtractionError(RuntimeError):
    def __init__(self, code):
        self.code = code
        message = (
            "Earth Engine could not complete the floodplain extraction. "
            "Please try a smaller boundary or contact the app administrator. "
            f"Reference: {code}."
        )
        super().__init__(message)


class FloodplainProjectionError(RuntimeError):
    """Internal signal to retry a rejected CRS on a geographic download grid."""


def is_projection_error(exc):
    msg = str(exc).lower()
    return (
        any(token in msg for token in ("could not parse", "cannot parse", "unable to parse", "failed to parse", "invalid", "not supported", "unsupported", "unrecognized", "not recognized", "unknown"))
        and any(token in msg for token in ("epsg:", "projection", "crs", "projcs", "projcrs", "wkt", "coordinate reference system"))
    )


def sanitized_provider_detail(exc):
    """Owner-only diagnostics; strip credential-like data and URL material."""
    value = str(exc)
    try:
        info = service_account_info() or {}
        for name in ("private_key", "private_key_id", "client_email", "client_id"):
            secret = info.get(name)
            if isinstance(secret, str) and secret:
                value = value.replace(secret, "[REDACTED]")
                value = value.replace(json.dumps(secret)[1:-1], "[REDACTED]")
    except Exception:
        pass
    value = re.sub(r"-----BEGIN [^-]+-----[\s\S]*?-----END [^-]+-----", "[REDACTED KEY]", value)
    value = re.sub(r"https?://[^\s\"']+", "[REDACTED URL]", value)
    value = re.sub(r"(?i)bearer\s+[^\s,;]+", "Bearer [REDACTED]", value)
    value = re.sub(r"(?i)(access_token|refresh_token|id_token|api_key|private_key|client_secret|authorization)([\"']?\s*[:=]\s*)[^\s,;]+", r"\1\2[REDACTED]", value)
    value = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "[REDACTED EMAIL]", value)
    value = re.sub(r"\s+", " ", value).strip()
    # This is emitted only to the Streamlit server console, never to visitors.
    return f"{type(exc).__name__}: {value[:800]}"


def log_floodplain_provider_error(stage, exc):
    EE_LOG.warning("Floodplain provider diagnostic (%s): %s", stage, sanitized_provider_detail(exc))


def fail_floodplain(code):
    EE_LOG.warning("Floodplain extraction failed [%s]. %s", code, FP_HINTS[code])
    raise FloodplainExtractionError(code) from None


def classify_floodplain_error(exc):
    message = str(exc).lower()  # Inspect privately; never log raw provider details.
    if any(p in message for p in (
        "quota", "rate limit", "resource_exhausted", "too many requests", "429"
    )):
        return "FP-203"
    if any(p in message for p in (
        "too many pixels", "request size", "maximum grid", "too large",
        "memory limit", "computation timed out", "computation is too large"
    )):
        return "FP-202"
    if any(p in message for p in (
        "permission", "forbidden", "not found", "access denied", "asset not",
        "no bands", "empty image", "403", "404"
    )):
        return "FP-201"
    return "FP-204"


def _decode_floodplain_numpy(pixels, height, width):
    if not isinstance(pixels, np.ndarray) or not pixels.dtype.names or "Floodplain" not in pixels.dtype.names:
        raise ValueError("Expected a structured NumPy array with a Floodplain band.")
    raw = np.asarray(pixels["Floodplain"])
    if raw.shape != (height, width):
        raise ValueError("Returned array does not match the requested grid dimensions.")
    return raw


def _decode_floodplain_geotiff(payload, grid):
    if not isinstance(payload, (bytes, bytearray)):
        raise ValueError("Expected GeoTIFF binary data.")
    with rasterio.MemoryFile(bytes(payload)) as mem:
        with mem.open() as src:
            if src.count != 1 or src.width != grid["width"] or src.height != grid["height"]:
                raise ValueError("Returned GeoTIFF does not match the requested raster dimensions.")
            # When present, verify the provider's spatial metadata against the known grid.
            # If omitted, the explicit computePixels grid determines the pixel locations.
            if src.crs is not None and (
                src.crs != grid["crs"] or not src.transform.almost_equals(grid["transform"], precision=0.0001)
            ):
                raise ValueError("Returned GeoTIFF does not match the requested projection/transform.")
            return src.read(1, masked=True).filled(0)


def _diagnose_floodplain_source(region, request):
    """Only run two tiny owner-facing diagnostics after an unclassified failure."""
    try:
        probe = ee.Image.constant(1).rename("probe").toUint8()
        tiny_grid = dict(request["grid"])
        tiny_grid["dimensions"] = {"width": 1, "height": 1}
        ee.data.computePixels({
            "expression": probe, "fileFormat": "GEO_TIFF", "bandIds": ["probe"],
            "grid": tiny_grid,
        })
        EE_LOG.warning("Floodplain provider diagnostic: authenticated one-pixel compute succeeded.")
    except Exception as exc:
        log_floodplain_provider_error("one-pixel compute", exc)
    try:
        count = ee.ImageCollection(GFP_COLLECTION).filterBounds(region).size().getInfo()
        if isinstance(count, (int, float)):
            EE_LOG.warning("Floodplain provider diagnostic: %d GFPLAIN250 images intersect the requested study area.", int(count))
    except Exception as exc:
        log_floodplain_provider_error("GFPLAIN250 source availability", exc)


def fetch_floodplain_pixels(request, grid, region, allow_projection_fallback=False):
    """Try NumPy encoding, then GeoTIFF encoding on the identical authorized grid."""
    try:
        pixels = ee.data.computePixels({**request, "fileFormat": "NUMPY_NDARRAY"})
    except Exception as exc:
        log_floodplain_provider_error("NumPy computePixels request", exc)
        if is_projection_error(exc):
            if allow_projection_fallback:
                raise FloodplainProjectionError() from None
            fail_floodplain("FP-208")
        code = classify_floodplain_error(exc)
        # Avoid redundant expensive requests on known quota, permission or size failures.
        if code != "FP-204":
            fail_floodplain(code)
    else:
        try:
            return _decode_floodplain_numpy(pixels, grid["height"], grid["width"])
        except Exception as exc:
            log_floodplain_provider_error("NumPy response decoding", exc)

    try:
        payload = ee.data.computePixels({**request, "fileFormat": "GEO_TIFF"})
    except Exception as exc:
        log_floodplain_provider_error("GeoTIFF computePixels retry", exc)
        if is_projection_error(exc):
            if allow_projection_fallback:
                raise FloodplainProjectionError() from None
            fail_floodplain("FP-208")
        code = classify_floodplain_error(exc)
        if code == "FP-204":
            _diagnose_floodplain_source(region, request)
        fail_floodplain(code)
    try:
        raw = _decode_floodplain_geotiff(payload, grid)
    except Exception as exc:
        log_floodplain_provider_error("GeoTIFF response decoding", exc)
        fail_floodplain("FP-205")
    EE_LOG.info("Floodplain pixels retrieved with authenticated GeoTIFF fallback.")
    return raw


def ee_grid_definition(grid, *, explicit_wkt=False):
    """Convert a raster grid to the Earth Engine PixelGrid REST schema."""
    t = grid["transform"]
    crs = grid["crs"]
    definition = {
        "dimensions": {"width": grid["width"], "height": grid["height"]},
        "affineTransform": {
            "scaleX": t.a, "shearX": t.b, "translateX": t.c,
            "shearY": t.d, "scaleY": t.e, "translateY": t.f,
        },
    }
    # The deployed EE service rejected the EPSG:6933 identifier even for a
    # constant one-pixel image. Supply its full, equivalent WKT1 definition.
    if explicit_wkt:
        definition["crsWkt"] = crs.to_wkt(version="WKT1_GDAL")
    else:
        definition["crsCode"] = crs.to_string()
    return definition


def geographic_download_grid(grid):
    """Build a WGS84 grid that covers the entire equal-area target."""
    t = grid["transform"]
    bounds = rasterio.transform.array_bounds(grid["height"], grid["width"], t)
    west, south, east, north = transform_bounds(grid["crs"], "EPSG:4326", *bounds)
    # A 0.0019 degree step is at most ~250 m in either EPSG:6933 axis.
    # Include one extra cell of source coverage on each edge, then restore
    # the exact final grid locally using nearest-neighbor resampling.
    step = GRID_SCALE / 130_000.0
    left = max(-180.0, west - step)
    top = min(90.0, north + step)
    right = min(180.0, east + step)
    bottom = max(-90.0, south - step)
    width = max(1, int(np.ceil((right - left) / step)))
    height = max(1, int(np.ceil((top - bottom) / step)))
    if width > 9_900 or height > 9_900 or width * height > 25_000_000:
        fail_floodplain("FP-202")
    return {
        "crs": rasterio.crs.CRS.from_epsg(4326),
        "transform": rasterio.transform.from_bounds(left, bottom, right, top, width, height),
        "width": width,
        "height": height,
    }


def export_floodplain(aoi, project, out_path, resolution=GRID_SCALE):
    """Request the original GFPLAIN250 mask on the selected aligned grid."""
    grid = build_grid(aoi, resolution)
    height, width, transform = grid["height"], grid["width"], grid["transform"]
    projected = aoi.to_crs(GRID_CRS)
    grid["floodplain_extraction"] = "Authenticated Earth Engine computePixels; equal-area WKT"
    geom = aoi.geometry.iloc[0]
    with ee_lock():
        initialize_ee(project)
        try:
            region = ee.Geometry(
                json.loads(json.dumps(mapping(geom))),
                proj="EPSG:4326", geodesic=False,
            )
        except Exception as exc:
            log_floodplain_provider_error("prepare study geometry", exc)
            fail_floodplain("FP-207")
        try:
            # Preserve the notebook's original GFPLAIN250 mask (raw 0 -> 1).
            floodplain = (
                ee.ImageCollection(GFP_COLLECTION)
                .filterBounds(region).mosaic().select([0]).clip(region)
                .remap([0], [1]).rename("Floodplain")
                .unmask(0, sameFootprint=False).clip(region).toUint8()
            )
        except Exception as exc:
            log_floodplain_provider_error("build GFPLAIN250 expression", exc)
            fail_floodplain(classify_floodplain_error(exc))

        request = {
            "expression": floodplain,
            "bandIds": ["Floodplain"],
            "grid": ee_grid_definition(grid, explicit_wkt=True),
        }
        try:
            raw = fetch_floodplain_pixels(request, grid, region, allow_projection_fallback=True)
        except FloodplainProjectionError:
            EE_LOG.warning("Earth Engine rejected the equal-area projection; retrying with EPSG:4326 and local equal-area reprojection.")
            grid["floodplain_extraction"] = "Authenticated Earth Engine computePixels; EPSG:4326 fallback, local nearest-neighbor"
            source_grid = geographic_download_grid(grid)
            source_request = {**request, "grid": ee_grid_definition(source_grid)}
            # Download the same categorical mask in a supported CRS.
            source = fetch_floodplain_pixels(source_request, source_grid, region)
            try:
                raw = np.zeros((height, width), dtype="uint8")
                reproject(
                    source=np.asarray(source, dtype="uint8"), destination=raw,
                    src_transform=source_grid["transform"], src_crs=source_grid["crs"],
                    dst_transform=transform, dst_crs=grid["crs"], dst_nodata=0,
                    resampling=Resampling.nearest,
                )
            except Exception as exc:
                log_floodplain_provider_error("local geographic raster reprojection", exc)
                fail_floodplain("FP-205")

    try:
        inside = geometry_mask(
            [mapping(projected.geometry.iloc[0])], transform=transform,
            out_shape=(height, width), invert=True,
        )
        flood = ((raw == 1) & inside).astype("uint8")
    except FloodplainExtractionError:
        raise
    except Exception:
        fail_floodplain("FP-205")
    if not flood.any():
        raise ValueError("No GFPLAIN250 floodplain pixels were found in the selected boundary.")
    try:
        write_raster(out_path, flood, grid, nodata=0)
    except Exception:
        fail_floodplain("FP-206")
    return flood, grid


def validate_raster_file(path, *, source, max_pixels=None):
    """Preflight a provider response: genuine single-band georeferenced categorical TIFF."""
    try:
        with rasterio.open(path) as ds:
            if ds.count != 1 or ds.crs is None or ds.width < 1 or ds.height < 1:
                raise SourceRetrievalError("The provider returned an invalid or noncategorical raster.")
            if max_pixels and ds.width * ds.height > max_pixels:
                raise SourceRetrievalError("The coverage response is larger than the permitted clipped area.")
            if np.dtype(ds.dtypes[0]).kind not in "iu":
                raise SourceRetrievalError("Expected integer-valued land-cover classes, not continuous surface data.")
            # Inspect a small sample for impossible class values (known nodata allowed).
            # Full matched data coverage is independently checked during alignment.
            sample = ds.read(1, out_shape=(min(ds.height, 128), min(ds.width, 128)), masked=True,
                             resampling=Resampling.nearest)
            values = sample.compressed()
            if values.size and not np.isin(values, list(RECLASS[source]) + [0, 255]).any():
                raise SourceRetrievalError("The returned raster contains no recognizable source class codes.")
    except SourceRetrievalError:
        raise
    except Exception as exc:
        raise SourceRetrievalError("The source response is not a readable georeferenced GeoTIFF.") from exc


def download_usgs_pair(years, work, report=None):
    """Use the notebook's authorized public year-to-raster lookup table."""
    archive = work / "USGS_lookup_table.zip"
    try:
        output = gdown.download(USGS_LOOKUP, str(archive), fuzzy=True, quiet=True)
        if not output or not archive.exists() or archive.stat().st_size > 10 * 1024 * 1024:
            raise SourceRetrievalError("The original USGS year lookup table is unavailable.")
        table_path = extract_member(archive, work / "lookup.csv", ".csv", "USGS_lookup_table.csv")
        table = pd.read_csv(table_path)
        if not {"Year", "Link"}.issubset(table.columns):
            raise SourceRetrievalError("The USGS lookup table has changed; expected Year and Link columns.")
    except SourceRetrievalError:
        raise
    except Exception as exc:
        source_diagnostic("USGS lookup", exc)
        raise SourceRetrievalError("The USGS year lookup archive could not be accessed. Check provider access or use local input.") from None
    paths, provenance = [], []
    for year in years:
        if report:
            report(f"USGS modeled land cover, {year}")
        rows = table.loc[pd.to_numeric(table["Year"], errors="coerce").eq(year), "Link"].dropna()
        if len(rows) != 1:
            raise SourceRetrievalError(f"The original USGS lookup has no unique source for {year}.")
        url = str(rows.iloc[0])
        try:
            path = download_file(url, work / f"USGS_{year}.tif", report=report)
            validate_raster_file(path, source="USGS")
        except SourceRetrievalError:
            raise
        except Exception as exc:
            code = source_diagnostic(f"USGS {year}", exc)
            raise SourceRetrievalError(f"USGS {year} raster could not be retrieved ({code}). Check year availability or use local GeoTIFFs.") from None
        paths.append(path)
        provenance.append({"year": year, "provider": "USGS modeled historical land cover",
                           "access": "Original public Google Drive lookup", "lookup": USGS_LOOKUP})
    return paths, provenance


def nlcd_wcs_request(aoi, year):
    """Construct a native 30 m, EPSG:5070, date-specific WCS crop.

    MRLC's published Land Cover WCS uses a time dimension and returns an actual
    categorical GeoTIFF rather than a colored WMS map. Both dates use one mode.
    """
    west, south, east, north = aoi.to_crs("EPSG:5070").total_bounds
    # Pad one native pixel and snap outward. Keep provider CRS/resolution.
    x0, y0 = np.floor((np.array([west, south]) - 30) / 30) * 30
    x1, y1 = np.ceil((np.array([east, north]) + 30) / 30) * 30
    width, height = int(round((x1-x0)/30)), int(round((y1-y0)/30))
    if min(width, height) < 1 or width * height > MAX_WCS_CELLS or max(width, height) > 8000:
        raise SourceRetrievalError(
            "The native 30 m NLCD coverage request is too large. Select a smaller study boundary, explicitly choose the nationwide archive, or upload pre-clipped data."
        )
    return {
        "service":"WCS", "version":"1.0.0", "request":"GetCoverage",
        "coverage": f"{NLCD_WCS_WORKSPACE}:{NLCD_WCS_WORKSPACE.removeprefix('mrlc_')}",
        "CRS":"EPSG:5070", "BBOX":f"{x0:.0f},{y0:.0f},{x1:.0f},{y1:.0f}",
        "time":f"{year}-01-01T00:00:00.000Z", "format":"image/geotiff",
        "resx":30, "resy":30,
    }


def download_nlcd(year, work, aoi, method="wcs", report=None):
    """Read a small categorical WCS crop or an explicitly selected C1V2 archive."""
    try:
        if method == "wcs":
            request = nlcd_wcs_request(aoi, year)
            path = download_file(NLCD_WCS_URL, work / f"NLCD_{year}_WCS.tif",
                                 params=request, limit=128 * 1024 * 1024, report=report, expected_tiff=True)
            validate_raster_file(path, source="NLCD", max_pixels=MAX_WCS_CELLS + 100_000)
            # Confirm that the returned raster covers the requested area in native
            # units, rather than accepting a geographic overlay or whole-world tile.
            with rasterio.open(path) as ds:
                if ds.crs != rasterio.crs.CRS.from_epsg(5070):
                    raise SourceRetrievalError("NLCD coverage service returned an unexpected coordinate system.")
                if abs(ds.res[0]-30) > 0.1 or abs(ds.res[1]-30) > 0.1:
                    raise SourceRetrievalError("NLCD coverage service returned an unexpected grid resolution.")
                requested = [float(v) for v in request["BBOX"].split(",")]
                if any(abs(actual-expected) > 60 for actual,expected in zip(ds.bounds, requested)):
                    raise SourceRetrievalError("NLCD coverage response does not match the requested spatial extent.")
                response_grid = {"bounds":list(ds.bounds),"width":ds.width,"height":ds.height}
            provenance = {"year":year,"provider":"USGS / MRLC Annual NLCD categorical land cover",
                          "access":"Official MRLC WCS crop, published service collection",
                          "response_grid":response_grid,
                          "url":NLCD_WCS_URL,"native_crs":"EPSG:5070","native_resolution_m":30,
                          "request":request,"collection_note":"Service date was requested explicitly; published service revision may change."}
        elif method == "archive":
            name = f"Annual_NLCD_LndCov_{year}_CU_C1V2"
            url = NLCD_BASE + name + ".zip"
            archive = download_file(url, work / f"{name}.zip", report=report)
            path = extract_member(archive, work / f"{name}.tif", ".tif", name + ".tif")
            archive.unlink(missing_ok=True)
            validate_raster_file(path, source="NLCD")
            provenance = {"year":year,"provider":"USGS / MRLC Annual NLCD categorical land cover",
                          "access":"Nationwide archive, Collection 1.2 (C1V2)","url":url}
        else:
            raise SourceRetrievalError("Unknown NLCD access method.")
        return path, provenance
    except SourceRetrievalError:
        raise
    except Exception as exc:
        code = source_diagnostic(f"NLCD {year} ({method})", exc)
        raise SourceRetrievalError(
            f"NLCD {year} {method} retrieval failed ({code}). Check availability, try a smaller area, or choose the other NLCD method/local GeoTIFFs. No data source was silently substituted."
        ) from None


def download_esa(year, work, aoi, report=None):
    """Keep the notebook version split and subset the categorical NetCDF locally."""
    version = "v2_0_7cds" if year < 2016 else "v2_1_1"
    archive = work / f"ESA_{year}.zip"
    key = setting("CDS_KEY")
    if not key:
        # CDS can also use an owner-configured .cdsapirc on a local workstation.
        if not Path.home().joinpath(".cdsapirc").is_file():
            raise SourceRetrievalError("ESA requires the app owner's CDS_KEY and accepted Copernicus dataset terms.")
    kwargs = {"url": setting("CDS_URL", CDS_URL), "key": key} if key else {}
    try:
        if report:
            report(f"Copernicus request queued for {year}; this service may take several minutes.")
        client = cdsapi.Client(**kwargs, quiet=True, timeout=60, retry_max=6)
        client.retrieve(
            "satellite-land-cover",
            {"variable": "all", "year": [str(year)], "version": [version]},
            str(archive),
        )
        if archive.stat().st_size > MAX_ARCHIVE_BYTES:
            raise SourceRetrievalError("The ESA archive exceeds the cloud storage limit. Use a clipped local GeoTIFF.")
        nc = work / f"ESA_{year}.nc"
        preferred = (
            f"ESACCI-LC-L4-LCCS-Map-300m-P1Y-{year}-v2.0.7cds.nc" if year < 2016
            else f"C3S-LC-L4-LCCS-Map-300m-P1Y-{year}-v2.1.1.nc"
        )
        if zipfile.is_zipfile(archive):
            extract_member(archive, nc, ".nc", preferred)
            archive.unlink(missing_ok=True)
        else:
            archive.rename(nc)
        west, south, east, north = aoi.total_bounds
        output = work / f"ESA_{year}.tif"
        with xr.open_dataset(nc, mask_and_scale=False) as ds:
            data = ds["lccs_class"].squeeze(drop=True)
            if "lat" not in data.dims or "lon" not in data.dims:
                raise SourceRetrievalError("The ESA NetCDF has unexpected coordinate dimensions.")
            # Slice before sorting to avoid materializing a worldwide array.
            lat = slice(north+0.02, south-0.02) if float(data.lat[0]) > float(data.lat[-1]) else slice(south-0.02, north+0.02)
            lon = slice(west-0.02, east+0.02) if float(data.lon[0]) < float(data.lon[-1]) else slice(east+0.02, west-0.02)
            data = data.sel(lat=lat, lon=lon).sortby("lat", ascending=False).sortby("lon")
            if data.sizes["lat"] < 2 or data.sizes["lon"] < 2:
                raise SourceRetrievalError("ESA data could not be subset for this boundary.")
            data.rio.set_spatial_dims(x_dim="lon", y_dim="lat").rio.write_crs("EPSG:4326").rio.to_raster(output)
        nc.unlink(missing_ok=True)
        validate_raster_file(output, source="ESA")
        return output, {"year":year,"provider":"Copernicus ESA / C3S satellite-land-cover",
                        "access":"CDS API then local NetCDF subset","dataset":"satellite-land-cover",
                        "version":version,"url":"https://cds.climate.copernicus.eu/datasets/satellite-land-cover"}
    except SourceRetrievalError:
        raise
    except Exception as exc:
        code = source_diagnostic(f"Copernicus ESA {year}", exc)
        raise SourceRetrievalError(
            f"Copernicus ESA {year} retrieval failed ({code}). Confirm CDS token, dataset terms, version and available storage, or use local input."
        ) from None
