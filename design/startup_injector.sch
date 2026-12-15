v {xschem version=3.4.7 file_version=1.2
* sky130-bandgap startup injector -- schematic (issue #10).
*
* Breaks the degenerate zero-current state of the Kuijk core in
* bandgap_core.sch. The core is *not* modified: this cell bolts onto the
* GDRV node the core symbol already exposes (the PMOS mirror gate that the
* error amplifier drives) and senses the core's own output on VSENSE.
*
*        VDD (bulk of both chain PMOS -- one shared nwell)
*
*   GDRV -+--------------+-----------------+
*         |              |                 |
*       MPC1 (diode)   MNI  W=10 L=0.5   (to core mirror gate)
*         |              |
*        NC1           VSS
*         |
*       MPC2  gate = VSENSE (DR-020, DR-022)   NG = MNI gate
*         |
*        NG -+--------+----------------------------+
*           |        |                            |
*         MNS     MNF  W=1 L=20, gate = FH      |
*           |        |                 (DR-022 level-flag clamp)
*          NE       VSS
*           |
*          QS    PNP, base = collector = VSS
*           |
*          VSS
*
*   VDD --- MNC  W=4 L=1, gate = VSENSE --- GDRV   (railed-branch clamp,
*                                                   issue #52; see below)
*
*   Level flag (DR-022 `mpc2_vs_flag`, issue #315): VDD --MFL(W=1 L=20,
*   gate VSS)-- FL --MFI(W=1 L=0.5, gate VSENSE)-- VSS is a ratioed inverter;
*   MFP/MFN (W=1 L=0.5, gates FL) restore FL to FH = 0 V in the startup
*   window and VDD once the core runs, and FH gates MNF. See "Level-flag NG
*   clamp" below.
*
* How it works
* ------------
* MPC1/MPC2 are a two-high PMOS reference *fed from GDRV*, not from VDD, and
* until DR-020 both halves were diode-connected. That choice is the heart of
* the cell:
*
*   - degenerate state, GDRV = VDD, VSENSE ~ 0: MPC1 is diode-connected and
*     MPC2's gate sits at VSENSE ~ 0 V, so the reference is in strong
*     inversion and holds NG up near GDRV. MNI then sees a full Vgs ~ VDD
*     and pulls GDRV down hard (hundreds of uA of capability -- the core's
*     mirror gate is a ~200 fF node, so this is a fast eviction).
*   - running, GDRV = VDD - |Vgs| of the core mirror: MPC1 sees only
*     0.80..1.26 V, which at the cold corners is *below* |Vth_p|, so the
*     reference collapses by orders of magnitude exactly when it should.
*     At the hot corners it does not collapse on its own (that was the
*     recorded hot-corner residual, see "Known limitation" below): MPC2's
*     gate on VSENSE (DR-020) removes most of that stack conductance, and
*     the level-flag clamp below holds NG at ~0 V so MNI stays off for
*     whatever the stack still passes.
*
* Feeding the reference from GDRV rather than VDD is what keeps the
* reference's own standing current small: the same node the cell drives is
* also the node that switches the reference off. The level flag added by
* DR-022 is a separate, always-on VDD -> VSS path (MFL through MFI once
* VSENSE is up); its 2-6 uA is a cost the operator accepted in DR-024 and
* `sim/startup-stability` grades against DR-024's 10 uA limits.
*
* MNS + QS set the release threshold. A bare NMOS gated by VSENSE would
* release at ~Vth_n minus the subthreshold slack, i.e. ~0.5 V, and at -40 degC
* the core is not self-sustaining until VOUT reaches ~0.70 V (below that the
* PNPs carry no current at all, because VOUT has not yet reached a cold VBE).
* Releasing at 0.5 V therefore strands the loop in a picoamp dead zone -- this
* was measured, not assumed; see sim/startup-stability/.
*
* Stacking the diode-connected PNP QS under MNS references the threshold to a
* VBE instead of to a threshold voltage alone. VBE falls ~1.8 mV/degC, which
* is the same direction and roughly the same slope as the core's own
* self-sustaining point, so the release tracks the thing it has to stay above:
*
*   corner            core self-sustains   release   core running (VOUT)
*   ss/-40/2.97 V     VOUT >~ 0.70 V       ~0.9 V    1.207 V
*   tt/27/3.30 V      VOUT >~ 0.55 V       ~0.7 V    1.199 V
*   ff/125/3.63 V     VOUT >~ 0.30 V       ~0.6 V    1.174 V
*
* MNS is deliberately large (W=48 L=0.5) and QS is 8 unit PNPs: both push the
* threshold *down* within that window, trading disengage quality against
* traverse margin. That trade is the cell's one real design knob and the
* numbers on both sides of it are recorded per corner in
* sim/startup-stability/, not asserted here.
*
* MNC -- the railed-branch clamp (issue #52)
* ------------------------------------------
* Everything above evicts the loop from the wrong state that sits ABOVE the
* operating point: GDRV at VDD, every branch off. The loop has a second wrong
* state BELOW the operating point, and no amount of pull-down can reach it.
* With GDRV driven low, the core's MPAMP over-drives the amplifier tail; the
* amplifier's folding node PN collapses toward VSS; MN4 drops into deep
* triode while MN3 does not; and the output current of design/error_amp.sch
* changes SIGN. The core+amp loop then has a genuine second stable
* equilibrium at GDRV ~ 0.78 V with VOUT railed at ~3.5 V and ~540 uA of
* supply current. It is a property of the core+amp loop and not of this
* cell -- the bare-core CONTROL instance in sim/startup-stability/ shows the
* same three crossings -- and it appears only with the amplifier sizing
* design/error_amp.sch has shipped since issue #9 / PR #41. Issue #52.
*
* MNC breaks it with one device: an NMOS from VDD to GDRV, gate on VSENSE.
* Its source is GDRV and its bulk is VSS, so it conducts only when
*
*     VOUT > GDRV + Vth_n(Vsb = GDRV)
*
* i.e. only when the output has run away ABOVE the mirror gate that is
* supposed to be holding it down. On the intended branch that inequality is
* not merely false, it is false by a wide margin in two independent ways:
* VOUT ~ 1.2 V while GDRV ~ VDD - |Vgs_p| >= 1.5 V, so VOUT - GDRV is
* NEGATIVE by 0.3..1.3 V, and the body effect at Vsb = GDRV adds ~1 V of
* threshold on top of that. In the degenerate state it is more negative
* still (VOUT ~ 0, GDRV = VDD). At the railed state it is satisfied by
* +2.7 V. So MNC is a switch whose OFF condition is the design intent
* itself: no reference to trim, no always-on branch, and -- unlike m_ref --
* no trade against the disengaged residual, because it is not a
* threshold-referenced current source but a comparison between two node
* voltages that can only be ordered one way when the loop is healthy.
*
* MNC also cannot fight startup: on the traverse from the degenerate state
* GDRV falls from VDD toward VDD - |Vgs_p| while VOUT rises from 0 to ~1.2 V,
* so VOUT - GDRV is monotonically negative the whole way. The per-corner
* evidence for all of this is sim/startup-stability/ (DC: exactly one
* crossing) and sim/startup-ramp/ (transient: the same settled output on a
* slow ramp, a fast ramp and a degenerate start).
*
* Level-flag NG clamp and MPC2 on VSENSE (issue #306 -> #315; DR-020, DR-022,
* DR-024) ---------------------------------------------------------------
* The hot-corner residual below was not only a dvref cost: the same stack
* conductance, reaching GDRV through MNI, dominated the DC-1 kHz supply
* rejection of the core (sim/psrr-injector-attribution/, issue #306) and
* held sim/psrr-dc-with-injector below DR-006's 60 dB floor at the hot
* corners. Two changes close it (DR-022 `mpc2_vs_flag`):
*
*   1. MPC2's gate moves from NG (diode) to VSENSE. With VSENSE ~ 0 V in the
*      degenerate state MPC2 is a hard switch and eviction is unchanged;
*      running, its |Vgs| is NC1 - VOUT instead of NC1 - NG, which removes
*      most of the hot-corner stack conductance (DR-020).
*   2. MNF (W=1 L=20, NG -> VSS) is gated by FH, a restored level flag
*      derived from VSENSE rather than a second analog node: MFL (W=1 L=20,
*      gate VSS) loads the VSENSE-gated MFI (W=1 L=0.5) at FL, and the
*      MFP/MFN (W=1 L=0.5) inverter restores FL to FH. FH is 0 V throughout
*      the startup traverse window, so MNF is off while eviction has to
*      happen (the failure mode of every earlier one-signal clamp, DR-015 to
*      DR-020) and VDD once the core runs, so NG sits at ~0 V and MNI is
*      off for whatever the stack still passes.
*
* Cost, recorded rather than hidden: MFL conducts through MFI whenever
* VSENSE is high, i.e. 2-6 uA of VDD -> VSS standing current for as long as
* the core runs (DR-024, which raised sim/startup-stability's i_su_standing
* and i_standing limits to 10 uA for this circuit on the operator's ruling).
* Latching MFL's gate to FH instead removes that current but loses
* window-edge eviction by two orders of magnitude at tt/27 degC/2.97 V
* (DR-022 `mpc2_vs_flaglatch`), so the always-on load stays. Per-corner
* evidence: sim/startup-stability/records/20261213-023115-8591e5b1.md
* (45/45 PASS under the DR-024 limits) and the sim/psrr-dc-with-injector
* records that follow it.
*
* Known limitation of the diode-connected stack (history, kept because the
* numbers are still the ones the pre-DR-022 records carry): at the
* hot/high-supply corners the MPC1/MPC2 reference stayed in strong inversion
* once the core was running, so the cell kept drawing tens of nA out of GDRV.
* GDRV is a high-impedance amplifier output, so that residual showed up on
* the reference. The measured worst case over the 12-corner matrix was
*
*     dvref = +8.70 mV at ff/125 degC/3.63 V
*     (sim/startup-stability/records/20260803-204236-f41373d.md;
*      i_su_standing = 72.3 nA at the same corner)
*
* and that is the number issue #11 subtracts. dvref is the shift of the
* whole cell, so it bounds every device in it, MNC included.
*
* This RETIRES the 3.2 mV at tt/125 degC/3.63 V that this comment used to
* name as the number to carry. That figure is not superseded by a larger
* measurement of the same thing -- it is retired because the circuit it was
* measured on was replaced: record 20260803-124600-e599e30's netlist
* snapshot carries .param amp_m_in=2, i.e. the amplifier from before issue
* #9 / PR #41. On the amplifier the design actually ships, that same corner
* now reads 1.91 mV. The prediction this comment made -- that
* ff/125 degC/3.63 V would be worse still -- held: it is 4.6x tt at the same
* temperature and supply, and it is now measured rather than predicted.
*
* None of the residual is MNC's. At that corner MNC sits at
* Vgs - Vth ~ -2.4 V, and rewiring its gate to VSS leaves v(VREFD), v(GD)
* and both supply currents identical to 7 significant figures (uncommitted
* scratch run outside the sim/ harness, both legs seeded onto the intended
* branch so the railed branch is not what is compared -- per CLAUDE.md that
* is orientation, not evidence; the committed bound is dvref above).
*
* That prediction -- that removing the residual would cost a standing bias
* branch -- is what DR-022 delivered: the level flag above closes the
* hot-corner PSRR failure at the price of a 2-6 uA always-on load (DR-024).
* The residual's dvref cost itself is re-measured for the flag circuit in
* the newest sim/startup-stability/ record; the figures in this section
* belong to the diode-connected stack and are not carried forward.
*
* Deliberately NOT in this cell: any capacitor or one-shot. Disengagement is
* *static*, so a supply ramp of any rate is covered by the same argument, and
* the DC sweep in sim/startup-stability/ -- which is the arbitrarily-slow-ramp
* limit -- is a stronger statement than any finite ramp can make.
*
* W/L stay literal because xschem's MOS symbol template derives ad/as/pd/ps/
* nrd/nrs from a *numeric* @W via expr(); multiplicity is the .param-driven
* axis (same convention as design/error_amp.sch and design/bandgap_core.sch).
*
* Connectivity is by net label (lab_pin on every device pin), no wires --
* the same convention the sim/ testbenches use.
}
G {}
K {}
V {}
S {}
E {}
T {startup_injector -- wrong-state breaker for bandgap_core (issues #10, #52, #315)
A two-high PMOS reference fed FROM GDRV (MPC1 diode-connected, MPC2 gated by
VSENSE since DR-020) holds MNI's gate high while the core is dead and
collapses once the core pulls GDRV down; MNS over a diode-connected PNP sets a
VBE-referenced release threshold that tracks the core's own self-sustaining
point over temperature.
MNC is the mirror-image half (issue #52): an NMOS from VDD to GDRV gated by
VSENSE, so it conducts only when VOUT has run away ABOVE the mirror gate --
the signature of the core+amp loop's railed branch, and an ordering that
cannot occur on the intended branch.
MFL/MFI/MFP/MFN/MNF are DR-022's level-flag clamp (issue #315): a VSENSE-derived
flag FH gates MNF, which holds NG at 0 V once the core runs so MNI stays off
(DR-006 PSRR floor). The flag's always-on load costs 2-6 uA (DR-024 limits).
Connectivity is by net label; no wires.} 100 -820 0 0 0.4 0.4 {}
C {devices/code_shown.sym} 100 -1080 0 0 {name=SU_PARAMS only_toplevel=false value="
* ---- startup injector parameters (issue #10) ----
* m_ref  : units of the (W=1 L=20) diode-connected reference PMOS. Raising it
*          raises BOTH the release threshold and the residual current the cell
*          draws from GDRV once disengaged -- the two are the same current.
* m_sense: units of the (W=48 L=0.5) sense NMOS. Raising it lowers the release
*          threshold (better disengage, less traverse margin).
* m_pnp  : unit PNPs in the threshold reference. Raising it lowers VBE at the
*          sense current, i.e. lowers the release threshold.
* m_inj  : units of the (W=10 L=0.5) injector NMOS. Scales the eviction
*          current and the disengaged residual in the same proportion.
* m_clamp: units of the (W=4 L=1) railed-branch clamp NMOS MNC. Scales only
*          how hard the railed branch is evicted; MNC is off by more than a
*          threshold at every legitimate operating point, so this knob does
*          NOT trade against the disengaged residual the way m_ref does.
.param m_ref=1
.param m_sense=1
.param m_pnp=8
.param m_inj=1
.param m_clamp=1
"}
C {devices/iopin.sym} 100 -560 0 0 {name=p_gdrv lab=GDRV}
C {devices/ipin.sym} 100 -520 0 0 {name=p_vsense lab=VSENSE}
C {devices/iopin.sym} 100 -480 0 0 {name=p_vdd lab=VDD}
C {devices/iopin.sym} 100 -440 0 0 {name=p_vss lab=VSS}
C {sky130_fd_pr/pfet_g5v0d10v5.sym} 400 -700 0 0 {name=MPC1
L=20
W=1
nf=1
mult='m_ref'
model=pfet_g5v0d10v5
spiceprefix=X}
C {devices/lab_pin.sym} 420 -670 0 0 {name=mpc1d lab=NC1}
C {devices/lab_pin.sym} 380 -700 0 0 {name=mpc1g lab=NC1}
C {devices/lab_pin.sym} 420 -730 0 0 {name=mpc1s lab=GDRV}
C {devices/lab_pin.sym} 420 -700 0 0 {name=mpc1b lab=VDD}
C {sky130_fd_pr/pfet_g5v0d10v5.sym} 400 -560 0 0 {name=MPC2
L=20
W=1
nf=1
mult='m_ref'
model=pfet_g5v0d10v5
spiceprefix=X}
C {devices/lab_pin.sym} 420 -530 0 0 {name=mpc2d lab=NG}
C {devices/lab_pin.sym} 380 -560 0 0 {name=mpc2g lab=VSENSE}
C {devices/lab_pin.sym} 420 -590 0 0 {name=mpc2s lab=NC1}
C {devices/lab_pin.sym} 420 -560 0 0 {name=mpc2b lab=VDD}
C {sky130_fd_pr/nfet_g5v0d10v5.sym} 400 -400 0 0 {name=MNS
L=0.5
W=48
nf=1
mult='m_sense'
model=nfet_g5v0d10v5
spiceprefix=X}
C {devices/lab_pin.sym} 420 -430 0 0 {name=mnsd lab=NG}
C {devices/lab_pin.sym} 380 -400 0 0 {name=mnsg lab=VSENSE}
C {devices/lab_pin.sym} 420 -370 0 0 {name=mnss lab=NE}
C {devices/lab_pin.sym} 420 -400 0 0 {name=mnsb lab=VSS}
C {sky130_fd_pr/pnp_05v5.sym} 400 -220 0 0 {name=QS
model=pnp_05v5_W0p68L0p68
m='m_pnp'
spiceprefix=X}
C {devices/lab_pin.sym} 420 -190 0 0 {name=qsc lab=VSS}
C {devices/lab_pin.sym} 380 -220 0 0 {name=qsb lab=VSS}
C {devices/lab_pin.sym} 420 -250 0 0 {name=qse lab=NE}
C {sky130_fd_pr/nfet_g5v0d10v5.sym} 800 -600 0 0 {name=MNI
L=0.5
W=10
nf=1
mult='m_inj'
model=nfet_g5v0d10v5
spiceprefix=X}
C {devices/lab_pin.sym} 820 -630 0 0 {name=mnid lab=GDRV}
C {devices/lab_pin.sym} 780 -600 0 0 {name=mnig lab=NG}
C {devices/lab_pin.sym} 820 -570 0 0 {name=mnis lab=VSS}
C {devices/lab_pin.sym} 820 -600 0 0 {name=mnib lab=VSS}
C {sky130_fd_pr/nfet_g5v0d10v5.sym} 1200 -600 0 0 {name=MNC
L=1
W=4
nf=1
mult='m_clamp'
model=nfet_g5v0d10v5
spiceprefix=X}
C {devices/lab_pin.sym} 1220 -630 0 0 {name=mncd lab=VDD}
C {devices/lab_pin.sym} 1180 -600 0 0 {name=mncg lab=VSENSE}
C {devices/lab_pin.sym} 1220 -570 0 0 {name=mncs lab=GDRV}
C {devices/lab_pin.sym} 1220 -600 0 0 {name=mncb lab=VSS}
C {sky130_fd_pr/pfet_g5v0d10v5.sym} 1600 -700 0 0 {name=MFL
L=20
W=1
nf=1
model=pfet_g5v0d10v5
spiceprefix=X}
C {devices/lab_pin.sym} 1620 -670 0 0 {name=mfld lab=FL}
C {devices/lab_pin.sym} 1580 -700 0 0 {name=mflg lab=VSS}
C {devices/lab_pin.sym} 1620 -730 0 0 {name=mfls lab=VDD}
C {devices/lab_pin.sym} 1620 -700 0 0 {name=mflb lab=VDD}
C {sky130_fd_pr/nfet_g5v0d10v5.sym} 1600 -400 0 0 {name=MFI
L=0.5
W=1
nf=1
model=nfet_g5v0d10v5
spiceprefix=X}
C {devices/lab_pin.sym} 1620 -430 0 0 {name=mfid lab=FL}
C {devices/lab_pin.sym} 1580 -400 0 0 {name=mfig lab=VSENSE}
C {devices/lab_pin.sym} 1620 -370 0 0 {name=mfis lab=VSS}
C {devices/lab_pin.sym} 1620 -400 0 0 {name=mfib lab=VSS}
C {sky130_fd_pr/pfet_g5v0d10v5.sym} 2000 -700 0 0 {name=MFP
L=0.5
W=1
nf=1
model=pfet_g5v0d10v5
spiceprefix=X}
C {devices/lab_pin.sym} 2020 -670 0 0 {name=mfpd lab=FH}
C {devices/lab_pin.sym} 1980 -700 0 0 {name=mfpg lab=FL}
C {devices/lab_pin.sym} 2020 -730 0 0 {name=mfps lab=VDD}
C {devices/lab_pin.sym} 2020 -700 0 0 {name=mfpb lab=VDD}
C {sky130_fd_pr/nfet_g5v0d10v5.sym} 2000 -400 0 0 {name=MFN
L=0.5
W=1
nf=1
model=nfet_g5v0d10v5
spiceprefix=X}
C {devices/lab_pin.sym} 2020 -430 0 0 {name=mfnd lab=FH}
C {devices/lab_pin.sym} 1980 -400 0 0 {name=mfng lab=FL}
C {devices/lab_pin.sym} 2020 -370 0 0 {name=mfns lab=VSS}
C {devices/lab_pin.sym} 2020 -400 0 0 {name=mfnb lab=VSS}
C {sky130_fd_pr/nfet_g5v0d10v5.sym} 2400 -400 0 0 {name=MNF
L=20
W=1
nf=1
model=nfet_g5v0d10v5
spiceprefix=X}
C {devices/lab_pin.sym} 2420 -430 0 0 {name=mnfd lab=NG}
C {devices/lab_pin.sym} 2380 -400 0 0 {name=mnfg lab=FH}
C {devices/lab_pin.sym} 2420 -370 0 0 {name=mnfs lab=VSS}
C {devices/lab_pin.sym} 2420 -400 0 0 {name=mnfb lab=VSS}
