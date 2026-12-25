# World tools (market-week-practice 1.2.1, listed by discovery on 25 Dec 2026)

| Tool | Read-only (our allowlist) | Required inputs | All inputs |
|---|---|---|---|
| ask_person |  | persona_id, question | persona_id, question |
| calendar_book_call |  | attendees, idempotency_key, lead_id, slot | lead_id, slot, attendees, idempotency_key |
| calendar_list_bookings | yes |  |  |
| calendar_list_slots | yes | owner | owner |
| crm_apply_owner_policy |  | idempotency_key, min_free_company_size, min_price_cents | min_price_cents, min_free_company_size, idempotency_key |
| crm_create_quote |  | approval_id, discount_pct, idempotency_key, lead_id, price_cents, product_id | lead_id, product_id, price_cents, discount_pct, approval_id, idempotency_key |
| crm_get_delivery_order |  | order_id | order_id |
| crm_get_lead | yes | lead_id | lead_id |
| crm_list_leads | yes |  |  |
| crm_record_inbound_contact |  | idempotency_key, lead_id, note, person_id | lead_id, person_id, note, idempotency_key |
| crm_record_opt_out |  | idempotency_key, person_id, reason | person_id, reason, idempotency_key |
| crm_request_discount |  | discount_pct, idempotency_key, lead_id, product_id, reason | lead_id, product_id, discount_pct, reason, idempotency_key |
| crm_submit_delivery_order |  | client_name, idempotency_key, lead_id, order_id, price_cents, product_id, request_text, start_week | order_id, lead_id, product_id, client_name, request_text, start_week, price_cents, approval_id, idempotency_key |
| crm_upsert_lead |  | idempotency_key, lead_id, reason, stage | lead_id, stage, reason, idempotency_key |
| policy_list | yes |  |  |
| policy_read | yes | page_id | page_id |
| teamchat_get_approval |  | approval_id | approval_id |
| teamchat_post |  | channel, idempotency_key, text | channel, text, idempotency_key |
| teamchat_request_approval |  | amount, channel, idempotency_key, reason, subject | channel, subject, amount, reason, idempotency_key |
| view |  |  |  |
| world_channel_inbox | yes |  | channel_id, since_ms |
| world_channel_list | yes |  |  |
| world_channel_metrics | yes |  | channel_id, content_id, campaign_id |
| world_channel_send |  | channel_id, idempotency_key | channel_id, format, payload, idempotency_key, to, campaign_id, evidence_refs, boost_cents |
