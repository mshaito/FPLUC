"""Automated verification using small synthetic geographic datasets.

These tests check expected calculations, no-data handling, projection
fallback behavior, UI construction and generated output files without cloud
credentials. Synthetic values are deliberately invented so the correct
answer can be calculated by hand. They are not measurements of Dallas.
"""
import io
import re
import base64
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch, MagicMock

import geopandas as gpd
import numpy as np
import rasterio
from rasterio.io import MemoryFile
from shapely.geometry import box, mapping
from pyproj import Transformer
from rasterio.features import geometry_mask

import sources
from analysis import (
    normalized_aoi, validate_selection, build_grid, inside_mask, change_map,
    class_statistics, area_stats, cell_area_km2, _aligned_values, reclassify, floodplain_coverage,
)
from config import CLASS_NAMES, RECLASS, GRID_RESOLUTIONS, NODATA_CHANGE
from processing import run_analysis
from jobs import submit_job
from visualization import (aoi_map, make_result_map, make_preview_map, _display_grid, _add_raster,
                           FLOOD_COLOR, CLASS_COLORS, CHANGE_COLORS, palette_rgba, _base_map)
from PIL import Image


# A small coordinate rectangle near Dallas is convenient for test grids.
def study():
    return normalized_aoi(gpd.GeoDataFrame(geometry=[box(-96.82,32.75,-96.79,32.78)],crs=4326))


# Create a temporary georeferenced raster in memory, optionally with nodata.
def tif_bytes(grid, values, nodata=None, mask=None):
    with MemoryFile() as mem:
        with mem.open(driver="GTiff",width=grid["width"],height=grid["height"],count=1,
                      dtype=values.dtype,crs=grid["crs"],transform=grid["transform"],nodata=nodata) as dst:
            dst.write(values,1)
            if mask is not None:
                dst.write_mask(mask)
        return mem.read()


# Build three tiny artificial grids with known changes and missing values.
def local_fixture():
    aoi=study()
    grid=build_grid(aoi,250)
    inside=inside_mask(aoi,grid)
    flood=inside.astype("uint8")
    initial=np.zeros(flood.shape,dtype="uint8")
    final=initial.copy()
    initial[inside]=6
    final[inside]=2
    # One unchanged cell, one missing final class.
    idx=np.flatnonzero(inside)
    final.flat[idx[0]]=6
    final.flat[idx[1]]=0
    files=[("mask.tif",tif_bytes(grid,flood)),("initial.tif",tif_bytes(grid,initial,0)),
           ("final.tif",tif_bytes(grid,final,0))]
    kwargs=dict(aoi=aoi,source="Harmonized",start=2000,end=2020,resolution=250,
                project="",study_name="SyntheticTest",increases_only=False,
                local_files=files,nlcd_method="wcs")
    return kwargs,grid,len(idx)


# unittest runs each method starting with test_ and compares actual with
# expected outputs. A failure flags a regression for the developer.
class TestFPLUC(unittest.TestCase):
# Check that spacing really determines cell area and invalid input fails.
    def test_resolutions_and_validation(self):
        aoi=study()
        for res in GRID_RESOLUTIONS:
            grid=build_grid(aoi,res)
            self.assertAlmostEqual(cell_area_km2(grid),res**2/1e6)
            self.assertEqual(grid["transform"].a,res)
        with self.assertRaises(ValueError):
            validate_selection(aoi,"NLCD",2020,1985,250)
        with self.assertRaises(ValueError):
            validate_selection(aoi,"NLCD",1985,2020,100)

# Test all 49 class combinations, including 42 off-diagonal transitions.
    def test_all_class_transitions_and_missing(self):
        a=np.repeat(np.arange(1,8,dtype="uint8"),7).reshape(7,7)
        b=np.tile(np.arange(1,8,dtype="uint8"),7).reshape(7,7)
        f=np.ones_like(a)
        grid=build_grid(study(),250)
        for legacy,n in [(False,42),(True,21)]:
            changes,valid=change_map(a,b,f,legacy)
            matrix,counts,classes=class_statistics(a,b,valid,grid)
            self.assertEqual(np.count_nonzero(changes==2),n)
            self.assertTrue((counts.to_numpy()==1).all())
            self.assertEqual(counts.to_numpy().sum(),49)
            self.assertAlmostEqual(classes["Initial (km²)"].sum(),49*0.0625)
            self.assertAlmostEqual(classes["Net change (km²)"].sum(),0)
        a[0,0]=0
        changes,valid=change_map(a,b,f)
        self.assertEqual(changes[0,0],255)
        self.assertEqual(np.count_nonzero(valid),48)

# Verify all original dataset-to-common-category lookup tables.
    def test_reclassification(self):
        for source, group in RECLASS.items():
            raw=np.array([*group,9999,np.nan])
            self.assertEqual(reclassify(raw,source).tolist(),[*group.values(),0,0])

# Do not confuse internal masks, nodata values or fractional data.
    def test_nodata_and_masks(self):
        grid=build_grid(study(),250)
        arr=np.full((grid["height"],grid["width"]),6,dtype="uint8")
        arr[0,0]=255
        mask=np.full_like(arr,255)
        mask[0,1]=0
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/"case.tif"
            p.write_bytes(tif_bytes(grid,arr,255,mask))
            values=_aligned_values(p,grid)
            self.assertTrue(np.isnan(values[0,0]))
            self.assertTrue(np.isnan(values[0,1]))
            self.assertEqual(values[1,1],6)
            p.write_bytes(tif_bytes(grid,np.full(arr.shape,1.5,dtype="float32")))
            with self.assertRaises(ValueError):
                _aligned_values(p,grid)

# Validate ZIP contents, spatial metadata, count totals, and raster codes.
    def test_full_local_workflow_and_archive(self):
        kwargs,grid,n=local_fixture()
        job=submit_job(**kwargs)
        result=job.future.result(timeout=30)
        self.assertEqual(result["count_matrix"].to_numpy().sum(),n-1)
        self.assertAlmostEqual(result["summary"]["change_km2"],(n-2)*0.0625)
        self.assertAlmostEqual(result["summary"]["floodplain_km2"],n*0.0625)
        self.assertEqual(result["summary"]["coverage_pct"],100*(n-1)/n)
        with zipfile.ZipFile(io.BytesIO(result["archive"])) as z:
            self.assertIsNone(z.testzip())
            files={Path(p).name:p for p in z.namelist() if not p.endswith("/")}
            for f in ["Final_Map.tif","floodplain.tif","landuse_initial.tif","landuse_final.tif",
                      "boundary_GCS.shp","floodplain.shp","Final_Map.shp","transition_matrix_cells.csv",
                      "transition_matrix_km2.csv","landcover_comparison.csv","metadata.json","CNC_Map.html"]:
                self.assertIn(f,files)
            metadata=json.loads(z.read(files["metadata.json"]))
            self.assertEqual(metadata["landcover_sources"][0]["filename"],"initial.tif")
            self.assertEqual(len(metadata["landcover_sources"][0]["sha256"]),64)
            with MemoryFile(z.read(files["Final_Map.tif"])) as mem, mem.open() as ds:
                self.assertEqual(ds.crs.to_epsg(),6933)
                self.assertEqual(ds.transform,grid["transform"])
                self.assertEqual(ds.nodata,255)
                self.assertEqual(np.count_nonzero(ds.read(1)==2),n-2)
        self.assertIn("Detected change",result["map_html"])
        self.assertIn("Initial land cover",result["map_html"])

# Pretend to be an Earth Engine response to exercise the fallback path.
    def test_ee_grid_and_geographic_fallback_mock(self):
        aoi=study()
        with tempfile.TemporaryDirectory() as temp:
            for fallback in [False,True]:
                def fetch(req,grid,region,allow_projection_fallback=False):
                    if fallback and allow_projection_fallback:
                        raise sources.FloodplainProjectionError()
                    self.assertIn("crsCode" if fallback else "crsWkt",req["grid"])
                    return np.ones((grid["height"],grid["width"]),dtype="uint8")
                with patch.object(sources,"initialize_ee"),patch.object(sources,"ee",MagicMock()),patch.object(sources,"fetch_floodplain_pixels",side_effect=fetch):
                    flood,grid=sources.export_floodplain(aoi,"mock",Path(temp)/"out.tif",500)
                    self.assertTrue(flood.any())
                    self.assertEqual("EPSG:4326 fallback" in grid["floodplain_extraction"],fallback)
        self.assertIn("geocoder",aoi_map().get_root().render().lower())

    def test_official_mask_expression(self):
        """Simulate the original zero-valued flood band with masked background.

        Both raw pixels have value zero, but only the unmasked one may be
        identified as floodplain. The test checks the order of operations
        and the official asset identifier without contacting Earth Engine.
        """
        class FakeImage:
            def __init__(self, values, valid):
                self.values = np.asarray(values)
                self.valid = np.asarray(valid, dtype=bool)
            def select(self, name):
                if name != "flood":
                    raise AssertionError("Expected official flood band")
                return self
            def eq(self, value):
                return FakeImage(self.values == value, self.valid)
            def mask(self):
                return FakeImage(self.valid, np.ones_like(self.valid))
            def updateMask(self, other):
                return FakeImage(self.values, self.valid & other.values.astype(bool))
            def rename(self, name):
                if name != "Floodplain":
                    raise AssertionError("Unexpected output band name")
                return self
            def toUint8(self):
                return FakeImage(self.values.astype("uint8"), self.valid)
        original = FakeImage([0,0,5],[True,False,True])
        with patch.object(sources.ee,"Image",return_value=original) as factory:
            output=sources.official_floodplain_image()
            factory.assert_called_once_with("IAHS/GFPLAIN250/v0")
        np.testing.assert_array_equal(np.where(output.valid,output.values,0),[1,0,0])

    def test_mixed_and_empty_floodplain_preview(self):
        """Use a wider synthetic study with an artificial floodplain strip."""
        aoi=normalized_aoi(gpd.GeoDataFrame(geometry=[box(-96.92,32.70,-96.72,32.88)],crs=4326))
        with tempfile.TemporaryDirectory() as temp, patch.object(sources,"initialize_ee"),patch.object(sources,"ee",MagicMock()):
            def strip(req,grid,region,allow_projection_fallback=False):
                raw=np.zeros((grid["height"],grid["width"]),dtype="uint8")
                raw[:,grid["width"]//3:grid["width"]//2]=1
                return raw
            with patch.object(sources,"fetch_floodplain_pixels",side_effect=strip):
                f,g=sources.export_floodplain(aoi,"mock",Path(temp)/"mask.tif")
                coverage=floodplain_coverage(aoi,f,g)
                self.assertGreater(coverage["floodplain_pct_study"],0)
                self.assertLess(coverage["floodplain_pct_study"],30)
                self.assertFalse(f[~inside_mask(aoi,g)].any())
            with patch.object(sources,"fetch_floodplain_pixels",side_effect=lambda req,g,region,**kw:np.zeros((g["height"],g["width"]),dtype="uint8")):
                f,g=sources.export_floodplain(aoi,"mock",Path(temp)/"empty.tif",allow_empty=True)
                self.assertEqual(floodplain_coverage(aoi,f,g)["floodplain_pct_study"],0)
                with self.assertRaisesRegex(ValueError,"No GFPLAIN250"):
                    sources.export_floodplain(aoi,"mock",Path(temp)/"empty.tif")
            with patch.object(sources,"fetch_floodplain_pixels",side_effect=lambda req,g,region,**kw:np.full((g["height"],g["width"]),7,dtype="uint8")):
                with self.assertRaises(sources.FloodplainExtractionError):
                    sources.export_floodplain(aoi,"mock",Path(temp)/"invalid.tif")

    def test_exclusive_map_control_and_transparency(self):
        """Confirm only the change group is attached to the map at startup.

        Also inspect the PNG alpha channel to ensure unmapped/background
        pixels stay transparent and no rectangular blue backdrop is drawn.
        """
        aoi=study()
        grid=build_grid(aoi,250)
        f=inside_mask(aoi,grid).astype("uint8")
        f[:,grid["width"]//2:]=0
        a=np.where(f,6,0).astype("uint8")
        b=np.where(f,2,0).astype("uint8")
        c,valid=change_map(a,b,f)
        html=make_result_map(aoi,f,a,b,c,grid,area_stats(f,c,valid,grid),1985,2022,False)
        for label,visible in [("Detected change",True),("Floodplain",False),("Initial land cover (1985)",False),("Final land cover (2022)",False)]:
            match=re.search(r'"'+re.escape(label)+r'"\s*:\s*(feature_group_[a-f0-9]+)',html)
            self.assertIsNotNone(match,label)
            self.assertEqual(bool(re.search(re.escape(match.group(1))+r"\.addTo\(map_",html)),visible,label)
        self.assertIn('collapsed: false',html)
        m=_base_map(aoi)
        layer=_add_raster(m,f,grid,_display_grid(grid),{1:FLOOD_COLOR},"Test",True,aoi=aoi)
        image_overlay=next(iter(layer._children.values()))
        png=base64.b64decode(image_overlay.url.split(",",1)[1])
        alpha=np.asarray(Image.open(io.BytesIO(png)))[:,:,3]
        self.assertTrue((alpha==0).any())
        self.assertTrue((alpha>0).any())

    def test_display_preserves_zero_and_all_categories(self):
        """Verify exact PNG pixels against independent source-center sampling.

        Transparent pixels outside the boundary alone do NOT prove that
        interior non-floodplain pixels are transparent. The v1.1.1 warp
        filled internal zeros, so use a mixed floodplain, an internal gap,
        valid land-cover classes, change and missing data in the same test.
        """
        aoi = study()
        grid = build_grid(aoi, 250)
        inside = inside_mask(aoi, grid)
        rows, cols = np.indices(inside.shape)
        # An irregular strip and disjoint patch include background cells
        # entirely surrounded by nonzero categories.
        f = (inside & (((cols >= 2) & (cols < grid["width"]//2+2)) |
                       ((rows >= 3) & (rows < 6) & (cols > grid["width"]//2+2)))).astype("uint8")
        f[4:6, 3:5] = 0
        a = np.where(f == 1, ((rows + cols) % 7) + 1, 0).astype("uint8")
        b = np.where(f == 1, ((rows + cols + (cols % 2)) % 7) + 1, 0).astype("uint8")
        idx = np.flatnonzero(f == 1)
        b.flat[idx[0]] = 0  # Missing final classification in mapped floodplain.
        c, valid = change_map(a, b, f)
        arrays_before = [x.copy() for x in (f, a, b, c)]

        transform, width, height, _ = _display_grid(grid)
        # Compute each preview pixel center with a separate inverse
        # coordinate transform, not with GDAL's reproject mask semantics.
        rr, cc = np.indices((height, width), dtype=float)
        x = transform.c + (cc + .5) * transform.a
        y = transform.f + (rr + .5) * transform.e
        sx, sy = Transformer.from_crs("EPSG:3857", grid["crs"], always_xy=True).transform(x, y)
        source_col, source_row = (~grid["transform"]) * (sx, sy)
        sr, sc = np.floor(source_row).astype(int), np.floor(source_col).astype(int)
        display_inside = geometry_mask([mapping(aoi.to_crs(3857).geometry.iloc[0])],
                                       out_shape=(height, width), transform=transform, invert=True)
        sample = ((sr >= 0) & (sc >= 0) & (sr < f.shape[0]) &
                  (sc < f.shape[1]) & display_inside)

        def expected_rgba(data, colors):
            expected = np.zeros((height, width), dtype="uint8")
            expected[sample] = data[sr[sample], sc[sample]]
            return palette_rgba(colors)[expected]

        def overlays(html):
            return [np.asarray(Image.open(io.BytesIO(base64.b64decode(encoded))).convert("RGBA"))
                    for encoded in re.findall(r"data:image/png;base64,([A-Za-z0-9+/=]+)", html)]

        expected_flood = expected_rgba(f, {1:FLOOD_COLOR})
        self.assertTrue(((expected_flood[:, :, 3] == 0) & display_inside).any())
        self.assertTrue((expected_flood[:, :, 3] > 0).any())
        preview = overlays(make_preview_map(aoi, f, grid))
        self.assertEqual(len(preview), 1)
        np.testing.assert_array_equal(preview[0], expected_flood)
        empty_preview = overlays(make_preview_map(aoi, np.zeros_like(f), grid))[0]
        self.assertFalse(empty_preview[:, :, 3].any())

        change_display = np.zeros_like(f)
        change_display[c == 1] = 1
        change_display[c == 2] = 2
        change_display[(f == 1) & (c == NODATA_CHANGE)] = 3
        results = overlays(make_result_map(aoi, f, a, b, c, grid,
                           area_stats(f, c, valid, grid), 1985, 2022, False))
        expected = [expected_rgba(change_display, CHANGE_COLORS), expected_flood,
                    expected_rgba(a, CLASS_COLORS), expected_rgba(b, CLASS_COLORS)]
        self.assertEqual(len(results), 4)
        for actual, reference in zip(results, expected):
            np.testing.assert_array_equal(actual, reference)
        for actual, original in zip((f, a, b, c), arrays_before):
            np.testing.assert_array_equal(actual, original)

# A smoke test starts the interface and checks essential controls/results.
    def test_optional_brand_assets(self):
        from app import available_brand_assets
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            self.assertEqual(available_brand_assets(directory), [])
            (directory / "uta_civil_engineering.png").write_bytes(b"not a PNG")
            Image.new("RGB", (20,5), "white").save(directory / "cselogo_black_gray_blue_2007.webp")
            assets = available_brand_assets(directory)
            self.assertEqual([item[0].name for item in assets], ["cselogo_black_gray_blue_2007.webp"])
            Image.new("RGB", (20,5), "white").save(directory / "uta_civil_engineering.png")
            self.assertEqual(len(available_brand_assets(directory)), 2)
            # Do not show a stale optional H2I logo even if it exists.
            Image.new("RGB", (10,5), "white").save(directory / "h2i_lab.png")
            self.assertEqual(len(available_brand_assets(directory)), 2)

    def test_streamlit_smoke(self):
        from streamlit.testing.v1 import AppTest
        a=AppTest.from_file(str(Path(__file__).resolve().parents[1]/"app.py")).run(timeout=30)
        self.assertFalse(a.exception)
        self.assertTrue(any("Mohammad Shaito, PhD" in el.value for el in a.markdown))
        self.assertTrue(any("About and how to use FPLUC" in exp.label for exp in a.expander))
        self.assertTrue(any("linear-gradient(120deg,#132d44,#245a68)" in el.value for el in a.markdown))
        self.assertTrue(any("Original research tool" in el.value and "Department of Civil Engineering" in el.value for el in a.markdown))
        self.assertTrue(any("PhD alumnus" in el.value and "CSE@UTA" in el.value for el in a.markdown))
        self.assertTrue(any("Open original Google Colab notebook" in el.value and "1vmIaUCkL66CoTv4rNRIWpJXYXp4TlAKd" in el.value for el in a.markdown))
        self.assertTrue(any("CSE@UTA" in el.value for el in a.markdown))
        from app import CSE_DEPARTMENT, CSE_LOGO, CIVIL_DEPARTMENT, BRAND_DIR
        from html.parser import HTMLParser
        import base64
        logo_markup = next(el.value for el in a.markdown if "data:image/webp;base64," in el.value)
        class LogoParser(HTMLParser):
            def __init__(self):
                super().__init__()
                self.tags = {}
            def handle_starttag(self, tag, attrs):
                self.tags[tag] = dict(attrs)
        parser = LogoParser()
        parser.feed(logo_markup)
        self.assertEqual(parser.tags["a"]["href"], CSE_DEPARTMENT)
        self.assertEqual(parser.tags["a"]["target"], "_blank")
        self.assertEqual(parser.tags["img"]["alt"], "UTA Department of Computer Science and Engineering")
        self.assertEqual(base64.b64decode(parser.tags["img"]["src"].split(",", 1)[1]), (BRAND_DIR / CSE_LOGO).read_bytes())
        ce_markup = next(el.value for el in a.markdown if "data:image/png;base64," in el.value)
        ce_parser = LogoParser()
        ce_parser.feed(ce_markup)
        self.assertEqual(ce_parser.tags["a"]["href"], CIVIL_DEPARTMENT)
        self.assertEqual(ce_parser.tags["a"]["target"], "_blank")
        self.assertEqual(ce_parser.tags["img"]["alt"], "UTA Department of Civil Engineering")
        self.assertEqual(base64.b64decode(ce_parser.tags["img"]["src"].split(",", 1)[1]), (BRAND_DIR / "uta_civil_engineering.png").read_bytes())
        for linked_logo in (parser, ce_parser):
            self.assertIn("box-sizing:border-box", linked_logo.tags["a"]["style"])
            self.assertIn("width:100%", linked_logo.tags["a"]["style"])
            self.assertIn("overflow:visible", linked_logo.tags["a"]["style"])
            self.assertIn("height:auto", linked_logo.tags["img"]["style"])
            self.assertIn("object-fit:contain", linked_logo.tags["img"]["style"])
        self.assertFalse(any("Click the logo to visit the department website" in el.value for el in a.caption))
        self.assertEqual(len(a.get("image")), 0)
        next(r for r in a.radio if r.label=="Data source mode").set_value("Local GeoTIFFs")
        a.run(timeout=30)
        self.assertFalse(a.exception)
        self.assertEqual(len(a.get("file_uploader")),3)
        kwargs,_,_=local_fixture()
        a.session_state["analysis_result"]=run_analysis(**kwargs,report=lambda *x:None)
        a.run(timeout=30)
        self.assertFalse(a.exception)
        self.assertEqual(len(a.tabs),4)
        self.assertTrue(any(m.label=="Comparable area" for m in a.metric))


if __name__=="__main__":
    unittest.main()
