"""Interactive GIS visualization with lightweight categorical raster overlays."""

from __future__ import annotations

import numpy as np
import folium
import rasterio
from folium.plugins import Draw, Geocoder
from rasterio.warp import Resampling, reproject, transform_bounds
from config import CLASS_NAMES, NODATA_CHANGE

CLASS_COLORS = {
    1: "#4589d5", 2: "#d94f49", 3: "#b6a084", 4: "#26734d",
    5: "#9bbb59", 6: "#eac34b", 7: "#55b7ad",
}
CHANGE_COLORS = {1:"#27965e", 2:"#cb2c37", 3:"#929ba6"}
FLOOD_COLOR = "#2563eb"


def aoi_map(tile_url=None):
    """Location search, basemaps and editable polygon/rectangle drawing."""
    m = folium.Map(location=[30, 0], zoom_start=2, tiles="OpenStreetMap", control_scale=True)
    folium.TileLayer(
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}",
        attr="Tiles © Esri", name="Topographic", overlay=False,
    ).add_to(m)
    Geocoder(position="topright", add_marker=False, collapsed=False, zoom=12).add_to(m)
    if tile_url:
        folium.TileLayer(
            tiles=tile_url, attr="GFPLAIN250 / Google Earth Engine",
            name="Global floodplain (250 m)", overlay=True, opacity=0.45,
        ).add_to(m)
    Draw(
        export=False, draw_options={
            "polyline": False, "polygon": {"allowIntersection": False},
            "rectangle": True, "circle": False, "circlemarker": False, "marker": False,
        },
    ).add_to(m)
    folium.LayerControl().add_to(m)
    return m


def palette_rgba(colors, alpha=220):
    """Convert hex category colors into an RGBA lookup table."""
    palette = np.zeros((256, 4), dtype=np.uint8)
    for code, color in colors.items():
        value = color.lstrip("#")
        palette[code] = [int(value[i:i+2], 16) for i in (0,2,4)] + [alpha]
    return palette


def tiff_palette(colors):
    return {code: tuple(int(c) for c in rgba) for code, rgba in enumerate(palette_rgba(colors,255)) if code in colors or code == 0}


def _display_grid(grid, limit=1050):
    """Reproject only a browser preview, not the scientific result grid."""
    bounds = rasterio.transform.array_bounds(grid["height"], grid["width"], grid["transform"])
    left, bottom, right, top = transform_bounds(grid["crs"], "EPSG:4326", *bounds, densify_pts=21)
    # Leaflet's web-mercator display excludes polar extremes.
    bottom, top = max(bottom,-85.05112878), min(top,85.05112878)
    if top <= bottom:
        return None
    projected = transform_bounds("EPSG:4326", "EPSG:3857", left, bottom, right, top, densify_pts=21)
    x0,y0,x1,y1 = projected
    if x1 <= x0 or y1 <= y0:
        return None
    aspect = (x1-x0)/(y1-y0)
    # Maintain aspect while respecting the original number of grid cells and a
    # practical maximum raster size for an inline PNG map.
    longside = max(1, min(limit, max(grid["width"], grid["height"])))
    if aspect >= 1:
        width, height = longside, max(1, round(longside/aspect))
    else:
        height, width = longside, max(1, round(longside*aspect))
    return rasterio.transform.from_bounds(*projected, width, height), width, height, [[bottom,left],[top,right]]


def _add_raster(m, data, grid, display, colors, name, show=False):
    if display is None:
        return
    transform, width, height, bounds = display
    destination = np.zeros((height,width), dtype=np.uint8)
    reproject(
        data.astype(np.uint8,copy=False), destination,
        src_transform=grid["transform"],src_crs=grid["crs"],src_nodata=None,
        dst_transform=transform,dst_crs="EPSG:3857",dst_nodata=0,
        resampling=Resampling.nearest,
    )
    folium.raster_layers.ImageOverlay(
        palette_rgba(colors)[destination], bounds=bounds, name=name,
        show=show, opacity=0.94, interactive=False, mercator_project=False, pixelated=True,
    ).add_to(m)


def _base_map(aoi):
    west,south,east,north = aoi.total_bounds
    m = folium.Map(
        location=[max(-85.05,min(85.05,(south+north)/2)),(west+east)/2],
        tiles="OpenStreetMap", zoom_start=8, control_scale=True,
    )
    folium.TileLayer(
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}",
        attr="Tiles © Esri", name="Light gray", overlay=False,
    ).add_to(m)
    if south < 85.05 and north > -85.05:
        m.fit_bounds([[max(south,-85.05),west],[min(north,85.05),east]])
    return m


def _boundary(m, aoi):
    folium.GeoJson(aoi.to_crs(4326).to_json(), name="Study boundary",
                   style_function=lambda _: {"color":"#172936","weight":2,"fillOpacity":0}).add_to(m)


def _legend(m, inner):
    # Only application-controlled strings go into this HTML, never user text.
    m.get_root().html.add_child(folium.Element(
        '<div style="position:fixed;bottom:25px;left:12px;z-index:9999;background:white;'
        'color:#172936;padding:11px;border:1px solid #a9b5bf;border-radius:8px;'
        'font:12px/1.45 Arial,sans-serif;max-width:235px;box-shadow:0 2px 8px #0002">'
        + inner + '</div>'
    ))


def _swatch(color,label):
    return f'<span style="color:{color};font-size:15px">■</span> {label}<br>'


def make_preview_map(aoi, flood, grid):
    m = _base_map(aoi)
    display = _display_grid(grid)
    _add_raster(m, flood, grid, display, {1:FLOOD_COLOR}, "Mapped floodplain", True)
    _boundary(m,aoi)
    _legend(m, "<b>Floodplain preview</b><br>"+_swatch(FLOOD_COLOR,"Mapped floodplain")+
            f"Grid: {grid['resolution_m']} m")
    folium.LayerControl(collapsed=False).add_to(m)
    return m.get_root().render()


def make_result_map(aoi, flood, initial, final, change, grid, stats, start, end, increases_only):
    """Provide separate toggleable maps for floodplain, both dates and change."""
    m = _base_map(aoi)
    display = _display_grid(grid)
    if display is not None:
        # Translate scientific nodata (255) into a display-only unknown code
        # inside the mapped floodplain. Outside is transparent.
        changes = np.zeros(flood.shape,dtype=np.uint8)
        changes[change == 1] = 1
        changes[change == 2] = 2
        changes[(flood == 1) & (change == NODATA_CHANGE)] = 3
        _add_raster(m, flood, grid, display, {1:FLOOD_COLOR}, "Floodplain", False)
        _add_raster(m, initial, grid, display, CLASS_COLORS, f"Initial land cover ({start})", False)
        _add_raster(m, final, grid, display, CLASS_COLORS, f"Final land cover ({end})", False)
        _add_raster(m, changes, grid, display, CHANGE_COLORS, "Detected change", True)
    _boundary(m,aoi)
    unchanged = "Comparable, not counted" if increases_only else "Unchanged"
    legend = "<b>Change map</b><br>"+_swatch(CHANGE_COLORS[2],"Detected change")+_swatch(CHANGE_COLORS[1],unchanged)+_swatch(CHANGE_COLORS[3],"Missing comparable data")
    legend += f"<b>Land cover ({start}, {end})</b><br>"
    legend += "".join(_swatch(CLASS_COLORS[i],name) for i,name in CLASS_NAMES.items())
    legend += f"<b>Grid:</b> {grid['resolution_m']} m<br><b>Comparable coverage:</b> {stats['coverage_pct']:.2f}%"
    if display is None:
        legend += "<br>Area outside web-map latitude limits; use exported GeoTIFFs."
    _legend(m,legend)
    folium.LayerControl(collapsed=False).add_to(m)
    return m.get_root().render()
