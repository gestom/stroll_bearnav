# STRoLL BearNav (IROS 2018, "Navigation without localisation: reliable teach
# and repeat based on the convergence theorem") - headless replication image.
#
# Ubuntu 16.04 + ROS Kinetic (the version the authors used). The package is
# built unchanged with catkin_make against ros-kinetic-opencv3 (which ships
# opencv_contrib xfeatures2d incl. SURF/BRIEF). No GPU needed.
#
# The demo (docker/run_demo.sh) replaces the robot by a tiny 2D ray-casting
# simulator (docker/sim_robot.py): a differential-drive robot with a forward
# camera in a room with procedurally textured walls and pillars. It
#   1. TEACH: drives a closed loop (~23 m) by publishing /joy to the real
#      mapper_node (odometry_monitor + feature_extraction + mapper),
#   2. REPEAT: puts the robot at an offset start (lateral + heading error)
#      and runs map_preprocessor + navigator for several traversals,
#   3. BASELINE: same start, pixelTurnGain=0 (pure path-profile replay),
# and evaluates ground-truth lateral distance to the taught path per loop.
#
# Build:
#   docker build --progress=plain -t osrr/gestom__stroll_bearnav:demo .
# Run (about 8 min, prints "[demo] RESULT: PASS|FAIL"):
#   docker run --rm --name osrr_bearnav -e ROS_MASTER_PORT=11442 \
#       osrr/gestom__stroll_bearnav:demo
# Options (env): LOOPS=4 (repeat traversals), OFFSET_Y=1.0 (m lateral),
#   OFFSET_YAW=10 (deg), BASELINE=1 (also run the open-loop baseline),
#   OUT=/out (mount a volume to keep CSVs/maps/plots).
FROM ros:kinetic-ros-base-xenial

ENV DEBIAN_FRONTEND=noninteractive
SHELL ["/bin/bash", "-c"]

# The ROS apt key shipped in the image has expired; refresh it.
RUN rm -f /etc/apt/sources.list.d/ros*.list \
 && (apt-key del 421C365BD9FF1F717815A3895523BAEEB01FA116 >/dev/null 2>&1 || true) \
 && (apt-get update || true) \
 && apt-get install -y --no-install-recommends curl ca-certificates gnupg \
 && curl -sSL https://raw.githubusercontent.com/ros/rosdistro/master/ros.asc | apt-key add - \
 && echo "deb http://packages.ros.org/ros/ubuntu xenial main" > /etc/apt/sources.list.d/ros1.list \
 && apt-get update \
 && apt-get install -y --no-install-recommends \
      build-essential \
      ros-kinetic-cv-bridge ros-kinetic-image-transport ros-kinetic-opencv3 \
      ros-kinetic-dynamic-reconfigure ros-kinetic-actionlib \
      ros-kinetic-actionlib-msgs ros-kinetic-rosbag ros-kinetic-nav-msgs \
      ros-kinetic-geometry-msgs ros-kinetic-sensor-msgs \
      python-numpy \
 && rm -rf /var/lib/apt/lists/*
RUN apt-get update && apt-get install -y --no-install-recommends python-matplotlib \
 && rm -rf /var/lib/apt/lists/*

# Upstream package, unchanged.
RUN mkdir -p /ws/src
COPY . /ws/src/stroll_bearnav
RUN rm -rf /ws/src/stroll_bearnav/server/build \
 && source /opt/ros/kinetic/setup.bash \
 && cd /ws && catkin_make -j8 2>&1 | tail -n 30 \
 && test -x /ws/devel/lib/stroll_bearnav/navigator_node \
 && test -x /ws/devel/lib/stroll_bearnav/mapper_node

RUN chmod +x /ws/src/stroll_bearnav/docker/*.sh /ws/src/stroll_bearnav/docker/*.py
WORKDIR /ws
CMD ["/ws/src/stroll_bearnav/docker/run_demo.sh"]
