"""Head chassis v2 (additive changes to 14_head_chassis.stl).

1. Two IMX219 mounts: each eye hole is filled with a disc that has a 45-degree
   lens window and two M2 standoffs 18 mm apart, matching the two middle holes
   of the 25 x 24 mm IMX219 board (in line with the lens). Board sits 4 mm
   behind the plate, lens centred on the eye.
2. RDK X5 tray: flat slab for the official metal case (85 x 56 x 17 mm), case
   bottom at z = 12, on four walls, with corner/edge stops and screwdriver
   holes over the four neck screws.
3. Servo towers: a solid tapered buttress under each tower, from a wide foot
   on the floor (3 mm pad) up to the column below the servo frame. The servo
   frame itself is not touched.
4. The two clip tabs on the back edge are joined to the floor; two loose
   1 mm specks are left out.
"""
import sys
from pathlib import Path
import numpy as np
import trimesh
from shapely.geometry import Polygon, box, Point
from shapely.affinity import scale as sscale

SRC, OUT = sys.argv[1], sys.argv[2]
HERE = Path(__file__).resolve().parent      # floor_outline.npy and frame_basis.npy: measured from the original part
U = lambda ms: trimesh.boolean.union(ms, engine="manifold")
D = lambda a, bs: trimesh.boolean.difference([a] + bs, engine="manifold")

m = trimesh.load(SRC)
bodies = sorted(m.split(only_watertight=False), key=lambda b: -abs(b.volume))
main, tabs, specks = bodies[0], bodies[1:3], bodies[3:5]

def xcyl(r, x0, x1, y, z, n=96):
    c = trimesh.creation.cylinder(radius=r, height=x1 - x0, sections=n)
    c.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [0, 1, 0]))
    c.apply_translation([(x0 + x1) / 2, y, z]); return c

def xfrustum(r0, r1, x0, x1, y, z, n=96):
    a = np.linspace(0, 2 * np.pi, n, endpoint=False)
    p0 = np.c_[np.full(n, x0), y + r0 * np.cos(a), z + r0 * np.sin(a)]
    p1 = np.c_[np.full(n, x1), y + r1 * np.cos(a), z + r1 * np.sin(a)]
    return trimesh.convex.convex_hull(np.r_[p0, p1])

def prism(poly, z0, z1):
    p = trimesh.creation.extrude_polygon(poly, z1 - z0); p.apply_translation([0, 0, z0]); return p

def boxm(x0, x1, y0, y1, z0, z1):
    return prism(box(x0, y0, x1, y1), z0, z1)

# ---------------------------------------------------------------- measured
PLATE_IN, PLATE_OUT = 28.7, 32.2          # front plate faces
EYES = [(40.0, 35.5), (-40.0, 35.5)]      # eye centres (y, z), hole r 14.59
FLOOR_TOP = 3.0

add, cut = [], []

# ---------------------------------------------------------------- 1. cameras
STANDOFF = 4.0          # board front face 4 mm behind the plate
HOLE_SPACING = 18.0     # IMX219 middle holes, in line with the lens
for (y0, z0) in EYES:
    add.append(xcyl(14.8, PLATE_IN, PLATE_OUT, y0, z0, 160))                   # fill the eye
    for dy in (-HOLE_SPACING / 2, HOLE_SPACING / 2):
        add.append(xcyl(2.1, PLATE_IN - STANDOFF, PLATE_IN + 0.3, y0 + dy, z0))  # standoff
        cut.append(xcyl(0.85, PLATE_IN - STANDOFF - 1, PLATE_IN + 1.5, y0 + dy, z0, 48))  # M2 pilot
    cut.append(xfrustum(6.3, 10.0, PLATE_IN - 0.1, PLATE_OUT + 0.1, y0, z0))     # lens window 45 deg

# ---------------------------------------------------------------- 2. RDK X5 tray
CASE_X0, CASE_X1, CASE_HY = -35.5, 21.5, 43.0      # pocket (case 56 x 85 + 0.5 clearance each side)
SLAB_Z0, SLAB_Z1 = 10.0, 12.0
slab = box(-37.3, -44.8, 20.4, 44.8)
# round the two back corners
for sy in (1, -1):
    corner = box(-37.3, 44.8 - 7 if sy > 0 else -44.8, -37.3 + 7, 44.8 if sy > 0 else -44.8 + 7)
    keep = Point(-37.3 + 7, sy * (44.8 - 7)).buffer(7, 64)
    slab = slab.difference(corner.difference(keep))
slab3d = prism(slab.buffer(0), SLAB_Z0, SLAB_Z1)                       # outline only, then cut in 3D
slab_cuts = [boxm(-28.5, -18.5, -30, 30, SLAB_Z0 - 1, SLAB_Z1 + 1), boxm(-5.5, 9.5, -30, 30, SLAB_Z0 - 1, SLAB_Z1 + 1)]
for (sx, sy) in [(-15, 26), (-15, -26), (16, 44), (16, -44)]:                             # screwdriver holes
    c = trimesh.creation.cylinder(radius=3.5, height=4, sections=48); c.apply_translation([sx, sy, (SLAB_Z0 + SLAB_Z1) / 2])
    slab_cuts.append(c)
slab3d = D(slab3d, slab_cuts)
print("slab solid:", slab3d.is_volume)
add.append(slab3d)
for (x0, x1) in [(-32.6, -30.2), (-11.6, -9.2), (12.0, 14.4), (17.8, 20.2)]:             # support walls
    add.append(boxm(x0, x1, -36, 36, FLOOR_TOP - 0.3, SLAB_Z0 + 0.3))
LIP_T, LIP_Z1 = 1.6, 17.0
for sy in (1, -1):
    yi, yo = sy * CASE_HY, sy * (CASE_HY + LIP_T)
    y_lo, y_hi = min(yi, yo), max(yi, yo)
    add.append(boxm(CASE_X0 - LIP_T, CASE_X0, min(sy * 33, sy * 44.6), max(sy * 33, sy * 44.6), SLAB_Z1 - 0.1, LIP_Z1))  # back corner, y leg
    add.append(boxm(CASE_X0 - LIP_T, -28.0, y_lo, y_hi, SLAB_Z1 - 0.1, LIP_Z1))                                         # back corner, x leg
    add.append(boxm(-12.0, 0.0, y_lo, y_hi, SLAB_Z1 - 0.1, LIP_Z1))                                                     # side stop
    add.append(boxm(CASE_X1, CASE_X1 + LIP_T, min(sy * 18.5, sy * 21.5), max(sy * 18.5, sy * 21.5), 10.6, LIP_Z1))      # front stop on gusset
add.append(boxm(CASE_X0 - LIP_T, CASE_X0, -5, 5, SLAB_Z1 - 0.1, LIP_Z1))                                                # back centre stop

# ---------------------------------------------------------------- 3. tower buttresses
outline = Polygon(np.load(HERE / "floor_outline.npy")).buffer(-0.8)
tower_box = trimesh.creation.box(extents=[45, 45, 80]); tower_box.apply_translation([-22, 50, 40])
tower = trimesh.boolean.intersection([main, tower_box], engine="manifold")
def section_pts(mesh, z):
    s = mesh.section(plane_origin=[0, 0, z], plane_normal=[0, 0, 1])
    p, T = s.to_2D()
    out = []
    for g in p.polygons_full:
        if g.area < 40:      # skip thin frame bars, keep the column
            continue
        c = np.array(g.exterior.coords); w = (T @ np.c_[c, np.zeros(len(c)), np.ones(len(c))].T).T[:, :3]
        out.append(w)
    return np.vstack(out)
TOP_Z = 36.0
top = np.vstack([section_pts(tower, z) for z in (TOP_Z - 2.0, TOP_Z)])
def pull_in(p, d=0.15):
    # move points 0.15 mm toward their centre so new hulls never share faces/edges with the original mesh
    c = p.mean(0); v = p - c; L = np.linalg.norm(v, axis=1, keepdims=True); L[L == 0] = 1
    return c + v * (1 - d / L)
top = pull_in(top)
# the floor has an 8.5 x 12 mm hole (x -23..-14.5, y 46..58) under each tower; the old tower
# stood half over it. Fill its outer part (y 50.5..58.3) and keep y 46..50.5 open as a cable slot.
SLOT_Y1 = 50.5
fill = box(-23.2, SLOT_Y1, -14.3, 58.3)
for sy in (1, -1):
    f = prism(fill, 0.0, FLOOR_TOP + 0.2)
    if sy < 0:
        f.apply_transform(np.diag([1, -1, 1, 1])); f.fix_normals()
    add.append(f)
outline = Polygon(np.load(HERE / "floor_outline.npy")).union(fill).buffer(0).buffer(-0.8)
foot2d = outline.intersection(box(-31, 45.6, -6, 67))        # wraps round the cable opening
# the remaining opening (x -23..-7, y 46..50.5 plus x -14.3..-7, y 50.5..58) stays a clear chimney 22 mm tall
opening = box(-23.0, 46.0, -7.0, SLOT_Y1).union(box(-14.3, SLOT_Y1, -7.0, 58.0)).buffer(0.6, join_style=2)
chimney = prism(opening, -1.0, 22.0)
if foot2d.geom_type != "Polygon":
    foot2d = max(foot2d.geoms, key=lambda g: g.area)
fp = np.array(foot2d.exterior.coords)
foot = np.vstack([np.c_[fp, np.full(len(fp), z)] for z in (FLOOR_TOP - 0.5, FLOOR_TOP + 3.0)])
buttress = trimesh.convex.convex_hull(np.vstack([top, foot]))

# --- servo keep-out (frame plane basis measured from the +y tower)
FC, FN, FU, FV = np.load(HERE / "frame_basis.npy")              # centre, normal (outward), up, horizontal
def frame_pt(v, u, n):
    return FC + v * FV + u * FU + n * FN
win = np.array([[3.1, 3.5], [18.7, -14.2], [8.9, -22.8], [-6.7, -5.1]])   # 23.6 x 13.0 window (v, u)
wc = win.mean(0)
def grow(rect, d_long, d_short):
    e1 = rect[1] - rect[0]; e2 = rect[3] - rect[0]
    l1, l2 = np.linalg.norm(e1), np.linalg.norm(e2)
    a, b = e1 / l1, e2 / l2
    ext1 = (d_long if l1 > l2 else d_short); ext2 = (d_short if l1 > l2 else d_long)
    return np.array([rect[0] - ext1 * a - ext2 * b, rect[1] + ext1 * a - ext2 * b,
                     rect[2] + ext1 * a + ext2 * b, rect[3] - ext1 * a + ext2 * b])
body_rect = grow(win, 1.0, 1.0)            # servo body through the window, 1 mm margin
tab_rect = grow(win, 6.0, 1.0)             # tabs (32.5 mm long) on the outer face
keepout = [trimesh.convex.convex_hull(np.array([frame_pt(v, u, n) for v, u in body_rect for n in (-30.0, 8.0)])),
           trimesh.convex.convex_hull(np.array([frame_pt(v, u, n) for v, u in tab_rect for n in (1.6, 8.0)]))]

# --- upper column reinforcement: column at z 30..34 swept 4 mm inward, up to the frame's lower corner
inward = -FN[:2] / np.linalg.norm(FN[:2])
col = np.vstack([section_pts(tower, z) for z in (30.0, 33.3)])
swept = np.vstack([col + np.r_[inward * k, 0.0] for k in (0.0, 2.0, 4.0)])
d = tower.vertices - FC
tv, tu, tn = d @ FV, d @ FU, d @ FN
corner = tower.vertices[(tower.vertices[:, 2] > 34) & (tower.vertices[:, 2] < 47.5) & (tv > 6.0)]
upper = trimesh.convex.convex_hull(np.vstack([pull_in(swept), pull_in(corner)]))
# never bulge outward past the frame's outer face
slab_n = trimesh.convex.convex_hull(np.array([frame_pt(v, u, n) for v in (-60, 60) for u in (-80, 30) for n in (-12.0, 1.2)]))
upper = trimesh.boolean.intersection([upper, slab_n], engine="manifold")
buttress = trimesh.boolean.union([buttress, upper], engine="manifold")
buttress = trimesh.boolean.difference([buttress, chimney] + keepout, engine="manifold")
mirror = np.diag([1, -1, 1, 1])
b2 = buttress.copy(); b2.apply_transform(mirror); b2.fix_normals()
add += [buttress, b2]
pad = trimesh.boolean.difference([prism(foot2d, FLOOR_TOP - 0.3, FLOOR_TOP + 3.0), chimney], engine="manifold")   # 3 mm doubler
p2 = pad.copy(); p2.apply_transform(mirror); p2.fix_normals()
add += [pad, p2]

# ---------------------------------------------------------------- 4. join the back clip tabs
for sy in (1, -1):
    add.append(boxm(-38.6, -37.8, min(sy * 16.2, sy * 21.8), max(sy * 16.2, sy * 21.8), 2.5, 4.0))
add += list(tabs)

bad = [i for i, a in enumerate(add) if not a.is_volume]
for i in bad:
    print("not a volume:", i, add[i].is_watertight, add[i].is_winding_consistent, round(float(add[i].volume), 2))
    add[i] = trimesh.convex.convex_hull(add[i].vertices) if add[i].is_convex or len(add[i].faces) < 300 else add[i]
solid = U([main] + add)
solid = D(solid, cut)
solid.export(OUT)
re = trimesh.load(OUT)
print("reloaded from STL: watertight", re.is_watertight, "bodies", len(re.split(only_watertight=False)))
parts = solid.split(only_watertight=False)
print(f"head v2: bodies {len(parts)}, watertight {solid.is_watertight}, volume {solid.volume/1000:.2f} cm3 "
      f"(was {m.volume/1000:.2f}), bounds {np.round(solid.bounds,2).tolist()}")
print("buttress foot area each: %.0f mm2, buttress volume each %.2f cm3" % (foot2d.area, buttress.volume / 1000))
