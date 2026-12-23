# Printed parts and assembly

This is the MG90S version of the Reachy Mini body used by this robot: a six-servo Stewart neck (40 mm cranked arms, 85.0 mm rods), a body that turns on a printed ball bearing, two antennas, and the RDK X5 lying flat in the head.

The parts were drawn for this project. Their joint positions and outer shape follow Pollen Robotics' open robot model of the Reachy Mini, so the head moves the same way as the original.

![Section through the assembly](../docs/images/assembly-section.png)

*Left: the assembled robot, cut open. Right: the neck. The picture shows the first head chassis; the current one is `14_head_chassis_v2.stl`.*

| Folder | What is in it |
|---|---|
| [`print/`](print) | One STL per part, in millimetres, already turned to its print orientation |
| [`print/original-6mm-balls-and-stereo-camera/`](print/original-6mm-balls-and-stereo-camera) | The first versions of the four parts that were redesigned later |
| [`cad/`](cad) | The Python scripts (`trimesh`, `shapely`) that turn those first versions into the v2 parts |

## Parts to print

The robot was printed on a Bambu Lab A1 mini. The largest part is 157 × 157 mm, so a 180 × 180 mm bed is enough. Suggested settings: 0.2 mm layers, 3 walls and 20 % infill for the shells, 4 walls and 40 % infill for the mechanical parts. All of it takes about 0.6 to 0.8 kg of filament.

| File | Qty | Material | Notes |
|---|---|---|---|
| `01_foot_v2_3mm_balls.stl` | 1 | PLA | Bottom down. Bearing groove for 3 mm balls. **New on 23 December 2026 and not printed yet.** |
| `02_turntable_v2_3mm_balls.stl` | 1 | PLA | Print it as it loads (groove and skirt up). |
| `03_yaw_retainer_cap.stl` | 1 | PETG | Holds the yaw servo's horn and keeps the turntable on the balls. |
| `04_servo_frame.stl` | 1 | PLA or PETG | Base down. Six neck-servo pockets, the yaw-servo bracket and four legs for the deck. |
| `05_electronics_deck.stl` | 1 | PLA | Deck side down, supports under the clip. Two posts at the back hold the PCA9685. |
| `06_upper_body.stl` | 1 | PLA | Rim down. Supports only where the slicer insists. |
| `07_neck_plate_v2.stl` | 1 | PETG | Upright, tree supports under the tray. |
| `08_neck_arm_x6.stl` | 6 | PETG | On its side, exactly as the file loads, supports under the hub and the ball. 100 % infill or 5 walls. |
| `09_rod_1.stl` … `09_rod_6.stl` | 1 each | PETG | Lying flat, supports under the sockets. 85.0 mm between ball centres. Keep each number with its servo. |
| `10_ball_stud_x6.stl` | 6 | PETG | Peg down, 100 % infill. |
| `11_antenna_x2.stl` | 2 | PLA or PETG | Lying flat, with a brim. |
| `12_head_back.stl` | 1 | PLA | Open front down. |
| `13_head_face.stl` | 1 | PLA | Open back down. |
| `14_head_chassis_v2.stl` | 1 | PETG | Floor down, supports under the antenna-servo cradles. Mounts for two IMX219 boards and a tray for the RDK X5 in its official case (85 × 56 × 17 mm). |
| `15_eye_bezel.stl` | 1 | Black PLA | Both bezels in one file. |
| `16_antenna_hub.stl` | 1 | PETG | Both hubs in one file. |
| `ball_3mm.stl` | 95 | PLA | One ball. Fill a plate with copies in the slicer. 3 mm steel balls also fit and run more smoothly. |

**The foot and the turntable go together.** Use both v2 parts with 3 mm balls, or both first versions with 46 steel balls of 6 mm. With the first foot and the v2 turntable, a 3 mm ball disappears in the foot's deeper groove: the plates rub on each other instead of rolling, and the body servo has to work harder.

## Other hardware

| Item | Qty | Used for |
|---|---|---|
| MG90S servo with its horn bag | 9 | 6 neck, 1 body, 2 antennas |
| M3 × 10 screw and M3 nut | 6 | Servo frame to turntable |
| M3 × 8 screw | 3 | Upper body to servo frame (from the side, into the lip) |
| M3 × 10 screw | 2 | Retainer cap to the foot |
| M3 × 8 screw | 4 | Deck to the servo frame's legs |
| M3 heat-set insert, about 5 mm long | 6 | 4 in the neck plate's posts, 2 in the head chassis |
| M3 × 10 screw | 6 | 4 head chassis to neck plate, 2 head back to chassis |
| M2 screws | 2 per camera | IMX219 board on the standoffs behind the eye |
| M2.5 × 6 screw | 4 | PCA9685 on the deck |
| Neodymium magnet 6 × 3 mm | 8 | The head's face holds on by magnets (4 in the face, 4 in the frame) |
| Small screws from the MG90S bags | 12 | Printed neck arm on the servo's own horn |
| Rubber feet, 10 mm | 4 | Recesses under the foot |
| CA glue and a little grease | — | Ball studs into the neck plate; the bearing groove |

The electronics and their prices, suppliers and voltages are in the [bill of materials](../docs/engineering-plan.md#bill-of-materials). The wiring is in the [technical guide](../docs/technical-guide.md#21-hardware) and in [`daemon/README.md`](../daemon/README.md#wiring).

**Power as built:** a 5 V 6 A supply for the servos, through the e-stop button, and the X5's own 5 V USB-C supply. The foot also has pockets for two Mini560 buck converters and a DC jack, for anyone who wants a single 12 V supply.

## Assembly

1. **Centre the servos first.** Before fitting any arm or horn, switch the motors on with the servos on the bench (`wake_up`). In that pose every servo sits at its centre pulse.
2. **Foot:** stick the rubber feet on and lead the servo-power wires up through the holes beside the centre boss.
3. **Servo frame:** bolt it onto the turntable (6 × M3 × 10 with nuts underneath).
4. **Bearing:** put a little grease and the balls into the foot's groove, then lower the turntable onto them.
5. **Retainer cap:** put a servo's own horn into the cap's pocket, place the cap on the foot's boss through the opening in the frame, and screw it down.
6. **Body servo:** drop it into its bracket from above so that its spline enters the horn, screw its tabs, then fit the horn screw from below through the hole in the foot.
7. **Neck servos:** screw each printed arm onto a horn, press it onto the spline in the centre position and fit the centre screw. Push each servo into the frame from the inside and screw its tabs.
8. **Deck:** screw the PCA9685 to the two posts, wire the servos to [their channels](../docs/technical-guide.md#33-hardware-interfaces), and screw the deck onto its legs.
9. **Neck:** glue the six ball studs into the neck plate and press the inserts into its posts. Snap each numbered rod onto its arm (bottom) and its stud (top). The joints should turn freely; sand a ball lightly if one is stiff.
10. **Upper body:** lower it over the neck plate and fix it with 3 screws from the side.
11. **Head:** screw the camera behind an eye, fit the antenna servos, and bolt the chassis onto the neck plate with a long screwdriver through the holes in the tray. Lay the X5 in its case into the tray, fit the back shell, click the face on, and plug the antennas in.
12. **Check it:** `./robot.sh status` must show the PCA9685 and the IMU. Then press **Wake up** in the app with one hand on the red button.

## License

Everything in `hardware/` is under the [Creative Commons Attribution-NonCommercial-ShareAlike 4.0 license](https://creativecommons.org/licenses/by-nc-sa/4.0/) (CC BY-NC-SA 4.0), following the terms of Pollen Robotics' Reachy Mini hardware files (Creative Commons BY-SA-NC). Credit: Pollen Robotics for the Reachy Mini design; Ansh Pal and Vishal Kumar Bharti for the MG90S and RDK X5 parts. The code in the rest of this repository is under Apache-2.0.
