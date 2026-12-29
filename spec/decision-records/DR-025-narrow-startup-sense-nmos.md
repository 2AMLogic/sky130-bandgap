# DR-025 — Narrow the startup injector sense NMOS

- **Status** Proposed, pending full PVT qualification
- **Date** 2026-12-16
- **Proposed by** Loom Builder for issue #940

## Decision

Draw MNS as one 12 µm × 0.5 µm thick-oxide NMOS in the DR-022 injector. The
original 48 µm × 0.5 µm device senses VOUT and pulls NG towards the emitter of
QS. Narrowing it reduces its gate and junction capacitances and weakens that
pull at a given bias. During startup, MNI can begin discharging GDRV sooner.
The level flag still clamps NG once the reference is running.

The original layout took 1.4075 ms to cross 1.08 V at sf, −40 °C, 2.97 V.
A local replay reproduced that value. Changing only MNS and its diffusion
geometry in that extracted deck reduced the time to 0.8375 ms. This probe
isolates the sizing change from the effect of rerouting the cell.
[Original 45-corner record](../../sim/startup-time-post-layout/records/20261216-122308-ae4c8352.md)

On the rerouted cell, revision 4 of the PDK-bound extraction gave **0.7925 ms**
on the stock startup deck at that corner. At 1.9 ms VREF was 1.185708 V and
GDRV was 1.587902 V. The local routed flow passed DRC, including the met2 and
HV checks, and supply ERC. Combined LVS matched 27/27 devices. The area was
77,027 µm² against DR-007's 80,000 µm² budget. The extracted SPICE SHA-256 was
`3997029cf0faf7141f771df0072cabe6d4cb0409de2ad6b901af206067ec1c8c`
using `klt` build `7c53cedc8851` and open_pdks `f6eeac7`.

## Alternatives and qualification

Changing MPC2's gate from VOUT to FH also sped up the cold-corner probe
(0.1072 ms), but would make the restored flag control both sides of the NG
node. The MNS resize retains the feedback connections already characterized
under DR-022. A layout-only reduction of GDRV loading remains an alternative
if the resized injector fails qualification.

A weaker MNS can delay disengagement. The schematic startup-stability check
at ss, 125 °C, 2.97 V measured one equilibrium, a minimum traverse current
of 4.96 nA and 2.00 µA injector standing current. The schematic PSRR minimum
over 0.1 Hz to 1 kHz at sf, 125 °C, 3.63 V was 65.64 dB. At sf, −40 °C,
2.97 V the schematic slow and fast ramps measured 0.289 and 0.341 ms.
The extracted PSRR check measured 66.02 dB at the same hot corner. At sf,
125 °C, the extracted line-regulation sweep gave 0.2306 mV shift and
1.140002 V nominal, just above the bench's 1.14 V floor. Each measurement
in this proposal is a single-corner check on the pinned PDK.

DR-005's startup limit is < 1 ms. Qualification requires the stock 100 µs
ramp and 1.08 V threshold at all 45 post-layout corners, and the schematic
and extracted regression records specified in [issue #940](https://github.com/2AMLogic/sky130-bandgap/issues/940).
