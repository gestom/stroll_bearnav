#!/usr/bin/env python
"""Drives one phase of the BearNav teach-and-repeat demo and records ground truth.

  demo_driver.py teach  <prefix> <csv>
      Sends a goal to the upstream /mapper action server and plays the human
      operator: publishes /joy (forward acceleration axis 1, steering axis 0)
      so that the robot follows a closed rounded-square loop (4 m straights,
      r = 1.5 m quarter turns), then presses the stop button (button 2).
  demo_driver.py repeat <prefix> <csv> <loops> [pixelTurnGain]
      Sends goals to the upstream /map_preprocessor (loadMap) and /navigator
      action servers (traversals = loops). Optionally overrides the
      navigator's pixelTurnGain through dynamic_reconfigure (0 = open-loop
      replay baseline).
The CSV holds time, ground-truth pose, travelled distance (/distance) and the
navigator's heading correction (diffRot, pixels).
"""
import sys
import math
import time
import threading
import numpy as np
import rospy
import actionlib
from geometry_msgs.msg import Pose2D
from sensor_msgs.msg import Joy
from std_msgs.msg import Float32
from stroll_bearnav.msg import (mapperAction, mapperGoal, loadMapAction, loadMapGoal,
                                navigatorAction, navigatorGoal, NavigationInfo)

STRAIGHT = 4.0
RADIUS = 1.5
MAX_ANG = 1.3333           # mapper ~angularSpeed: curvature = 0.5*MAX_ANG*axis0


def ideal_loop(step=0.02):
    """Rounded square, start (-2,-3.5) heading +x, counter-clockwise."""
    pts = []
    x, y, th = -2.0, -3.5, 0.0
    for _ in range(4):
        n = int(round(STRAIGHT / step))
        for i in range(n):
            pts.append((x, y))
            x += step * math.cos(th)
            y += step * math.sin(th)
        n = int(round(RADIUS * math.pi / 2 / step))
        dth = (math.pi / 2) / n
        for i in range(n):
            pts.append((x, y))
            # exact arc step
            x += RADIUS * (math.sin(th + dth) - math.sin(th))
            y += -RADIUS * (math.cos(th + dth) - math.cos(th))
            th += dth
    pts.append((x, y))
    return np.array(pts)


class Recorder(object):
    def __init__(self, csv):
        self.f = open(csv, "w")
        self.f.write("t,x,y,th,dist,diffRot\n")
        self.lock = threading.Lock()
        self.pose = None
        self.dist = 0.0
        self.diff = 0.0
        self.t0 = time.time()
        rospy.Subscriber("/gt_pose", Pose2D, self.gt_cb, queue_size=50)
        rospy.Subscriber("/distance", Float32, self.d_cb, queue_size=50)
        rospy.Subscriber("/navigationInfo", NavigationInfo, self.i_cb, queue_size=5)

    def d_cb(self, m):
        self.dist = m.data

    def i_cb(self, m):
        self.diff = m.diffRot

    def gt_cb(self, m):
        with self.lock:
            self.pose = (m.x, m.y, m.theta)
            self.f.write("%.3f,%.4f,%.4f,%.5f,%.4f,%.2f\n" % (time.time() - self.t0, m.x, m.y, m.theta,
                                                             self.dist, self.diff))

    def close(self):
        with self.lock:
            self.f.close()


def teach(prefix, csv):
    rec = Recorder(csv)
    joy_pub = rospy.Publisher("/joy", Joy, queue_size=10)
    client = actionlib.SimpleActionClient("/mapper", mapperAction)
    rospy.loginfo("teach: waiting for /mapper")
    client.wait_for_server(rospy.Duration(60))
    while rec.pose is None and not rospy.is_shutdown():
        time.sleep(0.1)
    time.sleep(3.0)   # let feature extraction settle
    client.send_goal(mapperGoal(fileName=prefix))
    path = ideal_loop()
    seglen = np.hypot(*np.diff(path, axis=0).T)
    s_cum = np.concatenate([[0], np.cumsum(seglen)])
    total = s_cum[-1]
    idx = 0
    lookahead = 0.6
    r = rospy.Rate(20)
    t_start = time.time()
    while not rospy.is_shutdown():
        x, y, th = rec.pose
        # monotonic progress along the ideal loop (local window search)
        lo, hi = idx, min(len(path), idx + 200)
        d = np.hypot(path[lo:hi, 0] - x, path[lo:hi, 1] - y)
        idx = lo + int(np.argmin(d))
        prog = s_cum[idx]
        if prog >= total - 0.05 or time.time() - t_start > 200:
            break
        # pure pursuit
        j = int(np.searchsorted(s_cum, min(prog + lookahead, total)))
        j = min(j, len(path) - 1)
        dx, dy = path[j, 0] - x, path[j, 1] - y
        alpha = math.atan2(dy, dx) - th
        alpha = math.atan2(math.sin(alpha), math.cos(alpha))
        kappa = 2.0 * math.sin(alpha) / max(math.hypot(dx, dy), 0.2)
        axis0 = max(-1.0, min(1.0, kappa / (0.5 * MAX_ANG)))
        axis0 = round(axis0, 2)   # a joystick has finite resolution
        joy = Joy()
        joy.header.stamp = rospy.Time.now()
        joy.axes = [axis0, 1.0, 0.0, 0.0, 0.0, 0.0]
        joy.buttons = [0] * 8
        joy_pub.publish(joy)
        r.sleep()
    rospy.loginfo("teach: loop done at progress %.2f / %.2f m, pressing stop", prog, total)
    for _ in range(5):
        joy = Joy()
        joy.axes = [0.0] * 6
        joy.buttons = [0, 0, 1, 0, 0, 0, 0, 0]
        joy_pub.publish(joy)
        time.sleep(0.1)
    client.wait_for_result(rospy.Duration(60))
    rospy.loginfo("teach: mapper result: %s", client.get_result())
    time.sleep(1.0)
    rec.close()
    print("[teach] taught loop length %.2f m, end pose %.3f %.3f %.1f deg" %
          (total, rec.pose[0], rec.pose[1], math.degrees(rec.pose[2])))


def repeat(prefix, csv, loops, gain):
    rec = Recorder(csv)
    lm = actionlib.SimpleActionClient("/map_preprocessor", loadMapAction)
    nav = actionlib.SimpleActionClient("/navigator", navigatorAction)
    lm.wait_for_server(rospy.Duration(60))
    nav.wait_for_server(rospy.Duration(60))
    if gain is not None:
        import dynamic_reconfigure.client
        dc = dynamic_reconfigure.client.Client("/navigator", timeout=30)
        cfg = dc.update_configuration({"pixelTurnGain": gain})
        rospy.loginfo("repeat: navigator pixelTurnGain set to %s", cfg["pixelTurnGain"])
    while rec.pose is None and not rospy.is_shutdown():
        time.sleep(0.1)
    time.sleep(3.0)
    state = {"loaded": False, "n": 0}

    def fb(f):
        state["n"] = f.numberOfMaps
        if f.mapLoaded and f.mapIndex == f.numberOfMaps:
            state["loaded"] = True
    lm.send_goal(loadMapGoal(prefix=prefix), feedback_cb=fb)
    t0 = time.time()
    while not state["loaded"] and time.time() - t0 < 60:
        time.sleep(0.2)
    rospy.loginfo("repeat: %d maps loaded", state["n"])
    nav.send_goal(navigatorGoal(traversals=loops))
    ok = nav.wait_for_result(rospy.Duration(150.0 * loops))
    res = nav.get_result()
    lm.cancel_goal()
    time.sleep(1.0)
    rec.close()
    print("[repeat] navigator finished=%s success=%s maps=%d" % (ok, res.success if res else None, state["n"]))


if __name__ == "__main__":
    rospy.init_node("demo_driver", disable_signals=True)
    mode = sys.argv[1]
    if mode == "teach":
        teach(sys.argv[2], sys.argv[3])
    else:
        g = float(sys.argv[5]) if len(sys.argv) > 5 else None
        repeat(sys.argv[2], sys.argv[3], int(sys.argv[4]), g)
    rospy.signal_shutdown("done")
