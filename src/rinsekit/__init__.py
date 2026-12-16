"""rinsekit: design conveyor spray-rinse stations from a hand-rinse reference.

Give the part (height, width along travel, pockets) and a hand pressure-washer
test that cleans; rinsekit chooses the nozzles, their pressure, the pipe
distance and layout, the conveyor speed and a real catalog pump.

Packages
--------
rinsekit.spray        nozzles, coverage, impact (weakest point of the fans),
                      cavities, spray bars, station evaluation, the rinse
                      designer and the smallest-pump search
rinsekit.catalogs     multistage (Altamira TX) and positive-displacement
                      (Comet) pump catalogs from public datasheets
rinsekit.hydraulics   pipes, pump curves, NPSH, power, heating
rinsekit.water        properties of water
rinsekit.units        unit conversions
rinsekit.gui          local web interface (`rinsekit gui`)
"""

__version__ = "0.1.0"
