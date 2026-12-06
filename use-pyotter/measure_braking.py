"""Measure the car's deceleration at full brake on a running CARLA server.

The car is the driver's configured blueprint. It starts on the longest
straight lane of Town10, speeds up to 50 km/h under pyotter's speed control in
synchronous mode at the scenario tick, and then holds the brake fully down
until it stops. The mean deceleration over the stop is the value for
`driver.model.max_braking_mps2` in pyotter/config.yaml.

The script needs a Python with the CARLA client, such as the toolchain image
on CARC. The server's settings are restored and the car removed afterwards.

    python measure_braking.py
    python measure_braking.py --grip 0.4         # tire friction as on a fully wet road
    python measure_braking.py --segment r12.s0.l1 --speed-kmh 40
"""

from __future__ import annotations

import argparse
import math

from pyotter.core import WorldRoadGraph
from pyotter.core.models.world_road_graph import RoadSegment
from pyotter.core.utilities.config import CONFIG
from pyotter.modules.driver import DriverModel
from pyotter.modules.driver.controller import SpeedControl

KMH_PER_MPS = 3.6
STOPPED_MPS = 0.05
START_OFFSET_M = 1.0
SPAWN_LIFT_M = CONFIG.driver.runner.spawn_lift_m
SETTLE_TICKS = CONFIG.driver.runner.settle_ticks


def longest_straight(graph: WorldRoadGraph) -> RoadSegment:
    """The longest lane outside a junction whose heading turns less than a degree along it."""
    straight = [segment for segment in graph.get_segments() if not segment.in_junction and turn_deg(segment) < 1.0]
    return max(straight, key=lambda segment: (segment.length_m, segment.id))


def turn_deg(segment: RoadSegment) -> float:
    """The most the lane's heading strays from its heading at the start."""
    start = segment.heading_at(0.0)
    largest = 0.0
    for step in range(1, 11):
        heading = segment.heading_at(segment.length_m * step / 10)
        largest = max(largest, abs((heading - start + 180.0) % 360.0 - 180.0))
    return largest


def forward_speed(car) -> float:
    """The car's speed along its heading, in m/s."""
    yaw = math.radians(car.get_transform().rotation.yaw)
    velocity = car.get_velocity()
    return velocity.x * math.cos(yaw) + velocity.y * math.sin(yaw)


def spawn_car(carla, world, segment: RoadSegment, blueprint_id: str, grip: float):
    """Place the car at the start of the lane, facing along it, with its tire friction scaled by grip."""
    waypoint = world.get_map().get_waypoint_xodr(segment.road_id, segment.lane_id, segment.s_at(START_OFFSET_M))
    if waypoint is None:
        raise RuntimeError(f"cannot find {segment.id} in the server's map")
    location = waypoint.transform.location
    place = carla.Transform(carla.Location(location.x, location.y, location.z + SPAWN_LIFT_M),
                            waypoint.transform.rotation)
    car = world.try_spawn_actor(world.get_blueprint_library().find(blueprint_id), place)
    if car is None:
        raise RuntimeError(f"the start of {segment.id} is occupied")
    physics = car.get_physics_control()
    wheels = physics.wheels
    for wheel in wheels:
        wheel.tire_friction *= grip
    physics.wheels = wheels
    car.apply_physics_control(physics)
    return car


def speed_up(carla, world, car, driver: DriverModel, speed_mps: float, tick_s: float, room_m: float) -> float:
    """Drive straight until the car reaches a speed.

    Returns:
        Meters driven.

    Raises:
        RuntimeError: If the lane runs out first.
    """
    control = SpeedControl(driver)
    driven_m = 0.0
    speed = forward_speed(car)
    while speed < speed_mps:
        if driven_m > room_m:
            raise RuntimeError(f"the car reached only {speed * KMH_PER_MPS:.1f} km/h before the lane ran out")
        # Asking for a little more than the speed keeps the controller from creeping up to it.
        throttle, brake = control.command(speed, speed_mps + 1.0, tick_s)
        car.apply_control(carla.VehicleControl(throttle=throttle, brake=brake))
        world.tick()
        speed = forward_speed(car)
        driven_m += max(speed, 0.0) * tick_s
    return driven_m


def full_stop(carla, world, car, tick_s: float) -> tuple[float, float]:
    """Hold the brake fully down until the car stops.

    Returns:
        Seconds and meters the stop took.
    """
    stop_s = 0.0
    stop_m = 0.0
    speed = forward_speed(car)
    while speed > STOPPED_MPS:
        car.apply_control(carla.VehicleControl(throttle=0.0, brake=1.0))
        world.tick()
        before = speed
        speed = forward_speed(car)
        stop_s += tick_s
        stop_m += (before + max(speed, 0.0)) / 2.0 * tick_s
    return stop_s, stop_m


def measure(carla, world, segment: RoadSegment, speed_mps: float, grip: float) -> None:
    """Speed the car up on a lane, stop it at full brake, and print the deceleration."""
    driver = DriverModel()
    tick_s = CONFIG.driver.tick_s
    car = spawn_car(carla, world, segment, driver.vehicle_blueprint, grip)
    try:
        for _ in range(SETTLE_TICKS):
            car.apply_control(carla.VehicleControl(brake=1.0))
            world.tick()
        driven_m = speed_up(carla, world, car, driver, speed_mps, tick_s, segment.length_m - START_OFFSET_M)
        start_mps = forward_speed(car)
        stop_s, stop_m = full_stop(carla, world, car, tick_s)
    finally:
        car.destroy()
    print(f"{driver.vehicle_blueprint} on {segment.id}, grip {grip:g}, tick {tick_s:g} s")
    print(f"  reached {start_mps * KMH_PER_MPS:.1f} km/h after {driven_m:.1f} m")
    print(f"  stopped in {stop_s:.2f} s and {stop_m:.2f} m")
    print(f"  mean deceleration: {start_mps / stop_s:.2f} m/s2 over the time, "
          f"{start_mps ** 2 / (2.0 * stop_m):.2f} m/s2 over the distance")
    print(f"  configured max_braking_mps2: {driver.max_braking_mps2:g}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default=CONFIG.carla.host)
    parser.add_argument("--port", type=int, default=CONFIG.carla.port)
    parser.add_argument("--segment", help="lane to brake on; defaults to the longest straight one")
    parser.add_argument("--speed-kmh", type=float, default=50.0)
    parser.add_argument("--grip", type=float, default=1.0, help="share of the tires' friction kept, from 0 to 1")
    args = parser.parse_args()

    graph = WorldRoadGraph.from_template("town10")
    segment = graph.get_segment(args.segment) if args.segment else longest_straight(graph)

    import carla

    client = carla.Client(args.host, args.port)
    client.set_timeout(CONFIG.carla.drive_timeout_s)
    world = client.get_world()
    if world.get_map().name.split("/")[-1] != graph.map_name:
        world = client.load_world(graph.map_name)
    original = world.get_settings()
    settings = world.get_settings()
    settings.synchronous_mode = True
    settings.fixed_delta_seconds = CONFIG.driver.tick_s
    world.apply_settings(settings)
    try:
        measure(carla, world, segment, args.speed_kmh / KMH_PER_MPS, args.grip)
    finally:
        world.apply_settings(original)


if __name__ == "__main__":
    main()
