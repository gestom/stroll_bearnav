#!/usr/bin/env python
"""Minimal headless robot simulator for STRoLL BearNav (replication harness).

Differential-drive robot (unicycle) in a 2D room with procedurally textured
vertical walls and pillars. A forward pinhole camera is rendered by ray casting
(one ray per column, 2x supersampled), so image features shift horizontally
with heading and with lateral position exactly as in a real scene with
features at finite distances (which is what the convergence theorem needs).

Topics:
  sub /cmd (geometry_msgs/Twist)    velocity command from mapper/navigator
  sub /sim/reset (geometry_msgs/Pose2D)  teleport robot (x, y, theta)
  pub /odom (nav_msgs/Odometry)     integrated wheel odometry (for distance)
  pub /image (sensor_msgs/Image)    mono8 camera image
  pub /gt_pose (geometry_msgs/Pose2D) ground-truth pose
"""
import math
import threading
import numpy as np
import cv2
import rospy
from geometry_msgs.msg import Twist, Pose2D
from nav_msgs.msg import Odometry
from sensor_msgs.msg import Image

PPM = 50.0        # texture pixels per metre
WALL_H = 2.5      # wall height [m]


def make_texture(width_px, height_px, rng):
    """Multi-scale noise + random blobs/rectangles: plenty of corners."""
    tex = np.zeros((height_px, width_px), np.float32)
    for period, amp in ((160, 1.0), (40, 0.7), (12, 0.4)):
        small = rng.rand(max(2, height_px // period + 2), max(2, width_px // period + 2)).astype(np.float32)
        tex += amp * cv2.resize(small, (width_px, height_px), interpolation=cv2.INTER_CUBIC)
    tex = (tex - tex.min()) / (tex.max() - tex.min() + 1e-6) * 160.0 + 40.0
    tex = tex.astype(np.uint8)
    n = int(width_px * height_px / 900)
    for _ in range(n):
        c = int(rng.randint(0, 256))
        x, y = int(rng.randint(0, width_px)), int(rng.randint(0, height_px))
        s = int(rng.randint(4, 30))
        if rng.rand() < 0.5:
            cv2.rectangle(tex, (x, y), (x + s, y + int(rng.randint(4, 30))), c, -1)
        else:
            cv2.circle(tex, (x, y), s // 2, c, -1)
    return cv2.GaussianBlur(tex, (3, 3), 0.8)


def build_world(seed):
    """Room 16 m x 16 m with pillars inside and outside the taught loop."""
    segs = []

    def box(cx, cy, hx, hy):
        p = [(cx - hx, cy - hy), (cx + hx, cy - hy), (cx + hx, cy + hy), (cx - hx, cy + hy)]
        for i in range(4):
            segs.append((p[i], p[(i + 1) % 4]))

    # outer room walls (inward facing; ray casting does not care)
    box(0.0, 0.0, 8.0, 8.0)
    # pillars
    for (cx, cy, h) in ((0.0, 0.0, 0.8), (-5.5, -5.5, 0.5), (5.5, -5.5, 0.5), (5.5, 5.5, 0.5),
                        (-5.5, 5.5, 0.5), (0.0, -6.2, 0.4), (6.2, 0.0, 0.4), (0.0, 6.2, 0.4),
                        (-6.2, 0.0, 0.4), (-1.0, 1.3, 0.3), (1.2, -1.2, 0.3)):
        box(cx, cy, h, h)
    a = np.array([s[0] for s in segs], np.float64)
    b = np.array([s[1] for s in segs], np.float64)
    lens = np.linalg.norm(b - a, axis=1)
    u0 = np.concatenate([[0.0], np.cumsum(lens)[:-1]])
    rng = np.random.RandomState(seed)
    tex = make_texture(int(math.ceil(lens.sum() * PPM)) + 4, int(WALL_H * PPM), rng)
    return a, b, lens, u0, tex


class Sim(object):
    def __init__(self):
        self.w = rospy.get_param("~width", 640)
        self.h = rospy.get_param("~height", 480)
        hfov = math.radians(rospy.get_param("~hfov_deg", 70.0))
        self.cam_h = rospy.get_param("~cam_height", 0.6)
        self.ss = 2
        self.f = (self.w * self.ss / 2.0) / math.tan(hfov / 2.0)
        # actuator imperfection (unknown to the robot): angular gain error + bias
        self.ang_gain = 1.0 + rospy.get_param("~ang_gain_err", 0.03)
        self.ang_bias = rospy.get_param("~ang_bias", 0.005)
        self.a, self.b, self.lens, self.u0, self.tex = build_world(rospy.get_param("~seed", 7))
        W = self.w * self.ss
        H = self.h * self.ss
        self.col_off = np.arctan((W / 2.0 - 0.5 - np.arange(W)) / self.f)  # left column -> +angle
        self.rows = np.arange(H, dtype=np.float64)[:, None]
        self.cy = H / 2.0 - 0.5
        self.lock = threading.Lock()
        self.x, self.y, self.th = rospy.get_param("~x0", -2.0), rospy.get_param("~y0", -3.5), rospy.get_param("~th0", 0.0)
        self.ox, self.oy, self.oth = 0.0, 0.0, 0.0  # odometry frame
        self.v = 0.0
        self.wz = 0.0
        self.last_cmd = rospy.Time.now()
        self.pub_img = rospy.Publisher("/image", Image, queue_size=1)
        self.pub_odom = rospy.Publisher("/odom", Odometry, queue_size=10)
        self.pub_gt = rospy.Publisher("/gt_pose", Pose2D, queue_size=10)
        rospy.Subscriber("/cmd", Twist, self.cmd_cb, queue_size=10)
        rospy.Subscriber("/sim/reset", Pose2D, self.reset_cb, queue_size=1)

    def cmd_cb(self, msg):
        with self.lock:
            self.v = msg.linear.x
            self.wz = msg.angular.z
            self.last_cmd = rospy.Time.now()

    def reset_cb(self, msg):
        with self.lock:
            self.x, self.y, self.th = msg.x, msg.y, msg.theta
            self.v = self.wz = 0.0
        rospy.loginfo("sim: robot reset to %.2f %.2f %.1f deg", msg.x, msg.y, math.degrees(msg.theta))

    def step(self, dt):
        with self.lock:
            if (rospy.Time.now() - self.last_cmd).to_sec() > 0.5:
                self.v = self.wz = 0.0
            v, wz = self.v, self.wz
            wt = wz * self.ang_gain + (self.ang_bias if abs(v) > 1e-3 else 0.0)
            self.x += v * math.cos(self.th) * dt
            self.y += v * math.sin(self.th) * dt
            self.th += wt * dt
            # wheel odometry: the robot only uses it for travelled distance
            self.ox += v * math.cos(self.oth) * dt
            self.oy += v * math.sin(self.oth) * dt
            self.oth += wz * dt
            return self.x, self.y, self.th, self.ox, self.oy, self.oth, v, wz

    def render(self, x, y, th):
        ang = th + self.col_off
        d = np.stack([np.cos(ang), np.sin(ang)], 1)            # (W,2)
        e = self.b - self.a                                     # (M,2)
        # solve p + t d = a + s e
        den = d[:, 0:1] * e[None, :, 1] - d[:, 1:2] * e[None, :, 0]   # (W,M)
        ax = self.a[None, :, 0] - x
        ay = self.a[None, :, 1] - y
        with np.errstate(divide="ignore", invalid="ignore"):
            t = (ax * e[None, :, 1] - ay * e[None, :, 0]) / den
            s = (ax * d[:, 1:2] - ay * d[:, 0:1]) / den
        ok = (np.abs(den) > 1e-9) & (t > 1e-3) & (s >= 0) & (s <= 1)
        t = np.where(ok, t, np.inf)
        k = np.argmin(t, 1)
        idx = np.arange(len(k))
        tt = t[idx, k]
        ss = s[idx, k]
        u = (self.u0[k] + ss * self.lens[k]) * PPM
        depth = tt * np.cos(self.col_off)                        # perpendicular depth
        z = self.cam_h + (self.cy - self.rows) * depth[None, :] / self.f  # (H,W) height of hit
        vt = ((WALL_H - z) * PPM).astype(np.int64)
        inside = (z >= 0) & (z < WALL_H)
        ut = np.broadcast_to(np.clip(u.astype(np.int64), 0, self.tex.shape[1] - 1)[None, :], z.shape)
        img = np.where(z < 0, 90, 215).astype(np.uint8)
        img[inside] = self.tex[np.clip(vt[inside], 0, self.tex.shape[0] - 1), ut[inside]]
        return cv2.resize(img, (self.w, self.h), interpolation=cv2.INTER_AREA)

    def run(self):
        sim_rate = 50.0
        cam_every = int(rospy.get_param("~cam_every", 5))   # 10 Hz camera
        odom_every = 2                                      # 25 Hz odometry
        r = rospy.Rate(sim_rate)
        i = 0
        while not rospy.is_shutdown():
            x, y, th, ox, oy, oth, v, wz = self.step(1.0 / sim_rate)
            now = rospy.Time.now()
            if i % odom_every == 0:
                o = Odometry()
                o.header.stamp = now
                o.header.frame_id = "odom"
                o.pose.pose.position.x = ox
                o.pose.pose.position.y = oy
                o.pose.pose.orientation.z = math.sin(oth / 2)
                o.pose.pose.orientation.w = math.cos(oth / 2)
                o.twist.twist.linear.x = v
                o.twist.twist.angular.z = wz
                self.pub_odom.publish(o)
                self.pub_gt.publish(Pose2D(x, y, th))
            if i % cam_every == 0:
                img = self.render(x, y, th)
                m = Image()
                m.header.stamp = now
                m.header.frame_id = "camera"
                m.height, m.width = img.shape
                m.encoding = "mono8"
                m.step = img.shape[1]
                m.data = img.tobytes()
                self.pub_img.publish(m)
            i += 1
            r.sleep()


if __name__ == "__main__":
    rospy.init_node("sim_robot")
    sim = Sim()
    if rospy.get_param("~snapshot", ""):
        cv2.imwrite(rospy.get_param("~snapshot"), sim.render(sim.x, sim.y, sim.th))
    else:
        sim.run()
