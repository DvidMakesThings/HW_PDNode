"""
Shared hardware configuration for the PDNode-Mini integration tests,
requirements PDNode_DMT-HW-PDNM-RQIT-V100.

Used by all tests in this folder.  Run a test from its subfolder with

    python3 tc_x.py --hwcfg ..

or the whole suite from this folder with

    run-suite -c PDNode_Integration_Suite/PDNode_Integration_Suite.yaml --hwcfg . -r results/suite_reports

Bench, see requirements section "Test setup and acceptance":
    PDNode-Mini under test, supplied with about 18 V.
    Ethernet to the test PC, address PDNODE_IP.
    Isolated CAN bus: PCAN-USB FD / PU2CANFD adapter of the test PC and the
    PDNode as the only nodes, 120 Ohm at the adapter end, the PDNode
    termination on.  The adapter acknowledges the frames of the PDNode.
    On Linux, bring up SocketCAN before testing. For a stopped adapter:
        sudo ip link set can0 down
        sudo ip link set can0 type can tq 25 prop-seg 31 phase-seg1 32 phase-seg2 16 sjw 16 \
            dtq 25 dprop-seg 7 dphase-seg1 7 dphase-seg2 5 dsjw 5 fd on
        sudo ip link set can0 up
    (500 kbit/s / 2 Mbit/s, sample points 80 % / 75 %, the PCAN timing of
    Windows; 'bitrate 500000' alone gives the kernel's 87.5 %.)  The PDNode
    driver sets this timing itself when it opens can0 with sudo rights.
    IT-C08 (dedicated test board) switches can0 to other bit rates with
    'sudo -n ip link'; run as root or allow it without a password, e.g. in
    /etc/sudoers.d/utfw-can:
        <user> ALL=(root) NOPASSWD: /usr/sbin/ip link set can0 *
    Management USB-C of the PDNode to the test PC: serial console
    PDNODE_CONSOLE.
    All loads off and the CAN connector supply off before the start.

Test gates:
    Tests and steps that need a fixture, an operator or a dedicated test
    board are switched with the flags below.  A step that is switched off
    is not part of the run; the requirement is then not covered by that
    run.  The DEV configuration permits history erasure, factory resets
    and manufacturing writes on the dedicated Mini.

    DEDICATED_TEST_BOARD  restarts, credential changes, CAN bit-rate change,
                          history erasure, firmware staging and replacement
    MFG_WRITES_ALLOWED    mfg hwrev / mfg calstore, overwrites factory data
    FACTORY_RESET_ALLOWED sys.factory_reset, network and CAN settings go to
                          their defaults; the address must stay reachable
    OPERATOR_STEPS        manual actions with a confirmation on the console
    FIXTURE_*             equipment of the requirement cases

Secrets:
    Passwords and SNMP communities are read from here only.  The driver
    writes them to no report: secret parameters are logged as ***, the
    console shows passwd / testmode commands without their arguments.
"""

import sys
from pathlib import Path

_TEST_DIR = Path(__file__).resolve().parent

# =====================================================================
# SETUP LABEL
#   Name of the test bench, written into the test environment of the
#   report. The tests run on the DEV bench: Multicomp Pro MP711130 PSU,
#   Rigol DM858x DMM, OWON OEL1515 load on a USB virtual COM port.
# =====================================================================
ATS_SETUP = "DEV"

# =====================================================================
# BEHAVIOUR
# =====================================================================
# Fail on all unexpected results, including a wrong error code or a failed
# loop iteration. Only explicit MUST FAIL actions use negative_test=True
# with stop_on_failure=False at the call site.
STOP_ON_FAILURE = True
REQ_STOP = STOP_ON_FAILURE

# =====================================================================
# TEST GATES
# =====================================================================
DEDICATED_TEST_BOARD = True
MFG_WRITES_ALLOWED = True
FACTORY_RESET_ALLOWED = True
OPERATOR_STEPS = False
LONG_TESTS = True  # session idle timeout of 900 s, CAN transfer of a whole image
WEB_SESSION_IDLE_TEST = False  # IT-H05 only. Enable with LONG_TESTS for the 905 s idle check.

CONSOLE_CONNECTED = True  # management USB-C to the test PC
CAN_FD_CAPABLE = True  # adapter and bus support CAN FD
HW_TEST_FIRMWARE = True  # hardware-test image programmed, enables testmode in 06 and 11

FIXTURE_PSU = True  # MP711130 supplies the PDNode, switched on at every test start, IT-B05
FIXTURE_DMM = True  # DM858E in series in the PDNode supply (3 A input): supply current, IT-B05
FIXTURE_DMM_USBA = False  # DMM voltage check of the USB-A output, IT-B08. The DMM is wired for supply current.
FIXTURE_ELOAD = False  # electronic load on rear USB-A port ELOAD_USBA_PORT, IT-B18, IT-B19, IT-L01
FIXTURE_PD_SINK = False  # USB PD sink on PD_SINK_PORT, IT-B09, IT-B17
FIXTURE_CAN_SUPPLY = False  # load on the CAN connector supply, IT-C09
FIXTURE_FAULT_INJECTION = False  # switchable short on PD and USB-A outputs, IT-B20 to IT-B22
FIXTURE_USB_STICK = False  # FAT stick for the front USB-A, IT-F06, management USB host mode
FIXTURE_RECOVERY = False  # interrupted installation, IT-F10

# =====================================================================
# PDNODE ADDRESSES
# =====================================================================
PDNODE_IP = "10.10.10.24"
PDNODE_HOSTNAME = "pdnode-mini"  # net.hostname, mDNS name <hostname>.local
PDNODE_MAC = None  # e.g. "02:00:00:12:34:56"; None = not checked
NET_DHCP = 0  # This bench uses the static PDNODE_IP, including after factory reset.
NET_MASK = "255.255.255.0"
NET_GATEWAY = "10.10.10.1"
NET_DNS = "10.10.10.1"
NET_SPEED_MBPS = 100  # negotiated link speed with the switch of the bench
CAN_NODE_ID = 20
if sys.platform == "linux":
    PDNODE_CAN_CHANNEL = "can0"
    _CAN_BACKEND = "socketcan"
    PDNODE_CONSOLE = "/dev/serial/by-id/usb-DMT-Hardware_PDNode-Mini_000000000001-if00"
else:
    PDNODE_CAN_CHANNEL = "PCAN_USBBUS1"
    _CAN_BACKEND = "pcan"
    PDNODE_CONSOLE = "COM44"

PDNODE_CAN = f"CAN::{PDNODE_CAN_CHANNEL}::{CAN_NODE_ID}::{_CAN_BACKEND}"
PDNODE_CANFD = f"CANFD::{PDNODE_CAN_CHANNEL}::{CAN_NODE_ID}::{_CAN_BACKEND}"

CAN_NOMINAL_BITRATE = 500000
CAN_DATA_BITRATE = 2000000
CAN_TX_FD = 0  # can.tx_fd of the unit before and after the tests
CAN_TX_BRS = 1  # can.tx_brs before and after the tests
CAN_STATUS_PERIOD_MS = 1000  # can.status_period before and after the tests
CAN_NODE_ID_TEST = 21  # temporary node id of IT-C06
CAN_OTHER_NODE_REQUEST_ID = 0x100 + 22  # request id of a node that does not exist
CAN_TEST_NOMINAL_BITRATE = 250000  # IT-C08, restored to CAN_NOMINAL_BITRATE
CAN_TEST_DATA_BITRATE = 1000000
CAN_SAMPLE_POINT = 0.80  # adapter timing on SocketCAN, as the PCAN timing on Windows
CAN_DATA_SAMPLE_POINT = 0.75

# Factory settings use CAN node 1 and static IPv4. Verify the defaults
# over CAN before restoring the board configuration and restarting.
PDNODE_CAN_FACTORY = f"CAN::{PDNODE_CAN_CHANNEL}::1::{_CAN_BACKEND}"
PDNODE_FACTORY_IP = "10.10.0.26"  # CFG_NET_STATIC_IP_DEFAULT of the firmware

# =====================================================================
# CREDENTIALS (redacted in the reports)
# =====================================================================
SNMP_COMMUNITY_RO = "public"
SNMP_COMMUNITY_RW = "private"
SNMP_COMMUNITY_RO_TEST = "it-read-7"  # IT-S07, restored afterwards
SNMP_COMMUNITY_RW_TEST = "it-write-7"
WEB_PASSWORD = "it-bench-pass-1"  # password set by the auth tests, 8..63 characters
WEB_PASSWORD_CURRENT = WEB_PASSWORD  # IT-H07 set the bench password. Use None on an unprovisioned board.
WEB_PASSWORD_CHANGED = "it-bench-pass-2"  # IT-H07 change, set back to WEB_PASSWORD
TESTMODE_ACTIVATION = "PDNM-HARDWARE-TEST"
AUTH_THROTTLE_WAIT_MS = 2500  # CFG_AUTH_FAIL_DELAY_MS is 2000 ms after a wrong password.

# =====================================================================
# BOARD CONFIGURATION RESTORED AFTER WRITE TESTS
#   Values the tests write back after changing them, the normal
#   configuration of the test board.
# =====================================================================
BOARD_LABEL = ""
BOARD_PD_NAMES = ["", "", "", ""]
BOARD_USBA_NAMES = ["", ""]
BOARD_USBA_VOLTAGE_HIGH_MV = 5500
BOARD_USBA_VOLTAGE_LOW_MV = 4500
BOARD_USBA_CURRENT_HIGH_MA = 700
BOARD_USBA_CURRENT_LOW_MA = -50
BOARD_USBA_ALERT_ENABLE = 3
# PAC1720 measurement codes of the board (firmware defaults)
BOARD_USBA_CURRENT_SAMPLE_TIME = 5
BOARD_USBA_CURRENT_AVERAGING = 0
BOARD_USBA_CURRENT_RANGE = 3
BOARD_USBA_VOLTAGE_SAMPLE_TIME = 2
BOARD_USBA_VOLTAGE_AVERAGING = 0

# Written over PDNODE_CAN_FACTORY after a factory reset, in this order; the
# node id comes last because the CAN link follows it.
RESTORE_AFTER_FACTORY = [
    ("net.dhcp", NET_DHCP),
    ("net.ip", PDNODE_IP),
    ("net.mask", NET_MASK),
    ("net.gateway", NET_GATEWAY),
    ("net.dns", NET_DNS),
    ("net.hostname", PDNODE_HOSTNAME),
    ("snmp.community_ro", SNMP_COMMUNITY_RO),
    ("snmp.community_rw", SNMP_COMMUNITY_RW),
    ("can.status_period", CAN_STATUS_PERIOD_MS),
    ("can.tx_fd", CAN_TX_FD),
    ("can.tx_brs", CAN_TX_BRS),
    ("sys.label", BOARD_LABEL),
    ("pd.startup.1", 0),
    ("pd.startup.2", 0),
    ("pd.startup.3", 0),
    ("pd.startup.4", 0),
    ("usba.startup.1", 0),
    ("usba.startup.2", 0),
    ("can.node_id", CAN_NODE_ID),
]

# =====================================================================
# EXPECTED IDENTITY
# =====================================================================
PRODUCT_NAME = "PDNode-Mini"
VENDOR_NAME = "DMT-Hardware"
EXPECTED_FW_VERSION = "1.0.2"
EXPECTED_HW_VERSION = "1.0.0"
SNMP_SYS_OBJECT_ID = "1.3.6.1.4.1.68013.1"

# =====================================================================
# MEASUREMENT AND TIMING
# =====================================================================
SUPPLY_NOMINAL_V = 18.0
SUPPLY_MIN_V = 16.0  # health flag vin_under below
SUPPLY_MAX_V = 21.0  # health flag vin_over above
SUPPLY_TOLERANCE_V = 0.3  # in.voltage against the PSU setting
SUPPLY_CURRENT_LIMIT_A = 1.0
SUPPLY_SETTLE_MS = 3600  # after a PSU voltage change: step down takes 2..3 s, then two measurement cycles
PSU_CHANNEL = 1
USBA_NOMINAL_V = 5.0
USBA_TOLERANCE_V = 0.25
MEAS_SETTLE_MS = 600  # more than two 250 ms measurement cycles
BOOT_WAIT_S = 60
PD_CONTRACT_TIMEOUT_S = 25

# =====================================================================
# PORTS OF THE FIXTURES
# =====================================================================
P05_PD_PORT = 1  # PD port switched on for the unavailable-value case IT-P05
PD_PROFILE_PORT = 4  # PD port used for profile and protection tests
PD_SINK_PORT = 3
PD_SINK_FIXED_V = 12.0  # fixed contract requested by the sink
PD_SINK_PPS_MAX_V = 11.0  # PPS object offered for the PPS contract
ELOAD_USBA_PORT = "USBA1"
ELOAD_CURRENT_A = 0.5
USBA_LIMIT_CURRENT_HIGH_A = 0.3  # IT-B19, below ELOAD_CURRENT_A
CAN_SUPPLY_MIN_A = 0.01  # current of the CAN supply fixture

# =====================================================================
# INSTRUMENTS
# =====================================================================
if sys.platform == "linux":
    PSU_VISA_RESOURCE = "/dev/serial/by-id/usb-1a86_USB_Serial-if00-port0"  # MP711130
    ELOAD_VISA_RESOURCE = None  # ls /dev/serial/by-id/ name of the OWON OEL1515, not connected yet
else:
    PSU_VISA_RESOURCE = "TCPIP::10.10.10.21::INSTR"
    ELOAD_VISA_RESOURCE = "TCPIP::10.10.10.23::INSTR"
DMM_VISA_RESOURCE = "TCPIP::10.10.10.51::INSTR"

# =====================================================================
# FIRMWARE IMAGES, IT-F01 to IT-F10
#   FW_IMAGE_NEW  image of another version, made by tools/mkimage.py
#   FW_IMAGE_OLD  image of the version on the board, for the return
# =====================================================================
FW_IMAGE_NEW = str(_TEST_DIR / "images" / "PDNMINI_Firmware_v101.bin")
FW_VERSION_NEW = "1.0.1"
FW_IMAGE_OLD = str(_TEST_DIR / "images" / "PDNMINI_Firmware_v102.bin")
FW_UPLOAD_TIMEOUT_S = 300
FW_INSTALL_WAIT_S = 180

# =====================================================================
# OUTPUT
# =====================================================================
RESULTS_DIR = str(_TEST_DIR / "results")
