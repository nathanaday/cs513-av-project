"""The heads-up display laid over a recorded drive's video: speed, acceleration, controls, route, and events.

Pillow, which matplotlib depends on, draws it; both are imported only when a display is drawn.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace

from ..driver.models.driving_scenario_telemetry import (
    NO_GAP_M,
    DrivingScenarioTelemetry,
    Signal,
    TelemetryEvent,
    TelemetryEventKind,
)
from .driver_drawing import KMH_PER_MPS
from .utilities import THEME

HUD = THEME.hud
FRAME_HEIGHT_PX = 720
MAX_BANNERS = 3
BANNER_ALPHA = 220


def pillow_tools(caller: str):
    """Import Pillow, and matplotlib for its bundled fonts.

    Args:
        caller: The name of the function that needs them, for the error message.

    Returns:
        A namespace of `Image`, `ImageDraw`, `ImageColor`, `ImageFont`, and a
        `font_path(bold)` that finds DejaVu Sans.

    Raises:
        ImportError: If matplotlib or Pillow is not installed.
    """
    try:
        from matplotlib import font_manager
        from PIL import Image, ImageColor, ImageDraw, ImageFont
    except ImportError:
        raise ImportError(f"{caller} needs matplotlib and Pillow: pip install 'pyotter[view]'") from None

    def font_path(bold: bool) -> str:
        weight = "bold" if bold else "normal"
        return font_manager.findfont(font_manager.FontProperties(family="DejaVu Sans", weight=weight))

    return SimpleNamespace(Image=Image, ImageColor=ImageColor, ImageDraw=ImageDraw, ImageFont=ImageFont,
                           font_path=font_path)


@dataclass(frozen=True)
class Box:
    x: int
    y: int
    width: int
    height: int

    @property
    def right(self) -> int:
        return self.x + self.width

    @property
    def bottom(self) -> int:
        return self.y + self.height

    def at_fraction(self, fraction: float) -> int:
        """The x of a point a fraction of the way across, kept inside the box."""
        kept = min(max(fraction, 0.0), 1.0)
        return round(self.x + kept * self.width)


class HudFonts:
    """The three text sizes of the display, scaled to the frame."""

    def __init__(self, tools, scale: float):
        regular = tools.font_path(bold=False)
        bold = tools.font_path(bold=True)
        self.small = tools.ImageFont.truetype(regular, round(HUD.small_font_px * scale))
        self.medium = tools.ImageFont.truetype(bold, round(HUD.font_px * scale))
        self.big = tools.ImageFont.truetype(bold, round(HUD.big_font_px * scale))


class HudCanvas:
    """One transparent frame to draw on, with sizes given in pixels of a 720-pixel-high frame."""

    def __init__(self, tools, fonts: HudFonts, width: int, height: int):
        self.tools = tools
        self.fonts = fonts
        self.width = width
        self.height = height
        self.scale = height / FRAME_HEIGHT_PX
        self.image = tools.Image.new("RGBA", (width, height), (0, 0, 0, 0))
        self.draw = tools.ImageDraw.Draw(self.image)

    def px(self, size_px: float) -> int:
        return round(size_px * self.scale)

    def box(self, x_px: float, y_px: float, size_px: tuple[float, float]) -> Box:
        return Box(self.px(x_px), self.px(y_px), self.px(size_px[0]), self.px(size_px[1]))

    def rgba(self, color: str, alpha: int = 255) -> tuple[int, int, int, int]:
        red, green, blue = self.tools.ImageColor.getrgb(color)[:3]
        return red, green, blue, alpha

    def panel(self, box: Box, color: str = HUD.panel, alpha: int = HUD.panel_alpha) -> None:
        corners = [box.x, box.y, box.right, box.bottom]
        self.draw.rounded_rectangle(corners, radius=self.px(8), fill=self.rgba(color, alpha))

    def text(self, x: int, y: int, text: str, font, color: str, anchor: str = "ls") -> None:
        self.draw.text((x, y), text, font=font, fill=self.rgba(color), anchor=anchor)

    def text_width(self, text: str, font) -> int:
        return round(self.draw.textlength(text, font=font))

    def fitted(self, text: str, font, width: int) -> str:
        """The text, cut short with an ellipsis if it is wider than `width`."""
        if self.text_width(text, font) <= width:
            return text
        while text and self.text_width(f"{text}…", font) > width:
            text = text[:-1]
        return f"{text}…"

    def bar(self, box: Box) -> None:
        self.draw.rectangle([box.x, box.y, box.right, box.bottom], fill=self.rgba(HUD.track))

    def fill_across(self, bar: Box, start: float, end: float, color: str) -> None:
        """Fill a bar between two fractions of its width, in either order."""
        left = bar.at_fraction(min(start, end))
        right = bar.at_fraction(max(start, end))
        if right > left:
            self.draw.rectangle([left, bar.y, right, bar.bottom], fill=self.rgba(color))

    def fill_up(self, bar: Box, fraction: float, color: str) -> None:
        """Fill a bar from its bottom to a fraction of its height."""
        kept = min(max(fraction, 0.0), 1.0)
        top = round(bar.bottom - kept * bar.height)
        if top < bar.bottom:
            self.draw.rectangle([bar.x, top, bar.right, bar.bottom], fill=self.rgba(color))

    def tick(self, bar: Box, fraction: float, color: str) -> None:
        """A mark across a bar, taller than it, at a fraction of its width."""
        x = bar.at_fraction(fraction)
        middle = (bar.y + bar.bottom) / 2
        half = self.px(HUD.tick_px) / 2
        half_width = max(1, self.px(1.5))
        self.draw.rectangle([x - half_width, round(middle - half), x + half_width, round(middle + half)],
                            fill=self.rgba(color))


def shown_number(value: float, digits: int) -> float:
    """A value rounded for display, so that a small negative value reads 0 rather than -0."""
    return round(value, digits) + 0.0


def sample_at(run: DrivingScenarioTelemetry, index: int) -> dict[Signal, float]:
    """Every signal at a sample. Past the last sample, the last one."""
    kept = min(max(index, 0), len(run) - 1)
    return {signal: column[kept] for signal, column in run.signals.items()}


def top_speed_kmh(run: DrivingScenarioTelemetry) -> float:
    """Where the speed bar ends: a little past the fastest speed, plan, or limit of the run."""
    fastest = 0.0
    for signal in (Signal.SPEED_MPS, Signal.TARGET_SPEED_MPS, Signal.ALLOWED_SPEED_MPS, Signal.SPEED_LIMIT_MPS):
        fastest = max([fastest, *run.signals[signal]])
    return max(fastest * KMH_PER_MPS * HUD.speed_headroom, 1.0)


def acceleration_color(value_mps2: float, comfort_mps2: float, braking_limit_mps2: float) -> str:
    if value_mps2 >= 0:
        return HUD.accelerating_color
    if -value_mps2 > braking_limit_mps2:
        return HUD.past_braking_limit_color
    if -value_mps2 > comfort_mps2:
        return HUD.hard_braking_color
    return HUD.braking_color


def hazard_name(event: TelemetryEvent) -> str:
    return str(event.detail.get("hazard_id", "hazard")).replace("_", " ")


def event_text(event: TelemetryEvent) -> str:
    """What a banner says about an event."""
    name = hazard_name(event)
    kind = event.kind
    if kind == TelemetryEventKind.COLLISION:
        return f"collision with {event.detail.get('other', 'a road user')}"
    if kind == TelemetryEventKind.HAZARD_SEEN:
        return f"{name} seen at {event.detail.get('distance_m', 0.0):.0f} m"
    if kind == TelemetryEventKind.HAZARD_TRIGGERED:
        behavior = str(event.detail.get("behavior", "move")).replace("_", " ")
        return f"{name} starts to {behavior}"
    if kind == TelemetryEventKind.HAZARD_STARTED:
        return f"{name} placed"
    if kind == TelemetryEventKind.HAZARD_BLOCKED:
        return f"{name} could not be placed"
    if kind == TelemetryEventKind.HAZARD_ENDED:
        return f"{name} gone"
    return "arrived"


def shown_events(run: DrivingScenarioTelemetry, time_s: float) -> list[TelemetryEvent]:
    """The events whose banners are up at a moment, newest first."""
    colors = dict(HUD.event_colors.items())
    shown = []
    for event in run.events:
        is_recent = time_s - HUD.banner_s < event.time_s <= time_s
        if is_recent and event.kind.value in colors:
            shown.append(event)
    shown.reverse()
    return shown[:MAX_BANNERS]


def draw_speed_panel(canvas: HudCanvas, run: DrivingScenarioTelemetry, sample: dict[Signal, float],
                     top_kmh: float) -> None:
    """Speed against the plan, the driver's choice and the limit; then acceleration against the braking limits."""
    margin = HUD.margin_px
    size = HUD.speed_panel_px
    box = canvas.box(margin, FRAME_HEIGHT_PX - margin - size[1], size)
    canvas.panel(box)
    fonts = canvas.fonts
    pad = canvas.px(HUD.padding_px)
    left = box.x + pad
    right = box.right - pad

    speed_kmh = sample[Signal.SPEED_MPS] * KMH_PER_MPS
    canvas.text(left, box.y + pad, "SPEED", fonts.small, HUD.text_muted, anchor="la")
    number = f"{shown_number(speed_kmh, 0):.0f}"
    baseline = box.y + canvas.px(82)
    canvas.text(left, baseline, number, fonts.big, HUD.speed_color)
    unit_x = left + canvas.text_width(number, fonts.big) + canvas.px(8)
    canvas.text(unit_x, baseline, "km/h", fonts.medium, HUD.text_muted)

    references = [
        ("plan", sample[Signal.TARGET_SPEED_MPS], HUD.plan_color),
        ("allowed", sample[Signal.ALLOWED_SPEED_MPS], HUD.allowed_color),
        ("limit", sample[Signal.SPEED_LIMIT_MPS], HUD.limit_color),
    ]
    for row, (label, value_mps, color) in enumerate(references):
        line = f"{label} {value_mps * KMH_PER_MPS:.0f} km/h"
        canvas.text(right, box.y + pad + canvas.px(14 + 21 * row), line, fonts.small, color, anchor="rs")

    speed_bar = Box(left, box.y + canvas.px(96), right - left, canvas.px(HUD.bar_px))
    canvas.bar(speed_bar)
    canvas.fill_across(speed_bar, 0.0, speed_kmh / top_kmh, HUD.speed_color)
    for _, value_mps, color in references:
        canvas.tick(speed_bar, value_mps * KMH_PER_MPS / top_kmh, color)

    area_top = box.y + canvas.px(122)
    draw_acceleration(canvas, run, sample, Box(left, area_top, right - left, box.bottom - pad - area_top))


def draw_acceleration(canvas: HudCanvas, run: DrivingScenarioTelemetry, sample: dict[Signal, float],
                      area: Box) -> None:
    """A bar from the car's braking limit to the acceleration limit, filled from zero to the acceleration now."""
    fonts = canvas.fonts
    low = -run.driver.max_braking_mps2
    high = run.driver.safety.max_acceleration_mps2
    comfort = run.driver.safety.comfort_deceleration_mps2
    value = shown_number(sample[Signal.ACCELERATION_MPS2], 1)

    def fraction(mps2: float) -> float:
        return (mps2 - low) / (high - low)

    canvas.text(area.x, area.y, "ACCELERATION", fonts.small, HUD.text_muted, anchor="la")
    color = acceleration_color(value, comfort, -low)
    canvas.text(area.right, area.y, f"{value:+.1f} m/s²", fonts.medium, color, anchor="ra")
    bar = Box(area.x, area.y + canvas.px(28), area.width, canvas.px(HUD.bar_px))
    canvas.bar(bar)
    canvas.fill_across(bar, fraction(0.0), fraction(value), color)
    canvas.tick(bar, fraction(0.0), HUD.text_muted)
    canvas.tick(bar, fraction(-comfort), HUD.hard_braking_color)
    labels_y = bar.bottom + canvas.px(8)
    canvas.text(bar.x, labels_y, f"car limit {low:.1f}", fonts.small, HUD.text_muted, anchor="la")
    canvas.text(bar.at_fraction(fraction(-comfort)), labels_y, f"comfort {-comfort:.1f}", fonts.small,
                HUD.hard_braking_color, anchor="ma")
    canvas.text(bar.right, labels_y, f"{high:+.1f}", fonts.small, HUD.text_muted, anchor="ra")


def draw_controls_panel(canvas: HudCanvas, sample: dict[Signal, float]) -> None:
    """Throttle and brake as bars that fill upward, and steering as a bar filled from its middle."""
    margin = HUD.margin_px
    size = HUD.controls_panel_px
    frame_width_px = canvas.width / canvas.scale
    box = canvas.box(frame_width_px - margin - size[0], FRAME_HEIGHT_PX - margin - size[1], size)
    canvas.panel(box)
    fonts = canvas.fonts
    pad = canvas.px(HUD.padding_px)
    column_width = (box.width - 2 * pad) // 2
    pedals = [("THROTTLE", Signal.THROTTLE, HUD.throttle_color), ("BRAKE", Signal.BRAKE, HUD.brake_color)]
    for column, (label, signal, color) in enumerate(pedals):
        middle = box.x + pad + column * column_width + column_width // 2
        canvas.text(middle, box.y + pad, label, fonts.small, HUD.text_muted, anchor="ma")
        half = canvas.px(18)
        bar = Box(middle - half, box.y + canvas.px(42), 2 * half, canvas.px(84))
        canvas.bar(bar)
        canvas.fill_up(bar, sample[signal], color)

    canvas.text(box.x + pad, box.y + canvas.px(142), "STEER", fonts.small, HUD.text_muted, anchor="la")
    steer = shown_number(sample[Signal.STEER], 2)
    canvas.text(box.right - pad, box.y + canvas.px(142), f"{steer:+.2f}", fonts.small, HUD.text, anchor="ra")
    bar = Box(box.x + pad, box.y + canvas.px(166), box.width - 2 * pad, canvas.px(HUD.bar_px))
    canvas.bar(bar)
    canvas.fill_across(bar, 0.5, 0.5 + steer / 2, HUD.steer_color)
    canvas.tick(bar, 0.5, HUD.text_muted)


def draw_run_panel(canvas: HudCanvas, run: DrivingScenarioTelemetry, sample: dict[Signal, float]) -> None:
    """The run's name, the time, progress along the route, the gap ahead, and how far the driver can see."""
    margin = HUD.margin_px
    box = canvas.box(margin, margin, HUD.run_panel_px)
    canvas.panel(box)
    fonts = canvas.fonts
    pad = canvas.px(HUD.padding_px)
    name = canvas.fitted(run.scenario_name or "run", fonts.medium, box.width - 2 * pad)
    canvas.text(box.x + pad, box.y + pad, name, fonts.medium, HUD.text, anchor="la")
    progress_m = sample[Signal.PROGRESS_M]
    route_m = progress_m + sample[Signal.REMAINING_M]
    gap_ahead_m = sample[Signal.GAP_AHEAD_M]
    gap_text = f"{gap_ahead_m:.1f} m" if gap_ahead_m < NO_GAP_M else "none in path"
    rows = [
        ("time", f"{sample[Signal.TIME_S]:.1f} s"),
        ("route", f"{progress_m:.0f} of {route_m:.0f} m"),
        ("gap ahead", gap_text),
        ("sight", f"{sample[Signal.DETECTION_RANGE_M]:.0f} m"),
    ]
    for row, (label, value) in enumerate(rows):
        baseline = box.y + canvas.px(HUD.padding_px + 48 + 22 * row)
        canvas.text(box.x + pad, baseline, label, fonts.small, HUD.text_muted)
        canvas.text(box.right - pad, baseline, value, fonts.small, HUD.text, anchor="rs")


def draw_banners(canvas: HudCanvas, run: DrivingScenarioTelemetry, time_s: float) -> None:
    """One banner per recent event, stacked down from the top middle, newest on top."""
    colors = dict(HUD.event_colors.items())
    width_px, height_px = HUD.banner_px
    frame_width_px = canvas.width / canvas.scale
    for row, event in enumerate(shown_events(run, time_s)):
        y_px = HUD.margin_px + row * (height_px + HUD.gap_px)
        box = canvas.box((frame_width_px - width_px) / 2, y_px, HUD.banner_px)
        canvas.panel(box, colors[event.kind.value], BANNER_ALPHA)
        middle_x = (box.x + box.right) // 2
        middle_y = (box.y + box.bottom) // 2
        canvas.text(middle_x, middle_y, event_text(event), canvas.fonts.medium, HUD.text, anchor="mm")


class HudPainter:
    """Draws the display of each sample of one run, at one frame size."""

    def __init__(self, run: DrivingScenarioTelemetry, width: int, height: int, caller: str):
        if not len(run):
            raise ValueError("the telemetry has no samples")
        self.tools = pillow_tools(caller)
        self.run = run
        self.width = width
        self.height = height
        self.fonts = HudFonts(self.tools, height / FRAME_HEIGHT_PX)
        self.top_kmh = top_speed_kmh(run)

    def frame(self, index: int):
        """The display at a sample, as a transparent RGBA image the size of the frame."""
        canvas = HudCanvas(self.tools, self.fonts, self.width, self.height)
        sample = sample_at(self.run, index)
        draw_run_panel(canvas, self.run, sample)
        draw_speed_panel(canvas, self.run, sample, self.top_kmh)
        draw_controls_panel(canvas, sample)
        draw_banners(canvas, self.run, sample[Signal.TIME_S])
        return canvas.image
