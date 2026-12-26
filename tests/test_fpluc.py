"""Offline scientific, GIS export and Streamlit smoke tests."""
import io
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
from shapely.geometry import box

import sources
from analysis import (
    normalized_aoi, validate_selection, build_grid, inside_mask, change_map,
    class_statistics, area_stats, cell_area_km2, _aligned_values, reclassify,
)
from config import CLASS_NAMES, RECLASS, GRID_RESOLUTIONS
from processing import run_analysis
from jobs import submit_job
from visualization import aoi_map


def study():
    return normalized_aoi(gpd.GeoDataFrame(geometry=[box(-96.82,32.75,-96.79,32.78)],crs=4326))


def tif_bytes(grid, values, nodata=None, mask=None):
    with MemoryFile() as mem:
        with mem.open(driver="GTiff",width=grid["width"],height=grid["height"],count=1,
                      dtype=values.dtype,crs=grid["crs"],transform=grid["transform"],nodata=nodata) as dst:
            dst.write(values,1)
            if mask is not None:
                dst.write_mask(mask)
        return mem.read()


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


class TestFPLUC(unittest.TestCase):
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

    def test_reclassification(self):
        for source, group in RECLASS.items():
            raw=np.array([*group,9999,np.nan])
            self.assertEqual(reclassify(raw,source).tolist(),[*group.values(),0,0])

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

    def test_streamlit_smoke(self):
        from streamlit.testing.v1 import AppTest
        a=AppTest.from_file(str(Path(__file__).resolve().parents[1]/"app.py")).run(timeout=30)
        self.assertFalse(a.exception)
        self.assertTrue(any("Mohammad Shaito, PhD" in el.value for el in a.markdown))
        self.assertTrue(any(exp.label.startswith("About FPLUC") for exp in a.expander))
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
