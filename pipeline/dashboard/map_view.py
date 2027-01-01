"""Draw the map of Malaysia and work out which state was clicked."""

from typing import Any, Dict, Optional

import folium
from plotly.colors import sample_colorscale
from shapely.geometry import Point, shape

def build_state_map(
    data: Dict[str, Any],
    state_counts: Dict[str, int],
    selected_state: Optional[str] = None,
) -> folium.Map:
    """Draw the map. States with more jobs are darker."""
    max_count = max(state_counts.values(), default=0) or 1
    scale_colors = sample_colorscale("YlGn", [0, 0.25, 0.5, 0.75, 1])

    def color_for_count(count: int) -> str:
        """Pick a colour: the more jobs, the darker."""
        fraction = min(count / max_count, 1.0)
        return sample_colorscale("YlGn", [fraction])[0]

    plot_geojson = {
        "type": "FeatureCollection",
        "features": [
            {
                **feature,
                "properties": {
                    "state": feature["properties"]["state"],
                    "tech_jobs": state_counts.get(
                        feature["properties"]["state"],
                        0,
                    ),
                },
            }
            for feature in data["features"]
        ],
    }
    def style_feature(feature: Dict[str, Any]) -> Dict[str, Any]:
        """Colour a state and outline the selected one."""
        state = feature["properties"]["state"]
        return {
            "fillColor": color_for_count(feature["properties"]["tech_jobs"]),
            "color": "#0b7a5c" if state == selected_state else "#9ca3af",
            "weight": 2.2 if state == selected_state else 1.0,
            "fillOpacity": 0.9,
        }

    def highlight_feature(_feature: Dict[str, Any]) -> Dict[str, Any]:
        """Turn a state orange while the mouse is over it."""
        return {
            "color": "#c2410c",
            "fillColor": "#ff8c00",
            "weight": 2.4,
            "fillOpacity": 1.0,
        }

    map_view = folium.Map(
        location=[4.2, 102.2],
        zoom_start=6,
        tiles=None,
        height=420,
        zoom_control=False,
        zoom_snap=0.25,
        scrollWheelZoom=False,
        dragging=True,
        doubleClickZoom=False,
        touchZoom=False,
        boxZoom=False,
        keyboard=False,
        background_color="#f8fafc",
    )

    folium.GeoJson(
        plot_geojson,
        name="Tech jobs by state",
        style_function=style_feature,
        highlight_function=highlight_feature,
        tooltip=folium.GeoJsonTooltip(
            fields=["state", "tech_jobs"],
            aliases=["State", "Recognized tech jobs"],
            localize=True,
            sticky=False,
        ),
    ).add_to(map_view)

    selected_feature = next(
        (
            feature
            for feature in plot_geojson["features"]
            if feature["properties"]["state"] == selected_state
        ),
        None,
    )
    bounds = [
        shape(feature["geometry"]).bounds
        for feature in (
            [selected_feature]
            if selected_feature is not None
            else plot_geojson["features"]
        )
    ]
    min_lon = min(bound[0] for bound in bounds)
    min_lat = min(bound[1] for bound in bounds)
    max_lon = max(bound[2] for bound in bounds)
    max_lat = max(bound[3] for bound in bounds)
    map_view.fit_bounds(
        [[min_lat, min_lon], [max_lat, max_lon]],
        padding=(24, 24),
        max_zoom=10 if selected_feature is not None else 8,
    )

    color_stops = ", ".join(
        f"{color} {index * 100 / (len(scale_colors) - 1):.0f}%"
        for index, color in enumerate(scale_colors)
    )
    legend = f"""
    <div style="
        position: fixed; top: 8px; left: 50%; transform: translateX(-50%);
        z-index: 9999; background: rgba(255,255,255,.94);
        border-radius: 5px; padding: 5px 9px; width: 250px;
        box-shadow: 0 1px 5px rgba(0,0,0,.18);
        font: 11px sans-serif; color: #333;">
      <div style="text-align:center; margin-bottom:3px;">Tech jobs</div>
      <div style="height:8px; background:linear-gradient(to right,{color_stops});"></div>
      <div style="display:flex; justify-content:space-between;">
        <span>0</span><span>{max_count:,}</span>
      </div>
    </div>
    """
    map_view.get_root().html.add_child(folium.Element(legend))
    return map_view


def state_from_map_click(
    click: Optional[Dict[str, Any]],
    data: Dict[str, Any],
) -> Optional[str]:
    """Return the state that was clicked, or None if it was outside them all."""
    if not click or "lat" not in click or "lng" not in click:
        return None

    point = Point(click["lng"], click["lat"])
    for feature in data["features"]:
        if shape(feature["geometry"]).covers(point):
            return feature["properties"]["state"]
    return None


