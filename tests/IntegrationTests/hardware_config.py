"""
Shared hardware configuration for the PDNode-Mini integration tests,
requirements PDNode_DMT-HW-PDNM-RQIT-V100.

Used by all tests in this folder.  Run a test from its subfolder with

    py -3.13 tc_x.py --hwcfg ..

or the whole suite from this folder with

    run-suite -c PDNode_Integration_Suite/PDNode_Integration_Suite.yaml --hwcfg . -r results/suite_reports

Bench, see requirements section "Test setup and acceptance":
    PDNode-Mini under test, supplied with about 18 V.
    Ethernet to the test PC, address PDNODE_IP.
    Isolated CAN bus: PCAN-USB FD / PU2CANFD adapter of the test PC and the
    PDNode as the only nodes, 120 Ohm at the adapter end, the PDNode
    termination on.  The adapter acknowledges the frames of the PDNode.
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

FIXTURE_PSU = False  # controlled PDNode supply PSU1, IT-B05
FIXTURE_DMM = False  # independent voltage check of the USB-A outputs, IT-B08
FIXTURE_ELOAD = False  # electronic load on rear USB-A port ELOAD_USBA_PORT, IT-B18, IT-B19, IT-L01
FIXTURE_PD_SINK = False  # USB PD sink on PD_SINK_PORT, IT-B09, IT-B17
FIXTURE_CAN_SUPPLY = False  # load on the CAN connector supply, IT-C09
FIXTURE_FAULT_INJECTION = False  # switchable short on PD and USB-A outputs, IT-B20 to IT-B22
FIXTURE_USB_STICK = False  # FAT stick for the front USB-A, IT-F06, management USB host mode
FIXTURE_RECOVERY = False  # interrupted installation, IT-F10

# =====================================================================
# PDNODE ADDRESSES
# =====================================================================
PDNODE_IP = "192.168.0.24"
PDNODE_HOSTNAME = "pdnode-mini"  # net.hostname, mDNS name <hostname>.local
PDNODE_MAC = None  # e.g. "02:00:00:12:34:56"; None = not checked
NET_DHCP = 0  # This bench uses the static PDNODE_IP, including after factory reset.
NET_MASK = "255.255.255.0"
NET_GATEWAY = "192.168.0.1"
NET_DNS = "192.168.0.1"
NET_SPEED_MBPS = 100  # negotiated link speed with the switch of the bench
PDNODE_CAN_CHANNEL = "PCAN_USBBUS1"
CAN_NODE_ID = 20
PDNODE_CAN = "CAN::PCAN_USBBUS1::20"  # Classic CAN resource of the driver
PDNODE_CANFD = "CANFD::PCAN_USBBUS1::20"  # CAN FD resource, same adapter
PDNODE_CONSOLE = "COM44"  # serial port of the management USB-C

CAN_NOMINAL_BITRATE = 500000
CAN_DATA_BITRATE = 2000000
CAN_TX_FD = 0  # can.tx_fd of the unit before and after the tests
CAN_TX_BRS = 1  # can.tx_brs before and after the tests
CAN_STATUS_PERIOD_MS = 1000  # can.status_period before and after the tests
CAN_NODE_ID_TEST = 21  # temporary node id of IT-C06
CAN_OTHER_NODE_REQUEST_ID = 0x100 + 22  # request id of a node that does not exist
CAN_TEST_NOMINAL_BITRATE = 250000  # IT-C08, restored to CAN_NOMINAL_BITRATE
CAN_TEST_DATA_BITRATE = 1000000

# Factory settings use CAN node 1 and static IPv4. Verify the defaults
# over CAN before restoring the board configuration and restarting.
PDNODE_CAN_FACTORY = "CAN::PCAN_USBBUS1::1"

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
SUPPLY_CURRENT_LIMIT_A = 3.0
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
PSU_VISA_RESOURCE = "TCPIP::192.168.0.21::INSTR"  # TODO: COM port of the MP711130, e.g. "COM15"
DMM_VISA_RESOURCE = "TCPIP::192.168.0.22::INSTR"
ELOAD_VISA_RESOURCE = "TCPIP::192.168.0.23::INSTR"  # TODO: COM port of the OWON OEL1515, e.g. "COM7"

# =====================================================================
# FIRMWARE IMAGES, IT-F01 to IT-F10
#   FW_IMAGE_NEW  image of a newer version, made by tools/mkimage.py
#   FW_IMAGE_OLD  image of the version on the board, for the return
# =====================================================================
FW_IMAGE_NEW = r"G:\_GitHub\HW_PDNode\tests\IntegrationTests\images\PDNMINI_Firmware_v101.bin"
FW_VERSION_NEW = "1.0.1"
FW_IMAGE_OLD = r"G:\_GitHub\HW_PDNode\tests\IntegrationTests\images\PDNMINI_Firmware_v100.bin"
FACTORY_FW_VERSION = None  # version in the factory slot 3, None = not checked
FW_UPLOAD_TIMEOUT_S = 300
FW_INSTALL_WAIT_S = 180

# =====================================================================
# OUTPUT
# =====================================================================
RESULTS_DIR = r"G:\_GitHub\HW_PDNode\tests\IntegrationTests\results"

# =====================================================================
# OPERATOR INSTRUCTIONS
# =====================================================================
ETHERNET_UNPLUG_INSTRUCTIONS = """
    IT-H02: unplug the Ethernet cable of the PDNode-Mini.
    Watch the link LED of the PDNode and of the switch: both go off.
    Press Enter when the cable is unplugged.
"""
ETHERNET_REPLUG_INSTRUCTIONS = """
    IT-H02: plug the Ethernet cable of the PDNode-Mini in again.
    Press Enter when the link LED is on.
"""
CAN_PEER_STOP_INSTRUCTIONS = """
    IT-C10: stop all traffic of other CAN nodes, the test PC stays silent.
    Press Enter, the test then waits longer than the 3000 ms peer timeout.
"""
CAN_PEER_START_INSTRUCTIONS = """
    IT-C10: start cyclic traffic of a peer node, e.g. PCAN-View with any
    11-bit id that is not 0x100 to 0x27F, one frame every 100 ms.
    Press Enter when the traffic runs.
"""
CAN_BUS_OFF_INSTRUCTIONS = """
    IT-C10: short CANH to CANL at the bus connector while the peer traffic
    runs.  The PDNode goes error passive and bus-off.
    Press Enter when the short is in place.
"""
CAN_BUS_OFF_REMOVE_INSTRUCTIONS = """
    IT-C10: remove the CANH to CANL short.  Keep the peer traffic running.
    Press Enter when the short is removed.
"""
CAN_TERMINATION_INSTRUCTIONS = """
    IT-C09: the PDNode termination is off.  Measure CANH to CANL at the
    unpowered bus connector: about 120 Ohm with the adapter termination
    only.  Press Y if the reading matches, N if not.
"""
PD_SINK_ATTACH_INSTRUCTIONS = f"""
    IT-B09: connect the PD sink to PD port {PD_SINK_PORT}, requesting the
    fixed {PD_SINK_FIXED_V} V contract.  Press Enter when it is connected.
"""
PD_SINK_FLIP_INSTRUCTIONS = """
    IT-B09: unplug the PD sink, turn the USB-C plug by 180 degrees and
    plug it in again.  Press Enter when it is connected.
"""
PD_SINK_PPS_INSTRUCTIONS = """
    IT-B09: switch the sink to a PPS request inside the PPS object of the
    port.  Press Enter when the sink requests PPS.
"""
PD_SINK_DETACH_INSTRUCTIONS = """
    IT-B09: unplug the PD sink.  Press Enter when it is unplugged.
"""
PD_FAULT_INSTRUCTIONS = f"""
    IT-B20: apply the short of the fault fixture to PD port {PD_SINK_PORT}
    for about one second, then remove it.  Press Enter when it is removed.
"""
USBA_FAULT_INSTRUCTIONS = f"""
    IT-B20: apply the short of the fault fixture to the rear USB-A port
    {ELOAD_USBA_PORT} for about one second, then remove it.
    Press Enter when it is removed.
"""
USB_HOST_REMOVE_INSTRUCTIONS = """
    Management USB: unplug the USB-C cable from the test PC, then insert
    the FAT memory stick into the front USB-A connector.
    Press Enter when the stick is inserted.
"""
USB_HOST_REATTACH_INSTRUCTIONS = """
    Management USB: remove the memory stick and plug the management USB-C
    cable into the test PC again.  Press Enter when it is plugged in.
"""
USB_STICK_UPDATE_INSTRUCTIONS = f"""
    IT-F06: copy {FW_IMAGE_NEW} as PDNMINI_Firmware_v101.bin into the root
    folder of the FAT stick.  Unplug the management USB-C cable, insert the
    stick into the front USB-A connector.  The PDNode installs the image
    and restarts.  Remove the stick, plug the management USB-C cable in
    again and press Enter.
"""
INTERRUPTED_INSTALL_INSTRUCTIONS = f"""
    IT-F10: the installation of {FW_IMAGE_NEW} has started.  Cut the supply
    of the PDNode within two seconds, wait five seconds, switch it on
    again.  Press Enter when the supply is on.
"""
HB_LED_INSTRUCTIONS = """
    IT-T12: watch the heartbeat LED during test tim2: off, half and full
    brightness for one second each, then off.
    Press Y if it behaved so, N if not.
"""
MSC_INSTRUCTIONS = """
    IT-T11: unplug the management USB-C cable, insert the FAT stick into
    the front USB-A connector, wait five seconds, plug the management
    USB-C cable in again.  Press Enter when it is plugged in.
"""
