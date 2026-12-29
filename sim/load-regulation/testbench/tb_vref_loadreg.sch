v {xschem version=3.4.7 file_version=1.2
* sky130-bandgap DC load testbench (issue #1001).
*
* Question: how far does the untrimmed VREF move when a resistor to ground
* is attached? Six independent copies of the DUT share one ideal supply, so
* each loaded reading is compared with an unloaded reading at the SAME
* process / temperature / supply point, from the same operating-point solve.
*
*   XBG0 / XBG600 / XBG500  bare core (the sim/line-regulation DUT)
*   XSU0 / XSU600 / XSU500  core + design/startup_injector.sym
*   suffix 0 = open circuit, 600 = 600 kohm, 500 = 500 kohm (proposed limit)
*
* Load resistors are ideal (no tolerance, no tempco). DC operating point
* only: says nothing about startup, load transients, stability, noise or
* PSRR with the load attached. Schematic level only.
*
* The .nodeset lines seed the intended operating branch (see
* sim/line-regulation/testbench/tb_vref_linereg.sch).
}
G {}
K {}
V {}
S {}
E {}
T {DC load testbench (issue #1001): VREF open vs 600k vs 500k to ground,
bare core and core + startup injector. Connectivity is by net label.} 100 -450 0 0 0.4 0.4 {}
C {devices/code_shown.sym} 100 -650 0 0 {name=TB_SEED only_toplevel=true value="
.nodeset v(vref_b0)=1.2 v(gdrv_b0)=2.2
.nodeset v(vref_b600)=1.2 v(gdrv_b600)=2.2
.nodeset v(vref_b500)=1.2 v(gdrv_b500)=2.2
.nodeset v(vref_i0)=1.2 v(gdrv_i0)=2.2
.nodeset v(vref_i600)=1.2 v(gdrv_i600)=2.2
.nodeset v(vref_i500)=1.2 v(gdrv_i500)=2.2
"}
C {devices/vsource.sym} 200 -200 0 0 {name=V1 value='vsup' savecurrent=true}
C {devices/lab_pin.sym} 200 -230 0 0 {name=v1p lab=VDD}
C {devices/lab_pin.sym} 200 -170 0 0 {name=v1m lab=0}
C {design/bandgap_core.sym} 600 0 0 0 {name=XBG0}
C {devices/lab_pin.sym} 670 0 0 0 {name=ob0 lab=vref_b0}
C {devices/lab_pin.sym} 530 0 0 0 {name=gb0 lab=gdrv_b0}
C {devices/lab_pin.sym} 600 -70 0 0 {name=db0 lab=VDD}
C {devices/lab_pin.sym} 600 70 0 0 {name=sb0 lab=0}
C {design/bandgap_core.sym} 600 300 0 0 {name=XBG600}
C {devices/lab_pin.sym} 670 300 0 0 {name=ob600 lab=vref_b600}
C {devices/lab_pin.sym} 530 300 0 0 {name=gb600 lab=gdrv_b600}
C {devices/lab_pin.sym} 600 230 0 0 {name=db600 lab=VDD}
C {devices/lab_pin.sym} 600 370 0 0 {name=sb600 lab=0}
C {devices/res.sym} 1200 300 0 0 {name=RLB600 value=600k}
C {devices/lab_pin.sym} 1200 270 0 0 {name=rpb600 lab=vref_b600}
C {devices/lab_pin.sym} 1200 330 0 0 {name=rmb600 lab=0}
C {design/bandgap_core.sym} 600 600 0 0 {name=XBG500}
C {devices/lab_pin.sym} 670 600 0 0 {name=ob500 lab=vref_b500}
C {devices/lab_pin.sym} 530 600 0 0 {name=gb500 lab=gdrv_b500}
C {devices/lab_pin.sym} 600 530 0 0 {name=db500 lab=VDD}
C {devices/lab_pin.sym} 600 670 0 0 {name=sb500 lab=0}
C {devices/res.sym} 1200 600 0 0 {name=RLB500 value=500k}
C {devices/lab_pin.sym} 1200 570 0 0 {name=rpb500 lab=vref_b500}
C {devices/lab_pin.sym} 1200 630 0 0 {name=rmb500 lab=0}
C {design/bandgap_core.sym} 600 900 0 0 {name=XCI0}
C {devices/lab_pin.sym} 670 900 0 0 {name=oi0 lab=vref_i0}
C {devices/lab_pin.sym} 530 900 0 0 {name=gi0 lab=gdrv_i0}
C {devices/lab_pin.sym} 600 830 0 0 {name=di0 lab=VDD}
C {devices/lab_pin.sym} 600 970 0 0 {name=si0 lab=0}
C {design/startup_injector.sym} 900 900 0 0 {name=XSU0}
C {devices/lab_pin.sym} 830 880 0 0 {name=sgi0 lab=gdrv_i0}
C {devices/lab_pin.sym} 830 920 0 0 {name=ssi0 lab=vref_i0}
C {devices/lab_pin.sym} 900 850 0 0 {name=sui0 lab=VDD}
C {devices/lab_pin.sym} 900 950 0 0 {name=svi0 lab=0}
C {design/bandgap_core.sym} 600 1200 0 0 {name=XCI600}
C {devices/lab_pin.sym} 670 1200 0 0 {name=oi600 lab=vref_i600}
C {devices/lab_pin.sym} 530 1200 0 0 {name=gi600 lab=gdrv_i600}
C {devices/lab_pin.sym} 600 1130 0 0 {name=di600 lab=VDD}
C {devices/lab_pin.sym} 600 1270 0 0 {name=si600 lab=0}
C {design/startup_injector.sym} 900 1200 0 0 {name=XSU600}
C {devices/lab_pin.sym} 830 1180 0 0 {name=sgi600 lab=gdrv_i600}
C {devices/lab_pin.sym} 830 1220 0 0 {name=ssi600 lab=vref_i600}
C {devices/lab_pin.sym} 900 1150 0 0 {name=sui600 lab=VDD}
C {devices/lab_pin.sym} 900 1250 0 0 {name=svi600 lab=0}
C {devices/res.sym} 1200 1200 0 0 {name=RLI600 value=600k}
C {devices/lab_pin.sym} 1200 1170 0 0 {name=rpi600 lab=vref_i600}
C {devices/lab_pin.sym} 1200 1230 0 0 {name=rmi600 lab=0}
C {design/bandgap_core.sym} 600 1500 0 0 {name=XCI500}
C {devices/lab_pin.sym} 670 1500 0 0 {name=oi500 lab=vref_i500}
C {devices/lab_pin.sym} 530 1500 0 0 {name=gi500 lab=gdrv_i500}
C {devices/lab_pin.sym} 600 1430 0 0 {name=di500 lab=VDD}
C {devices/lab_pin.sym} 600 1570 0 0 {name=si500 lab=0}
C {design/startup_injector.sym} 900 1500 0 0 {name=XSU500}
C {devices/lab_pin.sym} 830 1480 0 0 {name=sgi500 lab=gdrv_i500}
C {devices/lab_pin.sym} 830 1520 0 0 {name=ssi500 lab=vref_i500}
C {devices/lab_pin.sym} 900 1450 0 0 {name=sui500 lab=VDD}
C {devices/lab_pin.sym} 900 1550 0 0 {name=svi500 lab=0}
C {devices/res.sym} 1200 1500 0 0 {name=RLI500 value=500k}
C {devices/lab_pin.sym} 1200 1470 0 0 {name=rpi500 lab=vref_i500}
C {devices/lab_pin.sym} 1200 1530 0 0 {name=rmi500 lab=0}
