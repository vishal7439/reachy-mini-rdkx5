"""02_turntable v2: groove re-cut for 3 mm balls (was a 6.3 mm groove for 6 mm balls).

The old groove (circle r = 46 mm, profile R 3.15, bottom 2.75 mm below the face) is
filled, and a new round groove for 3 mm balls is cut on the same 92 mm circle.
Groove radius 1.75 mm (room for printed balls a little over size); a 3.0 mm ball
sits with its centre 0.4 mm above the face, so two matching grooves leave the
plates about 0.8 mm apart. Everything else in the part is unchanged.
Also writes a plate of 100 printable 3 mm balls.
"""
import sys
import numpy as np
import trimesh

SRC, OUT = sys.argv[1], sys.argv[2]
FACE_Z = 4.0
PITCH_R = 46.0
BALL_D = 3.0
GROOVE_R = 1.75
BALL_CENTRE_ABOVE_FACE = 0.4
bottom_z = FACE_Z + BALL_CENTRE_ABOVE_FACE - BALL_D / 2
cz = bottom_z + GROOVE_R                       # groove circle centre height

m = trimesh.load(SRC)

def revolve(profile):
    r = trimesh.creation.revolve(np.array(profile), sections=360)
    if r.volume < 0:
        r.invert()
    return r

# 1. fill the old groove: ring r 42.8..49.2, z 1.0..4.0 (the plate is solid z 0..4 here)
fill = revolve([(42.8, 1.0), (49.2, 1.0), (49.2, FACE_Z), (42.8, FACE_Z), (42.8, 1.0)])
solid = trimesh.boolean.union([m, fill], engine="manifold")

# 2. cut the new groove: a torus from a circle profile (r, z) around (PITCH_R, cz)
t = np.linspace(0, 2 * np.pi, 96, endpoint=False)
circle = [(PITCH_R + GROOVE_R * np.cos(a), cz + GROOVE_R * np.sin(a)) for a in t]
circle.append(circle[0])
torus = revolve(circle)
solid = trimesh.boolean.difference([solid, torus], engine="manifold")
solid.export(f"{OUT}/02_turntable_v2_3mm_balls.stl")

# 3. balls: 100 x 3.0 mm, 10 x 10 grid, 6 mm apart, resting on the bed
balls = []
for i in range(10):
    for j in range(10):
        s = trimesh.creation.icosphere(subdivisions=4, radius=BALL_D / 2)
        s.apply_translation([i * 6.0, j * 6.0, BALL_D / 2])
        balls.append(s)
plate = trimesh.util.concatenate(balls)
plate.export(f"{OUT}/ball_3mm_x100.stl")
one = trimesh.creation.icosphere(subdivisions=4, radius=BALL_D / 2); one.apply_translation([0, 0, BALL_D / 2])
one.export(f"{OUT}/ball_3mm.stl")

r = trimesh.load(f"{OUT}/02_turntable_v2_3mm_balls.stl")
width = 2 * np.sqrt(GROOVE_R ** 2 - (cz - FACE_Z) ** 2)
print(f"turntable v2: watertight {r.is_watertight}, bodies {len(r.split(only_watertight=False))}, "
      f"volume {r.volume/1000:.2f} cm3 (was {m.volume/1000:.2f}), bounds {np.round(r.bounds,2).tolist()}")
print(f"new groove: circle {2*PITCH_R:.0f} mm, profile R {GROOVE_R}, depth {FACE_Z-bottom_z:.2f} mm, width at face {width:.2f} mm")
n_full = int(np.floor(2 * np.pi * PITCH_R / BALL_D))
print(f"ring length {2*np.pi*PITCH_R:.1f} mm -> {n_full} balls touch end to end; fit {n_full-1}")
