/**
 * @file    test_can.c
 * @brief   PC-side test of the CAN parameter protocol: GET, SET, GET_TEXT and
 *          SET_TEXT requests in Classic CAN and CAN FD frames and the status
 *          broadcast.
 *
 * interfaces/can/can_proto.c is included as source text, so that the test
 * calls its static functions handle_request() and send_status() directly.
 * The parameter registry services/param/param.c is linked unchanged; the
 * parameter table, the CAN controller and the other services behind the
 * protocol are replaced by the stand-ins in this file.
 *
 * Every check prints one line "PASS <name>" or "FAIL <name>". The exit code
 * is the number of failed checks.
 */

#include <stdio.h>
#include <string.h>

#include "can_proto.c"

/** Configuration returned by settings_get(); the parameter table of the test writes into it. */
static settings_t g_set = { .label = "Rack 3", .can_node_id = 1 };
/** Last frame passed to bsp_can_send(). */
static bsp_can_frame_t g_tx;
/** Number of bsp_can_send() calls. */
static int g_tx_count;
static bool g_fail_tx;
static int g_write_calls;

/**
 * @brief  Stand-in for the configuration service: return g_set.
 * @param  o  Receives the configuration.
 * @return None
 */
void settings_get(settings_t *o)
{
  *o = g_set;
}

/**
 * @brief  Stand-in for the configuration service: give access to g_set.
 * @param  None
 * @return The configuration of the test.
 */
const settings_t *settings_lock(void)
{
  return &g_set;
}

/**
 * @brief  Stand-in for the configuration service: no effect.
 * @param  c  Change flag; not used.
 * @return None
 */
void settings_unlock(bool c)
{
}

/**
 * @brief  Stand-in for the millisecond counter; the time stands still.
 * @param  None
 * @return 0.
 */
uint32_t bsp_millis(void)
{
  return 0;
}

/**
 * @brief  Stand-in for the CAN controller: keep the frame in g_tx and count it.
 * @param  f  Frame to send.
 * @return false when the simulated TX queue is full.
 */
bool bsp_can_send(const bsp_can_frame_t *f)
{
  if (g_fail_tx)
  {
    return false;
  }
  g_tx = *f;
  g_tx_count++;
  return true;
}

/**
 * @brief  Stand-in for the CAN controller: no frame is ever received. The
 *         test passes its requests to handle_request() directly.
 * @param  f  Receives the frame; not written.
 * @param  t  Maximum time to wait in milliseconds; not used.
 * @return false.
 */
bool bsp_can_receive(bsp_can_frame_t *f, uint32_t t)
{
  return false;
}

/**
 * @brief  Stand-in for the CAN bus service: no effect.
 * @param  None
 * @return true.
 */
bool can_bus_start(void)
{
  return true;
}

/**
 * @brief  Stand-in for the CAN bus service: no effect.
 * @param  s  Receives the controller state; not written.
 * @return None
 */
void can_bus_supervise(bsp_can_status_t *s)
{
}

/**
 * @brief  Stand-in for the task supervision: no effect.
 * @param  n  Task name; not used.
 * @param  s  Supervision request; not used.
 * @return None
 */
void health_task_register(const char *n, bool s)
{
}

/**
 * @brief  Stand-in for the task supervision: no effect.
 * @param  None
 * @return None
 */
void health_task_alive(void)
{
}

/**
 * @brief  Stand-in for the firmware update service: no effect.
 * @param  t  Size of the image file; not used.
 * @return FW_OK.
 */
fw_result_t fw_update_begin(uint32_t t)
{
  return FW_OK;
}

/**
 * @brief  Stand-in for the firmware update service: no effect.
 * @param  d  Image data; not used.
 * @param  n  Number of bytes; not used.
 * @return FW_OK.
 */
fw_result_t fw_update_write(const uint8_t *d, uint32_t n)
{
  return FW_OK;
}

/**
 * @brief  Stand-in for the firmware update service: no effect.
 * @param  None
 * @return FW_OK.
 */
fw_result_t fw_update_finish(void)
{
  return FW_OK;
}

/**
 * @brief  Stand-in for the firmware update service: no effect.
 * @param  None
 * @return None
 */
void fw_update_abort(void)
{
}

/**
 * @brief  Stand-in for the PD port service: there are no ports.
 * @param  None
 * @return 0.
 */
uint8_t pd_ports_count(void)
{
  return 0;
}

/**
 * @brief  Stand-in for the PD port service: there are no ports.
 * @param  p  Port number; not used.
 * @param  o  Receives the port state; not written.
 * @return false.
 */
bool pd_ports_get(uint8_t p, pd_port_info_t *o)
{
  return false;
}

/** Parameter table of the test: one text parameter and the numeric parameters the checks address. */
const param_desc_t g_param_table[] = {
  { PARAM_ID(1, 5), "sys.label", "", PARAM_TYPE_STRING, PARAM_FLAG_RW, 0, 0, 31 },
  { PARAM_ID(1, 7), "sys.health", "", PARAM_TYPE_U32, PARAM_FLAG_READ, 0, 0, 0 },
  { PARAM_ID(2, 1), "in.voltage", "mV", PARAM_TYPE_U32, PARAM_FLAG_READ, 0, 0, 0 },
  { PARAM_ID(2, 2), "in.current", "mA", PARAM_TYPE_I32, PARAM_FLAG_READ, 0, 0, 0 },
  { PARAM_ID(6, 1), "can.node_id", "", PARAM_TYPE_U32, PARAM_FLAG_RW, 0, 1, 127 },
  { PARAM_ID(30, 1), "mock.failed", "", PARAM_TYPE_U32, PARAM_FLAG_READ, 0, 0, 0 },
  { PARAM_ID(30, 2), "mock.action", "", PARAM_TYPE_BOOL, PARAM_FLAG_WRITE, 0, 0, 1 },
  { PARAM_ID(30, 3), "mock.text", "", PARAM_TYPE_STRING, PARAM_FLAG_RW, 2, 0, 31 },
  { PARAM_ID(30, 4), "mock.signed", "", PARAM_TYPE_I32, PARAM_FLAG_RW, 0, -10, 10 },
};
/** Number of entries in g_param_table. */
const size_t g_param_table_count = sizeof g_param_table / sizeof g_param_table[0];
/** True makes param_table_read() report the supply values as not available. */
static bool g_supply_unavailable;

/**
 * @brief  Read a parameter of the test table. sys.label and can.node_id come
 *         from g_set, the other values are constants. The supply values are
 *         not available while g_supply_unavailable is set.
 * @param  d  Parameter description.
 * @param  i  Instance; not used.
 * @param  v  Receives the value.
 * @return PARAM_OK, PARAM_ERR_UNAVAILABLE, or PARAM_ERR_FAILED for a parameter
 *         without a value here.
 */
param_status_t param_table_read(const param_desc_t *d, uint8_t i, param_value_t *v)
{
  if (g_supply_unavailable && (PARAM_GROUP(d->id) == 2U))
  {
    return PARAM_ERR_UNAVAILABLE;
  }
  switch (d->id)
  {
    case PARAM_ID(1, 5):
      strcpy(v->str, g_set.label);
      break;
    case PARAM_ID(1, 7):
      v->u32 = 0x12345;
      break;
    case PARAM_ID(2, 1):
      v->u32 = 18050;
      break;
    case PARAM_ID(2, 2):
      v->i32 = -1234;
      break;
    case PARAM_ID(6, 1):
      v->u32 = g_set.can_node_id;
      break;
    default:
      return PARAM_ERR_FAILED;
  }
  return PARAM_OK;
}

/**
 * @brief  Write a parameter of the test table: sys.label and can.node_id are
 *         stored in g_set.
 * @param  d  Parameter description.
 * @param  i  Instance; not used.
 * @param  v  Value to write.
 * @return PARAM_OK, or PARAM_ERR_ACCESS for any other parameter.
 */
param_status_t param_table_write(const param_desc_t *d, uint8_t i, const param_value_t *v)
{
  g_write_calls++;
  if (d->id == PARAM_ID(1, 5))
  {
    strcpy(g_set.label, v->str);
  }
  else if (d->id == PARAM_ID(6, 1))
  {
    g_set.can_node_id = (uint8_t)v->u32;
  }
  else
  {
    return PARAM_ERR_ACCESS;
  }
  return PARAM_OK;
}

/** Number of failed checks. */
static int fails;

/** Print "PASS <n>" or "FAIL <n>" and count a failure. The condition c is evaluated twice. */
#define CHECK(n, c)                              \
  do                                             \
  {                                              \
    printf("%s %s\n", (c) ? "PASS" : "FAIL", n); \
    if (!(c))                                    \
    {                                            \
      fails++;                                   \
    }                                            \
  } while (0)

/**
 * @brief  Pass a request frame to the protocol as node 1. The response is in
 *         g_tx afterwards.
 * @param  fd     true = the request is a CAN FD frame.
 * @param  len    Frame length in bytes.
 * @param  d      Frame data, len bytes.
 * @param  tx_fd  Transmit format of the response, true = CAN FD.
 * @return None
 */
static void rq(bool fd, uint8_t len, const uint8_t *d, bool tx_fd)
{
  bsp_can_frame_t f;
  memset(&f, 0, sizeof f);
  f.fd = fd;
  f.len = len;
  memcpy(f.data, d, len);
  handle_request(&f, 1, tx_fd);
}

/**
 * @brief  Write the text parameter sys.label with SET_TEXT requests: 3
 *         characters per Classic CAN frame, 59 per CAN FD frame. A piece
 *         that does not fill its frame ends the text; a text whose length is
 *         a multiple of the piece size is ended by an empty piece.
 * @param  s   Text to write.
 * @param  fd  true = CAN FD requests and responses, false = Classic CAN.
 * @return None
 */
static void set_text(const char *s, bool fd)
{
  size_t chunk = fd ? 59 : 3;
  size_t n = strlen(s);
  size_t off = 0;

  for (;;)
  {
    uint8_t d[64] = { 4, 1, 5, 0, (uint8_t)off };
    size_t c = (n - off > chunk) ? chunk : n - off;
    memcpy(&d[5], s + off, c);
    rq(fd, fd ? fd_length(5 + c) : (uint8_t)(5 + c), d, fd);
    off += c;
    if (c < chunk)
    {
      break;
    }
  }
}

/**
 * @brief  Read the text parameter sys.label with GET_TEXT requests until a
 *         response carries fewer characters than a full piece (4 in a
 *         Classic CAN frame, 60 in a CAN FD frame).
 * @param  out  Receives the text and the terminating zero.
 * @param  fd   Transmit format of the responses, true = CAN FD. The requests
 *              are Classic CAN frames.
 * @return None
 */
static void get_text(char *out, bool fd)
{
  size_t chunk = fd ? 60 : 4;
  size_t off = 0;

  for (;;)
  {
    uint8_t d[8] = { 3, 1, 5, 0, (uint8_t)off };
    rq(false, 5, d, fd);
    size_t c = strnlen((char *)&g_tx.data[4], g_tx.len - 4);
    memcpy(out + off, &g_tx.data[4], c);
    off += c;
    if (c < chunk)
    {
      break;
    }
  }
  out[off] = 0;
}

/**
 * @brief  Check that rejected requests do not reach the simulated device and
 *         do not change the settings.
 * @param  fd  true = send the requests as CAN FD frames.
 * @return None
 */
static void negative_requests(bool fd)
{
  static const struct {
    const char *name;
    uint8_t len;
    uint8_t data[8];
    param_status_t status;
  } vectors[] = {
    { "GET device failure", 4, {1, 30, 1, 0}, PARAM_ERR_FAILED },
    { "GET_TEXT device failure", 5, {3, 30, 1, 0, 0}, PARAM_ERR_FAILED },
    { "GET action denied", 4, {1, 30, 2, 0}, PARAM_ERR_ACCESS },
    { "GET_TEXT action denied", 5, {3, 30, 2, 0, 0}, PARAM_ERR_ACCESS },
    { "GET text as number", 4, {1, 1, 5, 0}, PARAM_ERR_VALUE },
    { "SET unknown", 8, {2, 255, 255, 0}, PARAM_ERR_UNKNOWN },
    { "SET read-only", 8, {2, 2, 1, 0}, PARAM_ERR_ACCESS },
    { "SET wrong instance", 8, {2, 6, 1, 1, 12}, PARAM_ERR_INSTANCE },
    { "SET below minimum", 8, {2, 6, 1, 0, 0}, PARAM_ERR_VALUE },
    { "SET above maximum", 8, {2, 6, 1, 0, 128}, PARAM_ERR_VALUE },
    { "SET unsigned overflow", 8, {2, 6, 1, 0, 255, 255, 255, 255}, PARAM_ERR_VALUE },
    { "SET signed underflow", 8, {2, 30, 4, 0, 245, 255, 255, 255}, PARAM_ERR_VALUE },
    { "SET signed overflow", 8, {2, 30, 4, 0, 11}, PARAM_ERR_VALUE },
    { "SET invalid boolean", 8, {2, 30, 2, 0, 2}, PARAM_ERR_VALUE },
    { "SET numeric on text", 8, {2, 1, 5, 0}, PARAM_ERR_VALUE },
    { "SET_TEXT on number", 6, {4, 6, 1, 0, 0, '3'}, PARAM_ERR_VALUE },
    { "SET_TEXT missing start", 6, {4, 1, 5, 0, 3, 'X'}, PARAM_ERR_VALUE },
    { "SET_TEXT wrong instance", 6, {4, 1, 5, 1, 0, 'X'}, PARAM_ERR_INSTANCE },
    { "SET_TEXT control character", 6, {4, 1, 5, 0, 0, 1}, PARAM_ERR_VALUE },
    { "SET_TEXT invalid quote", 6, {4, 1, 5, 0, 0, '"'}, PARAM_ERR_VALUE },
    { "SET_TEXT invalid escape", 6, {4, 1, 5, 0, 0, '\\'}, PARAM_ERR_VALUE },
    { "SET_TEXT non-ASCII", 6, {4, 1, 5, 0, 0, 255}, PARAM_ERR_VALUE },
  };
  settings_t initial = g_set;
  int writes = g_write_calls;
  char name[96];
  for (size_t i = 0; i < sizeof vectors / sizeof vectors[0]; i++)
  {
    int sent = g_tx_count;
    const uint8_t *d = vectors[i].data;
    rq(fd, vectors[i].len, d, fd);
    snprintf(name, sizeof name, "%s %s", fd ? "FD" : "Classic", vectors[i].name);
    CHECK(name, g_tx_count == sent + 1 && g_tx.len == 4 && g_tx.fd == fd &&
          g_tx.data[0] == (d[0] | 0x80) && g_tx.data[1] == vectors[i].status &&
          g_tx.data[2] == d[1] && g_tx.data[3] == d[2] && g_write_calls == writes);
  }
  uint8_t packet[8] = {2, 6, 1, 0, 11};
  for (uint8_t len = 0; len < 8; len++)
  {
    int sent = g_tx_count;
    rq(fd, len, packet, fd);
    snprintf(name, sizeof name, "%s truncated SET length %u", fd ? "FD" : "Classic", (unsigned)len);
    CHECK(name, g_write_calls == writes && (len < 4 ? g_tx_count == sent :
          (g_tx_count == sent + 1 && g_tx.len == 4 && g_tx.data[1] == PARAM_ERR_VALUE)));
  }
  bool denied = true;
  for (unsigned cmd = 0; cmd <= 255; cmd++)
  {
    if ((cmd >= 1 && cmd <= 4) || (cmd >= 0x10 && cmd <= 0x13))
    {
      continue;
    }
    int sent = g_tx_count;
    packet[0] = (uint8_t)cmd;
    rq(fd, 4, packet, fd);
    denied = denied && g_tx_count == sent + 1 && g_tx.len == 4 &&
             g_tx.data[0] == (cmd | 0x80) && g_tx.data[1] == PARAM_ERR_ACCESS;
  }
  CHECK(fd ? "FD all reserved opcodes" : "Classic all reserved opcodes", denied);
  CHECK("no rejected request changed settings", writes == g_write_calls &&
        initial.can_node_id == g_set.can_node_id && strcmp(initial.label, g_set.label) == 0);
  packet[0] = 1;
  int sent = g_tx_count;
  g_fail_tx = true;
  rq(fd, 4, packet, fd);
  g_fail_tx = false;
  CHECK("full TX queue drops response", g_tx_count == sent);
  rq(fd, 4, packet, fd);
  CHECK("GET recovers after queue clears", g_tx_count == sent + 1 && g_tx.len == 8 &&
        g_tx.data[1] == PARAM_OK && g_tx.data[4] == initial.can_node_id);
}

/**
 * @brief  Check that a gap, an overlap or a changed address discards the
 *         pending text of a write in pieces.
 * @param  None
 * @return None
 */
static void broken_text(void)
{
  uint8_t start[] = {4, 1, 5, 0, 0, 'a', 'b', 'c'};
  uint8_t next[] = {4, 1, 5, 0, 3, 'd', 'e', 'f'};
  uint8_t tail[] = {4, 1, 5, 0, 6, 'g'};
  uint8_t other[] = {4, 30, 3, 1, 3, 'X'};
  uint8_t first[] = {4, 30, 3, 2, 0, 'a', 'b', 'c'};
  int writes = g_write_calls;
  rq(false, 8, start, false);
  rq(false, 6, tail, false);
  CHECK("missing middle chunk", g_tx.data[1] == PARAM_ERR_VALUE);
  rq(false, 8, next, false);
  CHECK("late chunk cannot resume failed text", g_tx.data[1] == PARAM_ERR_VALUE);
  rq(false, 8, start, false);
  rq(false, 8, next, false);
  rq(false, 8, next, false);
  CHECK("duplicate middle chunk", g_tx.data[1] == PARAM_ERR_VALUE);
  rq(false, 8, start, false);
  rq(false, 6, other, false);
  CHECK("different text parameter", g_tx.data[1] == PARAM_ERR_VALUE);
  rq(false, 8, first, false);
  rq(false, 6, other, false);
  CHECK("different text instance", g_tx.data[1] == PARAM_ERR_VALUE);
  uint8_t oversized[64] = {4, 1, 5, 0};
  memset(oversized + 5, 'x', sizeof oversized - 5);
  rq(true, 64, oversized, true);
  CHECK("FD buffer overflow rejected", g_tx.data[1] == PARAM_ERR_VALUE && writes == g_write_calls);
  set_text("Recovered", false);
  CHECK("fresh text transfer after errors", g_tx.data[1] == PARAM_OK && strcmp(g_set.label, "Recovered") == 0);
}

/**
 * @brief  Run the checks: GET and SET of numbers, range and unknown-parameter
 *         errors, text transfer in both frame formats and the content of the
 *         status broadcast.
 * @param  None
 * @return Number of failed checks.
 */
int main(void)
{
  char text[64];
  uint8_t g[4] = { 1, 2, 2, 0 };
  uint8_t s[8] = { 2, 6, 1, 0, 42, 0, 0, 0 };
  uint8_t bad[8] = { 2, 6, 1, 0, 200, 0, 0, 0 };
  uint8_t unk[4] = { 1, 9, 9, 0 };

  rq(false, 4, g, false);
  int32_t v;
  memcpy(&v, &g_tx.data[4], 4);
  CHECK("get i32",
        g_tx.id == 0x181 && !g_tx.fd && g_tx.len == 8 && g_tx.data[0] == 0x81 && g_tx.data[1] == 0 &&
        g_tx.data[2] == 2 && g_tx.data[3] == 2 && v == -1234);
  rq(false, 8, s, false);
  CHECK("set u32", g_tx.data[0] == 0x82 && g_tx.data[1] == 0 && g_set.can_node_id == 42 && g_tx.len == 4);
  rq(false, 8, bad, false);
  CHECK("set out of range", g_tx.data[1] == PARAM_ERR_VALUE && g_set.can_node_id == 42);
  rq(false, 4, unk, false);
  CHECK("unknown parameter", g_tx.data[1] == PARAM_ERR_UNKNOWN);

  get_text(text, false);
  CHECK("get text classic", strcmp(text, "Rack 3") == 0);
  set_text("Rack 12", false);
  CHECK("set text classic 7", strcmp(g_set.label, "Rack 12") == 0 && g_tx.data[1] == 0);
  set_text("Rack12", false);
  CHECK("set text classic 6 (multiple of 3)", strcmp(g_set.label, "Rack12") == 0);
  set_text("", false);
  CHECK("set text empty", strcmp(g_set.label, "") == 0);
  s_tx_brs = true;
  set_text("Server room B, rack 4, unit 17", true);
  CHECK("set text fd", strcmp(g_set.label, "Server room B, rack 4, unit 17") == 0 && g_tx.fd && g_tx.brs);
  s_tx_brs = false;
  get_text(text, true);
  CHECK("fd without bit-rate switching", g_tx.fd && !g_tx.brs);
  get_text(text, true);
  CHECK("get text fd", strcmp(text, "Server room B, rack 4, unit 17") == 0);
  get_text(text, false);
  CHECK("get text classic long", strcmp(text, "Server room B, rack 4, unit 17") == 0);
  set_text("0123456789012345678901234567890123456789", false);
  CHECK("set text too long rejected", strcmp(g_set.label, "Server room B, rack 4, unit 17") == 0);

  send_status(1, false);
  CHECK("status frame",
        g_tx.id == 0x201 && g_tx.len == 8 && g_tx.data[0] == 0x45 && g_tx.data[1] == 0x23 &&
        (g_tx.data[2] | (g_tx.data[3] << 8)) == 18050 && (int16_t)(g_tx.data[4] | (g_tx.data[5] << 8)) == -1234);
  g_supply_unavailable = true;
  send_status(1, false);
  CHECK("status frame marks unavailable supply values",
        (g_tx.data[2] | (g_tx.data[3] << 8)) == 0xFFFF && (g_tx.data[4] | (g_tx.data[5] << 8)) == 0x8000);
  rq(false, 4, g, false);
  CHECK("get of an unavailable value returns status 6", g_tx.data[0] == 0x81 && g_tx.data[1] == 6);
  g_supply_unavailable = false;
  negative_requests(false);
  negative_requests(true);
  broken_text();
  printf("failures: %d\n", fails);
  return fails;
}
