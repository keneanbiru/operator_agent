-- Read only, run on each operator.db produced by test_m3_05_four_weeks_pass_cubed.
WITH mail AS (
  SELECT m.run_id,m.event_id,m.processed,d.outcome,d.reason
  FROM messages m LEFT JOIN inbound_dispositions d USING(run_id,event_id)
  WHERE m.role='conversation-agent'
)
SELECT count(*) AS prospect_mail,
       sum(processed) AS processed,
       sum(outcome='reply_sent') AS replies,
       sum(outcome='owner_handoff') AS handoffs,
       sum(outcome='no_reply_needed') AS no_reply,
       sum(processed=1 AND outcome IS NULL) AS missing,
       sum(outcome='reply_sent' AND NOT EXISTS (
           SELECT 1 FROM outbox o WHERE o.run_id=mail.run_id AND o.action_key=mail.reason AND o.state='sent'
       )) AS unconfirmed_replies,
       sum(outcome='owner_handoff' AND NOT EXISTS (
           SELECT 1 FROM owner_alerts a WHERE a.run_id=mail.run_id AND a.version='inbound' AND a.action_id=mail.event_id
       )) AS missing_alerts,
       sum(outcome IS NULL AND EXISTS (
           SELECT 1 FROM jobs j WHERE j.run_id=mail.run_id AND j.state='done'
           AND ((j.kind='event' AND j.ref=mail.event_id)
             OR (j.kind='workflow' AND j.ref='evt:'||mail.event_id||':conversation-agent'))
       )) AS done_without_outcome,
       (SELECT count(*) FROM inbound_dispositions) AS total_dispositions
FROM mail;
