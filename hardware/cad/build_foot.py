"""01_foot v2: the ball groove re-cut for 3 mm balls, to match 02_turntable v2.

The old groove (circle r = 46 mm, R 3.15, 2.75 mm deep) was made for 6 mm balls. A 3 mm ball would
disappear in it and the two plates would rub. The old groove is filled and a new one is cut on the
same circle: R 1.75, 1.4 mm deep. With the 1.1 mm deep groove of 02_turntable v2 the plates stay
0.5 mm apart, as in the original design. Everything else in the part is unchanged.
"""
import sys
import numpy as np
import trimesh

SRC, OUT = sys.argv[1], sys.argv[2]
FACE_Z, PITCH_R, GROOVE_R, DEPTH = 20.6, 46.0, 1.75, 1.4

def revolve(profile):
    r = trimesh.creation.revolve(np.array(profile), sections=360)
    if r.volume < 0:
        r.invert()
    return r

m = trimesh.load(SRC)
fill = revolve([(42.6, 17.6), (49.4, 17.6), (49.4, FACE_Z), (42.6, FACE_Z), (42.6, 17.6)])
solid = trimesh.boolean.union([m, fill], engine="manifold")
cz = FACE_Z - DEPTH + GROOVE_R
t = np.linspace(0, 2 * np.pi, 96, endpoint=False)
circle = [(PITCH_R + GROOVE_R * np.cos(a), cz + GROOVE_R * np.sin(a)) for a in t]
circle.append(circle[0])
solid = trimesh.boolean.difference([solid, revolve(circle)], engine="manifold")
solid.export(OUT)
print(f"foot v2: watertight {solid.is_watertight}, bodies {len(solid.split(only_watertight=False))}, "
      f"volume {solid.volume/1000:.2f} cm3 (was {m.volume/1000:.2f}), bounds {np.round(solid.bounds, 2).tolist()}")
