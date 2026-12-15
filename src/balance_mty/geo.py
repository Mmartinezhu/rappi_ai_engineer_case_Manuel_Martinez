"""Geometría de zonas: polígonos WKT en longitud y latitud (EPSG:4326), puntos interiores y verificaciones."""
from __future__ import annotations

import math
from itertools import combinations

from shapely import wkt
from shapely.geometry import Point
from shapely.validation import explain_validity

from .workbook import open_workbook, read_sheet, to_float, to_int


EXCEL_CELL_LIMIT = 32767          # caracteres máximos por celda de Excel


def parse_wkt(text: str) -> tuple[object, dict]:
    """Lee un WKT. Si está cortado (límite de celda de Excel), conserva los vértices completos y cierra el anillo.
    La reparación nunca es silenciosa: devuelve metadatos que el informe publica."""
    text = text.strip()
    try:
        return wkt.loads(text), {"truncada": False}
    except Exception as e:                                     # noqa: BLE001
        err = str(e)
    head = text[: text.rfind(",")]                             # descarta el vértice incompleto
    if not head.upper().startswith("POLYGON (("):
        raise ValueError(f"WKT no reparable: {err}")
    first = head[len("POLYGON (("):].split(",")[0].strip()
    g = wkt.loads(head + ", " + first + "))")
    return g, {"truncada": True, "caracteres": len(text), "limite_celda": len(text) >= EXCEL_CELL_LIMIT,
               "vertices_conservados": len(head.split(",")), "motivo": err}


def load_zones(path) -> dict:
    """Devuelve {zona: {id, geom, center(lon, lat)}} desde ZONE_POLYGONS y ZONE_INFO."""
    wb = open_workbook(path)
    try:
        poly = read_sheet(wb, "ZONE_POLYGONS")
        info = read_sheet(wb, "ZONE_INFO")
    finally:
        wb.close()
    centers = {str(r["ZONE"]).strip(): (to_float(r["LONGITUDE_CENTER"]), to_float(r["LATITUDE_CENTER"])) for r in info.rows}
    zones = {}
    for r in poly.rows:
        name = str(r["ZONE_NAME"]).strip()
        g, meta = parse_wkt(str(r["GEOMETRY_WKT"]))
        zones[name] = {"id": to_int(r["ZONE_ID"]), "geom": g, "center": centers.get(name), "wkt_meta": meta}
    return zones


def km(lon1, lat1, lon2, lat2) -> float:
    """Distancia de círculo máximo en km."""
    p = math.pi / 180
    a = math.sin((lat2 - lat1) * p / 2) ** 2 + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lon2 - lon1) * p / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(a))


def interior_point(geom) -> tuple[float, float, str]:
    """Centroide si cae dentro (cubre el borde); si no, un punto interior garantizado."""
    c = geom.centroid
    if geom.contains(c):
        return c.x, c.y, "centroide"
    p = geom.representative_point()
    return p.x, p.y, "punto_interior"


def zone_points(zones: dict) -> dict:
    out = {}
    for z, d in zones.items():
        g = d["geom"]
        cen = d["center"]
        meta = d.get("wkt_meta", {"truncada": False})
        if meta.get("truncada") or not g.is_valid:
            # Geometría no confiable: se usa el centro de ZONE_INFO y la pertenencia queda como no verificable.
            lon, lat = cen if cen else (g.centroid.x, g.centroid.y)
            how = "centro_info_por_geometria_no_confiable"
        else:
            lon, lat, how = interior_point(g)
        out[z] = {
            "pertenencia_verificable": not (meta.get("truncada") or not g.is_valid),
            "punto_cubierto_por": containing_zones(zones, lon, lat),
            "wkt": d.get("wkt_meta", {"truncada": False}),
            "zone_id": d["id"], "lon": lon, "lat": lat, "metodo": how,
            "geometria_valida": g.is_valid, "motivo_invalidez": None if g.is_valid else explain_validity(g),
            "centroide_dentro": bool(g.contains(g.centroid)),
            "centro_info": list(cen) if cen else None,
            "centro_info_dentro": bool(cen and g.covers(Point(*cen))),
            "area_km2": _area_km2(g),
        }
    return out


def _area_km2(g) -> float:
    lat0 = g.centroid.y
    kx = 111.320 * math.cos(math.radians(lat0))
    ky = 110.574
    from shapely import affinity
    return float(affinity.scale(g, kx, ky, origin=(0, 0)).area)


def pair_relations(zones: dict, min_overlap_km2: float = 1e-4) -> dict:
    """Solapamientos (área positiva) y límites compartidos (tocan sin solaparse)."""
    overlaps, touches = [], []
    for (a, da), (b, db) in combinations(zones.items(), 2):
        ga, gb = da["geom"], db["geom"]
        if not ga.intersects(gb):
            continue
        inter = ga.intersection(gb)
        area = _area_km2(inter) if inter.area > 0 else 0.0
        if area > min_overlap_km2:
            overlaps.append({"zonas": [a, b], "area_km2": area})
        else:
            touches.append({"zonas": [a, b], "longitud_km": _len_km(inter)})
    return {"solapamientos": overlaps, "limites_compartidos": touches}


def _len_km(g) -> float:
    lat0 = g.centroid.y if not g.is_empty else 25.7
    from shapely import affinity
    return float(affinity.scale(g, 111.320 * math.cos(math.radians(lat0)), 110.574, origin=(0, 0)).length)


def containing_zones(zones: dict, lon: float, lat: float) -> list[str]:
    """Todas las zonas que cubren el punto (puede haber más de una en un límite compartido)."""
    p = Point(lon, lat)
    return sorted(z for z, d in zones.items() if d["geom"].covers(p))
