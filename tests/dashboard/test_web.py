"""The front end — DASH-WEB, DASH-TEST. Static checks on the web assets, then a smoke test that
loads a built site in a real browser."""

from __future__ import annotations

import contextlib
import functools
import http.server
import json
import re
import shutil
import threading
from pathlib import Path

import pytest

from .conftest import H13, H14

WEB = Path(__file__).resolve().parents[2] / "src" / "aqdt" / "dashboard" / "web"
LEAFLET = "https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/"
#: a 1×1 transparent PNG, answered for every basemap tile
BLANK_TILE = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c6360000002000001e221bc330000000049454e44ae426082"
)


def html() -> str:
    return (WEB / "index.html").read_text()


def script() -> str:
    return (WEB / "app.js").read_text()


# --- Static checks ----------------------------------------------------------------------------


# @spec DASH-WEB-001
def test_leaflet_is_pinned_with_integrity_and_osm_and_esri_are_attributed():
    page = html()
    for asset in ("leaflet.min.js", "leaflet.min.css"):
        tag = re.search(r"<[^>]*%s[^>]*>" % re.escape(LEAFLET + asset), page)
        assert tag, asset
        assert re.search(r'integrity="sha(384|512)-[A-Za-z0-9+/=]+"', tag.group(0)), asset
        assert 'crossorigin="anonymous"' in tag.group(0), asset
    code = script()
    assert "tile.openstreetmap.org/{z}/{x}/{y}.png" in code
    assert "openstreetmap.org/copyright" in code and "OpenStreetMap" in code
    assert "server.arcgisonline.com/ArcGIS/rest/services/Reference/" in code
    assert "World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}" in code
    assert "esri.com" in code and "Esri" in code
    assert not list(WEB.glob("package*.json")), "no build step"


# @spec DASH-WEB-002
def test_manifest_is_fetched_past_the_http_cache():
    code = script()
    fetch = r"fetch\(\s*['\"]data/manifest\.json['\"]\s*,\s*\{[^}]*"
    assert re.search(fetch + r"cache:\s*['\"]no-cache['\"]", code)
    assert "opacity: 1" in code and "0.85" not in code, "frames carry their own alpha"


# @spec DASH-WEB-005, DASH-WEB-006
def test_playback_speed_and_eastern_time():
    code = script()
    assert re.search(r"\b500\b", code)
    assert "America/New_York" in code and "Intl.DateTimeFormat" in code


# @spec DASH-WEB-013
def test_about_panel():
    page = html()
    about = re.search(r"<details[^>]*>.*?</details>", page, re.S)
    assert about, "a collapsible About panel"
    text = about.group(0)
    for phrase in (
        "PurpleAir",
        "AirNow",
        "Barkjohn",
        "preliminary",
        "not for regulatory or health decisions",
        "https://github.com/mattjtravers/air-quality-digital-twin",
        "short-scale noise or measurement error",
        "smooths toward the hour's average",
        "Faded",
        "map minus observed",
        "from the interpolation alone",
        "Oct 26 – Nov 15, 2026",
        "calibration and an hour-wide shared error",
        "about twice as large",
        "about ±4 µg/m³ around the map value",
        "history over the window",
    ):
        assert phrase in text, phrase
    assert "uncertainty" in text.lower() and "standard deviation" in text.lower()
    assert "plausibly" not in text


# @spec DASH-WEB-014
def test_page_is_built_for_phones_and_assistive_technology():
    page = html()
    assert '<meta name="viewport" content="width=device-width, initial-scale=1"' in page
    assert '<html lang="en">' in page
    assert ":focus-visible" in (WEB / "style.css").read_text()
    assert 'type="range"' in page and "aria-label" in page


# --- Smoke test in a browser ------------------------------------------------------------------


@pytest.fixture(scope="module")
def browser():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except Exception as error:  # Chromium or its system libraries are not installed
            pytest.skip(f"Playwright's Chromium is unavailable: {error}".splitlines()[0])
        yield browser
        browser.close()


@contextlib.contextmanager
def _serve(directory: Path):
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(directory))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/"
    finally:
        server.shutdown()


@pytest.fixture(scope="module")
def served(site):
    out, _ = site
    with _serve(out) as url:
        yield url


@pytest.fixture(scope="module")
def crowded(site, tmp_path_factory):
    """The built site with its manifest edited: in every hour the first three monitors stand on
    one spot, and the first two hours are restamped to an evening hour (a UTC date ahead of the
    Eastern one) and to the autumn hour that daylight saving ends in."""
    out, _ = site
    copy = tmp_path_factory.mktemp("crowded") / "site"
    shutil.copytree(out, copy)
    path = copy / "data" / "manifest.json"
    manifest = json.loads(path.read_text())
    for hour in manifest["hours"]:
        first, second, third = hour["monitors"][:3]
        second["lat"], second["lon"] = first["lat"], first["lon"] + 0.0003
        third["lat"], third["lon"] = first["lat"], first["lon"]
    manifest["hours"][0]["hour"] = "2026-09-15T01:00:00Z"
    manifest["hours"][1]["hour"] = "2026-11-01T05:00:00Z"
    path.write_text(json.dumps(manifest))
    with _serve(copy) as url:
        yield url


@pytest.fixture(scope="module")
def degenerate(site, tmp_path_factory):
    """The built site with its latest hour's variogram range edited to 300 m."""
    out, _ = site
    copy = tmp_path_factory.mktemp("degenerate") / "site"
    shutil.copytree(out, copy)
    path = copy / "data" / "manifest.json"
    manifest = json.loads(path.read_text())
    for hour in manifest["hours"]:
        if hour["hour"] == manifest["latest_hour"]:
            hour["range_km"] = 0.3
    path.write_text(json.dumps(manifest))
    with _serve(copy) as url:
        yield url


def _open(browser, url, *, width=1200, height=900):
    page = browser.new_page(viewport={"width": width, "height": height})
    for tiles in (r"https://[a-z.]*tile\.openstreetmap\.org/.*", r"https://server\.arcgisonline\.com/.*"):
        page.route(
            re.compile(tiles),
            lambda route: route.fulfill(status=200, content_type="image/png", body=BLANK_TILE),
        )
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(url)
    page.wait_for_function("window.dashboardReady === true", timeout=20_000)
    return page, errors


def _overlay_src(page) -> str | None:
    return page.evaluate(
        "() => { const i = document.querySelector('img.leaflet-image-layer');"
        " return i ? i.getAttribute('src') : null; }"
    )


# @spec DASH-TEST-002, DASH-WEB-002, DASH-WEB-003, DASH-WEB-005, DASH-WEB-006, DASH-WEB-007
def test_frames_load_the_slider_moves_and_the_toggle_switches(browser, served):
    page, errors = _open(browser, served)
    # opens on the latest hour (12:00), its estimate frame loaded
    assert _overlay_src(page).endswith("pm25_2026-09-14T12.png")
    assert page.evaluate("() => document.querySelector('img.leaflet-image-layer').naturalWidth") > 0
    assert page.evaluate("() => window.dashboardPreloaded") == 9
    label = page.locator("#hour-label").inner_text()
    assert label == "Mon, Sep 14 · 8:00 AM–9:00 AM EDT", label

    slider = page.locator("#slider")
    slider.focus()
    page.keyboard.press("Home")
    assert _overlay_src(page).endswith("pm25_2026-09-14T10.png")
    assert page.locator("#hour-label").inner_text() == "Mon, Sep 14 · 6:00 AM–7:00 AM EDT"

    toggle = page.locator(".kind button").all_inner_texts()
    assert toggle == ["Estimate", "Difference", "Uncertainty"]
    page.locator("#kind-diff").click()
    assert page.locator("#kind-diff").get_attribute("aria-pressed") == "true"
    assert _overlay_src(page).endswith("diff_2026-09-14T10.png")
    assert "Above / below this hour's average (µg/m³)" in page.locator("#legend").inner_text()

    page.locator("#kind-sd").click()
    assert page.locator("#kind-sd").get_attribute("aria-pressed") == "true"
    assert page.locator("#kind-pm25").get_attribute("aria-pressed") == "false"
    assert page.locator("#kind-diff").get_attribute("aria-pressed") == "false"
    assert _overlay_src(page).endswith("sd_2026-09-14T10.png")
    alt = page.locator("img.leaflet-image-layer").get_attribute("alt")
    assert "ncertainty" in alt and "6:00 AM" in alt

    page.locator("#play").click()
    page.wait_for_function(
        "() => document.querySelector('#hour-label').textContent.includes('7:00 AM–8:00 AM')",
        timeout=3_000,
    )
    page.locator("#play").click()
    assert errors == []
    page.close()


# @spec DASH-TEST-002, DASH-WEB-008, DASH-WEB-009, DASH-WEB-010
def test_gap_hours_monitors_and_sensors(browser, served):
    page, _ = _open(browser, served)
    slider = page.locator("#slider")
    slider.focus()
    page.keyboard.press("End")  # 14:00, no fit row
    assert _overlay_src(page) is None
    assert (
        "No surface:"
        in page.locator("#hour-label").inner_text() + page.locator("#status").inner_text()
    )
    page.keyboard.press("ArrowLeft")  # 13:00, too few sensors
    assert "No surface:" in page.locator("#status").inner_text()
    assert H13.hour == 13 and H14.hour == 14

    page.keyboard.press("Home")
    page.keyboard.press("ArrowRight")  # 11:00, M2 flagged
    labels = page.locator(".monitor-label").all_inner_texts()
    flagged = [text for text in labels if "*" in text]
    assert len(flagged) == 1 and re.fullmatch(r"\d+\.\d\* · map \d+\.\d", flagged[0]), labels
    checked = [text for text in labels if "(" in text]
    assert len(checked) == 3, labels
    for text in checked:
        assert re.fullmatch(r"\d+\.\d · map \d+\.\d \([+−]\d+\.\d\)", text), text
    assert any(re.fullmatch(r"\d+\.\d", text) for text in labels), "M5 is outside the grid"
    page.keyboard.press("ArrowRight")  # 12:00, M3 null
    assert any(
        text.startswith("n/a") for text in page.locator(".monitor-label").all_inner_texts()
    )

    fills = page.evaluate(
        "() => [...document.querySelectorAll('path.sensor-marker')].map(p =>"
        " p.getAttribute('fill') === 'none' || p.getAttribute('fill-opacity') === '0')"
    )
    assert fills and all(fills), "sensors are drawn with no visible fill"
    page.locator("path.sensor-marker").first.click(force=True)
    popup = page.locator(".leaflet-popup-content").inner_text()
    assert "purpleair:" in popup and ("µg/m³" in popup or "no calibrated value" in popup)
    assert any(s in popup for s in ("fitted", "pooled", "uncalibrated"))
    page.close()


# @spec DASH-TEST-002, DASH-WEB-004, DASH-WEB-011
def test_legend_and_freshness(browser, served):
    page, _ = _open(browser, served)
    legend = page.locator("#legend").inner_text()
    assert "PM2.5 (µg/m³)" in legend and "10 µg/m³" in legend
    freshness = page.locator("#freshness").inner_text()
    assert freshness.startswith("Latest hour 8:00 AM EDT, updated "), freshness
    assert re.fullmatch(r"Latest hour .*, updated \d{1,2}:\d{2} [AP]M E[DS]T", freshness), freshness
    page.close()


# @spec DASH-TEST-002, DASH-WEB-014
def test_phone_width_has_no_horizontal_scroll_and_controls_take_the_keyboard(browser, served):
    page, _ = _open(browser, served, width=360, height=740)
    assert page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth")
    page.locator("#play").focus()
    page.keyboard.press("Enter")
    assert page.locator("#play").get_attribute("aria-pressed") == "true"
    page.keyboard.press("Enter")
    assert page.locator("#play").get_attribute("aria-pressed") == "false"
    for control in ("#play", "#slider", "#kind-pm25", "#kind-diff", "#kind-sd"):
        name = page.locator(control).evaluate(
            "e => e.getAttribute('aria-label') || e.textContent.trim()"
        )
        assert name, control
    page.close()


# @spec DASH-TEST-001
def test_dashboard_tests_need_no_network_beyond_the_smoke_test():
    here = Path(__file__).parent
    source = "\n".join(p.read_text() for p in here.glob("*.py") if p.name != Path(__file__).name)
    for module in ("httpx", "requests", "psycopg", "boto3", "urllib.request"):
        assert not re.search(rf"^\s*(import|from) {re.escape(module)}\b", source, re.M), module
    assert "s3://" not in source


# @spec DASH-TEST-003
def test_post_create_installs_chromium_without_blocking_the_codespace():
    root = Path(__file__).resolve().parents[2]
    script = (root / ".devcontainer" / "post-create.sh").read_text()
    lines = script.replace("\\\n", " ").splitlines()  # join continued lines
    (install,) = [i for i, line in enumerate(lines) if "playwright install" in line]
    assert "uv run playwright install --with-deps chromium" in lines[install]
    assert "||" in lines[install], "a failed install is reported, not fatal under set -e"
    (sync,) = [i for i, line in enumerate(lines) if "uv sync --all-groups" in line]
    assert sync < install


def _signed(value: float) -> str:
    return f"{value:+.1f}".replace("-", "−")


# @spec DASH-TEST-002, DASH-WEB-015, DASH-WEB-004, DASH-WEB-018
def test_caption_explains_the_hour_and_legend_marks_clipping(browser, served, site):
    import json

    out, _ = site
    manifest = json.loads((out / "data" / "manifest.json").read_text())
    latest = next(h for h in manifest["hours"] if h["hour"] == manifest["latest_hour"])
    page, _ = _open(browser, served)
    caption = page.locator("#status").inner_text()
    expected = (
        f"Kriged from {latest['n_sensors']} sensors · {latest['variogram_model']} variogram · "
        f"values {latest['surface_min']:.1f}–{latest['surface_max']:.1f} µg/m³ · "
        f"variogram range {latest['range_km']:.1f} km · "
        f"nugget {round(100 * latest['nugget_share'])}% of sill"
    )
    assert caption == expected, caption
    check = page.locator("#monitor-check").inner_text()
    assert check == (
        f"Monitors: mean difference {_signed(latest['monitor_mean_difference'])} µg/m³, "
        f"n = {latest['monitor_n']}"
    ), check
    assert "Faded areas: far from sensors / high uncertainty" in page.locator(
        "#legend"
    ).inner_text()
    # a gap hour has no caption line for the monitors and no fade note
    page.locator("#slider").focus()
    page.keyboard.press("End")
    assert page.locator("#monitor-check").inner_text() == ""
    assert not page.locator("#legend-faded").is_visible()
    page.keyboard.press("ArrowLeft")
    page.keyboard.press("ArrowLeft")  # back to the latest hour, 12:00
    # the legend's arrows follow the current hour's extremes against the active scale
    page.locator("#kind-diff").click()
    low = latest["surface_min"] - latest["surface_mean"] < manifest["scales"]["diff"]["min"]
    high = latest["surface_max"] - latest["surface_mean"] > manifest["scales"]["diff"]["max"]
    assert page.locator("#legend-under").is_visible() == low
    assert page.locator("#legend-over").is_visible() == high
    page.close()


_BOXES = """() => [...document.querySelectorAll('.monitor-icon')].map(icon => {
  const box = (e) => { const r = e.getBoundingClientRect();
    return {left: r.left, right: r.right, top: r.top, bottom: r.bottom}; };
  return {label: box(icon.querySelector('.monitor-label')),
          triangle: box(icon.querySelector('svg'))};
})"""


def _overlap(a, b) -> bool:
    return min(a["right"], b["right"]) > max(a["left"], b["left"]) and min(
        a["bottom"], b["bottom"]
    ) > max(a["top"], b["top"])


def _assert_labels_clear(page):
    boxes = page.evaluate(_BOXES)
    assert len(boxes) >= 4, boxes
    for i, mine in enumerate(boxes):
        for j, other in enumerate(boxes):
            if i == j:
                continue
            assert not _overlap(mine["label"], other["triangle"]), (i, j, "label over triangle")
            if j > i:
                assert not _overlap(mine["label"], other["label"]), (i, j, "labels overlap")
    return boxes


# @spec DASH-TEST-002, DASH-WEB-016
def test_monitor_labels_on_one_spot_do_not_overlap(browser, crowded):
    page, errors = _open(browser, crowded)
    boxes = _assert_labels_clear(page)
    # a monitor with nobody near it keeps its label on the right
    lone = boxes[3]
    assert lone["label"]["left"] >= lone["triangle"]["right"], lone
    # the three stacked monitors take right, left, and below, in manifest order
    first, second, third = boxes[:3]
    assert first["label"]["left"] >= first["triangle"]["right"]
    assert second["label"]["right"] <= second["triangle"]["left"]
    assert third["label"]["top"] >= third["triangle"]["bottom"]

    page.locator(".leaflet-control-zoom-out").click()
    page.wait_for_timeout(400)  # Leaflet's zoom animation
    _assert_labels_clear(page)
    page.locator("#slider").focus()
    page.keyboard.press("ArrowLeft")  # another hour, other label widths
    _assert_labels_clear(page)
    assert errors == []
    page.close()


# @spec DASH-TEST-002, DASH-WEB-006
def test_hour_label_takes_the_eastern_date_and_names_both_zones_across_a_change(browser, crowded):
    page, _ = _open(browser, crowded)
    slider = page.locator("#slider")
    slider.focus()
    page.keyboard.press("Home")  # 01:00 UTC on the 15th is 9 PM Eastern on the 14th
    assert page.locator("#hour-label").inner_text() == "Mon, Sep 14 · 9:00 PM–10:00 PM EDT"
    page.keyboard.press("ArrowRight")  # 05:00 UTC on 1 November: 1 AM EDT, then 1 AM EST
    assert page.locator("#hour-label").inner_text() == "Sun, Nov 1 · 1:00 AM EDT–1:00 AM EST"
    assert "UTC" not in page.locator("body").inner_text()
    page.close()


# @spec DASH-TEST-002, DASH-WEB-017
def test_map_names_sit_above_the_surface_and_below_the_markers(browser, served):
    page, errors = _open(browser, served)
    panes = page.evaluate(
        """() => Object.fromEntries(['labels', 'overlay', 'marker'].map(name => {
          const pane = document.querySelector(`.leaflet-${name}-pane`);
          const style = pane && getComputedStyle(pane);
          return [name, style && {z: Number(style.zIndex), pointer: style.pointerEvents}];
        }))"""
    )
    assert panes["labels"], "a pane holds the map names"
    assert panes["overlay"]["z"] < panes["labels"]["z"] < panes["marker"]["z"], panes
    assert panes["labels"]["pointer"] == "none", panes
    tiles = page.locator(".leaflet-labels-pane img.leaflet-tile")
    assert tiles.count() > 0
    assert "World_Boundaries_and_Places" in tiles.first.get_attribute("src")
    assert "Esri" in page.locator(".leaflet-control-attribution").inner_text()
    # a point under the names layer still reaches the sensor marker drawn there
    hit = page.evaluate(
        """() => { const r = document.querySelector('path.sensor-marker').getBoundingClientRect();
          const e = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
          return e.closest('.leaflet-labels-pane') ? 'labels' : e.tagName; }"""
    )
    assert hit != "labels", hit
    assert errors == []
    page.close()


PATTERN_NOTE = "Spatial pattern not detectable this hour; map ≈ hour average."


# @spec DASH-TEST-002, DASH-WEB-019
def test_a_sub_kilometre_range_puts_a_note_on_the_map(browser, degenerate, served):
    page, _ = _open(browser, degenerate)
    note = page.locator("#map-note")
    assert note.is_visible() and note.inner_text() == PATTERN_NOTE
    assert page.locator("#map #map-note").count() == 1, "the note sits on the map"
    page.locator("#slider").focus()
    page.keyboard.press("ArrowLeft")  # 11:00, range unedited
    assert not note.is_visible()
    page.keyboard.press("End")  # a gap hour
    assert not note.is_visible()
    page.close()
    page, _ = _open(browser, served)
    assert not page.locator("#map-note").is_visible(), "the fixture's own ranges are over 1 km"
    page.close()


# --- Monitor history popup and the uncertainty note -------------------------------------------


def _manifest(site) -> dict:
    out, _ = site
    return json.loads((out / "data" / "manifest.json").read_text())


def _history(manifest: dict, site_id: str) -> list[dict | None]:
    """The monitor's entry in every hour of the window, None where the hour does not list it."""
    return [
        next((m for m in hour["monitors"] if m["site_id"] == site_id), None)
        for hour in manifest["hours"]
    ]


def _runs(values: list) -> list[int]:
    """Lengths of the runs of consecutive non-null values."""
    runs, length = [], 0
    for value in values + [None]:
        if value is None:
            if length:
                runs.append(length)
            length = 0
        else:
            length += 1
    return runs


def _stats_text(manifest: dict, site_id: str) -> str:
    history = _history(manifest, site_id)
    diffs = [m["difference"] for m in history if m and m["difference"] is not None]
    if not diffs:
        return "Window: no hours with a map–monitor difference"
    mean = sum(diffs) / len(diffs)
    rmse = (sum(d * d for d in diffs) / len(diffs)) ** 0.5
    return (
        f"Last {len(manifest['hours'])} h: mean difference (map − observed) {_signed(mean)} µg/m³"
        f" · RMSE {rmse:.1f} µg/m³ · n = {len(diffs)}"
    )


def _triangle(page, name: str):
    return page.locator(f'.monitor-icon[aria-label="AirNow monitor {name}"]')


def _history_popup(page):
    return page.locator(".leaflet-popup-content .monitor-history")


def _assert_closed(page):
    """The popup leaves the page once Leaflet's fade-out ends."""
    page.wait_for_selector(".monitor-history", state="detached", timeout=2_000)


def _marker_index(page) -> int:
    return int(_history_popup(page).locator(".hour-marker").get_attribute("data-index"))


M2 = "airnow:840110010002"  # flagged at 11:00
M5 = "airnow:840110010005"  # outside the grid: no map value, no difference


# @spec DASH-TEST-002, DASH-WEB-020, DASH-WEB-021
def test_monitor_popup_charts_observed_and_map_values_over_the_window(browser, served, site):
    manifest = _manifest(site)
    history = _history(manifest, M2)
    name = next(m["name"] for m in history if m)
    page, errors = _open(browser, served)
    _triangle(page, name).click()
    popup = _history_popup(page)
    assert popup.is_visible()
    assert popup.locator(".monitor-history-name").inner_text() == name

    chart = popup.locator("svg.history-chart")
    assert chart.get_attribute("role") == "img"
    observed = [m for m in history if m and m["obs"] is not None]
    assert chart.locator("circle.obs").count() == len(observed)
    flagged = [m for m in observed if m["qc_flags"]]
    assert flagged, "the fixture flags M2 at 11:00"
    hollow = chart.locator("circle.obs.flagged")
    assert hollow.count() == len(flagged)
    assert all(
        hollow.nth(i).get_attribute("fill") == "none" for i in range(hollow.count())
    ), "flagged observations are hollow"
    solid = chart.locator("circle.obs:not(.flagged)")
    assert all(solid.nth(i).get_attribute("fill") != "none" for i in range(solid.count()))

    # the map line breaks at every hour without a map value (gap hours included)
    runs = _runs([m["map_value"] if m else None for m in history])
    lines = chart.locator("polyline.map-line")
    assert [len(lines.nth(i).get_attribute("points").split()) for i in range(lines.count())] == runs

    hours = [h["hour"] for h in manifest["hours"]]
    latest = hours.index(manifest["latest_hour"])
    assert _marker_index(page) == latest

    top = max(
        v for m in history if m for v in (m["obs"], m["map_value"]) if v is not None
    )
    assert chart.locator(".y-min").text_content() == "0"
    assert chart.locator(".y-max").text_content() == f"{top:.1f}"
    assert chart.locator(".y-label").text_content() == "µg/m³"
    # the window runs 6:00–11:00 AM EDT on one Eastern date
    assert chart.locator(".x-start").text_content() == "Mon, Sep 14"
    assert chart.locator(".x-end").text_content() == "Mon, Sep 14"
    legend = popup.locator(".history-legend").inner_text()
    assert "● observed" in legend and "— map" in legend
    assert errors == []
    page.close()


# @spec DASH-WEB-021
def test_the_history_chart_needs_no_library():
    scripts = re.findall(r"<script[^>]*src=\"([^\"]+)\"", html())
    assert scripts == [LEAFLET + "leaflet.min.js", "app.js"], scripts
    assert "createElementNS" in script() or "<svg" in script()


# @spec DASH-TEST-002, DASH-WEB-022
def test_monitor_popup_states_the_window_mean_difference_rmse_and_n(browser, served, site):
    manifest = _manifest(site)
    page, _ = _open(browser, served)
    for site_id in (M2, "airnow:840110010001", M5):
        name = next(m["name"] for m in _history(manifest, site_id) if m)
        _triangle(page, name).dispatch_event("click")  # M5 lies north of the map's view
        stats = _history_popup(page).locator(".history-stats").inner_text()
        assert stats == _stats_text(manifest, site_id), (site_id, stats)
    assert "no hours with" in _stats_text(manifest, M5)
    assert "Last 5 h" in _stats_text(manifest, M2)
    page.close()


# @spec DASH-TEST-002, DASH-WEB-023
def test_monitor_popup_follows_the_hour_until_closed(browser, served, site):
    manifest = _manifest(site)
    name = next(m["name"] for m in _history(manifest, M2) if m)
    page, errors = _open(browser, served)
    _triangle(page, name).click()
    stats = _history_popup(page).locator(".history-stats").inner_text()
    start = _marker_index(page)

    page.locator("#slider").focus()
    page.keyboard.press("ArrowLeft")
    assert _history_popup(page).is_visible(), "the popup stays open as the hour changes"
    assert _marker_index(page) == start - 1
    page.keyboard.press("End")  # a gap hour
    assert _history_popup(page).is_visible()
    assert _marker_index(page) == len(manifest["hours"]) - 1
    assert _history_popup(page).locator(".history-stats").inner_text() == stats

    page.locator("#play").click()  # playback loops to the first hour
    page.wait_for_function(
        "() => document.querySelector('.monitor-history .hour-marker')"
        ".getAttribute('data-index') === '0'",
        timeout=3_000,
    )
    page.locator("#play").click()
    assert _history_popup(page).is_visible()

    page.locator(".leaflet-popup-close-button").click()
    _assert_closed(page)
    _triangle(page, name).click()
    # another popup (dispatched: the history popup may cover the sensor)
    page.locator("path.sensor-marker").first.dispatch_event("click")
    _assert_closed(page)
    _triangle(page, name).click()
    page.keyboard.press("Escape")
    _assert_closed(page)
    assert errors == []
    page.close()


# @spec DASH-TEST-002, DASH-WEB-024
def test_monitor_triangles_take_the_keyboard_and_the_popup_is_labelled(browser, served, site):
    manifest = _manifest(site)
    names = {m["name"] for h in manifest["hours"] for m in h["monitors"]}
    page, _ = _open(browser, served)
    icons = page.locator(".monitor-icon")
    assert icons.count() >= 4
    for i in range(icons.count()):
        icon = icons.nth(i)
        assert icon.get_attribute("tabindex") == "0"
        assert icon.get_attribute("role") == "button"
        label = icon.get_attribute("aria-label")
        assert label.startswith("AirNow monitor ") and label[len("AirNow monitor "):] in names

    name = next(m["name"] for m in _history(manifest, M2) if m)
    triangle = _triangle(page, name)
    triangle.focus()
    page.keyboard.press("Enter")
    assert _history_popup(page).is_visible()
    chart_name = _history_popup(page).locator("svg.history-chart").get_attribute("aria-label")
    assert name in chart_name and "observed and map PM2.5" in chart_name
    assert _stats_text(manifest, M2) in chart_name
    page.keyboard.press("Escape")
    _assert_closed(page)
    assert page.evaluate("() => document.activeElement.getAttribute('aria-label')") == (
        f"AirNow monitor {name}"
    )
    page.keyboard.press(" ")
    assert _history_popup(page).is_visible(), "Space opens the popup too"
    page.close()

    page, _ = _open(browser, served, width=360, height=740)
    _triangle(page, name).click()
    page.wait_for_timeout(400)  # Leaflet pans the map to bring the popup into view
    box = page.locator(".leaflet-popup").bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= 360, box
    assert box["y"] >= 0 and box["y"] + box["height"] <= 740, box
    page.close()


_CHART_SIZES = """() => {
  const svg = document.querySelector('.monitor-history svg.history-chart');
  const box = svg.getBoundingClientRect();
  const px = (el, prop) => parseFloat(getComputedStyle(el)[prop]);
  const all = (sel) => [...svg.querySelectorAll(sel)];
  return {
    width: box.width,
    height: box.height,
    viewBox: svg.getAttribute('viewBox').split(' ').map(Number),
    text: Math.min(...all('text').map((t) => px(t, 'fontSize'))),
    radius: Math.min(...all('circle.obs').map((c) => parseFloat(c.getAttribute('r')))),
    dotStroke: Math.min(...all('circle.obs').map((c) => px(c, 'strokeWidth'))),
    line: Math.min(...all('polyline.map-line').map((l) => px(l, 'strokeWidth'))),
    marker: px(svg.querySelector('.hour-marker'), 'strokeWidth'),
    legend: px(document.querySelector('.monitor-history .history-legend'), 'fontSize'),
    stats: px(document.querySelector('.monitor-history .history-stats'), 'fontSize'),
  };
}"""


def _assert_readable(sizes: dict, width: float) -> None:
    """The chart is drawn at its shown width, 2 : 1, with text and marks at their sizes."""
    assert abs(sizes["width"] - width) <= 1, sizes
    assert abs(sizes["height"] - sizes["width"] / 2) <= 1, sizes
    # drawn in CSS pixels, not scaled: the coordinate space matches the box shown
    assert abs(sizes["viewBox"][2] - sizes["width"]) <= 1, sizes
    assert abs(sizes["viewBox"][3] - sizes["height"]) <= 1, sizes
    assert sizes["text"] >= 13, sizes
    assert sizes["radius"] >= 5 and sizes["dotStroke"] >= 2, sizes
    assert sizes["line"] >= 3 and sizes["marker"] >= 2, sizes
    assert sizes["legend"] >= 14 and sizes["stats"] >= 14, sizes


# @spec DASH-TEST-002, DASH-WEB-021
def test_history_chart_is_520_by_260_on_a_desktop_and_keeps_its_sizes_on_a_phone(
    browser, served, site
):
    name = next(m["name"] for m in _history(_manifest(site), M2) if m)
    page, errors = _open(browser, served, width=1280, height=900)
    _triangle(page, name).click()
    _assert_readable(page.evaluate(_CHART_SIZES), 520)

    # resized while open: redrawn at the new width, the marker where it was
    index = _marker_index(page)
    page.set_viewport_size({"width": 480, "height": 900})
    page.wait_for_timeout(300)
    assert _history_popup(page).is_visible()
    content = _history_popup(page).bounding_box()["width"]
    assert content < 520
    _assert_readable(page.evaluate(_CHART_SIZES), content)
    assert _marker_index(page) == index
    assert errors == []
    page.close()

    page, errors = _open(browser, served, width=360, height=740)
    _triangle(page, name).click()
    content = _history_popup(page).bounding_box()["width"]
    _assert_readable(page.evaluate(_CHART_SIZES), content)
    assert errors == []
    page.close()


def _overlaps(a: dict, b: dict) -> bool:
    return not (
        a["x"] + a["width"] <= b["x"] or b["x"] + b["width"] <= a["x"]
        or a["y"] + a["height"] <= b["y"] or b["y"] + b["height"] <= a["y"]
    )


# @spec DASH-TEST-002, DASH-WEB-024
@pytest.mark.parametrize("width, height", [(1280, 900), (360, 740)])
def test_the_history_popup_pans_into_the_map_clear_of_the_zoom_control(
    browser, served, site, width, height
):
    manifest = _manifest(site)
    names = sorted({m["name"] for h in manifest["hours"] for m in h["monitors"]})
    page, errors = _open(browser, served, width=width, height=height)
    for name in names:
        _triangle(page, name).dispatch_event("click")  # some monitors lie outside the view
        page.wait_for_timeout(400)  # Leaflet pans the map to bring the popup into view
        popup = page.locator(".leaflet-popup").bounding_box()
        frame = page.locator("#map").bounding_box()
        zoom = page.locator(".leaflet-control-zoom").bounding_box()
        assert popup["width"] <= 0.92 * width, (name, popup)
        assert popup["x"] >= frame["x"] and popup["y"] >= frame["y"], (name, popup, frame)
        assert popup["x"] + popup["width"] <= frame["x"] + frame["width"], (name, popup, frame)
        assert popup["y"] + popup["height"] <= frame["y"] + frame["height"], (name, popup, frame)
        assert not _overlaps(popup, zoom), (name, popup, zoom)
        assert popup["x"] >= 0 and popup["x"] + popup["width"] <= width, (name, popup)
        page.keyboard.press("Escape")
        _assert_closed(page)
    assert errors == []
    page.close()


UNCERTAINTY_NOTE = (
    "Shading shows kriging uncertainty only. In testing, the full 95% range was about ±4 µg/m³ "
    "(see About)."
)


# @spec DASH-TEST-002, DASH-WEB-025
def test_uncertainty_view_says_the_shading_is_kriging_uncertainty_only(browser, served):
    page, _ = _open(browser, served)
    note = page.locator("#legend-uncertainty")
    assert not note.is_visible()
    page.locator("#kind-sd").click()
    assert note.is_visible() and note.inner_text() == UNCERTAINTY_NOTE
    page.locator("#slider").focus()
    page.keyboard.press("End")  # a gap hour: the note is about the view, not the hour
    assert note.is_visible()
    page.locator("#kind-diff").click()
    assert not note.is_visible()
    page.locator("#kind-pm25").click()
    assert not note.is_visible()
    page.close()
