---
venue: IROS
year: 2018
repo: gestom__stroll_bearnav
url: https://github.com/gestom/stroll_bearnav
commit: 70cb436
paper: "Navigation without localisation: reliable teach and repeat based on the convergence theorem"
languages: C++ (ROS 1 catkin, OpenCV 3 xfeatures2d)
ros: ROS 1 Kinetic
upstream_docker: none
replication_files: Dockerfile, docker/run_demo.sh, docker/sim_robot.py, docker/demo_driver.py, docker/evaluate.py, docker/teach.launch, docker/repeat.launch
base_image: ros:kinetic-ros-base-xenial
gpu_required: "no"
data: synthetic (ray-cast camera images from a 2D textured room simulator, generated at run time)
demo: real mapper/navigator nodes teach a 25.4 m closed loop in a headless simulator, then repeat 4 traversals from a 1.0 m / 10 deg offset start with a biased actuator; ground-truth distance to the taught path per loop, compared with an open-loop profile-replay baseline (pixelTurnGain=0)
run_command: docker build --progress=plain -t osrr/gestom__stroll_bearnav:demo . && docker run --rm --name osrr_bearnav -e ROS_MASTER_PORT=11442 osrr/gestom__stroll_bearnav:demo
result: success
result_detail: "129 local maps taught; BearNav repeat mean |e| per loop 0.345/0.059/0.024/0.025 m (start 1.000 m, end of loop 4 0.066 m, heading err 1.4 deg) vs baseline 0.844/0.845 m (heading err 24-29 deg); RESULT: PASS"
fixes: none to the upstream code (builds unchanged with catkin_make on Kinetic); refreshed expired ROS apt key; no robot or data released, so a ray-casting camera simulator plus a scripted joystick operator stand in for the robot
image_size: 2.12 GB
build_minutes: 3
work_minutes: 45
date: "2026-12-05"
---

## Summary

STRoLL BearNav is the authors' ROS Kinetic teach-and-repeat system. In the teach run it records a velocity profile against travelled distance, plus AGAST/BRIEF feature maps every 0.2 m. In the repeat run it replays the profile and corrects only the heading, using the mode of a histogram of horizontal feature displacements. The repository has no robot driver, no rosbags and no maps, so the replication supplies a minimal headless robot (`docker/sim_robot.py`):
- a unicycle robot;
- a 640x480 pinhole camera, ray-cast in a 16x16 m room with procedurally textured walls and 11 pillars;
- `/cmd` in; `/odom`, `/image` and `/gt_pose` out.

The upstream nodes run unchanged: odometry_monitor, feature_extraction, mapper, map_preprocessor and navigator, all driven through their action servers.

The demo reproduces the paper's closed-path convergence experiment:
1. **Teach:** a scripted operator publishes `/joy` to drive a rounded-square loop (25.4 m).
2. **Repeat:** the robot starts 1.0 m to the side and 10 deg off in heading, with an unmodelled actuator error (+3 % angular gain, +0.01 rad/s bias). It runs 4 traversals.
3. **Baseline:** the same start and the same actuator, with `pixelTurnGain=0`, i.e. pure replay of the velocity profile.

BearNav's position error goes from 1.0 m to about 2-3 cm mean within two loops and stays there. The open-loop replay keeps an error of about 0.85 m and drifts in heading. This is the behaviour the convergence theorem predicts.

## Repository

- Single catkin package `stroll_bearnav`: 16 C++ nodes, 4 msgs, 3 actions, 1 service, 4 dynamic_reconfigure cfgs. The README points to the "core branch", but only `master` exists.
- Needs OpenCV 3 with xfeatures2d (BRIEF/SURF). That rules out the system OpenCV on Melodic and Noetic. Kinetic's `ros-kinetic-opencv3` 3.3.1 has it.
- Robot interface: `/odom`, `/image`, `/joy` in; `/cmd` out. Maps are YAML files written by OpenCV FileStorage.
- The repository holds no datasets. The README's supporting material is YouTube videos.

## Steps

1. Read the README, CMakeLists and src/. The teach/repeat flow is: `/mapper` action plus joystick → `<prefix>_<dist>.yaml` and `<prefix>.yaml`; then `/map_preprocessor` (loadMap) plus `/navigator` (traversals).
2. Dockerfile on `ros:kinetic-ros-base-xenial`. The expired ROS apt key was replaced as in earlier Kinetic replications. Installed cv_bridge, image_transport, opencv3, dynamic_reconfigure, actionlib, rosbag and python-matplotlib. `catkin_make` built all 14 targets on the first try, with no source changes.
3. Wrote the ray-casting simulator, rendering at 2x supersampling plus INTER_AREA resizing, in under 50 ms per frame. Checked a snapshot: walls and pillars carry plenty of corners for AGAST.
4. Wrote the operator and action-client script (`demo_driver.py`):
   - Pure pursuit on the ideal loop through `/joy`. In mapper, curvature = 0.5·angularSpeed·axis0, with angularSpeed set to 1.3333 so axis0=1 gives r=1.5 m. Forward speed is 0.5 m/s.
   - Button 2 stops mapping.
   - For repeat, a loadMap goal is followed by a navigator goal. Optional dynamic_reconfigure sets pixelTurnGain.
5. Wrote `evaluate.py`: signed distance and heading error to the taught ground-truth polyline, split into traversals where the navigator resets `/distance`.
6. The first full run passed. The navigator matched about 120-140 inliers per frame with roughly 15-20 outliers (out of about 450 keypoints).

## Result

```
[teach] taught loop length 25.42 m, end pose -1.970 -3.528 360.3 deg
[demo] teach: 129 local maps + path profile saved in /out/maps
[repeat] navigator finished=True success=True maps=129
[eval] taught path: 25.47 m, 1306 samples, loop closure gap 0.041 m
[eval] REPEAT (BearNav, visual heading correction): 5636 samples
[eval]   loop | start |e| m | mean |e| m | max |e| m | end |e| m | mean |heading err| deg | travelled m
[eval]      1 |       1.000 |      0.345 |     1.029 |     0.134 |                   5.72 |  25.47
[eval]      2 |       0.134 |      0.059 |     0.155 |     0.037 |                   1.48 |  25.47
[eval]      3 |       0.037 |      0.024 |     0.066 |     0.064 |                   1.33 |  25.47
[eval]      4 |       0.064 |      0.025 |     0.068 |     0.066 |                   1.38 |  25.46
[eval] BASELINE (path-profile replay, pixelTurnGain=0): 2844 samples
[eval]      1 |       1.000 |      0.844 |     1.840 |     1.005 |                  29.23 |  25.47
[eval]      2 |       1.009 |      0.845 |     2.130 |     1.092 |                  24.41 |  25.47
[eval] REPEAT: mean |e| first loop 0.345 m -> last loop 0.025 m (start offset 1.000 m)
[eval] BASELINE: mean |e| first loop 0.844 m -> last loop 0.845 m
[eval] CONVERGED: yes
[demo] RESULT: PASS
```
The trajectory plot (`trajectories.png` in OUT) shows the repeat run collapsing onto the taught loop after the first two corners, while the baseline wanders around the room.

## How to reproduce

```
git clone -b osrr-replication https://github.com/OpenSourceRoboticsRepos/gestom__stroll_bearnav.git
cd gestom__stroll_bearnav
docker build --progress=plain -t osrr/gestom__stroll_bearnav:demo .
docker run --rm --name osrr_bearnav -e ROS_MASTER_PORT=11442 -e OUT=/out -v $PWD/out:/out osrr/gestom__stroll_bearnav:demo
```
The run takes about 8 minutes on CPU. Options: `LOOPS` (default 4), `OFFSET_Y` (1.0 m), `OFFSET_YAW` (10 deg), `BASELINE=0|1`, `BASELINE_LOOPS` (2). Outputs are the CSVs, maps, ROS logs and the plot in `$OUT`.

## Limitations / notes

- This is a synthetic environment: a static scene, no lighting or appearance change, ideal ray-cast images. The paper's real-world outdoor/indoor robots and its appearance-change experiments are not reproduced. The demo shows the convergence behaviour of the real code, not its robustness to appearance change.
- The teach run is scripted and its actuator is unbiased. The repeat runs get a different, unknown actuator error, so that open-loop replay drifts.
- Only the core nodes are exercised. supervisor, remapper/autoRemapper (map maintenance), tester* and the GUI launch files are not.
- Possible upstream issue, not triggered here: in `navigator.cpp` `distanceCallback`, the `while (path[currentPathElement+1].distance < d)` loop has no bounds check at the end of the profile. The run completed all traversals regardless.
- CPU only. The GPU is not needed and was not touched.
