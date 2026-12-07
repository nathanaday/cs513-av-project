"""Drive a scenario on a CARLA server and record its telemetry. Only this module imports carla.

What each rolled hazard does in the simulator:

- wet_road lowers the car's tire friction.
- low_visibility, the dark at night and the sun's glare shorten how far ahead the driver notices other road users.
- a pedestrian event puts a walker at the roadside at its start time and walks it across the lane, or, when
  the event sets a motion, stands it there or walks it beside the lane, at once or once the car comes near.
- a parked vehicle stands at the roadside for the whole run.
- traffic cars start where they were rolled, and Traffic Manager drives each one along its rolled itinerary.
- a red-light runner is a traffic car born upstream of a junction lane, while its light is red, that ignores
  the lights until it has left the junction.

With signals in the forecast, the lights are reset before the run and the car stops at red.

The driver sees a walker or a vehicle only along a clear ray, cast in the simulator, from its eye to it, so
buildings, parked vehicles and other solid scenery hide what is behind them.

The weather is also set to match, but that changes only what a camera would see.

A recorded drive also writes one image per tick from a camera on the car's hood.
"""

from __future__ import annotations

import datetime
import hashlib
import math
import queue
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ...core.models.world_hazard_library import LOW_VISIBILITY, WET_ROAD
from ...core.models.world_road_graph import WorldRoadGraph
from ...core.utilities.config import CONFIG
from ...core.utilities.sun import facing_factor
from ..world.models.world_hazard_spawns import EventSpawn, SunGlare
from .controller import (
    RouteFollower, SpeedControl, allowed_speed, anticipated, box_gap, lookahead_m, nearest_conflict, road_grip,
    sight_speed, steer_toward, walker_gap, walker_too_close,
)
from .hood_video import clear_frames, frame_path
from .map_export import export_graph, export_signals
from .models.driving_scenario import DrivingScenario
from .models.driving_scenario_telemetry import (
    NO_GAP_M, ConflictKind, DrivingScenarioTelemetry, Outcome, TelemetryEventKind,
)
from .models.road_user_track import RoadUserTrack
from .road_users import (
    RayHit, SightRay, WalkerPath, car_triggers, parked_footprint, sight_blocked, walker_path, worth_sighting,
)
from .traffic import RedLightStop, seconds_to_line, stop_lines, vehicle_ahead, vehicle_crossing
from .traffic_actors import TrafficActors, TrafficLights

SERVER = CONFIG.carla
SETTINGS = CONFIG.driver.runner
SUN_GLARE = "sun_glare"


def wait_for_server(host: str = SERVER.host, port: int = SERVER.port,
                    timeout_s: float = SERVER.wait_timeout_s) -> str:
    """Block until a CARLA server answers.

    Returns:
        The server's version.

    Raises:
        RuntimeError: If no server answers within `timeout_s`.
    """
    import carla

    deadline = time.monotonic() + timeout_s
    error = None
    while time.monotonic() < deadline:
        try:
            client = carla.Client(host, port)
            client.set_timeout(SERVER.wait_probe_timeout_s)
            return client.get_server_version()
        except RuntimeError as failure:
            error = failure
            time.sleep(SERVER.wait_retry_s)
    raise RuntimeError(f"no CARLA server at {host}:{port} after {timeout_s:g} s: {error}")


def run_scenario(scenario: DrivingScenario, *, host: str = SERVER.host, port: int = SERVER.port,
                 timeout_s: float = SERVER.drive_timeout_s, record: Path | None = None,
                 traffic_manager_port: int = SERVER.traffic_manager_port,
                 log: Callable[[str], None] = print) -> DrivingScenarioTelemetry:
    """Drive a scenario on a running CARLA server.

    The server's settings and weather are restored, and every actor the run
    spawned is removed, whether or not the run succeeds. A run with traffic
    first reloads the map, so that it repeats exactly.

    Args:
        scenario: The run to drive.
        host: Where the server is.
        port: The server's port.
        timeout_s: The client's timeout for one call to the server.
        record: A folder for the hood camera to write one frame per tick of
            the drive into, or None to record nothing. Needs a server that
            renders; frames left in the folder by an earlier recording are removed.
        traffic_manager_port: The port Traffic Manager listens on, on this machine.
            Two drives at once on one machine need different ports.
        log: Receives one line of progress at a time.

    Returns:
        The telemetry of the run.

    Raises:
        RuntimeError: If the client or server is the wrong CARLA version, the
            server's map is not the scenario's map, or the car cannot be placed.
    """
    import carla

    client = carla.Client(host, port)
    client.set_timeout(timeout_s)
    versions = {"client": client.get_client_version(), "server": client.get_server_version()}
    if set(versions.values()) != {SERVER.version}:
        raise RuntimeError(f"the client and the server must both be CARLA {SERVER.version}, got {versions}")
    world = _world_with_map(client, scenario.graph, log)
    if _has_traffic(scenario) and SETTINGS.traffic.reload_world:
        # A fresh world makes the run repeat exactly.
        world = client.reload_world()
    provenance = {"carla_client": versions["client"], "carla_server": versions["server"], "host": host}
    if record is not None:
        provenance["hood_camera"] = record.name

    run = _ScenarioRun(carla, client, world, scenario, provenance, log, record, traffic_manager_port)
    try:
        run.set_up()
        run.drive()
    finally:
        run.clean_up()
    if run.camera is not None:
        log(f"{run.camera.count} hood camera frames in {record}")
    return run.telemetry


def export_map(map_name: str, *, host: str = SERVER.host, port: int = SERVER.port,
               timeout_s: float = SERVER.load_timeout_s,
               log: Callable[[str], None] = print) -> tuple[WorldRoadGraph, tuple[str, ...]]:
    """Load a map on a running CARLA server and read its road graph.

    Args:
        map_name: The map as CARLA names it, such as "Town05_Opt".
        log: Receives one line for each successor the export leaves out.

    Returns:
        The graph, with no forecast, and the junction lanes its traffic lights control.

    Raises:
        RuntimeError: If the client or server is the wrong CARLA version.
        RoadGraphError: If the map cannot be read as a road graph.
    """
    import carla

    client = carla.Client(host, port)
    client.set_timeout(timeout_s)
    versions = {"client": client.get_client_version(), "server": client.get_server_version()}
    if set(versions.values()) != {SERVER.version}:
        raise RuntimeError(f"the client and the server must both be CARLA {SERVER.version}, got {versions}")
    world = client.load_world(map_name)
    world.wait_for_tick()
    limit_kmh = CONFIG.driver.map_export.speed_limit_kmh
    provenance = (f"read from a CARLA {SERVER.version} server by pyotter on {datetime.date.today().isoformat()}; "
                  f"every segment has pyotter's limit of {limit_kmh:g} km/h, and the map's speed signs are not used")
    graph = export_graph(world, provenance, log)
    return graph, export_signals(world, graph)


def _has_traffic(scenario: DrivingScenario) -> bool:
    """Whether the run has traffic cars, from its start or born as red-light runners."""
    spawns = scenario.spawns
    return bool(spawns.traffic) or any(event.vehicle is not None for event in spawns.events)


def _world_with_map(client, graph: WorldRoadGraph, log: Callable[[str], None]):
    """The server's world, on the graph's map. Loads the map if another is up."""
    world = client.get_world()
    if world.get_map().name.split("/")[-1] != graph.map_name:
        log(f"loading {graph.map_name}")
        world = client.load_world(graph.map_name)
    opendrive = ET.canonicalize(world.get_map().to_opendrive(), strip_text=True)
    if hashlib.sha256(opendrive.encode()).hexdigest() != graph.map_hash:
        raise RuntimeError("the server's map is not the map this scenario's road graph was made from")
    return world


@dataclass
class _CarState:
    x: float
    y: float
    z: float
    yaw_deg: float
    speed_mps: float


@dataclass
class _Walker:
    actor: object
    control: object
    moving_control: object
    path: WalkerPath
    trigger_m: float | None
    start_s: float
    end_s: float
    detail: dict
    track: RoadUserTrack
    half_height_m: float
    give_up_s: float = math.inf
    seen: bool = False

    @property
    def waiting(self) -> bool:
        return self.trigger_m is not None


class _Walkers:
    """The pedestrians of a run.

    A rolled event becomes a walker crossing the lane at its start time. An
    event with a motion may instead stand, or walk beside the lane, and may
    wait at the roadside until the car, driving its route through the walker's
    lane, comes within its trigger distance, or until its give-up time.
    """

    def __init__(self, carla, world, graph: WorldRoadGraph, events: tuple[EventSpawn, ...],
                 telemetry: DrivingScenarioTelemetry, route_segments: set[str]):
        self.carla = carla
        self.world = world
        self.graph = graph
        self.telemetry = telemetry
        self.route_segments = route_segments
        self.pending = list(events)
        self.walking: list[_Walker] = []
        self.attempts = 0
        blueprints = world.get_blueprint_library().filter("walker.pedestrian.*")
        self.blueprints = sorted(blueprints, key=lambda blueprint: blueprint.id)

    def update(self, now_s: float, car: _CarState) -> None:
        """Start the events that are due, set off the walkers the car has reached, and remove those that are done."""
        while self.pending and self.pending[0].start_s <= now_s:
            self._start(self.pending.pop(0), now_s)
        for walker in list(self.walking):
            if walker.waiting:
                self._trigger_if_reached(walker, now_s, car)
            if now_s >= walker.end_s:
                walker.actor.destroy()
                self.walking.remove(walker)
                self.telemetry.add_event(now_s, TelemetryEventKind.HAZARD_ENDED, **walker.detail)
            else:
                walker.actor.apply_control(walker.control)
                # A walker spawned on this tick reports the origin until the simulation ticks.
                if now_s > walker.start_s:
                    self._record(walker, now_s)

    def _trigger_if_reached(self, walker: _Walker, now_s: float, car: _CarState) -> None:
        location = walker.actor.get_location()
        on_route = walker.detail["segment_id"] in self.route_segments
        reached = on_route and car_triggers(walker.trigger_m, location.x, location.y, car.x, car.y, car.yaw_deg)
        gave_up = not reached and now_s >= walker.give_up_s
        if not reached and not gave_up:
            return
        distance_m = math.hypot(location.x - car.x, location.y - car.y)
        extra = {"gave_up": True} if gave_up else {}
        self.telemetry.add_event(now_s, TelemetryEventKind.HAZARD_TRIGGERED, distance_m=round(distance_m, 2),
                                 **extra, **walker.detail)
        walker.trigger_m = None
        walker.control = walker.moving_control
        walker.end_s = now_s + walker.path.duration_s

    def _start(self, event: EventSpawn, now_s: float) -> None:
        """Place a walker to the right of the lane, and set it moving or waiting for the car."""
        carla = self.carla
        segment = self.graph.get_segment(event.position.segment_id)
        path = walker_path(segment, event.position.offset_m, event.motion)
        location = carla.Location(path.x, path.y, path.z + SETTINGS.walker.spawn_lift_m)
        place = carla.Transform(location, carla.Rotation(yaw=path.yaw_deg))
        blueprint = self.blueprints[self.attempts % len(self.blueprints)]
        self.attempts += 1
        actor = self.world.try_spawn_actor(blueprint, place)
        detail = {
            "hazard_id": event.hazard_id,
            "segment_id": segment.id,
            "offset_m": round(event.position.offset_m, 2),
        }
        if event.motion is not None:
            detail["behavior"] = event.motion.behavior.value
        if actor is None:
            self.telemetry.add_event(now_s, TelemetryEventKind.HAZARD_BLOCKED, **detail)
            return
        self.telemetry.add_event(now_s, TelemetryEventKind.HAZARD_STARTED, **detail)
        direction = carla.Vector3D(path.direction_x, path.direction_y, 0.0)
        moving = carla.WalkerControl(direction=direction, speed=path.speed_mps)
        trigger_m = event.motion.trigger_m if event.motion is not None else None
        control = moving
        end_s = now_s + path.duration_s
        give_up_s = math.inf
        if trigger_m is not None:
            control = carla.WalkerControl(direction=direction, speed=0.0)
            end_s = math.inf
            if event.motion.give_up_s is not None:
                give_up_s = now_s + event.motion.give_up_s
        track = RoadUserTrack(kind=event.hazard_id, detail=dict(detail))
        self.telemetry.road_users.append(track)
        walker = _Walker(actor, control, moving, path, trigger_m, now_s, end_s, detail, track,
                         actor.bounding_box.extent.z, give_up_s)
        self.walking.append(walker)

    @staticmethod
    def _record(walker: _Walker, now_s: float) -> None:
        """Add where the walker is now to its track, with z on the ground under it."""
        transform = walker.actor.get_transform()
        location = transform.location
        walker.track.add_sample(now_s, location.x, location.y, location.z - walker.half_height_m,
                                transform.rotation.yaw)

    def circles(self) -> list[tuple[float, float, float]]:
        """Each walker now, as (x, y, radius)."""
        circles = []
        for walker in self.walking:
            location = walker.actor.get_location()
            circles.append((location.x, location.y, SETTINGS.walker.radius_m))
        return circles

    def motions(self) -> list[tuple[float, float, float, float, float]]:
        """Each walker now, as (x, y, radius, vx, vy). A walker keeps to its control: still, or straight at one speed."""
        return [self._motion(walker, walker.actor.get_location()) for walker in self.walking]

    @staticmethod
    def _motion(walker: _Walker, location) -> tuple[float, float, float, float, float]:
        direction, speed = walker.control.direction, walker.control.speed
        return location.x, location.y, SETTINGS.walker.radius_m, direction.x * speed, direction.y * speed

    def visible(self, car: _CarState, reach_m: float, now_s: float,
                blocked: Callable[[float, float, float], bool]) -> list[tuple[float, float, float, float, float]]:
        """The walkers the driver sees, as `motions` gives them.

        The driver looks for each walker within `reach_m` that is not far behind
        the car, and sees it unless `blocked` says something stands between the
        driver's eye and the walker's center. Each tick a walker comes into sight
        after being out of it is logged with its distance. A walker spawned on
        this tick is not yet in place, and is not seen.
        """
        seen = []
        for walker in self.walking:
            if now_s <= walker.start_s:
                continue
            location = walker.actor.get_location()
            in_view = worth_sighting((car.x, car.y, car.yaw_deg), (location.x, location.y), reach_m)
            if not in_view or blocked(location.x, location.y, location.z):
                walker.seen = False
                continue
            seen.append(self._motion(walker, location))
            if not walker.seen:
                walker.seen = True
                distance_m = math.hypot(location.x - car.x, location.y - car.y)
                self.telemetry.add_event(now_s, TelemetryEventKind.HAZARD_SEEN, distance_m=round(distance_m, 2),
                                         **walker.detail)
        return seen

    def actor_ids(self) -> list[int]:
        return [walker.actor.id for walker in self.walking]


class _HoodCamera:
    """A camera on the car's hood that writes the image of each frame it is asked for."""

    def __init__(self, carla, world, ego, folder: Path):
        settings = SETTINGS.camera
        clear_frames(folder)
        blueprint = world.get_blueprint_library().find(settings.blueprint)
        blueprint.set_attribute("image_size_x", str(settings.width_px))
        blueprint.set_attribute("image_size_y", str(settings.height_px))
        blueprint.set_attribute("fov", str(settings.fov_deg))
        location = carla.Location(x=settings.x_m, y=settings.y_m, z=settings.z_m)
        rotation = carla.Rotation(pitch=settings.pitch_deg, yaw=settings.yaw_deg, roll=settings.roll_deg)
        self.actor = world.spawn_actor(blueprint, carla.Transform(location, rotation), attach_to=ego)
        self.folder = folder
        self.count = 0
        self.images = queue.Queue()
        self.actor.listen(self.images.put)

    def capture(self, frame: int) -> None:
        """Write the image of a simulation frame as the next file, dropping older images still queued.

        Raises:
            RuntimeError: If the image does not arrive or the camera skipped the frame.
        """
        wait_s = SETTINGS.camera.frame_wait_s
        while True:
            try:
                image = self.images.get(timeout=wait_s)
            except queue.Empty:
                raise RuntimeError(f"no camera image of frame {frame} within {wait_s:g} s") from None
            if image.frame == frame:
                break
            if image.frame > frame:
                raise RuntimeError(f"the camera skipped frame {frame}")
        image.save_to_disk(str(frame_path(self.folder, self.count)))
        self.count += 1


class _ScenarioRun:
    """One scenario on one server: set up, drive, clean up."""

    def __init__(self, carla, client, world, scenario: DrivingScenario, provenance: dict[str, str],
                 log: Callable[[str], None], record: Path | None = None,
                 traffic_manager_port: int = SERVER.traffic_manager_port):
        self.carla = carla
        self.record = record
        self.traffic_manager_port = traffic_manager_port
        self.camera: _HoodCamera | None = None
        self.client = client
        self.world = world
        self.scenario = scenario
        self.log = log
        self.original_settings = world.get_settings()
        self.original_weather = world.get_weather()
        self.actors = []
        self.collisions = queue.Queue()
        self.last_contact_s: dict[int, float] = {}

        spawns = scenario.spawns
        self.wet = spawns.condition_severity(WET_ROAD)
        self.fog = spawns.condition_severity(LOW_VISIBILITY)
        self.grip = road_grip(self.wet)
        self.telemetry = DrivingScenarioTelemetry(
            scenario_name=scenario.name,
            graph_id=scenario.graph.graph_id,
            map_name=scenario.graph.map_name,
            seed=spawns.seed,
            route_mode=scenario.route.mode.value,
            route_risk_scale=scenario.route.risk_scale,
            driver=scenario.driver,
            delta_s=scenario.delta_s,
            conditions={
                WET_ROAD: self.wet,
                LOW_VISIBILITY: self.fog,
                SUN_GLARE: spawns.sun.strength if spawns.sun else 0.0,
            },
            provenance=provenance,
            scenario_fingerprint=scenario.fingerprint,
            scenario_inputs=dict(scenario.inputs),
        )
        self.follower = RouteFollower(scenario.graph, scenario.route)
        self.speed_control = SpeedControl(scenario.driver, self.grip)
        route_segments = set(scenario.route.segment_ids)
        people = tuple(event for event in spawns.events if event.vehicle is None)
        self.walkers = _Walkers(carla, world, scenario.graph, people, self.telemetry, route_segments)
        self.parked = [(vehicle, parked_footprint(scenario.graph.get_segment(vehicle.position.segment_id), vehicle))
                       for vehicle in spawns.parked]
        self.lights: TrafficLights | None = None
        self.traffic: TrafficActors | None = None
        self.stops = [RedLightStop(line) for line in stop_lines(scenario.graph, scenario.route, self.follower)]

    def set_up(self) -> None:
        """Fix the tick, set the weather, reset the lights, and place the car, the parked vehicles and the traffic.

        Before anything is placed, the lights run in the empty world until
        each junction's has run for the lead the roll gave it. Traffic Manager
        is set up before that, because seeding it restarts every light's cycle.
        """
        settings = self.world.get_settings()
        settings.synchronous_mode = True
        settings.fixed_delta_seconds = self.scenario.delta_s
        self.world.apply_settings(settings)
        self.world.set_weather(_weather(self.world.get_weather(), self.wet, self.fog, self.scenario.spawns.sun))
        spawns = self.scenario.spawns
        if self.scenario.graph.signals:
            self.lights = TrafficLights(self.carla, self.world, self.scenario.graph)
            self.lights.reset()
        if _has_traffic(self.scenario):
            self.traffic = TrafficActors(self.carla, self.client, self.world, self.scenario.graph, spawns,
                                         self.telemetry, self.lights, self.log, self.traffic_manager_port)
        if self.lights is not None and spawns.signal_leads:
            # Traffic Manager's restart of the lights lands on the next tick, so it gets one of its own.
            self.world.tick()
            self.lights.run_leads(self.world, self.scenario.graph, spawns.signal_leads, self.scenario.delta_s)
        self._spawn_car()
        self._spawn_parked()
        if self.traffic is not None:
            self.traffic.spawn_all()
        self._attach_collision_sensor()
        self._apply_wet_road()
        if self.record is not None:
            self.camera = _HoodCamera(self.carla, self.world, self.ego, self.record)
            self.actors.append(self.camera.actor)
        extent = self.ego.bounding_box.extent
        self.half_length = extent.x
        self.half_width = extent.y
        self.wheelbase_m = SETTINGS.wheelbase_per_half_length * self.half_length
        self.vehicle_path_m = self.half_width + SETTINGS.traffic.path_margin_m

    def _spawn_car(self) -> None:
        blueprint = self.world.get_blueprint_library().find(self.scenario.driver.vehicle_blueprint)
        blueprint.set_attribute("role_name", "hero")
        self.ego = self.world.try_spawn_actor(blueprint, self._start_transform())
        if self.ego is None:
            raise RuntimeError("the route's starting point is occupied")
        self.actors.append(self.ego)

    def _spawn_parked(self) -> None:
        """Place each parked vehicle with its hand brake on. It lands during the settling ticks.

        Raises:
            RuntimeError: If a parked vehicle's place is occupied.
        """
        library = self.world.get_blueprint_library()
        for vehicle, footprint in self.parked:
            location = self.carla.Location(footprint.x, footprint.y, footprint.z + SETTINGS.spawn_lift_m)
            place = self.carla.Transform(location, self.carla.Rotation(yaw=footprint.yaw_deg))
            actor = self.world.try_spawn_actor(library.find(vehicle.blueprint), place)
            if actor is None:
                raise RuntimeError(f"the place of the parked {vehicle.blueprint} on {vehicle.position.segment_id} "
                                   "is occupied")
            self.actors.append(actor)
            actor.apply_control(self.carla.VehicleControl(hand_brake=True, brake=1.0))
            extent = actor.bounding_box.extent
            self.log(f"parked {vehicle.blueprint} at ({footprint.x:.2f}, {footprint.y:.2f}), half size "
                     f"{extent.x:.2f} by {extent.y:.2f} m, hiding as {footprint.half_length_m:.2f} by "
                     f"{footprint.half_width_m:.2f} m")

    def _start_transform(self):
        """The CARLA transform of the route's first point, on its own lane, lifted clear of the road."""
        carla_map = self.world.get_map()
        step = self.scenario.route.steps[0]
        segment = self.scenario.graph.get_segment(step.segment_id)
        s = segment.s_at(step.start_offset_m)
        waypoint = carla_map.get_waypoint_xodr(segment.road_id, segment.lane_id, s)
        if waypoint is None:
            # An s at the very end of a lane can round just past the road; move a millimeter inward.
            middle = segment.s_at(segment.length_m / 2.0)
            inward = s + math.copysign(0.001, middle - s)
            waypoint = carla_map.get_waypoint_xodr(segment.road_id, segment.lane_id, inward)
        if waypoint is None:
            raise RuntimeError(f"cannot find the route's start on {segment.id} in the server's map")
        location = waypoint.transform.location
        lifted = self.carla.Location(location.x, location.y, location.z + SETTINGS.spawn_lift_m)
        return self.carla.Transform(lifted, waypoint.transform.rotation)

    def _attach_collision_sensor(self) -> None:
        blueprint = self.world.get_blueprint_library().find("sensor.other.collision")
        sensor = self.world.spawn_actor(blueprint, self.carla.Transform(), attach_to=self.ego)
        self.actors.append(sensor)

        def record(event) -> None:
            other = event.other_actor
            self.collisions.put((event.timestamp, other.id, other.type_id, event.normal_impulse.length()))

        sensor.listen(record)

    def _apply_wet_road(self) -> None:
        physics = self.ego.get_physics_control()
        wheels = physics.wheels
        self.max_steer_deg = wheels[0].max_steer_angle
        for wheel in wheels:
            wheel.tire_friction *= self.grip
        physics.wheels = wheels
        self.ego.apply_physics_control(physics)

    def drive(self) -> None:
        """Tick the simulation until the car arrives or the scenario's time runs out."""
        carla = self.carla
        # The car is placed just above the road; hold it still until it has landed before the clock starts.
        for _ in range(SETTINGS.settle_ticks):
            self.ego.apply_control(carla.VehicleControl(brake=1.0))
            self.world.tick()
        self.start_s = self._server_time_s()
        if self.traffic is not None:
            self.traffic.start()
        self._capture(self.world.get_snapshot().frame)
        self.progress_m = 0.0
        self.last_speed_mps = 0.0
        self.next_report_s = 0.0
        self.deceleration_mps2 = self.scenario.driver.planned_deceleration(self.wet)
        # A wet road lowers the speed in a bend in the proportion it lowers the planned braking.
        grip_share = self.deceleration_mps2 / self.scenario.driver.comfortable_deceleration_mps2
        self.follower.slow_ahead(self.deceleration_mps2 * SETTINGS.traffic.braking_share,
                                 CONFIG.bends.lateral_mps2 * grip_share)
        route = self.scenario.route
        self.log(f"driving {self.follower.length_m:.0f} m, {route.mode} route, seed {self.scenario.spawns.seed}, "
                 f"wet road {self.wet:.2f}, low visibility {self.fog:.2f}, {len(self.walkers.pending)} events rolled, "
                 f"{len(self.scenario.spawns.traffic)} traffic cars")

        while True:
            now_s = self._server_time_s() - self.start_s
            throttle, brake, steer, remaining_m = self._step(now_s)
            if remaining_m <= CONFIG.driver.controller.arrival_m:
                self.telemetry.outcome = Outcome.ARRIVED
                self.telemetry.add_event(now_s, TelemetryEventKind.ARRIVED)
                break
            if now_s >= self.scenario.duration_s:
                self.telemetry.outcome = Outcome.TIMED_OUT
                break
            self.ego.apply_control(carla.VehicleControl(throttle=throttle, steer=steer, brake=brake))
            self._capture(self.world.tick())
        collisions = len(self.telemetry.events_of(TelemetryEventKind.COLLISION))
        self.log(f"{self.telemetry.outcome} after {self.telemetry.duration_s:.1f} s and "
                 f"{self.telemetry.distance_m:.0f} m, {collisions} collisions")

    def _capture(self, frame: int) -> None:
        """Record the hood camera's image of a frame, if the drive is recorded."""
        if self.camera is not None:
            self.camera.capture(frame)

    def _server_time_s(self) -> float:
        return self.world.get_snapshot().timestamp.elapsed_seconds

    def _step(self, now_s: float) -> tuple[float, float, float, float]:
        """Observe the world, decide the controls, and record one sample.

        Returns:
            Throttle, brake, steer, and the meters left to the destination.
        """
        driver = self.scenario.driver
        sun = self.scenario.spawns.sun
        car = self._car_state()
        self.walkers.update(now_s, car)
        self.progress_m = self.follower.locate(car.x, car.y, self.progress_m)
        planned_mps, limit_mps, _ = self.follower.plan_at(self.progress_m)
        target_mps = self.follower.speed_at(self.progress_m)
        remaining_m = self.follower.length_m - self.progress_m

        others = self.walkers.circles()
        gap_m = NO_GAP_M
        for other in others:
            gap_m = min(gap_m, box_gap(car.x, car.y, car.yaw_deg, self.half_length, self.half_width, *other))
        glare = sun.strength * facing_factor(car.yaw_deg, sun.azimuth_deg) if sun else 0.0
        night = sun.night_loss if sun else 0.0
        reach_m = driver.detection_range(min(1.0, self.fog + (1.0 - self.fog) * night + glare))
        # The recorded gap ahead is the road user in the path now, whether or not the driver sees it.
        ahead_m = self.follower.gap_ahead(self.progress_m, others, reach_m)
        vehicle_gap_m, obstacle_m, crossing = self._vehicles_ahead(now_s, car, reach_m)
        if vehicle_gap_m is not None:
            ahead_m = vehicle_gap_m if ahead_m is None else min(ahead_m, vehicle_gap_m)
        # Drive no faster than the car can stop for a road user that appears at the edge of its sight.
        if driver.drive_within_sight:
            target_mps = min(target_mps, sight_speed(reach_m, self.half_length, driver.safety.min_gap_m,
                                                     self.deceleration_mps2))

        # The driving uses only the pedestrians the driver sees: where they are now, and where they
        # will walk over the next few seconds.
        seen = self.walkers.visible(car, reach_m, now_s, lambda x, y, z: self._sight_blocked(car, x, y, z))
        coming = anticipated(seen, driver.anticipation_s, SETTINGS.anticipation_step_s)
        nearest_m = self.follower.gap_ahead(self.progress_m, coming, reach_m)

        # Stop short of a road user in the path or about to enter it.
        room_m = None
        blocked_m = None
        if nearest_m is not None:
            blocked_m = nearest_m - self.half_length - driver.safety.min_gap_m - SETTINGS.stop_margin_m
            room_m = blocked_m
        # A vehicle ahead counts where it would stop if it braked now, and one about to cross where
        # it crosses. Traffic, red lights and the destination are planned for with gentler braking
        # than a pedestrian.
        traffic_m = None
        if obstacle_m is not None:
            traffic_m = obstacle_m - self.half_length - driver.safety.min_gap_m - SETTINGS.stop_margin_m
        red_entry = False
        for stop in self.stops:
            state = self.lights.state(stop.line.segment_id)
            stand_m, entered = stop.observe(state, self.progress_m, car.speed_mps, self.half_length,
                                            self.deceleration_mps2)
            red_entry = red_entry or entered
            if stand_m is not None:
                traffic_m = stand_m if traffic_m is None else min(traffic_m, stand_m)
        if red_entry:
            self.log(f"{now_s:7.2f} s  entered a junction on red")
        if traffic_m is not None:
            blocked_m = traffic_m if blocked_m is None else min(blocked_m, traffic_m)
        # A walker at, or about to come within, the minimum gap of the car's body from any side:
        # stop as hard as the car can, and drive on once it has moved away.
        too_close = walker_too_close((car.x, car.y, car.yaw_deg), self.half_length, self.half_width, seen,
                                     SETTINGS.walker_lookahead_s, driver.safety.min_gap_m)
        if too_close:
            room_m, blocked_m = 0.0, 0.0
        conflict_kind, conflict_room_m = self._conflict(car, seen, nearest_m, too_close, obstacle_m, crossing)
        wanted_mps = allowed_speed(target_mps, room_m, self.deceleration_mps2)
        gentle_m = remaining_m if traffic_m is None else min(traffic_m, remaining_m)
        wanted_mps = allowed_speed(wanted_mps, gentle_m, self.deceleration_mps2 * SETTINGS.traffic.braking_share)
        measured_mps2 = None
        if len(self.telemetry):
            measured_mps2 = (car.speed_mps - self.last_speed_mps) / self.scenario.delta_s
        throttle, brake = self.speed_control.command(car.speed_mps, wanted_mps, self.scenario.delta_s, blocked_m,
                                                     measured_mps2)
        aim = self.follower.point_at(self.progress_m + lookahead_m(car.speed_mps))
        steer = steer_toward(car.x, car.y, car.yaw_deg, aim, self.wheelbase_m, self.max_steer_deg)

        acceleration = 0.0 if measured_mps2 is None else measured_mps2
        self.telemetry.add_sample(
            time_s=now_s,
            x=car.x,
            y=car.y,
            z=car.z,
            yaw_deg=car.yaw_deg,
            speed_mps=car.speed_mps,
            acceleration_mps2=acceleration,
            target_speed_mps=planned_mps,
            speed_limit_mps=limit_mps,
            allowed_speed_mps=wanted_mps,
            throttle=throttle,
            brake=brake,
            steer=steer,
            progress_m=self.progress_m,
            remaining_m=remaining_m,
            gap_m=gap_m,
            gap_ahead_m=NO_GAP_M if ahead_m is None else ahead_m,
            detection_range_m=reach_m,
            collision=1.0 if self._record_collisions() else 0.0,
            red_entry=1.0 if red_entry else 0.0,
            conflict_kind=conflict_kind,
            conflict_room_m=conflict_room_m,
        )
        self.last_speed_mps = car.speed_mps
        if now_s >= self.next_report_s:
            shown_gap = "-" if gap_m == NO_GAP_M else f"{gap_m:.1f}"
            self.log(f"{now_s:7.2f} s  {self.progress_m:6.1f} of {self.follower.length_m:.0f} m  "
                     f"{car.speed_mps * 3.6:5.1f} km/h  gap {shown_gap}")
            self.next_report_s += SETTINGS.report_every_s
        return throttle, brake, steer, remaining_m

    def _conflict(self, car: _CarState, seen: list[tuple[float, float, float, float, float]],
                  nearest_m: float | None, too_close: bool, obstacle_m: float | None,
                  crossing: bool) -> tuple[ConflictKind, float]:
        """The road user the driver sees that the car has the least room to stay clear of.

        Args:
            seen: The walkers the driver sees, as (x, y, radius, vx, vy).
            nearest_m: Meters along the route to the nearest of them in the path or about to enter it.
            too_close: Whether one of them is at arm's length of the car's body.
            obstacle_m: Meters along the route to the nearest point where a seen vehicle would stop or cross.
            crossing: Whether that point is a crossing.

        Returns:
            The kind of road user, and the meters the car's front can still travel before touching it.
        """
        walker_room_m = None if nearest_m is None else nearest_m - self.half_length
        if too_close:
            beside_m = walker_gap((car.x, car.y, car.yaw_deg), self.half_length, self.half_width, seen)
            walker_room_m = beside_m if walker_room_m is None else min(walker_room_m, beside_m)
        vehicle_room_m = None if obstacle_m is None else obstacle_m - self.half_length
        vehicle_kind = ConflictKind.CROSSING_VEHICLE if crossing else ConflictKind.VEHICLE_AHEAD
        return nearest_conflict([(ConflictKind.PEDESTRIAN, walker_room_m), (vehicle_kind, vehicle_room_m)])

    def _vehicles_ahead(self, now_s: float, car: _CarState,
                        reach_m: float) -> tuple[float | None, float | None, bool]:
        """Keep the traffic going, and find the vehicles that matter to the car.

        Only a vehicle in the car's path, or about to cross it, is looked for
        with a sight ray, and only one the driver sees counts for the driving.

        Returns:
            Meters along the route to the nearest vehicle in the path, seen or
            not, and to the nearest point where a seen vehicle would stop or
            cross. Each is None when there is none. Last, whether that point
            is a crossing.
        """
        if self.traffic is None:
            return None, None, False
        driver = self.scenario.driver
        eye = (car.x, car.y, car.yaw_deg)
        arrivals: dict[int, float] = {}
        for stop in self.stops:
            arrival_s = seconds_to_line(stop.line, self.lights.state(stop.line.segment_id), self.progress_m,
                                        car.speed_mps, self.half_length)
            if arrival_s is not None:
                junction_id = self.scenario.graph.get_segment(stop.line.segment_id).junction_id
                arrivals[junction_id] = min(arrival_s, arrivals.get(junction_id, math.inf))
        self.traffic.update(now_s, eye, reach_m, lambda x, y, z: not self._sight_blocked(car, x, y, z, 0.0),
                            arrivals)
        window = self.follower.window(self.progress_m, reach_m)
        braking_mps2 = self.speed_control.braking_limit_mps2()
        gap_m = None
        obstacle_m = None
        crossing = False
        for actor, vehicle, z in self.traffic.near(eye, reach_m, now_s):
            ahead = vehicle_ahead(window, vehicle, self.vehicle_path_m)
            crossing_m = vehicle_crossing(window, vehicle, self.vehicle_path_m, driver.anticipation_s,
                                          SETTINGS.anticipation_step_s)
            if ahead is None and crossing_m is None:
                continue
            if ahead is not None and (gap_m is None or ahead.gap_m < gap_m):
                gap_m = ahead.gap_m
            seen = not self._sight_blocked(car, vehicle.x, vehicle.y, z, vehicle.half_length_m)
            self.traffic.note_seen(actor, seen, now_s, math.hypot(vehicle.x - car.x, vehicle.y - car.y))
            if not seen:
                continue
            stops_m = ahead.stops_m(braking_mps2) if ahead is not None else None
            for distance_m, crosses_path in ((stops_m, False), (crossing_m, True)):
                if distance_m is not None and (obstacle_m is None or distance_m < obstacle_m):
                    obstacle_m = distance_m
                    crossing = crosses_path
        return gap_m, obstacle_m, crossing

    def _sight_blocked(self, car: _CarState, x: float, y: float, z: float,
                       radius_m: float = SETTINGS.walker.radius_m) -> bool:
        """Whether the scene blocks the ray from the driver's eye to a road user's center at (x, y, z).

        Args:
            radius_m: The road user's radius, within which a hit is on its own body.
        """
        carla = self.carla
        eye = carla.Location(car.x, car.y, car.z + SETTINGS.sight.eye_height_m)
        hits = [RayHit(str(point.label), point.location.x, point.location.y, point.location.z)
                for point in self.world.cast_ray(eye, carla.Location(x, y, z))]
        ray = SightRay((car.x, car.y, car.yaw_deg), self.half_length, self.half_width, (x, y), radius_m)
        return sight_blocked(ray, hits)

    def _car_state(self) -> _CarState:
        transform = self.ego.get_transform()
        velocity = self.ego.get_velocity()
        yaw = math.radians(transform.rotation.yaw)
        # Speed along the heading, so that rolling backward reads as negative.
        speed = velocity.x * math.cos(yaw) + velocity.y * math.sin(yaw)
        location = transform.location
        return _CarState(location.x, location.y, location.z, transform.rotation.yaw, speed)

    def _record_collisions(self) -> bool:
        """Empty the sensor's queue into telemetry events. Returns whether there was any contact.

        Contacts with the same actor in quick succession count as one collision.
        """
        any_contact = False
        while not self.collisions.empty():
            stamp, other_id, other_type, impulse = self.collisions.get()
            any_contact = True
            when_s = stamp - self.start_s
            if stamp - self.last_contact_s.get(other_id, -math.inf) > SETTINGS.contact_gap_s:
                self.telemetry.add_event(when_s, TelemetryEventKind.COLLISION, other=other_type,
                                         impulse=round(impulse, 1))
                self.log(f"{when_s:7.2f} s  collision with {other_type}")
            self.last_contact_s[other_id] = stamp
        return any_contact

    def clean_up(self) -> None:
        """Undo every change to the server, even when one step fails."""
        carla = self.carla
        steps = [actor.stop for actor in self.actors if actor.type_id.startswith("sensor.")]
        ids = self.walkers.actor_ids() + [actor.id for actor in reversed(self.actors)]
        if self.traffic is not None:
            steps.append(self.traffic.release)
            ids = self.traffic.actor_ids() + ids
        if ids:
            steps.append(lambda: self.client.apply_batch_sync([carla.command.DestroyActor(i) for i in ids]))
        steps.append(lambda: self.world.set_weather(self.original_weather))
        steps.append(lambda: self.world.apply_settings(self.original_settings))
        for step in steps:
            try:
                step()
            except Exception as error:
                self.log(f"clean-up step failed: {error!r}")


def _weather(weather, wet: float, fog: float, sun: SunGlare | None):
    """Set a CARLA weather to match the run's conditions."""
    percent = SETTINGS.weather
    values = {
        "wetness": percent.wetness * wet,
        "precipitation_deposits": percent.precipitation_deposits * wet,
        "precipitation": percent.precipitation * fog,
        "fog_density": percent.fog_density * fog,
        "cloudiness": percent.clear_cloudiness + percent.fog_cloudiness * fog,
    }
    if sun is not None:
        values["sun_altitude_angle"] = sun.altitude_deg
        values["sun_azimuth_angle"] = sun.azimuth_deg
    for name, value in values.items():
        if hasattr(weather, name):
            setattr(weather, name, value)
    return weather
