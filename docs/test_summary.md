

$ python3 tests/test_mcp_gmail.py
PASS  test_accounts_and_ping  (0.7s)
PASS  test_attachment_bytes_and_error_paths  (0.6s)
PASS  test_bad_inputs_are_rejected_with_codes_not_crashes  (0.0s)
PASS  test_client_conforms_to_the_port_and_unknown_methods_do_not_break_hasattr  (0.5s)
PASS  test_factory_switches_transport_and_the_agent_process_never_loads_keyring_or_imap  (1.5s)
PASS  test_fetch_is_newest_first_and_messages_look_like_the_imap_client_ones  (0.6s)
2026-11-02 21:00:01,919 | INFO    | gmail-mcp | a@example.test: 3 unread, returning the newest 2
PASS  test_fetch_limit_keeps_the_newest  (0.6s)
PASS  test_idle_long_poll_fires_the_callback_once  (0.6s)
PASS  test_mark_read_and_unread_round_trip  (0.6s)
PASS  test_message_payload_with_hostile_header_values_cannot_inject_headers  (0.0s)
2026-11-02 21:00:03,697 | INFO    | gmail-mcp | gmail.fetch › fetching unread emails
2026-11-02 21:00:03,706 | INFO    | gmail-mcp | 📬 Fetched 3 unread emails: 2 to process (0 previously tracked, being re-processed), 0 skipped (tracker skip OFF)
PASS  test_projects_fetch_node_works_unchanged_with_mcp_messages  (0.6s)
2026-11-02 21:00:04,765 | ERROR   | gmail-mcp | ping failed for a@example.test: Gmail MCP connection is not running
PASS  test_server_crash_is_reported_quickly_not_hung  (1.0s)
PASS  test_tool_surface_is_exactly_the_narrow_list  (0.0s)
2026-11-02 21:00:05,233 | ERROR   | gmail-mcp | ping failed for nobody@x: ping: unknown_account - nobody@x
PASS  test_unknown_account_surfaces_as_a_clear_error  (0.6s)

14 passed, 0 failed, 0 skipped