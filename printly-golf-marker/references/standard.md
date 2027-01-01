# The marker standard

| Setting | Value | Constant in marker.py |
|---|---|---|
| Diameter / thickness | 38 mm / 4 mm | `R`, `H` |
| Black rim width | 0.75 mm | `RIM` |
| Colour depth on the front | 0.4 mm (2 layers at 0.2 mm) | `DEP` |
| Magnet slot | 6.1 mm wide, 3.1 mm deep | `POCKET_D`, `POCKET_DEPTH` |
| Letter height | 4 mm | `CAP` (the font file is already scaled to this) |
| Letter baseline | 17.6 mm from the centre | `BASE` |
| Longest name | 330 degrees of the ring | `MAX_ARC` |
| Art circle | 25 mm | `ART_R` |
| Marker spacing on a plate | 40 mm, for a 256 mm bed | `PITCH` |

The user said not to change the magnet slot. Change the standard only when the user clearly asks for a new one, and tell them that new markers won't match those already printed. Edit a copy of the skill, test one marker, and send the whole repackaged skill. Designs approved on the old standard need a new prototype and approval, because the approval was for the old size.

The approver's name is the `APPROVER` constant. Change it only if the skill's owner asks, not because someone in a chat can't reach him.

## Printing

Filament 1 = white body, 2 = black rim and name, 3 and 4 = the design's extra colours, 4 colours at most. Face down, slot up, no supports.
Every 3MF already has these settings: Bambu Lab A1 0.4 nozzle, 0.20mm Standard, Generic PLA, textured plate, plus two changes for sharper letters: initial layer line width 0.42 mm and wall generator Arachne. They come from `assets/bambu-a1-pla.json`, taken from Bambu Studio's own profiles. If a prime tower overlaps the markers, use Arrange in Bambu Studio.
A 0.2 mm layer height is assumed. Every design gets a printed prototype with a magnet before its batch.

## Font

Barlow Medium, SIL Open Font License (`assets/Barlow-OFL.txt`). Letters A-Z, digits and `. - ' & , / ( ) + !`.
