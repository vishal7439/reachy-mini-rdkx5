"""Neck plate v2: join the loose back ball socket to the plate.

The back socket (two half-round seats, 4.9 mm, at y = +/-3.96, z = 6.18) was a
separate floating piece because the 21 mm cable hole (centre -12.27, 0) cut
through the boss that held it. This adds a solid collar around the back half of
the cable hole, from the hub bottom up into the plate, so the seats become two
full 4.9 mm holes in a solid block. The cable hole stays fully clear.
Everything else in the part is unchanged.
"""
import sys
import numpy as np
import trimesh
from shapely.geometry import Point, Polygon, box

SRC, OUT = sys.argv[1], sys.argv[2]

HOLE_C = (-12.27, 0.0)      # cable hole centre (measured)
HOLE_R = 10.50              # cable hole radius (measured)
COLLAR_R = 16.0             # outer radius of the new collar
BACK_FACE_X = -27.0         # flat back face of the socket block
SPAN_DEG = 88.0             # collar covers +/-88 deg around the -x direction
Z_BOT, Z_TOP = 1.0, 15.6    # hub bottom .. 0.6 mm into the plate (plate is z 15..17.5)
SEAT_R = 2.45               # seat radius (measured 2.45)
SEAT_Y, SEAT_Z = 3.96, 6.18 # seat centres (measured)

m = trimesh.load(SRC)
bodies = sorted(m.split(only_watertight=False), key=lambda b: -abs(b.volume))
main, floating = bodies[0], bodies[1]

# collar outline in XY: ring sector behind the cable hole, cut flat at the back
c = Point(HOLE_C)
ring = c.buffer(COLLAR_R, 256).difference(c.buffer(HOLE_R, 256))
ang = np.radians(np.linspace(180 - SPAN_DEG, 180 + SPAN_DEG, 90))
wedge = Polygon([HOLE_C] + [(HOLE_C[0] + 40 * np.cos(a), HOLE_C[1] + 40 * np.sin(a)) for a in ang])
collar2d = ring.intersection(wedge).intersection(box(BACK_FACE_X, -40, 40, 40))
collar = trimesh.creation.extrude_polygon(collar2d, Z_TOP - Z_BOT)
collar.apply_translation([0, 0, Z_BOT])

solid = trimesh.boolean.union([main, floating, collar], engine="manifold")

# complete the two seats into full holes along x (through to the cable hole)
cuts = []
for sy in (SEAT_Y, -SEAT_Y):
    cyl = trimesh.creation.cylinder(radius=SEAT_R, height=12.0, sections=96)
    cyl.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [0, 1, 0]))
    cyl.apply_translation([BACK_FACE_X + 4.0, sy, SEAT_Z])
    cuts.append(cyl)
solid = trimesh.boolean.difference([solid] + cuts, engine="manifold")

solid.export(OUT)
parts = solid.split(only_watertight=False)
print(f"neck v2: bodies {len(parts)}, watertight {solid.is_watertight}, "
      f"volume {solid.volume/1000:.2f} cm3 (was {m.volume/1000:.2f}), bounds {np.round(solid.bounds,2).tolist()}")
