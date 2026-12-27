"""Map presentation and colors.

Folium creates interactive HTML maps using the Leaflet mapping library.
A browser preview is not the analysis raster. The preview is reprojected to
the coordinate system used by web maps and clipped to the display boundary.
This file does not change area calculations; it controls which colors and
analytical views the user sees. The selected result opens on detected change.
"""

from __future__ import annotations

import numpy as np
import folium
import rasterio
from folium.plugins import Draw, Geocoder
from branca.element import MacroElement, Template
from rasterio.features import geometry_mask
from shapely.geometry import mapping
from rasterio.warp import Resampling, reproject, transform_bounds
from config import CLASS_NAMES, NODATA_CHANGE

# Associate each numeric land cover category with an easily recognized color.
CLASS_COLORS = {
    1: "#4589d5", 2: "#d94f49", 3: "#b6a084", 4: "#26734d",
    5: "#9bbb59", 6: "#eac34b", 7: "#55b7ad",
}
# Codes 1 and 2 mean comparable/not counted and detected change. Code 3
# is the display-only color for missing land cover within floodplain.
CHANGE_COLORS = {1:"#27965e", 2:"#cb2c37", 3:"#929ba6"}
FLOOD_COLOR = "#2563eb"


def aoi_map(tile_url=None):
    """Location search, basemaps and editable polygon/rectangle drawing."""
    # Start with a worldwide map. A geocoder lets the user search for a place.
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
    # Allow only polygons and rectangles, because areas are required for
    # floodplain calculations. Lines and points do not define an area.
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
    # A color has red, green, blue and alpha (opacity). Code zero remains
    # transparent, meaning outside the mapped or valid display area.
    palette = np.zeros((256, 4), dtype=np.uint8)
    for code, color in colors.items():
        value = color.lstrip("#")
        palette[code] = [int(value[i:i+2], 16) for i in (0,2,4)] + [alpha]
    return palette


def tiff_palette(colors):
    # A GeoTIFF color table maps category numbers to display colors while
    # preserving the values themselves.
    return {code: tuple(int(c) for c in rgba) for code, rgba in enumerate(palette_rgba(colors,255)) if code in colors or code == 0}


def _display_grid(grid, limit=1050):
    """Reproject only a browser preview, not the scientific result grid."""
    # Calculate geographic bounds from the meter-based analysis grid, then
    # transform them to the coordinate system used by the browser map.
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
    # Interpolate the *display*, not the analysis, to at least 256 pixels
    # along its long side so that clipping the PNG to the study edge looks
    # clean even for a small coarse-grid analysis. Nearest neighbor (below)
    # preserves discrete class colors without inventing intermediate classes.
    longside = min(limit, max(256, grid["width"], grid["height"]))
    if aspect >= 1:
        width, height = longside, max(1, round(longside/aspect))
    else:
        height, width = longside, max(1, round(longside*aspect))
    return rasterio.transform.from_bounds(*projected, width, height), width, height, [[bottom,left],[top,right]]


def _add_raster(m, data, grid, display, colors, name, show=False, *, aoi=None, control=True):
    if display is None:
        return
    transform, width, height, bounds = display
    # Align the original categorical data to the preview grid. Nearest
    # neighbor picks existing categories rather than interpolating new ones.
    # Code 0 is a real display category (transparent background). Passing
    # it as destination nodata with an implicit source nodata can make GDAL
    # treat source zeros as missing, filling them with adjacent nonzero
    # classes. That paints non-floodplain cells blue or makes them look
    # comparable. Encode every original category 0..255 as 1..256, so 0
    # is reserved only for pixels with no source coverage during the warp.
    # The temporary uint16 arrays belong to the display path exclusively.
    encoded_source = data.astype(np.uint16) + 1
    encoded_destination = np.zeros((height,width), dtype=np.uint16)
    reproject(
        encoded_source, encoded_destination,
        src_transform=grid["transform"],src_crs=grid["crs"],src_nodata=0,
        dst_transform=transform,dst_crs="EPSG:3857",dst_nodata=0,
        resampling=Resampling.nearest,
    )
    # Decode source categories exactly, leaving uncovered pixels and
    # original category zero transparent. Never mutate analysis arrays.
    destination = (np.maximum(encoded_destination, 1) - 1).astype(np.uint8)
    # Scientific statistics use cell-center counting. For the browser only,
    # clip painted colors at the exact study boundary as closely as the
    # display grid allows. Outside pixels use transparent RGBA color 0.
    if aoi is not None:
        inside = geometry_mask([mapping(aoi.to_crs(3857).geometry.iloc[0])],
                               out_shape=(height,width),transform=transform,invert=True)
        destination[~inside] = 0
    # A hidden parent group is more robust than relying on raster-layer show
    # options alone. Each group can be toggled as a single analytical layer.
    group = folium.FeatureGroup(name=name,show=show,control=control).add_to(m)
    folium.raster_layers.ImageOverlay(
        palette_rgba(colors)[destination], bounds=bounds, name=name,
        control=False, opacity=0.94, interactive=False, mercator_project=False, pixelated=True,
    ).add_to(group)
    return group


def _base_map(aoi):
    # Center and fit the map to the study boundary. Background maps are
    # provided by OpenStreetMap and Esri, not by the scientific analysis.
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
    # The study boundary remains a separate selectable outline.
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
    # Each swatch pairs a color with its meaning in the legend.
    return f'<span style="color:{color};font-size:15px">■</span> {label}<br>'


def make_preview_map(aoi, flood, grid):
    # Preview only mapped floodplain and the boundary before analysis.
    m = _base_map(aoi)
    display = _display_grid(grid)
    _add_raster(m, flood, grid, display, {1:FLOOD_COLOR}, "Mapped floodplain", True, aoi=aoi)
    _boundary(m,aoi)
    _legend(m, "<b>Floodplain preview</b><br>"+_swatch(FLOOD_COLOR,"Mapped floodplain")+
            f"Grid: {grid['resolution_m']} m")
    folium.LayerControl(collapsed=False).add_to(m)
    return m.get_root().render()


def _exclusive_analysis_control(m, layers):
    """Use Leaflet's native radio-button control for analytical layers.

    A separate ordinary Leaflet layer control manages background maps and the
    boundary. This second control uses the same native Leaflet radio-button
    behavior for analysis overlays, so only one of the four is shown. No
    additional third-party JavaScript plugin is needed.
    """
    control = MacroElement()
    control._name = "FPLUCAnalysisLayerControl"
    control.entries = [(layer.layer_name,layer.get_name()) for layer in layers]
    control._template = Template("""
        {% macro script(this, kwargs) %}
        L.control.layers({
            {% for name, ref in this.entries %}
                {{ name|tojson }}: {{ ref }}{% if not loop.last %},{% endif %}
            {% endfor %}
        }, null, {position: "topright", collapsed: false}).addTo({{ this._parent.get_name() }});
        {% endmacro %}
    """)
    m.add_child(control)


def make_result_map(aoi, flood, initial, final, change, grid, stats, start, end, increases_only):
    """Render the change map first; the other maps are mutually exclusive."""
    m = _base_map(aoi)
    display = _display_grid(grid)
    layers = []
    if display is not None:
        # Display-only code 3 shows missing data inside the mapped floodplain.
        # Outside the study and outside mapped floodplain remain transparent.
        changes = np.zeros(flood.shape,dtype=np.uint8)
        changes[change == 1] = 1
        changes[change == 2] = 2
        changes[(flood == 1) & (change == NODATA_CHANGE)] = 3
        # Register the change layer first, and enable it alone on startup.
        # All four layers are available through radio buttons.
        layers = [
            _add_raster(m,changes,grid,display,CHANGE_COLORS,"Detected change",True,aoi=aoi,control=False),
            _add_raster(m,flood,grid,display,{1:FLOOD_COLOR},"Floodplain",False,aoi=aoi,control=False),
            _add_raster(m,initial,grid,display,CLASS_COLORS,f"Initial land cover ({start})",False,aoi=aoi,control=False),
            _add_raster(m,final,grid,display,CLASS_COLORS,f"Final land cover ({end})",False,aoi=aoi,control=False),
        ]
    _boundary(m,aoi)
    unchanged = "Comparable, not counted" if increases_only else "Unchanged"
    legend = "<b>Change map</b><br>"+_swatch(CHANGE_COLORS[2],"Detected change")+_swatch(CHANGE_COLORS[1],unchanged)+_swatch(CHANGE_COLORS[3],"Missing comparable data")
    legend += f"<b>Floodplain</b><br>"+_swatch(FLOOD_COLOR,"Mapped floodplain")
    legend += f"<b>Land cover ({start}, {end})</b><br>"
    legend += "".join(_swatch(CLASS_COLORS[i],name) for i,name in CLASS_NAMES.items())
    legend += f"<b>Grid:</b> {grid['resolution_m']} m<br><b>Comparable coverage:</b> {stats['coverage_pct']:.2f}%"
    if display is None:
        legend += "<br>Area outside web-map latitude limits; use exported GeoTIFFs."
    _legend(m,legend)
    # Keep the background map and boundary independently selectable.
    folium.LayerControl(collapsed=False).add_to(m)
    if layers:
        _exclusive_analysis_control(m,layers)
    return m.get_root().render()
