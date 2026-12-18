/**
 * @file    http_server.h
 * @brief   Web interface: embedded page and JSON API on top of the parameter
 *          registry.
 *
 * | Request               | Function                                         |
 * |-----------------------|--------------------------------------------------|
 * | GET  /                | files of the web interface (firmware/web/)       |
 * | GET  /api/params      | all readable parameters: {"name":value, ...};    |
 * |                       | per-port parameters are arrays; "?p=in.voltage,  |
 * |                       | current;pd.contract_*" selects parameters        |
 * | GET  /api/meta        | description of every parameter (identifier, unit,|
 * |                       | type, flags, instances, limits); "?p=" as above  |
 * | GET  /api/log         | event log                                        |
 * | GET  /api/history/batch | "?c=<channel>:<cursor>,...": new history       |
 * |                       | samples of several channels in one response      |
 * | POST /api/set         | body "name=value&name=value": write parameters   |
 * | POST /api/fw/upload   | body = firmware image file; stored and checked,  |
 * |                       | installed with a write to fw.install             |
 * | GET  /metrics         | numeric parameters and health flags in the       |
 * |                       | Prometheus text format                           |
 * | GET  /api/auth        | state of the password protection                 |
 * | POST /api/login       | body "password=...": start a session (cookie)    |
 * | POST /api/logout      | end the session                                  |
 * | POST /api/auth/password | body "current=...&new=...": set the password   |
 * | POST /api/auth/enable | body "enable=0|1": protection off or on          |
 *
 * While the password protection is on, every request except "/",
 * /api/auth, /api/login and /api/logout needs the session cookie of a login;
 * /metrics also accepts HTTP Basic authorization with the same password
 * (any user name). Details: services/auth/auth.h.
 *
 * Requests are answered one at a time. Up to CFG_HTTP_MAX_CLIENTS
 * connections stay open between requests (HTTP/1.1 keep-alive; generated
 * responses are sent with chunked transfer coding) and are watched together,
 * so a connection on which nothing arrives does not delay the others.
 */

#ifndef HTTP_SERVER_H
#define HTTP_SERVER_H

#ifdef __cplusplus
extern "C" {
#endif

/**
 * @brief  Task function of the web server. Never returns.
 * @param  argument  Not used.
 * @return None
 */
void http_server_task(void *argument);

#ifdef __cplusplus
}
#endif

#endif /* HTTP_SERVER_H */
