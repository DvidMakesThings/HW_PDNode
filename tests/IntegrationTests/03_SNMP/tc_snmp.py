#!/usr/bin/env python3

import sys

from UTFW.core import (
    MeasurementBuffer,
    STE,
    LTE,
    Act,
    run_test_with_teardown,
    get_hwconfig,
)
from UTFW.instr.PDU_PDNode import pdnode_mini as PDU
from UTFW.instr.PSU_MP711130 import mp711130 as PSU1

_hw = get_hwconfig()

# ==========================================================================
# TEST PARAMETERS
# ==========================================================================

PREFIX = "1.3.6.1.4.1.68013.1"
SNMP_VERSIONS = ["1", "2c"]

# IT-S02: least number of objects of a walk of the product tree
MIN_PRODUCT_OBJECTS = 300

# IT-S04: repetitions that do not fit into 484 bytes, the agent cuts the
# answer short
BULK_LARGE_REPETITIONS = 60

# IT-S07: malformed messages the agent must drop without an answer
MALFORMED_PACKETS = [
    "30 82 FF FF 02 01 01",
    "30 03 02 01",
    "A0 00",
    "30 0C 02 01 01 04 06 70 75 62 6C 69 63",
]

# ==========================================================================
# MEASUREMENT BUFFER (auto-populated, do not modify)
# ==========================================================================

buf = MeasurementBuffer()


class tc_snmp:
    """PDNode-Mini Integration Tests - SNMP Agent.

    Test objective:
        Verify the SNMPv1 / SNMPv2c agent on UDP port 161: the MIB-II system
        group, the types of the product objects, GetNext ordering, GetBulk,
        Set with several bindings, the error codes of v1 and v2c and the
        handling of the communities and of the agent switch.

        NOTE: Changing the communities and switching the agent off are
        credential changes: IT-S07 runs these parts only on a dedicated
        test board.  The malformed packets of IT-S07 always run.

    Major steps:
         1  IT-S01: system group in v1 and v2c
         2  IT-S01: sys.uptime same over SNMP and web
         3  IT-S02: walk of the product tree, types, hidden objects
         4  IT-S02: secrets, actions and excluded objects hidden
         5  IT-S03: GetNext before, inside and after the tree
         6  IT-S04: GetBulk against walks, message limit, v1 bulk
            dropped
         7  IT-S05: Set with several bindings, failing binding
         8  IT-S06: read and write errors in v2c and v1
         9  IT-S07: malformed packets dropped
        10  IT-S07: unknown community and read-community writes dropped
        11  IT-S07: communities and agent switch, only on a dedicated
            test board

    Expected results:
        - Step 1, 2: sysDescr with the product, sysObjectID 1.3.6.1.4.1.68013.1,
          sysUpTime counting, sysName = host name
        - Step 3, 4: INTEGER, Gauge32, OCTET STRING, IpAddress by type; no
          secret, action or excluded object; increasing OIDs
        - Step 5: next readable object, end of the MIB view at the end
        - Step 6: bulk columns equal the walks, a large request cut short
          to fit 484 bytes, no answer to a v1 bulk
        - Step 7: bindings applied in order, error-index of the failing
          one, earlier bindings kept, later ones skipped
        - Step 8: noSuchObject, noSuchInstance, notWritable, wrongType,
          wrongValue in v2c; noSuchName and badValue in v1
        - Step 9 to 11: no answer to malformed packets, unknown communities and
          writes with the read community; silent while disabled

    Verifies:
        IT-S01, IT-S02, IT-S03, IT-S04, IT-S05, IT-S06, IT-S07

    Test setup:
        PDNode on Ethernet, SNMP agent on, communities as configured.

    Run:
        py -3.13 tc_snmp.py --hwcfg ..
    """

    def __init__(self):
        pass

    def pre(self):
        return [
            STE(
                PSU1.connect(
                    name="Connect PSU",
                    visa_resource=_hw.PSU_VISA_RESOURCE,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                    run_if=_hw.FIXTURE_PSU,
                    skip_reason=(
                        "The board is not supplied by the controllable bench "
                        "power supply."
                    ),
                ),
                PSU1.set_voltage(
                    name="PSU at the nominal supply voltage",
                    visa_resource=_hw.PSU_VISA_RESOURCE,
                    channel=_hw.PSU_CHANNEL,
                    voltage=_hw.SUPPLY_NOMINAL_V,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                    run_if=_hw.FIXTURE_PSU,
                    skip_reason=(
                        "The board is not supplied by the controllable bench "
                        "power supply."
                    ),
                ),
                PSU1.set_current(
                    name="PSU current limit",
                    visa_resource=_hw.PSU_VISA_RESOURCE,
                    channel=_hw.PSU_CHANNEL,
                    current=_hw.SUPPLY_CURRENT_LIMIT_A,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                    run_if=_hw.FIXTURE_PSU,
                    skip_reason=(
                        "The board is not supplied by the controllable bench "
                        "power supply."
                    ),
                ),
                PSU1.enable_output(
                    name="PSU output on",
                    visa_resource=_hw.PSU_VISA_RESOURCE,
                    channel=_hw.PSU_CHANNEL,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                    run_if=_hw.FIXTURE_PSU,
                    skip_reason=(
                        "The board is not supplied by the controllable bench "
                        "power supply."
                    ),
                ),
                PDU.wait_ready(
                    name="PDNode ready after power-on",
                    visa_resource=_hw.PDNODE_IP,
                    timeout_s=_hw.BOOT_WAIT_S,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                    run_if=_hw.FIXTURE_PSU,
                    skip_reason=(
                        "The board is not supplied by the controllable bench "
                        "power supply."
                    ),
                ),
                PDU.connect(
                    name="Connect PDNode web API and SNMP",
                    visa_resource=_hw.PDNODE_IP,
                    snmp_community_ro=_hw.SNMP_COMMUNITY_RO,
                    snmp_community_rw=_hw.SNMP_COMMUNITY_RW,
                    password=_hw.WEB_PASSWORD_CURRENT,
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.write_param(
                    name="SNMP agent on",
                    visa_resource=_hw.PDNODE_IP,
                    param="snmp.enable",
                    value=1,
                    interface="web",
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.identify(
                    name="Identify over SNMP",
                    visa_resource=_hw.PDNODE_IP,
                    expected=_hw.PRODUCT_NAME,
                    interface="snmp",
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                name="Preconditions: PDNode on web API and SNMP",
            ),
        ]

    def setup(self):
        v = LTE.var()
        return [
            # =============================================================
            # STEP 1: IT-S01: system group in v1 and v2c
            # Verifies: IT-S01
            # =============================================================
            LTE(
                Act(
                    PDU.snmp_get,
                    name="IT-S01: v{v} sysDescr names the product",
                    visa_resource=_hw.PDNODE_IP,
                    oid="sysDescr",
                    expected_contains=_hw.PRODUCT_NAME,
                    version=v,
                ),
                Act(
                    PDU.snmp_get,
                    name="IT-S01: v{v} sysObjectID is the enterprise root",
                    visa_resource=_hw.PDNODE_IP,
                    oid="sysObjectID",
                    expected=_hw.SNMP_SYS_OBJECT_ID,
                    version=v,
                ),
                Act(
                    PDU.snmp_get,
                    name="IT-S01: v{v} sysUpTime in hundredths of a second",
                    visa_resource=_hw.PDNODE_IP,
                    oid="sysUpTime",
                    min_val=100,
                    version=v,
                ),
                Act(
                    PDU.snmp_get,
                    name="IT-S01: v{v} sysName is the host name",
                    visa_resource=_hw.PDNODE_IP,
                    oid="sysName",
                    expected=_hw.PDNODE_HOSTNAME,
                    version=v,
                ),
                over=SNMP_VERSIONS,
                name="IT-S01: system group in v1 and v2c",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 2: IT-S01: sys.uptime same over SNMP and web
            # Verifies: IT-S01
            # =============================================================
            PDU.compare_interfaces(
                name="IT-S01: sys.uptime same over SNMP and web",
                visa_resource=_hw.PDNODE_IP,
                param="sys.uptime",
                interfaces=["web", "snmp"],
                tolerance=2,
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 3: IT-S02: walk of the product tree, types, hidden objects
            # Verifies: IT-S02
            # =============================================================
            LTE(
                Act(
                    PDU.snmp_walk,
                    name="IT-S02: v{v} walk of the product tree, types checked",
                    visa_resource=_hw.PDNODE_IP,
                    subtree=PREFIX,
                    check_types=True,
                    min_count=MIN_PRODUCT_OBJECTS,
                    version=v,
                ),
                over=SNMP_VERSIONS,
                name="IT-S02: walk of the product tree, types, hidden objects",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 4: IT-S02: secrets, actions and excluded objects hidden
            # Verifies: IT-S02
            # =============================================================
            STE(
                PDU.snmp_get(
                    name="IT-S02: secret snmp.community_ro is hidden",
                    visa_resource=_hw.PDNODE_IP,
                    oid=".8.1.0",
                    expect_error="noSuchObject",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.snmp_get(
                    name="IT-S02: action sys.save is hidden",
                    visa_resource=_hw.PDNODE_IP,
                    oid=".1.11.0",
                    expect_error="noSuchObject",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.snmp_get(
                    name="IT-S02: excluded cal.gain.1 is not in the MIB",
                    visa_resource=_hw.PDNODE_IP,
                    oid=".10.4.1",
                    expect_error="noSuchObject",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.snmp_get(
                    name="IT-S02: excluded sys.task_name.1 is not in the MIB",
                    visa_resource=_hw.PDNODE_IP,
                    oid=".1.23.1",
                    expect_error="noSuchObject",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-S02: secrets, actions and excluded objects hidden",
            ),
            # =============================================================
            # STEP 5: IT-S03: GetNext before, inside and after the tree
            # Verifies: IT-S03
            # =============================================================
            STE(
                PDU.snmp_get(
                    name="IT-S03: GetNext before the tree returns sys.name",
                    visa_resource=_hw.PDNODE_IP,
                    oid="1.3.6.1.4.1.68013",
                    getnext=True,
                    expected_oid="sys.name",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.snmp_get(
                    name="IT-S03: GetNext inside the tree returns in.current",
                    visa_resource=_hw.PDNODE_IP,
                    oid="in.voltage",
                    getnext=True,
                    expected_oid="in.current",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.snmp_get(
                    name="IT-S03: GetNext from sysUpTime returns sysName",
                    visa_resource=_hw.PDNODE_IP,
                    oid="sysUpTime",
                    getnext=True,
                    expected_oid="sysName",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.snmp_get(
                    name="IT-S03: v2c GetNext after the tree returns endOfMibView",
                    visa_resource=_hw.PDNODE_IP,
                    oid="1.3.6.1.4.1.68014",
                    getnext=True,
                    expect_error="endOfMibView",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.snmp_get(
                    name="IT-S03: v1 GetNext after the tree returns noSuchName",
                    visa_resource=_hw.PDNODE_IP,
                    oid="1.3.6.1.4.1.68014",
                    getnext=True,
                    version="1",
                    expect_error="noSuchName",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-S03: GetNext before, inside and after the tree",
            ),
            # =============================================================
            # STEP 6: IT-S04: GetBulk against walks, message limit, v1 bulk dropped
            # Verifies: IT-S04
            # =============================================================
            STE(
                PDU.snmp_bulk(
                    name="IT-S04: one non-repeater and two columns against walks",
                    visa_resource=_hw.PDNODE_IP,
                    oids=["sysUpTime", ".3.2", ".4.2"],
                    non_repeaters=1,
                    max_repetitions=4,
                    compare_walk=True,
                    store_to=buf["S04_BULK"],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.snmp_bulk(
                    name="IT-S04: large request cut short within 484 bytes, equal to the walk",
                    visa_resource=_hw.PDNODE_IP,
                    oids=[".1"],
                    max_repetitions=BULK_LARGE_REPETITIONS,
                    compare_walk=True,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.snmp_bulk(
                    name="IT-S04: v1 GetBulk dropped without an answer",
                    visa_resource=_hw.PDNODE_IP,
                    oids=[".2"],
                    version="1",
                    compare_walk=False,
                    expect_error="timeout",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-S04: GetBulk against walks, message limit, v1 bulk dropped",
            ),
            # =============================================================
            # STEP 7: IT-S05: Set with several bindings, failing binding
            # Verifies: IT-S05
            # =============================================================
            STE(
                PDU.snmp_set(
                    name="IT-S05: two bindings applied",
                    visa_resource=_hw.PDNODE_IP,
                    bindings=[
                        ("sys.label", None, "IT-S05 one"),
                        ("pd.name.1", None, "IT-S05-PD1"),
                    ],
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_value(
                    name="IT-S05: first binding over web",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="sys.label=IT-S05 one",
                    interface="web",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_value(
                    name="IT-S05: second binding over web",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="pd.name.1=IT-S05-PD1",
                    interface="web",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.snmp_set(
                    name="IT-S05: second of three bindings fails with index 2",
                    visa_resource=_hw.PDNODE_IP,
                    bindings=[
                        ("sys.label", None, "IT-S05 two"),
                        ("can.node_id", None, 200),
                        ("pd.name.1", None, "IT-S05-skipped"),
                    ],
                    expect_error="wrongValue",
                    expect_error_index=2,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_value(
                    name="IT-S05: earlier binding kept",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="sys.label=IT-S05 two",
                    interface="web",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_value(
                    name="IT-S05: failing binding unchanged",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="can.node_id=" + str(_hw.CAN_NODE_ID),
                    interface="web",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_value(
                    name="IT-S05: later binding skipped",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="pd.name.1=IT-S05-PD1",
                    interface="web",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.write_params(
                    name="IT-S05: restore label and name",
                    visa_resource=_hw.PDNODE_IP,
                    values=[
                        ("sys.label", _hw.BOARD_LABEL),
                        ("pd.name.1", _hw.BOARD_PD_NAMES[0]),
                    ],
                    interface="web",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-S05: Set with several bindings, failing binding",
            ),
            # =============================================================
            # STEP 8: IT-S06: read and write errors in v2c and v1
            # Verifies: IT-S06
            # =============================================================
            STE(
                PDU.snmp_get(
                    name="IT-S06: v2c unknown object noSuchObject",
                    visa_resource=_hw.PDNODE_IP,
                    oid=".99.1.0",
                    expect_error="noSuchObject",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.snmp_get(
                    name="IT-S06: v2c bad instance noSuchInstance",
                    visa_resource=_hw.PDNODE_IP,
                    oid=".3.2.9",
                    expect_error="noSuchInstance",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.snmp_set(
                    name="IT-S06: v2c read-only write notWritable",
                    visa_resource=_hw.PDNODE_IP,
                    oid="sys.uptime",
                    value=5,
                    expect_error="notWritable",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.snmp_set(
                    name="IT-S06: v2c wrong type wrongType",
                    visa_resource=_hw.PDNODE_IP,
                    oid="pd.enable.1",
                    value="on",
                    value_type="s",
                    expect_error="wrongType",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.snmp_set(
                    name="IT-S06: v2c invalid value wrongValue",
                    visa_resource=_hw.PDNODE_IP,
                    oid="can.node_id",
                    value=200,
                    expect_error="wrongValue",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.snmp_get(
                    name="IT-S06: v1 unknown object noSuchName",
                    visa_resource=_hw.PDNODE_IP,
                    oid=".99.1.0",
                    version="1",
                    expect_error="noSuchName",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.snmp_get(
                    name="IT-S06: v1 bad instance noSuchName",
                    visa_resource=_hw.PDNODE_IP,
                    oid=".3.2.9",
                    version="1",
                    expect_error="noSuchName",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.snmp_set(
                    name="IT-S06: v1 read-only write noSuchName",
                    visa_resource=_hw.PDNODE_IP,
                    oid="sys.uptime",
                    value=5,
                    version="1",
                    expect_error="noSuchName",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.snmp_set(
                    name="IT-S06: v1 wrong type badValue",
                    visa_resource=_hw.PDNODE_IP,
                    oid="pd.enable.1",
                    value="on",
                    value_type="s",
                    version="1",
                    expect_error="badValue",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.snmp_set(
                    name="IT-S06: v1 invalid value badValue",
                    visa_resource=_hw.PDNODE_IP,
                    oid="can.node_id",
                    value=200,
                    version="1",
                    expect_error="badValue",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-S06: read and write errors in v2c and v1",
            ),
            # =============================================================
            # STEP 9: IT-S07: malformed packets dropped
            # Verifies: IT-S07
            # =============================================================
            LTE(
                Act(
                    PDU.snmp_send_raw,
                    name="IT-S07: malformed packet {v} dropped",
                    visa_resource=_hw.PDNODE_IP,
                    data=v,
                ),
                over=MALFORMED_PACKETS,
                name="IT-S07: malformed packets dropped",
                stop_on_failure=_hw.REQ_STOP,
            ),
            # =============================================================
            # STEP 10: IT-S07: unknown community and read-community writes dropped
            # Verifies: IT-S07
            # =============================================================
            STE(
                # Check that silence is not caused by the agent switching
                # off. This also splits the 8 s and 12 s timeout checks so
                # teardown does not race the 20 s HTTP keep-alive expiry.
                PDU.read_param(
                    name="IT-S07: agent still enabled after malformed packets",
                    visa_resource=_hw.PDNODE_IP,
                    param="snmp.enable",
                    interface="web",
                    expected=1,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.snmp_get(
                    name="IT-S07: unknown community dropped",
                    visa_resource=_hw.PDNODE_IP,
                    oid="sysName",
                    community="it-unknown",
                    expect_error="timeout",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.snmp_set(
                    name="IT-S07: write with the read community dropped",
                    visa_resource=_hw.PDNODE_IP,
                    oid="sys.label",
                    value="IT-S07",
                    community=_hw.SNMP_COMMUNITY_RO,
                    expect_error="timeout",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.snmp_get(
                    name="IT-S07: write community can read",
                    visa_resource=_hw.PDNODE_IP,
                    oid="sysName",
                    community=_hw.SNMP_COMMUNITY_RW,
                    expected=_hw.PDNODE_HOSTNAME,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.snmp_get(
                    name="IT-S07: agent still answers after the dropped packets",
                    visa_resource=_hw.PDNODE_IP,
                    oid="sysName",
                    expected=_hw.PDNODE_HOSTNAME,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-S07: unknown community and read-community writes dropped",
            ),
            # =============================================================
            # STEP 11: IT-S07: communities and agent switch
            # Verifies: IT-S07
            # Dedicated test board only: credential change
            # =============================================================
            STE(
                PDU.configure_snmp(
                    name="IT-S07: new read and write communities over web",
                    visa_resource=_hw.PDNODE_IP,
                    community_ro=_hw.SNMP_COMMUNITY_RO_TEST,
                    community_rw=_hw.SNMP_COMMUNITY_RW_TEST,
                    interface="web",
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.snmp_get(
                    name="IT-S07: new read community reads",
                    visa_resource=_hw.PDNODE_IP,
                    oid="sysName",
                    community=_hw.SNMP_COMMUNITY_RO_TEST,
                    expected=_hw.PDNODE_HOSTNAME,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.snmp_get(
                    name="IT-S07: new write community reads",
                    visa_resource=_hw.PDNODE_IP,
                    oid="sysName",
                    community=_hw.SNMP_COMMUNITY_RW_TEST,
                    expected=_hw.PDNODE_HOSTNAME,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.snmp_get(
                    name="IT-S07: old read community dropped",
                    visa_resource=_hw.PDNODE_IP,
                    oid="sysName",
                    community=_hw.SNMP_COMMUNITY_RO,
                    expect_error="timeout",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.snmp_set(
                    name="IT-S07: new write community sets",
                    visa_resource=_hw.PDNODE_IP,
                    oid="sys.label",
                    value="IT-S07 new",
                    community=_hw.SNMP_COMMUNITY_RW_TEST,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.snmp_set(
                    name="IT-S07: new read community cannot set",
                    visa_resource=_hw.PDNODE_IP,
                    oid="sys.label",
                    value="IT-S07 refused",
                    community=_hw.SNMP_COMMUNITY_RO_TEST,
                    expect_error="timeout",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.expect_value(
                    name="IT-S07: only the write community changed the label",
                    visa_resource=_hw.PDNODE_IP,
                    assignment="sys.label=IT-S07 new",
                    interface="web",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.write_param(
                    name="IT-S07: snmp.enable = 0 over web",
                    visa_resource=_hw.PDNODE_IP,
                    param="snmp.enable",
                    value=0,
                    interface="web",
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.snmp_get(
                    name="IT-S07: disabled agent is silent",
                    visa_resource=_hw.PDNODE_IP,
                    oid="sysName",
                    expect_error="timeout",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.write_param(
                    name="IT-S07: snmp.enable = 1 over web",
                    visa_resource=_hw.PDNODE_IP,
                    param="snmp.enable",
                    value=1,
                    interface="web",
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.snmp_get(
                    name="IT-S07: re-enabled agent answers",
                    visa_resource=_hw.PDNODE_IP,
                    oid="sysName",
                    expected=_hw.PDNODE_HOSTNAME,
                    stop_on_failure=_hw.REQ_STOP,
                ),
                PDU.configure_snmp(
                    name="IT-S07: restore the communities over web",
                    visa_resource=_hw.PDNODE_IP,
                    community_ro=_hw.SNMP_COMMUNITY_RO,
                    community_rw=_hw.SNMP_COMMUNITY_RW,
                    interface="web",
                    stop_on_failure=_hw.STOP_ON_FAILURE,
                ),
                PDU.write_param(
                    name="IT-S07: restore the label",
                    visa_resource=_hw.PDNODE_IP,
                    param="sys.label",
                    value=_hw.BOARD_LABEL,
                    interface="web",
                    stop_on_failure=_hw.REQ_STOP,
                ),
                name="IT-S07: communities and agent switch",
                run_if=_hw.DEDICATED_TEST_BOARD,
                skip_reason=(
                    "The board under test is not a dedicated test board, so "
                    "steps that restart it or permanently change its "
                    "configuration are not run."
                ),
            ),
        ]

    def post(self):
        return []

    def teardown(self):
        return [
            STE(
                PDU.write_param(
                    name="SNMP agent on",
                    visa_resource=_hw.PDNODE_IP,
                    param="snmp.enable",
                    value=1,
                    interface="web",
                ),
                PDU.configure_snmp(
                    name="Restore the communities",
                    visa_resource=_hw.PDNODE_IP,
                    community_ro=_hw.SNMP_COMMUNITY_RO,
                    community_rw=_hw.SNMP_COMMUNITY_RW,
                    interface="web",
                    run_if=_hw.DEDICATED_TEST_BOARD,
                    skip_reason=(
                        "The board under test is not a dedicated test board, "
                        "so steps that restart it or permanently change its "
                        "configuration are not run."
                    ),
                ),
                PDU.disconnect_pdu(
                    name="Disconnect PDNode",
                    visa_resource=_hw.PDNODE_IP,
                ),
                PDU.save_config(
                    name="Save the configuration before the supply goes off",
                    visa_resource=_hw.PDNODE_IP,
                    stop_on_failure=False,
                ),
                PSU1.set_voltage(
                    name="PSU at the nominal supply voltage",
                    visa_resource=_hw.PSU_VISA_RESOURCE,
                    channel=_hw.PSU_CHANNEL,
                    voltage=_hw.SUPPLY_NOMINAL_V,
                    run_if=_hw.FIXTURE_PSU,
                    skip_reason=(
                        "The board is not supplied by the controllable bench "
                        "power supply."
                    ),
                ),
                PSU1.disconnect_psu(
                    name="Disconnect PSU",
                    visa_resource=_hw.PSU_VISA_RESOURCE,
                    run_if=_hw.FIXTURE_PSU,
                    skip_reason=(
                        "The board is not supplied by the controllable bench "
                        "power supply."
                    ),
                ),
                name="Testend, Teardown",
            ),
        ]


def main():
    return run_test_with_teardown(
        test_class_instance=tc_snmp(),
        test_name="tc_snmp",
        reports_dir="report_tc_snmp",
    )


if __name__ == "__main__":
    sys.exit(main())
