"""
Shared hardware configuration for the PDNode-Mini unit tests.

Run a test from its subfolder with

    python3 tc_x.py --hwcfg ..

Bench:
    Supply and supply current:
        MP711130 V+ -> PDNode V+
        PDNode V- -> MP711130 V-
    The MP711130 supplies the PDNode with 18 V, current limit 5 A.

    PD load path:
        PDNode PD port PD_LOAD_PORT -> FNIRSI FNB-C2 -> PD trigger module
        set to a fixed 12 V / 3 A request -> OWON OEL1515

    Serial ports on Linux:
        The MP711130 and the OEL1515 both use a CH340 adapter without a USB
        serial number, so /dev/serial/by-id/usb-1a86_USB_Serial-if00-port0
        names only the adapter enumerated last.  Both instruments are
        addressed by their USB port with /dev/serial/by-path instead.
        Moving a cable to another USB port changes the path.
"""

import sys

# =====================================================================
# SETUP LABEL
# =====================================================================
ATS_SETUP = "DEV"

# =====================================================================
# BEHAVIOUR
# =====================================================================
STOP_ON_FAILURE = True

# =====================================================================
# PDNODE
# =====================================================================
PDNODE_IP = "10.10.10.24"
WEB_PASSWORD_CURRENT = "it-bench-pass-1"  # None on an unprovisioned board
BOOT_WAIT_S = 60
PD_CONTRACT_TIMEOUT_S = 25

# =====================================================================
# SUPPLY
# =====================================================================
PSU_CHANNEL = 1
SUPPLY_NOMINAL_V = 18.0
SUPPLY_CURRENT_LIMIT_A = 5.0
SUPPLY_SETTLE_S = 1.0

# =====================================================================
# PD LOAD PATH
# =====================================================================
PD_LOAD_PORT = 1  # PD port with the FNB-C2, trigger module and OEL1515
PD_TRIGGER_V = 12.0  # fixed contract requested by the trigger module
# VBUS measured by the PDNode, PD source tolerance of a 12 V fixed contract
VBUS_MIN_V = 11.4
VBUS_MAX_V = 12.6
# VBUS at the OEL1515, behind the trigger module and the cables
LOAD_VBUS_MIN_V = 11.0
LOAD_VBUS_MAX_V = 12.6
LOAD_VBUS_OFF_MAX_V = 1.0  # PD port switched off
LOAD_SETTLE_S = 1.0  # after a new load setpoint
FAULT_STATE_NONE = 0  # pd.fault_state: no fault recovery action
# Current sense shunt of the PD port, CFG_PD_SHUNT_UOHM, R93 SMS-R012-1.0
# 1 %. Expected drop = load current x PD_SHUNT_MOHM. 24.6 mV measured at 2 A
# on TP807/TP808 without a second ground connection.
PD_SHUNT_MOHM = 12.0
PD_SHUNT_DROP_REL_TOL = 0.03
PD_SHUNT_DROP_ABS_TOL_MV = 0.1

# =====================================================================
# OEL1515 ACCURACY
# =====================================================================
LOAD_READBACK_TOL_A = 0.01  # OEL1515 measured against its own setpoint
LOAD_CURRENT_REL_TOL = 0.002  # plus the absolute tolerance above
LOAD_OFF_CURRENT_MAX_A = 0.01  # OEL1515 current with the input off

# =====================================================================
# INSTRUMENTS
# =====================================================================
if sys.platform == "linux":
    PSU_VISA_RESOURCE = "/dev/serial/by-path/pci-0000:0f:00.3-usb-0:1.1:1.0-port0"  # MP711130
    ELOAD_VISA_RESOURCE = "/dev/serial/by-path/pci-0000:04:00.0-usb-0:1:1.0-port0"  # OEL1515
else:
    PSU_VISA_RESOURCE = "TCPIP::10.10.10.21::INSTR"
    ELOAD_VISA_RESOURCE = "TCPIP::10.10.10.23::INSTR"
ELOAD_BAUDRATE = 115200  # set on the OEL1515 front panel, driver default is 9600
DMM_VISA_RESOURCE = "TCPIP::10.10.10.51::INSTR"  # DM858E, on TP807/TP808 (ISENS+/ISENS- of PD port 1)
DMM_SHUNT_RANGE = "0.2"  # DM858E 200 mV DC range for the shunt drop
USBPD_RESOURCE = "AUTO"  # FNB-C2 HID/PC port, the only meter attached

# =====================================================================
# FNB-C2 ACCURACY AND SAMPLE RATE
# =====================================================================
USBPD_SAMPLES_PER_S = 65  # about 16 hidraw reports of 4 samples per second on this bench
USBPD_CURRENT_TOL_A = 0.01  # FNB-C2 IBUS against the load setpoint, absolute part
USBPD_CURRENT_REL_TOL = 0.02  # FNB-C2 IBUS against the load setpoint, relative part
USBPD_IDLE_CURRENT_MAX_A = 0.05  # load off: trigger module supply only
