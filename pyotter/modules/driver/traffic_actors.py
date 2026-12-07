"""The traffic cars and traffic lights of a run on a CARLA server.

CARLA's Traffic Manager drives every traffic car. It runs in synchronous mode
with the roll's seed, and each car's turns are pinned to the itinerary the
roll drew, so the run itself draws nothing.

This module does not import carla: `carla_runner` passes the module in.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

from ...core.models.world_hazard_library import RED_LIGHT_RUNNER, TRAFFIC
from ...core.models.world_road_graph import SegmentPosition, WorldRoadGraph
from ...core.utilities.config import CONFIG
from ..world.models.world_hazard_spawns import EventSpawn, TrafficCar, WorldHazardSpawns
from .models.driving_scenario_telemetry import DrivingScenarioTelemetry, TelemetryEventKind
from .models.road_user_track import RoadUserTrack
from .road_users import worth_sighting
from .traffic import ItineraryProgress, LightState, Vehicle, runner_due

SETTINGS = CONFIG.driver.runner.traffic
RUNNER = CONFIG.driver.runner
KMH_PER_MPS = 3.6


class TrafficLights:
    """The map's traffic lights, by the junction lane each one controls."""

    def __init__(self, carla, world, graph: WorldRoadGraph):
        """Map each light to the segments it controls, from the light's affected lanes.

        Raises:
            RuntimeError: If a lane the graph says has a light has none on the server.
        """
        self.carla = carla
        self.lights = sorted(world.get_actors().filter("traffic.traffic_light*"), key=lambda light: light.id)
        self.by_lane = {}
        for light in self.lights:
            for waypoint in light.get_affected_lane_waypoints():
                self.by_lane[f"r{waypoint.road_id}.s{waypoint.section_id}.l{waypoint.lane_id}"] = light
        missing = sorted(set(graph.signal_lanes) - set(self.by_lane))
        if missing:
            raise RuntimeError(f"the server has no traffic light for {missing[0]}, which the road graph says has one")

    def reset(self) -> None:
        """Restart every group's cycle, so that each run meets the lights in the same phase."""
        done = set()
        for light in self.lights:
            if light.id not in done:
                done.update(member.id for member in light.get_group_traffic_lights())
                light.reset_group()

    def run_leads(self, world, graph: WorldRoadGraph, leads: tuple[tuple[int, float], ...], delta_s: float) -> None:
        """Tick the world until the lights of each junction have run for that junction's lead.

        The world ticks for the longest lead, and the cycle of each group of
        lights in a junction is restarted when the junction's own lead is what
        remains. Nothing ticks with no leads.

        Args:
            world: The CARLA world, in synchronous mode, with nothing placed in it yet.
            graph: The run's graph, which says which lanes of a junction have a light.
            leads: (junction id, seconds) pairs.
            delta_s: The length of a tick.
        """
        due: dict[int, list] = {}
        for junction_id, lead_s in leads:
            grouped = set()
            for segment in graph.signal_lanes_in(junction_id):
                light = self.by_lane[segment.id]
                if light.id not in grouped:
                    grouped.update(member.id for member in light.get_group_traffic_lights())
                    due.setdefault(round(lead_s / delta_s), []).append(light)
        for remaining in range(max(due, default=0), 0, -1):
            for light in due.get(remaining, ()):
                light.reset_group()
            world.tick()

    def state(self, segment_id: str) -> LightState:
        """What the light of a junction lane shows now."""
        state = self.by_lane[segment_id].state
        if state == self.carla.TrafficLightState.Red:
            return LightState.RED
        if state == self.carla.TrafficLightState.Yellow:
            return LightState.YELLOW
        return LightState.GREEN


@dataclass
class _TrafficActor:
    actor: object
    car: TrafficCar
    progress: ItineraryProgress
    track: RoadUserTrack
    detail: dict
    half_length_m: float
    half_width_m: float
    half_height_m: float
    born_s: float
    limit_kmh: float
    runner_lane: str | None = None
    seen: bool = False
    handed_over: bool = True


class TrafficActors:
    """The traffic cars of a run: those that exist from the start, and the red-light runners born during it."""

    def __init__(self, carla, client, world, graph: WorldRoadGraph, spawns: WorldHazardSpawns,
                 telemetry: DrivingScenarioTelemetry, lights: TrafficLights | None, log: Callable[[str], None],
                 port: int = CONFIG.carla.traffic_manager_port):
        self.carla = carla
        self.world = world
        self.port = port
        self.graph = graph
        self.spawns = spawns
        self.telemetry = telemetry
        self.lights = lights
        self.log = log
        self.cars: list[_TrafficActor] = []
        self.pending = [event for event in spawns.events if event.vehicle is not None]
        if self.pending and lights is None:
            raise RuntimeError("the run has red-light runners, and its forecast has no signals")
        self.library = world.get_blueprint_library()
        self.manager = client.get_trafficmanager(port)
        self.manager.set_synchronous_mode(True)
        self.manager.set_random_device_seed(spawns.seed)
        self.manager.set_hybrid_physics_mode(False)
        self.resend_ticks = max(1, round(SETTINGS.path_resend_s / telemetry.delta_s))
        self.track_ticks = max(1, round(SETTINGS.track_every_s / telemetry.delta_s))
        self.tick = 0

    def spawn_all(self) -> None:
        """Place every traffic car at its start, held still. A car whose place is occupied is logged and skipped."""
        blocked = 0
        for car in self.spawns.traffic:
            detail = _detail(TRAFFIC, car.position, car)
            actor = self.world.try_spawn_actor(self.library.find(car.blueprint), self._place(car.position))
            if actor is None:
                blocked += 1
                self.telemetry.add_event(0.0, TelemetryEventKind.HAZARD_BLOCKED, **detail)
                continue
            actor.apply_control(self.carla.VehicleControl(brake=1.0, hand_brake=True))
            self._enlist(actor, car, detail, born_s=-math.inf)
        self.log(f"{len(self.cars)} traffic cars placed, {blocked} blocked")

    def start(self) -> None:
        """Hand every traffic car to Traffic Manager. Called when the clock starts, so the world at time 0 is the roll."""
        for car in self.cars:
            self._hand_over(car, ignore_lights=False)

    def update(self, now_s: float, eye: tuple[float, float, float], reach_m: float,
               in_sight: Callable[[float, float, float], bool], arrivals: dict[int, float] | None = None) -> None:
        """Bear the runners that are due, keep each car on its itinerary, and record where the cars are.

        Args:
            now_s: The run's clock.
            eye: The car as (x, y, yaw_deg).
            reach_m: How far the driver sees.
            in_sight: Whether nothing blocks the driver's sight of a point (x, y, z).
            arrivals: Seconds until the car enters each junction it is about to enter, by junction id.
                A runner that waits for the car is born by it.
        """
        arrivals = arrivals or {}
        for event in list(self.pending):
            junction_id = self.graph.get_segment(event.position.segment_id).junction_id
            due = runner_due(event.start_s, event.trigger_s, event.give_up_s, now_s, arrivals.get(junction_id))
            if due and self.lights.state(event.position.segment_id) is LightState.RED:
                self.pending.remove(event)
                self._bear(event, now_s, eye, reach_m, in_sight)
        resend = self.tick % self.resend_ticks == 0
        record = self.tick % self.track_ticks == 0
        self.tick += 1
        for car in list(self.cars):
            if now_s <= car.born_s:
                continue
            if not car.actor.is_alive:
                self._removed(car, now_s)
                continue
            if not car.handed_over:
                self._hand_over(car, ignore_lights=True)
                car.handed_over = True
            transform = car.actor.get_transform()
            location = transform.location
            while car.progress.advance(location.x, location.y):
                self._entered(car, now_s)
            if resend and not car.progress.segment.in_junction:
                self._send_path(car)
            if record:
                car.track.add_sample(now_s, round(location.x, 2), round(location.y, 2),
                                     round(location.z - car.half_height_m, 2), round(transform.rotation.yaw, 1))

    def _entered(self, car: _TrafficActor, now_s: float) -> None:
        """A car has moved on to the next segment of its itinerary."""
        segment = car.progress.segment
        if segment.speed_limit_kmh != car.limit_kmh:
            car.limit_kmh = segment.speed_limit_kmh
            self.manager.set_desired_speed(car.actor, car.car.speed_factor * car.limit_kmh)
        if car.runner_lane is not None and car.progress.passed(car.runner_lane):
            # Out of the junction, the runner obeys the lights again and stays as a traffic car.
            car.runner_lane = None
            self.manager.ignore_lights_percentage(car.actor, 0.0)
            self.telemetry.add_event(now_s, TelemetryEventKind.HAZARD_ENDED, **car.detail)

    def _removed(self, car: _TrafficActor, now_s: float) -> None:
        """Forget a car the simulator destroyed during the run, and log it."""
        self.cars.remove(car)
        self.telemetry.add_event(now_s, TelemetryEventKind.HAZARD_ENDED, reason="removed", **car.detail)
        self.log(f"{now_s:7.2f} s  the simulator removed a {car.detail['hazard_id']} car")

    def _bear(self, event: EventSpawn, now_s: float, eye: tuple[float, float, float], reach_m: float,
              in_sight: Callable[[float, float, float], bool]) -> None:
        """Start a red-light runner upstream of its junction lane, at its cruise speed.

        The birth is dropped if another vehicle is close to the birth point, or the point is in the driver's sight.
        The runner is handed to Traffic Manager, with lights ignored, on the next tick: one handed over on the
        tick of its birth is sometimes never taken up, and then coasts in a straight line.
        """
        car = event.vehicle
        detail = dict(_detail(RED_LIGHT_RUNNER, event.position, car), start_s=round(event.start_s, 2))
        if event.trigger_s is not None:
            detail["trigger_s"] = round(event.trigger_s, 2)
        place = self._place(car.position)
        x, y, z = place.location.x, place.location.y, place.location.z
        crowded = math.hypot(x - eye[0], y - eye[1]) < SETTINGS.runner_clearance_m
        for other in self.cars:
            location = other.actor.get_location()
            crowded = crowded or math.hypot(x - location.x, y - location.y) < SETTINGS.runner_clearance_m
        visible = worth_sighting(eye, (x, y), reach_m) and in_sight(x, y, z)
        actor = None if crowded or visible else self.world.try_spawn_actor(self.library.find(car.blueprint), place)
        if actor is None:
            reason = "in sight" if visible and not crowded else "occupied"
            self.telemetry.add_event(now_s, TelemetryEventKind.HAZARD_BLOCKED, reason=reason, **detail)
            return
        self.telemetry.add_event(now_s, TelemetryEventKind.HAZARD_STARTED, **detail)
        enlisted = self._enlist(actor, car, detail, born_s=now_s, runner_lane=event.position.segment_id)
        heading = math.radians(place.rotation.yaw)
        speed_mps = car.speed_factor * enlisted.limit_kmh / KMH_PER_MPS
        actor.set_target_velocity(self.carla.Vector3D(speed_mps * math.cos(heading), speed_mps * math.sin(heading), 0.0))
        enlisted.handed_over = False

    def _place(self, position: SegmentPosition):
        """The CARLA transform of a point on a lane, facing along it, lifted clear of the road."""
        segment = self.graph.get_segment(position.segment_id)
        x, y, z = segment.point_at(position.offset_m)
        location = self.carla.Location(x, y, z + RUNNER.spawn_lift_m)
        return self.carla.Transform(location, self.carla.Rotation(yaw=segment.heading_at(position.offset_m)))

    def _enlist(self, actor, car: TrafficCar, detail: dict, born_s: float,
                runner_lane: str | None = None) -> _TrafficActor:
        extent = actor.bounding_box.extent
        detail = dict(detail, half_length_m=round(extent.x, 2), half_width_m=round(extent.y, 2))
        track = RoadUserTrack(kind=detail["hazard_id"], detail=detail)
        self.telemetry.road_users.append(track)
        progress = ItineraryProgress(self.graph, car.itinerary)
        enlisted = _TrafficActor(actor, car, progress, track, detail, extent.x, extent.y, extent.z, born_s,
                                 progress.segment.speed_limit_kmh, runner_lane)
        self.cars.append(enlisted)
        return enlisted

    def _hand_over(self, car: _TrafficActor, ignore_lights: bool) -> None:
        """Give a car to Traffic Manager with its path and speed, lane changes off."""
        self.manager.auto_lane_change(car.actor, False)
        self.manager.ignore_lights_percentage(car.actor, 100.0 if ignore_lights else 0.0)
        self.manager.set_desired_speed(car.actor, car.car.speed_factor * car.limit_kmh)
        self._send_path(car)
        car.actor.set_autopilot(True, self.port)

    def _send_path(self, car: _TrafficActor) -> None:
        points = [self.carla.Location(x, y, z) for x, y, z in car.progress.path_ahead()]
        if points:
            self.manager.set_path(car.actor, points)

    def near(self, eye: tuple[float, float, float], reach_m: float,
             now_s: float) -> list[tuple[_TrafficActor, Vehicle, float]]:
        """The traffic cars within the driver's reach and not far behind it.

        A car born on this tick is not yet in place, and is left out.

        Returns:
            Each car with its state now and the height of its center.
        """
        found = []
        for car in self.cars:
            if now_s <= car.born_s:
                continue
            transform = car.actor.get_transform()
            location = transform.location
            if not worth_sighting(eye, (location.x, location.y), reach_m + car.half_length_m):
                car.seen = False
                continue
            velocity = car.actor.get_velocity()
            vehicle = Vehicle(location.x, location.y, transform.rotation.yaw, velocity.x, velocity.y,
                              car.half_length_m, car.half_width_m)
            found.append((car, vehicle, location.z + car.half_height_m))
        return found

    def note_seen(self, car: _TrafficActor, seen: bool, now_s: float, distance_m: float) -> None:
        """Log the tick a red-light runner comes into the driver's sight after being out of it."""
        if seen and not car.seen and car.runner_lane is not None:
            self.telemetry.add_event(now_s, TelemetryEventKind.HAZARD_SEEN, distance_m=round(distance_m, 2),
                                     **car.detail)
        car.seen = seen

    def actor_ids(self) -> list[int]:
        return [car.actor.id for car in self.cars]

    def release(self) -> None:
        """Take the cars back from Traffic Manager and return it to its own clock."""
        for car in self.cars:
            if car.actor.is_alive:
                car.actor.set_autopilot(False, self.port)
        self.manager.set_synchronous_mode(False)


def _detail(hazard_id: str, position: SegmentPosition, car: TrafficCar) -> dict:
    """What identifies a traffic car in a run's events and tracks: where it was rolled, and what it is."""
    return {
        "hazard_id": hazard_id,
        "segment_id": position.segment_id,
        "offset_m": round(position.offset_m, 2),
        "blueprint": car.blueprint,
    }
