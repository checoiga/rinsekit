# rinsekit

Design a conveyor spray-rinse station from a hand-rinse reference.

You give the part (height, width along travel, the deepest pocket) and one
test with a hand pressure washer that cleans it. rinsekit chooses the nozzles
and their pressure, how far the rigid pipes go from the part and how many,
the jet angles, the pipe sizes, the conveyor speed and a real catalog pump,
and checks the force of the spray at its weakest point.

Python 3.11+, standard library only. A local web interface runs in the
browser; nothing leaves the computer. All examples use made-up data.

## Install

```
python -m pip install .
python -m rinsekit.cli gui        # or: rinsekit gui
```

Tests: `python -m pip install ".[dev]"` then `pytest -q`.

## Use it in the browser

`rinsekit gui` opens http://localhost:8765 with two modules:

- **Rinse designer**: from the part and the hand reference to the whole
  station. Leave the pipe distance empty and rinsekit searches it; the
  **Optimizador** button searches again after you change any input.
- **Station check**: evaluate a station you already have (nozzles, bars,
  pump curve) and compare stations side by side.

Results come as summary cards, a to-scale diagram (top and side view) and a
full report you can copy or print.

## Command line

```
rinsekit spray design examples/rinse_design/tray_with_pocket.toml
rinsekit spray optimize examples/rinse_design/tray_with_pocket.toml --seed 2
rinsekit spray station examples/spray/panel_rinse_multistage_turbo.toml
rinsekit spray compare examples/spray/*.toml
rinsekit spray nozzle hp:25030 --pressure 100
rinsekit spray impact vj:40:3 --pressure 12 --distances 10 20 30 40
rinsekit spray manifold --nozzle hp:40010 --pressure 100 --count 8 --spacing 0.12
rinsekit pump npsh --altitude 1600 --static -3 --loss 0.8 --temp 25 --npshr 4
```

## How the design works

### The reference: a hand lance that cleans

The brief records one hand-lance test: pressure, flow, tip angle, seconds and
area per part, the farthest distance where it still cleans and, if known,
where it stops cleaning. From it rinsekit takes

- the **water dose** (L/m²) the automatic line must at least give,
- the **jet force** that cleans: the lance's impact pressure at the distance
  where it still cleans. Between "still cleans" and "no longer cleans" lies
  the threshold of the soil.

### Impact model

- Jet force F = ρ·Q·v, with v = Cv·√(2ΔP/ρ).
- The jet spreads geometrically: a flat-fan sheet grows in width (spray
  angle) and thickness; a 0° jet opens in a narrow cone.
- The sheet thickness (5°) is calibrated so the model's impact at 30 cm
  matches the unit impact per square inch that Spraying Systems publishes for
  flat fans (30 % of the total at 15°, 18 % at 25°, 12 % at 40°, 7 % at 65°,
  5 % at 80°).
- Force lost in air: F·exp(−x/λ), λ = 3 m by default. A second test with
  another tip at short range calibrates λ.
- **Weakest point.** At an angle θ off its centre line a fan travels d/cos θ,
  is wider, thicker and lands at a slant, so the normal impact falls as
  cos⁴θ toward the edge (16 % of the centre value at the edge of a 110° fan,
  81 % for 40°, 97 % for 15°). The designer builds the impact profile over the
  whole height of the part, adds the fans of one row where they overlap, and
  requires the force target at the weakest point, on the farthest surface and
  at the bottom of the pocket. The top and bottom of the part get the edge of
  one fan only.
- **Useful reach.** The path from a nozzle to the edge of its fan on the
  farthest surface is limited (`max_fan_distance_m`, 0.5 m by default): the
  manufacturer gives 15–20 cm as ideal for cleaning and publishes impact at
  30 cm; farther out the sheet breaks into drops.

### Rules a layout must meet

| Rule | Default |
|---|---|
| Water dose per face ≥ hand dose × `dose_factor` | 1 |
| Force at the weakest point ≥ lance force × `impact_factor` × (1 + `impact_safety_pct`) | 1, 0 % |
| … and ≤ lance force × (1 + `impact_max_pct`), if set | no limit |
| Nozzle pressure ≥ `min_nozzle_pressure_bar` and inside the tip's datasheet range | 10 bar |
| Water off the part ≤ `max_overspray` | 10 % |
| Every wall and the bottom of the pocket reached (bars tilted along travel) | – |
| Fan reach ≤ `max_fan_distance_m` | 0.5 m |
| Pump pressure ≤ `max_pressure_bar` | 150 bar |
| Flow difference along a bar ≤ 5 % | – |

Among the layouts that meet every rule, the designer keeps those within 20 %
of the least pump power and takes the one with the fewest nozzles.

### Nozzle lines

One size unit across lines (gpm at 4000 psi = 10 × gpm at 40 psi):

- quick-connect pressure-washer tips, 15° (yellow), 25° (green), 40° (white),
  65° (black);
- Spraying Systems VeeJet H-VV / H-U, 15°–110°, up to 35 bar;
- Spraying Systems WashJet MEG, 5°–65°, 20–275 bar;
- rotary (turbo) nozzles, only when `rotary = true`.

The result cards give the full model name to search and order the tip.

### Conveyor speed

Leave `conveyor_speed_m_min` empty or `"auto"`: each part must stay under
the spray at least the hand rinse time plus `rinse_time_margin_pct` (25 %),
so speed = part width ÷ (hand seconds × 1.25). If you give a speed, the report
says whether it is too fast.

### Smallest-pump search

The designer tries every nozzle line, angle, size and pressure for one pipe
position. The search also moves the pipes and changes how many there are:

- the distance range (8–35 cm by default) is cut into zones;
- each zone gets random starts, then a compass search walks downhill: one
  step each way on distance, pipes and jet directions, move to the best, halve
  the step when nothing improves (stops below 0.5 cm). It is gradient descent
  without derivatives: the power jumps in steps because tip sizes and nozzle
  counts are discrete;
- the best of all zones is the answer, with the best of each zone in a table.

It finds good local minima, not a proof of the global one: change the seed or
add zones to check that the result holds.

### Pumps

- Catalogs from public datasheets: 167 Altamira TX
  vertical multistage pumps (curve rebuilt from head at best efficiency and
  shut-off) and 176 Comet plunger, piston and membrane pumps.
- `pump_type = "auto"` picks multistage or positive displacement by power;
  `"multistage"` or `"piston"` forces one, the other is shown as an option.
- `pumps = "per_pipe"` gives each rigid pipe its own smaller pump.
- **Nozzles matched to the pump.** A multistage pump without a speed drive
  runs where its curve meets the nozzles, not at the duty you asked for.
  rinsekit tries every Altamira model, smallest motor first, and for each the
  tip sizes of the chosen line and angle, and keeps the one whose real
  operating point puts the nozzles inside their datasheet range, the force
  inside the window and the dose met, without overloading the motor.

### Station file format

`rinsekit spray station` evaluates an existing layout: bars with nozzles,
distances and angles, a pump (curve, plunger or "design" to size one), the
supply pipe and an optional manual lance for comparison. See
`examples/spray/`. `rinsekit spray design --station-out file.toml` writes the
chosen layout in this format.

## Roadmap

- Read the part outline and pockets from an SVG or DXF drawing instead of a
  rectangle and one pocket.
- Several pockets and both faces with different soils.
- Recirculated rinse with a tank, filter and heater (energy balance).
- Calibrate the fan air-loss from a second field test per nozzle line.
- Validation suite: impact model against the manufacturer's tables, pump
  operating points against datasheet curves, search against brute force.

## Data and privacy

All examples are made-up. Catalog values come from manufacturers' public
datasheets; check the current datasheet before buying.

## License

Apache-2.0
